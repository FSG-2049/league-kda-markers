"""Cut rules, labels and the add-on door. No media needed."""
import os, re, subprocess, sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
import scriptcut  # noqa: E402
from scriptcut import DEFAULT_LABELS, Build, fill_events, resolve_labels, xml_doc  # noqa: E402

PREMIERE = {"Violet", "Iris", "Caribbean", "Lavender", "Cerulean", "Forest", "Rose", "Mango",
            "Purple", "Blue", "Teal", "Magenta", "Tan", "Green", "Brown", "Yellow"}


def ev(t, typ):
    return {"t": t, "type": typ}


def cut(events, dur=300):
    cuts, pieces = fill_events([dict(start=0, end=dur, kind="gap", cut=None)], events, 3, 1, 4, "")
    assert pieces[0]["start"] == 0 and pieces[-1]["end"] == dur                 # nothing is removed
    assert all(a["end"] == b["start"] for a, b in zip(pieces, pieces[1:]))      # no holes, no overlaps
    return [(c["start"], c["end"], c["kind"]) for c in cuts]


def test_every_event_is_a_cut():
    assert cut([ev(50, "kill"), ev(100, "death"), ev(200, "assist")]) == [(47, 51, "kill"), (97, 101, "death"), (197, 201, "assist")]


def test_close_events_are_one_fight():
    assert cut([ev(50, "kill"), ev(53, "death")]) == [(47, 54, "mixed")]
    assert cut([ev(50, "kill"), ev(54, "kill")]) == [(47, 55, "kill")]


def test_cuts_never_overlap():
    a, b = cut([ev(50, "kill"), ev(54.5, "death")])
    assert a[1] <= b[0]


def test_start_and_end_of_the_video():
    assert cut([ev(1, "kill"), ev(299.5, "death")]) == [(0, 2, "kill"), (296.5, 300, "death")]


def test_no_events_is_one_uncut_piece():
    assert cut([]) == []


def test_defaults_are_real_premiere_labels():
    used = [v for k, v in DEFAULT_LABELS.items() if k != "gap"]
    assert set(used) <= PREMIERE and len(used) == len(set(used))


def test_panel_defaults_match():
    js = open(os.path.join(REPO, "panel", "main.js"), encoding="utf-8").read()
    kinds = re.search(r"var SC_KINDS = (.*?);", js, re.S).group(1)
    assert {k: v for k, v in re.findall(r'\["(\w+)", "[^"]*", "(\w*)"\]', kinds)} == DEFAULT_LABELS


def test_blank_label_never_reaches_the_xml():
    labels, warnings = resolve_labels({"kill": "", "death": "Violet", "gap": ""})
    assert labels["kill"] == "Green" and labels["death"] == "Violet" and labels["gap"] == "" and warnings
    game = dict(index=1, name="1.mp4", local="1.mp4", frames=1200, n_audio=1, channels=[2], order=[0],
                pieces=[dict(start=0, end=5, kind="gap", cut=None), dict(start=5, end=20, kind="kill", cut=dict(ref="1"))])
    xml = xml_doc("T", [game], 60.0, 1920, 1080, labels)
    clips = re.findall(r"<clipitem [^>]*><name>G1 1 KILL</name>.*?</clipitem>", xml, re.S)
    assert len(clips) == 3 and all("<label2>Green</label2>" in c for c in clips)        # video + stereo audio
    assert xml.count("<sequence ") == 1 and "<name>T - KDA Cut</name>" in xml


def test_no_addon_is_a_plain_build(tmp_path, monkeypatch):
    monkeypatch.setattr(scriptcut, "HERE", str(tmp_path))
    assert scriptcut.build_class() is Build


def test_broken_addon_stops_the_build(tmp_path):
    """An add-on that is there but doesn't load must never turn into a plain build."""
    for f in os.listdir(REPO):
        if f.endswith((".py", ".npy", ".npz")):
            (tmp_path / f).write_bytes(open(os.path.join(REPO, f), "rb").read())
    (tmp_path / "addon").mkdir()
    for text in (None, "import nothing_like_this", "API = 0"):
        if text:
            (tmp_path / "addon" / "addon.py").write_text(text)
        r = subprocess.run([sys.executable, str(tmp_path / "scriptcut.py"), "--files", "a.mp4", "--peek"], capture_output=True, text=True)
        assert r.returncode and "ERROR the add-on" in r.stdout and "RESULT" not in r.stdout, (text, r.stdout, r.stderr)
