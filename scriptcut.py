"""Footage (+ DaVinci timeline + script, when there are any) -> a razored, colour-labelled Premiere sequence.

python scriptcut.py <project folder> [--script FILE_OR_GOOGLE_DOC_LINK] [--drt FILE] [--labels JSON] [--out DIR]
python scriptcut.py --files A.mp4 B.mp4 --no-script          every kill, death and assist, no script needed
python scriptcut.py <folder> --peek [--script LINK]          what is in there (instant, no scanning)

Writes <out>/<name>_scriptcut.xml (import into Premiere) and <name>_scriptcut.json (what the panel needs:
clip markers, note markers, labels, VO files, warnings). stdout: PROGRESS / RESULT / ERROR lines like scan.py.

Rules (agreed 2026-12-07):
  cut number   = position among the game's NON-red markers in time order; red markers are Red 1, Red 2...
               (Resolve's "Marker N" names are ignored). Victory/Defeat = the last non-red marker.
  each marker  -> a piece from (marker - pre) to the first K/D/A change after the marker within `reach` s,
                  plus `tail`; changes within `chain` s of each other are one fight. No change -> marker + fallback.
  label        = red (a red marker always wins) / kill / death / assist / mixed (several kinds) / other (no change)
  between cuts = pieces labelled "gap" (left at Premiere's default label unless one is picked)
  extras       = with --extras, kills/deaths/assists outside every script cut become cuts too ("+1", own labels x_*)
  no script    = every kill/death/assist is a cut (3 s before, 1 s after, joined within 4 s); DaVinci markers, when
                 there are any, are still cut and red still wins
  games        = games.py: a file can hold one game or many, the rest of the tool only sees games
  nothing is removed: every game is on the timeline from its first to its last frame, cut into pieces.
  audio        = A1 full mix, A2 mic, A3 game, A4+ the rest (audio_roles.py decides per file)
"""
import argparse, glob, json, os, re, subprocess, sys, time, urllib.parse
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import drt as drtmod  # noqa: E402
import script_parse  # noqa: E402
import audio_roles  # noqa: E402
import games as gm  # noqa: E402

DEFAULT_LABELS = {"kill": "Green", "death": "Magenta", "assist": "Cerulean", "mixed": "Mango", "other": "Yellow",
                  "red": "Rose", "x_kill": "Lavender", "x_death": "Forest", "x_assist": "Blue", "x_mixed": "Tan",
                  "gap": ""}   # must be real Premiere label names; Premiere has no "Red", Rose is the closest
NOTE_COLOR = 4      # Premiere marker colour index for editor notes (Yellow)
DV_TAG, NOTE_TAG = "[DV]", "[NOTE]"
AUDIO_EXT = (".wav", ".mp3", ".m4a", ".aac", ".flac", ".aif", ".aiff", ".ogg")
VIDEO_EXT = (".mp4", ".mov", ".mkv", ".webm", ".avi")
VO_EXT = AUDIO_EXT + (".mp4", ".mov", ".mkv", ".webm")   # VO lines sometimes come as video files


def say(*a):
    print(*a, flush=True)


