"""試合の記録を先頭から順に読み、場面を見つけて定型文を選ぶ。

記録だけから決めるので、同じ試合には必ず同じ実況が付く。先の展開を知って話すことはない。
"""

import math
import re
from typing import NamedTuple

from ..games import control_to_win
from ..rng import Rng
from ..teams import CLOSE, GUNS, LONG, MID, ROLES
from .lines import SCENES

PUSH, FLANK, RETREAT, RELOAD = 0, 2, 3, 4
COLOR = ["赤", "青"]
BURST = 4  # この秒数のあいだに2人以上倒れたら「一気に」とみなす。復帰は5秒後なので、それより短くする
STANDING = 6  # 立っているのが両チーム合わせて何人以下なら、少人数戦とみなすか
FEW = 3  # 復帰に限りがある試合で、残りが何人以下になったら残り人数を伝えるか
HOPE = re.compile("復帰|援軍|時間を稼")  # 味方が戻ってくることを当てにした文。復帰に限りがある試合では言わない
SEEN, HEARD, SHOT = 0, 1, 2  # 敵の居場所を知ったきっかけ
NEAR = 3  # 支配時間の差がこの秒数以内なら、僅差とみなす
LATE = 15  # 残りがこの秒数を切ってからの逆転は、特別に伝える
CRUNCH = ("time10Close", "last5", "overtake", "chase", "needPoint")  # 時間切れ間際の接戦の話題。{T}は支配時間で上回っている側、{U}は追う側
RECENT = 8  # これより前に確かめたきりの敵は、もう居場所を知られていないとみなす


class P(NamedTuple):
    """選手1人の1コマ分。"""

    x: float
    y: float
    dir: float
    hp: int
    action: int
    reload: float
    back: float
    visible: list[int]
    known: list[tuple[int, float, int]]  # (番号, 確かめてからの秒数, きっかけ)


class Frame(NamedTuple):
    t: float
    land: list[float]
    control: list[float]
    zone: int  # -1=無人 0=赤 1=青 2=争奪中
    shots: list[tuple]
    p: list[P]


class Kill(NamedTuple):
    t: float
    killer: int
    victim: int
    close: bool  # 武器で殴った
    head: bool


class Hit(NamedTuple):
    t: float
    by: int
    to: int
    x: float
    y: float


class Line(NamedTuple):
    t: float
    end: float
    text: str
    key: str
    who: list[int]  # 文に名前が出てくる選手の番号


class Topic(NamedTuple):
    key: str
    slots: dict[str, str]
    at: float
    life: float


def speak_sec(text: str) -> float:
    """口に出したときのおよその長さ(秒)。漢字と数字は2拍、小さい字や伸ばし棒は半拍と数え、1秒に13拍の早口で読む。"""
    return 0.15 + sum(2 if re.match("[一-龥0-9]", c) else 0.5 if c in "ーっッゃゅょャュョ" else 1 for c in text) / 13


def side(i: int) -> int:
    return i // 5


def dist(a, b) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)


def angle(a, b) -> float:
    return math.atan2(b.y - a.y, b.x - a.x)


def turn(a: float, b: float) -> float:
    """2つの向きの差の大きさ(0〜π)。"""
    d = abs(b - a) % (2 * math.pi)
    return min(d, 2 * math.pi - d)


def crossed(hits: list[Hit], at: P) -> bool:
    """別々の角度(約35度以上)から撃たれているか。"""
    return any(a.by != b.by and turn(angle(at, a), angle(at, b)) > 0.6 for a in hits for b in hits)


def arms(names: list[str], guns: list[tuple[int, int]]) -> str:
    """(背番号, 銃) の並びを、銃ごとにまとめた言い方。例: 「アダムとニックが近距離、クレアが遠距離」。"""
    return "、".join(f"{'と'.join(names[i] for i, k in guns if k == g)}が{GUNS[g]}" for g in dict.fromkeys(g for _, g in guns))


