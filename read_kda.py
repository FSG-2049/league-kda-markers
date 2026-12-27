"""Read K/D/A + clock per frame from a strip stack, then turn changes into events."""
import numpy as np, cv2, json, re, sys, os
from glyphs import glyphs, KDA_COLS, CLK_COLS, ICON

def load_templates(path="templates_default.npz"):
    t = np.load(path); return t["vec"], t["lab"]

def classify(gs, vec, lab, maxd=0.12, loose=0.2, ratio=1.4):
    """Nearest template per glyph. Accepted if closer than maxd, or closer than `loose` while every other
    character is at least `ratio` times farther away (unambiguous but a bit degraded, e.g. small HUDs)."""
    s = ""
    for g in gs:
        v = np.concatenate([g["img"].ravel(), [g["w"] / 10, g["h"] / 10]])
        d = np.abs(vec - v).mean(1); j = int(d.argmin())
        if d[j] < maxd:
            s += lab[j]
        elif d[j] < loose:
            other = d[lab != lab[j]]
            s += lab[j] if other.size and other.min() >= ratio * d[j] else "?"
        else:
            s += "?"
    return s

HERE = os.path.dirname(os.path.abspath(__file__))

def locate(arr, ref, n=400, thr=0.8):
    """Find where an icon sits in this video's strip (HUD layout differs: Arena vs Rift).
    Returns (x, y, hits) of the most common best-match position, or None."""
    from collections import Counter
    pos = Counter()
    for i in np.linspace(0, len(arr) - 1, min(n, len(arr))).astype(int):
        m = cv2.matchTemplate(arr[i].astype(np.float32), ref, cv2.TM_CCOEFF_NORMED)
        _, s, _, (x, y) = cv2.minMaxLoc(m)
        if s >= thr: pos[(x, y)] += 1
    if not pos: return None
    (x, y), hits = pos.most_common(1)[0]
    return x, y, hits

def layout(arr):
    """Per-video positions. Defaults are Arena; Rift sits ~96 px further left."""
    sword = np.load(os.path.join(HERE, "icon_ref.npy")); clock = np.load(os.path.join(HERE, "clock_ref.npy"))
    s = locate(arr, sword); c = locate(arr, clock)
    if not s: return None
    sx, sy, _ = s
    cx = c[0] if c else 236 + (sx - 128)
    return dict(icon=(sy, sy + sword.shape[0], sx, sx + sword.shape[1]),
                kda_cols=(sx + 18, sx + 108), clk_cols=(cx + 20, cx + 80), sword_x=int(sx), clock_x=int(cx))

def adapted_templates(cw, ch, vec, lab, per_label=200, seed=0):
    """Templates for a HUD drawn at another size (crop cw x ch, scaled to the 320x40 strip): take native sample
    strips, shrink them to cw x ch and scale them back the way the scanner does, and learn each glyph's new look.
    Each strip is also shifted by fractions of a pixel first, because at small sizes the digits land on the
    pixel grid differently from frame to frame. Capped per glyph so reading stays fast. Keeps native templates."""
    d = np.load(os.path.join(HERE, "samples_native.npz"))
    up = cv2.INTER_AREA if cw > 320 else cv2.INTER_CUBIC
    sx, sy = 320 / cw, 40 / ch                          # native pixels per crop pixel
    shifts = [(fx * sx, fy * sy) for fx in (0, 1 / 3, 2 / 3) for fy in (0, 0.5)]
    by = {}
    for f, kc, cc in zip(d["strips"], d["kda_cols"], d["clk_cols"]):
        ref = [(tuple(kc), glyphs(f, tuple(kc))), (tuple(cc), glyphs(f, tuple(cc)))]
        txts = [classify(a, vec, lab) for _, a in ref]
        for dx, dy in shifts:
            M = np.float32([[1, 0, dx], [0, 1, dy]])
            g = cv2.warpAffine(f, M, (320, 40), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            g = cv2.resize(cv2.resize(g, (cw, ch), interpolation=cv2.INTER_AREA), (320, 40), interpolation=up)
            g = cv2.warpAffine(g, np.float32([[1, 0, -dx], [0, 1, -dy]]), (320, 40), flags=cv2.INTER_LINEAR,
                               borderMode=cv2.BORDER_REPLICATE)
            for (cols, a), txt in zip(ref, txts):
                b = glyphs(g, cols)
                if len(a) != len(b) or "?" in txt:
                    continue                  # glyphs merged/split after resizing: skip this one
                for x, ch_ in zip(b, txt):
                    by.setdefault(ch_, []).append(np.concatenate([x["img"].ravel(), [x["w"] / 10, x["h"] / 10]]))
    rng = np.random.default_rng(seed)
    nv, nl = [vec], [lab]
    for ch_, vs in by.items():
        vs = np.array(vs)
        if len(vs) > per_label:
            vs = vs[rng.choice(len(vs), per_label, replace=False)]
        nv.append(vs); nl.append(np.array([ch_] * len(vs)))
    return np.concatenate(nv), np.concatenate(nl)

def read_stack(arr, icon_ref, vec, lab, lay=None):
    lay = lay or dict(icon=ICON, kda_cols=KDA_COLS, clk_cols=CLK_COLS)
    I = lay["icon"]
    rows = []
    for i, f in enumerate(arr):
        p = f[I[0]:I[1], I[2]:I[3]].astype(np.float32)
        if cv2.matchTemplate(p, icon_ref, cv2.TM_CCOEFF_NORMED)[0, 0] < 0.8:
            rows.append(None); continue
        k = classify(glyphs(f, lay["kda_cols"]), vec, lab)
        c = classify(glyphs(f, lay["clk_cols"]), vec, lab)
        m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{1,2})", k)
        mc = re.fullmatch(r"(\d{2})(\d{2})", c)
        rows.append(dict(kda=tuple(map(int, m.groups())) if m else None, raw=k,
                         clock=int(mc[1]) * 60 + int(mc[2]) if mc else None))
    return rows

