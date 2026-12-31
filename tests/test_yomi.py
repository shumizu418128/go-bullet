"""実況の読み仮名。読み間違えられる言葉が、漢字のまま読み上げに渡らないか。"""

import re

import pytest
import stats
import words

from go_bullet.cast.lines import SCENES
from go_bullet.cast.yomi import YOMI, spoken
from go_bullet.games import MAPS
from go_bullet.teams import NAMES, ROLES

TEAMS = ["強襲", "挟撃", "籠城", "速攻", "包囲", "占領", "挑戦者1"]


def everything():
    """実況と煽りで読み上げるすべての文。"""
    fill = {"{map}": "", "{A}": "赤のケビン", "{a}": "ケビン", "{B}": "青のレオ", "{T}": "赤", "{U}": "青", "{n}": "3", "{m}": "2", "{k}": "2", "{d}": "1.5", "{G}": "中距離", "{L}": "アダムとニックが中距離、エマが遠距離"}
    for scene in SCENES.values():
        for line in scene.lines:
            yield re.sub(r"\{\w+\}", lambda m: fill.get(m[0], ""), line)
    yield from (m["name"] for m in MAPS)
    yield from TEAMS
    yield from ROLES
    yield words.names({"teams": [{"label": t} for t in TEAMS[:2]]})
    for lines in stats.REMARKS.values():
        yield from (line.format(X="赤", Y="青", A="赤のケビン", n=3) for line in lines)
    for target in (1, 2, 3):
        for a in range(target):
            for b in range(target):
                yield words.hype({"series": {"target": target, "round": a + b + 1, "wins": [a, b]}})


def test_no_compound_left():
    """漢字が2字以上続く熟語には、すべて読み仮名が付いている。"""
    # 「絶対」が「絶タイ」になるような、熟語の一部だけの置き換えも見つける
    left = {w for line in everything() for w in re.findall(r"[一-龥々]{2,}|[一-龥](?<![赤青])タイ(?![ァ-ヴー])", spoken(line))}
    assert not left, f"go_bullet/cast/yomi.py に読みを足してください: {sorted(left)}"


def test_no_ambiguous_left():
    """1字でも読みが分かれやすい字(中=ナカ/チュウ、主=ヌシ/アルジ、数=カズ/スウ、間=マ/アイダ)は、漢字のまま渡さない。"""
    left = {line for line in everything() if re.search("[中主数間]", spoken(line))}
    assert not left, f"go_bullet/cast/yomi.py に読みを足してください: {sorted(left)}"


def test_names():
    """10人の名前はすべて違い、実況の文や読み仮名と紛れない。"""
    names = [n for team in NAMES for n in team]
    assert len(names) == 10 and not [(a, b) for a in names for b in names if a is not b and a in b]
    assert not [n for n in names for s in SCENES.values() for line in s.lines if n in line]
    assert all(spoken(n) == n for n in names)


def test_no_compound_in_readings():
    assert not [(w, r) for w, r in YOMI.items() if re.search(r"[一-龥]{2}", r) or w == r]


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("撃破！", "ゲキハ！"),
        ("カバーが間に合った！赤のケビン、青のニックを撃破！", "カバーがマニアッタ！赤のケビン、青のニックをゲキハ！"),
        ("絶対に落とせない！", "ゼッタイに落とせない！"),
        ("残り1.5秒", "残りイッテンゴビョウ"),
        ("3対2", "サンタイニ"),
        ("敗れた中でも光ったのは赤のケビン！", "ヤブレタナカデモ光ったのは赤のケビン！"),
        ("拠点の中で", "キョテンのナカで"),
        ("リロード中を", "リロードチュウを"),
        ("赤のケビンの中距離の銃", "赤のケビンのチュウキョリのジュウ"),
        ("拠点の持ち主が", "キョテンのモチヌシが"),
        ("人数は", "ニンズウは"),
        ("1人目！", "ヒトリ目！"),
        ("先に3つ取った方の勝ちだ！", "先にミッツ取ったホウの勝ちだ！"),
    ],
)
def test_reading(text, want):
    assert spoken(text) == want
