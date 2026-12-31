"""画面を自動操作して、設定→観戦→決着→リプレイ→ルール説明を通す。窓は開かない。"""

import asyncio
import json
import math
import os

import guide
import pyxel
import pytest
import show
import sound
import stats
import words
from app import App
from conftest import ROOT, Box
from go_bullet import games
from go_bullet.api import Api
from go_bullet.games import MAP
from go_bullet.orders import Jev
from go_bullet.series import Coach, Series, Squad
from go_bullet.store import Store

SHOTS = os.environ.get("GO_BULLET_SHOTS")  # 画面の画像を残すフォルダ


def ui_run(work):
    return asyncio.run(work)


class Local:
    """ブラウザの代わりに、試合の進行を直接呼ぶ。"""

    def __init__(self, api, loop):
        self.api, self.loop, self.box, self.said, self.n = api, loop, {}, [], 0
        self.wrote = None  # 書き終えた指示。None なら、まだ書いている
        self.opened = 0  # 指示を書く欄を開いた回数

    def send(self, method, name, body=None):
        self.n += 1
        self.box[self.n] = self.loop.run_until_complete(self.api.handle(method, name, body))
        return self.n

    def take(self, ticket):
        return self.box.pop(ticket, None)

    def write(self):
        self.opened += 1

    def written(self):
        v, self.wrote = self.wrote, None
        return v

    def speaks(self):
        return True

    def say(self, text, rate):
        self.said.append(text)

    def hush(self):
        pass


async def rigged(jobs):
    """必ず、赤は遠距離、青は近距離の銃が多いほど勝つ練習試合。"""
    out = []
    for g in jobs:
        a, b = g.guns[:5].count(2) / 5, g.guns[5:].count(0) / 5
        out.append(tuple(games.Score(v, [v, 0, v], []) for v in (a, b)))
    return out


class Driver:
    def __init__(self):
        self.loop, self.box = asyncio.new_event_loop(), Box()
        self.api = Api(Store(self.box), Coach(rigged))
        self.app = App(Local(self.api, self.loop), f"{ROOT}/site/", headless=True)
        self.step(2)
        self.until(lambda: self.app.maps)
        if self.app.gate == "audio":
            self.click(264, 180)  # 音声 入
            self.click(320, 174)  # メインメニュー

    def step(self, n=1):
        for _ in range(n):
            self.app.last -= 0.1  # 1コマで0.1秒進める
            self.app.update()
            self.app.draw()
            pyxel.flip()

    def key(self, k):
        pyxel.set_btn(k, True)
        self.step()
        pyxel.set_btn(k, False)
        self.step()

    def click(self, x, y):
        pyxel.set_mouse_pos(x, y)
        self.key(pyxel.MOUSE_BUTTON_LEFT)

    def until(self, ok, limit=4000):
        for _ in range(limit):
            if ok():
                return
            self.step()
        raise AssertionError("時間内に終わりません")

    def shot(self, name):
        if SHOTS:
            pyxel.screenshot(f"{SHOTS}/{name}", 2)


@pytest.fixture(scope="module")
def ui():
    return Driver()


def test_first_launch():
    """初回は音声を選んだあと、チュートリアルで BO1 が始まる。"""
    driver = Driver()
    driver.box.chosen = ""
    app = App(Local(driver.api, driver.loop), f"{ROOT}/site/", headless=True)
    driver.app = app
    driver.until(lambda: app.maps and app.gate == "audio")
    assert not app.audio.on
    driver.click(376, 180)  # 音声 切
    assert app.gate == "title" and not app.audio.on and not app.voice
    driver.until(lambda: app.teams)
    driver.click(320, 214)  # チュートリアル
    driver.until(lambda: app.screen == "watch" and app.play)
    assert app.choice["target"] == 1 and app.play.rec["series"]["target"] == 1
    again = App(Local(driver.api, driver.loop), f"{ROOT}/site/", headless=True)
    driver.app = again
    driver.until(lambda: again.maps)
    assert again.gate == "" and again.screen == "setup"


def test_setup(ui):
    app = ui.app
    ui.shot("setup")
    ui.click(16 + 80 * 2 + 30, 42 + 20)
    assert app.choice["map"] == app.maps[2]["id"]
    ui.click(440, 58 + 19 + 8)  # 赤を2番目のチームに
    assert app.choice["red"] == "t2"
    y = 66 + len(app.teams["front"]) * 19 + 47 + 8
    ui.click(424 + 136 + 30, y)
    assert app.choice["respawns"] == 0
    ui.shot("setup-none")
    ui.click(424 + 68 + 30, y)
    assert app.choice["respawns"] == 1
    ui.shot("setup-limited")
    ui.click(424 + 40, y)
    assert app.choice["respawns"] is None


