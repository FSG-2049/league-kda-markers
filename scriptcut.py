"""Footage -> a cut, colour-labelled Premiere sequence with every kill, death and assist.

python scriptcut.py <folder with the game videos> [--kinds kill,death,assist] [--labels JSON] [--out DIR]
python scriptcut.py --files A.mp4 B.mp4
python scriptcut.py <folder> --peek          what is in there (instant, no scanning)

Writes <out>/<name>_scriptcut.xml (import into Premiere) and <name>_scriptcut.json (what the panel needs).
stdout: PROGRESS / RESULT / ERROR lines like scan.py.
(The file keeps this name because installed versions check an update for it before they take it.)

Rules:
  every kill, death and assist is a cut: --x-pre s before to --x-post s after, joined when closer than --x-join s
  label        = kill / death / assist / mixed (several kinds)
  between cuts = pieces labelled "gap" (left at Premiere's default label unless one is picked)
  games        = games.py: a file can hold one game or many, the rest of the tool only sees games
  nothing is removed: every game is on the timeline from its first to its last frame, cut into pieces.
  audio        = A1 full mix, A2 mic, A3 game, A4+ the rest (audio_roles.py decides per file)

Abilities (--abilities QWER, off unless asked for): every time the player uses one of them becomes a clip marker, around the
fights or in the whole game (abilities.py). They never change the cuts.

Add-ons: with an addon/ folder next to this file, addon/addon.py can put its own cuts on the timeline (see Build).
"""
import argparse, importlib.util, json, os, re, subprocess, sys, time, urllib.parse
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import audio_roles  # noqa: E402
import games as gm  # noqa: E402

API = 1             # what an add-on is written against; raise it when Build changes
DEFAULT_LABELS = {"kill": "Green", "death": "Magenta", "assist": "Cerulean", "mixed": "Mango", "gap": ""}   # real Premiere label names
VIDEO_EXT = (".mp4", ".mov", ".mkv", ".webm", ".avi")


def say(*a):
    print(*a, flush=True)


