"""Stand-in D-Bus peers for the tray bridge test. Runs with the system Python, which has gi.

tray_peer.py watcher <bus-address>   the desktop's tray host: prints each registered item name
tray_peer.py item <bus-address>      an app with a tray icon: prints each Activate call; a line on
                                     stdin makes it emit the NewStatus signal
"""

import sys

from gi.repository import Gio, GLib

ITEM_NAME = "org.freedesktop.StatusNotifierItem-7-1"
WATCHER_NAME = "org.kde.StatusNotifierWatcher"
WATCHER_XML = """<node><interface name="org.kde.StatusNotifierWatcher">
<method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method>
</interface></node>"""
ITEM_XML = """<node><interface name="org.kde.StatusNotifierItem">
<property name="Title" type="s" access="read"/>
<method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
<signal name="NewStatus"><arg type="s"/></signal>
</interface></node>"""


def say(text: str) -> None:
    print(text, flush=True)


def on_call(connection, sender, path, interface, method, parameters, invocation) -> None:
    say(f"{method} {' '.join(str(value) for value in parameters.unpack())}")
    invocation.return_value(None)


def on_get(connection, sender, path, interface, property_name) -> GLib.Variant:
    return GLib.Variant("s", "fake title")


def main() -> None:
    role, bus_address = sys.argv[1], sys.argv[2]
    bus = Gio.DBusConnection.new_for_address_sync(
        bus_address,
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
        | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None,
        None,
    )
    xml, path, name = (
        (WATCHER_XML, "/StatusNotifierWatcher", WATCHER_NAME)
        if role == "watcher"
        else (ITEM_XML, "/StatusNotifierItem", ITEM_NAME)
    )
    bus.register_object(path, Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0], on_call, on_get, None)

    def on_name_acquired(*_) -> None:
        if role == "item":
            bus.call_sync(
                WATCHER_NAME,
                "/StatusNotifierWatcher",
                WATCHER_NAME,
                "RegisterStatusNotifierItem",
                GLib.Variant("(s)", (ITEM_NAME,)),
                None,
                Gio.DBusCallFlags.NONE,
                5000,
                None,
            )
        say("ready")

    def on_stdin(*_) -> bool:
        if not sys.stdin.readline():
            return False
        bus.emit_signal(
            None, path, "org.kde.StatusNotifierItem", "NewStatus", GLib.Variant("(s)", ("Active",))
        )
        return True

    Gio.bus_own_name_on_connection(bus, name, Gio.BusNameOwnerFlags.NONE, on_name_acquired, None)
    GLib.io_add_watch(sys.stdin, GLib.IO_IN, on_stdin)
    GLib.MainLoop().run()


if __name__ == "__main__":
    main()
