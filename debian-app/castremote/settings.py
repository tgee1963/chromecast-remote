"""Saved choices, and the start-at-login entry."""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import APP_NAME, PROGRAM


def _xdg(variable: str, fallback: str) -> Path:
    value = os.environ.get(variable, "")
    return Path(value) if value.startswith("/") else Path.home() / fallback


CONFIG_HOME = _xdg("XDG_CONFIG_HOME", ".config")
DATA_DIR = _xdg("XDG_DATA_HOME", ".local/share") / PROGRAM
AUTOSTART = CONFIG_HOME / "autostart" / f"{PROGRAM}.desktop"


class Settings:
    def __init__(self, path: Path = CONFIG_HOME / PROGRAM / "settings.json"):
        self._path = path
        try:
            values = json.loads(path.read_text())
        except (OSError, ValueError):
            values = {}
        self._values = values if isinstance(values, dict) else {}

    def get(self, key: str, default=None):
        return self._values.get(key, default)

    def set(self, **values) -> None:
        self._values.update(values)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        partial = self._path.with_suffix(".new")
        partial.write_text(json.dumps(self._values, indent=2))
        partial.replace(self._path)


def starts_at_login() -> bool:
    return AUTOSTART.exists()


def set_start_at_login(on: bool) -> None:
    if not on:
        AUTOSTART.unlink(missing_ok=True)
        return
    AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
    AUTOSTART.write_text(f"""[Desktop Entry]
Type=Application
Name={APP_NAME}
Exec={PROGRAM} --background
TryExec={PROGRAM}
Icon={PROGRAM}
X-GNOME-Autostart-enabled=true
""")