def events(rows, fps, hold=2):
    """hold = consecutive readings a new KDA must persist to count."""
    games, ev, flags = [], [], []
    cur = None; pend = None; pend_n = 0; pend_t0 = None; last_clock = None; back_n = 0
    clocks = [r["clock"] if r else None for r in rows]
    def clock_ok(i):                # trust a clock only if a neighbour agrees (same or +-1s)
        c = clocks[i]
        if c is None: return False
        for j in (i - 2, i - 1, i + 1, i + 2):
            if 0 <= j < len(clocks) and clocks[j] is not None and abs(clocks[j] - c) <= 1: return True
        return False
    def start_game(i, kda, clk):
        games.append(dict(start=i / fps, first_kda=kda, last_kda=kda, start_clock=clk, seen=[]))
    prev_i = None; gap_before = 0.0
    for i, r in enumerate(rows):
        if not r or r["kda"] is None: continue
        gap = (i - prev_i) / fps if prev_i is not None else 0.0
        prev_i = i
        if games: games[-1]["seen"].append(r["kda"])
        kda = r["kda"]; clk = r["clock"] if clock_ok(i) else None
        if clk is not None:
            if last_clock is not None and clk < last_clock - 20:
                back_n += 1
                if back_n >= 3:     # clock reset confirmed: new game
                    cur = None; last_clock = clk; back_n = 0
            else:
                back_n = 0; last_clock = clk
        if cur is None:
            cur = kda; pend = None; start_game(i, kda, clk); continue
        if kda == cur: pend = None; continue
        if kda != pend: pend, pend_n, pend_t0, pend_clk, gap_before = kda, 1, i, clk, gap
        else: pend_n += 1
        if pend_n < hold: continue
        dk = [b - a for a, b in zip(cur, kda)]
        if kda == (0, 0, 0):        # counter reset: new game (clock confirms a moment later)
            cur = kda; pend = None; start_game(pend_t0, kda, clk); last_clock = None; back_n = 0; continue
        if any(x < 0 for x in dk):
            flags.append(dict(t=pend_t0 / fps, msg=f"decrease {cur}->{kda} ignored")); pend = None; continue
        for typ, n in zip(("kill", "death", "assist"), dk):
            if n > 1: flags.append(dict(t=pend_t0 / fps, msg=f"{typ} +{n} in one step {cur}->{kda}"))
            for _ in range(n):
                e = dict(t=round(pend_t0 / fps, 2), type=typ, kda=list(kda), clock=pend_clk, game=len(games))
                if gap_before > 2:   # counter not visible just before: change happened somewhere in the gap
                    e["uncertain_s"] = round(gap_before, 1)
                ev.append(e)
        cur = kda; games[-1]["last_kda"] = kda; pend = None
    from collections import Counter
    for gi, g in enumerate(games, 1):
        seen = g.pop("seen")         # independent: last value the counter showed steadily (>=4 reads in a row)
        shown, run = None, 0
        for k, v in enumerate(seen):
            run = run + 1 if k and seen[k - 1] == v else 1
            if run >= 4: shown = v
        n = Counter(e["type"] for e in ev if e["game"] == gi)
        summed = tuple(a + b for a, b in zip(g["first_kda"], (n["kill"], n["death"], n["assist"])))
        g["final_on_screen"] = shown
        g["check"] = "ok" if shown == summed else f"MISMATCH events give {summed}, screen shows {shown}"
    return games, ev, flags

if __name__ == "__main__":
    stack, out = sys.argv[1], sys.argv[2]
    arr = np.load(stack); meta = json.load(open(stack + ".json"))
    icon_ref = np.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon_ref.npy"))
    vec, lab = load_templates()
    rows = read_stack(arr, icon_ref, vec, lab)
    games, ev, flags = events(rows, meta["fps"])
    hud = sum(r is not None for r in rows); good = sum(1 for r in rows if r and r["kda"])
    unread = [dict(t=i / meta["fps"], raw=r["raw"]) for i, r in enumerate(rows) if r and not r["kda"]]
    json.dump(dict(fps=meta["fps"], hud_frames=hud, read_ok=good, games=games, events=ev,
                   flags=flags, unread_sample=unread[:50]), open(out, "w"), indent=1)
    checks = [g["check"] for g in games]
    print(f"games ok {checks.count('ok')}/{len(games)}; HUD frames {hud}, KDA read {good} ({good/max(hud,1):.1%}); games {len(games)}; events {len(ev)}; flags {len(flags)}")
