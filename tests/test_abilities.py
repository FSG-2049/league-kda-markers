"""Ability marks: reading the countdowns and tying casts to cuts. No media needed."""
import os, re, sys

import numpy as np

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
import abilities as ab  # noqa: E402
import scriptcut  # noqa: E402


def look(states, fps=10, t0=100.0):
    """One ability over time: "on" or the countdown shown. -> (times, dict) as abilities.states gives it"""
    lit = np.array([s == "on" for s in states]); num = np.array([-1 if s == "on" else s for s in states], float)
    return t0 + np.arange(len(states)) / fps, dict(lit=lit, num=num, chg=np.full(len(states), -1), v=np.zeros((len(states), 1)))


def test_a_cast_is_where_the_countdown_starts():
    t, q = look(["on"] * 10 + [12] * 10 + [11] * 10)
    assert [round(e[0], 1) for e in ab.slot_events(t, q, True)] == [101.0]


def test_a_countdown_that_runs_already_is_no_cast():
    t, q = look([50] + [43] * 9 + [42] * 10)
    assert ab.slot_events(t, q, False, (100.0, 43.0)) == []


def test_an_ability_that_stays_on_is_one_cast():
    assert ab.merge([(10.0, .5), (14.0, 9.0)], False) == [10.0]
    assert ab.merge([(10.0, 9.0), (30.0, 9.0)], False) == [10.0, 30.0]


def test_every_icon_is_there():
    d = ab.data()
    assert len(d["ids"]) == len(d["names"]) == len(d["vec"]) and "Milio" in list(d["ids"])


class A:
    ab_pre, ab_post = 10, 3


def test_cast_belongs_to_the_cut_around_it():
    ct = dict(start=47, end=51, events=[dict(t=50)])
    assert scriptcut.cast_gap(ct, 48, A) == 0 and scriptcut.cast_gap(ct, 41, A) == 6
    assert scriptcut.cast_gap(ct, 39, A) == 1e9 and scriptcut.cast_gap(ct, 54, A) == 1e9


def test_no_bar_is_reported_and_never_stops_the_build(monkeypatch):
    class Issues:
        lines = []
        def add(self, *x): self.lines.append(x)
    a = A(); a.abilities, a.ab_when, a.build = "QR", "fights", None
    clip = dict(local="x.mp4", src_in=0, events=[]); part = dict(clip=clip, s=0, e=9, a=0, b=9)
    game = dict(index=1, parts=[part], cuts=[], extras=[])
    for what in (lambda *x: (None, None), lambda *x: 1 / 0):
        iss = Issues(); iss.lines = []
        monkeypatch.setattr(ab, "base_of", lambda v: v); monkeypatch.setattr(ab, "find_casts", what)
        r = scriptcut.mark_abilities(a, [game], iss)
        assert r["files"] == [] and r["build"]["count"] == {"Q": 0, "R": 0} and iss.lines


def test_ability_markers_have_their_own_tag():
    js = open(os.path.join(REPO, "panel", "host.jsx"), encoding="utf-8").read()
    kda, own = re.search(r'KDA_TAG = "(.*?)", ABILITY_TAG = "(.*?)"', js).groups()
    assert kda != own and not own.startswith(kda) and not kda.startswith(own)


def test_a_failed_look_is_not_saved_as_no_bar(tmp_path, monkeypatch):
    b = ab.Bars("x.mp4", str(tmp_path / "k"))
    monkeypatch.setattr(ab, "probe", lambda v: 1 / 0)
    assert b.also() is None
    b.got([1, 2]); b.read(lambda p: None)
    assert not os.path.exists(b.path)
