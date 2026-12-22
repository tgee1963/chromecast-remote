"""The remote itself: a small window drawn like the phone app."""
from __future__ import annotations

from pathlib import Path

from gi.repository import Gdk, Gtk, GLib

from . import APP_NAME, remote
from .widgets import Dpad, HoldButton, icon_image, is_left_press

VOICE_HINT = "Hold the mic and speak, or click it"
YOUTUBE = "https://www.youtube.com"
NETFLIX = "https://www.netflix.com/title"

DPAD_KEYS = {
    "Up": remote.KEY_DPAD_UP, "Down": remote.KEY_DPAD_DOWN,
    "Left": remote.KEY_DPAD_LEFT, "Right": remote.KEY_DPAD_RIGHT,
    "Return": remote.KEY_DPAD_CENTER, "KP_Enter": remote.KEY_DPAD_CENTER,
}


class RemoteWindow(Gtk.ApplicationWindow):
    """Draws the controls and passes every press to `controller`."""

    def __init__(self, application, controller):
        super().__init__(application=application, title=APP_NAME, resizable=False, decorated=False,
                         icon_name="cast-remote")
        self.controller = controller
        self._held_keys = {}  # keyboard key -> what to do when it comes up
        self._shortcuts = {}
        self._toast_timer = 0

        provider = Gtk.CssProvider()
        provider.load_from_path(str(Path(__file__).with_name("style.css")))
        Gtk.StyleContext.add_provider_for_screen(
            self.get_screen(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        style = self.get_style_context()
        style.add_class("remote")
        visual = self.get_screen().get_rgba_visual()
        if visual is not None and self.get_screen().is_composited():
            self.set_visual(visual)
            style.add_class("floating")  # rounded, like a real remote

        self.add(self._build())
        self.connect("key-press-event", self._key_pressed)
        self.connect("key-release-event", self._key_released)
        self.connect("focus-out-event", lambda *_: self.release_keyboard())
        self.connect("unmap", lambda *_: self.release_keyboard())

    # ---- Layout ----

    def _build(self) -> Gtk.Widget:
        c = self.controller
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        body.get_style_context().add_class("remote-body")
        body.pack_start(self._header(), False, False, 0)

        def key(label, shortcut, icon, code, names, style="round"):
            return self._button(label, shortcut, style, icon_image(icon), names,
                                lambda: c.press_key(code), c.release_key)

        def volume(label, shortcut, icon, code, names):
            return self._button(label, shortcut, "round", icon_image(icon), names,
                                lambda: c.volume_down(code), lambda: c.volume_up(code))

        def app(label, shortcut, style, link, names):
            button = self._button(label, shortcut, "app", Gtk.Label(label=label), names,
                                  lambda: c.launch_app(link), lambda: None)
            button.get_style_context().add_class(style)
            button.set_halign(Gtk.Align.FILL)
            return button

        self.mic = self._button("Voice search", "V", "round", icon_image("mic"), ("v",),
                                c.mic_down, c.mic_up)
        self._row(body, 6, key("Power", "P", "power", remote.KEY_POWER, ("p",), "power"), self.mic,
                  key("Input", "I", "input", remote.KEY_TV_INPUT, ("i",)))
        self.voice_label = self._hint(body, VOICE_HINT)

        self.dpad = Dpad(236)
        self.dpad.connect("down", lambda _w, code: c.press_key(code, code != remote.KEY_DPAD_CENTER))
        self.dpad.connect("up", lambda _w, _code: c.release_key())
        for name, code in DPAD_KEYS.items():
            self._shortcuts[name] = (lambda code=code: self._dpad_key(code), self._dpad_key_up)
        body.pack_start(self.dpad, False, False, 8)

        self._row(body, 10,
                  key("Back", "Backspace", "back", remote.KEY_BACK, ("BackSpace", "Escape")),
                  key("Home", "H", "home", remote.KEY_HOME, ("h", "Home")),
                  key("Play or pause", "Space", "play-pause", remote.KEY_PLAY_PAUSE, ("space",)))
        self._row(body, 14,
                  volume("Volume down", "−", "volume-down", remote.KEY_VOLUME_DOWN,
                         ("minus", "KP_Subtract")),
                  key("Mute", "M", "volume-off", remote.KEY_VOLUME_MUTE, ("m",)),
                  volume("Volume up", "+", "volume-up", remote.KEY_VOLUME_UP,
                         ("plus", "equal", "KP_Add")))
        self.volume_label = self._hint(body, "")
        apps = Gtk.Box(spacing=12, homogeneous=True, margin_top=8)
        apps.add(app("YouTube", "Y", "youtube", YOUTUBE, ("y",)))
        apps.add(app("NETFLIX", "N", "netflix", NETFLIX, ("n",)))
        body.pack_start(apps, False, False, 0)

        self._toast = Gtk.Label(wrap=True, max_width_chars=30, justify=Gtk.Justification.CENTER,
                                halign=Gtk.Align.CENTER, valign=Gtk.Align.END, margin=14,
                                no_show_all=True)
        self._toast.get_style_context().add_class("toast")
        overlay = Gtk.Overlay()
        overlay.add(body)
        overlay.add_overlay(self._toast)
        overlay.set_overlay_pass_through(self._toast, True)

        # Drag the remote by any spot that isn't a button.
        surface = Gtk.EventBox(visible_window=False)
        surface.add(overlay)
        surface.connect("button-press-event", self._drag)
        return surface

    def _header(self) -> Gtk.Widget:
        header = Gtk.Box(spacing=2)
        self._dot = Gtk.Label(label="●")
        self._dot.get_style_context().add_class("dot")
        self._device = Gtk.Label(label="Choose a TV", ellipsize=3, xalign=0)
        self._device.get_style_context().add_class("device")
        name = Gtk.Box(spacing=8)
        name.add(self._dot)
        name.add(self._device)
        choose = self._flat_button(name, "Choose TV")
        choose.connect("clicked", lambda *_: self.controller.choose_tv())
        header.pack_start(choose, False, False, 0)
        close = self._flat_button(Gtk.Label(label="✕"), "Close")
        close.connect("clicked", lambda *_: self.close())
        header.pack_end(close, False, False, 0)
        menu = self._flat_button(Gtk.Label(label="⋮"), "Menu")
        menu.connect("clicked", self.controller.show_menu)
        header.pack_end(menu, False, False, 0)
        return header

    @staticmethod
    def _flat_button(child, label) -> Gtk.Button:
        button = Gtk.Button(can_focus=False, relief=Gtk.ReliefStyle.NONE, tooltip_text=label)
        button.add(child)
        button.get_style_context().add_class("plain")
        button.get_accessible().set_name(label)
        return button

    def _button(self, label, shortcut, style, child, key_names, down, up) -> HoldButton:
        button = HoldButton(label, shortcut, style, child)
        button.connect("down", lambda _b: down())
        button.connect("up", lambda _b: up())

        def key_down():
            button.get_style_context().add_class("held")
            down()

        def key_up():
            button.get_style_context().remove_class("held")
            up()

        for name in key_names:
            self._shortcuts[name] = (key_down, key_up)
        return button

    @staticmethod
    def _row(body, top, left, middle, right) -> None:
        row = Gtk.Box(margin_top=top, margin_start=12, margin_end=12)
        row.pack_start(left, False, False, 0)
        row.set_center_widget(middle)
        row.pack_end(right, False, False, 0)
        body.pack_start(row, False, False, 0)

    @staticmethod
    def _hint(body, text) -> Gtk.Label:
        label = Gtk.Label(label=text, wrap=True, max_width_chars=34, margin_top=6,
                          justify=Gtk.Justification.CENTER)
        label.get_style_context().add_class("hint")
        body.pack_start(label, False, False, 0)
        return label

    def _drag(self, _widget, event):
        if is_left_press(event):
            self.begin_move_drag(event.button, int(event.x_root), int(event.y_root), event.time)
        return False

    # ---- What it shows ----

    def show_status(self, name: str, connected: bool) -> None:
        self._device.set_text(name)
        style = self._dot.get_style_context()
        (style.add_class if connected else style.remove_class)("connected")
        self._dot.set_tooltip_text("Connected" if connected else "Not connected")

    def show_voice(self, text: str, listening: bool) -> None:
        self.voice_label.set_text(text)
        style = self.mic.get_style_context()
        (style.add_class if listening else style.remove_class)("listening")

    def toast(self, text: str) -> None:
        self._toast.set_text(text)
        self._toast.show()
        if self._toast_timer:
            GLib.source_remove(self._toast_timer)

        def hide():
            self._toast_timer = 0
            self._toast.hide()
            return False

        self._toast_timer = GLib.timeout_add(max(2500, 60 * len(text)), hide)

    # ---- Keyboard ----

    def _key_pressed(self, _widget, event):
        modifiers = event.state & Gtk.accelerator_get_default_mod_mask()
        if modifiers & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.MOD1_MASK):
            if modifiers == Gdk.ModifierType.CONTROL_MASK and event.keyval in (Gdk.KEY_w, Gdk.KEY_W):
                self.close()
                return True
            return False
        action = self._shortcuts.get(Gdk.keyval_name(Gdk.keyval_to_lower(event.keyval)))
        if action is None:
            return False
        if event.hardware_keycode not in self._held_keys:  # ignore the keyboard's own repeat
            down, up = action
            self.release_keyboard()
            self._held_keys[event.hardware_keycode] = up
            down()
        return True

    def _key_released(self, _widget, event):
        up = self._held_keys.pop(event.hardware_keycode, None)
        if up is not None:
            up()
        return up is not None

    def release_keyboard(self) -> None:
        held, self._held_keys = self._held_keys, {}
        for up in held.values():
            up()

    def _dpad_key(self, code):
        self.dpad.light(code)
        self.controller.press_key(code, code != remote.KEY_DPAD_CENTER)

    def _dpad_key_up(self):
        self.dpad.light(0)
        self.controller.release_key()