def natural(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def kda_scan(video, progress, bars=False):
    p = subprocess.Popen([sys.executable, "-u", os.path.join(HERE, "scan.py"), video] + (["--bars"] if bars else []), stdout=subprocess.PIPE,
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


def resolve_labels(picked, defaults=DEFAULT_LABELS):
    """Picked label names over the defaults -> (labels, warnings). Only "gap" may be blank: a cut without a label
    looks exactly like uncut footage in Premiere, so a blank pick falls back to the default."""
    labels, warnings = dict(defaults), []
    for k, v in (picked or {}).items():
        if v or k == "gap":
            labels[k] = v or ""
        else:
            warnings.append(f"no label colour picked for '{k}' cuts; using {defaults.get(k)}")
    return labels, warnings


def kind_of(types):
    s = set(types)
    return next(iter(s)) if len(s) == 1 else "mixed"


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


def xml_doc(name, games, fps, width, height, labels, gap_s=0.0, cut_name=None, raw_name=None):
    """games: one entry per clip on the timeline (index, name, local, frames, pieces, audio...). `src` = first frame of
    the clip in its file, `file_frames` = length of that file, `file_key` = same for clips cut from the same file.
    raw_name: also write a second sequence with that name, with the same clips uncut."""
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
                pos += fr(gap_s)   # empty space between games
        aud = "".join(f'<track premiereTrackType="Stereo" currentExplodedTrackIndex="{i % 2}" '
                      f'totalExplodedTrackCount="2">{"".join(t)}</track>' for i, t in enumerate(atracks))
        return (f'<sequence id="{seq_id}"><name>{escape(seq_name)}</name><duration>{pos}</duration>{rate}'
                f"<media><video><format><samplecharacteristics><width>{width}</width><height>{height}</height>{rate}"
                f"<pixelaspectratio>square</pixelaspectratio></samplecharacteristics></format>"
                f"<track>{''.join(vtrack)}</track></video>"
                f"<audio><numOutputChannels>2</numOutputChannels>{aud}</audio></media></sequence>")

    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4">'
            + sequence("cut", cut_name or f"{name} - {Build.title}", True)
            + (sequence("dv", raw_name, False) if raw_name else "") + "</xmeml>\n")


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


def frame(video, t, dst, w=480, h=270):
    """One picture, cropped to the middle of the fight (which also keeps the creator's webcam out)."""
    ff = os.environ.get("KDA_FFMPEG", "ffmpeg")
    subprocess.run([ff, "-v", "error", "-y", "-ss", f"{max(0, t):.2f}", "-i", video, "-frames:v", "1", "-vf",
                    f"crop=iw*0.46:ih*0.46:iw*0.29:ih*0.2,scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
                    "format=yuvj420p", "-strict", "unofficial", "-q:v", "5", dst], capture_output=True)


class Build:
    """One build from plain videos: every kill, death and assist is a cut. The steps an add-on may do differently are methods."""
    labels = DEFAULT_LABELS
    kinds = ("kill", "death", "assist", "mixed")
    title = "KDA Cut"           # the new sequence is called "<name> - <title>"
    raw = None                  # name of a second sequence with the clips uncut
    timeline = False            # True: the clips are given, so none is left out for having no game in it
    leads = False               # True: the cuts come from cuts() and the events outside them are extras ("+1", labels x_*)
    fill = True                 # cut the events that aren't in a cut yet
    expected = None             # (number of games there should be, what to say when it's another number)

    def __init__(self, a, folder):
        self.a, self.folder, self.iss = a, folder, Issues()

    @staticmethod
    def args(ap):
        """More command line options."""

    def label_warnings(self, labels):
        return []

    def source(self):
        """-> (clips in timeline order, frames per second)"""
        vids = self.a.files or [v["path"] for v in folder_videos(self.folder) if v["use"]]
        if not vids:
            raise RuntimeError(f"no game videos found in {self.folder}")
        info = [ffprobe_info(v) for v in vids]
        fps = info[0]["fps"]
        return [dict(index=i, name=os.path.basename(v), local=v, src=0, src_in=0.0, frames=int(round(f["dur"] * fps)),
                     dur=f["dur"], markers=[]) for i, (v, f) in enumerate(zip(vids, info), 1)], fps

    def live(self, clip, s0, s1, events, kinds):
        """The cuts of one game while the rest is still being read, for the panel's progress bars."""
        a = self.a
        return fill_events([dict(start=0, end=s1 - s0, kind="gap", cut=None)], [dict(e, t=e["t"] - s0) for e in events if e["type"] in kinds],
                           a.x_pre, a.x_post, a.x_join, "")[0]

    def begin_game(self, g):
        pass

    def cuts(self, g, p):
        """Cuts for one part of a game -> (cuts, pieces that cover the part)"""
        return [], [dict(start=p["a"], end=p["b"], kind="gap", cut=None)]

    def end_game(self, g):
        pass

    def words(self, g, ct):
        return dict(note="", text="")

    def plan(self, clips, games):
        """More for plan.json (what the panel does in Premiere)."""
        return {}

    def saved(self):
        """More for build.json (what the panel shows)."""
        return {}

    def peek(self, out):
        """Fills in what the panel shows before building; -> (video, seconds) for its picture."""
        out["videos"] = ([dict(path=f, name=os.path.basename(f), dur=round(ffprobe_info(f)["dur"], 1), use=True) for f in self.a.files]
                         if self.a.files else folder_videos(self.folder))
        used = [v for v in out["videos"] if v["use"]] or out["videos"]
        return (used[0]["path"], used[0]["dur"] * 0.4) if used else None


def build_class():
    """Build, or the add-on's version of it. An add-on that is there but doesn't load is an error, never a plain build."""
    path = os.path.join(HERE, "addon", "addon.py")
    if not os.path.isdir(os.path.dirname(path)):
        return Build
    try:
        sys.path.insert(0, os.path.dirname(path))
        spec = importlib.util.spec_from_file_location("addon", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if mod.API != API:
            raise RuntimeError(f"it is made for version {mod.API} of the build code, this is version {API}")
        return mod.make(sys.modules[__name__])
    except Exception as e:
        raise RuntimeError(f"the add-on in the addon folder doesn't load: {e}")


def peek(b):
    """What the panel shows before building. No K/D/A scanning."""
    out = dict(folder=b.folder, name=b.a.name, videos=[])
    hero = b.peek(out)
    if hero and b.a.hero:
        frame(hero[0], hero[1], b.a.hero, 704, 396)
        out["hero"] = b.a.hero if os.path.exists(b.a.hero) else None
    print("RESULT " + json.dumps(out), flush=True)


def main():
    cls = build_class()
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", nargs="?")
    ap.add_argument("--files", nargs="+", help="build from these videos instead of a folder")
    ap.add_argument("--name", help="project name (default: the folder, or the file)")
    ap.add_argument("--kinds", default="kill,death,assist", help="what to cut")
    ap.add_argument("--labels", help='JSON {"kill":"Green",...} with Premiere label names')
    ap.add_argument("--out", default=os.path.join(HERE, "out"))
    ap.add_argument("--gap", type=float, default=30.0, help="seconds of empty space between videos")
    ap.add_argument("--x-pre", type=float, default=3.0, help="seconds before the kill")
    ap.add_argument("--x-post", type=float, default=1.0, help="seconds after it")
    ap.add_argument("--x-join", type=float, default=4.0, help="closer together than this is one cut")
    ap.add_argument("--games", help='JSON corrections to the game list: {"skip":[],"join":[],"apart":[],"split":[]}')
    ap.add_argument("--ask", action="store_true", help="stop with CHECK <json> when the game list needs a look")
    ap.add_argument("--suffix", default="", help='added to the sequence names, e.g. " 2"')
    ap.add_argument("--build", help="folder for a saved build (build.json + plan.json) instead of --out")
    ap.add_argument("--abilities", default="", help="mark every use of these, e.g. QWER or R")
    ap.add_argument("--ab-when", choices=("fights", "game"), default="fights", help="only around kills, deaths, assists and cuts, or the whole game")
    ap.add_argument("--ab-pre", type=float, default=10.0, help="seconds before a kill, death or assist")
    ap.add_argument("--ab-post", type=float, default=3.0, help="seconds after it")
    ap.add_argument("--peek", action="store_true")
    ap.add_argument("--hero", help="with --peek: write a picture here")
    cls.args(ap)
    a = ap.parse_args()
    if not a.folder and not a.files:
        ap.error("give a folder or --files")
    folder = os.path.abspath(a.folder) if a.folder else None
    a.files = [os.path.abspath(f) for f in a.files or []]
    a.name = a.name or (os.path.basename(folder.rstrip("\\/")) if folder else os.path.splitext(os.path.basename(a.files[0]))[0]
                        + (f" + {len(a.files) - 1} more" if len(a.files) > 1 else ""))
    b = cls(a, folder)
    if a.peek:
        return peek(b)
    iss = b.iss
    labels, lab_warn = resolve_labels(json.loads(a.labels) if a.labels else {}, b.labels)
    for w in lab_warn + b.label_warnings(labels):
        iss.add(w, "Label colors", "Labels")
    edits = json.loads(a.games) if a.games else None
    kinds = [k for k in a.kinds.split(",") if k in ("kill", "death", "assist")]
    a.abilities = "".join(s for s in "QWER" if s in a.abilities.upper())

    clips, fps = b.source()

    # ---- scan each file once ----
    paths, scans = list(dict.fromkeys(c["local"] for c in clips)), {}
    for i, v in enumerate(paths):
        nm = os.path.basename(v)
        say(f"CLIP {json.dumps(dict(i=i + 1, n=len(paths), name=nm))}")
        prog = lambda p, i=i, nm=nm: say(f"PROGRESS {int(5 + 85 * (i + p / 100 * 0.9) / len(paths))} "
                                         f"file {i + 1}/{len(paths)}: reading K/D/A")
        prog(0)
        scans[v] = kda_scan(v, prog, bool(a.abilities))
        if a.build:     # draw it in the panel while the rest is still being read
            for c in [c for c in clips if c["local"] == v]:
                c["scan"] = scans[v]
                lo, hi = c["src_in"], c["src_in"] + c["dur"]
                ev = [e for e in scans[v].get("events", []) if lo <= e["t"] <= hi]
                gs = [g for g in scans[v].get("games", []) if g["start"] < hi and g.get("end", hi) > lo and g.get("end", hi) - g["start"] >= 20]
                spans = [(lo, hi)] if len(gs) < 2 else [(g["start"], g["end"]) for g in gs]
                for s0, s1 in spans:
                    here = [e for e in ev if s0 <= e["t"] <= s1]
                    bars = [[round(100 * x["start"] / (s1 - s0), 2), x["kind"]] for x in b.live(c, s0, s1, here, kinds)]
                    if gs or b.timeline:
                        say("GAME " + json.dumps(dict(cuts=bars)))
    if not b.timeline:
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
    games, asks, skipped = gm.find_games(clips, b.expected, edits)
    if a.ask and asks:
        path = os.path.join(a.build or a.out, "check.json"); os.makedirs(os.path.dirname(path), exist_ok=True)
        json.dump(dict(asks=asks, expected=b.expected[0] if b.expected else 0, games=game_rows(games), skipped=skipped), open(path, "w", encoding="utf-8"), indent=1)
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
        g.update(cuts=[], extras=[])
        b.begin_game(g)
        for p in g["parts"]:
            c = p["clip"]
            cuts, pieces = b.cuts(g, p)
            pieces = razor(pieces, [p["s"], p["e"]])
            ev = [e for e in c["events"] if p["a"] <= e["t"] <= p["b"]]
            for e in ev:
                totals[e["type"]] += 1
            if b.fill:
                extra, pieces = fill_events(pieces, [e for e in ev if e["type"] in kinds], a.x_pre, a.x_post, a.x_join, "x_" if b.leads else "")
                g["extras"] += extra
            else:
                extra = []
            for ct in cuts + extra:
                ct.update(game=i, clip=c, part=p)
            g["cuts"] += cuts
            c["windows"].append(pieces)
        for k, ct in enumerate(g["extras"], 1):
            ct["ref"] = f"+{k}" if b.leads or g["cuts"] else str(k)
        b.end_game(g)
    for c in clips:     # clips with every game skipped stay on the timeline uncut
        c["pieces"] = [p for w in c["windows"] for p in w]
        for lo, hi in holes(c["pieces"], c["dur"]):
            c["pieces"].append(dict(start=lo, end=hi, kind="gap", cut=None))
        c["pieces"].sort(key=lambda p: p["start"])

    used = mark_abilities(a, games, iss) if a.abilities else None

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
    seqs = [f"{name} - {b.title}{a.suffix}"] + ([b.raw + a.suffix] if b.raw else [])
    xml_path = os.path.join(out_dir, "import.xml" if a.build else f"{safe}_scriptcut.xml")
    doc = xml_doc(name, clips, fps, v0["width"], v0["height"], labels, a.gap, seqs[0], seqs[1] if b.raw else None)
    open(xml_path, "w", encoding="utf-8").write(doc)

    # what the panel applies after importing the XML
    seq_pieces, pos = [], 0.0
    for c in clips:
        c["pos"] = pos
        for p in c["pieces"]:
            seq_pieces.append(dict(start=round(pos + p["start"], 3), end=round(pos + p["end"], 3), kind=p["kind"]))
        pos += c["frames"] / fps + a.gap
    more = b.plan(clips, games)
    plan = dict(name=name, folder=folder, xml=os.path.abspath(xml_path), fps=fps, sequences=seqs, labels=labels,
                gap=a.gap, pieces=seq_pieces, warnings=iss.lines, **more, **(dict(abilities=used["files"]) if used else {}),
                summary=[dict(game=g["index"], name=g["parts"][0]["clip"]["name"], cuts=len(g["cuts"]) + (0 if b.leads else len(g["extras"])),
                              extras=len(g["extras"]) if b.leads else 0,
                              kinds={k: sum(1 for ct in g["cuts"] + ([] if b.leads else g["extras"]) if ct["kind"] == k) for k in b.kinds},
                              audio=roles[g["parts"][0]["clip"]["local"]].get("roles")) for g in games])
    if not a.build:
        plan_path = os.path.join(a.out, f"{safe}_scriptcut.json")
        json.dump(plan, open(plan_path, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        say("PROGRESS 100 done")
        return say("RESULT " + os.path.abspath(plan_path))
    json.dump(plan, open(os.path.join(out_dir, "plan.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    out = dict(v=1, id=os.path.basename(out_dir.rstrip("\\/")), name=name, created=int(time.time() * 1000), folder=folder,
                 files=paths, sequence=seqs[0], labels=labels, totals=totals, asks=asks, edits=edits, **(dict(abilities=used["build"]) if used else {}),
                 rows=game_rows(games), skipped=skipped, issues=iss.items, warnings=iss.lines, **b.saved(),
                 games=[dict(n=g["index"], len=round(sum(p["e"] - p["s"] for p in g["parts"]), 1),
                             file=g["parts"][0]["clip"]["name"]) for g in games],
                 cuts=[cut_row(g, ct, b) for g in games
                       for ct in sorted(g["cuts"] + g["extras"], key=lambda x: (x["clip"]["index"], x["start"]))])
    path = os.path.join(out_dir, "build.json")
    json.dump(out, open(path, "w", encoding="utf-8"), indent=0, ensure_ascii=False)
    say("PROGRESS 95 ready to import")
    say("RESULT " + os.path.abspath(path))


def mark_abilities(a, games, iss):
    """Every use of the chosen abilities. -> dict(files=[what gets which markers], build=what the panel shows); each cut gets its own
    in ct["used"]. A video whose ability bar can't be read is reported, it never stops the build."""
    import abilities as ab
    by_file, files = {}, []
    out = dict(slots=a.abilities, when=a.ab_when, count={s: 0 for s in a.abilities}, champs={})
    for g in games:
        for p in g["parts"]:
            by_file.setdefault(p["clip"]["local"], []).append((g, p))
    for n, (video, parts) in enumerate(by_file.items(), 1):
        name = os.path.basename(video); tell = lambda x: say("ABILITIES " + json.dumps(dict(i=n, n=len(by_file), name=name, pct=int(100 * x))))
        tell(0)
        spans, within = [], []
        for g, p in parts:
            c = p["clip"]; at = c["src_in"]; spans.append((at + p["s"], at + p["e"]))
            within += [(at + e["t"] - a.ab_pre, at + e["t"] + a.ab_post) for e in c["events"] if p["a"] <= e["t"] <= p["b"]]
            within += [(at + ct["start"], at + ct["end"]) for ct in g["cuts"] + g["extras"] if ct["clip"] is c]
        try:
            casts, bar = ab.find_casts(video, ab.base_of(video), a.abilities, spans, within if a.ab_when == "fights" else None, tell)
        except Exception as e:
            casts, bar = None, None
            iss.add(f"{name}: abilities not read ({type(e).__name__}: {e})")
        if casts is None:
            iss.add(f"{name}: no ability bar found, so no abilities are marked", "Abilities not marked", name, f"I couldn't read the ability bar in {name}.")
            continue
        marks = {}
        for (g, p), (lo, hi) in zip(parts, spans):
            at = p["clip"]["src_in"]; who = ab.who(bar, lo, hi)
            if who:
                out["champs"][str(g["index"])] = who
                if a.build:
                    ab.icons(who[0], os.path.join(os.path.dirname(os.path.abspath(a.build)), "_icons"))
            mine = [ct for ct in g["cuts"] + g["extras"] if ct["part"] is p]
            for t, s in casts:
                if not lo <= t <= hi:
                    continue
                marks[(t, s)] = dict(t=t, slot=s, text=f"{who[1] + ' ' if who else ''}{s}, game {g['index']}")
                near = min(mine, key=lambda ct: cast_gap(ct, t - at, a), default=None)
                if near and cast_gap(near, t - at, a) < 1e9:
                    near.setdefault("used", []).append((s, t - at))
        for t, s in marks:
            out["count"][s] += 1
        files.append(dict(path=os.path.abspath(video), name=name, marks=[marks[k] for k in sorted(marks)]))
    return dict(files=files, build=out)


def cast_gap(ct, t, a):
    """How far a cast is from a cut: 0 inside it. Too far to belong to it: 1e9"""
    lo = min([ct["start"]] + [e["t"] - a.ab_pre for e in ct["events"]]); hi = max([ct["end"]] + [e["t"] + a.ab_post for e in ct["events"]])
    if not lo <= t <= hi:
        return 1e9
    return max(ct["start"] - t, t - ct["end"], 0)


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


def cut_row(g, ct, build):
    """One line of the panel's list."""
    off, n = 0.0, dict(kill=0, death=0, assist=0)
    for p in g["parts"]:
        if p is ct["part"]:
            break
        off += p["e"] - p["s"]
    for e in ct["events"]:
        n[e["type"]] += 1
    words = ", ".join(f"{v} {k}{'s' if v > 1 else ''}" for k, v in n.items() if v)
    c = ct["clip"]
    kind = ct["kind"].replace("x_", "")
    look = ct["events"][0]["t"] - 0.7 if ct["events"] else ct["look"]      # the moment for the picture
    more = dict(used=[[s, round(off + t - ct["part"]["s"], 1)] for s, t in sorted(ct["used"], key=lambda x: x[1])]) if ct.get("used") else {}
    return dict(g=g["index"], ref=ct["ref"], kind=kind, x=ct["marker"] is None and build.leads, t=round(off + ct["start"] - ct["part"]["s"], 2),
                dur=round(ct["end"] - ct["start"], 2), src=round(c["src_in"] + ct["start"], 3), file=c["local"],
                seq=round(c["pos"] + ct["start"], 3), clip=f"G{g['index']} {ct['ref']} {kind.upper()}",
                has=[k for k, v in n.items() if v], words=words, kda="/".join(map(str, ct["events"][-1]["kda"])) if ct["events"] else "",
                pic=round(c["src_in"] + min(look, ct["end"] - 0.6), 2), **more, **build.words(g, ct))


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


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")     # the panel reads UTF-8, whatever Windows is set to
    try:
        main()
    except Exception as e:
        say(f"ERROR {e if type(e) is RuntimeError else type(e).__name__ + ': ' + str(e)}")
        sys.exit(1)
