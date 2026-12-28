"""Footage -> a list of GAMES, however the creator saved it.

One file per game, many games in one recording, one recording cut into several clips, or one game split over
two files (crash) all come out the same: games in order, each made of one or more parts of a clip. The rest of the tool
only works with games, never with "file 3 = game 3".

clip  = dict(index, name, local, src_in, dur, scan)          seconds; src_in = where the clip starts in its file
part  = dict(clip, a, b, s, e)   seconds from the start of the clip. [a, b) = markers in here belong to this game;
                                 [s, e] = the game itself (what is outside is queue / lobby footage)
game  = dict(index, keys, parts, ...)                        key "2:3" = third game found in the second clip
"""

LEAD, OUTRO = 60, 120      # up to this much before/after a clip's first/last game is not worth a razor


def _in_clip(clip):
    """The scan's games that are visible in this clip, in clip seconds."""
    a, b = clip["src_in"], clip["src_in"] + clip["dur"]
    out = []
    for g in (clip.get("scan") or {}).get("games", []):
        s, e = g["start"], g.get("end", g["start"])
        if e <= a + 1 or s >= b - 1 or e - s < 20:      # a few seconds of HUD is a loading screen or a stray read
            continue
        out.append(dict(s=max(0.0, s - a), e=min(clip["dur"], e - a), first_clock=g.get("first_clock"),
                        last_clock=g.get("last_clock"), first_kda=g["first_kda"], last_kda=g["last_kda"],
                        check=g.get("check"), whole=s >= a and e <= b))
    return out


def continues(prev, cur):
    """Is `cur` (start of a clip) the rest of the game `prev` (end of the clip before)? -> "yes" / "maybe" / "no" """
    a, b = prev.get("last_clock"), cur.get("first_clock")
    if a is None or b is None or b < 90 or not a - 30 <= b <= a + 600:
        return "no"
    d = [y - x for x, y in zip(prev["last_kda"], cur["first_kda"])]
    if min(d) < 0:
        return "maybe" if sum(d) > -3 else "no"
    return "yes" if sum(d) <= 6 else "maybe"


def find_games(clips, expected=None, edits=None):
    """-> (games, asks, skipped rows). edits = {"skip": [key], "join": [key], "apart": [key], "split": [[clip index, seconds]]}
    asks = plain sentences about anything that needs a look before cutting.
    expected = (how many games there should be, what to say when there are more or fewer)"""
    edits, want = edits or {}, expected[0] if expected else None
    skip, join, apart = (set(edits.get(k, [])) for k in ("skip", "join", "apart"))
    splits = edits.get("split", [])
    one_each = want == len(clips) and not edits     # as many clips as there should be games: nothing to work out
    asks, found, skipped = [], [], []
    for c in clips:
        gs = _in_clip(c)
        nohud = not gs
        if one_each or nohud:
            only = gs[0] if len(gs) == 1 else dict(first_clock=None, last_clock=None, first_kda=[0, 0, 0],
                                                   last_kda=[0, 0, 0], check=None, whole=True)
            gs = [dict(only, s=0.0, e=c["dur"])]
        for ci, t in splits:
            if ci != c["index"]:
                continue
            for i, g in enumerate(gs):
                if g["s"] + 5 < t < g["e"] - 5:
                    gs[i:i + 1] = [dict(g, e=t, last_clock=None, whole=False),
                                   dict(g, s=t, first_clock=None, whole=False)]
                    break
        if gs[0]["s"] < LEAD:
            gs[0]["s"] = 0.0
        if c["dur"] - gs[-1]["e"] < OUTRO:
            gs[-1]["e"] = c["dur"]
        for i, g in enumerate(gs):
            g.update(clip=c, key=f"{c['index']}:{i + 1}", first=i == 0, nohud=nohud,
                     a=0.0 if i == 0 else g["s"], b=gs[i + 1]["s"] if i + 1 < len(gs) else c["dur"])
            found.append(g)

    games, prev = [], None
    for g in found:
        if g["key"] in skip:
            skipped.append(dict(key=g["key"], file=g["clip"]["name"], clip=g["clip"]["index"], s=round(g["s"], 1), e=round(g["e"], 1)))
            prev = None
            continue
        joined = g["key"] in join and prev is not None
        if not joined and not one_each and prev is not None and g["first"] and g["key"] not in apart:
            c = continues(prev, g)
            joined = c == "yes"
            if c == "maybe" and not edits:
                asks.append(f"{g['clip']['name']} may be the rest of game {len(games)}. Join them?")
        part = dict(clip=g["clip"], a=g["a"], b=g["b"], s=g["s"], e=g["e"])
        if joined:
            games[-1]["parts"].append(part); games[-1]["keys"].append(g["key"])
            games[-1]["checks"].append(g["check"])
        else:
            games.append(dict(index=len(games) + 1, keys=[g["key"]], parts=[part], checks=[g["check"]],
                              nohud=g["nohud"], midway=(g["first_clock"] or 0) > 120 and g["whole"]))
        prev = g
    if want and not one_each and want != len(games) and not edits:
        asks.insert(0, expected[1].format(want, len(games)))
    return games, asks, skipped
