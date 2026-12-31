"""ラウンドの開始、最初の撃破、支配10秒、王手、残り10秒、決着の演出。どれも経過秒数だけから描くので、途中の状態は持たない。

目に負担をかけないよう、画面全体の閃光は1つの場面で1回だけにしている。
"""

import math

import pyxel
from effects import (
    BOTTOM,
    confetti,
    ease,
    fireworks,
    flash,
    noise,
    rays,
    shade,
    slam,
    squad,
    streaks,
    ticker,
)
from field import GUN_H, GUN_NAMES, GUN_W, HOLE
from ui import DARK, GUN, LAND, MID, TEAM, C, Ui, W
from words import MOTTO, SIDES, best_of, hype, is_climax, revival

MX, MY = W // 2, BOTTOM // 2
VERSUS = 3.0  # 第1ラウンドだけに出す、両チームの紹介
CALL = 3.0  # 毎ラウンドの煽りと開戦の合図
GO = 1.9  # そのうち「開戦！！」が出る時刻
SLAM = 0.9  # 「決着！！」を見せる時間
RESULT = 2.6  # ラウンドの勝敗を大きく見せ、詳しい結果に替わるまで
LAST = 10  # 残り何秒から、時間切れの秒読みを出すか
CHECK = 5  # 支配があと何秒になったら「王手」とみなすか
BLOOD = 2.0  # ラウンド最初の撃破を見せる長さ
BURST = 1.8  # 支配が10秒に達した瞬間の演出の長さ


def length(rec: dict) -> float:
    """開始の演出の長さ。"""
    return CALL + (VERSUS if rec["series"]["round"] == 1 else 0)


def cues(rec: dict) -> list[tuple[float, str]]:
    """開始の演出に合わせて鳴らす効果音。"""
    a = length(rec) - CALL
    first = [(0, "whoosh"), (0.45, "crash")] if a else []
    return [*first, (a + 0.1, "drum"), (a + GO, "start")]


# ---------- 開始 ----------
def intro(ui: Ui, bodies: list, guns: list, rec: dict, place: str, t: float) -> None:
    pyxel.clip(0, 0, W, BOTTOM)
    first = length(rec) - CALL
    if t >= first - 0.35:
        call(ui, rec, t - first)
    if t < first:
        versus(ui, bodies, guns, rec, place, t)
    pyxel.clip()


def versus(ui: Ui, bodies: list, guns: list, rec: dict, place: str, t: float) -> None:
    """両チームが左右から突っ込んできて、ぶつかる。最後は左右に割れて、マップが現れる。"""
    away = (1 - ease(t / 0.45) + ease((t - VERSUS + 0.35) / 0.35)) * 360
    if t < 0.45:
        shade(1)
    hit = t - 0.45
    jolt = math.sin(t * 90) * 7 * max(0, 1 - hit / 0.4) if hit > 0 else 0
    pyxel.camera(jolt, jolt / 2)
    for s, way in ((0, -1), (1, 1)):
        o = away * way
        a, b, edge = MX + 28 + o, MX - 28 + o, s * W + o  # 斜めの境目の上端と下端、画面の外側
        pyxel.tri(edge, 0, a, 0, b, BOTTOM, C[DARK[s]])
        pyxel.tri(edge, 0, b, BOTTOM, edge, BOTTOM, C[DARK[s]])
        streaks(t, o if s == 0 else MX + 34 + o, MX - 34, 18, BOTTOM - 18, C[TEAM[s]], -way)
        x, team = MX + way * 172 + o, rec["teams"][s]["label"]
        ui.stamp(x, 58, SIDES[s], TEAM[s], 5, edge="white")
        ui.stamp(x, 124, team, "white", 4, low="gold")
        squad(bodies[s], x, 190, 48, 4, t, False)
        for i, g in enumerate(rec["teams"][s].get("guns", [])):  # 初期装備
            pyxel.blt(x + (i - 2) * 48 - GUN_W / 2, 212, guns[g], 0, 0, GUN_W, GUN_H, HOLE, scale=2)
        ui.stamp(x, 244, MOTTO.get(team, "挑むは、頂点ただひとつ！"), "gold", 2)
        pyxel.line(a, 0, b, BOTTOM, C["white"])
        pyxel.line(a + way, 0, b + way, BOTTOM, C["white"])
    if hit > 0 and away == 0:
        ui.stamp(MX, 134, "VS", "gold", slam(hit, 9), low="red")
    q = f"{place} ★ {best_of(rec['series']['target'])} ★ 復帰{revival(rec.get('respawns'))} ★ 5対5"
    slide = 20 * ease((t - VERSUS + 0.35) / 0.35) + 20 * (1 - ease(hit / 0.3))
    ticker(ui, t, int(-slide), q, -1)
    ticker(ui, t, int(BOTTOM - 17 + slide), q, 1)
    pyxel.camera()
    flash(hit)


