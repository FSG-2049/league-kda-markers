"""Segment HUD text into glyphs (connected components) and normalise them."""
import numpy as np, cv2
ROWS = (6, 25)            # text band inside the strip
KDA_COLS = (146, 236)     # KDA text starts ~149, grows right
CLK_COLS = (256, 316)
ICON = (4, 26, 128, 146)  # sword icon box (y0,y1,x0,x1)
THR = 130
GW, GH = 10, 14

def glyphs(strip, cols):
    sub = strip[ROWS[0]:ROWS[1], cols[0]:cols[1]]
    m = float(sub.max())
    if m < 60:                          # no text
        return []
    thr = max(45.0, m * 0.62)           # adapt to dimmed HUD (death/shop overlays)
    b = (sub > thr).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(b, 8)
    out = []
    for k in range(1, n):
        x, y, w, h, area = st[k]
        if area < 6 or h < 7:          # specks
            continue
        g = (lab[y:y+h, x:x+w] == k).astype(np.float32)
        gi = sub[y:y+h, x:x+w].astype(np.float32) / m * g
        norm = cv2.resize(gi, (GW, GH), interpolation=cv2.INTER_AREA)
        out.append(dict(x=x + cols[0], w=w, h=h, img=norm))
    out.sort(key=lambda d: d["x"])
    return out
