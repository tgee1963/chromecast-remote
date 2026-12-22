"""Ties the tray icon, the remote window and the TV connection together."""
from __future__ import annotations

import asyncio
import socket
import threading
import time

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from . import APP_ID, APP_NAME, UPDATE_REPO, log, remote, settings, updates, version  # noqa: E402
from .discovery import TvDiscovery  # noqa: E402
from .identity import Identity  # noqa: E402
from .pairing import PairingClient, WrongCode  # noqa: E402
from .remote import RemoteClient  # noqa: E402
from .tray import Tray  # noqa: E402
from .voice import End, Microphone, VoiceSession  # noqa: E402
from .window import VOICE_HINT, RemoteWindow  # noqa: E402

RECONNECT_SECONDS = 5
UPDATE_CHECK_SECONDS = 12 * 3600
HOLD_TO_TALK_SECONDS = 0.5
STUCK_KEY_SECONDS = 8
EARLY_DROPS_BEFORE_PAIRING = 3

NO_TRAY_HINT = (
    "Your desktop isn't showing tray icons. You can still open Cast Remote from the "
    "applications menu, or pin it to the taskbar or dock from there.\n\n"
    "On GNOME, install the package gnome-shell-extension-appindicator, log out and back in, "
    "and turn on AppIndicator support in the Extensions app.")


def on_main(function, *arguments):
    """Run on GTK's thread."""
    def call():
        function(*arguments)
        return False
    GLib.idle_add(call)


def describe(error: Exception) -> str:
    if isinstance(error, asyncio.TimeoutError):
        return "The TV didn't answer."
    return str(error) or type(error).__name__


class ConnectionEvents(remote.Listener):
    """Carries one connection's news to GTK's thread, tagged with where it came from."""

    def __init__(self, app):
        self.app = app
        self.client = None

    def on_connected(self):
        on_main(self.app.connected, self.client)

    def on_features(self, supported):
        on_main(self.app.features, self.client, supported)

    def on_volume(self, level, maximum, muted):
        on_main(self.app.volume, self.client, level, maximum, muted)

    def on_disconnected(self, error, rejected, dropped_early):
        on_main(self.app.disconnected, self.client, error, rejected, dropped_early)


