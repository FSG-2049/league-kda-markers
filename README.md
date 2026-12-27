<h1 align="center">League Prep</h1>

<p align="center">A Premiere Pro panel that prepares League of Legends videos for editing.<br>
It reads the K/D/A counter in your recording, finds every kill, death and assist,<br>and builds a timeline that is already cut and color-labelled.</p>

<p align="center"><a href="https://github.com/FSG-2049/league-prep/releases/latest"><b>Download for Windows</b></a></p>

<p align="center"><img src="docs/images/cuts-wide.png" width="860" alt="The Cuts tab docked wide: a big picture of the chosen cut, a color bar of the whole game, and a list of every cut with its picture, kind and time"></p>

- **Finds every fight.** Summoner's Rift and Arena, one file per game or many games in one file.
- **Cuts or marks.** A new timeline with every fight cut and colored by kind, or only markers on your clips. Your older timelines are never touched.
- **Jumps there.** Click a cut, or use the up and down keys, and Premiere's playhead goes to it.
- **Follows a script.** With a DaVinci timeline and a script, it cuts what the script asks for and tells you what doesn't match.
- **Stays on your PC.** Your videos are read on your own computer. Nothing is uploaded.

<p align="center">
  <img src="docs/images/cuts.png" width="270" alt="The Cuts tab in a narrow panel">
  <img src="docs/images/built.png" width="270" alt="A finished build: a row per game with its cuts in color, and how many kills, deaths and assists were found">
  <img src="docs/images/build.png" width="270" alt="The Build tab: pick a folder or clips, and the saved builds below">
</p>

## Install

1. Download `League-Prep-<version>.zip` from the [latest release](https://github.com/FSG-2049/league-prep/releases/latest) and unzip it.
2. Run `Install.cmd`. It also downloads Python and ffmpeg (about 190 MB, 390 MB on disk), which League Prep needs to read videos.
3. Restart Premiere and open **Window > Extensions > League Prep**.

You need 64-bit Windows 10 or 11 and Premiere Pro 2022 or newer; it's developed on Premiere 27. An NVIDIA card makes reading faster but isn't needed.

Everything goes in `%LOCALAPPDATA%\League Prep`: no admin rights, and any Python or ffmpeg you already have is left alone. The downloads come from
python.org, PyPI and the ffmpeg builds on GitHub, and each is checked against a fixed checksum. If that step fails, click the gear in the
panel and then **Install Python and ffmpeg**; you can also point it at your own there.

Windows may warn about the download, because it isn't code-signed. The installer turns on Adobe's `PlayerDebugMode`, because Premiere
otherwise only loads panels from Adobe's store. `Uninstall.cmd` takes the panel out again. Your saved builds, Python and ffmpeg stay in that folder until you delete it.

**Updates.** The panel looks for a new version when it opens and every 6 hours, and downloads it quietly. When one is ready the gear shows
a dot: open it and click **Restart to update**, or it installs the next time you open the panel. **Check for updates** looks right away.
It only asks GitHub for the latest version; nothing about you or your videos is sent. A git checkout never updates itself.

## The panel

Three tabs:

- **Build**: pick a project folder (or select videos in Premiere), paste the script link, Build. Every build is kept
  under "Saved builds" with its date, script and settings. Building again makes a new timeline (`... Script Cut 2`);
  the old one is never touched.
- **Cuts**: every cut of the open build with a picture and its script line. A click moves Premiere's playhead there
  (the project has to be open). The up and down arrow keys move through the cuts while the panel has the keyboard; the panel asks Premiere
  for those two keys only on this tab.
- **Log**: what needs a look, one line per problem, with a link to the cut or game. If a build fails it says so here, with Try again. **Copy report**; **Technical log** = `panel_log.txt`.

The gear holds the Python and ffmpeg paths and a setup test. "Colors and timing" (in the gear and at the bottom of Build) holds the label per kind and the seconds.
CEP is Adobe's legacy panel system; still shipped in Premiere 27, may need a UXP port later.

### With a script (needs the creator's DaVinci timeline)

- **Project folder**: the `.drt`, the videos and (later) the VO folder (subfolder with over 50 audio/video files).
- **Script**: Google Doc link shared "anyone with the link", or a `*Script*.txt` in the folder. The panel says so when
  the script asks for cuts the timeline doesn't have (usually the wrong script).
- **Cut the extra fights too**: also cuts every kill, death and assist the script skips, with their own label colors.

Result in the open project:
- bins **Games** (videos with clip markers: the DaVinci markers in their DaVinci colours, plus the script's editor notes
  in yellow), **Voiceover**, **DaVinci** (`<name> - DaVinci`: the creator's timeline as-is), **Sequences** (`<name> - Script Cut`).
- Script Cut: every video in order with a 30 s gap (setting), nothing removed, razored at each cut and labelled
  kill / death / assist / mixed / no K/D/A / red. **Red always wins**, whether it is red in the script or in DaVinci.
- No sequence markers: every marker is a clip marker, so it moves with the footage.
- Audio on every video: A1 full mix, A2 mic, A3 game, A4+ the rest (`audio_roles.py` works it out per file).

Cut rule: a piece runs from 5 s before the marker to the first K/D/A change within 15 s after it (+1 s);
no change -> marker + 10 s. Cut numbers = order of the game's non-red markers in time (DaVinci's
"Marker N" names are ignored); red markers are Red 1, Red 2; Victory/Defeat = the last marker.

### Without a script

Pick kills / deaths / assists, then **Cut a new timeline** (`<name> - KDA Cut`) or **Only add markers** (clip markers starting
with `[KDA]`; "Remove markers" on the saved build deletes only those). DaVinci markers are still cut if there is a `.drt`.

### One file per game, or many games in one file

`games.py` turns the footage into a list of games: a new game starts when the score or the game clock goes back to zero, and
a game that runs over two files is joined. The script's "Game 3" is the third game, whatever file it is in.
The panel stops on "Check the games" only when something looks off (e.g. 12 games in the script, 11 found); there you can
skip, join, separate or split games. A file with several games also shows where each game sits in it. Change it later with **Games > Change** on a built project.

Files: `scriptcut.py` (builds; `--peek` = quick look, `--build DIR` = saved build with `build.json` for the panel, `plan.json` and
`import.xml`), `games.py`, `drt.py` (reads a .drt without DaVinci), `script_parse.py`,
`audio_roles.py`, `thumbs.py` (pictures), panel `sc_*` functions in host.jsx. Builds live in `builds/` (not in git).
`setup.ps1` puts Python and ffmpeg in `runtime/` (not in git).
Command line: `python scriptcut.py "<folder>" [--script LINK] [--extras]`, or `--files a.mp4 b.mp4 --no-script`; `--help` lists the rest.

Building again in the same project: Premiere reuses footage it already has, so the new timeline shares those clips. The panel then only adds
markers that are missing and never removes any. Voiceover files already in the Voiceover bin are not imported twice.

## Command line

From a checkout, with your own Python: `python -m pip install numpy opencv-python zstandard`, and ffmpeg on the PATH.

```
python run.py "D:/videos/vod.mp4"                      # all types, 3s pre / 1s post, merge within 4s
python run.py "...mp4" --no-deaths --pre 5 --post 2    # toggles
```

Output: `out/<name>_KDA.xml` (Premiere: File > Import -> new sequence with markers) and `out/<name>_KDA.csv`.

## How it works

`scan.py` (used by the panel and `run.py`) calls `fast_scan.py`; results cached in `work/` per file + `READER_VERSION`.

- **Find the HUD** (`hud_locate.py`, ~4 s): 32 frames across the VOD, search the whole frame for the HUD clock icon
  at sizes 45-130% of full screen. The clock is pinned to the game's top-right corner, so its position + size give
  where the game is drawn and how big. Works when the streamer shrinks/moves the game capture or the video is another
  resolution. Full-screen games are checked first (fast path). Not found in at least 3 frames = "HUD not found".
- **Pass 1, keyframes only** (one every 2 s in these VODs), GPU-decoded (`-hwaccel cuda`, CPU fallback), only the HUD
  rectangle is kept, scaled to the native 320x40 strip (x1600-1920, y0-40 at 1080p). Decoding is the cost; skipping
  in-between frames is the speed-up.
- **Layout**: the sword and clock icons are located inside the strip (Arena and Summoner's Rift put the K/D/A in
  different places), text is read relative to them.
- **Reading**: digits by template matching (`templates_default.npz`: Arena + Rift variants of 4/5). For a HUD
  that isn't native size, templates for that exact size are generated on the fly from `samples_native.npz` (native
  strips shrunk to the found size and back, at sub-pixel offsets; rebuild with `make_samples.py`). A glyph that's a bit
  off is still accepted when it's clearly closer to one character than any other.
