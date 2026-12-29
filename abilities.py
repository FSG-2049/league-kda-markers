"""When the player uses Q, W, E and R, read from the ability bar at the bottom of the screen.

A cast = an ability that was ready starts counting down (or its charge number drops). Being stunned, dead or out of mana
is not a cast. Three steps, so only a small part of the video has to be decoded:
  1. locate   where the ability bar is and how big it is drawn (every player sets that differently)
  2. coarse   the bar on every keyframe (about every 2 s), next to the kill counter when that is read too
  3. looks    10 frames per second, only between the keyframes where an ability changed

python abilities.py --look A.mp4 B.mp4 --icons DIR     which champions are played (for the panel), icons written to DIR
"""
import collections, glob, hashlib, json, os, queue, re, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
import cv2, numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
FFMPEG = os.environ.get("KDA_FFMPEG", "ffmpeg")
FFPROBE = os.environ.get("KDA_FFPROBE", "ffprobe")
VERSION = 1                                  # bump when the reading changes, so saved results are redone

SLOTS = "QWER"
W, H = 252, 46                               # the crop every frame is brought to: the bar as it is in a full-screen 1080p game
BAR = (802, 989)                             # where that crop starts in such a game
SX, SY, N = (5, 49, 93, 137), 3, 40          # the four icons in it
COIN, EDGE = (1066, 1052), (766, 980)        # where the two shapes used to find it start
FPS = 10
LEAD = 13.0                                  # an ability that stays switched on counts down up to this long after it was used
CUVID = {"h264": "h264_cuvid", "hevc": "hevc_cuvid", "av1": "av1_cuvid", "vp9": "vp9_cuvid"}

_data = None


def data():
    global _data
    if _data is None:
        z = np.load(os.path.join(HERE, "abilities.npz"))
        _data = {k: z[k] for k in z.files}
        t = np.load(os.path.join(HERE, "templates_default.npz")); num = np.array([str(x).isdigit() for x in t["lab"]])     # the kill counter's
        _data["dig"] = np.concatenate([_data["dig"].astype(np.float32) / 255, t["vec"][num]])
        _data["dlab"] = [str(int(x)) for x in list(_data["dlab"]) + list(t["lab"][num])]
    return _data


def probe(video):
    j = json.loads(subprocess.check_output([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                                            "stream=width,height,codec_name:format=duration", "-of", "json", video]))
    s = j["streams"][0]
    return dict(w=s["width"], h=s["height"], codec=s.get("codec_name", ""), dur=float(j["format"]["duration"]))


