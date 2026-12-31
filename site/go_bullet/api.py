"""画面からの要求への応答。サーバーにあった処理を、ブラウザの中で行う。"""

import asyncio
import json
import traceback

from . import orders
from .games import DURATION, INFO, MAP, MAPS, control_to_win
from .series import RESPAWNS, TARGETS, Coach, Series, Squad
from .store import Store
from .teams import NAMES, called, first_guns


class Refused(Exception):
    """要求に応じられない。理由を画面に出す。"""


class Api:
    """試合の進行はここだけが持つ。"""

    def __init__(self, store: Store, coach: Coach | None = None):
        self.store, self.coach, self.lock = store, coach or Coach(), asyncio.Lock()
        self.series: Series | None = None
        self.settled = False  # 今のラウンドを見終えたか
        self.gets = {"home": self.home, "teams": self.teams, "replays": self.store.list}
        self.posts = {"match": self.match, "settle": self.settle, "next": self.next, "stop": self.stop, "order": self.order, "opened": self.opened}

    async def handle(self, method: str, name: str, body: dict | None = None) -> tuple[bool, object]:
        """(応じられたか, 答え)。答えは画面の側で書き換えられてもよいよう、写しを渡す。"""
        try:
            return True, json.loads(json.dumps(await self.answer(method, name, body or {})))
        except (Refused, orders.Unread) as e:
            return False, {"error": str(e)}
        except Exception:
            traceback.print_exc()
            return False, {"error": "エラーが起きました。ページを読み込み直してください"}

    async def answer(self, method: str, name: str, body: dict) -> object:
        if method == "GET" and name.startswith("replay/"):
            if not (rec := await self.store.replay(name.removeprefix("replay/"))):
                raise Refused("リプレイがありません")
            return rec
        if method == "GET":
            return await self.gets[name]()
        if name == "order":
            body = await self.read(body)  # Jev の返事を待つ間も、ほかの要求を待たせない
        async with self.lock:
            return await self.posts[name](body)

    # ---------- 読み取り ----------
    async def home(self) -> dict:
        """設定画面に要るもの。"""
        return {
            "maps": MAPS,
            "targets": TARGETS,
            "respawns": RESPAWNS,
            "goals": [control_to_win(n) for n in RESPAWNS],  # 復帰の決まりごとの、勝つのに要る支配の秒数
            "duration": DURATION,
            "names": NAMES,
            "guns": INFO["guns"],
            "rules": INFO["rules"],
            "choice": self.last_choice(),
            "opened": self.seen(),
        }

    def last_choice(self) -> dict:
        """前回の設定。今は選べない値になっていたら使わない。"""
        c = self.store.choice()
        if not self.valid(c):
            return {}
        return {k: c[k] for k in ("map", "red", "blue", "target", "respawns", "orders") if k in c}

    def seen(self) -> bool:
        """初回の案内を済ませたか。以前に試合を始めた保存も、済ませたものとして扱う。"""
        c = self.store.choice()
        return bool(c.get("opened")) or self.valid(c)

    async def opened(self, _b: dict) -> dict:
        """初回の案内を見終えた。"""
        c = dict(self.store.choice())
        c["opened"] = True
        self.store.choose(c)
        return {}

    def valid(self, c: dict) -> bool:
        return c.get("map") in MAP and c.get("target") in TARGETS and c.get("respawns") in RESPAWNS

    async def teams(self) -> dict:
        """選べるチーム。"""
        front = [{"id": t["id"], "label": t["label"], "guns": first_guns(t["label"]), "called": [called(t["label"], side) for side in (0, 1)]} for t in self.store.evolution["front"]]
        return {"front": front}

    def playing(self) -> bool:
        return self.series is not None and not self.series.over

    # ---------- 試合の進行 ----------
    def squad(self, team: object) -> Squad:
        t = next((t for t in self.store.evolution["front"] if t["id"] == team), None)
        if not t:
            raise Refused("チームの指定が不正です")
        return Squad(t["id"], t["label"], t["genes"])

    async def match(self, b: dict) -> dict:
        if not self.valid(b):
            raise Refused("設定が不正です")
        squads = [self.squad(b.get("red")), self.squad(b.get("blue"))]
        await self.stop({})
        self.series = Series(b["map"], b["target"], squads, respawns=b.get("respawns"), ordering=b.get("orders") is True)
        self.store.choose({k: b.get(k) for k in ("map", "red", "blue", "target", "respawns")} | {"orders": b.get("orders") is True, "opened": True})
        return await self.begin()

    async def begin(self) -> dict:
        drill = await self.series.next()
        self.settled = False
        if drill:
            self.coach.add(drill)
        return self.series.rec

    async def settle(self, b: dict) -> dict:
        """画面がラウンドを最後まで見せ終えた。勝ち星を付け、記録を保存する。"""
        s = self.series
        if not self.playing() or b.get("id") != s.rec["id"]:
            raise Refused("この試合はもう終わっています")
        if not self.settled:
            self.settled = True
            s.settle()
            try:
                await self.store.save(s.rec)
            except Exception:  # 保存できないブラウザ(容量不足や、プライベートモードの一部)でも、試合は続ける
                traceback.print_exc()
        return {"wins": s.wins, "over": s.over}

    async def next(self, b: dict) -> dict:
        if not self.playing() or not self.settled or b.get("id") != self.series.rec["id"]:
            raise Refused("次のラウンドはありません")
        return await self.begin()

    async def read(self, b: dict) -> dict:
        """指示の文章を、Jev でつまみの値に直す。リセットなら Jev には送らず、すべて0に戻す。"""
        s = self.series
        if not self.playing() or not s.ordering or b.get("id") != s.rec["id"]:
            raise Refused("今は指示を出せません")
        if b.get("reset") is True:
            return b | {"text": "", "values": [0.0] * len(orders.DIALS)}
        text = " ".join(str(b.get("text") or "").split())[: orders.LETTERS]
        return b | {"text": text, "values": await orders.interpret(text)}

    async def order(self, b: dict) -> dict:
        """赤に指示を出す。見ている途中なら、その先を計算し直した記録を返す。"""
        s = self.series
        if not self.playing() or b.get("id") != s.rec["id"]:
            raise Refused("今は指示を出せません")
        await s.order(1e9 if self.settled else b["t"], b["text"], b["values"])
        return {"rec": s.rec, "dials": s.dials, "text": s.text}

    async def stop(self, _: dict) -> dict:
        """試合をやめる。途中のラウンドは保存しない。"""
        if self.series:
            self.series.stop()
        return {}
