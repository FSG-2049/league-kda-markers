"""Games must come out the same however the footage is saved. No media needed."""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fast_scan import clock_resets  # noqa: E402
from games import find_games  # noqa: E402


def g(start, end, c0=5, c1=None, k0=(0, 0, 0), k1=(3, 4, 5)):
    return dict(start=start, end=end, first_clock=c0, last_clock=c1 if c1 is not None else c0 + int(end - start),
                first_kda=list(k0), last_kda=list(k1), check="ok")


def clip(i, dur, games, src_in=0.0):
    return dict(index=i, name=f"{i}.mp4", local=f"{i}.mp4", src_in=src_in, dur=dur, scan=dict(games=games))


def test_one_file_per_game():
    games, asks, _ = find_games([clip(1, 1800, [g(2, 1790)]), clip(2, 1500, [g(3, 1490)])])
    assert [len(x["parts"]) for x in games] == [1, 1] and not asks
    assert (games[0]["parts"][0]["s"], games[0]["parts"][0]["e"]) == (0.0, 1800)


def test_many_games_in_one_file():
    games, asks, _ = find_games([clip(1, 9000, [g(2700, 4200), g(5400, 6900), g(7600, 8900)])], expected=(3, "There should be {} games, but I found {}."))
    p = [x["parts"][0] for x in games]
    assert len(games) == 3 and not asks
    assert p[0]["a"] == 0 and p[0]["b"] == p[1]["a"] == 5400 and p[2]["b"] == 9000
    assert (p[0]["s"], p[0]["e"]) == (2700, 4200) and p[2]["e"] == 9000


def test_one_recording_cut_into_clips():
    rec = [g(2700, 4200), g(5400, 6900)]
    games, _, _ = find_games([clip(1, 1520, rec, src_in=2690.0), clip(2, 1520, rec, src_in=5390.0)])
    assert len(games) == 2 and all(x["parts"][0]["a"] == 0 for x in games)


def test_game_split_over_two_files_is_joined():
    a = clip(1, 900, [g(2, 890, 5, 893, k1=(2, 1, 4))])
    b = clip(2, 1000, [g(1, 990, 960, 1949, k0=(2, 1, 4), k1=(5, 2, 9))])
    c = clip(3, 1000, [g(1, 990)])
    games, asks, _ = find_games([a, b, c])
    assert [x["keys"] for x in games] == [["1:1", "2:1"], ["3:1"]] and not asks
    assert len(find_games([a, b, c], edits=dict(apart=["2:1"]))[0]) == 3


def test_count_mismatch_asks_and_edits_win():
    clips = [clip(1, 9000, [g(100, 2000), g(2500, 4200), g(5000, 8900)])]
    games, asks, _ = find_games(clips, expected=(2, "There should be {} games, but I found {}."))
    assert len(games) == 3 and "2 games" in asks[0]
    games, asks, gone = find_games(clips, expected=(2, "There should be {} games, but I found {}."), edits=dict(skip=["1:1"]))
    assert gone[0]["key"] == "1:1"
    assert [x["keys"] for x in games] == [["1:2"], ["1:3"]] and not asks
    assert len(find_games(clips, edits=dict(split=[[1, 6000]]))[0]) == 4
    assert len(find_games(clips, edits=dict(join=["1:2"]))[0]) == 2


def test_clock_resets():
    run = lambda t0, c0, n, k: [(t0 + 2 * i, k, c0 + 2 * i) for i in range(n)]
    z = (0, 0, 0)
    assert [r[1] for r in clock_resets(run(0, 0, 50, z) + run(500, 3, 50, z))] == [500]         # 0/0/0 both sides
    assert [r[2] for r in clock_resets(run(0, 900, 50, (1, 2, 3)) + run(500, 300, 40, (4, 4, 4)))] == [(4, 4, 4)]
    assert not clock_resets(run(0, 300, 50, (1, 2, 3)) + run(500, 200, 40, (1, 2, 3)))          # replay
    one_bad = run(0, 300, 50, z); one_bad[20] = (40, z, 5)
    assert not clock_resets(one_bad)
    # end of a game: the clock misreads for a moment right as the last death comes in
    assert not clock_resets(run(0, 300, 50, (14, 5, 16)) + run(100, 200, 4, (14, 6, 16)))
    assert not clock_resets(run(0, 300, 50, (14, 5, 16)) + run(100, 300, 40, (14, 6, 16)))