def call(ui: Ui, rec: dict, t: float) -> None:
    """煽り文とラウンド数を見せてから、「開戦！！」。"""
    shade(0.5 if t < GO else 0.25)
    hot, go = is_climax(rec), t - GO
    grow = ease(t / 0.25) if go < 0 else 1 - ease((go - 0.75) / 0.3)
    h = int(66 * grow)
    pyxel.rect(0, MY - h, W, h * 2, C["red_dark" if hot else "back"])
    if h > 20:
        streaks(t, 0, W, MY - h + 4, MY + h - 4, C["red" if hot else "edge"], -1)
    for y in (MY - h, MY + h - 3):
        pyxel.rect(0, y, W, 3, C["gold"])
    if hot and h > 40:
        for y, way in ((MY - h - 17, -1), (MY + h, 1)):
            ticker(ui, t, y, "マッチポイント ★ 決着の時 ★ 次はない", way)
    if go < 0:
        if t > 0.2:
            ui.stamp(MX, MY - 26, f"第{rec['series']['round']}ラウンド", "white", slam(t - 0.2, 5), low="gold")
        if t > 0.6:
            ui.stamp(MX + (1 - ease((t - 0.6) / 0.25)) * W, MY + 36, hype(rec), "gold", 2)
    elif go < 0.95:
        ui.stamp(MX, MY, "開戦!!", "gold", slam(go, 9) * (1 + max(0, go - 0.7) * 4), low="red", edge="white" if go < 0.08 else "black")
        flash(go)
    if t > 0.5:
        rearmed(ui, rec, ease((t - 0.5) / 0.25))


def rearmed(ui: Ui, rec: dict, u: float) -> None:
    """このラウンドの前に銃を持ち替えた選手。左右から滑り込む。"""
    for s, team in enumerate(rec["teams"]):
        if swaps := team.get("swaps"):
            words = [(f"{team['names'][i]}→", GUN_NAMES[g], GUN[g]) for i, g in swaps]
            w = ui.width("装備変更", MID) + sum(ui.width(a + b, MID) + 10 for a, b, _ in words) + 24
            x, y = MX - w / 2 + (1 - u) * W * (s * 2 - 1), (24, 258)[s]
            ui.window(x, y, w, 22, TEAM[s])
            ui.text(x + 11, y + 5, "装備変更", TEAM[s], MID)
            at = x + ui.width("装備変更", MID) + 23
            for who, gun, color in words:
                at += ui.text(at, y + 5, who, "white", MID)
                at += ui.text(at, y + 5, gun, color, MID) + 10