def test_series(ui):
    """BO5(3ラウンド先取)を、決着まで見る。"""
    app = ui.app
    ui.click(520, 336)
    assert app.screen == "watch" and app.play.live
    rounds, first = 1, app.play
    for i in range(11):  # 開始の演出の間、試合は進まない
        ui.step(5)
        ui.shot(f"intro{i + 1:02}")
        assert app.intro is not None and first.t == 0 and app.audio.track == ""
    ui.until(lambda: app.intro is None, 15)
    assert app.net.said == ["赤、挟撃！青、包囲！", "先に3つ取った方の勝ちだ！"]
    ui.step(25)
    assert app.audio.track == "battle1"
    ui.shot("watch")
    # 初めて見る試合では、見た所より先へは飛べない
    seen = first.seen
    first.seek(999)
    assert first.t == pytest.approx(seen)
    assert all(line <= first.t for line in [first.rec["lines"][first.line][0]])
    ui.key(pyxel.KEY_4)
    assert first.speed == 4
    ui.key(pyxel.KEY_SPACE)
    t = first.t
    ui.step(5)
    assert first.paused and first.t == t
    ui.shot("paused")
    ui.key(pyxel.KEY_SPACE)
    while not app.over:
        play = app.play
        ui.until(lambda: app.intro is None, 70)
        ui.until(lambda: play.over)
        for i in range(12 if rounds < 3 or app.champion() else 1):
            ui.shot(f"finish{rounds}-{i + 1:02}")
            ui.step(3)
        assert app.audio.track == ("victory" if app.champion() else "break" if app.reading() else "")
        if not app.over:
            if rounds == 1:  # 統計は待たずに閉じられる
                assert app.reading() and app.rest > 3
                ui.key(pyxel.KEY_SPACE)
                ui.step(3)
                assert app.play is not play
            elif rounds == 2:  # 統計を見ている間に、決着の実況に続けて一言話し終える
                ui.until(lambda: app.remarks, 80)
                text = app.remarks[False][0]
                assert app.net.said[-1] == text and app.remarking() and app.audio.track == "break"
                ui.step(12)
                ui.shot("remark")
                ui.until(lambda: not app.remarking(), 60)
                assert app.play is play and app.rest > 0
            ui.until(lambda: app.play is not play, 130)
            assert not app.remarks
            rounds += 1
            assert app.play.rec["series"]["round"] == rounds
            assert app.play.speed == 4
    assert max(app.play.wins()) == 3
    ui.until(app.reading, 80)
    ui.until(lambda: app.remarks, 80)
    ui.step(12)
    ui.shot("stats-total")
    assert app.remarks[True][0].startswith("この試合、") and app.audio.track == "victory"
    assert len(app.rounds) == rounds and app.summed is None
    ui.click(120, 284)  # このラウンドだけの統計に替える
    ui.step()
    ui.step(12)
    ui.shot("stats-last")
    said = len(app.net.said)
    assert app.remarks[False][0] == app.net.said[-1]
    app.summed = None  # 一度聞いた一言は、表示を戻しても繰り返さない
    ui.step(3)
    assert len(app.net.said) == said
    app.summed = False
    assert app.summed is False
    assert len(ui.box.recs) == rounds
    assert app.net.said, "実況が読み上げられていない"
    # ラウンドの合間に、練習で勝った装備へ持ち替えている
    guns = [t["guns"] for t in app.play.rec["teams"]]
    assert guns[0].count(2) >= 2 and guns[1].count(0) >= 2
    ui.click(605, 350)  # 勝利が決まったあとの「戻る」
    assert app.screen == "setup" and app.play is None


def test_choice_is_kept(ui):
    """ページを読み込み直しても、前回の試合の設定が選ばれている。"""
    box = Box()
    api = Api(Store(box), ui.api.coach)

    def ask(*args):
        good, value = ui.loop.run_until_complete(api.handle(*args))
        assert good
        return value

    def reopen():
        app = App.__new__(App)
        app.teams, app.net, app.choice, app.gate = None, ui.app.net, {"map": "", "red": "", "blue": "", "target": 3, "respawns": None, "orders": False}, ""
        app.audio, app.voice = type("Audio", (), {"on": False})(), False
        app.on_home(ask("GET", "home"))
        app.on_teams(ask("GET", "teams"))
        return app.choice

    want = {"map": "quarry", "red": "t3", "blue": "t1", "target": 2, "respawns": 1, "orders": True}
    assert reopen()["respawns"] is None and reopen()["orders"] is False
    ask("POST", "match", want)
    ask("POST", "stop", {})
    assert reopen() == want
    api.store.choose(want | {"map": "なくなったマップ", "red": "t9"})
    assert reopen()["map"] == "crossroads"
    box.chosen = "こわれた値"
    assert reopen()["map"] == "crossroads"


