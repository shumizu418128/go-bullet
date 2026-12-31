"""赤チームへの指示。文章を Jev(TypeSafe AI)で「つまみ」の段階に直し、つまみの分だけ遺伝子をずらす。

つまみは「広がる」「前に出る」のような、試合に現れる動きの向き。向き(遺伝子をどうずらすとその動きが増えるか)は
向きは練習試合から求めて dials.json に入れてあり、ここでは足し算だけをする。元の遺伝子は書き換えない。
Jev のキーは画面に置けないので、Jev への質問は中継(worker/index.js)が作って送る。
"""

import json
from collections.abc import Awaitable, Callable
from pathlib import Path

from .games import Genes
from .policy import clip

DIALS = ["wide", "hold", "push", "flank", "retreat"]  # 広がり、拠点、攻め、回り込み、引き際。質問の文は worker/index.js にある
LIMIT = 2.0  # つまみは -2(大きく減らす)〜 +2(大きく増やす)
QUIET = 0.6  # これより小さい答えは、触れていないとみなす
SAID = 0.4  # 「直接言っているか」(0〜1)がこれより小さいつまみは動かさない
LETTERS = 200  # 指示の長さの上限
SHIFT = json.loads((Path(__file__).parent / "dials.json").read_text(encoding="utf-8"))  # つまみごとの、1段あたりの遺伝子のずれ
# 増やす側の (+1, +2) で、ずれを何倍にするか。書いていないものは (1, 2)。そのままでは動きがほとんど変わらなかった3つを強めている。
# これ以上強めると、元の自分との対戦の勝率が3割を大きく切る(引き際は4倍で2割)
MORE = {"wide": (2.0, 3.0), "flank": (3.0, 5.0), "retreat": (2.0, 2.6)}


class Unread(Exception):
    """指示を読み取れなかった。理由を画面に出す。"""


class Jev:
    """Jev の頼み先。ブラウザでは main.py が中継につなぐ。文章を渡すと {"scores": …} か {"error": 理由} が返る。"""

    ask: Callable[[str], Awaitable[dict]]


def tidy(values: list[float]) -> list[float]:
    """つまみの値を、範囲の中に収めて0.5刻みにする。"""
    return [round(max(-LIMIT, min(LIMIT, v)) * 2) / 2 for v in values]


def strength(key: str, v: float) -> float:
    """つまみの値を、遺伝子のずれの倍率にする。間の値は直線でつなぐ。"""
    one, two = MORE.get(key, (1.0, 2.0))
    if v <= 0:
        return v
    return v * one if v <= 1 else one + (v - 1) * (two - one)


def apply(genes: Genes, dials: list[float]) -> Genes:
    """つまみの分だけずらした、新しい遺伝子。どの遺伝子も、進化で取れる範囲を超えない。"""
    out = list(genes)
    for key, v in zip(DIALS, dials, strict=True):
        if v:
            k = strength(key, v)
            out = [x + k * s for x, s in zip(out, SHIFT[key], strict=True)]
    return [clip(i, x) for i, x in enumerate(out)] if any(dials) else out


async def interpret(text: str) -> list[float]:
    """指示の文章を、つまみの値にする。送るのは指示の文章だけで、試合の内容は送らない。"""
    text = " ".join(text.split())[:LETTERS]
    if not text:
        raise Unread("指示が空です")
    reply = await Jev.ask(text)
    if "error" in reply:
        raise Unread(reply["error"])
    try:
        raw = [float(reply["scores"][k]) - 2 for k in DIALS]
        said = [float(reply["scores"][f"{k}_said"]) for k in DIALS]
    except (KeyError, TypeError, ValueError):
        raise Unread("サーバーの答えを読み取れません") from None
    dials = tidy([v if abs(v) >= QUIET and s >= SAID else 0.0 for v, s in zip(raw, said, strict=True)])
    if not any(dials):
        raise Unread("作戦を読み取れませんでした。言い方を変えてみてください")
    return dials
