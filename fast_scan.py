"""Two-pass K/D/A scan.

Pass 1 (coarse): decode only keyframes (every ~2 s in these VODs), on the GPU when available.
         Decoding is the expensive part; skipping the in-between frames is ~10-15x faster.
Pass 2 (refine): for every place where the counter changed between two keyframes, decode just that
         window at 10 fps on the CPU (in parallel) to find the exact moment and reject misreads.
"""
import json, os, re, subprocess, threading
from concurrent.futures import ThreadPoolExecutor
import numpy as np

from read_kda import read_stack, load_templates, layout, adapted_templates, HERE
import hud_locate

X, Y, W, H = 1600, 0, 320, 40
FFMPEG = os.environ.get("KDA_FFMPEG", "ffmpeg")
REFINE_FPS = 10


def _vf(w, h, extra="", geom=None):
    """Filter that turns a frame into the native 320x40 strip. geom = HUD crop (x, y, cw, ch) in source
    pixels from hud_locate (game shrunk/moved/other resolution); None = full-screen 16:9 game."""
    if geom is None:
        return extra + ("" if (w, h) == (1920, 1080) else "scale=1920:1080,") + f"crop={W}:{H}:{X}:{Y},format=gray"
    x, y, cw, ch = geom
    pad = max(0, -x, -y, x + cw - w, y + ch - h)          # HUD rectangle partly outside the frame
    f = f"pad={w + 2 * pad}:{h + 2 * pad}:{pad}:{pad}," if pad else ""
    f += f"crop={cw}:{ch}:{x + pad}:{y + pad}"
    if (cw, ch) != (W, H):
        f += f",scale={W}:{H}:flags=" + ("area" if cw > W else "bicubic")
    return extra + f + ",format=gray"