def test_replay(ui):
    app = ui.app
    if app.screen == "watch":
        ui.click(350, 200)  # 何もない所
        app.leave()
    assert app.screen == "setup"
    ui.click(520, 18)
    assert app.screen == "replays"
    ui.step(2)
    ui.shot("replays")
    ui.click(250, 50)
    ui.step()
    assert app.screen == "watch" and not app.play.live
    assert app.intro is not None
    ui.click(62 + 141, 350)  # シークバーに触れると、演出は飛ばされる
    assert app.intro is None
    assert app.play.t == pytest.approx(app.play.end / 2, abs=1)
    ui.key(pyxel.KEY_RIGHT)
    assert app.play.t == pytest.approx(app.play.end / 2 + 5, abs=1)
    ui.shot("replay")
    ui.key(pyxel.KEY_ESCAPE)
    assert app.screen == "replays"


def test_kill_sound(ui, monkeypatch):
    """撃破の瞬間に1度だけ鳴る。ヘッドショットは別の音。飛ばした区間の分や、停止中には鳴らない。"""
    app, heard = ui.app, []
    # 試合の中身が毎回変わると、ふつうの撃破が1つもないラウンド(約1%)に当たりうるので、種を決めておく
    front = Store(Box()).evolution["front"]
    s = Series("colosseum", 1, [Squad(t["id"], t["label"], t["genes"]) for t in front[:2]], seed=1)
    ui_run(s.next())
    app.show(json.loads(json.dumps(s.rec)), live=False)
    p = app.play
    assert app.screen == "watch" and not p.live
    monkeypatch.setattr(app.audio, "effect", heard.append)
    kills = p.rec["kills"]
    app.seek(p.end - 1e-3)
    ui.key(pyxel.KEY_SPACE)  # 停止
    app.seek(0)
    ui.step(5)
    assert heard == []
    ui.key(pyxel.KEY_SPACE)
    want = []
    while not p.over:
        a = p.t
        ui.step()
        if now := [head for t, _, _, head in kills if a < t <= p.t]:
            want.append("first" if a < kills[0][0] <= p.t else "melee" if any(a < t <= p.t for t, _, _ in p.rec["strikes"]) else "headshot" if any(now) else "kill")
    assert [x for x in heard if x in ("first", "kill", "headshot", "melee")] == want and "kill" in want and want.count("first") == 1
    app.leave()


def test_stop(ui):
    """途中でやめたラウンドは、保存しない。"""
    app = ui.app
    saved = len(ui.box.recs)
    ui.click(450, 18)
    ui.step()
    ui.click(520, 336)
    ui.step(3)
    ui.key(pyxel.KEY_SPACE)  # 演出を飛ばす。一時停止にはならない
    assert app.intro is None and not app.play.paused
    ui.step(20)
    ui.key(pyxel.KEY_ESCAPE)
    assert app.asking
    ui.shot("asking")
    t = app.play.t
    ui.step(5)
    assert app.play.t == t  # 確かめている間は進まない
    ui.key(pyxel.KEY_ESCAPE)
    assert not app.asking and app.screen == "watch"
    ui.key(pyxel.KEY_ESCAPE)
    ui.key(pyxel.KEY_RETURN)
    assert app.screen == "setup"
    assert len(ui.box.recs) == saved


def test_music(ui):
    """音楽は切り替えられ、実況が話している間は小さくなる。"""
    a = ui.app.audio
    assert a.track == "menu" and pyxel.play_pos(0)
    for talking, gain in ((False, sound.LOUD), (True, sound.SOFT)):
        for _ in range(40):
            a.duck(talking)
        assert pyxel.channels[0].gain == pytest.approx(gain, abs=0.001)
    ui.click(388, 18)
    ui.step(2)
    assert not a.on and a.track == "" and not pyxel.play_pos(0)
    ui.click(388, 18)
    ui.step(2)
    assert a.on and a.track == "menu" and pyxel.play_pos(0)
    for name in sound.TRACKS:  # つないでもチャンネルどうしがずれない
        assert len({round(sum(s.total_sec() for s in ch), 3) for ch in a.song(name)}) == 1
    for name in sound.EFFECTS:
        a.effect(name)


def test_check(ui):
    """あと5秒以内の支配で勝つチームだけを、王手とみなす。勝ちが決まった後は含めない。"""

    def left(red, blue):
        return show.checks([0, [0, 0], [red, blue], 0], 20)

    assert left(14.9, 0) == {} and left(15, 3) == {0: 5} and left(15.1, 18.95) == {0: 5, 1: 2}
    assert left(20, 19.95) == {1: 1}
    app = ui.app
    app.show(json.loads(next(iter(ui.box.recs.values()))), live=False)
    app.intro = None
    for name, control, zone, clock in (("hold5", [15.05, 8], 0, 0.1), ("hold2", [12, 18.5], 1, 0.1), ("stop", [16.2, 3], 2, 0.1), ("both", [17.3, 18.2], 2, 0.1)):
        app.play.seek(20)
        app.play.paused = True
        app.play.frame = [*app.play.frame[:2], control, zone, *app.play.frame[4:]]
        app.draw()
        ui.shot(f"check-{name}")
        pyxel.flip()
    app.leave()