class CastRemote(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.add_main_option("background", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             "Start with only the tray icon", None)
        self.add_main_option("version", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             "Show the version and exit", None)
        self.settings = settings.Settings()
        self.identity = Identity(settings.DATA_DIR)
        self.window = None
        self.tray = None
        self.loop = asyncio.new_event_loop()
        self.client = None        # the current RemoteClient
        self.is_connected = False
        self.voice = None
        self.mic_pressed_at = 0.0
        self.tv_takes_volume = self.tv_takes_voice = True
        self.pairing = False
        self.picker = None
        self.held_key = 0         # repeats while held
        self.repeat_timer = 0
        self.volume_key = 0       # held down on the TV
        self.stuck_timer = 0
        self.reconnect_timer = 0
        self.told_unreachable = False
        self.early_drops = 0
        self.lost_focus_at = 0.0
        self.position = None

    # ---- Start and stop ----

    def do_handle_local_options(self, options):
        if options.contains("version"):
            print(version())
            return 0
        return -1

    def do_startup(self):
        Gtk.Application.do_startup(self)
        threading.Thread(target=self.loop.run_forever, name="network", daemon=True).start()
        self.window = RemoteWindow(self, self)
        self.window.connect("delete-event", self._closed)
        self.window.connect("focus-out-event", self._lost_focus)
        self.window.show_status(self._tv_name() or "Choose a TV", False)
        self.hold()  # stay running with no window open
        connection = self.get_dbus_connection()
        if connection is not None:
            self.tray = Tray(connection, self._tray_clicked,
                             [("Open remote", self.show_remote), ("Quit", self.quit)],
                             self._tray_available)
        if not self.settings.get("ran_before"):
            settings.set_start_at_login(True)
            self.settings.set(ran_before=True)

    def do_command_line(self, command_line):
        if command_line.get_options_dict().contains("background"):
            # At login the panel can take a while to appear.
            GLib.timeout_add_seconds(90, self._quit_if_invisible)
        else:
            self.toggle_remote()
            GLib.timeout_add_seconds(4, self._explain_missing_tray)
        return 0

    def do_shutdown(self):
        self._release_everything()
        if self.client is not None:
            client = self.client
            self._on_network(client.close)
            # Give the release and close messages a moment to leave.
            try:
                asyncio.run_coroutine_threadsafe(asyncio.sleep(0.1), self.loop).result(1)
            except Exception:
                pass
        Gtk.Application.do_shutdown(self)

    def _has_tray(self):
        return self.tray is not None and self.tray.available

    def _tray_available(self, available):
        # With a tray icon, a second taskbar entry for the window would be clutter.
        self.window.set_skip_taskbar_hint(available)

    def _quit_if_invisible(self):
        if not self._has_tray() and not self.window.get_visible():
            self.quit()
        return False

    def _explain_missing_tray(self):
        if not self._has_tray() and self.window.get_visible() and not self.settings.get("tray_explained"):
            self.settings.set(tray_explained=True)
            self._message("No tray icon", NO_TRAY_HINT)
        return False

    # ---- Showing and hiding ----

    def _tray_clicked(self, x, y, token):
        if token:
            self.window.set_startup_id(token)  # lets Wayland bring the window forward
        self.toggle_remote(x, y)

    def _lost_focus(self, *_):
        self.lost_focus_at = time.monotonic()
        return False

    def toggle_remote(self, x=0, y=0):
        # Clicking the panel can itself take the focus away just before we hear of the click.
        in_front = self.window.is_active() or time.monotonic() - self.lost_focus_at < 0.3
        if self.window.get_visible() and in_front:
            self.hide_remote()
        else:
            self.show_remote(x, y)

    def show_remote(self, x=0, y=0):
        if not self.window.get_visible():
            self.window.show_all()
            place = self.position or self._near(x, y)
            if place:
                self.window.move(*place)
            self._shown()
        self.window.present_with_time(Gtk.get_current_event_time() or self._server_time())

    def _server_time(self):
        surface = self.window.get_window()
        try:
            gi.require_version("GdkX11", "3.0")
            from gi.repository import GdkX11
            if isinstance(surface, GdkX11.X11Window):
                return GdkX11.x11_get_server_time(surface)
        except (ImportError, ValueError):
            pass
        return Gdk.CURRENT_TIME

    def _near(self, x, y):
        """Next to the clicked tray icon, inside the screen. Wayland places windows itself."""
        if not (x or y):
            return None
        monitor = self.window.get_display().get_monitor_at_point(x, y)
        area = monitor.get_workarea()
        width, height = self.window.get_size()
        left = min(max(x - width // 2, area.x + 8), area.x + area.width - width - 8)
        top = min(max(y - height // 2, area.y + 8), area.y + area.height - height - 8)
        return left, top

    def hide_remote(self):
        self.position = self.window.get_position()
        self._release_everything()
        self._cancel_reconnect()
        if self.voice is not None:
            self._on_network(self.voice.cancel)
        self.window.hide()

    def _closed(self, *_):
        if self._has_tray():
            self.hide_remote()
        else:
            self.quit()
        return True

    def _shown(self):
        host = self.settings.get("host")
        self.told_unreachable = False
        if host is None:
            if not self.pairing:
                self.choose_tv()
        elif self.client is None:
            self.connect_tv()
        if time.time() - self.settings.get("last_update_check", 0) > UPDATE_CHECK_SECONDS:
            self.check_for_updates(manual=False)

    # ---- Connection ----

    def _on_network(self, function, *arguments):
        self.loop.call_soon_threadsafe(function, *arguments)

    def _start(self, coroutine, done=None):
        """Run on the network thread, then done(result, error) here."""
        future = asyncio.run_coroutine_threadsafe(coroutine, self.loop)
        if done is not None:
            def finished(f):
                error = f.exception()
                on_main(done, None if error else f.result(), error)
            future.add_done_callback(finished)

    def _tv_name(self):
        return self.settings.get("name") or self.settings.get("host")

    def connect_tv(self):
        self._disconnect_tv()
        self.window.show_status(self._tv_name(), False)
        events = ConnectionEvents(self)
        self.client = events.client = RemoteClient(self.settings.get("host"), self.identity, events)
        self._start(self.client.run())

    def _disconnect_tv(self):
        self._cancel_reconnect()
        self._release_everything()
        self.is_connected = False
        if self.client is not None:
            self._on_network(self.client.close)
            self.client = None

    def _cancel_reconnect(self):
        if self.reconnect_timer:
            GLib.source_remove(self.reconnect_timer)
            self.reconnect_timer = 0

    def _reconnect(self):
        self.reconnect_timer = 0
        if self.client is None and not self.pairing and self.window.get_visible():
            self.connect_tv()
        return False

    def connected(self, client):
        if client is not self.client:
            return
        self.is_connected = True
        self.told_unreachable = False
        self.early_drops = 0
        if self.settings.get("paired_host") != client.host:
            self.settings.set(paired_host=client.host)
        self.window.show_status(self._tv_name(), True)

    def disconnected(self, client, error, rejected, dropped_early):
        if client is not self.client:
            return
        self._release_everything()
        self.client = None
        self.is_connected = False
        self.window.show_status(self._tv_name(), False)
        self.window.volume_label.set_text("")
        if self.pairing or not self.window.get_visible():
            return
        # A TV that knows us can still hang up early while it's starting, so then only ask for
        # a new pairing once it keeps happening.
        self.early_drops = self.early_drops + 1 if dropped_early else 0
        paired_before = self.settings.get("paired_host") == client.host
        if rejected or (dropped_early and not paired_before) or self.early_drops >= EARLY_DROPS_BEFORE_PAIRING:
            self.early_drops = 0
            self.start_pairing()
            return
        if not self.told_unreachable:
            self.told_unreachable = True
            self.window.toast("Couldn't reach the TV. Click its name to pick it again.")
        self.reconnect_timer = GLib.timeout_add_seconds(RECONNECT_SECONDS, self._reconnect)

    def features(self, client, supported):
        if client is not self.client:
            return
        self.tv_takes_voice = bool(supported & remote.FEATURE_VOICE)
        self.tv_takes_volume = bool(supported & remote.FEATURE_VOLUME)
        self.window.volume_label.set_text("" if self.tv_takes_volume else (
            "This TV isn't accepting volume from remotes like this. On the TV: Settings → Remotes & "
            "Accessories → Volume control → CEC, then restart the Chromecast."))

    def volume(self, client, level, maximum, muted):
        if client is self.client and self.tv_takes_volume:
            self.window.volume_label.set_text("Muted" if muted else f"Volume {level} / {maximum}")

    def _ready(self):
        if self.is_connected:
            return True
        if self.settings.get("host") is None:
            self.choose_tv()
        else:
            self.window.toast("Connecting to your TV…")
            if self.client is None:
                self.connect_tv()
        return False

    # ---- Buttons ----

    def _send_key(self, key, direction=remote.PRESS):
        if self.is_connected:
            self._on_network(self.client.send_key, key, direction)

    def press_key(self, key, repeats=False):
        self.release_key()
        if not self._ready():
            return
        self._send_key(key)
        if repeats:
            self.held_key = key
            self.repeat_timer = GLib.timeout_add(400, self._start_repeating)

    def _start_repeating(self):
        self._send_key(self.held_key)
        self.repeat_timer = GLib.timeout_add(110, self._repeat)
        return False

    def _repeat(self):
        self._send_key(self.held_key)
        return True

    def release_key(self):
        self.held_key = 0
        if self.repeat_timer:
            GLib.source_remove(self.repeat_timer)
            self.repeat_timer = 0

    def volume_down(self, key):
        """Volume works like a physical remote: down when pressed, up when released, and the
        Chromecast repeats at its own pace while it's held."""
        if not self._ready():
            return
        if self.settings.get("volume_single_tap"):
            self._send_key(key)
            return
        if self.volume_key:
            self.volume_up(self.volume_key)
        self.volume_key = key
        self._send_key(key, remote.DOWN)
        # Never leave a key held on the TV, even if we miss the release.
        self.stuck_timer = GLib.timeout_add_seconds(STUCK_KEY_SECONDS, self._release_stuck_key)

    def _release_stuck_key(self):
        self.stuck_timer = 0
        self.volume_up(self.volume_key)
        return False

    def volume_up(self, key):
        if not key or self.volume_key != key:
            return
        self.volume_key = 0
        if self.stuck_timer:
            GLib.source_remove(self.stuck_timer)
            self.stuck_timer = 0
        self._send_key(key, remote.UP)

    def _release_everything(self):
        self.release_key()
        self.volume_up(self.volume_key)

    def launch_app(self, link):
        if self._ready():
            self._on_network(self.client.launch_app, link)

    # ---- Voice search ----

    def mic_down(self):
        """Hold to talk and release to send, or click to start and click again to send."""
        if self.voice is not None:
            self.mic_pressed_at = 0
            self._on_network(self.voice.finish)
            return
        if not self._ready():
            return
        if not self.tv_takes_voice:
            self.window.toast("This TV doesn't accept voice search from other remotes")
            return
        self.mic_pressed_at = time.monotonic()

        def show(text, listening):
            on_main(self.window.show_voice, text, listening)

        self.voice = VoiceSession(self.client, Microphone(),
                                  on_listening=lambda: show("Listening…", True),
                                  on_sent=lambda: show("Searching…", False),
                                  on_ended=lambda end: on_main(self._voice_ended, end))
        self.window.show_voice("Starting voice search…", True)
        self._start(self.voice.run())

    def mic_up(self):
        held = self.mic_pressed_at and time.monotonic() - self.mic_pressed_at > HOLD_TO_TALK_SECONDS
        if held and self.voice is not None:
            self._on_network(self.voice.finish)

    def _voice_ended(self, end):
        self.voice = None
        self.window.show_voice(VOICE_HINT, False)
        if end is End.MIC_FAILED:
            self.window.toast("Couldn't use the microphone. Check it in your sound settings.")
        elif end is End.TV_DID_NOT_ANSWER:
            self.window.toast("The TV didn't start voice search. Check that it's on and try again.")

    # ---- Menu ----

    def show_menu(self, anchor):
        menu = Gtk.Menu()

        def add(label, action):
            item = Gtk.MenuItem(label=label)
            item.connect("activate", lambda *_: action())
            menu.append(item)

        add("Choose TV", self.choose_tv)
        add("Pair again", self.start_pairing)
        add("Check for updates", lambda: self.check_for_updates(manual=True))
        add("Volume button mode", self.choose_volume_mode)
        add("Connection log", self.show_log)
        login = Gtk.CheckMenuItem(label="Start at login", active=settings.starts_at_login())
        login.connect("toggled", lambda item: settings.set_start_at_login(item.get_active()))
        menu.append(login)
        add("About", self.show_about)
        menu.append(Gtk.SeparatorMenuItem())
        add("Quit", self.quit)
        menu.attach_to_widget(anchor, None)
        menu.show_all()
        menu.popup_at_widget(anchor, Gdk.Gravity.SOUTH_EAST, Gdk.Gravity.NORTH_EAST, None)

    def _dialog(self, title, *buttons):
        """buttons: (label, response) pairs, the last one being the default."""
        dialog = Gtk.Dialog(title=title, transient_for=self.window, modal=True)
        for label, response in buttons:
            dialog.add_button(label, response)
        dialog.set_default_response(buttons[-1][1])
        area = dialog.get_content_area()
        area.set_property("margin", 14)
        area.set_spacing(10)
        return dialog, area

    @staticmethod
    def _text(text):
        return Gtk.Label(label=text, wrap=True, max_width_chars=44, xalign=0)

    def _message(self, title, text):
        dialog, area = self._dialog(title, ("OK", Gtk.ResponseType.OK))
        area.add(self._text(text))
        dialog.connect("response", lambda d, _r: d.destroy())
        dialog.show_all()

    def show_about(self):
        self._message(f"{APP_NAME} {version()}",
                      "A remote for Chromecast with Google TV and other Google TV / Android TV "
                      "devices. This computer and the TV must be on the same network.\n\n"
                      "Hover over a button to see its keyboard shortcut.\n\n"
                      f"Updates: github.com/{UPDATE_REPO}")

    def choose_volume_mode(self):
        dialog, area = self._dialog("Volume button mode", ("Close", Gtk.ResponseType.CLOSE))
        hold = Gtk.RadioButton(label="Press and release (like the physical remote)")
        tap = Gtk.RadioButton(label="Single tap (one press per click, holding does nothing extra)",
                              group=hold)
        (tap if self.settings.get("volume_single_tap") else hold).set_active(True)
        tap.connect("toggled", lambda b: self.settings.set(volume_single_tap=b.get_active()))
        area.add(hold)
        area.add(tap)
        dialog.connect("response", lambda d, _r: d.destroy())
        dialog.show_all()

    def show_log(self):
        dialog, area = self._dialog("Connection log", ("Clear", 1), ("Copy", 2),
                                    ("Close", Gtk.ResponseType.CLOSE))
        view = Gtk.TextView(editable=False, monospace=True, cursor_visible=False)
        view.get_buffer().set_text(log.dump())
        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.set_size_request(620, 380)
        scroller.add(view)
        area.add(scroller)

        def respond(d, response):
            if response == 1:
                log.clear()
                view.get_buffer().set_text(log.dump())
            elif response == 2:
                clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
                clipboard.set_text(f"{APP_NAME} {version()} on Debian\n{log.dump()}", -1)
                clipboard.store()
            else:
                d.destroy()

        dialog.connect("response", respond)
        dialog.show_all()

    # ---- Choosing a TV ----

    def choose_tv(self):
        if self.picker is not None:
            self.picker.present()
            return
        dialog, area = self._dialog("Choose your TV", ("Enter IP address", 1),
                                    ("Cancel", Gtk.ResponseType.CANCEL))
        self.picker = dialog
        searching = Gtk.Box(spacing=8)
        searching.add(Gtk.Spinner(active=True))
        status = self._text("Searching for TVs on your network…")
        searching.add(status)
        area.add(searching)
        tvs = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, activate_on_single_click=True)
        tvs.set_size_request(320, 140)
        area.add(tvs)
        found = {}

        def add_tv(name, host):
            if self.picker is not dialog or host in found.values():
                return
            text = Gtk.Label(xalign=0, margin=8)
            text.set_markup(f"<b>{GLib.markup_escape_text(name)}</b>\n"
                            f"<small>{GLib.markup_escape_text(host)}</small>")
            row = Gtk.ListBoxRow()
            row.add(text)
            row.show_all()
            tvs.add(row)
            found[row] = host
            row.tv_name = name

        def pick(_list, row):
            finish()
            self._use_tv(row.tv_name, found[row])

        def finish():
            discovery.stop()
            self.picker = None
            dialog.destroy()

        def respond(_dialog, response):
            finish()
            if response == 1:
                self._ask_for_address()

        discovery = TvDiscovery(
            lambda name, host: on_main(add_tv, name, host),
            lambda message: on_main(status.set_text, f"Couldn't search the network: {message}"))
        tvs.connect("row-activated", pick)
        dialog.connect("response", respond)
        dialog.show_all()
        discovery.start()

    def _ask_for_address(self):
        dialog, area = self._dialog("TV's IP address", ("Cancel", Gtk.ResponseType.CANCEL),
                                    ("Connect", Gtk.ResponseType.OK))
        area.add(self._text("On the TV: Settings → Network & Internet → your network."))
        entry = Gtk.Entry(text=self.settings.get("host") or "", placeholder_text="192.168.1.50",
                          activates_default=True)
        area.add(entry)

        def respond(d, response):
            host = entry.get_text().strip()
            d.destroy()
            if response == Gtk.ResponseType.OK and host:
                self._use_tv(host, host)

        dialog.connect("response", respond)
        dialog.show_all()

    def _use_tv(self, name, host):
        self.settings.set(name=name, host=host)
        self.told_unreachable = False
        self.window.volume_label.set_text("")
        self.connect_tv()

    # ---- Pairing ----

    def start_pairing(self):
        host = self.settings.get("host")
        if host is None:
            self.choose_tv()
            return
        if self.pairing:
            return
        self._disconnect_tv()
        self.pairing = True
        client = PairingClient(host, self.identity, socket.gethostname())
        dialog, area = self._dialog("Pair with your TV", ("Cancel", Gtk.ResponseType.CANCEL),
                                    ("Pair", Gtk.ResponseType.OK))
        message = self._text("Asking the TV for a code…")
        area.add(message)
        entry = Gtk.Entry(placeholder_text="Code on your TV", max_length=6, activates_default=True,
                          sensitive=False, xalign=0.5)
        area.add(entry)
        dialog.set_response_sensitive(Gtk.ResponseType.OK, False)

        def finish():
            self.pairing = False
            self._start(client.close())
            dialog.destroy()

        def ready(on):
            entry.set_sensitive(on)
            dialog.set_response_sensitive(Gtk.ResponseType.OK, on)
            if on:
                entry.grab_focus()

        def started(_result, error):
            if not self.pairing:
                self._start(client.close())  # cancelled while the TV was answering
            elif error:
                finish()
                self._pairing_failed("Couldn't start pairing", error)
            else:
                message.set_text("Type the 6-character code shown on the TV screen.")
                ready(True)

        def paired(_result, error):
            if not self.pairing:
                return
            if isinstance(error, WrongCode):
                message.set_text(f"{error}. Try again.")
                ready(True)
            elif error:
                finish()
                self._pairing_failed("Pairing failed", error)
            else:
                finish()
                self.settings.set(paired_host=host)
                self.window.toast("Paired")
                self.connect_tv()

        def respond(_dialog, response):
            if response == Gtk.ResponseType.OK:
                ready(False)
                self._start(client.finish(entry.get_text()), paired)
            else:
                finish()

        dialog.connect("response", respond)
        dialog.show_all()
        self._start(client.start(), started)

    def _pairing_failed(self, title, error):
        self._message(title, f"{describe(error)}\n\nMake sure this computer and the TV are on the "
                             "same network and the TV is on.")

    # ---- Updates ----

    def check_for_updates(self, manual):
        current = version()

        def work():
            try:
                update = updates.check(UPDATE_REPO, current)
            except Exception as e:
                if manual:
                    on_main(self.window.toast, f"Couldn't check for updates: {describe(e)}")
                return
            on_main(self._update_checked, update, current, manual)

        threading.Thread(target=work, name="updates", daemon=True).start()

    def _update_checked(self, update, current, manual):
        self.settings.set(last_update_check=int(time.time()))
        if update is None:
            if manual:
                self.window.toast(f"You're up to date ({current})")
            return
        if not manual and (self.settings.get("skipped_version") == update.version
                           or not self.window.get_visible()):
            return
        dialog, area = self._dialog("Update available", ("Skip this version", 1),
                                    ("Later", Gtk.ResponseType.CANCEL),
                                    ("Download", Gtk.ResponseType.OK))
        area.add(self._text(f"{APP_NAME} {update.version} is out. The new package will download in "
                            "your browser. Install it over this version."))

        def respond(d, response):
            d.destroy()
            if response == 1:
                self.settings.set(skipped_version=update.version)
            elif response == Gtk.ResponseType.OK:
                Gtk.show_uri_on_window(self.window, update.url, Gdk.CURRENT_TIME)

        dialog.connect("response", respond)
        dialog.show_all()
