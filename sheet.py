"""Quick look: tile strip frames at given seconds into one image."""
import sys, numpy as np, cv2, json
arr = np.load(sys.argv[1]); meta = json.load(open(sys.argv[1] + ".json"))
secs = [float(s) for s in sys.argv[3:]]
rows = []
for s in secs:
    i = min(int(s * meta["fps"]), len(arr) - 1)
    im = cv2.resize(arr[i], None, fx=3, fy=3, interpolation=cv2.INTER_NEAREST)
    im = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
    cv2.putText(im, f"{s:.0f}s", (5, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
    rows.append(im)
cv2.imwrite(sys.argv[2], np.vstack(rows))