def test_melee(ui, monkeypatch):
    """武器で殴ると、専用の音が鳴り、画面に軌跡が出る。殴る攻撃ができる前の記録も見られる。"""
    app, heard = ui.app, []
    front = Store(Box()).evolution["front"]
    for seed in range(40):
        s = Series("colosseum", 2, [Squad(t["id"], t["label"], t["genes"]) for t in front[:2]], seed=seed)
        ui_run(s.next())
        if len({t for t, _, _ in s.rec["strikes"]}) == len(s.rec["strikes"]) > 0 and s.rec["kills"][0][0] + 1 < s.rec["strikes"][0][0] < s.rec["frames"][-1][0] - 1:  # 相打ちでも、最初や最後の撃破でもない
            break
    rec = json.loads(json.dumps(s.rec))
    t, by, victim = rec["strikes"][0]
    assert [t, by, victim] in [k[:3] for k in rec["kills"]] and by // 5 != victim // 5
    monkeypatch.setattr(app.audio, "effect", heard.append)
    app.show(rec, live=False)
    app.intro = None
    p = app.play
    app.seek(t - 0.25)
    for i in range(8):
        ui.step()
        ui.shot(f"melee{i}")
    assert heard.count("melee") == 1
    p.seek(t + 0.1)
    assert p.swing(by) == pytest.approx(0.1 / 0.3, abs=0.01) and p.swing(victim) is None
    p.strikes = [[t, by, victim], [t, victim, by]]  # 相打ち
    app.draw()
    ui.shot("melee-both")
    pyxel.flip()
    del rec["strikes"]
    app.show(rec, live=False)
    app.play.seek(t + 0.1)
    app.draw()
    assert app.play.swing(by) is None
    app.leave()


def test_stats():
    """統計が、記録から数えた値と合っている。"""
    front = Store(Box()).evolution["front"]
    for seed in range(4):
        s = Series("forest", 2, [Squad(t["id"], t["label"], t["genes"]) for t in front[1:]], seed=seed)
        ui_run(s.next())
        rec = json.loads(json.dumps(s.rec))
        m = MAP["forest"]
        v = stats.count(rec, m["center"], m["radius"])
        who, team = v["who"], v["team"]
        assert sum(p["kills"] for p in who) == sum(p["downs"] for p in who) == len(rec["kills"])
        assert sum(p["melee"] for p in who) == len(rec["strikes"])
        assert sum(p["shots"] for p in who) == sum(len(f[4]) for f in rec["frames"]) and all(p["hits"] <= p["shots"] for p in who)
        assert [t["control"] for t in team] == rec["frames"][-1][2]
        for k in (0, 1):  # 倒した人数分の体力は、必ず削っている
            assert team[k]["damage"] >= 100 * sum(p["kills"] for p in who[k * 5 : k * 5 + 5])
        assert all(0 <= p["point"] <= v["time"] + 0.01 and 0 < p["run"] < 4.4 * v["time"] for p in who)
        shown = {label: words for label, _, words in stats.rows(v)}
        assert sum(int(x[:-1]) for x in shown["支配率"]) == 100
        twice = stats.total([v, v])
        assert twice["who"][3]["kills"] == who[3]["kills"] * 2 and stats.rows(twice)[0] == stats.rows(v)[0]
        said = [x[2] for x in rec["lines"] if x[0] >= rec["result"]["t"] - 0.01]
        best = stats.mvp(v)
        names = [n for t in rec["teams"] for n in t["names"]]
        if line := next((x for x in said if "キル" in x), None):  # 実況のMVPと同じ選手を選ぶ
            assert names[best] in line
    empty = {"frames": rec["frames"][:1], "kills": [], "zones": []}
    assert stats.mvp(stats.count(empty, m["center"], m["radius"])) is None and len(stats.rows(stats.count(empty, m["center"], m["radius"]))) == 10


