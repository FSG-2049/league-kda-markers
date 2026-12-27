"""Cut-rule tests for scriptcut.build_pieces. No media needed.

Rules (agreed 2026-12-07, see README "Cut rule"):
- a piece starts `pre` s before the marker (never before the previous piece's end, never below 0)
- it ends at the first K/D/A change within `reach` s after the marker, extended through changes that
  follow within `chain` s of each other, plus `tail`
- no change -> marker + `fallback`, labelled "other"
- nothing is removed: the pieces cover [0, duration] with no holes and no overlaps
"""
import os, sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scriptcut import build_pieces  # noqa: E402

A = SimpleNamespace(pre=5.0, reach=15.0, fallback=10.0, tail=1.0, chain=2.0)


def mk(t):
    return {"t": t}


def ev(t, typ):
    return {"t": t, "type": typ}


def covers(pieces, dur):
    assert pieces[0]["start"] == 0.0
    assert abs(pieces[-1]["end"] - dur) < 1e-9
    for a, b in zip(pieces, pieces[1:]):
        assert abs(a["end"] - b["start"]) < 1e-9, (a, b)
        assert a["end"] > a["start"]


def test_kill_after_marker():
    cuts, pieces = build_pieces([mk(100)], [ev(104, "kill")], 300, A)
    c = cuts[0]
    assert c["start"] == 95 and c["end"] == 105 and c["kind"] == "kill"
    assert [p["kind"] for p in pieces] == ["gap", "kill", "gap"]
    covers(pieces, 300)


def test_no_change_falls_back_to_other():
    cuts, pieces = build_pieces([mk(100)], [ev(130, "kill")], 300, A)  # 30 s later: outside reach
    assert cuts[0]["kind"] == "other" and cuts[0]["end"] == 110
    covers(pieces, 300)


def test_chain_extends_and_mixes():
    events = [ev(103, "kill"), ev(104.5, "death"), ev(110, "assist")]  # 110 is > chain after 104.5
    cuts, _ = build_pieces([mk(100)], events, 300, A)
    assert cuts[0]["end"] == 105.5
    assert cuts[0]["kind"] == "mixed"


def test_lead_in_never_overlaps_previous_piece():
    cuts, pieces = build_pieces([mk(100), mk(103)], [ev(101, "kill"), ev(106, "assist")], 300, A)
    assert cuts[1]["start"] == cuts[0]["end"]
    covers(pieces, 300)


def test_marker_near_start_and_end_clamped():
    cuts, pieces = build_pieces([mk(2), mk(298)], [], 300, A)
    assert cuts[0]["start"] == 0.0
    assert cuts[1]["end"] == 300
    covers(pieces, 300)


def test_kda_inside_lead_in_is_flagged():
    cuts, _ = build_pieces([mk(100)], [ev(97, "assist"), ev(104, "kill")], 300, A)
    assert any("inside the lead-in" in f for f in cuts[0]["flags"])
    assert cuts[0]["kind"] == "kill"


def test_red_marker_always_red_even_with_kda_event():
    red = dict(mk(100), color="Red")
    cuts, pieces = build_pieces([red, mk(200)], [ev(104, "kill"), ev(204, "death")], 300, A)
    assert [c["kind"] for c in cuts] == ["red", "death"]
    assert "red" in [p["kind"] for p in pieces]


def test_long_cut_does_not_eat_into_red():
    red = dict(mk(108), color="Red")
    cuts, pieces = build_pieces([mk(100), red], [ev(112, "kill")], 300, A)
    assert cuts[0]["end"] == 103 and cuts[1]["start"] == 103 and cuts[1]["kind"] == "red"
    covers(pieces, 300)
