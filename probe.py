"""Quick layout check: seek N frames per VOD, score the sword icon at the default spot."""
import subprocess, sys, json, numpy as np, cv2, glob, os
from glyphs import ICON
ref = np.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon_ref.npy"))
X, Y, W, H = 1600, 0, 320, 40
def frame_at(v, t):
    b = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", v, "-frames:v", "1",
        "-vf", f"scale=1920:1080,crop={W}:{H}:{X}:{Y},format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
    return np.frombuffer(b, np.uint8).reshape(H, W) if len(b) == W * H else None
for v in sys.argv[1:]:
    d = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", v]))
    sc = []
    for t in np.linspace(d * 0.05, d * 0.95, 24):
        f = frame_at(v, t)
        if f is None: continue
        p = f[ICON[0]:ICON[1], ICON[2]:ICON[3]].astype(np.float32)
        sc.append(cv2.matchTemplate(p, ref, cv2.TM_CCOEFF_NORMED)[0, 0])
    sc = np.array(sc)
    print(f"{os.path.basename(v):18s} {d/3600:4.1f}h  HUD-hits {int((sc>0.8).sum()):2d}/{len(sc)}  best {sc.max():.2f}", flush=True)
