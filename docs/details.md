# League Prep: the details

Everything the [front page](../README.md) leaves out.

- [The panel](#the-panel)
- [What it makes](#what-it-makes)
- [Files and games](#one-file-per-game-or-many-games-in-one-file)
- [Command line](#command-line)
- [How the reading works](#how-the-reading-works)
- [Abilities](#abilities)
- [Tests](#tests) and [working on it](#working-on-it)

## The panel

- **Build**: pick a project folder (or select videos in Premiere), choose what to find, Build. Every build is kept
  under "Saved builds" with its date and settings. Building again makes a new timeline (`... KDA Cut 2`);
  the old one is never touched.
- **Cuts**: every cut of the open build with a picture and the score after it. A click moves Premiere's playhead there
  (the project has to be open). The up and down arrow keys move through the cuts while the panel has the keyboard; the panel asks Premiere
  for those two keys only on this tab.
- **Log**: what needs a look, one line per problem, with a link to the cut or game. If a build fails it says so here, with Try again. **Copy report**; **Technical log** = `panel_log.txt`.

The gear holds the Python and ffmpeg paths and a setup test. "Colors and timing" (in the gear and at the bottom of Build) holds the label per kind and the seconds.
CEP is Adobe's legacy panel system; still shipped in Premiere 27, may need a UXP port later.

## What it makes

Pick kills / deaths / assists, then one of these:

**Cut a new timeline** puts this in the open project:
- bins **Games** (the videos) and **Sequences** (`<name> - KDA Cut`).
- The timeline has every video in order with a 30 s gap (setting), nothing removed, razored at each cut and labelled kill / death / assist / mixed.
- Audio on every video: A1 full mix, A2 mic, A3 game, A4+ the rest (`audio_roles.py` works it out per file).

**Only add markers** puts clip markers starting with `[KDA]` on the videos, so they move with the footage. "Remove markers" on the saved build deletes only those.

Cut rule: a piece runs from 3 s before the kill, death or assist to 1 s after it. Closer together than 4 s is one cut.

## One file per game, or many games in one file

`games.py` turns the footage into a list of games: a new game starts when the score or the game clock goes back to zero, and
a game that runs over two files is joined.
The panel stops on "Check the games" only when it isn't sure (e.g. a video might be the rest of the game before it); there you can
skip, join, separate or split games. A file with several games also shows where each game sits in it. Change it later with **Games > Change** on a built project.

Files: `scriptcut.py` (builds; `--peek` = quick look, `--build DIR` = saved build with `build.json` for the panel, `plan.json` and
`import.xml`), `games.py`, `audio_roles.py`, `thumbs.py` (pictures), panel `sc_*` functions in host.jsx. Builds live in `builds/` (not in git).
`setup.ps1` puts Python and ffmpeg in `runtime/` (not in git).
Command line: `python scriptcut.py "<folder>"`, or `--files a.mp4 b.mp4`; `--help` lists the rest.

Building again in the same project: Premiere reuses footage it already has, so the new timeline shares those clips.

## Command line

From a checkout, with your own Python: `python -m pip install numpy opencv-python`, and ffmpeg on the PATH.

```
python run.py "D:/videos/vod.mp4"                      # all types, 3s pre / 1s post, merge within 4s
python run.py "...mp4" --no-deaths --pre 5 --post 2    # toggles
```

Output: `out/<name>_KDA.xml` (Premiere: File > Import -> new sequence with markers) and `out/<name>_KDA.csv`.

## How the reading works

<p align="center"><img src="images/reading.png" width="860" alt="Find the score on screen, read it every 2 seconds, look closer where it changed, check the totals of each game, done: cuts and markers"></p>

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

## Abilities

Off unless you turn on **Mark abilities**. Each use of the chosen abilities becomes a clip marker named `Q`, `W`, `E` or `R` whose comment starts with
`[ABILITY]`. The cuts don't change. The built project has **Remove** and **Put back** for them. Colors and seconds: "Colors and timing".
The markers sit on the footage, so every timeline that uses that clip shows them; a new build replaces the ability markers of the clips it shares.
On a new cut timeline 400 markers take about 15 seconds. On clips a timeline already uses (**Only add markers**, **Remove**, **Put back**) Premiere needs up to
half a second per marker, and more while a timeline with many cuts of that clip is open; close it first.

`abilities.py` does the reading:

- **Find the bar**: searched around its usual spot, at the sizes the game's interface can have. A shrunk or moved game works when the bar is still sharp enough.
- **Keyframes**: the bar comes out of the same pass as the score. A video that was scanned before needs one extra pass, once (about 10 to 20 s per game).
- **Look closer** where a countdown started between two keyframes: 10 pictures a second, only around fights unless you chose the whole game.
  A cast is the moment the countdown starts. Abilities with charges count each charge used.
- **Champion**: the four icons are compared with those of every champion in `abilities.npz` (made from Riot's Data Dragon by `tools/make_abilities.py`; run it for new champions).

Results are saved in `work/` (`_bars` and `_casts` files). In tests with 12 champions around 9 in 10 casts or more were found. Weakest: abilities you switch on and off,
and abilities that are ready again within 2 seconds. An ability used without a cooldown showing can't be seen.
`python scriptcut.py ... --abilities QWER --ab-when fights` does the same from the command line.

## Tests

```
python -m pytest tests -q
```

- `tests/test_cuts.py`: the cut rule (padding, joining, no holes or overlaps), the label colors, and that a broken add-on stops a build.
- `tests/test_games.py`: splitting, joining and correcting games.
- `tests/test_abilities.py`: when a countdown is a cast, which cut it belongs to, and that an unreadable bar never stops a build.

No media needed.

## Working on it

An `addon/` folder next to `scriptcut.py` (not in git) can add its own way of cutting: `addon.py` for the build (`Build` in `scriptcut.py`), `addon.js` for the panel (`MORE` in `panel/main.js`). Without that folder nothing changes.

Link `%APPDATA%\Adobe\CEP\extensions\com.kdamarkers.panel` to `panel/` of your checkout; edits apply after reopening the panel.

A release: raise both versions in `panel/CSXS/manifest.xml`, commit, run `python tools/pack.py`, then
`gh release create v1.2.3 dist/League-Prep-1.2.3.zip`. Installed panels pick it up by themselves (`panel/update.js`).

**Updates.** The panel looks for a new version when it opens and every 6 hours, and downloads it quietly. When one is ready the gear shows a dot: open it and click **Restart to update**, or it installs the next time you open the panel. **Check for updates** looks right away. It only asks GitHub for the latest version; nothing about you or your videos is sent. A git checkout never updates itself.
