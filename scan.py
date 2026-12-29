"""Scan one VOD for K/D/A events. Called by the Premiere panel.

stdout protocol (one per line):
  PROGRESS <0-100> <stage text>
  RESULT <path to events json>
  ERROR <message>
Results are cached in work/ keyed by path + size + mtime, so a second scan is instant.
With --bars the ability bar is read too, in the same pass when there is one (<key>_bars<version>.npz, see abilities.py).
"""
import hashlib, json, os, subprocess, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from read_kda import read_stack, events, load_templates, layout  # noqa: E402

X, Y, W, H = 1600, 0, 320, 40      # strip at 1920x1080
FPS = 2
READER_VERSION = 8               # bump when reading logic changes, so cached results are redone
FFMPEG = os.environ.get("KDA_FFMPEG", "ffmpeg")
FFPROBE = os.environ.get("KDA_FFPROBE", "ffprobe")


def say(*a):
    print(*a, flush=True)


def probe(video):
    o = subprocess.check_output([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                                 "stream=width,height:format=duration", "-of", "json", video])
    j = json.loads(o)
    return float(j["format"]["duration"]), j["streams"][0]["width"], j["streams"][0]["height"]


def extract(video, dur, w, h):
    vf = f"fps={FPS}," + ("" if (w, h) == (1920, 1080) else "scale=1920:1080,") + f"crop={W}:{H}:{X}:{Y},format=gray"
    p = subprocess.Popen([FFMPEG, "-v", "error", "-hwaccel", "auto", "-i", video, "-vf", vf,
                          "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
    total = max(1, int(dur * FPS)); frames = []
    while True:
        b = p.stdout.read(W * H)
        if len(b) < W * H:
            break
        frames.append(np.frombuffer(b, np.uint8).reshape(H, W))
        if len(frames) % 200 == 0:
            say(f"PROGRESS {min(95, 90 * len(frames) // total)} reading video")
    p.wait()
    if not frames:
        raise RuntimeError("ffmpeg returned no frames")
    return np.stack(frames)


def main():
    video = sys.argv[1]
    st = os.stat(video)
    key = hashlib.sha1(f"{os.path.abspath(video)}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:16]
    work = os.path.join(HERE, "work"); os.makedirs(work, exist_ok=True)
    out = os.path.join(work, f"{key}_v{READER_VERSION}_events.json")
    known = os.path.exists(out) and "--force" not in sys.argv
    bars = None
    if "--bars" in sys.argv:
        import abilities
        bars = abilities.Bars(video, os.path.join(work, key), json.load(open(out)).get("games") if known else None)
        if bars.known:
            bars = None
    if known:
        if bars:
            bars.read(lambda p: say(f"PROGRESS {p} reading the ability bar"))
        say("PROGRESS 100 cached"); say("RESULT " + out); return
    dur, w, h = probe(video)
    from fast_scan import scan
    more = dict(also=bars.also(), got=bars.got) if bars else {}
    res = scan(video, dur, w, h, progress=lambda p, m: say(f"PROGRESS {p} {m}"), **more)
    if bars:
        bars.close()
    res.update(video=os.path.abspath(video), duration=dur)
    json.dump(res, open(out, "w"), indent=1)
    say("PROGRESS 100 done"); say("RESULT " + out)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")     # the panel reads UTF-8, whatever Windows is set to
    try:
        main()
    except Exception as e:  # report to the panel instead of a silent exit
        say(f"ERROR {type(e).__name__}: {e}")
        sys.exit(1)
