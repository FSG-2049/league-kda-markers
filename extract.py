"""Pull the top-right HUD strip (KDA + clock) from a VOD at N fps into a .npy stack."""
import subprocess, sys, numpy as np, json, os
src, out = sys.argv[1], sys.argv[2]
fps = float(sys.argv[3]) if len(sys.argv) > 3 else 2
X, Y, W, H = 1600, 0, 320, 40   # region at 1920x1080 (per-VOD later)
cmd = ["ffmpeg", "-v", "error", "-hwaccel", "auto", "-i", src,
       "-vf", f"fps={fps},crop={W}:{H}:{X}:{Y},format=gray", "-f", "rawvideo", "-"]
p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
frames = []
while True:
    b = p.stdout.read(W * H)
    if len(b) < W * H: break
    frames.append(np.frombuffer(b, np.uint8).reshape(H, W))
p.wait()
arr = np.stack(frames)
np.save(out, arr)
json.dump({"fps": fps, "x": X, "y": Y, "w": W, "h": H, "n": len(arr)}, open(out + ".json", "w"))
print("frames", arr.shape)
