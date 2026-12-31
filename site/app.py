"""画面の切り替えと操作。画面は、設定・観戦・リプレイ一覧・ルール説明の4つ。"""

import time

import guide
import menus
import pyxel
import show
import stats
import watch
import words
from field import arsenal
from playback import Playback
from sound import Audio
from ui import BIG, MID, PALETTE, C, H, Ui, W
from watch import BAR, SPEEDS

BREAK = 11  # ラウンドの合間の秒数。勝敗を大きく見せた後、残りの8秒あまりは統計を見せる
CELEBRATE = 7  # 試合の勝者を祝ってから、統計に替わるまでの秒数
SCREENS = {"setup": ("新しい試合", menus.setup), "replays": ("リプレイ", menus.replays), "guide": ("ルール説明", guide.guide)}  # 上のタブ
KEYS = [pyxel.KEY_1, pyxel.KEY_2, pyxel.KEY_3, pyxel.KEY_4]


class App:
    def __init__(self, net, folder: str = "", headless: bool = False):
        try:
            started = pyxel.width == W and pyxel.height == H
        except Exception:
            started = False
        if not started:
            pyxel.init(W, H, title="GO BULLET", fps=30, quit_key=pyxel.KEY_NONE, headless=headless)
        pyxel.colors[:] = list(PALETTE.values())
        self.net, self.ui = net, Ui(folder)
        self.audio, self.guns = Audio(), arsenal()
        self.audio.on = False  # 前回の起動を確かめるまで、曲は鳴らさない
        self.gate = ""  # 初回の案内。audio のあと title。済みなら空
        self.screen = "setup"
        self.waiting: dict[int, tuple] = {}  # 返事を待っている要求と、届いたときにすること、断られたときにすること
        self.notice = ""
        self.maps, self.thumbs, self.fields = [], {}, {}
        self.teams, self.replays, self.page = None, [], 0
        self.choice = {"map": "", "red": "", "blue": "", "target": 3, "respawns": None, "orders": False}
        self.play: Playback | None = None
        self.voice = False
        self.intro: float | None = None  # 開始の演出が始まってからの秒数
        self.cheered = -1.0  # 決着の効果音を、どこまで鳴らしたか
        self.rest: float | None = None  # 次のラウンドまでの秒数
        self.rounds: list[dict] = []  # 見終えたラウンドの統計
        self.opened: float | None = None  # 統計を開いた時刻
        self.remarks: dict[bool, tuple[str, float]] = {}  # 統計を見ながらの一言と、話し始めた時刻。ラウンドの統計(False)と試合全体(True)で1つずつ
        self.used: list[str] = []  # この試合で使った一言の種類
        self.summed: bool | None = None  # 試合全体の合計を見ているか。None なら、試合が終わったときだけ合計
        self.over = False  # 試合全体が終わったか
        self.asking = False  # 中止するかを確かめている
        self.writing = False  # 指示を書いているか、返事を待っている。その間、試合は止まる
        self.dials: list[float] = []  # 今の指示の、つまみの値
        self.told = -99.0  # 指示が通った時刻
        self.last = time.monotonic()
        self.ask("GET", "home", self.on_home)
        self.ask("GET", "teams", self.on_teams)

    def run(self) -> None:
        pyxel.run(self.update, self.draw)

    # ---------- 試合の進行(go_bullet/api.py)とのやり取り ----------
    def ask(self, method: str, name: str, then, body: dict | None = None, failed=None) -> None:
        self.waiting[self.net.send(method, name, body)] = then, failed

    def receive(self) -> None:
        for ticket, (then, failed) in list(self.waiting.items()):
            if (reply := self.net.take(ticket)) is not None:
                del self.waiting[ticket]
                good, value = reply
                self.notice = "" if good else value["error"]
                if good:
                    then(value)
                elif failed:
                    failed()

    def on_home(self, v: dict) -> None:
        self.maps, self.home, self.voice = v["maps"], v, self.net.speaks()
        self.choice |= {"map": self.maps[0]["id"]} | v.get("choice", {})  # 前回の設定から始める
        if v.get("opened"):
            self.audio.on = True
        else:
            self.gate, self.voice, self.audio.on = "audio", False, False
        if self.teams:
            self.on_teams(self.teams)

    def on_teams(self, v: dict) -> None:
        self.teams = v
        ids = [t["id"] for t in v["front"]]
        for side, n in (("red", 0), ("blue", 1)):
            if self.choice[side] not in ids:
                self.choice[side] = ids[n]

    def show(self, rec: dict, live: bool) -> None:
        speed = self.play.speed if self.play else 1.0
        self.play, self.screen = Playback(rec, live), "watch"
        self.play.speed = speed
        self.rest, self.over, self.asking = None, False, False
        self.intro, self.cheered = -0.01, -1.0
        self.opened = self.summed = None
        self.remarks = {}
        if rec["series"]["round"] == 1 or not live:
            self.rounds, self.used = [], []
        self.writing, self.told = False, -99.0
        self.dials = rec["orders"][-1][2] if rec.get("orders") else []
        self.net.hush()

    def start(self) -> None:
        self.ask("POST", "match", lambda rec: self.show(rec, live=True), dict(self.choice))

    def hear(self, on: bool) -> None:
        """初回の音声。入なら曲と読み上げ、切ならどちらも止める。"""
        self.audio.on = on
        self.voice = on and self.net.speaks()
        if not on:
            self.net.hush()
        self.gate = "title"

    def mark_opened(self) -> None:
        self.gate = ""
        self.ask("POST", "opened", lambda _: None)

    def enter_menu(self) -> None:
        """初回の案内から、いつもの設定画面へ進む。"""
        self.mark_opened()
        self.screen = "setup"

    def tutorial(self) -> None:
        """チュートリアル。設定画面を飛ばし、BO1で試合を始める。"""
        if not self.teams or self.waiting:
            return
        self.choice["target"] = 1
        self.gate = "match"
        self.ask("POST", "opened", lambda _: None)
        self.ask("POST", "match", self.began, dict(self.choice), self.missed)

    def began(self, rec: dict) -> None:
        """チュートリアルの試合が用意できた。"""
        self.gate = ""
        self.show(rec, live=True)

    def missed(self) -> None:
        """チュートリアルの試合を始められなかった。タイトルへ戻す。"""
        self.gate = "title"

    def go(self, screen: str) -> None:
        self.screen, self.page, self.notice = screen, 0, ""
        self.net.hush()
        if screen == "replays":
            self.ask("GET", "replays", lambda v: setattr(self, "replays", v))
        else:
            self.ask("GET", "teams", self.on_teams)

    # ---------- 赤への指示 ----------
    def can_order(self) -> bool:
        """今、指示を出せるか。試合の途中か、次のラウンドを待つ間。指示なしで始めた試合とリプレイでは出せない。"""
        p = self.play
        return p.live and "orders" in p.rec and not (self.over or self.asking or self.writing) and (not p.over or bool(self.reading() and self.rest and self.rest > 0.5 and not self.champion()))

    def write(self) -> None:
        """指示を書く欄を開く。"""
        if self.can_order():
            self.writing, self.notice = True, ""
            self.intro = None
            self.net.hush()
            self.net.write()

    def written(self) -> None:
        """書き終えた指示を送る。"""
        if not self.writing or (order := self.net.written()) is None:
            return
        if not order:  # やめた
            self.writing = False
            return
        p = self.play
        self.ask("POST", "order", self.on_order, {"id": p.rec["id"], "t": round(p.seen, 3), **order}, lambda: setattr(self, "writing", False))

    def on_order(self, v: dict) -> None:
        """指示が通った。見ていた所までは同じで、その先だけが変わった記録に差し替える。"""
        self.writing, self.dials = False, v["dials"]
        p = self.play
        if not p or p.rec["id"] != v["rec"]["id"]:
            return
        self.told = self.last
        if not p.over:
            p.swap(v["rec"])

    def leave(self) -> None:
        """観戦をやめる。"""
        if self.play.live and not self.over:
            self.ask("POST", "stop", lambda _: None)
        live, self.play, self.asking = self.play.live, None, False
        self.go("setup" if live else "replays")

    # ---------- 毎コマの更新 ----------
    def update(self) -> None:
        now = time.monotonic()
        dt, self.last = min(0.1, now - self.last), now
        self.receive()
        self.written()
        if pyxel.btnp(pyxel.MOUSE_BUTTON_LEFT):
            self.ui.click = (pyxel.mouse_x, pyxel.mouse_y)
        if self.screen == "watch" and not self.writing:
            self.keys()
        if self.screen == "watch":
            self.advance(dt)
        self.audio.music(self.track())
        self.audio.duck(bool(self.play and (self.play.paused or self.asking or self.writing or (self.voice and (self.play.talking or self.remarking())))))

    def track(self) -> str:
        """今流す曲。演出の間は、効果音を聞かせるために止める。"""
        p = self.play
        if self.screen != "watch":
            return "menu"
        if self.intro is not None:
            return ""
        if p.ended:
            if self.champion():
                return "victory" if p.after > show.SLAM + 2.6 else ""
            return "break" if self.reading() else ""
        return "climax" if words.is_climax(p.rec) else f"battle{p.rec['series']['round'] % 3}"

    def champion(self) -> bool:
        """今の決着で、試合全体の勝者も決まったか。"""
        return max(self.play.wins()) >= self.play.rec["series"]["target"]

    def keys(self) -> None:
        p = self.play
        if pyxel.btnp(pyxel.KEY_ESCAPE):
            if self.asking or not p.live or self.over:
                self.leave() if not self.asking else setattr(self, "asking", False)
            else:
                self.asking = True
            return
        if self.asking:
            if pyxel.btnp(pyxel.KEY_RETURN):
                self.leave()
            return
        if self.intro is not None:  # 演出は飛ばせる
            if any(pyxel.btnp(k) for k in (pyxel.KEY_SPACE, pyxel.KEY_RETURN)) or (self.ui.click and self.ui.click[1] < BAR):
                self.intro, self.ui.click = None, None
                self.net.hush()
        elif pyxel.btnp(pyxel.KEY_SPACE):
            self.toggle() if self.rest is None else self.hurry()
        for key, step in ((pyxel.KEY_LEFT, -5), (pyxel.KEY_RIGHT, 5)):
            if pyxel.btnp(key, 15, 6) and self.rest is None:
                self.seek(p.t + step)
        for key, speed in zip(KEYS, SPEEDS):
            if pyxel.btnp(key):
                p.speed = speed
        if pyxel.btnp(pyxel.KEY_V):
            self.mute()
        if pyxel.btnp(pyxel.KEY_T):
            self.write()

    def seek(self, t: float) -> None:
        self.intro, self.cheered, self.opened, self.remarks = None, -1.0, None, {}
        self.play.seek(t)

    def toggle(self) -> None:
        p = self.play
        if p.over and not p.live:
            self.seek(0)
        else:
            p.paused = not p.paused
            if p.paused:
                self.net.hush()

    def mute(self) -> None:
        self.voice = not self.voice and self.net.speaks()
        self.net.hush()

    def advance(self, dt: float) -> None:
        p = self.play
        if self.asking or self.writing:
            dt = 0
        if self.intro is not None:
            self.open(dt)
            return
        before = p.t
        p.move(dt)
        if fell := p.fell(before):
            self.audio.effect(fell)
        if p.surges(before) and not p.over:
            self.audio.effect("surge")
        if not p.over:
            for n in range(1, show.LAST + 1):  # 時間切れまでの秒読み
                if before < p.rec["duration"] - n <= p.t:
                    self.audio.effect("alarm" if n == show.LAST else "tick" if n > 3 else "tock")
        if p.ended:
            self.cheer()
        if self.voice and not (self.asking or self.writing):
            if text := p.to_say():
                self.net.say(text, 1.25 if p.speed > 1 else 1)
        if not p.live or not p.over or self.over:
            return
        if self.rest is None:
            self.rest = BREAK
            self.ask("POST", "settle", lambda v: setattr(self, "over", v["over"]), {"id": p.rec["id"]})
        elif self.rest > 0 and not p.paused:
            self.rest -= dt  # 統計を読めるよう、早送り中でも同じ長さにする
            if self.rest <= 0:
                self.ask("POST", "next", lambda rec: self.show(rec, live=True), {"id": p.rec["id"]})

    def open(self, dt: float) -> None:
        """開始の演出を進める。終わったら試合が動き出す。"""
        rec, a = self.play.rec, self.intro
        b = self.intro = a + dt
        self.play.clock += dt
        for t, name in show.cues(rec):
            if a < t <= b:
                self.audio.effect(name)
        call = show.length(rec) - show.CALL
        for t, text in ((0.5, words.names(rec)), (call + 0.4, words.hype(rec))):
            if self.voice and a < t <= b and (t > 0.5 or call):
                self.net.say(text, 1)
        if b >= show.length(rec):
            self.intro = None

    def cheer(self) -> None:
        """決着の効果音。"""
        p, a = self.play, self.cheered
        b = self.cheered = max(0.0, p.after)
        winner = p.rec["result"]["winner"]
        last = "draw" if winner == "draw" else "fanfare" if self.champion() else "round"
        for t, name in ((0, "crash"), (show.SLAM, last)):
            if a < t <= b:
                self.audio.effect(name)

    # ---------- 描画 ----------
    def draw(self) -> None:
        pyxel.cls(C["back"])
        if not self.maps:
            self.ui.text(W / 2, H / 2 - 6, self.notice or "読み込み中", "dim", MID, 0.5)
        elif self.gate:
            menus.opening(self)
            if self.notice:
                self.ui.text(W / 2, H - 13, self.notice, "gold", align=0.5)
        elif self.screen == "watch":
            watch.watch(self)
        else:
            self.draw_menu()
            SCREENS[self.screen][1](self)
            if self.notice:
                self.ui.text(W / 2, H - 13, self.notice, "gold", align=0.5)
        self.ui.pointer()
        self.ui.click = None

    def draw_menu(self) -> None:
        ui = self.ui
        ui.text(16, 6, "GO BULLET", "gold", BIG)
        for i, (screen, (label, _)) in enumerate(SCREENS.items()):
            if ui.button(424 + i * 68, 10, 64, 18, label, on=self.screen == screen):
                self.go(screen)
        self.music_button(364, 10, 48, 18)

    def music_button(self, x: int, y: int, w: int, h: int) -> None:
        if self.ui.button(x, y, w, h, "音楽 入" if self.audio.on else "音楽 切", on=self.audio.on):
            self.audio.toggle()

    # ---------- 決着の後 ----------
    def complete(self) -> bool:
        """最初のラウンドから通して見ていて、試合全体の合計も出せるか。"""
        return len(self.rounds) == self.play.rec["series"]["round"] > 1 and self.play.live

    def whole(self) -> bool:
        """統計のうち、試合全体の合計を見ているか。"""
        return self.complete() and (self.champion() if self.summed is None else self.summed)

    def remark(self, both: bool) -> None:
        """統計を見ながら、実況が一言話す。決着の実況を言い終えてから始める。"""
        p = self.play
        if both in self.remarks or self.asking or self.writing or p.now < p.rec["lines"][-1][1] + 0.4:
            return
        wins, winner = p.wins(), {"red": 0, "blue": 1}.get(p.rec["result"]["winner"])
        if not both and winner is not None and p.rec["result"]["reason"] != "wipe" and "close" not in self.used:
            self.used.append("close")  # 支配時間が僅差だったことは、決着の実況がもう伝えている
        text = stats.remark(stats.total(self.rounds) if both else p.stats, p.names, int(wins[1] > wins[0]) if both else winner, self.used, both)
        self.remarks[both] = text, p.clock
        if self.voice:
            self.net.say(text, 1)

    def remarking(self) -> bool:
        """一言を話している最中か。長さは、1秒に8文字の早さとみて見積もる。"""
        return any(0 <= self.play.clock - at < len(text) / 8 + 0.5 for text, at in self.remarks.values())

    def reading(self) -> bool:
        """統計を出している最中か。"""
        p = self.play
        return p.over and (self.opened is not None or p.after >= (CELEBRATE if self.champion() else show.RESULT))

    def hurry(self) -> None:
        """統計を読み終えたので、待たずに次のラウンドへ進む。"""
        if self.reading() and not self.over and self.rest:
            self.rest = min(self.rest, 0.01)
