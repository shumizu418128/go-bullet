"""観戦の画面。左右の得点欄、字幕、操作の列、決着の後の統計。地図は field.py、演出は show.py が描く。"""

import math

import pyxel
import show
import stats
from field import GUN_H, GUN_NAMES, GUN_W, HOLE, Field, S
from playback import SURGE, TYPING, Playback
from ui import BIG, GUN, MID, SMALL, TEAM, C, H, W
from words import best_of, verdict

SPEEDS = [0.5, 1, 2, 4]
SIDE = (W - 69 * S) // 2  # 地図の左右にある得点欄の幅
BAR = 43 * S  # 地図の下端


def clock(t: float) -> str:
    """残り秒数を「分:秒」にする。"""
    t = max(0, math.ceil(t))
    return f"{t // 60}:{t % 60:02}"


def heart(x: int, y: int, color: str, full: bool) -> None:
    """残りの命を表す、8ドット幅のハート。使った分は輪郭だけにする。"""
    for k, (a, b) in enumerate(((1, 2), (0, 7), (0, 7), (1, 6), (2, 5), (3, 4))):
        if k == 0:
            pyxel.rect(x + 1, y, 2, 1, C[color if full else "edge"])
            pyxel.rect(x + 5, y, 2, 1, C[color if full else "edge"])
        elif full:
            pyxel.rect(x + a, y + k, b - a + 1, 1, C[color])
        else:
            pyxel.pset(x + a, y + k, C["edge"])
            pyxel.pset(x + b, y + k, C["edge"])


def watch(app) -> None:
    ui, p, rec = app.ui, app.play, app.play.rec
    if rec["map"] not in app.fields:
        app.fields[rec["map"]] = Field(next(m for m in app.maps if m["id"] == rec["map"]), ui, SIDE, 0)
    field = app.fields[rec["map"]]
    if p.ended:
        pyxel.camera(*show.shake(p.after))
    field.draw(p)
    if not p.over:  # 最後の撃破を見せている間は、もう決まった勝敗と食い違うので、秒読みや王手は出さない
        base = SIDE, W - SIDE * 2, field.at(field.m["center"]), field.m["radius"] * S * field.zoom
        show.surge(ui, p.frame, [p.t - t for t in p.surged], SURGE, p.clock, *base)
        if p.first:
            show.first_blood(ui, field.bodies, field.graves, p.names, p.first, p.t - p.first[0][0], *base[:2], field.at(p.spots[p.first[0][2]]))
        show.countdown(ui, p.frame[2], p.rec["duration"] - p.t, *base[:2])
        show.check(ui, p.frame, p.goal, p.t - p.frame[0], p.clock, *base)
    for s in (0, 1):
        side(app, s)
    pyxel.camera()
    # 残り時間とラウンド
    left = rec["duration"] - p.frame[0]
    ui.window(W / 2 - 52, -3, 104, 21, "edge")
    ui.text(W / 2 - 44, 3, f"第{rec['series']['round']}ラウンド", "dim")
    ui.text(W / 2 + 44, 2, clock(left), "gold" if left <= 10 else "text", MID, 1)
    if app.intro is None and not app.reading():
        answer(app)
    caption(app)
    controls(app)
    if app.play is None:  # 「戻る」は描画の途中で観戦をやめるので、決着の演出は続けない
        return
    if app.writing:
        banner(app, [("作戦会議中", "gold", BIG), ("赤への指示を決めています", "dim", SMALL)])
    elif app.asking:
        ask(app)
    elif app.intro is not None:
        show.intro(ui, field.bodies, app.guns, rec, field.m["name"], max(0, app.intro))
    elif p.ended:
        result(app, field)
    elif p.paused:
        banner(app, [("一時停止中", "text", BIG)])


