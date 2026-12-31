"""ブラウザの中で最初に動くファイル。試合の進行(go_bullet/)を、ブラウザの機能(bridge.js)と画面(app.py)につなぐ。"""

import pyxel

W, H = 640, 360
app = None
frames = 0  # loading を描いたコマ数。1コマ見せてから重い読み込みに入る


def boot() -> None:
    """loading を見せたあとで、橋渡しと画面を用意する。"""
    global app
    import asyncio
    import json
    import os
    import sys
    from pathlib import Path

    import js

    def prepare() -> None:
        """Pyxel Web Launcher では bridge.js が無い。フォントの場所を合わせ、同じ橋渡しを用意する。"""
        here = Path(__file__).resolve().parent
        if here.name == "site" and not Path("umplus_j10r.bdf").is_file():
            os.chdir(here)
            sys.path.insert(0, str(here))
        try:
            js.go_bullet.choice
            return
        except Exception:
            js.eval(Path("launcher.js").read_text(encoding="utf-8"))

    prepare()

    from app import App
    from go_bullet.api import Api
    from go_bullet.cast.yomi import spoken
    from go_bullet.games import Core
    from go_bullet.orders import Jev
    from go_bullet.store import Store

    class Box:
        """ブラウザの保存場所。"""

        def choice(self) -> str:
            return js.go_bullet.choice()

        def choose(self, value: str) -> None:
            js.go_bullet.choose(value)

        async def save(self, name: str, meta: str, rec: str) -> None:
            await js.go_bullet.save(name, meta, rec)

        async def list(self) -> str:
            return await js.go_bullet.list()

        async def load(self, name: str) -> str:
            return await js.go_bullet.replay(name)

    async def core(text: str) -> str:
        return await js.go_bullet.core(text)

    async def jev(text: str) -> dict:
        return json.loads(await js.go_bullet.jev(text))

    class Web:
        """画面とのやり取り。返事は待たずに番号を返し、届いたかを毎コマ take で確かめる。"""

        def __init__(self, api: Api):
            self.api, self.count = api, 0
            self.box: dict[int, tuple[bool, object]] = {}
            self.tasks: set[asyncio.Task] = set()  # 途中で消えないよう、終わるまで持っておく

        def send(self, method: str, name: str, body: dict | None = None) -> int:
            self.count += 1
            task = asyncio.ensure_future(self.answer(self.count, method, name, body))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)
            return self.count

        async def answer(self, ticket: int, method: str, name: str, body: dict | None) -> None:
            self.box[ticket] = await self.api.handle(method, name, body)

        def take(self, ticket: int) -> tuple[bool, object] | None:
            return self.box.pop(ticket, None)

        def write(self) -> None:
            """指示を書く欄を開く。"""
            js.go_bullet.write()

        def written(self) -> dict | None:
            """書き終えた指示。まだなら None、やめたら空。"""
            raw = js.go_bullet.written()
            return json.loads(raw) if raw else None

        def speaks(self) -> bool:
            """日本語の声が使えるか。"""
            return js.go_bullet.speaks()

        def say(self, text: str, rate: float) -> None:
            js.go_bullet.say(spoken(text), rate)

        def hush(self) -> None:
            js.go_bullet.hush()

    Core.call, Jev.ask = core, jev
    app = App(Web(Api(Store(Box()))))


def update() -> None:
    if app is None:
        if frames:
            boot()
        return
    app.update()


def pointer() -> None:
    """読み込み中の矢印。この時点では配色がまだ Pyxel の初期値。"""
    x, y = pyxel.mouse_x, pyxel.mouse_y
    for i, n in enumerate((1, 2, 3, 4, 5, 6, 7, 8, 5, 2)):
        pyxel.line(x, y + i, x + n, y + i, 0)
        if 0 < i < 9:
            pyxel.line(x + 1, y + i, x + n - 1, y + i, 7)


def draw() -> None:
    global frames
    if app is None:
        pyxel.cls(0)
        pyxel.text(W / 2 - 20, H / 2 - 3, "loading...", 7)
        pointer()
        frames += 1
        return
    app.draw()


pyxel.init(W, H, title="GO BULLET", fps=30, quit_key=pyxel.KEY_NONE)
pyxel.run(update, draw)
