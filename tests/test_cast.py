"""実況が、その場面で起きたことを正しく伝えているか。"""

import re

from conftest import play, seed_genome
from go_bullet.cast.caster import CRUNCH, HOPE, NEAR, Caster
from go_bullet.games import MAPS, Game
from go_bullet.teams import GUNS, NAMES


def test_swing():
    """一気に2人以上倒れて差がついたら、その時点の正しい人数で伝える。"""
    g, told = seed_genome(), 0
    for n, m in enumerate(MAPS):
        meta = {"seed": n, "duration": 90, "series": None, "teams": [{"label": "強襲", "names": names} for names in NAMES]}
        c = Caster(play(Game(g, g, m["id"], 300 + n, False, 90)), meta, m)
        for line in c.run():
            if not line.key.startswith("swing"):
                continue
            told += 1
            f = next(f for f in c.frames if f.t >= line.t)
            few, many = sorted(sum(p.hp > 0 for p in f.p[s : s + 5]) for s in (0, 5))
            assert many - few >= 2 and (few == 1) == (line.key == "swingLast")
            if score := re.search(r"(\d)対(\d)", line.text):
                assert (int(score[1]), int(score[2])) == (many, few)
            if down := re.search(r"(\d)人(ダウン|倒れた|落ち|倒した)", line.text):
                recent = {k.victim for k in c.kills if line.t - 7 < k.t <= line.t}
                assert 2 <= int(down[1]) <= len(recent)
    assert told >= 10


def test_limited():
    """復帰に限りがある試合では、味方が戻ることを当てにした話をせず、退場は本当に退場した選手だけに言う。"""
    g, out, wiped = seed_genome(), 0, 0
    for n, m in enumerate(MAPS * 2):
        meta = {"seed": n, "duration": 90, "respawns": 1, "series": None, "teams": [{"label": "強襲", "names": names} for names in NAMES]}
        r = play(Game(g, g, m["id"], 40 + n, False, 90, respawns=1))
        c = Caster(r, meta, m)
        lines = c.run()
        assert not [x for x in lines if x.key in ("wipe", "holdAlone", "swing") and HOPE.search(x.text)]
        assert all(x.key != "respawn" for x in lines)
        for x in (x for x in lines if x.key == "out"):
            out += 1
            assert sum(k.victim == x.who[0] and k.t <= x.t for k in c.kills) == 2
        won = r["result"][1] == "wipe" and r["result"][0] != "draw"
        assert won == any(x.key in ("winWipe", "winWipeClose") for x in lines) or any(x.key == "winFlawless" for x in lines)
        wiped += won
    assert out >= 10 and wiped >= 2


def test_no_revival():
    """復帰なしの試合では、復帰や「2度目」の話をせず、最初にそのルールを伝える。"""
    g, told = seed_genome(), 0
    for n, m in enumerate(MAPS):
        meta = {"seed": n, "duration": 60, "respawns": 0, "series": {"round": 1, "target": 2, "wins": [0, 0]}, "teams": [{"label": "強襲", "names": names} for names in NAMES]}
        lines = Caster(play(Game(g, g, m["id"], 40 + n, False, respawns=0)), meta, m).run()
        told += any(x.key == "noRevival" for x in lines)
        assert not [x.text for x in lines if x.key != "noRevival" and (HOPE.search(x.text) or "2度目" in x.text or "もう一度" in x.text or x.key.startswith(("respawn", "out")))]
    assert told == len(MAPS)


def standing(r):
    """立っている人数が変わるたびに、(始まり, 終わり, (赤, 青)) を並べる。"""
    out = []
    for f in r["frames"]:
        n = tuple(sum(p[3] > 0 for p in f[5][s : s + 5]) for s in (0, 5))
        if not out or out[-1][2] != n:
            out.append([f[0], f[0], n])
        out[-1][1] = f[0]
    return out


