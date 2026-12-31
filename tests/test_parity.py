"""実況が、以前の版と同じ出力になるか。"""

import json
from pathlib import Path

import pytest

from go_bullet.cast import caster
from go_bullet.cast.caster import commentary, speak_sec
from go_bullet.cast.lines import SCENES, Scene
from go_bullet.games import MAP


@pytest.fixture
def old_lines(monkeypatch):
    """正解データを作ったときの定型文。lines.py の文を自由に書き換えても、場面の判定を比べられるようにする。"""
    scenes = json.loads((Path(__file__).parent / "golden_lines.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(caster, "SCENES", {k: Scene(*v) for k, v in scenes.items()})


@pytest.mark.parametrize("n", range(40))
def test_commentary(golden, played, old_lines, n):
    g = golden["games"][n]
    meta = {"seed": g["seed"], "duration": g["duration"], "series": g["series"], "teams": g["teams"]}
    lines = commentary(played[n], meta, MAP[g["mapId"]])
    assert [x.text for x in lines] == [x["text"] for x in g["lines"]]
    for a, b in zip(lines, g["lines"], strict=True):
        assert (a.t, a.end, a.who, a.key) == (pytest.approx(b["t"]), pytest.approx(b["end"]), b["who"], b["key"])


def test_speak_sec(golden):
    """実況の時間配分。読み仮名は以前の版から大きく増やしたので、ここでは比べない(tests/test_yomi.py)。"""
    for text, _, sec in golden["yomi"]:
        assert speak_sec(text) == pytest.approx(sec)


def test_lines():
    """定型文は400以上あり、重複がない。"""
    texts = [t for s in SCENES.values() for t in s.lines]
    assert len(texts) >= 400 and len(set(texts)) == len(texts)