- **Pass 2, pinpoint**: wherever the counter differs between two keyframes, decode from the last keyframe that showed the
  old value (or just the last 4 s if that's more than 30 s back, e.g. between games) at 10 fps (parallel, CPU) and record
  every value the counter settles on (3 reads in a row). Unconfirmed = misread, dropped. Counter back to 0/0/0, or the game clock going back = new game.
- **Self-check**: per game, first K/D/A + summed events must equal the last value the keyframes showed steadily.
  A change right after the counter was hidden (menus, between games) gets `uncertain_s` (shown in the marker comment).
- `extract.py` / `read_kda.py` `__main__`: the original full-decode path (every frame at 2 fps, ~19 min / 3.5 h),
  kept as a reference to compare against. `probe.py`: quick layout check per VOD.

Speed: a 3.5 h Arena recording takes about a minute with an NVIDIA card.

Limits: the game itself must be 16:9 and drawn at 45-130% of the video height. The HUD must be on screen
(a facecam over it or a cropped-off HUD can't be read). Below ~60% size reading gets weaker. Marker time = when
the counter changes (~0.1 s), not the start of the fight; use the "before" padding.

## Tests

```
python -m pytest tests -q
```

- `tests/test_build_pieces.py`: the cut rule (lead-in, first K/D/A within reach, chaining, fallback "other",
  no holes or overlaps). No media needed.
- `tests/test_games.py`: splitting, joining and correcting games. `tests/test_red_label.py`: red always wins and is never blank.

## Working on it

Link `%APPDATA%\Adobe\CEP\extensions\com.kdamarkers.panel` to `panel/` of your checkout; edits apply after reopening the panel.

A release: raise both versions in `panel/CSXS/manifest.xml`, commit, run `python tools/pack.py`, then
`gh release create v1.2.3 dist/League-Prep-1.2.3.zip`. Installed panels pick it up by themselves (`panel/update.js`).

League Prep isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially involved in producing
or managing Riot Games properties. Riot Games and all associated properties are trademarks or registered trademarks of Riot Games, Inc.

© 2026 FSG-2049. All rights reserved. Free to use, also for paid work; the code may not be reused. See [LICENSE](LICENSE).