def test_few_left():
    """少人数戦では、いま立っている人数を正しく、遅れずに伝える。退場で残りが減ったら、残り人数も伝える。"""
    g, told, missed, outs = seed_genome(), 0, 0, 0
    for k in range(240):
        m, respawns = MAPS[k % len(MAPS)], 1 if k % 6 else None
        meta = {"seed": k, "duration": 90, "respawns": respawns, "series": {"round": 2, "target": 3, "wins": [0, 1]}, "teams": [{"label": "強襲", "names": n} for n in NAMES]}
        r = play(Game(g, g, m["id"], 900 + k, False, 90, respawns=respawns))
        c = Caster(r, meta, m)
        lines = c.run()
        for a, b, n in standing(r):
            few = sum(n) <= 6 and min(n) > 0
            said = [x for x in lines if a - 0.01 <= x.t <= b + 0.01 and x.key.startswith("few")]
            assert few or not said
            for x in said:
                numbers = {int(v) for v in re.findall(r"[0-9]", x.text)}
                assert numbers <= {*n, abs(n[0] - n[1]), 1} and (x.key == "fewDuel") == (n == (1, 1))
                if x.key == "fewOne":  # 1人だけ残った選手を呼ぶ
                    s = n.index(1)
                    assert [i // 5 for i in x.who] == [s] and next(f for f in r["frames"] if f[0] >= x.t - 0.01)[5][x.who[0]][3] > 0
            if few and b - a > 3:
                heard = any(a - 0.01 <= x.t <= b and x.key.startswith(("few", "swing")) for x in lines)
                urgent = any(a - 2 < x.t < b and x.key in ("clutchStop", "control18") for x in lines)  # 勝敗に直結する実況は、人数より先に話してよい
                told, missed = told + heard, missed + (not heard and not urgent)
        for x in (x for x in lines if x.key == "outFew"):
            outs += 1
            assert respawns == 1
            f = next(f for f in r["frames"] if f[0] >= x.t - 0.01)
            left = [sum(p[6] >= 0 for p in f[5][s : s + 5]) for s in (0, 5)]
            assert {int(v) for v in re.findall(r"[0-9]", x.text)} <= set(left)
    assert told > 15 and missed <= told * 0.1 and outs > 10


def test_team_is_not_said_twice():
    """「赤は赤のケビンに…」のように、チーム名を言った後で、同じチームの選手をまたチーム名付きで呼ばない。"""
    g, texts, short = seed_genome(), [], 0
    for k in range(60):
        swaps = [[(k % 5, 0)], [((k + 2) % 5, 2)]]
        guns = [(0, 2, 1, 1, 1), (1, 1, 1, 2, 1)]
        first = k % 2
        teams = [{"label": "強襲", "names": NAMES[s], "guns": guns[s], **({} if first else {"swaps": swaps[s]})} for s in (0, 1)]
        meta = {"seed": k, "duration": 90, "respawns": 1 if k % 3 == 0 else None, "series": {"round": 1 if first else 2, "target": 3, "wins": [0, 0]}, "teams": teams}
        m = MAPS[k % len(MAPS)]
        for x in Caster(play(Game(g, g, m["id"], k, False, 90, respawns=meta["respawns"])), meta, m).run():
            texts.append(x.text)
            called = [i for i, n in enumerate(NAMES[0] + NAMES[1]) if n in x.text]
            assert set(called) == set(x.who)  # 名前だけで呼んだ選手も、画面で強調される
            short += any(f"の{(NAMES[0] + NAMES[1])[i]}" not in x.text for i in called)
    for s, color in enumerate("赤青"):
        full = "|".join(f"{color}の{n}" for n in NAMES[s])
        assert not [x for x in texts if re.search(f"{color}(?!の(?:{'|'.join(NAMES[s])})).*(?:{full})", x)]
    assert short > 10


def test_rearm_tells_everyone():
    """銃を替えた人は、中距離に替えた人も含めて、全員の名前と銃を伝える。"""
    g, m = seed_genome(), MAPS[0]
    cases = [[(4, 1)], [(2, 0), (4, 1)], [(0, 1), (1, 1), (3, 2)], [(0, 1), (1, 1), (2, 0), (3, 2), (4, 2)]]
    for k, swaps in enumerate(cases * 4):
        teams = [{"label": "強襲", "names": NAMES[0], "swaps": swaps}, {"label": "挟撃", "names": NAMES[1], "swaps": cases[k // 4]}]
        meta = {"seed": k, "duration": 90, "series": {"round": 2, "target": 3, "wins": [1, 0]}, "teams": teams}
        lines = [x for x in Caster(play(Game(g, g, m["id"], k, False, 90)), meta, m).run() if x.key.startswith("rearm")]
        assert len(lines) == 2
        for x in lines:
            s = x.who[0] // 5
            want = teams[s]["swaps"]
            assert x.who == [s * 5 + i for i, _ in want]
            told = {}
            for names, gun in re.findall(r"((?:[ァ-ヴー]+と)*[ァ-ヴー]+)[がは]([近中遠]距離)", x.text):
                told |= dict.fromkeys(names.split("と"), gun)
            assert told == {NAMES[s][i]: GUNS[gun] for i, gun in want}
            assert x.end < 24


def test_first_arms_are_told():
    """最初のラウンドで、中距離以外の銃を持つ選手は全員伝える。"""
    g, m = seed_genome(), MAPS[0]
    for k, guns in enumerate([(0, 2, 1, 1, 1), (0, 2, 2, 1, 0), (2, 2, 2, 2, 2)]):
        teams = [{"label": "籠城", "names": NAMES[0], "guns": guns}, {"label": "挟撃", "names": NAMES[1], "guns": (1,) * 5}]
        meta = {"seed": k, "duration": 90, "series": {"round": 1, "target": 3, "wins": [0, 0]}, "teams": teams}
        lines = [x for x in Caster(play(Game(g, g, m["id"], k, False, 90, guns=guns + (1,) * 5)), meta, m).run() if x.key.startswith("armed")]
        told = {i for x in lines for i in x.who}
        odd = {i for i, n in enumerate(guns) if n != 1}
        assert told == odd if len(odd) > 2 else told <= odd and told


def test_goal():
    """復帰なしの試合は10秒の支配で勝つので、実況もその秒数で話す。折り返しの話はしない。"""
    g, said = seed_genome(), {}
    for k in range(120):
        m = MAPS[k % len(MAPS)]
        meta = {"seed": k, "duration": 60, "respawns": 0, "series": {"round": 1, "target": 2, "wins": [0, 0]}, "teams": [{"label": "強襲", "names": n} for n in NAMES]}
        r = play(Game(g, g, m["id"], 500 + k, False, respawns=0))
        # 支配で勝つ試合は少ないので、実況の乱数だけを変えて何度も話させる
        for seed in range(k, k + 8000, 1000) if r["result"][1] == "control" else [k]:
            for x in Caster(r, meta | {"seed": seed}, m).run():
                said.setdefault(x.key, []).append(x.text)
                if x.key in ("control15", "control18"):
                    f = next(f for f in r["frames"] if f[0] >= x.t - 0.01)
                    assert 5 - 1e-6 <= max(f[2]) if x.key == "control15" else 8 - 1e-6 <= max(f[2])
    assert "control10" not in said and len(said["control15"]) > 20 and len(said["winControl"]) >= 5
    assert {n for x in said["winControl"] + said["control15"] for n in re.findall("[0-9]+", x)} <= {"5", "10"}
    assert any("10秒" in x for x in said["winControl"]) and any("5秒到達" in x for x in said["control15"])


def test_close_finish():
    """終盤の接戦は、上回っている側と残り秒数を正しく伝え、僅差の決着ではその差に触れる。大差なら言わない。"""
    g, live, near = seed_genome(), {}, {}
    for k in range(200):
        m, respawns = MAPS[k % len(MAPS)], 1 if k % 4 == 0 else None
        meta = {"seed": k, "duration": 60, "respawns": respawns, "series": {"round": 2, "target": 3, "wins": [1, 0]}, "teams": [{"label": "強襲", "names": n} for n in NAMES]}
        r = play(Game(g, g, m["id"], 2000 + k, False, 60, respawns=respawns))
        lines = Caster(r, meta, m).run()
        for x in (x for x in lines if x.key in CRUNCH):
            f = next(f for f in r["frames"] if f[0] >= x.t - 0.01)
            (red, blue), zone = f[2], f[3]
            live[x.key] = live.get(x.key, 0) + 1
            assert red != blue and (x.key == "overtake" or abs(red - blue) <= NEAR)
            if n := re.search(r"(?:残り|あと|ラスト)(\d+)秒", x.text):
                assert 0 <= int(n[1]) - (60 - f[0]) < 1.01
            if up := re.search(r"([赤青])(?:が上回|が前に|が逆転|が抜い|がリード|の勝ち|が逃げ切るか)", x.text):
                assert up[1] == ("赤" if red > blue else "青")
            if x.key in ("chase", "needPoint"):
                assert (zone == (1 if red > blue else 0)) == (x.key == "chase")
        end = next(x for x in lines if x.key.startswith(("win", "draw")))
        who, how = r["result"]
        if who == "draw" or how == "wipe" or end.key == "winFlawless":
            continue
        shown = [round(c, 1) for c in r["control"]]
        gap = round(abs(shown[0] - shown[1]), 1)
        assert end.key.endswith(("Close", "Hair")) == (gap <= NEAR)
        if d := re.search(r"(\d+\.\d)秒", end.text):
            assert float(d[1]) == gap
        near[end.key] = near.get(end.key, 0) + 1
    assert set(live) == set(CRUNCH) and {"winTimeClose", "winTime", "winControl", "winControlClose"} <= set(near)
