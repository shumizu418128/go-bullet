"""ラウンド制の試合と、ラウンドの合間の持ち替えの進行。"""

import asyncio
import math
import random
import secrets
import traceback
from dataclasses import dataclass, field
from datetime import datetime

from .arms import Guns, Run, Side, rearm
from .cast.caster import commentary
from .games import DURATION, MAP, Game, Genes, control_to_win, play, play_many
from .orders import DIALS, apply
from .rng import Rng
from .teams import NAMES, called, first_guns

TARGETS = [1, 2, 3]  # 何ラウンド先取か。BO1なら1、BO3なら2、BO5なら3
RESPAWNS = [None, 1, 0]  # 1人が1ラウンドに復帰できる回数。None なら何度でも、0 なら倒れたら退場


@dataclass
class Squad:
    """試合に出るチーム。"""

    id: str
    label: str
    genes: Genes


@dataclass
class Drill:
    """次のラウンドの装備を選ぶ、裏の練習試合。試合が中止されたら捨てる。"""

    sides: list[Side]  # 見終えるラウンドの [赤, 青]
    map: str
    respawns: int | None = None
    guns: list[Guns] | None = None  # 選んだ装備 [赤, 青]
    dropped: bool = False


class Dropped(Exception):
    """練習の途中で試合が中止された。"""


class Coach:
    """ラウンドの計算が済みしだい、裏で1つずつ練習する。間に合えば次のラウンドから、遅れても以降のラウンドで新しい装備を使う。"""

    def __init__(self, run: Run = play_many):
        self.run, self.turn = run, asyncio.Lock()
        self.tasks: set[asyncio.Task] = set()  # 途中で消えないよう、終わるまで持っておく

    def add(self, drill: Drill) -> None:
        task = asyncio.ensure_future(self._work(drill))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def _work(self, drill: Drill) -> None:
        async def run(games: list[Game]) -> list:
            if drill.dropped:
                raise Dropped
            return await self.run(games)

        async with self.turn:
            try:
                drill.guns = [await rearm(drill.sides, me, drill.map, run, Rng(secrets.randbits(32)), drill.respawns) for me in (0, 1)]
            except Dropped:
                pass
            except Exception:
                traceback.print_exc()


