"""Work out which audio stream of a game recording is the full mix, the mic and the game.

Samples four 45 s windows spread over the file (decoded at 4 kHz mono, so it takes seconds) and reads:
  silent  RMS below -90 dB everywhere             -> extra
  mix     equals the sum of two other streams      (correlation > 0.95)
  mic     the remaining stream that drops to true silence most often (noise-gated voice)
  game    the remaining stream that never goes silent
Result: order = [mix, mic, game, extras...] as audio stream indexes (0-based among audio streams),
plus sure=False when it had to fall back to the file's own order. Cached in work/ per file.

python audio_roles.py file.mp4
"""
import hashlib, json, os, subprocess, sys, tempfile
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
FFMPEG = os.environ.get("KDA_FFMPEG", "ffmpeg")
FFPROBE = os.environ.get("KDA_FFPROBE", "ffprobe")
VERSION = 2
SR = 4000


def _streams(video):
    o = subprocess.check_output([FFPROBE, "-v", "error", "-select_streams", "a", "-show_entries",
                                 "stream=index,channels:format=duration", "-of", "json", video])
    j = json.loads(o)
    st = j.get("streams", [])
    return len(st), float(j["format"]["duration"]), [int(x.get("channels", 2)) for x in st]


def _sample(video, n, dur):
    win = min(45.0, dur / 4)
    starts = [dur * f for f in (0.15, 0.4, 0.6, 0.85)]
    parts = [[] for _ in range(n)]
    with tempfile.TemporaryDirectory() as td:
        for k, t in enumerate(starts):
            cmd = [FFMPEG, "-v", "error", "-ss", f"{max(0, t - win / 2):.2f}", "-t", f"{win:.2f}", "-i", video]
            outs = []
            for s in range(n):
                f = os.path.join(td, f"{k}_{s}.raw"); outs.append(f)
                cmd += ["-map", f"0:a:{s}", "-ac", "1", "-ar", str(SR), "-f", "s16le", f]
            subprocess.run(cmd, check=True)
            arrs = [np.fromfile(f, np.int16).astype(np.float64) for f in outs]
            m = min(len(a) for a in arrs)
            for s in range(n):
                parts[s].append(arrs[s][:m])
    return [np.concatenate(p) for p in parts]


def _db(x):
    return 20 * np.log10(np.sqrt(np.mean(x ** 2)) / 32768 + 1e-12)


def detect(video):
    n, dur, chans = _streams(video)
    res = dict(streams=n, channels=chans, order=list(range(n)), roles={}, sure=False)
    if n < 2:
        res["roles"] = {0: "mix"} if n else {}
        res["sure"] = n == 1
        return res
    a = _sample(video, n, dur)
    rms = [_db(x) for x in a]
    silent = [s for s in range(n) if rms[s] < -90]
    live = [s for s in range(n) if s not in silent]
    mix = None
    for k in live:
        others = [s for s in live if s != k]
        for i in range(len(others)):
            for j in range(i + 1, len(others)):
                if np.corrcoef(a[k], a[others[i]] + a[others[j]])[0, 1] > 0.95:
                    mix = k
                    break
            if mix is not None:
                break
        if mix is not None:
            break
    rest = [s for s in live if s != mix]
    blk = SR // 2

    def gated(s):
        x = a[s][: len(a[s]) // blk * blk].reshape(-1, blk)
        e = 20 * np.log10(np.sqrt((x ** 2).mean(1)) / 32768 + 1e-12)
        return float((e < -80).mean())

    g = {s: gated(s) for s in rest}
    mic = game = None
    if len(rest) >= 2:
        by = sorted(rest, key=lambda s: -g[s])
        if g[by[0]] - g[by[-1]] > 0.2:  # one clearly gated, one clearly continuous
            mic, game = by[0], by[-1]
    if mix is not None and mic is not None:
        extras = [s for s in range(n) if s not in (mix, mic, game)]
        res.update(order=[mix, mic, game] + extras, sure=True)
    res["roles"] = {s: r for s, r in ((mix, "mix"), (mic, "mic"), (game, "game")) if s is not None}
    res["rms_db"] = [round(x, 1) for x in rms]
    res["gated"] = {s: round(v, 2) for s, v in g.items()}
    return res


def roles(video):
    st = os.stat(video)
    key = hashlib.sha1(f"{os.path.abspath(video)}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:16]
    work = os.path.join(HERE, "work"); os.makedirs(work, exist_ok=True)
    out = os.path.join(work, f"{key}_audio_v{VERSION}.json")
    if os.path.exists(out):
        return json.load(open(out))
    r = detect(video)
    r["roles"] = {str(k): v for k, v in r["roles"].items()}
    json.dump(r, open(out, "w"), indent=1)
    return r


if __name__ == "__main__":
    print(json.dumps(roles(sys.argv[1]), indent=1))
