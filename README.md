# Cast Remote

A simple phone remote for **Chromecast with Google TV** (and other Google TV / Android TV devices), built for Android phones such as the Galaxy S25.

It speaks the same Android TV Remote protocol (v2) that Google's own remote uses, so there's nothing to install on the TV.

There is also a [taskbar version for the Debian desktop](debian-app/README.md).

## Features

- Finds TVs on your Wi‑Fi automatically, or connect by IP address
- One-time pairing with the code shown on the TV
- Round D‑pad with OK, Back, Home, Play/Pause
- Volume up/down and mute (your phone's volume keys also control the TV while the app is open)
- Power and Input buttons
- Voice search with the phone's microphone: hold the mic button and speak, or tap to start and tap again to send
- YouTube and Netflix shortcuts
- Checks this repo's GitHub Releases for updates

## Install

1. On your phone, open the [latest release](../../releases/latest) and download `CastRemote-x.y.z.apk`.
2. Open the downloaded file. If asked, allow your browser or My Files to **install unknown apps**.
3. Open **Cast Remote**, pick your TV, and type the code that appears on the TV.

Updates: the app checks for a new release twice a day (or from the ⋮ menu → *Check for updates*) and offers to download it. New versions install over the old one.

## Publishing a new version

Change the number in `VERSION` (for example to `1.2.0`) and push to `main`. The **Build and release APK** workflow builds a signed APK and publishes it as GitHub Release `v1.2.0`, which the app picks up as an update.

The signing key lives in the repository secrets `KEYSTORE_BASE64` and `KEYSTORE_PASSWORD`. Keep a backup of it: Android only installs updates signed with the same key.

## Build locally

Requires JDK 17+ and the Android SDK (platform 35).

```sh
./gradlew assembleRelease
```