@dataclass
class Series:
    """何ラウンドか先に取った方が勝つ試合。出発地点はいつも赤が西、青が東。ラウンドごとに、その時点のチームの戦術で戦う。

    銃はラウンドの間は変えられない。見終えたラウンドの相手の装備を見て、次のラウンドの前に持ち替える。
    """

    map: str
    target: int
    squads: list[Squad]  # [赤, 青]
    duration: int = DURATION
    respawns: int | None = None
    seed: int = field(default_factory=lambda: secrets.randbits(31))
    id: str = field(default_factory=lambda: secrets.token_hex(4))
    wins: list[int] = field(default_factory=lambda: [0, 0])
    round: int = 0
    rec: dict = field(default_factory=dict)
    over: bool = False
    guns: list[Guns] = field(default_factory=list)  # 今の装備 [赤, 青]
    drills: list[Drill] = field(default_factory=list)  # 選んだ装備をまだ使っていないラウンド
    ordering: bool = False  # 赤に指示を出せる試合か
    dials: list[float] = field(default_factory=lambda: [0.0] * len(DIALS))  # 今の指示。次の指示を出すまで、ラウンドをまたいで続く
    text: str = ""  # 今の指示の文章
    game: Game | None = None  # 今のラウンドの条件。途中で指示が出たら、同じ条件で計算し直す
    meta: dict = field(default_factory=dict)
    base: Genes = field(default_factory=list)  # 今のラウンドの赤の、指示を足す前の遺伝子
    orders: list[tuple[float, str, list[float]]] = field(default_factory=list)  # 今のラウンドの指示 (時刻, 文章, つまみの値)

    def __post_init__(self) -> None:
        self.guns = self.guns or [first_guns(s.label) for s in self.squads]

    def swap_guns(self) -> list[list[tuple[int, int]]]:
        """選び終えた装備に持ち替え、替えた人を [赤, 青] それぞれ (背番号, 銃) で返す。間に合わなかった分は、次の機会に使う。"""
        ready = next((i for i in reversed(range(len(self.drills))) if self.drills[i].guns), None)
        if ready is None:
            return [[], []]
        old, self.guns = self.guns, self.drills[ready].guns
        del self.drills[: ready + 1]
        return [[(i, b) for i, (a, b) in enumerate(zip(x, y, strict=True)) if a != b] for x, y in zip(old, self.guns, strict=True)]

    async def next(self) -> Drill | None:
        """次のラウンドを最後まで計算する。画面は、その記録を先頭から再生する。返すのは、その次のラウンドのための練習。"""
        self.round += 1
        swaps = self.swap_guns()
        seed = (self.seed + self.round * 7919) & 0xFFFFFFFF
        red, blue = self.squads
        self.base, ordered = red.genes, apply(red.genes, self.dials)
        self.orders = [(0.0, self.text, self.dials)] if any(self.dials) else []
        self.game = Game(ordered, blue.genes, self.map, seed, False, self.duration, respawns=self.respawns, guns=self.guns[0] + self.guns[1])
        raw = await play(self.game)
        self.meta = {
            "seed": seed,
            "duration": self.duration,
            "respawns": self.respawns,
            "series": {"id": self.id, "target": self.target, "round": self.round, "wins": list(self.wins)},
            "teams": [
                {"label": called(s.label, side), "names": names, "guns": guns, "swaps": swap}
                for side, (s, names, guns, swap) in enumerate(zip(self.squads, NAMES, self.guns, swaps, strict=True))
            ],
        }
        self.rec = record(raw, self.meta, self.map) | self.told()
        won = {"red": 0, "blue": 1}.get(self.rec["result"]["winner"])
        # このラウンドで試合が終わるなら、次の装備は要らない。指示が出ると結果が変わりうるので、そのときは決めつけない
        if won is not None and self.wins[won] + 1 >= self.target and not self.ordering:
            return None
        drill = Drill([Side(g, guns) for g, guns in zip((ordered, blue.genes), self.guns, strict=True)], self.map, self.respawns)
        self.drills.append(drill)
        return drill

    def told(self) -> dict:
        """記録に入れる、このラウンドの指示。指示のない試合では何も足さない。"""
        return {"orders": self.orders} if self.ordering else {}

    async def order(self, t: float, text: str, dials: list[float]) -> None:
        """赤に指示を出す。t(秒)までの試合はそのまま残し、その先だけを計算し直す。ラウンドが終わっていれば、次のラウンドから効く。"""
        self.dials, self.text = dials, text
        t = math.ceil(max(0.0, t) * 10 - 1e-6) / 10  # 記録は0.1秒ごとなので、画面に出ているコマの次から変える
        if t >= self.rec["result"]["t"]:
            return
        self.orders = [o for o in self.orders if o[0] < t] + [(t, text, dials)]
        old = self.rec
        raw = await play(self.game, [(at, apply(self.base, d)) for at, _, d in self.orders])
        new = record(raw, self.meta, self.map) | self.told()
        # もう話した実況は変えず、その後だけを新しい実況に替える
        said = [x for x in old["lines"] if x[0] <= t]
        free = max(t, said[-1][1] if said else 0.0)
        new["lines"] = said + [x for x in new["lines"] if x[0] >= free]
        self.rec = new | {k: old[k] for k in ("id", "at")}

    def settle(self) -> None:
        """ラウンドを見終えたら1度だけ呼び、勝ち星を付ける。引き分けは取り直し、長引きすぎたら打ち切る。"""
        winner = self.rec["result"]["winner"]
        if winner != "draw":
            self.wins[winner == "blue"] += 1
        self.over = max(self.wins) >= self.target or self.round >= self.target * 2 + 3

    def stop(self) -> None:
        self.over = True
        for drill in self.drills:
            drill.dropped = True


def record(raw: dict, meta: dict, map_id: str) -> dict:
    """画面で再生し、リプレイとして保存する記録。再生に要るものだけを残す。"""
    (winner, reason), goal = raw["result"], control_to_win(meta["respawns"])
    red, blue = raw["control"]
    detail = f"拠点を{goal}秒支配" if reason == "control" else f"支配時間 赤{red:.1f}秒 青{blue:.1f}秒"
    if reason == "wipe":
        detail = "相打ちで両チーム全滅" if winner == "draw" else "相手が全員退場"
    now = datetime.now()
    return {
        "version": 1,
        "id": f"{now:%Y%m%d-%H%M%S}-{random.randrange(1000):03d}-{map_id}",
        "at": now.isoformat(timespec="seconds"),
        "map": map_id,
        **{k: meta[k] for k in ("duration", "respawns", "series", "teams")},
        "goal": goal,  # 勝つのに要る支配時間。これがない以前の記録は、どれも20秒
        # 1コマ: 時刻、陣地、支配時間、拠点の状態、弾、選手(x, y, 向き, 体力, 使わない0(昔の記録と並びをそろえるため), 復帰までの秒数。退場なら-1)
        "frames": [(*f[:5], [(*p[:4], 0, p[6]) for p in f[5]]) for f in raw["frames"]],
        "kills": [(t, a, b, head) for kind, t, a, b, _, head in raw["events"] if kind == "kill"],
        "strikes": [(t, a, b) for kind, t, a, b, melee, _ in raw["events"] if kind == "kill" and melee],  # 撃破のうち、武器で殴ったもの
        "zones": [(t, z) for kind, t, z, *_ in raw["events"] if kind == "zone"],
        "lines": [(round(x.t, 2), round(x.end, 2), x.text, x.who) for x in commentary(raw, meta, MAP[map_id])],
        "result": {"winner": winner, "reason": reason, "detail": detail, "t": raw["t"]},
    }
