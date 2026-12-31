"""試合を見ていないときの画面。新しい試合の設定、リプレイの一覧。"""

import math

import pyxel
from field import GUN_H, GUN_NAMES, GUN_W, HOLE, thumbnail
from ui import BIG, GUN, MID, TEAM, C, W
from words import best_of, revival, verdict

RETURN = {  # 復帰の回数ごとの説明
    0: "復帰なし。倒れたら退場、全員退場なら負け。",
    1: "復帰は1人1回。2度目で退場、全員退場なら負け。",
    None: "倒れても5秒後に復帰。",
}


def opening(app) -> None:
    """初回だけ出す案内。先に音声を決め、そのあとタイトルからメニューかチュートリアルへ進む。"""
    ui = app.ui
    ui.text(W / 2, 88, "GO BULLET", "gold", BIG, 0.5)
    if app.gate == "match":
        ui.text(W / 2, 168, "準備中", "dim", MID, 0.5)
        return
    if app.gate == "audio":
        ui.text(W / 2, 140, "音声", "dim", MID, 0.5)
        if ui.button(216, 168, 96, 24, "音声 入", size=MID):
            app.hear(True)
        if ui.button(328, 168, 96, 24, "音声 切", size=MID):
            app.hear(False)
        return
    if ui.button(240, 160, 160, 28, "メインメニュー", size=MID):
        app.enter_menu()
    ready = bool(app.teams) and not app.waiting
    if ui.button(240, 200, 160, 28, "チュートリアル", on=ready, enabled=ready, size=MID):
        app.tutorial()


def setup(app) -> None:
    ui, c = app.ui, app.choice
    for i, m in enumerate(app.maps):
        if m["id"] not in app.thumbs:
            app.thumbs[m["id"]] = thumbnail(m)
        x, y = 16 + i % 5 * 80, 42 + i // 5 * 62
        pyxel.blt(x, y, app.thumbs[m["id"]], 0, 0, m["w"], m["h"])
        chosen = c["map"] == m["id"]
        if chosen or ui.over(x, y, 69, 56):
            for d in (1, 2):
                pyxel.rectb(x - d, y - d, 69 + d * 2, 43 + d * 2, C["gold" if chosen else "edge"])
        w = ui.text(x + 34, y + 46, m["name"], "gold" if chosen else "text", align=0.5)
        if chosen and pyxel.frame_count % 30 < 20:  # 点滅する矢印
            left = x + 34 - w // 2 - 8
            pyxel.tri(left, y + 48, left, y + 54, left + 4, y + 51, C["gold"])
        if ui.hit(x, y, 69, 56):
            c["map"] = m["id"]
    note = next(m["note"] for m in app.maps if m["id"] == c["map"])
    ui.window(12, 292, 400, 58, "edge")
    ui.text(22, 299, note, "text", MID)
    goal = dict(zip(app.home["respawns"], app.home["goals"]))[c["respawns"]]
    ui.text(22, 318, f"中央の拠点に、自分たちだけで合計{goal}秒居たチームがラウンドを取る。", "dim")
    ui.text(22, 332, f"1ラウンドは{app.home['duration']}秒まで。{RETURN[c['respawns']]}", "dim")

    x = 424
    if not app.teams:
        ui.text(x, 44, "読み込み中", "dim", MID)
        return
    front = app.teams["front"]
    for side, name in ((0, "赤チーム"), (1, "青チーム")):
        sx = x + side * 102
        ui.text(sx, 42, name, TEAM[side], MID)
        for i, t in enumerate(front):
            if ui.button(sx, 58 + i * 19, 98, 17, t["called"][side], on=c[TEAM[side]] == t["id"]):
                c[TEAM[side]] = t["id"]
    y = 66 + len(front) * 19
    ui.text(x, y, "試合形式", "dim")
    for i, n in enumerate(app.home["targets"]):
        if ui.button(x + i * 68, y + 12, 64, 17, best_of(n), on=c["target"] == n):
            c["target"] = n
    ui.text(x, y + 35, "倒れたときの復帰", "dim")
    for i, n in enumerate(app.home["respawns"]):
        if ui.button(x + i * 68, y + 47, 64, 17, revival(n), on=c["respawns"] == n):
            c["respawns"] = n
    arms(app, x, y + 72, [next(t for t in front if t["id"] == c[side]) for side in TEAM])
    ui.text(x, 298, "赤への指示(Tキー)", "dim")
    for i, (label, on) in enumerate((("切", False), ("入", True))):
        if ui.button(x + 104 + i * 49, 294, 47, 17, label, on=c["orders"] == on):
            c["orders"] = on
    busy = bool(app.waiting)
    if ui.button(x, 322, 200, 28, "試合を始める" if not busy else "準備中", on=not busy, enabled=not busy, size=MID):
        app.start()


def arms(app, x: int, y: int, teams: list[dict]) -> None:
    """両チームの初期装備。"""
    ui = app.ui
    ui.text(x, y, "初期装備(ラウンドの合間に持ち替える)", "dim")
    for s, t in enumerate(teams):
        for i, g in enumerate(t["guns"]):
            sx, sy = x + s * 102, y + 14 + i * 14
            ui.text(sx, sy, app.home["names"][s][i], TEAM[s])
            pyxel.blt(sx + 36, sy, app.guns[g], 0, 0, GUN_W, GUN_H, HOLE)
            ui.text(sx + 62, sy, GUN_NAMES[g], GUN[g])


def replays(app) -> None:
    ui, rows = app.ui, 12
    pages = max(1, math.ceil(len(app.replays) / rows))
    app.page = max(0, min(pages - 1, app.page - (pyxel.mouse_wheel > 0) + (pyxel.mouse_wheel < 0)))
    if not app.replays:
        ui.text(16, 46, "まだありません。ラウンドを最後まで見ると、自動で保存されます。", "dim")
    name = {m["id"]: m["name"] for m in app.maps}
    for i, r in enumerate(app.replays[app.page * rows :][:rows]):
        y, q, result = 40 + i * 23, r["series"], r["result"]
        pyxel.rect(16, y, W - 32, 20, C["raise" if ui.over(16, y, W - 32, 20) else "panel"])
        y += 5
        day, at = r["at"].split("T")
        ui.text(22, y, f"{int(day[5:7])}月{int(day[8:])}日 {at[:5]}", "dim")
        ui.text(108, y, name.get(r["map"], r["map"]))
        x = 168 + ui.text(168, y, r["teams"][0]["label"], "red")
        x += ui.text(x + 5, y, "対", "dim") + 10
        ui.text(x, y, r["teams"][1]["label"], "blue")
        ui.text(282, y, f"第{q['round']}ラウンド({best_of(q['target'])})", "dim")
        ui.text(392, y, *verdict(result["winner"]))
        ui.text(W - 22, y, f"{result['detail']}  {result['t']:.0f}秒", "dim", align=1)
        if ui.hit(16, y - 5, W - 32, 20):
            app.ask("GET", f"replay/{r['id']}", lambda rec: app.show(rec, live=False))
    if pages > 1:
        if ui.button(W / 2 - 75, 322, 45, 18, "前へ", enabled=app.page > 0):
            app.page -= 1
        ui.text(W / 2, 326, f"{app.page + 1} / {pages}", align=0.5)
        if ui.button(W / 2 + 30, 322, 45, 18, "次へ", enabled=app.page < pages - 1):
            app.page += 1
