"""Cast Remote for the Debian desktop."""
APP_NAME = "Cast Remote"
APP_ID = "io.github.tgee1963.CastRemote"
PROGRAM = "cast-remote"
UPDATE_REPO = "tgee1963/chromecast-remote"


def version() -> str:
    from pathlib import Path
    # Next to the package once installed, and in the source tree.
    return (Path(__file__).resolve().parent.parent / "VERSION").read_text().strip()