def test_remark():
    """統計を見ながらの一言は、数えた値に合うことだけを言い、同じ試合ではなるべく別の話をする。"""
    names = list("あいうえおかきくけこ")

    def made(control=(20, 0), takes=(1, 0), **who):
        s = {"who": [dict.fromkeys(stats.PLAYER, 0) for _ in range(10)], "team": [dict.fromkeys(stats.SIDE, 0) | {"control": c, "takes": n} for c, n in zip(control, takes)], "time": 40, "order": []}
        for key, values in who.items():
            for i, n in values.items():
                s["who"][i][key] = n
        s["order"] = [i for i in range(10) for _ in range(s["who"][i]["kills"])]
        return s

    def kinds(s, winner=0):
        return set(stats.facts(s, winner))

    assert kinds(made(control=(0, 0))) == {"run"}
    assert kinds(made()) == {"run", "hold"}
    assert kinds(made(control=(12, 11), takes=(3, 2))) == {"run", "close", "trade"}
    s = made(kills={0: 1, 6: 3, 7: 2}, melee={6: 1}, heads={7: 2}, point={1: 8.4})
    assert kinds(s) == {"run", "hold", "upset", "ace", "melee", "heads", "point"} - {"ace"}  # 負けた側の一番はMVPなので、重ねて言わない
    assert "upset" not in kinds(s, None) and "upset" not in kinds(s, 1)
    assert kinds(made(kills={0: 4, 6: 2, 7: 2})) == {"run", "hold", "ace", "level"}
    assert stats.facts(made(shots={0: 50, 5: 50}, hits={0: 10, 5: 20}), 0)["aim"] == {"X": "青"}
    used = []
    texts = [stats.remark(s, names, 0, used, False) for _ in range(6)]
    assert len(set(used)) == 6 and "青のき" in texts[1] and "8秒" in " ".join(texts)
    stats.remark(s, names, 0, used, True)  # 使い切っても、言うことがなくならない
    assert "{" not in "".join(texts)


def test_first_blood(ui):
    """ラウンド最初の撃破だけを大きく見せる。同時に倒し合ったら、両方の名前を出す。撃破のない記録も見られる。"""
    app = ui.app
    front = Store(Box()).evolution["front"]
    s = Series("colosseum", 2, [Squad(t["id"], t["label"], t["genes"]) for t in front[:2]], seed=2)
    ui_run(s.next())
    rec = json.loads(json.dumps(s.rec))
    app.show(rec, live=False)
    app.intro = None
    p, t = app.play, rec["kills"][0][0]
    assert p.first[0] == rec["kills"][0]
    app.seek(t - 0.15)
    for i in range(24):
        ui.step()
        ui.shot(f"first{i:02}")
    one, other, back = [5.0, 1, 7, False], [5.0, 2, 8, False], [5.0, 7, 1, False]
    assert p.opening([one, other]) == [one] and p.opening([one, back]) == [one, back] and p.opening([]) == []
    p.first = [[t, 1, 7, False], [t, 7, 1, False]]
    p.seek(t + 0.6)
    app.draw()
    ui.shot("first-both")
    pyxel.flip()
    app.show(rec | {"kills": [], "strikes": []}, live=False)
    app.intro = None
    ui.step(3)
    app.leave()


def test_countdown(ui, monkeypatch):
    """残り10秒から秒読みをする。10秒前に知らせ、その後は1秒ごとに1度ずつ鳴る。飛ばした区間や、早い決着では鳴らない。"""
    app, heard = ui.app, []
    front = Store(Box()).evolution["front"]
    for seed in range(60):  # 時間切れまで続くラウンド
        s = Series("crossroads", 2, [Squad(t["id"], t["label"], t["genes"]) for t in front[:2]], seed=seed)
        ui_run(s.next())
        if s.rec["result"]["reason"] == "timeout":
            break
    rec = json.loads(json.dumps(s.rec))
    app.show(rec, live=False)
    app.intro = None
    p = app.play
    monkeypatch.setattr(app.audio, "effect", heard.append)
    app.seek(59)
    app.seek(49.5)
    assert heard == []
    for i in range(110):
        ui.step()
        if i < 30 or i % 10 == 2:
            ui.shot(f"count{i:03}")
    assert p.over and [x for x in heard if x in ("alarm", "tick", "tock")] == ["alarm", *["tick"] * 6, *["tock"] * 3]
    for name, control, zone in (("check", [16.2, 4], 0), ("draw", [3, 3], 2)):  # 王手と重なっても読める。支配時間が同じなら引き分け
        p.seek(54.3)
        p.paused = True
        p.frame = [*p.frame[:2], control, zone, *p.frame[4:]]
        app.draw()
        ui.shot(f"count-{name}")
        pyxel.flip()
    app.leave()


