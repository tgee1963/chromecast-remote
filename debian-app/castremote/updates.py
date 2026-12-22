"""Looks for a newer Debian release on GitHub.

Debian releases are tagged debian-vX.Y.Z. The phone app's releases are tagged vX.Y.Z and stay
the repository's "latest" release, which is what the phone app checks.
"""
from __future__ import annotations

import json
import re
import urllib.request
from typing import NamedTuple

TAG = re.compile(r"debian-v(\d+(?:\.\d+)*)")


class Update(NamedTuple):
    version: str
    url: str


def _numbers(version: str) -> list[int]:
    return [int(part) for part in version.split(".")]


def newest(releases: list[dict], current: str) -> Update | None:
    found = None
    for release in releases:
        match = TAG.fullmatch(release["tag_name"])
        if not match or release.get("draft") or release.get("prerelease"):
            continue
        version = match[1]
        if _numbers(version) <= _numbers(found.version if found else current):
            continue
        deb = next((a["browser_download_url"] for a in release.get("assets", ())
                    if a["name"].endswith(".deb")), None)
        if deb:
            found = Update(version, deb)
    return found


def check(repo: str, current: str) -> Update | None:
    """Runs network I/O: call off the main thread."""
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/releases?per_page=100",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "cast-remote"})
    with urllib.request.urlopen(request, timeout=8) as response:
        return newest(json.load(response), current)