def natural(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def find_local(folder, name, creator_path):
    p = os.path.join(folder, name)
    if os.path.exists(p):
        return p
    base = os.path.basename(creator_path.replace("\\", "/")) or name
    for root, _, files in os.walk(folder):
        if base in files:
            return os.path.join(root, base)
        if name in files:
            return os.path.join(root, name)
    return creator_path if os.path.exists(creator_path) else None


def find_vo(folder):
    """The VO folder: a folder in the project folder with over 50 audio/video files (scripts always have more lines
    than that); the one with the most wins. Falls back to a folder named VO / Voiceover / Script / Audio."""
    best = None
    for d in sorted(os.listdir(folder)):
        full = os.path.join(folder, d)
        if os.path.isdir(full):
            files = [os.path.join(full, f) for f in os.listdir(full) if f.lower().endswith(VO_EXT)]
            if len(files) > 50 and (not best or len(files) > len(best[1])):
                best = (full, files)
    if best:
        return best[0], sorted(best[1], key=lambda p: natural(os.path.basename(p)))
    for d in sorted(os.listdir(folder)):
        full = os.path.join(folder, d)
        if os.path.isdir(full) and re.fullmatch(r"(vo|vos|voice\s*-?\s*overs?|voiceovers?|script|audio)", d, re.I):
            files = [os.path.join(full, f) for f in os.listdir(full) if f.lower().endswith(VO_EXT)]
            if files:
                return full, sorted(files, key=lambda p: natural(os.path.basename(p)))
    return None, []


def kda_scan(video, progress):
    p = subprocess.Popen([sys.executable, "-u", os.path.join(HERE, "scan.py"), video], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    result = err = None
    for line in p.stdout:
        line = line.strip()
        if line.startswith("PROGRESS "):
            progress(int(line.split()[1]))
        elif line.startswith("RESULT "):
            result = line[7:]
        elif line.startswith("ERROR "):
            err = line[6:]
    p.wait()
    if not result:
        raise RuntimeError(err or p.stderr.read()[-500:] or "scan failed")
    return json.load(open(result))


def resolve_labels(picked):
    """Picked label names over the defaults -> (labels, warnings). Only "gap" may be blank: a cut without a label
    looks exactly like uncut footage in Premiere, so a blank pick falls back to the default."""
    labels, warnings = dict(DEFAULT_LABELS), []
    for k, v in (picked or {}).items():
        if v or k == "gap":
            labels[k] = v or ""
        else:
            warnings.append(f"no label colour picked for '{k}' cuts; using {DEFAULT_LABELS.get(k)}")
    same = [k for k, v in labels.items() if k != "red" and v == labels["red"]]
    if same:
        warnings.append(f"red cuts share the label {labels['red']} with: {', '.join(same)}")
    return labels, warnings


def kind_of(types):
    s = set(types)
    return next(iter(s)) if len(s) == 1 else "mixed"


def build_pieces(markers, events, dur_s, a):
    """markers: [{t, ...}] sorted (source seconds). -> pieces covering [0, dur_s] and per-marker cut info."""
    cuts, prev_end = [], 0.0
    for i, mk in enumerate(markers):
        tm = mk["t"]
        start = max(tm - a.pre, prev_end, 0.0)
        flags = []
        after = [e for e in events if tm - 0.5 < e["t"] <= tm + a.reach and e["t"] > start]  # 0.5 s: on the marker
        before = [e for e in events if start < e["t"] <= tm - 0.5]
        if before:
            flags.append(f"{before[-1]['type']} {tm - before[-1]['t']:.1f}s before the marker (inside the lead-in)")
        if after:
            chain = [after[0]]
            for e in events:
                if e["t"] > chain[-1]["t"] and e["t"] - chain[-1]["t"] <= a.chain:
                    chain.append(e)
            end = chain[-1]["t"] + a.tail
            kind = kind_of(e["type"] for e in chain)
            unc = [e for e in chain if e.get("uncertain_s")]
            if unc:
                flags.append("K/D/A read uncertain here")
        else:
            chain, end, kind = [], tm + a.fallback, "other"
        if mk.get("color") == "Red":
            kind = "red"    # a red DaVinci marker (= "(Red)" in the script) always wins over K/D/A detection
        nxt = markers[i + 1] if i + 1 < len(markers) else None
        if nxt and nxt.get("color") == "Red":   # never eat into a red marker's cut
            end = min(end, max(nxt["t"] - a.pre, min(tm + 1.0, nxt["t"])))
        end = min(end, dur_s)
        if end - start < 0.5:
            end = min(dur_s, start + a.fallback)
        if start > tm:
            flags.append(f"starts {start - tm:.1f}s after its marker (the cut before it runs that long)")
        cuts.append(dict(marker=mk, start=start, end=end, kind=kind, events=chain, flags=flags))
        prev_end = end
    pieces, t = [], 0.0
    for c in cuts:
        if c["start"] - t > 1e-3:
            pieces.append(dict(start=t, end=c["start"], kind="gap", cut=None))
        pieces.append(dict(start=c["start"], end=c["end"], kind=c["kind"], cut=c))
        t = c["end"]
    if dur_s - t > 1e-3:
        pieces.append(dict(start=t, end=dur_s, kind="gap", cut=None))
    return cuts, pieces


def in_window(fn, lo, hi, markers, events, *args):
    """Run a cut rule on [lo, hi) of a clip only, so a cut never reaches into the next game."""
    cuts, pieces = fn([dict(m, t=m["t"] - lo) for m in markers],
                      [dict(e, t=e["t"] - lo) for e in events if lo <= e["t"] <= hi], hi - lo, *args)
    if lo:
        for c in cuts:
            c["start"] += lo; c["end"] += lo; c["marker"]["t"] += lo
            c["events"] = [dict(e, t=e["t"] + lo) for e in c["events"]]
        end = lo
        for p in pieces:
            p["start"], p["end"] = end, p["end"] + lo
            end = p["end"]
    return cuts, pieces


def razor(pieces, times):
    """Split uncut pieces at these times (where a game starts and ends)."""
    out = []
    for p in pieces:
        t0 = p["start"]
        if p["cut"] is None:
            for t in sorted(times):
                if t0 + 1 < t < p["end"] - 1:
                    out.append(dict(p, start=t0, end=t)); t0 = t
        out.append(dict(p, start=t0))
    return out


def fill_events(pieces, events, before, after, join, prefix="x_"):
    """Cut every event that is not inside a cut yet. Existing cuts are never moved or shortened."""
    out, cuts = [], []
    for p in pieces:
        if p["cut"] is not None:
            out.append(p); continue
        groups = []
        for e in events:
            if not p["start"] < e["t"] < p["end"]:
                continue
            if groups and e["t"] - groups[-1][-1]["t"] <= join:
                groups[-1].append(e)
            else:
                groups.append([e])
        t = p["start"]
        for i, g in enumerate(groups):
            start = max(t, g[0]["t"] - before)
            end = min(p["end"], g[-1]["t"] + after)
            if i + 1 < len(groups):
                end = min(end, groups[i + 1][0]["t"] - 0.1)
            if start - t > 0.05:
                out.append(dict(start=t, end=start, kind="gap", cut=None))
            else:
                start = t
            c = dict(marker=None, start=start, end=end, kind=prefix + kind_of(e["type"] for e in g), events=g, flags=[])
            cuts.append(c); out.append(dict(start=start, end=end, kind=c["kind"], cut=c)); t = end
        if p["end"] - t > 0.05 or not groups:
            out.append(dict(start=t, end=p["end"], kind="gap", cut=None))
        elif groups:
            out[-1]["end"] = cuts[-1]["end"] = p["end"]
    return cuts, out


def xml_doc(name, games, fps, width, height, labels, gap_s=0.0, cut_name=None, davinci=True):
    """games: one entry per clip on the timeline (index, name, local, frames, pieces, audio...). `src` = first frame of
    the clip in its file, `file_frames` = length of that file, `file_key` = same for clips cut from the same file."""
    tb = round(fps)
    ntsc = "TRUE" if abs(fps - tb) > 0.01 else "FALSE"
    rate = f"<rate><timebase>{tb}</timebase><ntsc>{ntsc}</ntsc></rate>"
    fr = lambda s: int(round(s * fps))
    defined = set()

    def file_el(g):
        fid = f"file-{g.get('file_key', g['index'])}"
        if fid in defined:
            return f'<file id="{fid}"/>'
        defined.add(fid)
        url = "file://localhost/" + urllib.parse.quote(os.path.abspath(g["local"]).replace("\\", "/"))
        auds = ""
        for ch in g["channels"]:
            chans = "".join(f"<audiochannel><sourcechannel>{c + 1}</sourcechannel><channellabel>"
                            f"{['left', 'right'][c] if ch == 2 else 'mono'}</channellabel></audiochannel>"
                            for c in range(min(ch, 2)))
            auds += ("<audio><samplecharacteristics><depth>16</depth><samplerate>48000</samplerate>"
                     f"</samplecharacteristics><channelcount>{ch}</channelcount>"
                     f"<layout>{'stereo' if ch == 2 else 'mono'}</layout>{chans}</audio>")
        return (f'<file id="{fid}"><name>{escape(g["name"])}</name><pathurl>{escape(url)}</pathurl>{rate}'
                f"<duration>{g.get('file_frames', g['frames'])}</duration><media><video><samplecharacteristics><width>{width}</width>"
                f"<height>{height}</height></samplecharacteristics></video>{auds}</media></file>")

    def sequence(seq_id, seq_name, razored):
        n_a = max(4, max(g["n_audio"] for g in games))
        # Premiere writes a stereo track as two "exploded" XML tracks (left, right); source channels are
        # numbered across the whole file, so stream s's left channel = (channels of streams before s) + 1.
        vtrack, atracks = [], [[] for _ in range(2 * n_a)]
        pos = 0
        for g in games:
            src = g.get("src", 0)
            parts = g["pieces"] if razored else [dict(start=0.0, end=g["frames"] / fps, kind="gap", cut=None)]
            for pi, p in enumerate(parts):
                fin, fout = fr(p["start"]), fr(p["end"])
                if pi == len(parts) - 1:
                    fout = g["frames"]
                if fout <= fin:
                    continue
                st, en = pos + fin, pos + fout
                lab = labels.get(p["kind"], "") if razored else ""
                lab_el = f"<labels><label2>{escape(lab)}</label2></labels>" if lab else ""
                cname = g["name"]
                if razored and p["cut"]:
                    cname = f"G{p['cut'].get('game', g['index'])} {p['cut']['ref']} {p['kind'].replace('x_', '').upper()}"
                vid = f"{seq_id}-v-{g['index']}-{pi}"
                first_ch = [sum(g["channels"][:s]) for s in range(len(g["channels"]))]
                auds = []   # (clip id, xml track index 0-based, source channel)
                for k, s in enumerate(g["order"]):
                    for side in range(min(2, g["channels"][s])):
                        auds.append((f"{seq_id}-a{k}{'LR'[side]}-{g['index']}-{pi}", 2 * k + side, first_ch[s] + side + 1))
                links = [(vid, "video", 1, len(vtrack) + 1)] + [
                    (aid, "audio", t + 1, len(atracks[t]) + 1) for aid, t, _ in auds]
                link_el = "".join(f"<link><linkclipref>{i}</linkclipref><mediatype>{m}</mediatype>"
                                  f"<trackindex>{t}</trackindex><clipindex>{c}</clipindex></link>"
                                  for i, m, t, c in links)
                common = (f"<name>{escape(cname)}</name><enabled>TRUE</enabled><duration>{g.get('file_frames', g['frames'])}</duration>{rate}"
                          f"<start>{st}</start><end>{en}</end><in>{src + fin}</in><out>{src + fout}</out>")
                vtrack.append(f'<clipitem id="{vid}">{common}{file_el(g)}{lab_el}{link_el}</clipitem>')
                for aid, t, ch in auds:
                    atracks[t].append(f'<clipitem id="{aid}" premiereChannelType="stereo">{common}'
                                      f'<file id="file-{g.get("file_key", g["index"])}"/><sourcetrack><mediatype>audio</mediatype>'
                                      f"<trackindex>{ch}</trackindex></sourcetrack>{lab_el}{link_el}</clipitem>")
            pos += g["frames"]
            if razored and g is not games[-1]:
                pos += fr(gap_s)   # empty space between games, Script Cut only
        aud = "".join(f'<track premiereTrackType="Stereo" currentExplodedTrackIndex="{i % 2}" '
                      f'totalExplodedTrackCount="2">{"".join(t)}</track>' for i, t in enumerate(atracks))
        return (f'<sequence id="{seq_id}"><name>{escape(seq_name)}</name><duration>{pos}</duration>{rate}'
                f"<media><video><format><samplecharacteristics><width>{width}</width><height>{height}</height>{rate}"
                f"<pixelaspectratio>square</pixelaspectratio></samplecharacteristics></format>"
                f"<track>{''.join(vtrack)}</track></video>"
                f"<audio><numOutputChannels>2</numOutputChannels>{aud}</audio></media></sequence>")

    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4">'
            + sequence("cut", cut_name or f"{name} - Script Cut", True)
            + (sequence("dv", f"{name} - DaVinci", False) if davinci else "") + "</xmeml>\n")


class Issues:
    """Things to check, twice: plain lines (command line, log file) and grouped with a short chip for the panel."""
    def __init__(self):
        self.lines, self.items = [], []

    def add(self, line, title=None, chip=None, detail=None, game=None, ref=None):
        self.lines.append(line)
        if title:
            self.items.append(dict(title=title, chip=chip or "Note", detail=detail or line, game=game, ref=ref))


def ffprobe_info(path):
    o = json.loads(subprocess.check_output([audio_roles.FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                                            "stream=width,height,r_frame_rate:format=duration", "-of", "json", path]))
    v = o["streams"][0]; a, b = map(int, v["r_frame_rate"].split("/"))
    return dict(width=v["width"], height=v["height"], fps=a / (b or 1), dur=float(o["format"]["duration"]))


def folder_videos(folder):
    """The videos right in the project folder (or in its Games folder), with a guess at which ones are gameplay."""
    for d in (folder, os.path.join(folder, "Games")):
        vids = [f for f in (os.listdir(d) if os.path.isdir(d) else []) if f.lower().endswith(VIDEO_EXT)]
        if vids:
            break
    name = os.path.basename(folder.rstrip("\\/")).lower()
    out = []
    for f in sorted(vids, key=natural):
        p = os.path.join(d, f)
        try:
            dur = ffprobe_info(p)["dur"]
        except Exception:
            continue
        finished = os.path.splitext(f)[0].lower() == name       # "Name\Name.mp4" is the exported video
        out.append(dict(path=p, name=f, dur=round(dur, 1), use=dur > 480 and not finished))
    return out


def find_script(folder):
    txt = [f for f in glob.glob(os.path.join(folder, "*.txt")) if "script" in os.path.basename(f).lower()] if folder else []
    return txt[0] if txt else None


def find_drt(folder, given, iss):
    drts = [given] if given else sorted(glob.glob(os.path.join(folder, "*.drt")), key=os.path.getmtime) if folder else []
    if len(drts) > 1:
        iss.add(f"{len(drts)} .drt files; using the newest, {os.path.basename(drts[-1])}", "Several DaVinci files",
                os.path.basename(drts[-1]), f"There are {len(drts)} DaVinci files. I used the newest one.")
    return drts[-1] if drts else None


def number_markers(mk):
    """Cut numbers for one game: non-red markers in time order, red ones apart."""
    nonred = [m for m in mk if m["color"] != "Red"]
    red = [m for m in mk if m["color"] == "Red"]
    for k, m in enumerate(nonred, 1):
        m["ref"] = str(k); m["key"] = ("num", k)
    for k, m in enumerate(red, 1):
        m["ref"] = f"Red {k}"; m["key"] = ("red", k)
    by_key = {m["key"]: m for m in mk}
    if nonred:
        by_key[("end", 1)] = nonred[-1]
    return nonred, red, by_key


def and_list(xs):
    xs = list(xs)
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


def missing_refs(i, sg, by_key, nonred, red, iss):
    miss = [r for r in sg["cuts"] if r not in by_key]
    for r in miss:
        iss.add(f"Game {i}: script refers to {script_parse.ref_label(r)} but the DaVinci clip has "
                f"{len(nonred)} numbered and {len(red)} red markers")
    if miss:
        iss.items.append(dict(title="Script asks for cuts that don't exist", chip=f"Game {i}", game=i, ref=None,
                              detail=f"Missing: {and_list(script_parse.ref_label(r) for r in miss)}."))
    return len(miss)


def peek(a, folder):
    """What the panel shows before building. No K/D/A scanning."""
    iss = Issues()
    out = dict(folder=folder, name=a.name, drt=None, clips=0, markers=0, videos=[], script=None, script_games=0, missing=0)
    drt_path = find_drt(folder, a.drt, iss) if folder else a.drt
    hero = None
    d = None
    if drt_path:
        d = drtmod.read_drt(drt_path)
        out.update(drt=drt_path, clips=len(d["clips"]), markers=sum(len(c["markers"]) for c in d["clips"]))
        lost = []
        for c in d["clips"]:
            local = find_local(folder, c["name"], c["path"])
            if not local:
                lost.append(c["name"]); continue
            mid = c["markers"][len(c["markers"]) // 2]["frame"] / (c["fps"] or d["fps"]) if c["markers"] else 300
            hero = hero or (local, mid + 4)
        out["lost"] = lost
    else:
        out["videos"] = ([dict(path=f, name=os.path.basename(f), dur=round(ffprobe_info(f)["dur"], 1), use=True) for f in a.files]
                         if a.files else folder_videos(folder))
        used = [v for v in out["videos"] if v["use"]] or out["videos"]
        if used:
            hero = (used[0]["path"], used[0]["dur"] * 0.4)
    src = None if a.no_script else a.script or find_script(folder)
    if src:
        try:
            sc = script_parse.parse(script_parse.load(src))
            out.update(script=src, script_games=len(sc["games"]))
            if d and len(sc["games"]) == len(d["clips"]):
                n = 0
                for i, c in enumerate(d["clips"], 1):
                    nonred, red, by_key = number_markers([dict(m) for m in c["markers"]])
                    if i in sc["games"]:
                        n += missing_refs(i, sc["games"][i], by_key, nonred, red, iss)
                out["missing"] = n
        except Exception as e:
            out["script_error"] = str(e)
    if hero and a.hero:
        frame(hero[0], hero[1], a.hero, 704, 396)
        out["hero"] = a.hero if os.path.exists(a.hero) else None
    print("RESULT " + json.dumps(out), flush=True)


def frame(video, t, dst, w=480, h=270):
    """One picture, cropped to the middle of the fight (which also keeps the creator's webcam out)."""
    ff = os.environ.get("KDA_FFMPEG", "ffmpeg")
    subprocess.run([ff, "-v", "error", "-y", "-ss", f"{max(0, t):.2f}", "-i", video, "-frames:v", "1", "-vf",
                    f"crop=iw*0.46:ih*0.46:iw*0.29:ih*0.2,scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
                    "format=yuvj420p", "-strict", "unofficial", "-q:v", "5", dst], capture_output=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", nargs="?")
    ap.add_argument("--files", nargs="+", help="build from these videos instead of a folder")
    ap.add_argument("--name", help="project name (default: the folder, or the file)")
    ap.add_argument("--script", help="script .txt or Google Doc link (default: a *script*.txt in the folder)")
    ap.add_argument("--no-script", action="store_true", help="cut every kill, death and assist")
    ap.add_argument("--extras", action="store_true", help="also cut the kills, deaths and assists the script skips")
    ap.add_argument("--kinds", default="kill,death,assist", help="what to cut without a script / as extras")
    ap.add_argument("--drt", help="DaVinci timeline (default: the .drt in the folder)")
    ap.add_argument("--labels", help='JSON {"kill":"Green",...} with Premiere label names')
    ap.add_argument("--out", default=os.path.join(HERE, "out"))
    ap.add_argument("--pre", type=float, default=5.0)
    ap.add_argument("--reach", type=float, default=15.0)
    ap.add_argument("--fallback", type=float, default=10.0)
    ap.add_argument("--tail", type=float, default=1.0)
    ap.add_argument("--chain", type=float, default=2.0)
    ap.add_argument("--gap", type=float, default=30.0, help="seconds of empty space between games in the Script Cut")
    ap.add_argument("--x-pre", type=float, default=3.0, help="without a script / extras: seconds before the kill")
    ap.add_argument("--x-post", type=float, default=1.0)
    ap.add_argument("--x-join", type=float, default=4.0)
    ap.add_argument("--games", help='JSON corrections to the game list: {"skip":[],"join":[],"apart":[],"split":[]}')
    ap.add_argument("--ask", action="store_true", help="stop with CHECK <json> when the game list needs a look")
    ap.add_argument("--suffix", default="", help='added to the sequence names, e.g. " 2"')
    ap.add_argument("--build", help="folder for a saved build (build.json + plan.json) instead of --out")
    ap.add_argument("--peek", action="store_true")
    ap.add_argument("--hero", help="with --peek: write a picture here")
    a = ap.parse_args()
    if not a.folder and not a.files:
        ap.error("give a folder or --files")
    folder = os.path.abspath(a.folder) if a.folder else None
    a.files = [os.path.abspath(f) for f in a.files or []]
    a.name = a.name or (os.path.basename(folder.rstrip("\\/")) if folder else os.path.splitext(os.path.basename(a.files[0]))[0]
                        + (f" + {len(a.files) - 1} more" if len(a.files) > 1 else ""))
    if a.peek:
        return peek(a, folder)
    iss = Issues()
    labels, lab_warn = resolve_labels(json.loads(a.labels) if a.labels else {})
    for w in lab_warn:
        iss.add(w, "Label colors", "Labels")
    edits = json.loads(a.games) if a.games else None
    kinds = [k for k in a.kinds.split(",") if k in ("kill", "death", "assist")]

    # ---- what to work with: DaVinci timeline, script, footage ----
    src = None if a.no_script else a.script or find_script(folder)
    drt_path = None if a.files else find_drt(folder, a.drt, iss)
    if src and not drt_path:
        raise RuntimeError("the script needs a DaVinci file (.drt) in the folder, because its cut numbers count the DaVinci markers. "
                           "Add the .drt, or empty the script link to cut every kill, death and assist")
    if not src and not a.no_script:
        raise RuntimeError("no script: paste the Google Doc link, or put a *Script*.txt in the folder")
    clips = []
    if drt_path:
        d = drtmod.read_drt(drt_path)
        for p in d["problems"]:
            iss.add(p, "DaVinci file", "DaVinci", p[0].upper() + p[1:] + ".")
        fps = d["fps"]
        for i, c in enumerate(d["clips"], 1):
            local = find_local(folder, c["name"], c["path"])
            if not local:
                raise RuntimeError(f"game file {c['name']} not found in {folder}")
            cfps = c["fps"] or fps
            clips.append(dict(index=i, name=c["name"], local=local, src=c["src_in"], src_in=c["src_in"] / cfps, frames=c["duration"],
                              dur=c["duration"] / cfps,
                              markers=[dict(m, t=(m["frame"] - c["src_in"]) / cfps) for m in c["markers"]]))
        for c in clips:
            c["markers"] = [m for m in c["markers"] if 0 <= m["t"] <= c["dur"]]
    else:
        vids = a.files or [v["path"] for v in folder_videos(folder) if v["use"]]
        if not vids:
            raise RuntimeError(f"no game videos found in {folder}")
        info = [ffprobe_info(v) for v in vids]
        fps = info[0]["fps"]
        for i, (v, f) in enumerate(zip(vids, info), 1):
            clips.append(dict(index=i, name=os.path.basename(v), local=v, src=0, src_in=0.0, frames=int(round(f["dur"] * fps)),
                              dur=f["dur"], markers=[]))
    sc = script_parse.parse(script_parse.load(src)) if src else dict(games={}, intro_notes=[], warnings=[])
    for w in sc["warnings"]:
        iss.add(w, "Script", "Script", w[0].upper() + w[1:] + ".")
    if src and len(sc["games"]) != len(clips):
        iss.add(f"script has {len(sc['games'])} games, DaVinci timeline has {len(clips)} clips")

    # ---- scan each file once ----
    paths, scans = list(dict.fromkeys(c["local"] for c in clips)), {}
    for i, v in enumerate(paths):
        nm = os.path.basename(v)
        say(f"CLIP {json.dumps(dict(i=i + 1, n=len(paths), name=nm))}")
        prog = lambda p, i=i, nm=nm: say(f"PROGRESS {int(5 + 85 * (i + p / 100 * 0.9) / len(paths))} "
                                         f"file {i + 1}/{len(paths)}: reading K/D/A")
        prog(0)
        scans[v] = kda_scan(v, prog)
        if a.build:     # draw it in the panel while the rest is still being read
            for c in [c for c in clips if c["local"] == v]:
                c["scan"] = scans[v]
                lo, hi = c["src_in"], c["src_in"] + c["dur"]
                ev = [e for e in scans[v].get("events", []) if lo <= e["t"] <= hi]
                gs = [g for g in scans[v].get("games", []) if g["start"] < hi and g.get("end", hi) > lo and g.get("end", hi) - g["start"] >= 20]
                spans = [(lo, hi)] if len(gs) < 2 else [(g["start"], g["end"]) for g in gs]
                for s0, s1 in spans:
                    here = [e for e in ev if s0 <= e["t"] <= s1]
                    if c["markers"]:
                        mk = sorted([dict(m, t=m["t"] + lo - s0) for m in c["markers"] if s0 <= m["t"] + lo <= s1], key=lambda m: m["t"])
                        ct = build_pieces(mk, [dict(e, t=e["t"] - s0) for e in here], s1 - s0, a)[0]
                        bars = [[round(100 * x["start"] / (s1 - s0), 2), x["kind"]] for x in ct]
                    else:
                        ct = fill_events([dict(start=0, end=s1 - s0, kind="gap", cut=None)], [dict(e, t=e["t"] - s0) for e in here if e["type"] in kinds],
                                         a.x_pre, a.x_post, a.x_join, "")[0]
                        bars = [[round(100 * x["start"] / (s1 - s0), 2), x["kind"]] for x in ct]
                    if gs or drt_path:
                        say("GAME " + json.dumps(dict(cuts=bars)))
    if not drt_path:
        for c in clips:
            if not scans[c["local"]].get("games"):
                iss.add(f"{c['name']}: no League game found, left out", "No game found", c["name"],
                        f"I couldn't find a kill counter in {c['name']}, so it isn't on the timeline.")
        clips = [c for c in clips if scans[c["local"]].get("games")]
        if not clips:
            raise RuntimeError("no League game found in this footage (the kill counter in the top right was never on screen)")
    for c in clips:
        c["scan"] = scans[c["local"]]
        c["events"] = [dict(e, t=e["t"] - c["src_in"]) for e in c["scan"].get("events", [])
                       if 0 <= e["t"] - c["src_in"] <= c["dur"]]
    games, asks, skipped = gm.find_games(clips, len(sc["games"]) if src else None, edits)
    if a.ask and asks:
        path = os.path.join(a.build or a.out, "check.json"); os.makedirs(os.path.dirname(path), exist_ok=True)
        json.dump(dict(asks=asks, script_games=len(sc["games"]), games=game_rows(games), skipped=skipped), open(path, "w", encoding="utf-8"), indent=1)
        return say("CHECK " + os.path.abspath(path))
    for q in asks:
        iss.add(q, "Game list", "Games", q)
    if not games:
        raise RuntimeError("no games left to cut")

    # ---- audio, per file ----
    roles = {}
    for c in clips:
        if c["local"] not in roles:
            roles[c["local"]] = ar = audio_roles.roles(c["local"])
            if not ar["sure"] and ar["streams"] > 1:
                iss.add(f"{c['name']}: could not tell mix/mic/game apart; audio kept in the file's own order", "Audio tracks", c["name"],
                        "I couldn't tell the full mix, mic and game sound apart, so the tracks are in the file's own order.")

    # ---- cut every game ----
    for c in clips:
        c["windows"] = []
    totals = dict(kill=0, death=0, assist=0)
    for g in games:
        i = g["index"]
        for j, chk in enumerate(g["checks"]):
            if chk and chk != "ok":
                iss.add(f"Game {i}: K/D/A end-of-game check failed ({chk}); labels may be off", *check_words(i, chk), game=i)
        if any(not p["clip"]["scan"].get("hud_found", True) for p in g["parts"]) or g["nohud"]:
            iss.add(f"Game {i}: K/D/A HUD not found; every cut is labelled 'other'", "Kill counter not found", f"Game {i}",
                    "The kill counter isn't on screen here, so these cuts have no kill, death or assist color.", i)
        mk = []
        for p in g["parts"]:
            last = p["b"] >= p["clip"]["dur"]
            p["markers"] = sorted([m for m in p["clip"]["markers"] if p["a"] <= m["t"] and (m["t"] < p["b"] or last)], key=lambda m: m["t"])
            mk += p["markers"]
        nonred, red, by_key = number_markers(mk)
        sg = sc["games"].get(i, dict(cuts={}, start_notes=[], header="", lines=[]))
        if ("end", 1) in sg["cuts"] and nonred:
            nonred[-1]["ref"] += " End"; nonred[-1]["end"] = True
        g.update(script=sg, cuts=[], extras=[])
        missing_refs(i, sg, by_key, nonred, red, iss)
        for p in g["parts"]:
            c = p["clip"]
            cuts, pieces = in_window(build_pieces, p["a"], p["b"], p["markers"], c["events"], a)
            for ct in cuts:
                ct["ref"] = ct["marker"]["ref"]
                for f in ct["flags"]:
                    iss.add(f"Game {i} cut {ct['ref']}: {f}", *flag_words(i, ct, f), game=i, ref=ct["ref"])
            pieces = razor(pieces, [p["s"], p["e"]])
            ev = [e for e in c["events"] if p["a"] <= e["t"] <= p["b"]]
            for e in ev:
                totals[e["type"]] += 1
            if a.extras or not src:
                extra, pieces = fill_events(pieces, [e for e in ev if e["type"] in kinds], a.x_pre, a.x_post, a.x_join, "x_" if src else "")
                g["extras"] += extra
            else:
                extra = []
            for ct in cuts + extra:
                ct.update(game=i, clip=c, part=p)
            g["cuts"] += cuts
            c["windows"].append(pieces)
        for k, ct in enumerate(g["extras"], 1):
            ct["ref"] = f"+{k}" if src or g["cuts"] else str(k)
        g["by_key"] = {key: next((ct for ct in g["cuts"] if ct["marker"]["ref"] == m["ref"]), None) for key, m in by_key.items()}
    for c in clips:     # clips with every game skipped stay on the timeline uncut
        c["pieces"] = [p for w in c["windows"] for p in w]
        for lo, hi in holes(c["pieces"], c["dur"]):
            c["pieces"].append(dict(start=lo, end=hi, kind="gap", cut=None))
        c["pieces"].sort(key=lambda p: p["start"])

    # ---- Premiere XML ----
    say("PROGRESS 92 writing the Premiere XML")
    v0 = ffprobe_info(clips[0]["local"])
    keys = {p: k for k, p in enumerate(paths, 1)}
    for c in clips:
        ar = roles[c["local"]]
        same = [x for x in clips if x["local"] == c["local"]]
        c.update(n_audio=ar["streams"], channels=ar.get("channels") or [2] * ar["streams"], order=ar["order"], file_key=keys[c["local"]],
                 file_frames=c["frames"] if len(same) == 1 and not c["src"] else
                 max([int(ffprobe_info(c["local"])["dur"] * fps)] + [x["src"] + x["frames"] for x in same]))
    name = a.name
    safe = re.sub(r'[<>:"/\\|?*]', "_", name)
    out_dir = a.build or a.out
    os.makedirs(out_dir, exist_ok=True)
    seqs = [f"{name} - {'Script Cut' if src else 'KDA Cut'}{a.suffix}"] + ([f"{name} - DaVinci"] if drt_path else [])
    if drt_path and a.suffix:
        seqs[1] += a.suffix
    xml_path = os.path.join(out_dir, "import.xml" if a.build else f"{safe}_scriptcut.xml")
    doc = xml_doc(name, clips, fps, v0["width"], v0["height"], labels, a.gap, seqs[0], bool(drt_path))
    if drt_path and a.suffix:
        doc = doc.replace(f"<name>{escape(name)} - DaVinci</name>", f"<name>{escape(seqs[1])}</name>")
    open(xml_path, "w", encoding="utf-8").write(doc)

    # what the panel applies after importing the XML
    # Everything is a clip marker on the game footage (no sequence markers: the editor moves clips around).
    by_file, seq_pieces, pos = {}, [], 0.0
    note = lambda t, dur, nm, txt: dict(t=round(t, 3), dur=dur, name=nm, color=NOTE_COLOR, tag=NOTE_TAG, comment=txt)
    for c in clips:
        c["pos"] = pos
        for p in c["pieces"]:
            seq_pieces.append(dict(start=round(pos + p["start"], 3), end=round(pos + p["end"], 3), kind=p["kind"]))
        pos += c["frames"] / fps + a.gap
        by_file.setdefault(c["local"], dict(path=os.path.abspath(c["local"]), name=c["name"], markers=[]))
    for g in games:
        first = g["parts"][0]
        at0 = first["clip"]["src_in"] + (first["s"] if first["a"] else 0.0)
        cm = by_file[first["clip"]["local"]]["markers"]
        if g is games[0]:
            cm += [note(0.0, 0, "Intro note", n) for n in sc["intro_notes"]]
        for ct in g["cuts"]:
            m = ct["marker"]
            label = m["ref"] + ("" if ct["kind"] == "other" else f" ({ct['kind']})")
            by_file[ct["clip"]["local"]]["markers"].append(
                dict(t=round(m["t"] + ct["clip"]["src_in"], 3), dur=0, name=label, color=m["premiere_color"], tag=DV_TAG,
                     comment=f"Game {g['index']} cut {m['ref']} | DaVinci {m['color']}" + (f" | {m['note']}" if m.get("note") else "")))
        cm += [note(at0, 0, f"Game {g['index']} note", n) for n in g["script"]["start_notes"]]
        for key, notes in g["script"]["cuts"].items():
            ct = g["by_key"].get(key)
            if ct and notes:
                by_file[ct["clip"]["local"]]["markers"].append(
                    note(ct["start"] + ct["clip"]["src_in"], round(ct["end"] - ct["start"], 3),
                         f"Note G{g['index']} {ct['ref']}", " | ".join(notes)))
    clip_markers = list(by_file.values()) if src or drt_path else []
    for f in clip_markers:
        f["markers"].sort(key=lambda x: x["t"])
    vo_dir, vo = find_vo(folder) if folder and src else (None, [])
    if src and not vo:
        iss.add("no VO folder yet (looked for a folder with over 50 audio/video files, or one named VO / Voiceover / Script / Audio)",
                "Voiceover", "No voiceover yet", "I didn't find a voiceover folder. Build again once it's there, or import it yourself.")
    KINDS = ("kill", "death", "assist", "mixed", "other", "red")
    plan = dict(name=name, folder=folder, xml=os.path.abspath(xml_path), fps=fps, sequences=seqs, labels=labels,
                dv_tag=DV_TAG, note_tag=NOTE_TAG, note_color=NOTE_COLOR,
                clip_markers=clip_markers, gap=a.gap,
                pieces=seq_pieces, vo_dir=vo_dir, vo_files=vo, warnings=iss.lines,
                summary=[dict(game=g["index"], name=g["parts"][0]["clip"]["name"], cuts=len(g["cuts"]) + (0 if src else len(g["extras"])),
                              extras=len(g["extras"]) if src else 0,
                              kinds={k: sum(1 for ct in g["cuts"] + ([] if src else g["extras"]) if ct["kind"] == k) for k in KINDS},
                              audio=roles[g["parts"][0]["clip"]["local"]].get("roles")) for g in games])
    if not a.build:
        plan_path = os.path.join(a.out, f"{safe}_scriptcut.json")
        json.dump(plan, open(plan_path, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        say("PROGRESS 100 done")
        return say("RESULT " + os.path.abspath(plan_path))
    json.dump(plan, open(os.path.join(out_dir, "plan.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    build = dict(v=1, id=os.path.basename(out_dir.rstrip("\\/")), name=name, created=int(time.time() * 1000), folder=folder,
                 files=paths, script=src, drt=drt_path, sequence=seqs[0], labels=labels, totals=totals, asks=asks, edits=edits,
                 rows=game_rows(games), skipped=skipped, issues=iss.items, warnings=iss.lines, vo=len(vo),
                 games=[dict(n=g["index"], len=round(sum(p["e"] - p["s"] for p in g["parts"]), 1),
                             file=g["parts"][0]["clip"]["name"]) for g in games],
                 cuts=[cut_row(g, ct, bool(src)) for g in games
                       for ct in sorted(g["cuts"] + g["extras"], key=lambda x: (x["clip"]["index"], x["start"]))])
    path = os.path.join(out_dir, "build.json")
    json.dump(build, open(path, "w", encoding="utf-8"), indent=0, ensure_ascii=False)
    say("PROGRESS 95 ready to import")
    say("RESULT " + os.path.abspath(path))


def holes(pieces, dur):
    t, out = 0.0, []
    for p in sorted(pieces, key=lambda p: p["start"]):
        if p["start"] - t > 0.05:
            out.append((t, p["start"]))
        t = p["end"]
    if dur - t > 0.05:
        out.append((t, dur))
    return out


def game_rows(games):
    return [dict(n=g["index"], keys=g["keys"], midway=g["midway"],
                 parts=[dict(file=p["clip"]["name"], clip=p["clip"]["index"], s=round(p["s"], 1), e=round(p["e"], 1)) for p in g["parts"]])
            for g in games]


def cut_row(g, ct, scripted):
    """One line of the panel's list."""
    off, n = 0.0, dict(kill=0, death=0, assist=0)
    for p in g["parts"]:
        if p is ct["part"]:
            break
        off += p["e"] - p["s"]
    for e in ct["events"]:
        n[e["type"]] += 1
    words = ", ".join(f"{v} {k}{'s' if v > 1 else ''}" for k, v in n.items() if v)
    key = ct["marker"]["key"] if ct["marker"] else None
    keys = [key] + ([("end", 1)] if ct["marker"] and ct["marker"].get("end") else [])
    text = " ".join(l["text"] for l in g["script"].get("lines", []) if key and any(r in keys for r in l["refs"]))
    note = " / ".join(x for k in keys for x in g["script"]["cuts"].get(k, []))
    c = ct["clip"]
    kind = ct["kind"].replace("x_", "")
    return dict(g=g["index"], ref=ct["ref"], kind=kind, x=ct["marker"] is None and scripted, t=round(off + ct["start"] - ct["part"]["s"], 2),
                dur=round(ct["end"] - ct["start"], 2), src=round(c["src_in"] + ct["start"], 3), file=c["local"],
                seq=round(c["pos"] + ct["start"], 3), clip=f"G{g['index']} {ct['ref']} {kind.upper()}",
                has=[k for k, v in n.items() if v], words=words, kda="/".join(map(str, ct["events"][-1]["kda"])) if ct["events"] else "",
                note=note, text=text, pic=round(c["src_in"] + min(ct["events"][0]["t"] - 0.7 if ct["events"] else ct["marker"]["t"] + 2, ct["end"] - 0.6), 2))


def check_words(i, chk):
    """'MISMATCH events give (1, 7, 12), screen shows (1, 6, 12)' -> title, chip, detail for the panel."""
    m = re.findall(r"\((\d+), (\d+), (\d+)\)", chk)
    if len(m) == 2:
        off = [(w, int(x), int(y)) for w, x, y in zip(("kill", "death", "assist"), *m) if x != y]
        if len(off) == 1:
            w, x, y = off[0]
            t = f"{w.capitalize()} count is off by {'one' if abs(x - y) == 1 else abs(x - y)}"
            return t, f"Game {i}", f"I counted {x} {w}{'' if x == 1 else 's'}. The final score says {y}."
    return "Kill counter doesn't add up", f"Game {i}", "What I counted doesn't match the final score, so a color may be wrong."


def flag_words(i, ct, f):
    chip, m = f"G{i} cut {ct['ref']}", re.match(r"(\w+) ([\d.]+)s before the marker", f)
    if m:
        an = "An" if m[1] == "assist" else "A"
        return "Something happened before the marker", chip, f"{an} {m[1]} lands {m[2]} s before the marker."
    m = re.match(r"starts ([\d.]+)s after", f)
    if m:
        return "Cut starts late", chip, f"It starts {m[1]} s after its marker, because the cut before it runs that long."
    return "Hard to read", chip, "The kill counter was hidden around here, so the color may be wrong."


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")     # the panel reads UTF-8, whatever Windows is set to
    try:
        main()
    except Exception as e:
        say(f"ERROR {e if type(e) is RuntimeError else type(e).__name__ + ': ' + str(e)}")
        sys.exit(1)
