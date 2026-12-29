<h1 align="center">League Prep</h1>

<p align="center">A Premiere Pro panel that finds every kill, death and assist in your League of Legends recordings<br>and gives you a timeline that is already cut and colored.</p>

<p align="center"><a href="https://github.com/FSGLoL/league-prep/releases/latest"><img src="docs/images/download.png" height="48" alt="Download for Windows"></a></p>

<p align="center"><img src="docs/images/cuts-wide.png" width="860" alt="The Cuts tab: a big picture of the chosen cut, a color bar of the whole game, and a list of every cut with its picture, kind and time"></p>

## How it works

<p align="center"><img src="docs/images/how.png" width="860" alt="1. It watches your score in the corner of the game. 2. When it changes, something happened: 0/0/0 to 1/0/0 is a kill, 2/0/0 to 2/1/0 a death, 2/1/0 to 2/1/1 an assist. 3. You get a timeline with those moments cut and colored."></p>

A 3.5 hour Arena recording takes about a minute with an NVIDIA card. Your videos stay on your PC; nothing is uploaded.

## Install

<p align="center"><img src="docs/images/install.png" width="860" alt="1. Unzip the download. 2. Run Install.cmd, which gets Python, ffmpeg and League Prep. 3. Restart Premiere and open Window, Extensions, League Prep."></p>

[**Get the latest version**](https://github.com/FSGLoL/league-prep/releases/latest) (`League-Prep-<version>.zip`). You need 64-bit Windows 10 or 11 and Premiere Pro 2022 or newer.

<details>
<summary><b>What the installer does, and how to remove it</b></summary>
<br>

- Everything goes in `%LOCALAPPDATA%\League Prep`: about 190 MB to download, 390 MB on disk. No admin rights, and any Python or ffmpeg you already have is left alone.
- Python and ffmpeg come from python.org, PyPI and the ffmpeg builds on GitHub. Each file is checked against a fixed checksum.
- Did that step fail? Click the gear in the panel, then **Install Python and ffmpeg**. You can also point it at your own there.
- Windows may warn about the download, because it isn't code-signed.
- It turns on Adobe's `PlayerDebugMode`, because Premiere otherwise only loads panels from Adobe's store.
- `Uninstall.cmd` takes the panel out again. Your saved builds, Python and ffmpeg stay in that folder until you delete it.

</details>

## The panel

<table>
<tr>
<th width="33%">1. Build</th><th width="33%">2. Cuts</th><th width="33%">3. Log</th>
</tr>
<tr valign="top">
<td><img src="docs/images/build.png" width="270" alt="The Build tab: choose a folder or use the selected clips, with saved builds below"></td>
<td><img src="docs/images/cuts.png" width="270" alt="The Cuts tab: the chosen cut with its picture, and the list of cuts"></td>
<td><img src="docs/images/log.png" width="270" alt="The Log tab: how many cuts of each kind, and whether anything needs a look"></td>
</tr>
<tr valign="top">
<td>Pick a folder, or select videos in Premiere. Every build is saved, and building again never touches the old timeline.</td>
<td>Click a cut, or use the <kbd>↑</kbd> <kbd>↓</kbd> keys, and Premiere's playhead jumps there.</td>
<td>What was found. If something needs a look, it says so here, with a link to the cut.</td>
</tr>
</table>

## What you get

<p align="center"><img src="docs/images/timeline.png" width="860" alt="A Premiere timeline: two games with 30 seconds between them, colored cuts on the video, and the full mix, mic and game sound on their own tracks"></p>

Nothing is removed from your videos: they're cut and colored, and you decide what stays. If your recording has separate sound tracks, they're sorted for you.
Rather keep your own timeline? Choose **Only add markers**.

### The colors

<p align="center"><img src="docs/images/colors.png" width="860" alt="Kill green, death pink, assist blue, mixed fight orange."></p>

They're Premiere's own label colors. Change them, and how long the cuts are, under **Colors and timing**:

<p align="center">
<img src="docs/images/colors-timing.png" width="300" alt="Colors and timing: seconds before and after a kill, and a label color for each kind">
</p>

## Where it cuts

<p align="center"><img src="docs/images/cut.png" width="860" alt="A cut runs from 3 seconds before the kill to 1 second after it. A kill and a death close together become one cut."></p>

A death or an assist works the same way as a kill. Want longer cuts? Change the seconds under **Colors and timing**.

## Mark your abilities

Turn on **Mark abilities** before a build and every Q, W, E or R you use becomes a small marker on the clip: Q blue, W yellow, E white, R purple.
Pick which ones, and whether you want them only **around fights** or in the **whole game**. The panel shows your champion's own icons, also next to every cut.

## One file or many

<p align="center"><img src="docs/images/games.png" width="860" alt="One file per game, many games in one file, or one game over two files all work. A new game starts when the score or the game clock goes back to zero."></p>

If it isn't sure, such as when a video might be the rest of the game before it, it asks you first. You can also skip, join or split games yourself.
Afterwards every game has its own row:

<p align="center"><img src="docs/images/built.png" width="300" alt="A finished build: one row per game with its cuts in color, and how many kills, deaths and assists were found"></p>

## Updates

<p align="center"><img src="docs/images/update.png" width="400" alt="League Prep 1.2.0. Version 1.3.0 is ready. Restart to update."></p>

New versions download by themselves. When the gear shows a dot, open it and click **Restart to update**.
The panel only asks GitHub for the latest version; nothing about you or your videos is sent.

## Good to know

| Works with | Can't read |
| --- | --- |
| Summoner's Rift and Arena | A score or ability bar that's covered or cropped off |
| A game that's shrunk or moved on screen | A game that isn't 16:9 |
| Videos in other sizes than 1080p | A game drawn smaller than 45% of the video height |

**More:** [details, command line and how the reading works](docs/details.md) · [report a problem](https://github.com/FSGLoL/league-prep/issues)

---

<sub>League Prep isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially involved in producing or managing Riot Games properties. Riot Games and all associated properties are trademarks or registered trademarks of Riot Games, Inc. Champion and ability icons © Riot Games, Inc.</sub>

<sub>© 2026 FSGLoL. All rights reserved. Free to use, also for paid work; the code may not be reused. See the [license](LICENSE).</sub>
