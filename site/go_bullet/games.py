"""Rust の計算(WebAssembly)を呼ぶ窓口。試合の条件と成績に名前を付ける。"""

import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import NamedTuple

INFO = json.loads((Path(__file__).parent / "core.json").read_text(encoding="utf-8"))  # マップや戦法の一覧。build.sh が Rust から書き出す
MAPS = INFO["maps"]
MAP = {m["id"]: m for m in MAPS}
DURATION = 60  # 1ラウンドの制限時間(秒)。観戦する試合も、裏の練習試合も同じ長さにする
Genes = list[float]
# 立ち回りの仕組みのうち、標準で切っているもの。careful(自殺行為の抑制)は、切った側が勝率55%(1000試合)だったので使わない
OFF = ["careful"]


def control_to_win(respawns: int | None) -> int:
    """勝つのに要る支配時間(秒)。respawns は1人が復帰できる回数で、None なら何度でも。"""
    return INFO["goals"][0 if respawns == 0 else 2]


class Game(NamedTuple):
    """1試合の条件。遺伝子が None なら、性格のない仮AI。"""

    red: Genes | None
    blue: Genes | None
    map: str
    seed: int
    swap: bool
    duration: float = DURATION
    off: tuple[list[str], list[str]] = (OFF, OFF)  # 赤と青それぞれで切る仕組み(core/src/flags.rs の名前)
    respawns: int | None = None  # 1人が1ラウンドに復帰できる回数。None なら何度でも
    guns: tuple[int, ...] = (1,) * 10  # 10人の銃。0=近距離 1=中距離 2=遠距離


class Score(NamedTuple):
    """1チームの成績。obj は3つの目的 [勝つ力, 連携, 陣取り]、acts は選手ごとの各行動の回数、style は戦い方 [広がり, 拠点固め]。"""

    win: float
    obj: list[float]
    acts: list[list[int]]
    style: list[float] = [0.0] * 2


class Core:
    """計算の頼み先。ブラウザでは main.py が、裏で計算する仕組み(pool.js)につなぐ。JSON を渡すと JSON が返る。"""

    call: Callable[[str], Awaitable[str]]


async def ask(value: dict):
    out = json.loads(await Core.call(json.dumps(value)))
    if isinstance(out, dict) and "error" in out:
        raise ValueError(out["error"])
    return out


async def play(game: Game, turns: list[tuple[float, Genes]] | None = None) -> dict:
    """1試合を最後まで計算し、観戦用の記録を返す。turns は、途中で切り替える赤の遺伝子 (時刻, 遺伝子)。最初の時刻までは、切り替えない試合と同じになる。"""
    return await ask({"op": "play", "job": game, "turns": turns or []})


async def play_many(games: list[Game]) -> list[tuple[Score, Score]]:
    """たくさんの試合を計算し、[赤の成績, 青の成績] を返す。"""
    teams, number = [], {}
    for genes in (g for game in games for g in game[:2]):
        if id(genes) not in number:
            number[id(genes)] = len(teams)
            teams.append(genes)
    jobs = [(number[id(g.red)], number[id(g.blue)], *g[2:]) for g in games]
    return [(Score(*r), Score(*b)) for r, b in await ask({"op": "scores", "teams": teams, "jobs": jobs})]
