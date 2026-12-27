"""Find the K/D/A HUD anywhere in the frame, at any size.

Streamers often shrink or move the game capture (overlays, borders, facecam layouts), and videos come in
different resolutions. We sample frames across the VOD and search the whole frame for the HUD's clock icon
at many scales. The clock is pinned to the game's top-right corner in both Arena and Summoner's Rift, so its
position + scale tell us where the game's top-right corner is and how big the game is drawn.

The result is a crop rectangle (in source pixels) that, scaled to 320x40, looks exactly like the native
1080p strip (x1600-1920, y0-40) that the digit reader was built for.
"""
import os, subprocess
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import numpy as np, cv2

HERE = os.path.dirname(os.path.abspath(__file__))
FFMPEG = os.environ.get("KDA_FFMPEG", "ffmpeg")
CLOCK_NATIVE = (1836, 4)          # clock icon top-left in a full-screen 1080p game
STRIP = (1600, 0, 320, 40)        # native strip the reader expects (x, y, w, h)
THR = 0.8


def grab(video, t, w, h):
    cmd = [FFMPEG, "-v", "error", "-ss", f"{t:.2f}", "-i", video, "-frames:v", "1",
           "-vf", "format=gray", "-f", "rawvideo", "-"]
    b = subprocess.run(cmd, capture_output=True).stdout
    return np.frombuffer(b, np.uint8).reshape(h, w) if len(b) == w * h else None


def _match(frame, ref, s, roi=None):
    """Best icon match when the game is drawn at scale s relative to `frame` (frame pixels per native pixel):
    resize the frame by 1/s so the icon is back at template size, then template-match.
    roi = (x0, y0, x1, y1) in frame pixels limits the search. Returns (score, x, y) in frame pixels."""
    ox = oy = 0
    if roi:
        x0, y0, x1, y1 = [int(v) for v in roi]
        x0, y0 = max(0, x0), max(0, y0)
        frame, ox, oy = frame[y0:y1, x0:x1], x0, y0
    f = 1.0 / s
    img = cv2.resize(frame, None, fx=f, fy=f, interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_LINEAR)
    if img.shape[0] < ref.shape[0] or img.shape[1] < ref.shape[1]:
        return 0.0, 0, 0
    m = cv2.matchTemplate(img.astype(np.float32), ref, cv2.TM_CCOEFF_NORMED)
    _, sc, _, (x, y) = cv2.minMaxLoc(m)
    return float(sc), ox + x * s, oy + y * s


def _vote(frames, ref, scales, thr=THR, roi=None, ex=None):
    """For each scale, cluster per-frame best matches by position; return best (hits, mean score, s, x, y)."""
    jobs = [(s, fr) for s in scales for fr in frames]
    res = list(ex.map(lambda j: (j[0],) + _match(j[1], ref, j[0], roi), jobs))
    best = (0, 0.0, None, 0, 0)
    for s in scales:
        cl = defaultdict(list)
        for s2, sc, x, y in res:
            if s2 == s and sc >= thr:
                cl[(round(x / 4), round(y / 4))].append((sc, x, y))
        for v in cl.values():
            cand = (len(v), float(np.mean([a for a, _, _ in v])), s,
                    float(np.mean([x for _, x, _ in v])), float(np.mean([y for _, _, y in v])))
            if cand[:2] > best[:2]:
                best = cand
    return best


def find(video, dur, w, h, n=32):
    """Returns dict(crop=(x, y, cw, ch), scale, clock=(x, y), hits, frames, score) or None."""
    clock = np.load(os.path.join(HERE, "clock_ref.npy"))
    ts = np.linspace(dur * 0.03, dur * 0.97, n)
    with ThreadPoolExecutor(max_workers=8) as ex:
        frames = [f for f in ex.map(lambda t: grab(video, t, w, h), ts) if f is not None]
    if not frames:
        return None
    base = h / 1080.0                       # a full-screen game in this video's resolution
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as ex:
        # fast path: full-screen game (most POVs) -> clock sits at its native spot, native size
        nx, ny = CLOCK_NATIVE[0] * base, CLOCK_NATIVE[1] * base
        hits, sc, s, x, y = _vote(frames, clock, [base], roi=(nx - 8 * base, 0, nx + 30 * base, ny + 32 * base), ex=ex)
        if hits >= 3 and abs(x - nx) < 3 and abs(y - ny) < 3:
            return _result(s, base, x, y, hits, frames, sc)
        # coarse: sizes 45%-130% of full screen, 5% steps
        hits, sc, s, x, y = _vote(frames, clock, base * np.arange(0.45, 1.31, 0.05), thr=0.7, ex=ex)
        if not hits:
            return None
        # fine: full resolution, 1% size steps, only near the coarse hit
        roi = (x - 40 * s, y - 40 * s, x + 60 * s, y + 60 * s)
        hits, sc, s, x, y = _vote(frames, clock, np.arange(s - 0.05 * base, s + 0.051 * base, 0.01 * base),
                                  roi=roi, ex=ex)
    if hits < 3:                            # needs to show up in the same place at least 3 times
        return None
    return _result(s, base, x, y, hits, frames, sc)


def _result(s, base, x, y, hits, frames, sc):
    # clock -> game top-right corner -> native strip rectangle in source pixels
    right = x + (1920 - CLOCK_NATIVE[0]) * s
    top = y - CLOCK_NATIVE[1] * s
    cx, cy = right - (1920 - STRIP[0]) * s, top + STRIP[1] * s
    crop = (int(round(cx)), int(round(cy)), int(round(STRIP[2] * s)), int(round(STRIP[3] * s)))
    return dict(crop=crop, scale=round(float(s / base), 3), clock=(round(float(x), 1), round(float(y), 1)),
                hits=int(hits), frames=len(frames), score=round(float(sc), 3))

if __name__ == "__main__":
    import sys, json, time
    v = sys.argv[1]
    o = json.loads(subprocess.check_output([os.environ.get("KDA_FFPROBE", "ffprobe"), "-v", "error",
        "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration", "-of", "json", v]))
    t0 = time.time()
    r = find(v, float(o["format"]["duration"]), o["streams"][0]["width"], o["streams"][0]["height"])
    print(r, f"{time.time() - t0:.1f}s")