# ---------- 最初の撃破 ----------
def first_blood(ui: Ui, bodies: list, graves: list, names: list[str], kills: list, t: float, x: int, w: int, spot: tuple[int, int]) -> None:
    """ラウンド最初の撃破。帯は地図の下寄りに出し、拠点の戦いや、上に出る支配10秒と王手の演出に重ねない。

    kills は最初の撃破 (時刻, 倒した選手, 倒れた選手, 頭か)。両チームが同時に倒したときは、その2つが入る。
    """
    if not 0 <= t < BLOOD:
        return
    _, a, b, *_ = kills[0]
    s, both, y = a // 5, len(kills) > 1, 249
    pyxel.clip(x, 0, w, BOTTOM)
    for k in range(2):  # 倒れた所から広がる輪
        u = t / 0.6 - k * 0.3
        if 0 < u < 1:
            for d in (0, 1):
                pyxel.circb(*spot, 6 + d + 44 * ease(u), C["gold" if k else "white"])
    h = int(28 * ease(t / 0.15) * min(1, (BLOOD - t) / 0.2))
    if h > 1:
        pyxel.dither(0.75)
        pyxel.rect(x, y - h, w, h * 2, C["gold_dark" if both else DARK[s]])
        pyxel.dither(1)
        streaks(t, x, w, y - h, y + h, C["gold" if both else TEAM[s]], 1 if s == 0 else -1)
        for v in (y - h, y + h - 2):
            pyxel.rect(x, v, w, 2, C["gold"])
    if 0.05 < t < BLOOD - 0.15:
        ui.stamp(MX, y - 9, "ファーストブラッド！", "white", slam(t - 0.05, 2.2), low="gold")
        if t > 0.2:
            who = [(f"{SIDES[i // 5]}の{names[i]}", TEAM[i // 5]) for i in (a, b)]
            parts = [who[0], ("と", "white"), who[1], ("が相打ち", "white")] if both else [who[0], ("が", "white"), who[1], ("を撃破", "white")]
            at = MX - sum(ui.width(v, MID) for v, _ in parts) / 2
            for v, color in parts:
                at += ui.text(at, y + 11, v, color, MID, shade=True)
        slide = (1 - ease(t / 0.25)) * 120
        for i, way in ((a, -1), (b, 1)):  # 左に倒した選手、右に倒れた選手の墓標。相打ちなら両方とも墓標
            at = MX + way * (168 + slide)
            if i == a and not both:
                pyxel.blt(at - 4.5, y - 4.5, bodies[s][2][1 + int(t * 8) % 2], 0, 0, 9, 9, C["floor"], scale=5)
            else:
                pyxel.blt(at - 3.5, y - 3.5, graves[i // 5], 0, 0, 7, 7, C["floor"], scale=4)
    pyxel.clip()


# ---------- 支配10秒 ----------
def surge(ui: Ui, frame: list, ages: list[float], goal: int, clock: float, x: int, w: int, center: tuple[int, int], r: float) -> None:
    """支配が10秒に達したチームの演出。その瞬間に大きく知らせ、その後は支配している間だけ地図の縁が脈打つ。

    ages は、チームごとの達してからの秒数(まだなら負)。王手に入ったら、縁の演出はそちらに任せる。
    """
    pyxel.clip(x, 0, w, BOTTOM)
    s = frame[3]
    if s in (0, 1) and ages[s] >= BURST and not checks(frame, goal * 2):
        edges(x, w, DARK[s], 2 + (clock % 1 < 0.5))
    s = min((0, 1), key=lambda k: ages[k] if ages[k] >= 0 else math.inf)  # 続けて達したら、新しい方だけを見せる
    t = ages[s]
    if 0 <= t < BURST:
        edges(x, w, TEAM[s], 3 + 7 * (1 - ease(t / 0.8)))
        for k in range(3):  # 拠点から広がる輪
            u = t / 0.7 - k * 0.25
            if 0 < u < 1:
                for d in (0, 1):
                    pyxel.circb(*center, r + d + 110 * ease(u), C["gold" if k == 1 else TEAM[s]])
        for k in range(28):  # 拠点から飛び散る火花
            a, far = k * math.tau / 28 + noise(k), r + (40 + noise(k + 60) * 90) * ease(t / 0.9)
            if t < 0.5 + noise(k + 90) * 0.5:
                pyxel.rect(center[0] + math.cos(a) * far, center[1] + math.sin(a) * far, 3, 3, C["gold" if k % 2 else TEAM[s]])
        h = int(21 * ease(t / 0.15) * min(1, (BURST - t) / 0.2))  # 帯は上寄りに出し、拠点の戦いを隠さない
        if h > 1:
            pyxel.dither(0.75)
            pyxel.rect(x, 66 - h, w, h * 2, C[DARK[s]])
            pyxel.dither(1)
            streaks(t, x, w, 66 - h, 66 + h, C[TEAM[s]], 1 if s == 0 else -1)
            for y in (66 - h, 65 + h):
                pyxel.rect(x, y, w, 2, C["gold"])
        if 0.05 < t < BURST - 0.15:
            ui.stamp(MX, 66, f"{SIDES[s]}、支配{goal}秒突破！", "white", slam(t - 0.05, 2.8), low="gold")
    pyxel.clip()


def sparks(t: float, x: int, w: int, y: int, color: str) -> None:
    """y の高さから立ちのぼる火の粉。"""
    for k in range(9):
        u = (t * (0.9 + noise(k) * 0.6) + k * 0.38) % 1
        size = 3 if u < 0.4 else 2 if u < 0.75 else 1
        pyxel.rect(x + k * 4 % 9 / 8 * (w - 3), y - 2 - u * 24, size, size, C["gold" if u < 0.4 else color])


# ---------- 王手 ----------
def checks(frame: list, goal: float) -> dict[int, int]:
    """あと5秒以内の支配で勝つチームと、その残り秒数(切り上げ)。"""
    left = [goal - c for c in frame[2]]
    return {s: math.ceil(v - 1e-6) for s, v in enumerate(left) if 1e-6 < v <= CHECK + 1e-6}


def check(ui: Ui, frame: list, goal: float, ahead: float, clock: float, x: int, w: int, center: tuple[int, int], r: float) -> None:
    """あと少しの支配で決まる場面。拠点の戦いを隠さないよう、地図の縁と上端だけを使う。

    支配が進んでいる間は、1秒ごとに数字を叩きつける。止められている間は、静かに王手を知らせる。
    ahead はコマの時刻から何秒進んだか。記録は0.1秒ごとなので、間を補ってなめらかに動かす。
    """
    near = checks(frame, goal)
    if not near:
        return
    s = frame[3] if frame[3] in near else None
    pyxel.clip(x, 0, w, BOTTOM)
    if s is None:
        a = min(near, key=near.get)
        words = f"両者王手！残り 赤{near[0]}秒 青{near[1]}秒" if len(near) == 2 else f"{SIDES[a]}が王手！あと{near[a]}秒の支配で勝利"
        edges(x, w, "gold_dark" if len(near) == 2 else DARK[a], 2)
        wide = ui.width(words, MID) + 20
        ui.window(MX - wide / 2, 21, wide, 19, "gold" if clock % 1 < 0.5 else "gold_dark")
        ui.text(MX, 25, words, "gold", MID, 0.5)
    else:
        held = frame[2][s] + ahead + 1e-6
        n, beat = max(1, math.ceil(goal - held)), held % 1  # beat は数字が替わってからの秒数。停止中は止まる
        edges(x, w, TEAM[s], 3 + (CHECK - n) + 7 * (1 - ease(beat / 0.8)))
        for d in (0, 1):  # 拠点へ向かって縮む輪
            pyxel.circb(*center, r + 3 + d + 60 * (1 - ease(beat)), C[TEAM[s]])
        ui.stamp(MX, 47, str(n), "white", 4.5 * (1 + max(0, 1 - beat / 0.14)), low="gold")  # 毎秒出るので、slam より控えめに
        ui.stamp(MX - 104, 47, f"{SIDES[s]}の勝利まで", TEAM[s], 2)
        ui.stamp(MX + 104, 47, f"{SIDES[1 - s]}、止めろ！", "gold" if clock % 0.5 < 0.3 else "white", 2)
    pyxel.clip()


# ---------- 残り10秒 ----------
def countdown(ui: Ui, control: list[float], left: float, x: int, w: int) -> None:
    """時間切れまでの秒読み。王手や支配10秒は上に出るので、こちらは地図の下端に出す。

    はじめに帯で知らせ、その後は1秒ごとに数字を叩きつける。時間切れになったらどちらが勝つかも、支配時間から示す。
    """
    if not 0 < left <= LAST:
        return
    pyxel.clip(x, 0, w, BOTTOM)
    t, n = LAST - left, math.ceil(left - 1e-6)
    beat = n - left  # 数字が替わってからの秒数
    edges(x, w, "gold" if n <= 3 else "gold_dark", 2 + (7 if n <= 3 else 4) * (1 - ease(beat / 0.7)))
    y = 266
    if t < 1.6:
        h = int(20 * ease(t / 0.15) * min(1, (1.6 - t) / 0.2))
        if h > 1:
            pyxel.dither(0.75)
            pyxel.rect(x, y - h, w, h * 2, C["black"])
            pyxel.dither(1)
            streaks(t, x, w, y - h, y + h, C["gold_dark"], -1)
            for v in (y - h, y + h - 2):
                pyxel.rect(x, v, w, 2, C["gold"])
        if 0.05 < t < 1.45:
            ui.stamp(MX, y, f"残り{LAST}秒！", "white", slam(t - 0.05, 2.8), low="gold")
    else:
        ui.stamp(MX, y, str(n), "white", (4 if n <= 3 else 3) * (1 + max(0, 1 - beat / 0.14)), low="red" if n <= 3 else "gold")
        red, blue = control
        s = int(blue > red)
        ui.stamp(MX - 92, y, "このままなら", "white", 1.6)
        ui.stamp(MX + 92, y, "引き分け！" if red == blue else f"{SIDES[s]}の勝ち！", "white" if red == blue else TEAM[s], 1.6)
    pyxel.clip()


def edges(x: int, w: int, color: str, depth: float) -> None:
    """地図の縁を内側へぼかして染める。"""
    d = int(depth)
    for k, thick in ((1, 0.5), (2, 0.25)):
        pyxel.dither(thick)
        a, b = d * k, d * (k + 1)
        for u, v, p, q in ((x + a, a, w - a * 2, d), (x + a, BOTTOM - b, w - a * 2, d), (x + a, b, d, BOTTOM - b * 2), (x + w - b, b, d, BOTTOM - b * 2)):
            pyxel.rect(u, v, p, q, C[color])
    pyxel.dither(1)
    for k in range(d):
        pyxel.rectb(x + k, k, w - k * 2, BOTTOM - k * 2, C[color])


# ---------- 決着 ----------
def shake(t: float) -> tuple[float, float]:
    """決着した瞬間の揺れ。だんだん収まる。"""
    k = max(0.0, 1 - t / 0.6) * 9
    return math.sin(t * 95) * k, math.cos(t * 71) * k


def finish(ui: Ui, bodies: list, rec: dict, wins: list[int], t: float) -> None:
    """ラウンドか試合が決まった瞬間。champion のときは、終わるまで祝い続ける。"""
    winner = rec["result"]["winner"]
    pyxel.clip(0, 0, W, BOTTOM)
    if winner == "draw":
        shade(0.5)
        ui.stamp(MX, MY, "引き分け！", "white", slam(t, 6), low="dim")
    else:
        s = int(winner == "blue")
        champion = max(wins) >= rec["series"]["target"]
        if t < SLAM:
            shade(0.5)
            rays(t * 3, MX, MY, C[TEAM[s]], C[DARK[s]], 18)
            ui.stamp(MX, MY, "決着!!", "white", slam(t, 10) * (1 + max(0, t - 0.7) * 2), low="gold", rotate=-6)
            flash(t)
        elif champion:
            victory(ui, bodies[s], rec, wins, s, t - SLAM)
        else:
            won(ui, bodies[s], s, t - SLAM)
    pyxel.clip()


def won(ui: Ui, faces: list, s: int, t: float) -> None:
    """ラウンドの勝者。チームの色の帯が横切る。"""
    shade(0.5)
    h = int(70 * ease(t / 0.2))
    pyxel.rect(0, MY - h, W, h * 2, C[DARK[s]])
    streaks(t, 0, W, MY - h + 4, MY + h - 4, C[TEAM[s]], 1 if s == 0 else -1)
    for y in (MY - h, MY + h - 3):
        pyxel.rect(0, y, W, 3, C["gold"])
    if t > 0.1:
        ui.stamp(MX, MY - 30, f"{SIDES[s]}がラウンド奪取！", "white", slam(t - 0.1, 4), low="gold")
        squad(faces, MX, MY + 34, 60, 3, t, True)
    confetti(t, ("gold", TEAM[s], "white"))


def victory(ui: Ui, faces: list, rec: dict, wins: list[int], s: int, t: float) -> None:
    """試合の勝者。光が回り、花火が上がり、選手が跳ね回る。"""
    rays(t, MX, 150, C[DARK[s]], C[LAND[s]])
    colors = ("gold", TEAM[s], "white", "leaf")
    fireworks(t, colors)
    ui.stamp(MX, 62, f"{SIDES[s]}の勝利!!", "white", slam(t, 6), low="gold", edge="black")
    if t > 0.5:
        ui.stamp(MX, 114, f"{rec['teams'][s]['label']}、{wins[s]}対{wins[1 - s]}で制覇！", "gold", 2)
    squad(faces, MX, 186, 74, 5, t, True)
    confetti(t, colors)
    ticker(ui, t, 0, "優勝 ★ おめでとう", -1)
    ticker(ui, t, BOTTOM - 17, "優勝 ★ おめでとう", 1)
    flash(t)
