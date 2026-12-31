"""テストの準備。ブラウザの代わりに、同じ Rust のコードを、このPC用に変換したものを呼ぶ。

正解データ(golden.json.gz)は以前の版のもの。`cargo build --release` した計算が、以前の版と完全に一致するかを調べる。
元の版より後に入れた仕組み NEW は、正解データにはないので切って比べる。
"""

import asyncio
import ctypes
import gzip
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
# テスト中にスピーカーから音を出さない。Pyxel は画面なしでも音を鳴らすので、読み込む前に空の出力先を選んでおく
os.environ["SDL_AUDIODRIVER"] = "dummy"
NEW = ["contest", "seize", "stalk", "guard", "clock", "walkload", "melee", "ready", "radio", "infer", "area"]

subprocess.run(["cargo", "build", "--release", "--quiet"], cwd=ROOT / "core", check=True)
LIB = ctypes.CDLL(str(ROOT / "core/target/release" / {"darwin": "libgo_bullet_core.dylib", "win32": "go_bullet_core.dll"}.get(sys.platform, "libgo_bullet_core.so")))
LIB.go_bullet_alloc.restype = LIB.go_bullet_call.restype = ctypes.c_void_p
LIB.go_bullet_alloc.argtypes, LIB.go_bullet_call.argtypes, LIB.go_bullet_free.argtypes = [ctypes.c_size_t], [ctypes.c_void_p, ctypes.c_size_t], [ctypes.c_void_p]


def native(text: str) -> str:
    ask = text.encode()
    at = LIB.go_bullet_alloc(len(ask))
    ctypes.memmove(at, ask, len(ask))
    out = LIB.go_bullet_call(at, len(ask))
    reply = ctypes.string_at(out + 4, int.from_bytes(ctypes.string_at(out, 4), "little")).decode()
    LIB.go_bullet_free(out)
    return reply


async def core(text: str) -> str:
    return native(text)


from go_bullet import games  # noqa: E402

games.Core.call = core


def play(*args) -> dict:
    return asyncio.run(games.play(*args))


def seed_genome() -> list[float]:
    """進化の出発点のチーム。常識的な大まかな傾向だけを手で与えたもの。"""
    from go_bullet.policy import extend

    return extend(json.loads(gzip.decompress((ROOT / "tests/golden.json.gz").read_bytes()))["brains"][0]["genes"])


class Box:
    """ブラウザの保存場所の代わり。"""

    def __init__(self):
        self.chosen, self.metas, self.recs = "", {}, {}

    def choice(self):
        return self.chosen

    def choose(self, value):
        self.chosen = value

    async def save(self, name, meta, rec):
        self.metas[name], self.recs[name] = meta, rec

    async def list(self):
        return f"[{','.join(self.metas[k] for k in sorted(self.metas, reverse=True))}]"

    async def load(self, name):
        return self.recs.get(name, "")


@pytest.fixture(scope="session")
def golden():
    return json.loads(gzip.decompress((Path(__file__).parent / "golden.json.gz").read_bytes()))


def job_of(golden, g):
    from go_bullet.policy import extend

    red, blue = (genes and extend(genes) for genes in (golden["brains"][g[side]].get("genes") for side in ("red", "blue")))
    return games.Game(red, blue, g["mapId"], g["seed"], g["swap"], g["duration"], (NEW, NEW))


@pytest.fixture(scope="session")
def played(golden):
    """正解データと同じ条件で計算し直した40試合。"""
    return [play(job_of(golden, g)) for g in golden["games"]]