# ---------- 1. where the bar is ----------
def edges(a):
    a = a.astype(np.float32)
    return np.minimum(np.hypot(cv2.Sobel(a, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(a, cv2.CV_32F, 0, 1, ksize=3)), 200)


def edge_mask():
    """The parts of the bar that look the same for every champion: frames of the slots and of the bar itself."""
    m = np.ones((76, 300), np.float32)
    for x in range(41, 217, 44):
        m[15:49, x + 3:x + 37] = 0; m[42:62, x - 7:x + 38] = 0
    for x in (8, 224, 257):
        m[14:40, x + 2:x + 28] = 0
    m[32:52, 215:265] = 0; m[62:, 80:200] = 0
    return m


def lower(video, t, p):
    """The lower half of one frame."""
    y = p["h"] // 2 // 2 * 2
    b = subprocess.run([FFMPEG, "-v", "error", "-ss", f"{t:.2f}", "-i", video, "-frames:v", "1", "-vf",
                        f"crop={p['w']}:{p['h'] - y}:0:{y},format=bgr24", "-f", "rawvideo", "-"], capture_output=True).stdout
    return np.frombuffer(b, np.uint8).reshape(p["h"] - y, p["w"], 3) if len(b) == p["w"] * (p["h"] - y) * 3 else None


def locate(video, p, times):
    """-> (where, the bar in every frame it was seen in) or (None, []). where = dict(crop=(x, y, w, h) in the video, scale, hits)"""
    d = data(); y0 = p["h"] // 2 // 2 * 2; base = p["h"] / 1080.0; coin = d["coin"].astype(np.float32)
    with ThreadPoolExecutor(6) as ex:
        frames = [f for f in ex.map(lambda t: lower(video, t, p), times) if f is not None]
        gray = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in frames]

        def coins(scales, idx, thr, box=None):               # box = x0, y0, x1, y1 to look in
            bx, by, x1, y1 = [int(v) for v in box or (0, 0, p["w"], p["h"])]; bx, by = max(0, bx), max(0, by)

            def one(j):
                s, i = j
                im = cv2.resize(gray[i][by:y1, bx:x1], None, fx=1 / s, fy=1 / s, interpolation=cv2.INTER_AREA if s > 1 else cv2.INTER_LINEAR)
                m = cv2.matchTemplate(im.astype(np.float32), coin, cv2.TM_CCOEFF_NORMED)
                _, sc, _, (x, y) = cv2.minMaxLoc(m)
                return s, i, sc, bx + x * s, by + y * s
            best = (0, 0, None, 0, 0, [])
            res = [r for r in ex.map(one, [(s, i) for s in scales for i in idx]) if r[2] >= thr]
            for s in scales:
                here = [r for r in res if r[0] == s]
                for r in here:                               # the same place in several frames
                    near = [q for q in here if abs(q[3] - r[3]) < 4 and abs(q[4] - r[4]) < 4]
                    c = (len(near), float(np.mean([q[2] for q in near])), s, float(np.median([q[3] for q in near])), float(np.median([q[4] for q in near])), [q[1] for q in near])
                    if c[0] * c[1] > best[0] * best[1]:
                        best = c
            return best
        def more(a, b):
            return a if a[0] * a[1] >= b[0] * b[1] else b

        def around(s, x, y, m=12):
            return x - m * s, y - m * s, x + (coin.shape[1] + m) * s, y + (coin.shape[0] + m) * s
        nx, ny = COIN[0] * base, COIN[1] * base - y0
        best = coins([base], range(len(gray)), 0.72, around(base, nx, ny, 4))           # the usual size and place
        if best[0] < max(2, len(gray) // 4):
            sizes = base * np.arange(0.6, 1.61, 0.04)
            best = more(best, coins(sizes, range(len(gray)), 0.72, (p["w"] * .5, p["h"] * .4, p["w"] * .7, p["h"])))        # the game fills the picture
            if best[0] < 3:
                best = more(best, coins(sizes, range(0, len(gray), 2), 0.72))            # a smaller game somewhere in it
            if best[0] < 2:
                return None, []
            best = coins(best[2] + base * np.arange(-0.04, 0.041, 0.01), range(len(gray)), 0.72, around(best[2], best[3], best[4]))
    hits, _, s, cx, cy, seen = best
    if hits < 2:
        return None, []
    # the coin is far from the abilities, so a small error in size matters: line up the frames of the slots
    e = np.median([edges(gray[i]) for i in seen], 0).astype(np.float32); ref = d["bar"].astype(np.float32); mask = edge_mask(); top = (-1, None)
    for f in np.arange(-0.03, 0.0301, 0.0025):
        z = s * (1 + f); x = cx + (EDGE[0] - COIN[0]) * z; y = cy + (EDGE[1] - COIN[1]) * z; pad = 8 * z
        x0, yy = int(x - pad), int(y - pad); w, h = int(ref.shape[1] * z + 2 * pad), int(ref.shape[0] * z + 2 * pad)
        im = e[max(0, yy):yy + h, max(0, x0):x0 + w]
        im = cv2.resize(im, None, fx=1 / z, fy=1 / z, interpolation=cv2.INTER_AREA if z > 1 else cv2.INTER_LINEAR)
        if im.shape[0] < ref.shape[0] or im.shape[1] < ref.shape[1]:
            continue
        m = cv2.matchTemplate(im, ref, cv2.TM_CCOEFF_NORMED, mask=mask); m[~np.isfinite(m)] = -1
        _, sc, _, (mx, my) = cv2.minMaxLoc(m)
        if sc > top[0]:
            top = (sc, z, max(0, x0) + mx * z, max(0, yy) + my * z)
    if top[1] is None:
        return None, []
    sc, z, x, y = top
    if abs(z / base - 1) < 0.006:
        z = base
    crop = tuple(int(round(v)) for v in (x + (BAR[0] - EDGE[0]) * z, y0 + y + (BAR[1] - EDGE[1]) * z, W * z, H * z))
    if crop[0] < 0 or crop[1] < 0 or crop[0] + crop[2] > p["w"] or crop[1] + crop[3] > p["h"]:
        return None, []
    cut = [cv2.resize(frames[i][crop[1] - y0:crop[1] - y0 + crop[3], crop[0]:crop[0] + crop[2]], (W, H), interpolation=cv2.INTER_AREA if z > 1 else cv2.INTER_LINEAR)[..., ::-1] for i in seen]
    return dict(crop=crop, scale=round(float(z / base), 3), hits=hits, frames=len(frames), score=round(float(sc), 3)), cut


# ---------- which champion ----------
def icon_vec(a):
    """What identifies an icon: its middle, without the mana cost on top and the charge number. a = 40 x 40 x colors"""
    x = cv2.GaussianBlur(a[14:36, 4:28].astype(np.float32).mean(2), (0, 0), 1).ravel()
    x = x - x.mean()
    return x / (np.linalg.norm(x) + 1e-6)


def champion(vecs):
    """vecs: (4, n) -> (id, name, score 0..1) or None. Three of the four icons have to fit: one can be on cooldown."""
    d = data(); sc = np.sort((d["vec"].astype(np.float32) * vecs[None]).sum(2), 1)[:, 1:].mean(1); o = sc.argsort()[::-1]
    if sc[o[0]] < 0.5 or sc[o[0]] - sc[o[1]] < 0.12:
        return None
    return str(d["ids"][o[0]]), str(d["names"][o[0]]), round(float(sc[o[0]]), 2)


def bar_vecs(a):
    return np.array([icon_vec(a[SY:SY + N, x:x + N]) for x in SX])


def icons(champ, folder):
    """Writes <champ>.jpg (portrait) and <champ>_Q.jpg ... into folder."""
    d = data(); i = list(d["ids"]).index(champ); n = len(d["ids"]); os.makedirs(folder, exist_ok=True)
    for k, name in [(i, champ)] + [(n + 4 * i + j, f"{champ}_{s}") for j, s in enumerate(SLOTS)]:
        p = os.path.join(folder, name + ".jpg")
        if not os.path.exists(p):                       # two videos at once can write the same icon
            open(p, "wb").write(d["jpg"][d["ends"][k - 1] if k else 0:d["ends"][k]].tobytes())


# ---------- reading the bar ----------
def digits(c, hmin, hmax):
    m = float(c.max())
    if m < 170:
        return None
    n, l, st, _ = cv2.connectedComponentsWithStats((c > m * .62).astype(np.uint8), 8)
    d, out, dots = data(), [], []
    for k in range(1, n):
        x, y, w, h, _ = st[k]
        if h <= 3 and w <= 3:
            dots.append((x, y)); continue
        if not hmin <= h <= hmax or not 2 <= w <= 10:
            continue
        im = cv2.resize(c[y:y + h, x:x + w].astype(np.float32) / m * (l[y:y + h, x:x + w] == k), (10, 14), interpolation=cv2.INTER_AREA)
        off = np.abs(d["dig"] - np.concatenate([im.ravel(), [w / 10, h / 10]])).mean(1); j = int(off.argmin())
        if off[j] < .18:
            out.append((x, y, d["dlab"][j], x + w))
    return sorted(out), dots


def countdown(c):
    """Seconds shown on an icon, or None."""
    r = digits(c[8:31, 3:37].min(2), 8, 11)
    if not r:
        return None
    g = [q for q in r[0] if 4 <= q[1] <= 11]
    if not g or len(g) > 3 or any(b[0] - a[0] > 12 for a, b in zip(g, g[1:])):
        return None
    s = "".join(q[2] for q in g); off = (g[0][0] + g[-1][3]) / 2 - 17          # the number is always in the middle of the icon
    if len(g) > 1 and sum(g[0][3] <= d[0] < g[1][0] for d in r[1]) == 2 and abs(off) < 3:
        return float(int(s[0]) * 60 + int(s[1:]))       # 1:08
    if len(s) == 2 and (s[0] == "0" or any(g[0][0] < d[0] < g[1][0] and d[1] > g[0][1] + 5 for d in r[1])):
        return int(s[1]) / 10 if s[0] == "0" else None
    if len(s) == 1 and 3 < off < 9:                     # the last digit of "0.4"
        return int(s) / 10
    return float(int(s)) if abs(off) < 3 else None


def charge(c):
    r = digits(c[26:39, 27:39].min(2), 7, 10)
    return int(r[0][0][2]) if r and len(r[0]) == 1 else None


def states(a):
    """Frames (n, H, W, 3) -> {slot: dict(lit=usable now, num=countdown, chg=charges, v=what the icon looks like)}"""
    out = {}
    for s, x in zip(SLOTS, SX):
        c = a[:, SY:SY + N, x:x + N]
        key = a[:, SY + 36:SY + 43, max(0, x - 5):x + 4].astype(np.int16)
        lit = (key[..., 0] - key[..., 2]).max((1, 2)) > 60              # the key letter is yellow when the ability can be used
        white = (c[:, 12:28, 8:32].min(3) > 205).mean((1, 2))
        num = [None if w < (.03 if l else .008) else countdown(c[i]) for i, (l, w) in enumerate(zip(lit, white))]
        lit = lit & np.array([x is None for x in num], bool)            # the glow of the ability next to it can light up the letter
        out[s] = dict(lit=lit, num=np.array([-1 if x is None else x for x in num], np.float32),
                      chg=np.array([-1 if x is None else x for x in map(charge, c)], np.int16),
                      v=np.array([cv2.resize(i, (8, 6), interpolation=cv2.INTER_AREA) for i in c[:, 13:38, 3:37]], np.uint8).reshape(len(c), 144))
    return out


def part(q, i, j):
    return {k: v[i:j] for k, v in q.items()}


def has_charges(q):
    return bool((q["lit"] & (q["chg"] >= 0)).sum() > .5 * max(1, q["lit"].sum()))


# ---------- 2. keyframes ----------
def crop_filter(where):
    x, y, w, h = where["crop"]
    return f"crop={w}:{h}:{x}:{y}" + ("" if (w, h) == (W, H) else f",scale={W}:{H}:flags=" + ("area" if w > W else "bicubic")) + ",format=rgb24"


def coarse(video, where, progress=None, hw=True):
    p = subprocess.Popen([FFMPEG, "-hide_banner", "-loglevel", "info"] + (["-hwaccel", "cuda"] if hw else []) +
                         ["-skip_frame", "nokey", "-i", video, "-vf", crop_filter(where) + ",showinfo", "-fps_mode", "passthrough",
                          "-f", "rawvideo", "-"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    times = []

    def read():
        for line in p.stderr:
            m = re.search(rb"pts_time:\s*([0-9.]+)", line)
            if m:
                times.append(float(m.group(1)))
                if progress and len(times) % 50 == 0:
                    progress(times[-1])
    th = threading.Thread(target=read, daemon=True); th.start()
    b = p.stdout.read(); p.wait(); th.join()
    n = min(len(b) // (W * H * 3), len(times))
    if not n:
        if hw:
            return coarse(video, where, progress, False)
        raise RuntimeError("ffmpeg returned no keyframes")
    return np.frombuffer(b[:n * W * H * 3], np.uint8).reshape(n, H, W, 3), np.array(times[:n])


def gaps(t, S, slots):
    """Keyframes i where one of these abilities was used between i and i + 1."""
    out = set()
    for s in slots:
        q = S[s]; lit = q["lit"]; has = has_charges(q)
        if not lit.any():
            continue
        diff = np.abs(q["v"].astype(np.float32) - np.median(q["v"][lit], 0)).mean(1); last = None
        for i in range(len(t)):
            if lit[i]:
                st = ("on" if has or diff[i] < 25 else "active", None, q["chg"][i] if has and q["chg"][i] >= 0 else None)
            elif q["num"][i] >= 0:
                st = ("cd", q["num"][i], 0)
            elif last is None and i:
                st = ("off", None, None)
            else:
                continue
            if last is not None:
                j, was = last; dt = t[i] - t[j]
                hit = (was[0] != "cd" or st[1] > was[1] - dt + 1.2) if st[0] == "cd" else st[0] == "active" and was[0] != "active"
                hit = hit or (has and st[2] is not None and was[2] is not None and st[2] < was[2])
                if hit and dt <= 12:
                    out.update(range(j, i))
            last = (i, st)
    return sorted(out)


# ---------- 3. short looks ----------
def look(video, p, where, wins, gpu):
    """The bar at 10 frames per second in each window -> [(times, states)]"""
    x, y, w, h = where["crop"]
    if gpu:
        x0, y0 = x // 16 * 16, y // 4 * 4; x1, y1 = min(p["w"], -(-(x + w) // 16) * 16), min(p["h"], -(-(y + h) // 4) * 4)
        dec = ["-c:v", CUVID[p["codec"]], "-crop", f"{y0}x{p['h'] - y1}x{x0}x{p['w'] - x1}"]
        vf = crop_filter(dict(crop=(x - x0, y - y0, w, h)))
    else:
        dec, vf = ["-threads", "8", "-skip_loop_filter", "all", "-flags2", "fast"], crop_filter(where)
    fd, lst = tempfile.mkstemp(".txt", "looks_")
    with os.fdopen(fd, "w", encoding="utf8") as f:
        name = "file:" + os.path.abspath(video).replace("\\", "/").replace("'", "'\\''")
        f.write("ffconcat version 1.0\n" + "".join(f"file '{name}'\ninpoint {a + .05:.4f}\noutpoint {b + .05:.4f}\nduration {b - a:.4f}\n" for a, b in wins))
        # a hair after the keyframe the window starts on: just before it would mean the keyframe before that
    try:
        r = subprocess.run([FFMPEG, "-v", "error"] + dec + ["-f", "concat", "-safe", "0", "-i", lst, "-vf", f"fps={FPS}," + vf,
                                                            "-f", "rawvideo", "-"], capture_output=True)
    finally:
        os.remove(lst)
    raw, total = r.stdout, sum(b - a for a, b in wins)
    if abs(len(raw) // (W * H * 3) / FPS - total) > .5 + .02 * len(wins):
        if gpu:
            return None
        raw = b""                                       # one by one: slower, but each window can't move the others
        for a, b in wins:
            n = int(round((b - a) * FPS)); f = subprocess.run([FFMPEG, "-v", "error", "-ss", f"{a:.4f}", "-i", video, "-t", f"{b - a + .2:.3f}", "-vf",
                                                               f"fps={FPS}," + vf, "-f", "rawvideo", "-"], capture_output=True).stdout
            f = f[:n * W * H * 3]; raw += f + b"\0" * (n * W * H * 3 - len(f))
    n = len(raw) // (W * H * 3)
    S = states(np.frombuffer(raw[:n * W * H * 3], np.uint8).reshape(n, H, W, 3)); T = np.arange(n) / FPS; out, off = [], 0.0
    for a, b in wins:
        i, j = int(round(off * FPS)), min(n, int(round((off + b - a) * FPS)))
        out.append((a + T[i:j] - off, {s: part(q, i, j) for s, q in S.items()})); off += b - a
    return out


def slot_events(t, q, was_ready, before=None):
    """[(time, countdown it started with)] for one ability in one stretch of frames. before = (time, countdown) last seen before it."""
    lit, num = q["lit"], q["num"]; n = len(t); out = []
    prev_t, prev = before or (None, None); good = prev; lastlit = t[0] if was_ready and n else None
    for i in range(n):
        if lit[i]:
            lastlit = t[i]
            if i + 2 >= n or (lit[i + 1] and lit[i + 2]) or (i and lit[i - 1]):
                prev = None                              # one flashed frame doesn't end a countdown
            continue
        x = num[i]
        if x <= 0:
            continue
        nx = next((num[j] for j in range(i + 1, min(n, i + 4)) if num[j] >= 0), None)
        if (nx is None or not x - 1.3 <= nx <= x + .1) and not (prev is None and x <= .6):
            continue                                     # the number has to hold: no single misreads
        if prev is not None and x < prev - (t[i] - prev_t) - 8 and t[i] - prev_t < 3:
            continue
        carries_on = prev_t is not None and good is not None and abs(good - (t[i] - prev_t) - x) <= 1.6 and x > 1      # the mouse was over it
        jumped = prev_t is not None and prev is not None and t[i] - prev_t <= 1.0
        if not carries_on and not jumped and (lastlit is not None or i) and (prev is None or x > prev - (t[i] - prev_t) + 1.6):
            on, j = t[i], i
            while j > 0 and not lit[j - 1] and num[j - 1] < 0 and t[i] - t[j - 1] < .8:
                j -= 1
            if j > 0 and lit[j - 1]:
                on = t[j]
            out.append((float(on), float(x)))
        good = prev = x; prev_t = t[i]
    return out


def merge(ev, charges):
    """An ability that stays switched on shows a short lockout and later its real countdown: one cast, at the start."""
    if charges:
        return [e[0] for e in ev]
    out, start = [], None
    for t, x in ev:
        if x <= 1.0:
            if start is None or t - start > 12:
                start = t; out.append(t)
            continue
        if start is not None and t - start <= 12:
            start = None; continue
        start = None; out.append(t)
    return out


def casts(video, p, where, t, S, slots=SLOTS, spans=None, within=None, progress=None, gpus=2, cpus=1):
    """-> [(seconds, slot)] in time order. spans = when each game is on screen (each can be another champion);
    within = [(from, to)]: only casts in there."""
    spans = spans or [(float(t[0]), float(t[-1]) + 1)]; jobs, wins = [], []
    for lo, hi in spans:
        a, b = np.searchsorted(t, [lo, hi]); a, b = int(a), int(b)
        if b - a < 3:
            continue
        tt, SS = t[a:b], {s: part(S[s], a, b) for s in SLOTS}
        idx = [i for i in gaps(tt, SS, slots) if within is None or any(x - LEAD < tt[min(i + 1, len(tt) - 1)] and tt[i] < y for x, y in within)]
        runs = []
        for i in idx:
            if runs and runs[-1][1] == i:
                runs[-1][1] = i + 1
            else:
                runs.append([i, i + 1])
        jobs.append((tt, SS, runs, len(wins)))
        wins += [(float(tt[i]), float(tt[min(j, len(tt) - 1)]) + .5) for i, j in runs]
    todo, cur, d = queue.Queue(), [], 0.0
    for n, (x, y) in enumerate(wins):
        cur.append(n); d += y - x
        if d > 40 or n == len(wins) - 1:
            todo.put(cur); cur, d = [], 0.0
    seen, bad, done, total = [None] * len(wins), [], [0], todo.qsize()

    def work(gpu):
        while not bad:
            try:
                c = todo.get_nowait()
            except queue.Empty:
                return
            try:
                r = look(video, p, where, [wins[n] for n in c], gpu)
                if r is None:                            # this computer can't do it on the graphics card
                    gpu = False; r = look(video, p, where, [wins[n] for n in c], False)
            except Exception as e:
                bad.append(e); return
            for n, o in zip(c, r):
                seen[n] = o
            done[0] += 1
            if progress:
                progress(done[0] / total)
    kinds = ([True] * gpus if p["codec"] in CUVID else []) + [False] * cpus
    th = [threading.Thread(target=work, args=(g,)) for g in kinds]
    [x.start() for x in th]; [x.join() for x in th]
    if bad:
        raise bad[0]
    out = []
    for tt, SS, runs, first in jobs:
        for s in slots:
            q, ev, chg = SS[s], [], has_charges(SS[s])
            for (i0, _), (lt, LS) in zip(runs, seen[first:first + len(runs)]):
                ready = bool(q["lit"][i0]) or q["num"][i0] < 0
                LS = {s: {k: v.copy() for k, v in LS[s].items()}}
                for k in LS[s]:                          # the first frame can still show the window before it: the keyframe itself is known
                    LS[s][k][:1] = q[k][i0]
                before = None if ready else (float(tt[i0]), float(q["num"][i0]))       # a countdown that runs already is no new cast
                for j in range(i0 - 1, max(-1, i0 - 4), -1) if ready and not q["lit"][i0] else ():       # unreadable: what was it before?
                    if q["lit"][j] or q["num"][j] > 0:
                        before = None if q["lit"][j] else (float(tt[j]), float(q["num"][j])); break
                for e in slot_events(lt, LS[s], ready, before):
                    if (e[0] - lt[0] >= .05 or ready) and (not ev or e[0] - ev[-1][0] > .6):
                        ev.append(e)
            out += [(round(x, 2), s) for x in merge(ev, chg) if within is None or any(a <= x <= b for a, b in within)]
    return sorted(out)


# ---------- saved per video ----------
class Bars:
    """The ability bar of one video on every keyframe, in <base>_bars<version>.npz. Never raises: a video without a readable
    bar only has no ability marks."""

    def __init__(self, video, base, games=None):
        self.video, self.path, self.raw = video, f"{base}_bars{VERSION}.npz", f"{base}_{os.getpid()}.raw"
        self.known, self.games, self.where, self.failed = os.path.exists(self.path), games, None, False
        for f in glob.glob(glob.escape(base) + "_*.raw"):    # left behind by a build that was stopped
            try:
                if time.time() - os.path.getmtime(f) > 600:
                    os.remove(f)
            except OSError:
                pass

    def find(self):
        p = probe(self.video); spans = [(g["start"], g.get("end", g["start"])) for g in self.games or []]
        spans = [(a, b) for a, b in spans if b - a > 60] or [(p["dur"] * .04, p["dur"] * .96)]
        n = max(24, 3 * len(spans)); total = sum(b - a for a, b in spans); times = []
        for a, b in spans:
            times += list(np.linspace(a + 20, b - 10, max(2, round(n * (b - a) / total))))
        self.where, _ = locate(self.video, p, times)
        return self.where

    def also(self):
        """For fast_scan.coarse: the bar out of the pass that reads the kill counter."""
        try:
            return (crop_filter(self.where), self.raw) if self.find() else None
        except Exception as e:
            self.failed = True                           # not "there is no bar": the next build tries again
            print("ability bar:", e, file=sys.stderr); return None

    def got(self, times):
        try:
            if self.where and os.path.exists(self.raw):
                a = np.fromfile(self.raw, np.uint8); n = min(len(a) // (W * H * 3), len(times))
                self.save(a[:n * W * H * 3].reshape(n, H, W, 3), np.array(times[:n]))
            elif not self.where and not self.failed:
                self.save(np.zeros((0, H, W, 3), np.uint8), np.zeros(0))
        except Exception as e:
            print("ability bar:", e, file=sys.stderr)

    def close(self):
        if os.path.exists(self.raw):
            os.remove(self.raw)

    def read(self, progress):
        """On its own, for a video whose kills, deaths and assists are known already."""
        try:
            if self.find():
                dur = probe(self.video)["dur"]
                self.save(*coarse(self.video, self.where, lambda t: progress(min(99, int(100 * t / dur)))))
            else:
                self.save(np.zeros((0, H, W, 3), np.uint8), np.zeros(0))
        except Exception as e:
            print("ability bar:", e, file=sys.stderr)

    def save(self, a, t):
        S = states(a); tmp = self.path + f".{os.getpid()}.npz"
        pics = np.arange(0, len(a), 5)                       # enough of the icons to tell the champion
        np.savez_compressed(tmp, t=t, where=np.array(json.dumps(self.where)), pics=pics,
                            icons=np.array([[a[i, SY:SY + N, x:x + N].mean(2) for x in SX] for i in pics], np.uint8),
                            **{s + k: v for s in SLOTS for k, v in S[s].items()})
        os.replace(tmp, self.path); self.known = True


def load(base):
    """-> dict(t, S, where, pics, icons) or None"""
    try:
        z = np.load(f"{base}_bars{VERSION}.npz"); where = json.loads(str(z["where"]))
        return dict(t=z["t"], where=where, pics=z["pics"], icons=z["icons"], S={s: {k: z[s + k] for k in ("lit", "num", "chg", "v")} for s in SLOTS}) if where else None
    except (OSError, KeyError, ValueError):
        return None


def who(b, lo, hi):
    """The champion played between two moments: (id, name) or None"""
    seen = collections.Counter()
    for i, ic in zip(b["pics"], b["icons"]):
        if lo <= b["t"][i] <= hi:
            r = champion(np.array([icon_vec(x[..., None]) for x in ic]))
            if r:
                seen[r[:2]] += 1
    top = seen.most_common(1)
    return top[0][0] if top and top[0][1] >= min(2, sum(seen.values())) else None


def find_casts(video, base, slots, spans, within, progress=None):
    """casts(), saved. -> ([(seconds, slot)], bars) or (None, None) when there is no readable ability bar"""
    b = load(base)
    if not b:
        return None, None
    slots = "".join(s for s in SLOTS if s in slots)
    near = None if within is None else sorted([round(x, 1), round(y, 1)] for x, y in within)
    key = hashlib.sha1(json.dumps([slots, [[round(x, 1), round(y, 1)] for x, y in spans], near]).encode()).hexdigest()[:12]
    path = f"{base}_casts{VERSION}_{key}.json"
    if os.path.exists(path):
        return [tuple(x) for x in json.load(open(path))], b
    r = casts(video, probe(video), b["where"], b["t"], b["S"], slots, spans, near, progress)
    json.dump(r, open(path, "w"))
    return r, b


# ---------- for the panel ----------
def base_of(video):
    st = os.stat(video)
    return os.path.join(HERE, "work", hashlib.sha1(f"{os.path.abspath(video)}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:16])


def look_who(video):
    """Champions in a video that isn't scanned yet, from a few pictures. The panel shows their icons before a build."""
    p = probe(video); n = 8 if p["dur"] < 4200 else 24; seen = collections.Counter()
    b = load(base_of(video))
    if b:
        pics = [np.array([icon_vec(x[..., None]) for x in ic]) for ic in b["icons"][::max(1, len(b["icons"]) // 60)]]
    else:
        pics = [bar_vecs(a) for a in locate(video, p, np.linspace(p["dur"] * .12, p["dur"] * .88, n))[1]]
    for v in pics:
        r = champion(v)
        if r:
            seen[r[:2]] += 1
    return [c for c, k in seen.most_common() if k >= (2 if b or n == 8 else 1)] or [c for c, _ in seen.most_common(1)]


def main():
    import argparse
    ap = argparse.ArgumentParser(); ap.add_argument("--look", nargs="+", required=True); ap.add_argument("--icons", required=True); a = ap.parse_args()
    def one(v):
        try:
            found = look_who(v)
        except Exception as e:
            print("ability bar:", e, file=sys.stderr); found = []
        for c, _ in found:
            icons(c, a.icons)
        return v, found
    if len(a.look) == 1 and os.path.isdir(a.look[0]):    # a project folder
        from scriptcut import folder_videos
        a.look = [v["path"] for v in folder_videos(a.look[0]) if v["use"]]
    with ThreadPoolExecutor(3) as ex:
        for v, found in ex.map(one, a.look):
            print("WHO " + json.dumps(dict(path=v, champs=found)), flush=True)
    print("RESULT ok", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
