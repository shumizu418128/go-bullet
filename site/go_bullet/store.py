"""保存。進化の結果は配布物から読み、前回の設定とリプレイは、遊ぶ人のブラウザの中に置く。"""

import json
from pathlib import Path
from typing import Protocol

from .policy import extend

EVOLUTION = Path(__file__).parent / "evolution.json"


class Box(Protocol):
    """ブラウザの保存場所。中身は JSON の文字列。ブラウザでは main.py が bridge.js につなぐ。"""

    def choice(self) -> str: ...
    def choose(self, value: str) -> None: ...
    async def save(self, name: str, meta: str, rec: str) -> None: ...
    async def list(self) -> str: ...
    async def load(self, name: str) -> str: ...


class Store:
    def __init__(self, box: Box):
        self.box = box
        self.evolution = json.loads(EVOLUTION.read_text(encoding="utf-8"))
        for t in self.evolution["front"]:
            t["genes"] = extend(t["genes"])

    def choice(self) -> dict:
        """前回の試合の設定。ページを開き直しても、同じ設定から選べるようにする。"""
        try:
            v = json.loads(self.box.choice() or "{}")
        except ValueError:
            return {}
        return v if isinstance(v, dict) else {}

    def choose(self, v: dict) -> None:
        self.box.choose(json.dumps(v))

    async def save(self, rec: dict) -> None:
        meta = {k: rec[k] for k in ("id", "at", "map", "teams", "series", "result")}
        await self.box.save(rec["id"], json.dumps(meta, ensure_ascii=False), json.dumps(rec, ensure_ascii=False, separators=(",", ":")))

    async def list(self) -> list[dict]:
        """新しい順の一覧。"""
        return json.loads(await self.box.list())

    async def replay(self, name: str) -> dict | None:
        return json.loads(await self.box.load(name) or "null")