def side(app, s: int) -> None:
    """得点欄。勝ち星と、拠点を支配した秒数。"""
    ui, p, team = app.ui, app.play, app.play.rec["teams"][s]
    x, mid = s * (W - SIDE), s * (W - SIDE) + SIDE // 2
    holding, sec = p.frame[3] == s, p.frame[2][s]
    pyxel.rect(x, 0, SIDE, BAR, C["panel"])
    ui.text(mid, 6, "赤" if s == 0 else "青", TEAM[s], BIG, 0.5)
    ui.text(mid, 36, team["label"], "text", MID, 0.5)
    target, wins = p.rec["series"]["target"], p.wins()[s]
    for i in range(target):  # 勝ち星は菱形
        cx, on = int(mid + (i - (target - 1) / 2) * 13), i < wins
        for d in range(5):
            pyxel.line(cx - 4 + d, 59 - d, cx + 4 - d, 59 - d, C[TEAM[s] if on else "raise"])
            pyxel.line(cx - 4 + d, 59 + d, cx + 4 - d, 59 + d, C[TEAM[s] if on else "raise"])
    limited = p.rec.get("respawns") is not None
    if not limited:
        ui.text(mid, 68, f"{best_of(target)} 復帰無限", "dim", align=0.5)
    else:  # まだ退場していない人数
        n = sum(q[5] >= 0 for q in p.frame[5][s * 5 : s * 5 + 5])
        ui.text(mid, 68, f"残り{n}人", "gold" if n <= 2 else "text", align=0.5)
    roster(app, s, x + (0 if s == 0 else SIDE - 42), limited)
    near = show.checks(p.frame, p.goal).get(s)
    gauge(p, s, mid + (20 if s == 0 else -20), near)  # 外側に選手の一覧を置くので、内側へ寄せる
    ui.text(mid, 270, f"{sec:.1f}秒", TEAM[s] if holding else "text", MID, 0.5)
    ui.text(mid, 285, f"あと{near}秒！" if near else "支配中" if holding else f"{p.goal}秒で勝ち", "gold" if holding or near else "dim", align=0.5)


def gauge(p: Playback, s: int, mid: int, near: int | None) -> None:
    """支配時間のゲージ。1目盛りが1秒で、全部点くとラウンドを取る。全体の高さは、必要な秒数によらず同じ。"""
    holding, sec, goal = p.frame[3] == s, p.frame[2][s], p.goal
    step, full = 180 // goal, math.floor(sec + 1e-6)  # 1目盛りの高さと、点いた数
    pyxel.rect(mid - 14, 84, 28, 183, C["black"])
    for k in range(goal):
        lit = k < full
        blink = holding and k == full and p.clock % 0.4 < 0.2  # 次に点く目盛りは点滅する
        y = 86 + (goal - 1 - k) * step
        pyxel.rect(mid - 12, y, 24, step - 1, C[TEAM[s] if lit or blink else "raise"])
        if lit:
            pyxel.line(mid - 12, y, mid + 11, y, C["text"])
    if sec >= SURGE - 1e-6 and not near and not p.ended:  # 10秒を超えたら枠が付き、支配している間は火の粉が上がる
        pyxel.rectb(mid - 16, 82, 32, 187, C[TEAM[s]])
        if holding:
            show.sparks(p.clock, mid - 12, 24, 86 + (goal - full) * step, TEAM[s])
    if near:  # 王手のチームは、ゲージを光る枠で囲む
        for d in (0, 1) if holding and p.clock % 0.5 < 0.3 else (0,):
            pyxel.rectb(mid - 16 - d, 82 - d, 32 + d * 2, 187 + d * 2, C["gold"])


