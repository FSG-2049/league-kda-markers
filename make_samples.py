"""Build samples_native.npz: a small set of native-size HUD strips (Arena + Rift) that covers every glyph.

Used by read_kda.adapted_templates() to make digit templates for HUDs drawn at another size.
Source stacks are the full-decode strips from extract.py (work/<key>.npy).
"""
import sys, os
from collections import Counter
import numpy as np
from glyphs import glyphs
from read_kda import load_templates, classify, layout, HERE

PER_CHAR = 40          # aim for this many examples of every glyph per source


def pick(arr, vec, lab, n_scan=3000):
    lay = layout(arr)
    have, keep = Counter(), []
    for i in np.linspace(0, len(arr) - 1, min(n_scan, len(arr))).astype(int):
        f = arr[i]
        k = classify(glyphs(f, lay["kda_cols"]), vec, lab)
        c = classify(glyphs(f, lay["clk_cols"]), vec, lab)
        if not k or "?" in k + c or k.count("/") != 2:
            continue
        if any(have[ch] < PER_CHAR for ch in k + c):
            keep.append(i); have.update(k + c)
    print({k: have[k] for k in sorted(have)}, len(keep), "strips")
    return arr[keep], lay


if __name__ == "__main__":
    vec, lab = load_templates(os.path.join(HERE, "templates_default.npz"))
    strips, kc, cc = [], [], []
    for path in sys.argv[1:]:
        s, lay = pick(np.load(path, mmap_mode="r"), vec, lab)
        strips.append(s); kc += [lay["kda_cols"]] * len(s); cc += [lay["clk_cols"]] * len(s)
    np.savez_compressed(os.path.join(HERE, "samples_native.npz"), strips=np.concatenate(strips),
                        kda_cols=np.array(kc), clk_cols=np.array(cc))