def test_surge(ui, monkeypatch):
    """支配が合計10秒に達した瞬間に、そのチームの演出と音が1度だけ出る。飛ばした区間では鳴らない。"""
    app, heard = ui.app, []
    front = Store(Box()).evolution["front"]
    for seed in range(30):
        s = Series("warehouse", 2, [Squad(t["id"], t["label"], t["genes"]) for t in front[:2]], seed=seed)
        ui_run(s.next())
        if s.rec["result"]["t"] > 35:
            break
    rec = json.loads(json.dumps(s.rec))
    # 赤は8秒から18秒まで、青は20秒から31秒まで支配していたことにする
    for f in rec["frames"]:
        t = f[0]
        f[2], f[3] = [max(0, min(10.4, t - 8)), max(0, min(11, t - 20))], 0 if 8 <= t < 18.4 else 1 if 20 <= t < 31 else 2
    app.show(rec, live=False)
    app.intro = None
    p = app.play
    assert p.end > 32 and [round(t, 1) for t in p.surged] == [18, 30]
    monkeypatch.setattr(app.audio, "effect", heard.append)
    times = []
    while p.t < 32:
        n = heard.count("surge")
        ui.step()
        if heard.count("surge") > n:
            times.append(p.t)
        if 17.9 < p.t < 20.2:
            ui.shot(f"surge-{p.t:.1f}")
    assert times == [pytest.approx(18, abs=0.2), pytest.approx(30, abs=0.2)]
    app.seek(5)
    app.seek(25)
    ui.step(3)
    assert heard.count("surge") == 2
    # 達した後の画面。支配中、止められている間、相手が王手の間
    for name, control, zone, at in (("after", [12.4, 3], 0, 25), ("stopped", [12.4, 3], 2, 25), ("rival", [16.2, 10], 1, 30.5)):
        p.seek(at)
        p.paused = True
        p.frame = [*p.frame[:2], control, zone, *p.frame[4:]]
        app.draw()
        ui.shot(f"surge-{name}")
        pyxel.flip()
    rec["frames"] = [[*f[:2], [0, 9.9], *f[3:]] for f in rec["frames"]]
    app.show(rec, live=False)
    assert not app.play.surges(-1)  # 10秒に届かなければ出ない
    app.leave()


def test_roster(ui):
    """復帰1回までの試合では、選手ごとの残りの命が、復帰や退場と合っている。"""
    front = Store(Box()).evolution["front"]
    s = Series("warehouse", 2, [Squad(t["id"], t["label"], t["genes"]) for t in front[:2]], seed=11, respawns=1)
    ui_run(s.next())
    app = ui.app
    app.show(json.loads(json.dumps(s.rec)), live=False)
    app.intro = None
    p, states = app.play, set()
    p.paused = True
    for k, f in enumerate(p.frames):
        p.seek(f[0] + 1e-4)
        for i, q in enumerate(p.frame[5]):
            alive = q[3] > 0
            states.add((alive, p.lives(i)))
            assert p.lives(i) in ((1, 2) if alive else (0,) if q[5] < 0 else (1,))
        if k % 40 == 0:
            app.draw()
            ui.shot(f"roster{k:03}")
            pyxel.flip()
    assert states == {(True, 2), (True, 1), (False, 1), (False, 0)}
    app.leave()


def test_no_revival(ui):
    """復帰なしの試合は、倒れたら退場。命は1つだけなので、ハートも、後がない印も出さない。"""
    front = Store(Box()).evolution["front"]
    s = Series("warehouse", 2, [Squad(t["id"], t["label"], t["genes"]) for t in front[:2]], seed=4, respawns=0)
    ui_run(s.next())
    app = ui.app
    app.show(json.loads(json.dumps(s.rec)), live=False)
    ui.step(12)
    ui.shot("none-intro")
    app.intro = None
    p = app.play
    p.paused = True
    for k, f in enumerate(p.frames):
        p.seek(f[0] + 1e-4)
        assert all(p.lives(i) == (q[3] > 0) and (q[3] > 0 or q[5] < 0) for i, q in enumerate(p.frame[5]))
        if k % 60 == 0:
            app.draw()
            ui.shot(f"none{k:03}")
            pyxel.flip()
    app.leave()


def test_short_goal(ui):
    """復帰なしの試合は10秒で勝つ。残り5秒から王手になり、「支配10秒」の演出は決着と重なるので出ない。以前の記録は20秒のまま見せる。"""
    app = ui.app
    front = Store(Box()).evolution["front"]
    for seed in range(40):
        s = Series("greenhouse", 1, [Squad(t["id"], t["label"], t["genes"]) for t in front[:2]], seed=seed, respawns=0)
        ui_run(s.next())
        if s.rec["result"]["reason"] == "control":
            break
    rec = json.loads(json.dumps(s.rec))
    assert rec["goal"] == 10 and rec["result"]["detail"] == "拠点を10秒支配" and max(rec["frames"][-1][2]) == 10
    app.show(rec, live=False)
    app.intro = None
    p = app.play
    p.paused = True
    assert p.goal == 10 and not p.surges(-1) and p.surged == [math.inf] * 2
    for sec in (3, 6, 9):
        p.seek(next(f[0] for f in p.frames if max(f[2]) >= sec) + 1e-4)
        assert bool(show.checks(p.frame, p.goal)) == (sec > 4)
        app.draw()
        ui.shot(f"goal{sec}")
        pyxel.flip()
    del rec["goal"]
    app.show(rec, live=False)
    assert app.play.goal == 20
    app.leave()


