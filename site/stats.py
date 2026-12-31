"""ラウンドの後に出す統計。試合の記録(コマと撃破)から数えるので、昔のリプレイでも見られる。"""

import math
from itertools import pairwise

import pyxel
from show import SIDES, ease
from ui import BIG, DARK, SMALL, TEAM, C, Ui, W

MX = W // 2
PLAYER = ("kills", "downs", "heads", "melee", "shots", "hits", "point", "run")  # 選手ごとに数えるもの
SIDE = ("control", "land", "takes", "damage")  # チームごとに数えるもの


def count(rec: dict, center: list[float], radius: float) -> dict:
    """1ラウンドの統計。あとで足し合わせられるよう、割合ではなく元の数を持つ。

    point は拠点の中にいた秒数、run は走った距離(m)、land は陣地の広さ(割合)×秒数、takes は拠点の持ち主になった回数。
    """
    who = [dict.fromkeys(PLAYER, 0) for _ in range(10)]
    team = [dict.fromkeys(SIDE, 0) for _ in range(2)]
    frames = rec["frames"]
    for a, b in pairwise(frames):
        dt = b[0] - a[0]
        for s in (0, 1):
            team[s]["land"] += b[1][s] * dt
        for by, *_, hit in b[4]:
            who[by]["shots"] += 1
            who[by]["hits"] += hit >= 0
        for i, (p, q) in enumerate(zip(a[5], b[5], strict=True)):
            if p[3] <= 0:
                continue  # 倒れている間と、復帰した瞬間の移動は数えない
            team[1 - i // 5]["damage"] += max(0, p[3] - q[3])
            if q[3] > 0:
                who[i]["run"] += math.dist(p[:2], q[:2])
                who[i]["point"] += dt * (math.dist(q[:2], center) <= radius)
    for _, by, victim, head in rec["kills"]:
        who[by]["kills"] += 1
        who[by]["heads"] += head
        who[victim]["downs"] += 1
    for _, by, _ in rec.get("strikes", []):
        who[by]["melee"] += 1
    holder = -1
    for _, z in rec["zones"]:
        if z in (0, 1) and z != holder:
            holder = z
            team[z]["takes"] += 1
    for s in (0, 1):
        team[s]["control"] = frames[-1][2][s]
    return {"who": who, "team": team, "time": frames[-1][0], "order": [k[1] for k in rec["kills"]]}


def total(rounds: list[dict]) -> dict:
    """何ラウンドかの合計。"""
    return {
        "who": [{k: sum(r["who"][i][k] for r in rounds) for k in PLAYER} for i in range(10)],
        "team": [{k: sum(r["team"][s][k] for r in rounds) for k in SIDE} for s in (0, 1)],
        "time": sum(r["time"] for r in rounds),
        "order": [i for r in rounds for i in r["order"]],
    }


def mvp(s: dict) -> int | None:
    """一番多く倒した選手。同数なら先に倒した方で、2人以上倒していなければ該当なし。実況(cast/caster.py の finish)と同じ決め方。"""
    order = s["order"]
    best = max(dict.fromkeys(order), key=order.count, default=None)
    return best if best is not None and order.count(best) >= 2 else None


REMARKS = {  # 統計を見ながらの一言。上にあるものほど優先する。{X}{Y}=赤か青、{A}=選手、{n}=数
    "upset": ("倒した数は{Y}が上！それでも勝ったのは{X}！", "倒した人数では{Y}！でも勝ったのは{X}！"),
    "melee": ("{A}が武器で殴って{n}人撃破！思い切りがいい！", "殴って{n}人撃破！{A}、恐れを知らない！"),
    "close": ("支配時間はほとんど差がない！", "拠点の取り合いは、ほぼ互角だった！"),
    "ace": ("負けはしたが、{A}は{n}人倒している！", "敗れた中でも光ったのは{A}！{n}人撃破！"),
    "heads": ("{A}、ヘッドショットで{n}人撃破！", "{A}の狙いが鋭い！ヘッドショットで{n}人！"),
    "hold": ("拠点はほとんど{X}のものだった！", "拠点をほとんど{X}が支配した！"),
    "point": ("{A}、拠点に{n}秒も踏みとどまった！", "拠点で体を張ったのは{A}！{n}秒も居座った！"),
    "aim": ("命中率で差がついた！当てているのは{X}！", "弾をよく当てたのは{X}！命中率で上回った！"),
    "trade": ("拠点の持ち主が何度も入れ替わった！", "拠点の奪い合いが激しかった！"),
    "level": ("倒した数は{n}対{n}！まったくの互角！", "{n}対{n}！倒した数では差がつかない！"),
    "run": ("誰よりも走ったのは{A}！", "一番長く走ったのは{A}！よく動いた！"),
}


def facts(s: dict, winner: int | None) -> dict[str, dict]:
    """統計に当てはまる一言の種類と、文に入れる言葉。winner は勝った側で、引き分けなら None。"""
    who, found = s["who"], {}

    def top(key: str, among=range(10)) -> tuple[int, float]:
        i = max(among, key=lambda k: who[k][key])
        return i, who[i][key]

    def add(key: str) -> list[float]:
        return [sum(p[key] for p in who[t * 5 : t * 5 + 5]) for t in (0, 1)]

    kills, shots, hits = add("kills"), add("shots"), add("hits")
    control = [t["control"] for t in s["team"]]
    if winner is not None:
        lose = 1 - winner
        if kills[lose] > kills[winner]:
            found["upset"] = {"X": SIDES[winner], "Y": SIDES[lose]}
        i, n = top("kills", range(lose * 5, lose * 5 + 5))
        if n >= 2 and i != mvp(s):  # MVPは、決着の実況がもう伝えている
            found["ace"] = {"who": i, "n": n}
    for key, least in (("melee", 1), ("heads", 2), ("point", 8)):
        i, n = top(key)
        if least <= n < 99:  # 読み仮名は99まで
            found[key] = {"who": i, "n": f"{n:.0f}"}
    if min(control) > 0 and abs(control[0] - control[1]) <= 2:
        found["close"] = {}
    if sum(control) >= 5 and max(control) >= 0.8 * sum(control):
        found["hold"] = {"X": SIDES[control.index(max(control))]}
    if min(shots) >= 20:
        rate = [h / n for h, n in zip(hits, shots, strict=True)]
        if abs(rate[0] - rate[1]) >= 0.1:
            found["aim"] = {"X": SIDES[rate.index(max(rate))]}
    if sum(t["takes"] for t in s["team"]) >= 5 * max(1, s["time"] / 60):
        found["trade"] = {}
    if kills[0] == kills[1] >= 3:
        found["level"] = {"n": kills[0]}
    return found | {"run": {"who": top("run")[0]}}


def remark(s: dict, names: list[str], winner: int | None, used: list[str], whole: bool) -> str:
    """統計を見ながらの一言。使った種類は used に足し、同じ試合ではなるべく別の話をする。"""
    found = facts(s, winner)
    key = next((k for k in REMARKS if k in found and k not in used), None) or min((k for k in REMARKS if k in found), key=used.count)
    slots = found[key]
    if "who" in slots:
        slots = slots | {"A": f"{SIDES[slots['who'] // 5]}の{names[slots['who']]}"}
    text = REMARKS[key][(len(used) + len(s["order"])) % len(REMARKS[key])].format(**slots)
    used.append(key)
    return ("この試合、" if whole else "") + text


def rows(s: dict) -> list[tuple[str, list[float], list[str]]]:
    """見出し、棒の長さに使う [赤, 青] の値、表示する文字。"""

    def add(key: str) -> list[float]:
        return [sum(p[key] for p in s["who"][t * 5 : t * 5 + 5]) for t in (0, 1)]

    def whole(v: list[float], unit: str = "") -> list[str]:
        return [f"{round(x)}{unit}" for x in v]

    control, land, takes, damage = ([t[k] for t in s["team"]] for k in SIDE)
    held = sum(control)
    share = [x / held * 100 if held else 0 for x in control]
    red = round(share[0])  # 足して必ず100%になるようにする
    shots, hits = add("shots"), add("hits")
    rate = [h / n * 100 if n else 0 for h, n in zip(hits, shots, strict=True)]
    wide = [x / s["time"] * 100 if s["time"] else 0 for x in land]
    kills, heads, melee, run = (add(k) for k in ("kills", "heads", "melee", "run"))
    return [
        ("支配率", share, [f"{red}%", f"{100 - red}%"] if held else ["0%", "0%"]),
        ("陣地の広さ", wide, whole(wide, "%")),
        ("拠点を奪った回数", takes, whole(takes)),
        ("撃破", kills, whole(kills)),
        ("ヘッドショット", heads, whole(heads)),
        ("殴って撃破", melee, whole(melee)),
        ("発射数", shots, whole(shots)),
        ("命中率", rate, whole(rate, "%")),
        ("与えたダメージ", damage, whole(damage)),
        ("走った距離", run, whole(run, "m")),
    ]


def board(ui: Ui, s: dict, names: list[str], title: str, wins: list[int], detail: str, t: float, x: int, w: int) -> None:
    """サッカー中継のハーフタイム風に、赤を左、青を右に並べて比べる。t は出てからの秒数で、棒が順に伸びる。"""
    ui.window(x, 3, w, 295, "edge")
    ui.text(MX, 9, title, "dim", SMALL, 0.5)
    ui.text(MX, 20, f"{wins[0]} - {wins[1]}", "white", BIG, 0.5)
    for k in (0, 1):
        ui.text(MX + (k * 2 - 1) * 70, 20, SIDES[k], TEAM[k], BIG, 0.5)
    ui.text(MX, 47, detail, "gold", SMALL, 0.5)
    for n, (label, value, words) in enumerate(rows(s)):
        y, grow = 62 + n * 13, ease((t - n * 0.06) / 0.5)
        ui.text(MX, y, label, "text", SMALL, 0.5)
        both = sum(value)
        for k in (0, 1):
            way, ahead = k * 2 - 1, value[k] > value[1 - k] and words[0] != words[1]
            far = round(112 * (value[k] / both if both else 0) * grow)
            left = MX + 48 if k else MX - 48 - 112
            pyxel.rect(left, y + 2, 112, 6, C["panel"])
            pyxel.rect(left if k else MX - 48 - far, y + 2, far, 6, C[TEAM[k] if ahead else DARK[k]])
            ui.text(MX + way * 168, y, words[k], "white" if ahead else "dim", align=1 - k)
    best = mvp(s)
    for k in (0, 1):
        left = x + 10 + k * (w // 2)
        for at, word in ((88, "撃破"), (124, "ダウン"), (160, "命中"), (204, "拠点")):
            ui.text(left + at, 196, word, "dim", align=1)
        ui.text(left, 196, ("★=通算MVP" if "全体" in title else "★=MVP") if best is not None and best // 5 == k else "選手", "dim")
        pyxel.line(left, 207, left + 206, 207, C[DARK[k]])
        for n in range(5):
            i, y = k * 5 + n, 209 + n * 12
            p, color = s["who"][i], "gold" if i == best else "text"
            ui.text(left, y, ("★" if i == best else "") + names[i], "gold" if i == best else TEAM[k])
            hit = f"{p['hits'] / p['shots'] * 100:.0f}%" if p["shots"] else "-"
            for at, word in ((88, str(p["kills"])), (124, str(p["downs"])), (160, hit), (204, f"{p['point']:.0f}秒")):
                ui.text(left + at, y, word, color, align=1)
