# Ableton Live Arrangement 2 Session

A small desktop app that turns an Ableton Live arrangement's locators into Session View scenes
and copies the multitrack clips into them, ready for backing-track playback.

![Demo of the app](docs/demo.gif)

## What the app does

- **Scenes from locators:** One Session View scene per arrangement locator, named
  `Locator name (bars)` using the project time signature — e.g. `Verse 1 (8)`.
- **Clips from the arrangement:** Each audio/MIDI track gets a session clip per scene that starts
  at the corresponding locator and plays to the end of the arrangement clip.
- **Tempo automation:** Instant tempo changes are transferred into scene tempos; a missing locator
  is added as **Tempo Change**. Gradual tempo ramps are rejected with an option to build without
  tempo.
- **Scene follow actions:** Every scene gets an unlinked **Next** follow action with the exact
  calculated scene length.
- **Warp rules by track name:** Warp modes are assigned automatically and can be changed per
  audio track in the preview.
- **NEXT track:** Optionally adds a MIDI track with one empty clip per scene, named with the
  scene's bar count, prepared for the M4L **Follow Scene** device.
- **Safe saving:** The original is backed up to `Backup/`, writes are atomic, and the result is
  validated.
- **Preview before applying:** Scenes, tracks, warp rules and warnings are shown first.
- **Recent sets:** Recently used sets can be picked, removed, and the finished set opened directly.

## Workflow

1. **Pick the arrangement `.als` set.** Choose a set or select one of the recent sets.
2. **Review the preview.** Check the generated scenes and track warp rules; change the warp
   algorithm per audio track if needed.
3. **Close the set in Ableton Live** and click **Build Session View**.
4. **Reopen the set in Live** or click **Open set** in the Saved block; the Session View is ready.

> **Important:** Close the set in Ableton Live before applying. If Live still has it open, it may
> overwrite the changes on its next save.

## Download

Ready-made builds for macOS and Windows are available on the
[GitHub Releases page](https://github.com/JosuaDoering/Ableton-Live-Arrangement-2-Session/releases).

- **macOS:** unzip the archive, move the app to `/Applications`, and start it. On first launch,
  open **System Settings → Privacy & Security**, scroll down and click **Open Anyway**, or
  right-click the app → **Open**.
- **Windows:** unzip the archive and run `Ableton Live Arrangement 2 Session.exe`. The WebView2
  runtime is required (preinstalled on Windows 11; if missing, install it from Microsoft).

Builds are created automatically by GitHub Actions on every `v*` tag (macOS and Windows). Local
builds: `./build_macos.command` on macOS and `powershell -File build_windows.ps1` on Windows.

## Behavior in detail

### Scenes and clips

- One scene is created per arrangement locator. Scene names use the locator name and bar count
  (`Locator name (bars)`), based on the project time signature.
- Every scene is white (Live 12 palette) and uses the project time signature.
- Scene clips use the arrangement clip and start at the locator's position, playing to the end of
  the clip. Looping is off for every copied clip.
- Every scene gets an **unlinked Next follow action** with the scene's exact bar/beat length.
- The `NEXT` MIDI track (when enabled) gets one empty clip per scene, named only with the bar
  count, e.g. `16`.

### Tempo automation

- **Instant tempo changes** are read from the master tempo automation envelope and applied to the
  scene tempos. If there is no locator at a change position, a new locator named **Tempo Change**
  is added and treated like any other locator with its own scene.
- **Gradual tempo automation** (a ramp over time) cannot be converted. The preview shows an error
  and the normal build is disabled; **Build without tempo** creates the scenes while leaving tempo
  automation out.
- Negative sentinel automation values from Live are ignored, and the automation's base tempo is
  used for scenes before the first change.

### Warp rules

These rules apply to audio tracks, case-insensitively by track name:

| Track name contains … | Warping algorithm |
| --- | --- |
| `Loop`, `Perc`, `Drums`, `Drum` | **Beats** |
| `Vocal`, `Vox` | **Complex Pro** |
| `LTC` | **not warped** (left untouched) |
| all other audio tracks | **Complex** |

- The warp algorithm can be changed per audio track in the preview before building
  (`Beats`, `Complex`, `Complex Pro`, `not warped`).
- MIDI tracks are not warped and show no algorithm selector.

### NEXT track

- Adds a MIDI track named `NEXT` with one empty clip per scene (if not already present).
- The track and clips use Live palette color `65` (blue).
- Clip names contain only the scene length in bars, e.g. `16` instead of `Verse 1 (16)`.
- The clips work with the M4L device
  [Follow Scene](https://maxforlive.com/library/device/18335/follow-scene); a link is shown next
  to the option.

### Versions and validation

- Supported are sets from **Ableton Live 11 and 12**. Older sets are rejected with a message.
- Before writing, the app validates the resulting structure (scenes, clip slots, group and freeze
  slots, IDs) and writes the file atomically after making a backup.
- Scene and track IDs, LOM IDs and pointee IDs are kept consistent for the rewritten set.

## Project structure

```
ableton_live_arrangement_2_session/
  als.py            Read/write .als, versions, structure and ID helpers, backup
  prepare.py        Conversion engine: locators, scenes, clips, tempo, warp rules, validation
  gui.py            pywebview shell + JS API
  cli.py            Command line
  web/              GUI (index.html, styles.css, app.js – no external dependencies)
tests/
  builders.py       Synthetic .als generator for tests
  test_prepare.py   Scenes, clips, warp rules, tempo and NEXT track tests
run.command         macOS launcher
run.bat             Windows launcher
build_macos.command Builds the standalone macOS app (.app, ZIP, DMG)
build_windows.ps1   Builds the standalone Windows app (PyInstaller → ZIP)
packaging/          PyInstaller specs, entry point, icons
.github/workflows/  Release workflow (tests + macOS/Windows builds + GitHub Release)
docs/               Demo GIF
```

## CLI

```bash
python -m ableton_live_arrangement_2_session inspect path/to/set.als
python -m ableton_live_arrangement_2_session prepare path/to/set.als
```

## Tests

```bash
python -m pip install pytest
python -m pytest
```

The tests build their `.als` files themselves and do not require an Ableton Live installation.

## License

This project is licensed under the **GNU General Public License v3.0** (GPL-3.0-only). See
[LICENSE](LICENSE) for the full text.

## Known limits

- Audio samples are not copied or collected into the project folder (no "Collect All and Save").
- Gradual tempo automation cannot be imported into scene tempos.
- Existing Session View scenes and clips are replaced.
- No concurrent editing while the set is open in Ableton Live.