def test_linger(ui, monkeypatch):
    """撃破でラウンドが終わったら、その瞬間を0.2秒見せてから決着の演出に入る。拠点の支配で終わったときは、すぐに入る。"""
    app = ui.app
    front = Store(Box()).evolution["front"]
    heard, seen = [], set()
    monkeypatch.setattr(app.audio, "effect", heard.append)
    for seed in range(20):
        s = Series("greenhouse", 1, [Squad(t["id"], t["label"], t["genes"]) for t in front[:2]], seed=seed, respawns=0)
        ui_run(s.next())
        rec = json.loads(json.dumps(s.rec))
        if (reason := rec["result"]["reason"]) in seen or reason == "timeout" or rec["result"]["winner"] == "draw":
            continue
        app.show(rec, live=False)
        app.intro = None
        p = app.play
        app.seek(p.end - 0.05)
        last = next(x for x in rec["lines"] if x[0] >= p.end)[2]
        heard.clear()
        while not p.over:
            ui.step()
        for k in range(2 if reason == "wipe" else 0):  # 0.1秒ずつ、2回
            assert not p.ended and "crash" not in heard and max(p.wins()) == 0 and p.caption != last
            assert p.scene == pytest.approx(p.end + k * 0.1) and app.audio.track
            ui.shot(f"linger{k}")
            ui.step()
        assert p.ended and "crash" in heard and max(p.wins()) == 1 and p.caption == last
        ui.shot(f"linger-{reason}")
        seen.add(reason)
    assert seen == {"wipe", "control"}
    app.leave()


def test_zoom(ui):
    """立っているのが4人以下になったら、全員が映ったまま地図が拡大する。人数が戻れば、元の大きさに戻る。"""
    app = ui.app
    front = Store(Box()).evolution["front"]
    seen = 0
    for seed in range(12):
        s = Series("crossroads", 1, [Squad(t["id"], t["label"], t["genes"]) for t in front[:2]], seed=seed, respawns=0)
        ui_run(s.next())
        rec = json.loads(json.dumps(s.rec))
        few = [f[0] for f in rec["frames"] if 0 < sum(p[3] > 0 for p in f[5]) <= 4]
        if len(few) < 25:
            continue
        app.show(rec, live=False)
        app.intro = None
        p = app.play
        app.seek(max(0, few[0] - 1))
        ui.step()
        field = app.fields["crossroads"]
        assert field.zoom == 1 and field.at((0, 0)) == (field.x, field.y)
        k = 0
        while not p.over:
            ui.step()
            live = [p.spots[i] for i, q in enumerate(p.frame[5]) if q[3] > 0]
            if live and p.t > few[0] + 1:
                ui.shot(f"zoom{seen}-{k:03}")
                k += 1
                assert 1 < field.zoom <= 2.5
                for x, y in map(field.at, live):
                    assert field.x + 8 < x < field.x + 69 * 7 - 8 and field.y + 8 < y < field.y + 43 * 7 - 8
        app.seek(0)
        ui.step(60)
        assert field.zoom == 1 and field.at((69, 43)) == (field.x + 69 * 7, field.y + 43 * 7)
        seen += 1
        if seen == 2:
            break
    assert seen == 2
    app.leave()


def test_guns(ui):
    """銃は一覧と開始の演出に出る。銃ができる前の記録は、全員が中距離として見られる。"""
    front = Store(Box()).evolution["front"]
    s = Series("colosseum", 2, [Squad(t["id"], t["label"], t["genes"]) for t in front[:2]], seed=5)
    app = ui.app
    for k, guns in enumerate([None, [(0, 2, 2, 0, 1), (2, 2, 0, 1, 0)]]):
        ui_run(s.next())
        if guns:
            s.round -= 1
            s.drills[-1].guns = guns
            ui_run(s.next())
        app.show(json.loads(json.dumps(s.rec)), live=False)
        assert app.play.guns == [g for side in s.guns for g in side]
        for i in range(12):
            ui.step(5)
            ui.shot(f"guns{k}-intro{i:02}")
        app.intro = None
        for i in range(6):
            ui.step(9)
            ui.shot(f"guns{k}-play{i}")
    assert len(app.play.swapped) > 5
    rec = json.loads(json.dumps(s.rec))
    for t in rec["teams"]:
        del t["guns"], t["swaps"]
    app.show(rec, live=False)
    assert app.play.guns == [1] * 10
    ui.step(5)
    app.leave()


