"""ラウンドの合間の持ち替え。見終えたラウンドの相手の装備に対して、どの装備なら勝てるかを練習試合で選ぶ。

練習は、今の相手、今のマップ、同じ出発地点で行う。装備を変えるのは試合の中だけで、次の試合は最初の装備に戻る。
"""

from collections.abc import Awaitable, Callable
from typing import NamedTuple

from .games import Game, Genes, Score
from .rng import Rng
from .teams import GUNS

Guns = tuple[int, ...]  # 5人の銃
Run = Callable[[list[Game]], Awaitable[list[tuple[Score, Score]]]]
# 勝ち抜き。(残っている案の数, それぞれの試合数)。遊ぶ人のPCで計算するので、1ラウンド見る間に終わる量にしている
STAGES = [(12, 10), (4, 24), (2, 50)]
MARGIN = 0.03  # 今の装備より、成績がこれだけ良ければ持ち替える


class Side(NamedTuple):
    genes: Genes
    guns: Guns


def ideas(now: Guns, n: int, rng: Rng) -> list[Guns]:
    """今の装備と、そこから1〜2人だけ変えた案、全員を選び直した案。"""
    out = [now]
    while len(out) < n:
        g = list(now)
        for _ in range(1 + rng.below(2)) if len(out) % 2 else range(5):
            g[rng.below(5)] = rng.below(len(GUNS))
        if tuple(g) not in out:
            out.append(tuple(g))
    return out


async def rearm(teams: list[Side], me: int, map_id: str, run: Run, rng: Rng, respawns: int | None = None) -> Guns:
    """me(0=赤、1=青)の次の装備。相手は、見終えたラウンドと同じ装備で来ると考える。"""
    mine, foe = teams[me], teams[1 - me]
    pool = ideas(mine.guns, STAGES[0][0], rng)
    total, played = dict.fromkeys(pool, 0.0), dict.fromkeys(pool, 0)
    for keep, n in STAGES:
        # 今の装備は最後まで残し、いつも比べる相手にする
        pool = [mine.guns, *sorted((g for g in pool if g != mine.guns), key=lambda g: -total[g] / max(1, played[g]))[: keep - 1]]
        seeds = [rng.below(2**31) for _ in range(n)]
        jobs = []
        for g in pool:
            pair = [Side(mine.genes, g), foe] if me == 0 else [foe, Side(mine.genes, g)]
            jobs += [Game(pair[0].genes, pair[1].genes, map_id, s, False, respawns=respawns, guns=pair[0].guns + pair[1].guns) for s in seeds]
        out = await run(jobs)
        for i, g in enumerate(pool):
            total[g] += sum(r[me].obj[0] for r in out[i * n : i * n + n])
            played[g] += n
    now, best = (total[g] / played[g] for g in pool)
    return pool[1] if best - now >= MARGIN else mine.guns
