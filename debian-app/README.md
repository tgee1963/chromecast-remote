# Cast Remote for Debian

The phone app's remote on the Debian desktop. An icon in the taskbar's tray opens a small on-screen remote with the same controls: directional pad, Back, Home, Play/Pause, volume and mute, Power, Input, voice search, YouTube and Netflix.

## Install

1. Download `cast-remote_x.y.z_all.deb` from the newest **Cast Remote for Debian** entry on the [releases page](../../../releases).
2. Install it: `sudo apt install ./cast-remote_x.y.z_all.deb`
3. Open **Cast Remote** from the applications menu, pick your TV, and type the code that appears on the TV.

After the first start it also starts at login (⋮ → *Start at login* turns that off).

### The tray icon

| Desktop | What a click does |
| --- | --- |
| KDE Plasma, XFCE, Cinnamon, MATE, LXQt | Opens or closes the remote |
| GNOME | Needs `sudo apt install gnome-shell-extension-appindicator`, a new login, and AppIndicator support turned on in the Extensions app. Then double-click the icon, or click it and choose *Open remote*. |

Without a tray you can pin Cast Remote to the dock or taskbar from the applications menu.

## Using it

- Drag the remote by any spot that isn't a button.
- Volume presses on click and releases on let-go, so holding it ramps.
- Hold the mic and speak, or click to start and click again to send.
- Keyboard: arrows, Enter, Backspace or Esc (Back), H (Home), Space (Play/Pause), + and − (volume), M (mute), V (voice), P (Power), I (Input), Y (YouTube), N (Netflix), Ctrl+W (close).

## Develop

```sh
python3 -m castremote                          # run from this folder
python3 -m unittest discover -s tests          # tests, against a simulated TV
python3 tests/fake_tv.py                       # a simulated TV on 127.0.0.1 to click around with
./build-deb.sh                                 # build dist/cast-remote_<version>_all.deb
```

To publish a new version, change the number in `debian-app/VERSION` and push to `main`. The release is tagged `debian-vX.Y.Z` and is never marked as the repository's latest release, because the phone app updates from that one.