def roster(app, s: int, x: int, limited: bool) -> None:
    """選手ごとの銃と状況。復帰待ちの間は秒数を出す。復帰が残っているかもしれない試合では、残りの命をハートで表す。退場したら墓標を出す。"""
    ui, p, field = app.ui, app.play, app.fields[app.play.rec["map"]]
    hearts = p.rec["respawns"] + 1 if limited and p.rec["respawns"] else 0  # 復帰なしなら全員が1つなので、出さない
    for n in range(5):
        i, y = s * 5 + n, 84 + n * 37
        q, left, gun = p.frame[5][i], p.lives(i) if limited else 9, p.guns[i]
        fresh = i in p.swapped and p.t < 8 and p.clock % 0.5 < 0.3  # 持ち替えた直後は光る
        alive, out = q[3] > 0, q[3] <= 0 and q[5] < 0
        pyxel.rect(x + 2, y, 38, 34, C["black" if out else "raise" if alive else "back"])
        if fresh or (alive and hearts and left == 1):  # 持ち替えたか、もう後がない
            pyxel.rectb(x + 2, y, 38, 34, C["gold"])
        ui.text(x + 21, y + 3, p.names[i], "edge" if out else "text" if alive else "dim", align=0.5)
        if out:
            pyxel.blt(x + 5, y + 20, field.graves[s], 0, 0, 7, 7, C["floor"])
            ui.text(x + 26, y + 19, "退場", "dim", align=0.5)
        elif alive:
            pyxel.blt(x + (10 if hearts else 4), y + (14 if hearts else 19), app.guns[gun], 0, 0, GUN_W, GUN_H, HOLE)
            if not hearts:
                ui.text(x + 33, y + 19, GUN_NAMES[gun][0], GUN[gun], align=0.5)
            for k in range(hearts):
                heart(x + 12 + k * 10, y + 26, "raise" if k >= left else "gold" if left == 1 else TEAM[s], k < left)
        else:
            pyxel.blt(x + 5, y + 20, field.graves[s], 0, 0, 7, 7, C["floor"])
            ui.text(x + 26, y + 19, f"{math.ceil(q[5])}秒", TEAM[s], align=0.5)


def answer(app) -> None:
    """赤への指示の返事。通ったことは3秒だけ出し、通らなかったときは理由を出す。"""
    if "orders" in app.play.rec and (words := app.notice or reply(app)):
        app.ui.text(SIDE + 5, BAR - 14, words, "gold", shade=True)


def reply(app) -> str:
    if app.last - app.told >= 3:
        return ""
    return "作戦を反映しました" if any(app.dials) else "作戦をリセットしました"


