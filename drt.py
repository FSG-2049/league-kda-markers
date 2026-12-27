"""Read a DaVinci Resolve timeline export (.drt) without Resolve.

A .drt is a zip of XML files (format seen in Resolve 20.2.3):
  SeqContainer/<id>.xml   timeline items: <Sm2TiVideoClip> with Name, Start, Duration (timeline frames),
                          MediaFilePath, MediaFrameRate (hex little-endian double)
  project.xml             per-item blobs (<FieldsBlob> + <BlobOwner> = item DbId). Clip markers live in a
                          zstd-compressed protobuf inside that blob: frame, colour code, note, name.

Marker colour codes are bit flags. Only 2 (Blue, Resolve's default) and 32 (Red) have been seen in real
files; the others follow the same order as Resolve's colour menu but are unconfirmed, so they are reported
with confirmed=False and the caller warns about them.

python drt.py file.drt   prints what it found.
"""
import re, struct, sys, zipfile

# Resolve colour menu order; code = 1 << index. Index 1 (Blue) and 5 (Red) are confirmed.
RESOLVE_COLORS = ["?", "Blue", "Cyan", "Green", "Yellow", "Red", "Pink", "Purple", "Fuchsia", "Rose",
                  "Lavender", "Sky", "Mint", "Lemon", "Sand", "Cocoa", "Cream"]
CONFIRMED_CODES = {2, 32}
# Premiere marker colour index (Marker.setColorByIndex): 0 Green 1 Red 2 Purple 3 Orange 4 Yellow 5 White 6 Blue 7 Cyan
PREMIERE_MARKER = {"Blue": 6, "Cyan": 7, "Green": 0, "Yellow": 4, "Red": 1, "Pink": 2, "Purple": 2, "Fuchsia": 2,
                   "Rose": 1, "Lavender": 2, "Sky": 7, "Mint": 0, "Lemon": 4, "Sand": 3, "Cocoa": 3, "Cream": 5}


def color_name(code):
    if code > 0 and code & (code - 1) == 0:
        i = code.bit_length() - 1
        if i < len(RESOLVE_COLORS):
            return RESOLVE_COLORS[i]
    return f"Unknown({code})"


def _varint(b, i):
    r = s = 0
    while True:
        c = b[i]; i += 1; r |= (c & 0x7F) << s; s += 7
        if c < 0x80:
            return r, i


def _pb(b):
    """Minimal protobuf wire decoder -> list of (field, value)."""
    i, out = 0, []
    while i < len(b):
        k, i = _varint(b, i); f, t = k >> 3, k & 7
        if t == 0:
            v, i = _varint(b, i)
        elif t == 2:
            n, i = _varint(b, i); v = b[i:i + n]; i += n
        elif t == 5:
            v = b[i:i + 4]; i += 4
        elif t == 1:
            v = b[i:i + 8]; i += 8
        else:
            raise ValueError(f"wire type {t}")
        out.append((f, v))
    return out


def _decode_markers(raw):
    """Clip-marker blob -> [{frame, code, name, note}]."""
    out = []
    for _, group in _pb(raw):
        for _, mk in _pb(group):
            fl = _pb(mk)
            frame = fl[0][1]
            rest = fl[1][1]
            # 8-byte header (version, length) then a protobuf whose field 1 holds the marker body
            body = _pb(_pb(rest[8:])[0][1])
            code = next((v for f, v in body if f == 1), 0)
            texts = [v.decode("utf-8", "replace") for f, v in body if f == 3]
            out.append(dict(frame=frame, code=code, name=texts[-1] if texts else "",
                            note=texts[0] if len(texts) > 1 else ""))
    return out


def _fps(hexdouble):
    try:
        return struct.unpack("<d", bytes.fromhex(hexdouble[:16]))[0]
    except Exception:
        return 0.0


def read_drt(path):
    """-> dict(fps, clips=[{name, path, start, duration, src_in, fps, markers=[...]}], problems=[str])
    Clips are video items in timeline order; frames are in the timeline/clip frame rate."""
    import zstandard
    z = zipfile.ZipFile(path)
    names = z.namelist()
    proj = z.read("project.xml").decode("utf-8")
    seqs = [z.read(n).decode("utf-8") for n in names if n.startswith("SeqContainer/") and n.endswith(".xml")]
    problems = []
    if not seqs:
        raise ValueError("no timeline (SeqContainer) inside the .drt")
    if len(seqs) > 1:
        problems.append(f"{len(seqs)} timelines in the .drt; using the first")
    seq = seqs[0]
    clips = {}
    for m in re.finditer(r'<Sm2TiVideoClip DbId="([^"]+)">(.*?)</Sm2TiVideoClip>', seq, re.S):
        body = m.group(2)
        g = lambda tag: (re.search(rf"<{tag}>([^<]*)</{tag}>", body) or [None, ""])[1]
        src_in = g("In")
        clips[m.group(1)] = dict(name=g("Name"), path=g("MediaFilePath"), start=int(g("Start") or 0),
                                 duration=int(g("Duration") or 0), src_in=int(src_in) if src_in.isdigit() else 0,
                                 fps=_fps(g("MediaFrameRate")), markers=[])
    dz = zstandard.ZstdDecompressor()
    for m in re.finditer(r"<FieldsBlob>([0-9a-f]+)</FieldsBlob>\s*<BlobOwner>([^<]+)</BlobOwner>", proj):
        owner = m.group(2)
        if owner not in clips:
            continue
        b = bytes.fromhex(m.group(1))
        i = b.find(bytes.fromhex("28b52ffd"))  # zstd frame magic
        if i < 0:
            continue
        try:
            clips[owner]["markers"] = _decode_markers(dz.decompress(b[i:], max_output_size=50_000_000))
        except Exception as e:
            problems.append(f"{clips[owner]['name']}: could not decode its markers ({type(e).__name__}: {e})")
    out = sorted(clips.values(), key=lambda c: c["start"])
    for c in out:
        for mk in c["markers"]:
            mk["color"] = color_name(mk["code"])
            mk["confirmed"] = mk["code"] in CONFIRMED_CODES
            mk["premiere_color"] = PREMIERE_MARKER.get(mk["color"], 5)
            if not mk["confirmed"]:
                problems.append(f"{c['name']}: marker at frame {mk['frame']} has colour code {mk['code']} "
                                f"(read as {mk['color']}, not yet confirmed)")
        c["markers"].sort(key=lambda mk: mk["frame"])
    seq_fps = next((c["fps"] for c in out if c["fps"]), 60.0)
    return dict(fps=seq_fps, clips=out, problems=problems)


if __name__ == "__main__":
    d = read_drt(sys.argv[1])
    print(f"fps {d['fps']}, {len(d['clips'])} clips")
    for c in d["clips"]:
        cols = {}
        for mk in c["markers"]:
            cols[mk["color"]] = cols.get(mk["color"], 0) + 1
        print(f"  {c['name']:18} start {c['start']:7} dur {c['duration']:6} markers {len(c['markers']):2} {cols}")
    for p in d["problems"]:
        print("  !", p)
