"""試合の進行、持ち替え、赤への指示、保存。"""

import asyncio
import json

import pytest
from conftest import Box, seed_genome
from go_bullet import orders
from go_bullet.api import Api
from go_bullet.arms import Side, rearm
from go_bullet.games import Score
from go_bullet.policy import GENES, bounds
from go_bullet.rng import Rng
from go_bullet.series import Coach, Drill, Series, Squad
from go_bullet.store import Store
from go_bullet.teams import BLUE, CLOSE, FIRST_GUNS, LONG, MID, TEAMS, first_guns

PUSH, NONE = [0.0, 0.0, 2.0, 0.0, 0.0], [0.0] * 5
START = {"map": "maze", "red": "t1", "blue": "t1", "target": 3, "respawns": 1}


def squad(name="a"):
    return Squad(name, name, seed_genome())


def series(target, **more):
    return Series("maze", target, [squad(), squad("b")], 20, **more)


async def finish(s, winners):
    """計算した結果の勝者だけを差し替えて、ラウンドを進める。"""
    n = 0
    while not s.over:
        await s.next()
        s.rec["result"]["winner"] = winners[n % len(winners)]
        s.settle()
        n += 1
    return n


@pytest.mark.parametrize("target", [1, 2, 3])
def test_first_to(target):
    async def run():
        s = series(target)
        assert await finish(s, ["red"]) == target and s.wins == [target, 0]
        s = series(target)
        assert await finish(s, ["red", "blue"]) == target * 2 - 1 and s.wins == [target, target - 1]

    asyncio.run(run())


def test_draw():
    """引き分けは取り直し。続いても無限には続かない。"""

    async def run():
        s = series(1)
        assert await finish(s, ["draw", "blue"]) == 2 and s.wins == [0, 1]
        s = series(3)
        assert await finish(s, ["draw"]) == 9 and s.wins == [0, 0]

    asyncio.run(run())


def test_first_guns():
    """最初の装備はチームごとに決まっていて、赤でも青でも、何試合しても変わらない。呼び名は赤と青で違う。"""
    assert set(FIRST_GUNS) == set(TEAMS) == set(BLUE)
    for t in TEAMS:
        s = Squad("a", t, seed_genome())
        assert all(Series("maze", 1, [s, s], seed=n).guns == [first_guns(t)] * 2 for n in range(3))


def test_swap_guns_between_rounds():
    """選んだ装備は、次のラウンドで初めて使う。間に合わなければ、そのまま戦う。"""

    async def run():
        s = series(3)
        one = await s.next()
        assert [x.guns for x in one.sides] == s.guns
        await s.next()  # まだ選び終えていない
        assert s.guns == [(MID,) * 5] * 2 and all(t["swaps"] == [] for t in s.rec["teams"])
        one.guns = [(MID, LONG, MID, MID, MID), (MID,) * 5]
        await s.next()
        assert [t["guns"] for t in s.rec["teams"]] == one.guns
        assert [t["swaps"] for t in s.rec["teams"]] == [[(1, LONG)], []]
        await s.next()
        assert s.guns == one.guns and s.rec["teams"][0]["swaps"] == []

    asyncio.run(run())


def test_no_rearm_after_last_round():
    """試合が決まるラウンドの後は、次がないので選ばない。"""

    async def run():
        s = series(1)
        assert (await s.next() is None) == (s.rec["result"]["winner"] != "draw")

    asyncio.run(run())


def likes(me, kind):
    """me の側が、kind の銃を多く持つほど勝つ練習試合。"""

    async def run(games):
        wins = [g.guns[me * 5 : me * 5 + 5].count(kind) / 5 for g in games]
        return [tuple(Score(0, [w if t == me else 1 - w, 0, 0], []) for t in (0, 1)) for w in wins]

    return run


@pytest.mark.parametrize("me", [0, 1])
def test_rearm_picks_winner(me):
    """練習で一番勝った装備を選ぶ。差がなければ持ち替えない。青の側でも同じ。"""
    now = (MID,) * 5
    sides = [Side(seed_genome(), now)] * 2
    assert asyncio.run(rearm(sides, me, "maze", likes(me, LONG), Rng(3))).count(LONG) >= 2
    assert asyncio.run(rearm(sides, me, "maze", likes(me, 9), Rng(3))) == now


def test_coach(capsys):
    """練習が失敗しても、次の練習は続く。中止された試合の練習は、途中でやめる。"""
    calls = []

    async def run(games):
        calls.append({g.respawns for g in games})
        if len(calls) == 1:
            raise RuntimeError("わざと失敗")
        return await likes(0, CLOSE)(games)

    async def main():
        coach, sides = Coach(run), [Side(seed_genome(), (MID,) * 5)] * 2
        drills = [Drill(sides, "maze", 1) for _ in range(3)]
        drills[1].dropped = True
        for d in drills:
            coach.add(d)
        await asyncio.gather(*coach.tasks)
        assert [d.guns is None for d in drills] == [True, True, False]
        assert calls == [{1}] * 7 and not coach.tasks  # 失敗した1回と、最後の練習の3回戦×両チーム

    asyncio.run(main())
    assert "わざと失敗" in capsys.readouterr().err


# ---------- 赤への指示 ----------


@pytest.fixture
def jev(monkeypatch):
    """Jev の代わり。scores に入れた段階を答える。"""
    box = {"scores": {}, "sent": [], "error": None}

    async def ask(text):
        box["sent"].append(text)
        if box["error"]:
            return {"error": box["error"]}
        return {"scores": {k + s: box["scores"].get(k + s, d) for k in orders.DIALS for s, d in (("", 2.0), ("_said", 1.0))}}

    monkeypatch.setattr(orders.Jev, "ask", ask, raising=False)
    return box


