"""The remote's buttons and its directional pad."""
from __future__ import annotations

import math

import cairo
from gi.repository import Atk, Gdk, GdkPixbuf, GLib, GObject, Gtk

from . import remote

TEXT = "#E6E9EE"

# The phone app's icons, as SVG paths on a 24x24 grid.
ICONS = {
    "back": "M20,11H7.83l5.59,-5.59L12,4l-8,8 8,8 1.41,-1.41L7.83,13H20v-2z",
    "home": "M10,20v-6h4v6h5v-8h3L12,3 2,12h3v8z",
    "input": "M21,3.01H3c-1.1,0 -2,0.9 -2,2V9h2V4.99h18v14.03H3V15H1v4.01c0,1.1 0.9,1.98 2,1.98h18c1.1,0 2,-0.88 2,-1.98v-14c0,-1.11 -0.9,-2 -2,-2zM11,16l4,-4 -4,-4v3H1v2h10v3z",
    "mic": "M12,14c1.66,0 3,-1.34 3,-3V5c0,-1.66 -1.34,-3 -3,-3S9,3.34 9,5v6c0,1.66 1.34,3 3,3zM17,11c0,2.76 -2.24,5 -5,5s-5,-2.24 -5,-5H5c0,3.53 2.61,6.43 6,6.92V21h2v-3.08c3.39,-0.49 6,-3.39 6,-6.92h-2z",
    "play-pause": "M3,5v14l9,-7zM14,5h2.5v14H14zM18.5,5H21v14h-2.5z",
    "power": "M13,3h-2v10h2L13,3zM17.83,5.17l-1.42,1.42C17.99,7.86 19,9.81 19,12c0,3.87 -3.13,7 -7,7s-7,-3.13 -7,-7c0,-2.19 1.01,-4.14 2.58,-5.42L6.17,5.17C4.23,6.82 3,9.26 3,12c0,4.97 4.03,9 9,9s9,-4.03 9,-9c0,-2.74 -1.23,-5.18 -3.17,-6.83z",
    "volume-down": "M18.5,12c0,-1.77 -1.02,-3.29 -2.5,-4.03v8.05c1.48,-0.73 2.5,-2.25 2.5,-4.02zM5,9v6h4l5,5V4L9,9H5z",
    "volume-off": "M16.5,12c0,-1.77 -1.02,-3.29 -2.5,-4.03v2.21l2.45,2.45c0.03,-0.2 0.05,-0.41 0.05,-0.63zM19,12c0,0.94 -0.2,1.82 -0.54,2.64l1.51,1.51C20.63,14.91 21,13.5 21,12c0,-4.28 -2.99,-7.86 -7,-8.77v2.06c2.89,0.86 5,3.54 5,6.71zM4.27,3L3,4.27 7.73,9H3v6h4l5,5v-6.73l4.25,4.25c-0.67,0.52 -1.42,0.93 -2.25,1.18v2.06c1.38,-0.31 2.63,-0.95 3.69,-1.81L19.73,21 21,19.73l-9,-9L4.27,3zM12,4L9.91,6.09 12,8.18V4z",
    "volume-up": "M3,9v6h4l5,5V4L7,9H3zM16.5,12c0,-1.77 -1.02,-3.29 -2.5,-4.03v8.05c1.48,-0.73 2.5,-2.25 2.5,-4.02zM14,3.23v2.06c2.89,0.86 5,3.54 5,6.71s-2.11,5.85 -5,6.71v2.06c4.01,-0.91 7,-4.49 7,-8.77s-2.99,-7.86 -7,-8.77z",
}


def icon_image(name: str, size: int = 24) -> Gtk.Image:
    image = Gtk.Image()

    def render(*_):
        scale = image.get_scale_factor()
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size * scale}" height="{size * scale}" '
               f'viewBox="0 0 24 24"><path fill="{TEXT}" d="{ICONS[name]}"/></svg>')
        loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
        loader.write(svg.encode())
        loader.close()
        image.set_from_surface(Gdk.cairo_surface_create_from_pixbuf(loader.get_pixbuf(), scale, None))

    image.connect("notify::scale-factor", render)
    render()
    return image


def is_left_press(event) -> bool:
    # A double click also sends extra "2BUTTON_PRESS" events, which aren't presses of their own.
    return event.type == Gdk.EventType.BUTTON_PRESS and event.button == Gdk.BUTTON_PRIMARY


