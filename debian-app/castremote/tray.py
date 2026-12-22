"""The taskbar (system tray) icon.

Speaks the StatusNotifierItem protocol directly, because the usual AppIndicator library can
only open a menu: here a plain click has to open the remote. Panels that only know the older
X11 tray get a Gtk.StatusIcon instead.
"""
from __future__ import annotations

import os

from gi.repository import Gdk, Gio, GLib, Gtk

from . import APP_NAME, PROGRAM, log

WATCHER = "org.kde.StatusNotifierWatcher"
ITEM_PATH = "/StatusNotifierItem"
MENU_PATH = "/MenuBar"

ITEM_XML = """<node><interface name="org.kde.StatusNotifierItem">
<property name="Category" type="s" access="read"/>
<property name="Id" type="s" access="read"/>
<property name="Title" type="s" access="read"/>
<property name="Status" type="s" access="read"/>
<property name="IconName" type="s" access="read"/>
<property name="ItemIsMenu" type="b" access="read"/>
<property name="Menu" type="o" access="read"/>
<property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
<method name="Activate"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
<method name="SecondaryActivate"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
<method name="ContextMenu"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
<method name="Scroll"><arg name="delta" type="i" direction="in"/><arg name="orientation" type="s" direction="in"/></method>
<method name="ProvideXdgActivationToken"><arg name="token" type="s" direction="in"/></method>
</interface></node>"""

MENU_XML = """<node><interface name="com.canonical.dbusmenu">
<property name="Version" type="u" access="read"/>
<property name="TextDirection" type="s" access="read"/>
<property name="Status" type="s" access="read"/>
<property name="IconThemePath" type="as" access="read"/>
<method name="GetLayout"><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
<arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/></method>
<method name="GetGroupProperties"><arg type="ai" direction="in"/><arg type="as" direction="in"/>
<arg type="a(ia{sv})" direction="out"/></method>
<method name="GetProperty"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/></method>
<method name="Event"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/><arg type="u" direction="in"/></method>
<method name="EventGroup"><arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/></method>
<method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
<method name="AboutToShowGroup"><arg type="ai" direction="in"/><arg type="ai" direction="out"/><arg type="ai" direction="out"/></method>
</interface></node>"""


