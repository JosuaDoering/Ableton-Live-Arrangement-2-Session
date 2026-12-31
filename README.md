# Ableton Live Arrangement 2 Session

A small desktop app that prepares an Ableton Live backing-track set: it turns the arrangement's
locators into Session View scenes and copies the multitrack clips into them.


## What the app does

- **Scenes from locators:** one Session View scene per arrangement locator, named
  `Locator name (bars)` using the project time signature — e.g. `Verse 1 (8)`.
- **Clips from the arrangement:** each audio/MIDI track gets a session clip per scene that
  starts at the corresponding locator and plays to the end of the arrangement clip.
- **Warp rules by track name (case-insensitive):**
  - `Loop`, `Perc`, `Drums` → **Beats**
  - `Vocal`, `Vox` → **Complex Pro**
  - all other audio tracks → **Complex**
  - `LTC` → not warped at all
- **Looping off** for every copied clip.
- **Scene time signature** set to the project's time signature.
- **White scenes** (Live 12 palette color white).
- **Safe saving:** original backed up to `Backup/`, atomic write, structural validation.
- **Preview before applying:** scenes, clips, track warp rules and warnings are shown first.

## Workflow

1. Pick the arrangement `.als` set.
2. Review the generated scenes and warp rules.
3. Close the set in Ableton Live and click **Build Session View**.
4. Reopen the set in Live; the Session View is ready.

> **Important:** Close the set in Ableton Live before applying. If Live still has it open, it may
> overwrite the changes on its next save.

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

## License

GNU General Public License v3.0 (GPL-3.0-only). See `LICENSE`.