def coarse(video, dur, w, h, progress=None, hw=True, geom=None, also=None):
    """Keyframe strips + their timestamps. also = (filter, file): a second picture of the same keyframes, written to that file."""
    vf = _vf(w, h, geom=geom) + ",showinfo"
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "info", "-y"] + (["-hwaccel", "cuda"] if hw else []) + ["-skip_frame", "nokey", "-i", video]
    if also:
        cmd += ["-filter_complex", f"[0:v]split=2[a][b];[a]{vf}[k];[b]{also[0]}[c]", "-map", "[k]", "-fps_mode", "passthrough", "-f", "rawvideo", "-",
                "-map", "[c]", "-fps_mode", "passthrough", "-f", "rawvideo", also[1]]
    else:
        cmd += ["-vf", vf, "-fps_mode", "passthrough", "-f", "rawvideo", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    times = []
    def read_err():
        for line in p.stderr:
            m = re.search(rb"pts_time:\s*([0-9.]+)", line)
            if m:
                times.append(float(m.group(1)))
                if progress and len(times) % 50 == 0:
                    progress(min(80, int(80 * times[-1] / max(dur, 1))), "keyframe pass")
    th = threading.Thread(target=read_err, daemon=True); th.start()
    frames = []
    while True:
        b = p.stdout.read(W * H)
        if len(b) < W * H:
            break
        frames.append(np.frombuffer(b, np.uint8).reshape(H, W))
    p.wait(); th.join()
    if not frames or len(times) < len(frames):
        if hw:                                   # no NVIDIA / CUDA problem: fall back to CPU
            return coarse(video, dur, w, h, progress, hw=False, geom=geom, also=also)
        raise RuntimeError("ffmpeg returned no keyframes")
    return np.stack(frames), np.array(times[:len(frames)])


def window(video, t0, t1, w, h, geom=None):
    """Strips at REFINE_FPS between t0 and t1 (input seek lands on the keyframe at t0)."""
    cmd = [FFMPEG, "-v", "error", "-ss", f"{max(0, t0):.3f}", "-i", video, "-t", f"{t1 - t0:.3f}",
           "-vf", _vf(w, h, f"fps={REFINE_FPS},", geom), "-f", "rawvideo", "-"]
    b = subprocess.run(cmd, capture_output=True).stdout
    n = len(b) // (W * H)
    arr = np.frombuffer(b[:n * W * H], np.uint8).reshape(n, H, W)
    return arr, max(0, t0) + np.arange(n) / REFINE_FPS


def clock_resets(reads):
    """Places where the game clock goes back: [(last time in the old game, first time in the new one, score there)].
    Only stretches where the clock runs steadily for 30 s count, so misread digits are never a new game. A score that
    simply carries on is a replay or a misread too, unless the clock fell by more than 5 minutes."""
    ck = [(float(t), c, k) for t, k, c in reads if c is not None]
    runs = []                                            # [first t, last t, last clock, first score, last score, offset]
    for i, (t, c, k) in enumerate(ck):
        nxt = ck[i + 1:i + 3]
        if len(nxt) < 2 or any(abs((a - b) - (t - c)) > 4 for a, b, _ in nxt):
            continue
        if runs and abs(runs[-1][5] - (t - c)) <= 4:
            runs[-1][1:3] = [t, c]; runs[-1][4:] = [k, t - c]
        else:
            runs.append([t, t, c, k, k, t - c])
    out, last = [], None
    for r in (r for r in runs if r[1] - r[0] >= 30):
        if last:
            back = last[2] - (r[0] - r[5])               # how far the clock went back
            carries_on = last[4] != (0, 0, 0) and r[3] != last[4] and all(a <= b for a, b in zip(last[4], r[3]))
            if back > (300 if carries_on else 20) and not (r[3] == last[4] and r[3] != (0, 0, 0)):
                out.append((last[1], r[0], r[3]))
        last = r
    return out


def scan(video, dur, w, h, progress=None, also=None, got=None):
    """also: see coarse. got(times) is called once that file is there."""
    if progress: progress(0, "finding the HUD")
    hud = hud_locate.find(video, dur, w, h)
    if hud is None and abs(w / h - 16 / 9) > 0.02:
        return dict(hud_found=False, hud_frames=0, read_ok=0, games=[], events=[], flags=[], keyframes=0, hud=None)
    geom = tuple(hud["crop"]) if hud else None
    arr, times = coarse(video, dur, w, h, progress, geom=geom, also=also)
    if got: got(times)
    lay = layout(arr)
    if lay is None:
        return dict(hud_found=False, hud_frames=0, read_ok=0, games=[], events=[], flags=[], keyframes=len(arr),
                    hud=hud)
    ref = np.load(os.path.join(HERE, "icon_ref.npy"))
    vec, lab = load_templates(os.path.join(HERE, "templates_default.npz"))
    if geom and tuple(geom[2:]) != (W, H):              # HUD not at native size: templates for this size
        vec, lab = adapted_templates(geom[2], geom[3], vec, lab)
    rows = read_stack(arr, ref, vec, lab, lay)
    reads = [(times[i], r["kda"], r["clock"]) for i, r in enumerate(rows) if r and r["kda"]]
    nhud = sum(r is not None for r in rows)

    # candidate changes on the coarse grid: (time of last old reading, time of first new reading, old, new)
    cands, cur, cur_t = [], None, None
    for t, kda, _ in reads:
        if cur is None:
            cur, cur_t = kda, t; continue
        if kda != cur:
            cands.append((cur_t, t, cur, kda))
        cur, cur_t = kda, t

    # refine every candidate window in parallel
    def refine(c):
        """Every value the counter settles on (3 reads in a row) inside the window, in order."""
        ta, tb, old, new = c
        # short unreadable stretch (dimmed HUD, a misread digit): look from the last keyframe that showed `old`;
        # long one (between games, 20-40 min): just the last 4 s, the change is then marked uncertain
        a2, t2 = window(video, ta if tb - ta <= 30 else tb - 4.0, tb + 1.5, w, h, geom)
        r2 = read_stack(a2, ref, vec, lab, lay)
        seq = [(float(t2[k]), r["kda"]) for k, r in enumerate(r2) if r and r["kda"]]
        steps, last, seen_old = [], old, False
        for k in range(len(seq) - 2):
            v = seq[k][1]
            if v == old: seen_old = True
            if v != last and seq[k + 1][1] == v and seq[k + 2][1] == v:
                unc = round(seq[k][0] - ta, 1) if not seen_old and not steps and seq[k][0] - ta > 1 else 0
                steps.append(dict(t=round(seq[k][0], 2), kda=v, unc=unc)); last = v
        # the window runs a bit past the keyframe, so it may already show the *next* change; stop at `new`
        for k, st in enumerate(steps):
            if st["kda"] == new:
                return dict(ok=True, steps=steps[:k + 1])
        return dict(ok=False, steps=steps)
    done = [0]
    def refine_p(c):
        r = refine(c); done[0] += 1
        if progress: progress(80 + int(19 * done[0] / max(1, len(cands))), "pinpointing changes")
        return r
    with ThreadPoolExecutor(max_workers=max(2, os.cpu_count() or 4)) as ex:
        refined = list(ex.map(refine_p, cands))

    # walk confirmed changes and clock resets in time order, split games, emit events
    games, ev, flags = [], [], []
    state = None
    first = reads[0] if reads else None
    if first:
        games.append(dict(start=round(float(first[0]), 2), first_kda=list(first[1]), last_kda=list(first[1])))
        state = first[1]
    clock_at = {round(float(t), 2): c for t, _, c in reads}
    resets = clock_resets(reads)

    def new_game(t, kda):
        games.append(dict(start=round(float(t), 2), first_kda=list(kda), last_kda=list(kda)))

    ri = 0
    for (ta, tb, old, new), r in zip(cands, refined):
        while ri < len(resets) and resets[ri][1] <= ta:  # clock went back while the score stayed 0/0/0
            if games[-1]["start"] <= resets[ri][0]:
                state = resets[ri][2]; new_game(resets[ri][1], state)
            ri += 1
        reset = ri < len(resets) and resets[ri][1] <= tb + 10   # the clock went back inside this change
        if reset:
            ri += 1
            zero = next((st for st in r["steps"] if st["kda"] == (0, 0, 0)), None)
            if state == (0, 0, 0) or new != (0, 0, 0) or not zero:
                state = new; new_game(tb, new); continue    # joined partway: the score is where it already was
        if not r["ok"]:
            continue                                     # misread at a keyframe; window didn't confirm it
        for st in r["steps"]:
            t, new = st["t"], st["kda"]
            if new == state:
                continue
            if new == (0, 0, 0) and state != (0, 0, 0):
                new_game(t, new); state = new; continue
            dk = [b - a for a, b in zip(state, new)]
            if any(x < 0 for x in dk):
                flags.append(dict(t=t, msg=f"decrease {state}->{new} ignored")); continue
            for typ, n in zip(("kill", "death", "assist"), dk):
                if n > 1:
                    flags.append(dict(t=t, msg=f"{typ} +{n} at once {state}->{new}"))
                for _ in range(n):
                    e = dict(t=t, type=typ, kda=list(new), clock=clock_at.get(round(float(tb), 2)), game=len(games))
                    if st["unc"]:
                        e["uncertain_s"] = st["unc"]
                    ev.append(e)
            state = new; games[-1]["last_kda"] = list(new)
    for ra, rb, kda in resets[ri:]:
        if games[-1]["start"] <= ra:
            new_game(rb, kda)

    # when each game is on screen, and what its clock showed at both ends (used to join a game split over two files)
    bounds = [g["start"] for g in games] + [float("inf")]
    for gi, g in enumerate(games):
        inside = [(float(t), c) for t, _, c in reads if bounds[gi] - 0.5 <= t < bounds[gi + 1] - 0.5]
        clocks = [c for _, c in inside if c is not None]
        g["end"] = round(inside[-1][0], 2) if inside else g["start"]
        g["first_clock"] = clocks[0] if clocks else None
        g["last_clock"] = clocks[-1] if clocks else None

    # independent end check: last value the keyframes showed steadily (2 in a row) before each game ended
    bounds = [g["start"] for g in games] + [float("inf")]
    for gi, g in enumerate(games):
        seen = [k for t, k, _ in reads if bounds[gi] <= t < bounds[gi + 1]]
        shown = None
        for k in range(1, len(seen)):
            if seen[k] == seen[k - 1]:
                shown = seen[k]
        n = {x: sum(1 for e in ev if e["game"] == gi + 1 and e["type"] == x) for x in ("kill", "death", "assist")}
        summed = tuple(a + b for a, b in zip(g["first_kda"], (n["kill"], n["death"], n["assist"])))
        if seen and seen[-1] == summed:                  # changed in the last seconds: only one keyframe shows it
            shown = summed
        g["final_on_screen"] = list(shown) if shown else None
        g["check"] = "ok" if shown == summed else f"MISMATCH events give {summed}, screen shows {shown}"
    return dict(hud_found=nhud > 10, hud_frames=nhud, hud=hud, read_ok=len(reads), keyframes=len(arr), layout=lay,
                candidates=len(cands), confirmed=sum(r["ok"] for r in refined),
                games=games, events=ev, flags=flags)