class Caster:
    def __init__(self, record: dict, meta: dict, field: dict):
        """record は Rust の記録、meta は試合の情報(teams, duration, series, seed)、field はマップ。"""
        self.meta, self.field, self.lines = meta, field, []
        self.frames = [Frame(*f[:5], [P(*p) for p in f[5]]) for f in record["frames"]]
        self.events, self.bolds, self.result = record["events"], record["bold"], record["result"]
        self.guns = [g for t in meta["teams"] for g in t.get("guns", (MID,) * 5)]
        self.limited, self.once = meta.get("respawns") is not None, meta.get("respawns") == 0  # 復帰に限りがあるか、まったくできないか
        self.goal = control_to_win(meta.get("respawns"))
        self.rng = Rng(meta["seed"] ^ 0xCA57)
        self.bags: dict[str, list[str]] = {}
        self.last: dict[str, float] = {}
        self.topics: list[Topic] = []
        self.kills: list[Kill] = []
        self.hits: list[Hit] = []
        self.shots: list[float] = []
        self.bold = [0.0] * 10
        self.count = self.standing = (5, 5)  # 立っている人数 (赤, 青)。今の人数と、伝え終えた(か、控えに入れた)人数
        self.holder = self.ahead = -1  # 最後に拠点を取った側と、支配時間で上回っている側
        self.low: set[int] = set()
        self.lurking: dict[int, float] = {}
        self.died: dict[int, float] = {}
        names = [n for t in meta["teams"] for n in t["names"] or [""] * 5]
        self.names = [f"{COLOR[side(i)]}の{n or 'RB'[side(i)] + str(i % 5 + 1)}" for i, n in enumerate(names)]
        self.roles = [ROLES[i % 5] if n else "なし" for i, n in enumerate(names)]  # 名前のない仮AIには、役割もない

    def run(self) -> list[Line]:
        self.opening()
        event = bold = 0
        prev = self.frames[0]
        for f in self.frames:
            fresh = []
            while event < len(self.events) and self.events[event][1] <= f.t + 1e-6:
                fresh.append(self.events[event])
                event += 1
            while bold < len(self.bolds) and self.bolds[bold][0] <= f.t:
                self.bold[self.bolds[bold][1]] = self.bolds[bold][2]
                bold += 1
            self.watch(f, prev, fresh)
            self.speak(f.t)
            prev = f
        self.finish()
        return self.lines

    # ---------- 何を話すか ----------
    def add(self, key: str, at: float, life: float = 1.5, **slots: str) -> None:
        cool = SCENES[key].cool
        if at - self.last.get(key, -999) < cool or (cool > 0 and any(q.key == key for q in self.topics)):
            return
        self.topics.append(Topic(key, slots, at, life))

    def pick(self, key: str, slots: dict[str, str]) -> str:
        """同じ場面では、全部の文を使い切るまで同じ文を選ばない。"""
        bag = self.bags.get(key)
        if not bag:
            hopeless = self.limited and key in ("wipe", "holdAlone", "swing")
            bag = self.bags[key] = [x for x in SCENES[key].lines if not (hopeless and HOPE.search(x))]
        # 2つ引いて短い方を使う。展開が速いので、長い文は控えめに
        i, j = self.rng.below(len(bag)), self.rng.below(len(bag))
        line = bag.pop(j if len(bag[j]) < len(bag[i]) else i)
        return re.sub(r"\{(\w+)\}", lambda m: slots.get(m[1], ""), line)

    def say(self, t: float, key: str, **slots: str) -> None:
        who = slots.get("A", "")
        text = self.pick(key, slots | {"a": who.split("の")[-1]})
        # 装備の一覧と {a} は「赤は、アダムが…」と名前だけで呼ぶので、チーム名の付いた呼び名を除いた残りから探す
        rest = re.sub("|".join(self.names), "", text)
        bare = [n == who or (key in ("armedMany", "rearmMany") and n[0] == slots["T"]) for n in self.names]
        called = [i for i, n in enumerate(self.names) if n in text or (bare[i] and n.split("の")[1] in rest)]
        self.lines.append(Line(t, t + speak_sec(text), text, key, called))
        self.last[key] = t

    def speak(self, t: float) -> None:
        """話し手は1人。手が空いたら一番大事な話題を話す。話の途中でも、ずっと大事なことが起きたら割り込む。"""
        self.topics = [q for q in self.topics if t - q.at <= q.life]
        if not self.topics:
            return
        top = max(self.topics, key=lambda q: SCENES[q.key].pri - (0 if q.key.startswith("rearm") else (t - q.at) * 4))  # 持ち替えは、待たせても後回しにしない
        pri, now = SCENES[top.key].pri, self.lines[-1] if self.lines else None
        if now and t < now.end:
            # 割り込むのは、撃破や決着間際の知らせが、しばらく続く軽い話を待てないときだけ
            if not (pri >= 76 and SCENES[now.key].pri < 60 and t - now.t > 0.7 and now.end - t > 0.7):
                return
        elif now and t - now.end < (0.15 if pri >= 60 else 0.5 if pri >= 45 else 1):
            return  # 息継ぎ。軽い話ほど間を空ける
        self.topics.remove(top)
        key = top.key
        if key.startswith("swing"):  # 倒れた人数をまとめて伝えるので、控えている1人ずつの撃破の話はもう要らない
            self.topics = [q for q in self.topics if not (q.slots.get("U") == top.slots["U"] and q.key.startswith("kill"))]
        # 倒した話がまだ控えているなら、短い文で次へ急ぐ
        if key.startswith("kill") and (t - top.at > 0.6 or any(SCENES[q.key].pri >= 76 for q in self.topics)):
            key = "killHeadQuick" if key == "killHead" else "killQuick"
        if now and t < now.end:
            self.lines[-1] = now._replace(end=t)
        self.say(t, key, **top.slots)
        if key.startswith("swing") and "対" in self.lines[-1].text:
            self.standing = self.count

    # ---------- 場面を見つける ----------
    def opening(self) -> None:
        q, teams = self.meta["series"], self.meta["teams"]
        if q and q["round"] > 1:
            self.add("roundStart", 0, 1, n=str(q["round"]))
        else:
            self.add("start", 0, 1, map=self.field["name"])
        point = [s for s in (0, 1) if q and q["target"] > 1 and q["wins"][s] == q["target"] - 1]
        if len(point) == 2:
            self.add("bothPoint", 0, 5)
        elif point:
            self.add("matchPoint", 0, 5, T=COLOR[point[0]], U=COLOR[1 - point[0]])
        if not q or q["round"] == 1:
            self.add("matchup", 0, 4, T=teams[0]["label"], U=teams[1]["label"])
        for s, team in enumerate(teams):
            both = {"T": COLOR[s], "U": COLOR[1 - s]}
            if swaps := team.get("swaps"):
                i, g = swaps[0]
                slots = both | {"A": self.names[s * 5 + i], "G": GUNS[g], "n": str(len(swaps)), "L": arms(team["names"], swaps)}
                self.topics.append(Topic("rearm" if len(swaps) == 1 else "rearmMany", slots, 0, 20))  # 開始直後の撃ち合いが続いても、合間に必ず伝える
            elif (not q or q["round"] == 1) and (odd := [i for i in range(5) if self.guns[s * 5 + i] != MID]):
                if len(odd) > 2:
                    self.topics.append(Topic("armedMany", both | {"L": arms(team["names"], [(i, self.guns[s * 5 + i]) for i in odd])}, 0, 12))
                for i in odd if len(odd) <= 2 else []:
                    self.topics.append(Topic("armed", both | {"A": self.names[s * 5 + i], "G": GUNS[self.guns[s * 5 + i]]}, 0, 9))
        if self.once and (not q or q["round"] == 1):
            self.add("noRevival", 0, 9)
        self.add("rushOut", 0, 6)

    def on_point(self, p: P) -> bool:
        cx, cy = self.field["center"]
        return math.hypot(p.x - cx, p.y - cy) <= self.field["radius"]

    def watch(self, f: Frame, prev: Frame, events: list[tuple]) -> None:
        t, name = f.t, self.names
        alive = [[i for i in range(s * 5, s * 5 + 5) if f.p[i].hp > 0] for s in (0, 1)]
        for by, _, _, _, _, to in f.shots:
            if not self.shots:
                self.add("firstShot", t, A=name[by])
            self.shots.append(t)
            if to >= 0:
                self.hits.append(Hit(t, by, to, prev.p[by].x, prev.p[by].y))
        self.hits = [h for h in self.hits if t - h.t < 2]

        kills = [Kill(*e[1:]) for e in events if e[0] == "kill"]
        for e in events:
            if e[0] == "zone":
                self.zone(e[1], e[2], f, prev)
        if kills:
            self.on_kills(kills, f, prev, alive)
        self.swing(t, alive, bool(kills))
        self.few(t, alive)

        spotter = next((i for i, p in enumerate(f.p) if p.visible), None)
        if spotter is not None and "contact" not in self.last and not self.shots:
            self.add("contact", t, A=name[spotter])
        if sum(t - s < 2 for s in self.shots[-80:]) >= 34:
            self.add("heavy", t, 0.6)
        if t > 8 and t - max(self.shots[-1] if self.shots else 0, self.kills[-1].t if self.kills else 0) > 5:
            self.add("quiet", t, 0.6)
        self.under_fire(f, prev)
        for i in range(10):
            self.one(i, f, prev, alive[1 - side(i)])
        self.teams(f, prev, alive)

        left, before = self.meta["duration"] - t, self.meta["duration"] - prev.t
        if left <= 30 < min(before, self.meta["duration"]):
            self.add("time30", t)
        if left <= 10 < before:
            close = "time10Close" in SCENES and 0 < abs(f.control[0] - f.control[1]) <= NEAR
            self.add("time10Close" if close else "time10", t, 2 if close else 1)
        self.crunch(f, prev, left, before)
        # 何も起きていない時のつなぎ
        if t > 3 and t > (self.lines[-1].end if self.lines else 0) + 1.2 and not self.topics:
            everyone = alive[0] + alive[1]
            who = everyone[self.rng.below(len(everyone))] if everyone else -1
            idle = f"idle{self.roles[who]}" if everyone else ""
            if idle in SCENES and self.rng() < 0.4:
                self.add(idle, t, 0.5, A=name[who])
            else:
                self.add("filler", t, 0.5)

    def crunch(self, f: Frame, prev: Frame, left: float, before: float) -> None:
        """終盤の接戦。逆転、追い上げ、残り5秒。すぐ変わるので、話すまでの間も、上回っている側と残り秒数を直し続ける。"""
        if "last5" not in SCENES:
            return
        t, (red, blue) = f.t, f.control
        if min(f.control) >= self.goal - 5 > min(prev.control):
            self.add("raceBoth", t, 2.5)
        gap = abs(red - blue)
        if gap == 0:  # 並んだ瞬間は、どちらが上とも言えない
            self.topics = [q for q in self.topics if q.key not in CRUNCH]
            return
        lead = 0 if red > blue else 1
        turned, self.ahead = self.ahead == 1 - lead, lead
        chasing = f.zone == 1 - lead  # 追う側だけが拠点にいて、差が縮まっている
        if turned and left <= LATE:
            self.add("overtake", t, 2.5)
        tight = gap <= NEAR and gap < left  # 僅差で、まだ逆転が間に合う
        if tight:
            if left <= 5 < before:
                self.add("last5", t, 2)
            if left <= 9:
                self.add("chase" if chasing else "needPoint", t, 1.5)
        stale = {"needPoint" if chasing else "chase"} | (set() if tight else {"chase", "needPoint", "last5", "time10Close"})
        now = {"T": COLOR[lead], "U": COLOR[1 - lead], "n": str(math.ceil(left)), "m": str(math.ceil(gap))}
        self.topics = [q._replace(slots=now) if q.key in CRUNCH else q for q in self.topics if q.key not in stale]

    def under_fire(self, f: Frame, prev: Frame) -> None:
        """撃たれ方: 別の角度からの2人、同じ敵への集中、互いの撃ち合い。"""
        t, name = f.t, self.names
        for to in dict.fromkeys(h.to for h in self.hits if t - h.t < 0.15):
            if f.p[to].hp <= 0:
                continue
            by = [h for h in self.hits if h.to == to and t - h.t < 1]
            who, team = by[-1].by, COLOR[1 - side(to)]
            if crossed(by, prev.p[to]):
                self.add("crossfire", t, 0.8, B=name[to], T=team)
            elif len({h.by for h in by}) >= 2:
                self.add("focus", t, 0.8, B=name[to], T=team)
            elif any(h.by == to and h.to == who and t - h.t < 1 for h in self.hits):
                self.add("duel", t, 0.6, A=name[who], B=name[to])
            if f.p[to].hp <= 20 and to not in self.low:
                self.low.add(to)
                self.add("lowHp", t, 0.7, A=name[to], n=str(f.p[to].hp))

    def one(self, i: int, f: Frame, prev: Frame, foes: list[int]) -> None:
        """1人ずつの動き。"""
        t, p, q, A = f.t, f.p[i], prev.p[i], self.names[i]
        if p.hp <= 0:
            return
        if q.hp <= 0:
            self.low.discard(i)
            self.add("respawnLast" if self.limited else "respawn", t, 0.8, A=A, T=COLOR[side(i)])
            return
        if p.reload > 0 >= q.reload:
            self.add("reloadDanger" if p.visible else "reloadSafe" if p.action == RELOAD else "reloadWalk", t, 0.7, A=A)
        if p.action != q.action and p.action == FLANK:
            self.add("flankGo", t, 1, A=A)
        if p.action != q.action and p.action == RETREAT:
            self.add("retreat", t, 0.8, A=A)

        def just(known: list, how: int) -> set[int]:
            return {k[0] for k in known if k[2] == how and k[1] < 0.15}

        if just(p.known, SHOT) - just(q.known, SHOT):
            self.add("noticed", t, 0.6, A=A)
        if not p.visible and just(p.known, HEARD) - {k[0] for k in q.known if k[1] < RECENT}:
            self.add("footstep", t, 0.8, A=A)
        # 誰にも見られず、知られてもいない選手が、敵の近くまで来ている
        aware = any(i in f.p[e].visible or any(k[0] == i and k[1] < RECENT for k in f.p[e].known) for e in foes)
        if p.action != FLANK or aware or not any(dist(f.p[e], p) < 14 for e in foes):
            self.lurking.pop(i, None)
        elif t - self.lurking.setdefault(i, t) > 0.8:
            self.add("lurk", t, 0.6, A=A, U=COLOR[1 - side(i)])
        if side(i) == 0:
            for e in foes:
                if dist(f.p[e], p) < 2.2 and (e in p.visible or i in f.p[e].visible):
                    self.add("closeRange", t, 0.5, A=A, B=self.names[e])

    def teams(self, f: Frame, prev: Frame, alive: list[list[int]]) -> None:
        """チームの動き。"""
        t = f.t
        for s in (0, 1):
            both, u = {"T": COLOR[s], "U": COLOR[1 - s]}, 1 - s
            inside = [i for i in alive[s] if self.on_point(f.p[i])]
            before = sum(self.on_point(prev.p[i]) for i in alive[s])
            if len(inside) >= 3 > before:
                self.add("groupIn", t, 1, T=COLOR[s], n=str(len(inside)))
            if f.zone == s and len(inside) == 1 and len(alive[s]) > 1:
                self.add("soloPoint", t, 0.6, A=self.names[inside[0]])
            if f.land[s] - f.land[u] > 0.3:
                self.add("territory", t, 0.6, **both)
            if f.zone == u and f.control[u] > self.goal * 0.3 and sum(self.bold[i] > 0 and f.p[i].action == PUSH and i not in inside for i in alive[s]) >= 2:
                self.add("mustGo", t, 0.8, **both)
            for left, key in ((10, "control10"), (5, "control15"), (2, "control18")):  # 10秒で勝つ試合では、折り返しは話さない
                if prev.control[s] < self.goal - left <= f.control[s] and f.zone == s:
                    self.add(key, t, 1, **both, n=str(self.goal - left))

    def zone(self, t: float, z: int, f: Frame, prev: Frame) -> None:
        held = prev.zone
        if z in (0, 1):
            key = "zoneFirst" if self.holder < 0 else "zoneFlip" if self.holder == 1 - z else "zoneTake"
            self.add(key, t, 1.2, T=COLOR[z], U=COLOR[1 - z])
            self.holder = z
        elif z == 2 and held in (0, 1) and f.control[held] >= self.goal - 5:
            self.add("clutchStop", t, T=COLOR[held], U=COLOR[1 - held])
        elif z == 2:
            self.add("zoneContest", t, 0.8)
        else:
            self.add("zoneEmpty", t, 0.6)

    def on_kills(self, batch: list[Kill], f: Frame, prev: Frame, alive: list[list[int]]) -> None:
        name = self.names
        for e in batch:
            t, a, b = e.t, e.killer, e.victim
            slots = {"A": name[a], "B": name[b], "T": COLOR[side(a)], "U": COLOR[side(b)], "n": str(f.p[a].hp)}
            self.died[b] = t
            first, avenged = not self.kills, any(k.killer == b and t - k.t < 3 for k in self.kills)
            self.kills.append(e)
            if any(q.killer == b and q.victim == a for q in batch) and any(q.t == t and q.killer == b for q in self.kills):
                self.topics = [q for q in self.topics if not (q.at == t and q.key.startswith("kill"))]
                self.add("bothDown", t, **slots)
                continue
            mine = [k.t for k in self.kills if k.killer == a]
            streak, run = sum(k > self.died.get(a, -1) for k in mine), sum(t - k < 6 for k in mine)
            v, k = prev.p[b], prev.p[a]
            by = [h for h in self.hits if h.to == b and side(h.by) == side(a)]
            personal = f"kill{self.roles[a]}"
            fits = [
                ("streak", streak >= 4),
                ("firstBlood", first),
                ("triple", run == 3),
                ("killHead", e.head),
                ("double", run == 2),
                ("killLong", self.guns[a] == LONG and dist(k, v) >= 9),
                ("killShort", self.guns[a] == CLOSE and dist(k, v) <= 9 and not e.close),
                ("killClose", e.close),
                ("killLow", 0 < f.p[a].hp <= 25),
                ("killTrade", avenged),
                ("killReload", v.reload > 0),
                ("killBack", turn(v.dir, angle(v, k)) > 1.9),
                ("killCross", crossed(by, v)),
                ("killFar", dist(k, v) >= 15),
                ("killFocus", len({h.by for h in by}) >= 2),
                ("killFlank", k.action == FLANK),
                ("killPoint", self.on_point(v)),
                (personal, personal in SCENES and t - self.last.get(personal, -99) > SCENES[personal].cool),
            ]
            # 当てはまる場面のうち、最近使っていないものを優先する
            key = next((q for q, ok in fits if ok and (SCENES[q].pri >= 88 or (t - self.last.get(q, -99) > 9 and self.rng() < 0.7))), "kill")
            if key == "streak":
                slots["n"] = str(streak)
            self.topics.append(Topic(key, slots, t, 1.8))
            if f.p[b].hp <= 0 and f.p[b].back < 0:
                self.gone(f, b)
        n = [len(x) for x in alive]
        if 0 in n:
            if any(n):
                s = 0 if n[0] else 1
                self.add("wipe", f.t, 2.5, T=COLOR[s], U=COLOR[1 - s])
            return
        for s in (0, 1):
            if sum(n) <= STANDING and "fewEven" in SCENES:
                continue  # few が伝える
            if n[s] == 1 < min(n[1 - s], sum(p.hp > 0 for p in prev.p[s * 5 : s * 5 + 5])):
                self.add("holdAlone", f.t, 2, A=name[alive[s][0]], T=COLOR[s], m=str(n[1 - s]))
        if sum(n) <= STANDING and "fewEven" in SCENES:
            return  # few が伝える
        lead = 0 if n[0] > n[1] else 1
        if abs(n[0] - n[1]) >= 2 and min(n) > 1:
            self.add("advantage", f.t, 3, T=COLOR[lead], U=COLOR[1 - lead], n=str(max(n)), m=str(min(n)))
        elif n[0] == n[1] > 1:
            self.add("even", f.t, 2.5, n=str(n[0]))

    def swing(self, t: float, alive: list[list[int]], fresh: bool) -> None:
        """短い間に2人以上が倒れ、2人以上の差がついた。話すまでに人数が変わりうるので、控えている間も数え直す。"""
        if "swing" not in SCENES:
            return
        waiting = [q for q in self.topics if q.key.startswith("swing")]
        if not fresh and not waiting:
            return
        self.topics = [q for q in self.topics if q not in waiting]
        s = 0 if len(alive[0]) > len(alive[1]) else 1
        n, left = len(alive[s]), alive[1 - s]
        # 控えていた話題は、起きた時刻を基準に数える。待っている間に「一気に」から外れないようにする
        for at in [t] * fresh + [q.at for q in waiting]:
            down = {k.victim for k in self.kills if at - k.t < BURST and side(k.victim) != s} - set(left)
            if len(down) >= 2:
                break
        if not left or n - len(left) < 2 or len(down) < 2:
            return
        slots = {"T": COLOR[s], "U": COLOR[1 - s], "A": self.names[left[0]], "n": str(n), "m": str(len(left)), "k": str(len(down))}
        self.add("swingLast" if len(left) == 1 else "swing", at, 2.5, **slots)
        if self.topics and self.topics[-1].key.startswith("swing"):
            self.topics = [q for q in self.topics if q.key not in ("advantage", "holdAlone")]

    def gone(self, f: Frame, b: int) -> None:
        """もう復帰できない選手が倒れた。残りが少なくなったら、両チームの残り人数も伝える。"""
        if self.once:
            return  # 倒れたら必ず退場なので、撃破と少人数戦の実況だけで足りる
        s = side(b)
        left = [sum(p.back >= 0 for p in f.p[k * 5 : k * 5 + 5]) for k in (0, 1)]
        # 控えている間に残り人数が変わったら、数え直す
        self.topics = [q._replace(slots=q.slots | {k: str(left[COLOR.index(q.slots[c])]) for k, c in (("n", "T"), ("m", "U"))}) if q.key == "outFew" else q for q in self.topics]
        if "outFew" not in SCENES or left[s] > FEW or not all(left):
            self.add("out", f.t, 3, B=self.names[b])
            return
        self.topics = [q for q in self.topics if q.key != "outFew"]  # 控えている間に、残り人数が変わった
        self.add("outFew", f.t, 3, B=self.names[b], T=COLOR[1 - s], U=COLOR[s], n=str(left[1 - s]), m=str(left[s]))

    def few(self, t: float, alive: list[list[int]]) -> None:
        """少人数戦。人数が変わるたびに伝える。すぐ変わるので、話すまでの間も数え直し、古い人数は言わない。"""
        if "fewEven" not in SCENES:
            return
        now = (len(alive[0]), len(alive[1]))
        if now != self.count:
            self.count = now
            self.topics = [q for q in self.topics if not q.key.startswith("few")]
        if now == self.standing or any(q.key.startswith("swing") for q in self.topics):
            return  # 一気に倒れた話が控えていれば、先に譲る。それが人数に触れなければ、続けて伝える
        self.standing = now
        if sum(now) > STANDING or min(now) == 0:
            return
        s = 0 if now[0] >= now[1] else 1
        n, m = now[s], now[1 - s]
        key = "fewDuel" if n == m == 1 else "fewEven" if n == m else "fewOne" if m == 1 else "fewLead"
        one = {"A": self.names[alive[1 - s][0]], "B": self.names[alive[s][0]]} if m == 1 else {}
        self.add(key, t, 8, T=COLOR[s], U=COLOR[1 - s], n=str(n), m=str(m), k=str(n - m), **one)

    def margin(self, s: int, reason: str) -> float | None:
        """僅差の決着なら、その差。支配時間なら相手との差(秒)、全滅なら残った1人。僅差でなければ None。"""
        last = self.frames[-1]
        if reason == "wipe":
            return 1 if sum(p.back >= 0 for p in last.p[s * 5 : s * 5 + 5]) == 1 else None
        shown = [round(c, 1) for c in last.control]  # 画面に出る「支配時間」の引き算と合わせる
        gap = shown[s] - shown[1 - s]
        return gap if gap <= NEAR + 1e-6 else None

    def finish(self) -> None:
        winner, reason = self.result
        t, now = self.frames[-1].t, self.lines[-1] if self.lines else None
        if now and now.t >= t - 0.01:
            self.lines.pop()  # 決着が何より先
        elif now and now.end > t:
            self.lines[-1] = now._replace(end=t)
        s = {"red": 0, "blue": 1}.get(winner)
        if s is None:
            self.say(t, "draw")
        else:
            left = [i for i in range(s * 5, s * 5 + 5) if self.frames[-1].p[i].hp > 0]
            flawless = len(left) == 5 and not any(side(k.victim) == s for k in self.kills)
            key = "winFlawless" if flawless else {"control": "winControl", "wipe": "winWipe"}.get(reason, "winTime")
            gap = self.margin(s, reason)
            if not flawless and f"{key}Close" in SCENES and gap is not None:
                key = "winTimeHair" if reason == "timeout" and gap < 1 else f"{key}Close"
            self.say(t, key, T=COLOR[s], U=COLOR[1 - s], A=self.names[left[0]] if left else "", n=str(self.goal), d=f"{gap or 0:.1f}")
        killers = [k.killer for k in self.kills]
        best = max(dict.fromkeys(killers), key=killers.count, default=None)
        mvp = best is not None and killers.count(best) >= 2
        # 途中のラウンドは統計を見る間に言い終わるよう、2文にとどめる。スコアは画面と次の煽りにも出るので、MVPを優先する
        q = self.meta["series"]
        if q and q["target"] > 1 and (not mvp or s is not None and q["wins"][s] + 1 >= q["target"]):
            w = [q["wins"][i] + (i == s) for i in (0, 1)]
            a = 0 if w[0] >= w[1] else 1
            key = "matchWin" if w[a] >= q["target"] else "scoreEven" if w[0] == w[1] else "scoreLead"
            self.say(self.lines[-1].end, key, T=COLOR[a], U=COLOR[1 - a], n=str(w[a]), m=str(w[1 - a]))
        if mvp:
            self.say(self.lines[-1].end, "mvp", A=self.names[best], n=str(killers.count(best)))


def commentary(record: dict, meta: dict, field: dict) -> list[Line]:
    return Caster(record, meta, field).run()