class Tray:
    """on_activate(x, y, token) runs on a click; `items` is the right-click menu's (label, action)
    pairs; on_available(bool) tells whether a panel is showing the icon."""

    def __init__(self, connection: Gio.DBusConnection, on_activate, items, on_available):
        self._connection = connection
        self._on_activate = on_activate
        self._items = items
        self._on_available = on_available
        self._token = None
        self._status_icon = None
        self.available = False

        self._name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
        self._register(ITEM_PATH, ITEM_XML, self._item_call, {
            "Category": GLib.Variant("s", "ApplicationStatus"),
            "Id": GLib.Variant("s", PROGRAM),
            "Title": GLib.Variant("s", APP_NAME),
            "Status": GLib.Variant("s", "Active"),
            "IconName": GLib.Variant("s", PROGRAM),
            "ItemIsMenu": GLib.Variant("b", False),
            "Menu": GLib.Variant("o", MENU_PATH),
            "ToolTip": GLib.Variant("(sa(iiay)ss)", (PROGRAM, [], APP_NAME, "")),
        })
        self._register(MENU_PATH, MENU_XML, self._menu_call, {
            "Version": GLib.Variant("u", 3),
            "TextDirection": GLib.Variant("s", "ltr"),
            "Status": GLib.Variant("s", "normal"),
            "IconThemePath": GLib.Variant("as", []),
        })
        Gio.bus_own_name_on_connection(connection, self._name, Gio.BusNameOwnerFlags.NONE, None, None)
        # The panel may start after us, or restart.
        Gio.bus_watch_name_on_connection(connection, WATCHER, Gio.BusNameWatcherFlags.NONE,
                                         self._watcher_appeared, self._watcher_vanished)

    def _register(self, path, xml, on_call, properties):
        interface = Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0]
        self._connection.register_object(path, interface, on_call,
                                         lambda _c, _s, _p, _i, name: properties.get(name), None)

    # ---- StatusNotifierItem ----

    def _watcher_appeared(self, connection, _name, _owner):
        connection.call(WATCHER, "/StatusNotifierWatcher", WATCHER, "RegisterStatusNotifierItem",
                        GLib.Variant("(s)", (self._name,)), None, Gio.DBusCallFlags.NONE, -1, None,
                        self._registered)

    def _registered(self, connection, result):
        try:
            connection.call_finish(result)
        except GLib.Error as e:
            log.add(f"tray icon refused: {e.message}")
            return
        if self._status_icon is not None:
            self._status_icon.set_visible(False)
            self._status_icon = None
        self._set_available(True)

    def _watcher_vanished(self, _connection, _name):
        self._set_available(False)
        if self._status_icon is None and "X11" in type(Gdk.Display.get_default()).__name__:
            self._add_status_icon()

    def _set_available(self, available):
        if available != self.available:
            self.available = available
            self._on_available(available)

    def _item_call(self, _connection, _sender, _path, _interface, method, parameters, invocation):
        invocation.return_value(None)
        if method in ("Activate", "SecondaryActivate"):
            x, y = parameters.unpack()
            token, self._token = self._token, None
            self._on_activate(x, y, token)
        elif method == "ProvideXdgActivationToken":
            self._token = parameters.unpack()[0]
        elif method == "ContextMenu":
            self._popup_menu()

    # ---- Its menu (com.canonical.dbusmenu) ----

    def _menu_properties(self, item):
        if item == 0:
            return {"children-display": GLib.Variant("s", "submenu")}
        return {"label": GLib.Variant("s", self._items[item - 1][0]),
                "enabled": GLib.Variant("b", True), "visible": GLib.Variant("b", True)}

    def _menu_event(self, item, event):
        if event == "clicked" and 1 <= item <= len(self._items):
            self._items[item - 1][1]()

    def _menu_call(self, _connection, _sender, _path, _interface, method, parameters, invocation):
        arguments = parameters.unpack()
        reply = None
        if method == "GetLayout":
            parent, depth = arguments[0], arguments[1]
            children = []
            if parent == 0 and depth != 0:
                children = [GLib.Variant("(ia{sv}av)", (i, self._menu_properties(i), []))
                            for i in range(1, len(self._items) + 1)]
            known = 0 <= parent <= len(self._items)
            layout = (parent, self._menu_properties(parent) if known else {}, children)
            reply = GLib.Variant("(u(ia{sv}av))", (1, layout))
        elif method == "GetGroupProperties":
            wanted = arguments[0] or range(len(self._items) + 1)
            reply = GLib.Variant("(a(ia{sv}))", ([(i, self._menu_properties(i)) for i in wanted
                                                  if 0 <= i <= len(self._items)],))
        elif method == "GetProperty":
            item, name = arguments
            value = self._menu_properties(item).get(name) if 0 <= item <= len(self._items) else None
            if value is None:
                invocation.return_dbus_error("com.canonical.dbusmenu.Error", "No such property")
                return
            reply = GLib.Variant("(v)", (value,))
        elif method == "EventGroup":
            reply = GLib.Variant("(ai)", ([],))
        elif method == "AboutToShow":
            reply = GLib.Variant("(b)", (False,))
        elif method == "AboutToShowGroup":
            reply = GLib.Variant("(aiai)", ([], []))
        invocation.return_value(reply)
        if method == "Event":
            self._menu_event(arguments[0], arguments[1])
        elif method == "EventGroup":
            for item, event, _data, _time in arguments[0]:
                self._menu_event(item, event)

    # ---- Older X11 trays ----

    def _add_status_icon(self):
        icon = Gtk.StatusIcon.new_from_icon_name(PROGRAM)
        icon.set_title(APP_NAME)
        icon.set_tooltip_text(APP_NAME)

        def activate(_icon):
            placed, _screen, area, _orientation = icon.get_geometry()
            self._on_activate(area.x if placed else 0, area.y if placed else 0, None)

        icon.connect("activate", activate)
        icon.connect("popup-menu", lambda *_: self._popup_menu())
        icon.connect("notify::embedded", lambda *_: self._set_available(icon.is_embedded()))
        self._status_icon = icon

    def _popup_menu(self):
        self._menu = Gtk.Menu()
        for label, action in self._items:
            item = Gtk.MenuItem(label=label)
            item.connect("activate", lambda _item, act=action: act())
            self._menu.append(item)
        self._menu.show_all()
        self._menu.popup_at_pointer(None)
