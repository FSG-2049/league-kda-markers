"""Red cuts must reach Premiere with a real label (they once came in unlabelled)."""
import os, re, sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
import script_parse  # noqa: E402
from scriptcut import DEFAULT_LABELS, resolve_labels, xml_doc  # noqa: E402

PREMIERE = {"Violet", "Iris", "Caribbean", "Lavender", "Cerulean", "Forest", "Rose", "Mango",
            "Purple", "Blue", "Teal", "Magenta", "Tan", "Green", "Brown", "Yellow"}


def test_defaults_are_real_premiere_labels():
    assert {v for k, v in DEFAULT_LABELS.items() if k != "gap"} <= PREMIERE
    used = [v for v in DEFAULT_LABELS.values() if v]
    assert len(used) == len(set(used))


def test_panel_defaults_match():
    js = open(os.path.join(REPO, "panel", "main.js"), encoding="utf-8").read()
    kinds = re.search(r"var SC_KINDS = (.*?);", js, re.S).group(1)
    assert {k: v for k, v in re.findall(r'\["(\w+)", "[^"]*", "(\w*)"\]', kinds)} == DEFAULT_LABELS


def test_blank_red_label_never_reaches_the_xml():
    # a build that sent an empty red label
    labels, warnings = resolve_labels({"kill": "Violet", "death": "Green", "red": "", "gap": ""})
    assert labels["red"] == "Rose" and labels["gap"] == "" and warnings
    game = dict(index=1, name="1.mp4", local="1.mp4", frames=1200, n_audio=1, channels=[2], order=[0],
                pieces=[dict(start=0, end=5, kind="gap", cut=None),
                        dict(start=5, end=20, kind="red", cut=dict(ref="Red 1"))])
    xml = xml_doc("T", [game], 60.0, 1920, 1080, labels)
    red = re.findall(r"<clipitem [^>]*><name>G1 Red 1 RED</name>.*?</clipitem>", xml, re.S)
    assert len(red) == 3 and all("<label2>Rose</label2>" in c for c in red)   # video + stereo audio


def test_lists():
    red = lambda *n: [("red", i) for i in n]
    num = lambda *n: [("num", i) for i in n]
    assert script_parse.read_group("Red 1,2,3,4,5") == (red(1, 2, 3, 4, 5), "")
    assert script_parse.read_group("4, 5 & 6 + zoom")[0] == num(4, 5, 6)
    assert script_parse.read_group("8, 2 kills here") == (num(8), ", 2 kills here")
    assert script_parse.read_group("Red") == ([("red", None)], "")


def test_game_heading_with_brackets():
    g = script_parse.parse("Game 4\nline (1)\nGame 5 Extra Clip (2)\nother line (1 + zoom)\nGame 4 (3) was fun\n")["games"]
    assert sorted(g) == [4, 5]
    assert g[4]["cuts"] == {("num", 1): []} and g[5]["cuts"][("num", 1)] == ["zoom"]