def test_apply():
    """0なら何も変えない。どんなに強くしても、進化で取れる範囲を超えず、元の遺伝子は書き換えない。"""
    g = seed_genome()
    assert orders.apply(g, NONE) == g
    before = list(g)
    for v in (-2, 2):
        out = orders.apply(g, [v] * 5)
        assert out != g == before and all(bounds(i)[0] <= x <= bounds(i)[1] for i, x in enumerate(out))
    assert set(orders.SHIFT) == set(orders.DIALS) and all(len(s) == GENES for s in orders.SHIFT.values())


def test_interpret(jev):
    """真ん中に近い答えと、直接は言っていないつまみは動かさない。断られた理由は、そのまま伝える。"""
    jev["scores"] = {"flank": 3.6, "push": 0.9, "hold": 2.3, "wide": 4.0, "wide_said": 0.3}
    assert asyncio.run(orders.interpret(" 横から\n回れ ")) == [0, 0, -1, 1.5, 0] and jev["sent"] == ["横から 回れ"]
    jev["scores"] = {}
    with pytest.raises(orders.Unread, match="読み取れません"):
        asyncio.run(orders.interpret("おはよう"))
    jev["error"] = "上限に達しました"
    with pytest.raises(orders.Unread, match="上限"):
        asyncio.run(orders.interpret("攻めろ"))


def test_midway():
    """指示を出した時刻までは完全に同じで、その先が変わる。元の赤にも青にも影響しない。"""

    async def run():
        red = Squad("a", "強襲", seed_genome())
        s = Series("maze", 3, [red, red], seed=5, ordering=True)
        await s.next()
        old = s.rec
        await s.order(10.03, "攻めろ", PUSH)
        new = s.rec
        same = [f for f in old["frames"] if f[0] <= 10.1 + 1e-6]
        assert new["frames"][: len(same)] == same and new["frames"] != old["frames"]
        assert new["id"] == old["id"] and new["orders"] == [(10.1, "攻めろ", PUSH)]
        assert [x for x in new["lines"] if x[0] <= 10.1] == [x for x in old["lines"] if x[0] <= 10.1]
        assert red.genes == seed_genome() == s.game.blue
        await s.order(15, "", NONE)  # 取り消しても、10〜15秒に起きたことは変わらない
        assert [f for f in s.rec["frames"] if f[0] <= 15] == [f for f in new["frames"] if f[0] <= 15]

    asyncio.run(run())


def test_api(jev):
    """試合中と、ラウンドの合間に指示を出す。指示は次のラウンドにも続く。見終えたラウンドは保存する。"""

    async def run():
        box = Box()
        api = Api(Store(box), Coach(likes(0, MID)))

        async def call(name, **body):
            return await api.handle("POST", name, body)

        assert not (await call("match", **START | {"map": "nowhere"}))[0] and not (await call("match", **START | {"red": "t9"}))[0]
        jev["scores"] = {"push": 4.0}
        good, rec = await call("match", **START, orders=True)
        assert good and rec["orders"] == [] and json.loads(box.chosen)["orders"] is True
        assert not (await call("next", id=rec["id"]))[0]  # 見終えるまで、次へは進めない
        good, v = await call("order", id=rec["id"], t=5, text="攻めろ")
        assert good and v["dials"] == PUSH and v["rec"]["orders"][0][0] == 5
        for bad in ({"id": "違う"}, {"text": ""}, {"text": None}):
            assert not (await call("order", **{"id": rec["id"], "t": 5, "text": "攻めろ"} | bad))[0], bad
        sent = len(jev["sent"])
        good, v = await call("order", id=rec["id"], t=8, reset=True)  # リセットは Jev に送らない
        assert good and v["dials"] == NONE and len(jev["sent"]) == sent and [o[0] for o in v["rec"]["orders"]] == [5, 8]
        good, v = await call("settle", id=rec["id"])
        assert good and sum(v["wins"]) <= 1 and list(box.recs) == [rec["id"]]
        assert (await call("settle", id=rec["id"]))[1] == v  # 2度目は数えない
        jev["scores"] = {"flank": 3.0}
        assert (await call("order", id=rec["id"], t=99, text="回り込め"))[0]
        good, after = await call("next", id=rec["id"])
        assert good and after["orders"] == [[0.0, "回り込め", [0, 0, 0, 1, 0]]]
        good, metas = await api.handle("GET", "replays")
        assert good and [m["id"] for m in metas] == [rec["id"]]
        assert (await api.handle("GET", f"replay/{rec['id']}"))[1]["id"] == rec["id"] and not (await api.handle("GET", "replay/none"))[0]
        await call("stop")
        assert all(d.dropped for d in api.series.drills) and not (await call("next", id=after["id"]))[0]
        # 指示なしの試合では、Jev には何も送らない
        sent = len(jev["sent"])
        _, rec = await call("match", **START)
        assert "orders" not in rec and not (await call("order", id=rec["id"], t=5, text="攻めろ"))[0] and len(jev["sent"]) == sent

    asyncio.run(run())


def test_save_failure(capsys):
    """保存できないブラウザでも、試合は続けられる。"""

    async def run():
        box = Box()

        async def full(*_):
            raise OSError("いっぱい")

        box.save = full
        api = Api(Store(box), Coach(likes(0, MID)))
        _, rec = await api.handle("POST", "match", START)
        assert (await api.handle("POST", "settle", {"id": rec["id"]}))[0]

    asyncio.run(run())
    assert "いっぱい" in capsys.readouterr().err
