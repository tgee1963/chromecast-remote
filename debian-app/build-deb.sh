#!/bin/sh
# Builds dist/cast-remote_<version>_all.deb. Needs only dpkg-deb.
set -eu
cd "$(dirname "$0")"
version="$(tr -d '[:space:]' < VERSION)"
root="$(mktemp -d)"
trap 'rm -rf "$root"' EXIT
chmod 755 "$root"

share="$root/usr/share"
install -d "$share/cast-remote/castremote"
install -m 644 castremote/*.py castremote/style.css "$share/cast-remote/castremote/"
install -m 644 VERSION "$share/cast-remote/"
install -D -m 755 data/cast-remote "$root/usr/bin/cast-remote"
install -D -m 644 data/cast-remote.desktop "$share/applications/cast-remote.desktop"
install -D -m 644 data/cast-remote.svg "$share/icons/hicolor/scalable/apps/cast-remote.svg"

install -d "$root/DEBIAN"
cat > "$root/DEBIAN/control" <<CONTROL
Package: cast-remote
Version: $version
Architecture: all
Maintainer: tgee1963 <108306058+tgee1963@users.noreply.github.com>
Section: video
Priority: optional
Homepage: https://github.com/tgee1963/chromecast-remote
Installed-Size: $(du -sk "$root/usr" | cut -f1)
Depends: python3 (>= 3.9), python3-gi, python3-gi-cairo, gir1.2-gtk-3.0, python3-cryptography, python3-zeroconf, librsvg2-common, pulseaudio-utils | alsa-utils
Suggests: gnome-shell-extension-appindicator
Description: taskbar remote for Chromecast with Google TV
 Puts an icon in the system tray that opens an on-screen remote for a
 Chromecast with Google TV or another Google TV / Android TV device on the
 same network. It has a directional pad, volume, power and input buttons,
 voice search with the computer's microphone, and YouTube and Netflix
 shortcuts.
CONTROL

mkdir -p dist
dpkg-deb --root-owner-group -Zxz --build "$root" "dist/cast-remote_${version}_all.deb"
