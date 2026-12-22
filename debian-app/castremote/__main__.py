import signal
import sys

from gi.repository import GLib

from . import APP_NAME, PROGRAM


def main() -> int:
    # Panels match the window to its launcher by this name.
    GLib.set_prgname(PROGRAM)
    GLib.set_application_name(APP_NAME)
    from .app import CastRemote
    app = CastRemote()
    for number in (signal.SIGINT, signal.SIGTERM):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, number, app.quit)
    return app.run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