class HoldButton(Gtk.Button):
    """A button that reports going down and coming back up, like one on a physical remote."""

    __gsignals__ = {
        "down": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "up": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self, label: str, shortcut: str, style: str, child: Gtk.Widget):
        super().__init__(can_focus=False, relief=Gtk.ReliefStyle.NONE, halign=Gtk.Align.CENTER,
                         tooltip_text=f"{label} ({shortcut})")
        self.add(child)
        self.get_style_context().add_class(style)
        self.get_accessible().set_name(label)
        self._held = self._pointer_click = False
        self.connect("button-press-event", self._pressed)
        self.connect("button-release-event", self._released)
        self.connect("clicked", self._clicked)
        self.connect("unmap", lambda *_: self.release())

    def _pressed(self, _widget, event):
        if is_left_press(event) and not self._held:
            self._held = self._pointer_click = True
            self.emit("down")
        return False

    def _released(self, _widget, event):
        if event.button == Gdk.BUTTON_PRIMARY:
            self.release()
            GLib.idle_add(self._forget_pointer)  # after the "clicked" that may follow
        return False

    def _forget_pointer(self):
        self._pointer_click = self._held
        return False

    def release(self):
        if self._held:
            self._held = False
            self.emit("up")

    def _clicked(self, _widget):
        # Screen readers click without a pointer press.
        if not self._pointer_click:
            self.emit("down")
            self.emit("up")


class Dpad(Gtk.DrawingArea):
    """Round directional pad with a center OK button, like the Chromecast remote."""

    __gsignals__ = {
        "down": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
        "up": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
    }
    ARC_START = {remote.KEY_DPAD_RIGHT: -45, remote.KEY_DPAD_DOWN: 45,
                 remote.KEY_DPAD_LEFT: 135, remote.KEY_DPAD_UP: 225}

    def __init__(self, size: int):
        super().__init__(halign=Gtk.Align.CENTER)
        self.set_size_request(size, size)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK)
        accessible = self.get_accessible()
        accessible.set_name("Directional pad")
        accessible.set_role(Atk.Role.PANEL)
        self._held = 0
        self._lit = 0
        self.connect("draw", self._draw)
        self.connect("button-press-event", self._pressed)
        self.connect("button-release-event", self._released)
        self.connect("unmap", lambda *_: self._release())

    def light(self, key: int) -> None:
        """Show a direction as pressed; 0 for none."""
        self._lit = key
        self.queue_draw()

    def _radii(self):
        outer = min(self.get_allocated_width(), self.get_allocated_height()) / 2 - 1
        return outer, outer * 0.42

    def key_at(self, x: float, y: float) -> int:
        outer, inner = self._radii()
        dx, dy = x - self.get_allocated_width() / 2, y - self.get_allocated_height() / 2
        distance = math.hypot(dx, dy)
        if distance > outer:
            return 0
        if distance < inner:
            return remote.KEY_DPAD_CENTER
        if abs(dx) > abs(dy):
            return remote.KEY_DPAD_RIGHT if dx > 0 else remote.KEY_DPAD_LEFT
        return remote.KEY_DPAD_DOWN if dy > 0 else remote.KEY_DPAD_UP

    def _pressed(self, _widget, event):
        key = self.key_at(event.x, event.y)
        if not key:
            return False
        if is_left_press(event) and not self._held:
            self._held = key
            self.light(key)
            self.emit("down", key)
        return True

    def _released(self, _widget, event):
        if event.button == Gdk.BUTTON_PRIMARY:
            self._release()
        return False

    def _release(self):
        if self._held:
            key, self._held = self._held, 0
            self.light(0)
            self.emit("up", key)

    def _draw(self, _widget, c: cairo.Context):
        cx, cy = self.get_allocated_width() / 2, self.get_allocated_height() / 2
        outer, inner = self._radii()

        def circle(x, y, radius, color):
            c.set_source_rgb(*(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))
            c.arc(x, y, radius, 0, 2 * math.pi)
            c.fill()

        ring, center, highlight, dot = "#2B2F36", "#3C424B", "#4F5866", "#B8C0CC"
        circle(cx, cy, outer, ring)
        if self._lit in self.ARC_START:
            start = math.radians(self.ARC_START[self._lit])
            c.set_source_rgb(0x4F / 255, 0x58 / 255, 0x66 / 255)
            c.move_to(cx, cy)
            c.arc(cx, cy, outer, start, start + math.pi / 2)
            c.fill()
        circle(cx, cy, inner + 5, ring)
        circle(cx, cy, inner, highlight if self._lit == remote.KEY_DPAD_CENTER else center)
        d = (outer + inner) / 2
        for x, y in ((cx, cy - d), (cx, cy + d), (cx - d, cy), (cx + d, cy)):
            circle(x, y, outer * 0.035, dot)
        return False