def caption(app) -> None:
    """実況の字幕。1文字ずつ現れる。チームと選手の名前に色を付ける。"""
    ui, p = app.ui, app.play
    ui.window(4, BAR + 1, W - 8, 36)
    s, rest = ("", 0) if app.intro is not None else (p.caption, p.letters)
    if p.over and (said := app.remarks.get(app.whole())):
        s, rest = said[0], int((p.clock - said[1]) * TYPING) + 1
    size = BIG if ui.width(s, BIG) <= W - 24 else MID  # 長い文は小さくして1行に収める
    x, y = W / 2 - ui.width(s, size) / 2, BAR + (6 if size == BIG else 13)
    for part in filter(None, p.called.split(s)):
        color = "white"
        if p.called.fullmatch(part):
            color = {"赤": "red", "青": "blue"}.get(part[0]) or TEAM[p.names.index(part) // 5]
        x += ui.text(x, y, part[:rest], color, size)
        rest = max(0, rest - len(part))


def controls(app) -> None:
    ui, p, y = app.ui, app.play, H - 18
    if ui.button(4, y, 50, 16, "再生" if p.paused or (p.over and not p.live) else "一時停止", enabled=not (p.live and p.over)):
        app.toggle()
    # シークバー。初めて見る試合では、見た所までしか出さない
    x, w = 62, 234 if "orders" in p.rec and p.live else 282
    if w < 282 and ui.button(300, y, 46, 16, "指示", on=app.can_order(), enabled=app.can_order()):
        app.write()
    total = p.rec["duration"] if p.live else p.end
    shown = p.seen if p.live else p.end
    pyxel.rect(x, y + 7, w, 4, C["raise"])
    zones = [z for z in p.rec["zones"] if z[0] <= shown]
    for (t, z), after in zip(zones, [z[0] for z in zones[1:]] + [shown]):
        if z >= 0:
            pyxel.rect(x + w * t / total, y + 7, max(1, w * (after - t) / total), 4, C[("red_dark", "blue_dark", "gold_dark")[z]])
    for t, killer, _, _ in p.rec["kills"]:
        if t <= shown:
            pyxel.rect(x + w * t / total, y + 2, 1, 4, C[TEAM[killer // 5]])
    pyxel.rect(x + w * p.t / total - 1, y + 4, 3, 10, C["white"])
    if app.rest is None and ui.hit(x, y, w, 16):
        app.seek((pyxel.mouse_x - x) / w * total)
    for i, v in enumerate(SPEEDS):
        if ui.button(350 + i * 31, y, 30, 16, f"{v:g}倍", on=p.speed == v):
            p.speed = v
    app.music_button(476, y, 46, 16)
    if ui.button(525, y, 46, 16, "音声 入" if app.voice else "音声 切", on=app.voice, enabled=app.net.speaks()):
        app.mute()
    if ui.button(574, y, 62, 16, "試合を中止" if p.live and not app.over else "戻る"):
        if p.live and not app.over:
            app.asking = True
        else:
            app.leave()


def banner(app, rows: list[tuple[str, str, int]], extra: int = 0) -> int:
    """地図の中央に出す知らせ。ボタンを置く高さを返す。"""
    w = max(170, max(app.ui.width(s, size) for s, _, size in rows) + 32)
    h = sum(size + 7 for _, _, size in rows) + 15 + extra
    x, y = W // 2 - w // 2, BAR // 2 - h // 2
    app.ui.window(x, y, w, h)
    y += 10
    for s, color, size in rows:
        app.ui.text(W / 2, y, s, color, size, 0.5)
        y += size + 7
    return int(y)


def result(app, field: Field) -> None:
    """決着の演出の後に、統計を出す。試合の勝者が決まったときは、しばらく祝ってから。"""
    ui, p, wins = app.ui, app.play, app.play.wins()
    done = not p.live or app.over
    if not app.reading():
        show.finish(ui, field.bodies, p.rec, wins, p.after)
        if app.champion() and done and p.after > show.SLAM + 1:
            if ui.button(W / 2 - 114, BAR - 60, 72, 18, "統計を見る"):
                app.opened = p.clock
            next_buttons(app, W / 2 - 36, BAR - 60)
        return
    if app.opened is None:
        app.opened = p.clock
    q, r, x, w = p.rec["series"], p.rec["result"], SIDE + 6, W - SIDE * 2 - 12
    if p.stats is None:
        p.stats = stats.count(p.rec, field.m["center"], field.m["radius"])
        if p.live:
            app.rounds.append(p.stats)
    both = app.whole()
    app.remark(both)
    text = verdict(r["winner"])[0]
    if r["winner"] != "draw" and q["target"] > 1 and not app.champion():
        text = f"{text[0]}がラウンドを取った"
    title = f"試合全体の統計({q['round']}ラウンドの合計)" if both else f"第{q['round']}ラウンドの統計"
    stats.board(ui, stats.total(app.rounds) if both else p.stats, p.names, title, wins, text if both else f"{text}  {r['detail']}", p.clock - app.opened, x, w)
    if app.complete():
        for k, label in enumerate(("このラウンド", "試合全体")):
            if ui.button(x + 8 + k * 68, 275, 66, 18, label, on=both == bool(k)):
                app.summed = bool(k)
    if app.notice:
        ui.text(W / 2, 279, app.notice, "gold", align=0.5)
    elif words := reply(app):
        ui.text(x + 210, 279, words, "gold", align=0.5)
    if done:
        next_buttons(app, x + w - 158, 275)
    elif app.rest is not None:
        label = f"次のラウンドへ({math.ceil(app.rest)}秒)" if app.rest > 0 else "準備中"
        if ui.button(x + w - 120, 275, 112, 18, label, on=True, enabled=app.rest > 0):
            app.hurry()


def next_buttons(app, x: float, y: int) -> None:
    if app.ui.button(x, y, 72, 18, "もう一度見る"):
        app.seek(0)
        app.play.paused = False
    if app.ui.button(x + 78, y, 72, 18, "ホームへ戻る" if app.play.live else "一覧へ戻る", on=True):
        app.leave()


def ask(app) -> None:
    y = banner(app, [("試合を中止しますか", "text", BIG), ("途中のラウンドは保存されません", "dim", SMALL)], 22)
    if app.ui.button(W / 2 - 75, y, 72, 18, "中止する"):
        app.leave()
    elif app.ui.button(W / 2 + 3, y, 72, 18, "続ける", on=True):
        app.asking = False
