"""Parse a League video script into per-game cut references and editor notes.

Script conventions (how the scripts this was made for are written):
  "Game 3" / "Game 1 Happy Music Hour 1"   starts a game; text after the number is a note for the game start
  "... voiceover line (3 + Reaction "NOOO")"  the bracket says which cut goes with the line, plus a note
  (3-4 ...) a range   (Red) / (Red 2) a red marker   (Victory) / (Defeat) the last marker of the game
  (End of 3 when I die) / (Zoom in at the start of 2 ...)   note for cut 3 / 2
  (Game 10 Tab 5 ...) cross-reference ("Tab" = cut number); the note stays where the line is
Only text inside brackets is read for cuts, so numbered lists ("1. The champion is...") are never cuts.
Brackets may nest: (9 Reaction "No (Show a picture...) let me live").

A cut reference is ("num", n), ("red", n) or ("end", 1). Notes with no cut of their own are placed at the
previous referenced cut of the same game, or at the game start.

python script_parse.py <file or Google Doc link>   prints what it found.
"""
import re, sys, urllib.request

GAME_RE = re.compile(r"^\s*Game\s+(\d+)\b(.*)$", re.I)
LEAD_RE = re.compile(r"^\s*(?:(red)(?:\s+(\d+))?|(victory|defeat)|(\d+)(?:\s*-\s*(\d+))?)(?![\w.])", re.I)
# ", 2" / "& 3" after a first number; the lookahead keeps "(8, 2 kills)" a note on cut 8
MORE_RE = re.compile(r"\s*(?:,|&|\band\b)\s*(\d+)(?=\s*(?:,|&|\+|\band\b|$))", re.I)
XREF_RE = re.compile(r"\bGame\s+(\d+)\s+(?:Tab|Cut|Clip)\s+(\d+)", re.I)
INNER_RE = re.compile(r"\b(?:start|end|beginning)\s+of\s+(\d+)\b", re.I)
NOTE_LINE_RE = re.compile(r"\beditor'?s?\s*note\b", re.I)


def load(src):
    """File path or Google Doc link (shared 'anyone with the link') -> text."""
    m = re.search(r"docs\.google\.com/document/d/([\w-]+)", src)
    if m:
        url = f"https://docs.google.com/document/d/{m.group(1)}/export?format=txt"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read()
            if b"<html" in body[:500].lower():
                raise ValueError("Google returned a sign-in page: the Doc is not shared as 'anyone with the link'")
            return body.decode("utf-8-sig")
    return open(src, encoding="utf-8-sig").read()


def brackets(line):
    """Top-level (...) groups, nesting-aware. An unclosed bracket runs to the end of the line."""
    out, depth, start = [], 0, None
    for i, ch in enumerate(line):
        if ch == "(":
            if depth == 0:
                start = i + 1
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
            if depth == 0:
                out.append(line[start:i])
    if depth and start is not None:
        out.append(line[start:])
    return [g.strip() for g in out if g.strip()]


def strip_brackets(line):
    depth, keep = 0, []
    for ch in line:
        if ch == "(":
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
        elif depth == 0:
            keep.append(ch)
    return re.sub(r"\s+", " ", "".join(keep)).strip()


def read_group(g):
    """One bracket group -> (refs, note)."""
    m = LEAD_RE.match(g)
    if m:
        red, red_n, end, a, b = m.groups()
        if red:
            refs = [("red", int(red_n) if red_n else None)]
        elif end:
            refs = [("end", 1)]
        else:
            refs = [("num", n) for n in range(int(a), int(b or a) + 1)]
        pos = m.end()
        if (red and red_n) or a:
            more = MORE_RE.match(g, pos)
            while more:                        # "(Red 1,2,3)" / "(4, 5)"
                refs.append(("red" if red else "num", int(more.group(1))))
                pos = more.end()
                more = MORE_RE.match(g, pos)
        note = g[pos:].strip().lstrip("+").strip()
        if end:
            note = (end.capitalize() + (" + " + note if note else "")) if note else ""
        if len(refs) > 1 and note:
            note = f"(cuts {refs[0][1]}-{refs[-1][1]}) {note}"
        return refs, note
    inner = INNER_RE.search(g)
    if inner and not XREF_RE.search(g):
        return [("num", int(inner.group(1)))], g
    return [], g


def parse(text):
    """-> dict(intro_notes=[...], games={n: {header, cuts: {ref: [notes]}, start_notes, refs_in_order}}, warnings)"""
    games, intro, warnings = {}, [], []
    cur = None
    for ln, raw in enumerate(text.splitlines(), 1):
        line = raw.strip().replace("’", "'")
        if not line:
            continue
        gm = GAME_RE.match(line)
        # "Game 5 Extra Clip (2)" is a heading too, but only when it is the next game in order
        if gm and len(gm.group(2).split()) <= 8 and ("(" not in gm.group(2) or int(gm.group(1)) == max(games, default=0) + 1):
            n = int(gm.group(1))
            if n in games:
                warnings.append(f"line {ln}: 'Game {n}' appears twice; continuing the first one")
            else:
                games[n] = dict(header=gm.group(2).strip(), cuts={}, start_notes=[], refs_in_order=[], lines=[])
            cur = games[n]
            if gm.group(2).strip():
                cur["start_notes"].append(gm.group(2).strip())
            continue
        groups = brackets(line)
        if cur is None:
            if NOTE_LINE_RE.search(line):
                intro.append(line)
            intro.extend(groups)
            continue
        line_refs, loose = [], []
        if NOTE_LINE_RE.search(line):
            loose.append(line)
        for g in groups:
            refs, note = read_group(g)
            if refs:
                for r in refs:
                    if r[0] == "red" and r[1] is None:  # bare "Red": the next red marker not yet named
                        used = {x[1] for x in cur["refs_in_order"] if x[0] == "red" and x[1]}
                        r = ("red", next(k for k in range(1, 99) if k not in used))
                    line_refs.append(r)
                    cur["cuts"].setdefault(r, [])
                    if r not in cur["refs_in_order"]:
                        cur["refs_in_order"].append(r)
                if note:
                    cur["cuts"][refs[0] if refs[0][0] != "red" else line_refs[-len(refs)]].append(note)
            else:
                loose.append(g)
        cur["lines"].append(dict(line=ln, text=strip_brackets(line), refs=line_refs))
        for note in loose:
            anchor = line_refs[0] if line_refs else (cur["refs_in_order"][-1] if cur["refs_in_order"] else None)
            if anchor:
                cur["cuts"].setdefault(anchor, []).append(note)
            else:
                cur["start_notes"].append(note)
    return dict(intro_notes=intro, games=games, warnings=warnings)


def ref_label(r):
    return {"num": lambda: str(r[1]), "red": lambda: f"Red {r[1]}", "end": lambda: "End"}[r[0]]()


if __name__ == "__main__":
    p = parse(load(sys.argv[1]))
    print("intro notes:", p["intro_notes"])
    for n, g in sorted(p["games"].items()):
        print(f"Game {n}  start notes: {g['start_notes']}")
        for r in sorted(g["cuts"], key=lambda r: ({"num": 0, "red": 1, "end": 2}[r[0]], r[1])):
            print(f"   {ref_label(r):>6}: {g['cuts'][r]}")
    for w in p["warnings"]:
        print("!", w)