def test_hype():
    """ラウンド前の煽りは、勝ち星と合っていて、画面に収まる。"""

    def say(target, n, *wins):
        return words.hype({"series": {"target": target, "round": n, "wins": list(wins)}})

    assert "一発勝負" in say(1, 1, 0, 0)
    assert "互角" in say(3, 3, 1, 1) and "最終決戦" in say(3, 5, 2, 2)
    assert say(3, 4, 1, 2) == "青、マッチポイント！赤はもう後がない！"
    assert say(5, 4, 1, 2) == "青が2対1でリード！赤、巻き返せるか！"


def test_guide(ui, monkeypatch):
    """ルール説明の4ページを開く。文字は画面からも、枠からもはみ出さない。"""
    app = ui.app
    ui.click(590, 18)
    assert app.screen == "guide"
    wrote, text = [], app.ui.text

    def spy(x, y, s, color="text", size=10, align=0, shade=False):
        w = text(x, y, s, color, size, align, shade)
        wrote.append((x - w * align, y, w, s))
        return w

    monkeypatch.setattr(app.ui, "text", spy)
    for i, (label, _) in enumerate(guide.PAGES):
        ui.click(16 + i * 100 + 40, 46)
        assert app.page == i
        wrote.clear()
        ui.step()
        assert len(wrote) > 20
        assert all(x >= 0 and x + w <= 632 and y + 10 <= 350 for x, y, w, _ in wrote), label
        ui.shot(f"guide{i + 1}")


def test_orders(ui, monkeypatch):
    """赤への指示。書いている間は試合が止まり、伝えると続きから変わる。指示なしの試合とリプレイでは出せない。"""
    app = ui.app
    app.go("setup")
    ui.step(2)
    ui.click(424 + 104 + 49 + 20, 302)
    assert app.choice["orders"] is True
    app.choice |= {"map": "colosseum", "target": 2, "respawns": 1}
    ui.shot("orders-setup")
    ui.click(520, 336)
    ui.key(pyxel.KEY_SPACE)
    ui.step(60)
    p, before = app.play, app.play.rec
    ui.click(320, 350)
    assert app.writing and app.net.opened == 1
    t = p.t
    ui.step(20)
    ui.key(pyxel.KEY_SPACE)  # 書いている間のキーは、ゲームに効かない
    assert p.t == t and not p.paused
    ui.shot("orders-writing")
    app.net.wrote = {}  # やめる
    ui.step()
    assert not app.writing and p.rec is before

    async def nokey(text):
        return {"error": "サーバーにAPIキーがありません"}

    monkeypatch.setattr(Jev, "ask", nokey, raising=False)
    ui.key(pyxel.KEY_T)
    app.net.wrote = {"text": "攻めろ"}
    ui.step(2)
    assert not app.writing and "APIキー" in app.notice and p.rec is before
    ui.shot("orders-nokey")
    ui.key(pyxel.KEY_T)

    async def interpret(text):
        return {"攻めろ": [0, 0, 2, -1.5, 0], "広がれ": [1, 0, 0, 0, 0]}[text]

    monkeypatch.setattr("go_bullet.orders.interpret", interpret)
    app.net.wrote = {"text": "攻めろ"}
    ui.step(3)
    assert not app.writing and app.notice == "" and p.rec is not before and app.dials == [0, 0, 2, -1.5, 0]
    assert p.t >= t
    ui.shot("orders-told")
    ui.key(pyxel.KEY_T)
    app.net.wrote = {"reset": True}
    ui.step(3)
    import watch

    assert watch.reply(app) == "作戦をリセットしました"
    app.told -= 3
    assert watch.reply(app) == ""
    assert app.dials == [0] * 5 and len(p.rec["orders"]) == 2
    ui.key(pyxel.KEY_T)
    app.net.wrote = {"text": "攻めろ"}
    ui.step(3)
    assert watch.reply(app) == "作戦を反映しました"
    ui.shot("orders-reply")
    ui.key(pyxel.KEY_4)
    ui.until(lambda: app.reading() and app.rest)
    ui.step(5)
    ui.shot("orders-break")
    rest = app.rest
    ui.key(pyxel.KEY_T)
    assert app.writing and app.net.opened == 6
    ui.step(30)
    assert app.rest == pytest.approx(rest, abs=0.3)  # 書いている間は、次のラウンドへ進まない
    app.net.wrote = {"text": "広がれ"}
    ui.step(3)
    ui.shot("orders-break")
    shown = p.rec
    assert app.dials == [1, 0, 0, 0, 0] and p.rec is shown
    ui.until(lambda: app.play is not p)
    assert app.play.rec["orders"] == [[0.0, "広がれ", [1, 0, 0, 0, 0]]]
    app.leave()
    app.choice["orders"] = False
    ui.step(2)
    ui.click(520, 336)
    ui.key(pyxel.KEY_T)
    assert not app.writing and "orders" not in app.play.rec
    app.leave()
