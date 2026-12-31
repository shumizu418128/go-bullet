"""ルール説明の画面。数値は、試合の計算に使うもの(core/src/rules.rs)を受け取って出すので、説明と実際がずれない。"""

import math

import pyxel
from field import GUN_H, GUN_NAMES, GUN_W, HOLE
from ui import GUN, MID, SMALL, TEAM, C, W
from words import best_of, revival

TOP = 64  # タブの下で、説明が始まる高さ
CARD = 196  # 3つ並べる枠の幅
PLANS = {  # チームの戦い方。go_bullet/teams.py の名前ごと
    "強襲": "3チームで一番、勝つ力が高い。",
    "挟撃": "南北に広がり、挟み撃ちを狙う。",
    "籠城": "拠点の中を固めて、守り抜く。",
}
ROLES = [  # 選手の役割と性格。go_bullet/teams.py の名前と同じ順
    ("突撃役", "一番勇敢。危険を恐れず前に出る。"),
    ("慎重派", "用心深く、危ない橋は渡らない。"),
    ("守り役", "拠点への思いが強く、簡単には離れない。"),
    ("支え役", "仲間思いで、味方を助けるように動く。"),
    ("遊撃役", "横や裏へ回り込むのが好き。"),
]
KEYS = [
    ("Space", "停止 / 再生。統計が出ていれば次のラウンドへ"),
    ("← →", "5秒戻る / 進む(進めるのは見た所まで)"),
    ("1 2 3 4", "0.5倍 / 1倍 / 2倍 / 4倍(4倍は読み上げなし)"),
    ("T", "赤への指示を書く"),
    ("V", "読み上げの入 / 切"),
    ("Esc", "戻る(試合中は確認が出る)"),
]


def guide(app) -> None:
    ui = app.ui
    for i, (label, _) in enumerate(PAGES):
        if ui.button(16 + i * 100, 38, 96, 18, label, on=app.page == i):
            app.page = i
    if not app.maps or not app.teams:
        ui.text(16, TOP, "読み込み中", "dim", MID)
        return
    PAGES[app.page][1](app)


def section(ui, x: int, y: int, title: str, rows: list[str], step: int = 15) -> int:
    """見出しと箇条書き。次に書く高さを返す。"""
    ui.text(x, y, title, "gold", MID)
    y += 18
    for s in rows:
        pyxel.rect(x + 2, y + 4, 3, 3, C["edge"])
        ui.text(x + 10, y, s)
        y += step
    return y + 7


def table(ui, x: int, y: int, title: str, rows: list[tuple[str, str]], indent: int, step: int = 15) -> int:
    """見出しと、名前と説明の表。次に書く高さを返す。"""
    ui.text(x, y, title, "gold", MID)
    y += 18
    for name, s in rows:
        ui.text(x + 2, y, name, "lime")
        ui.text(x + indent, y, s)
        y += step
    return y + 7


def winning(app) -> None:
    ui, home = app.ui, app.home
    m = next(m for m in app.maps if m["id"] == app.choice["map"])
    ui.window(16, TOP, 231, 244, "edge")
    w, h, x, y = m["w"], m["h"], 28, TOP + 12
    pyxel.blt(x + w, y + h, app.thumbs[m["id"]], 0, 0, w, h, scale=3)  # 拡大は絵の中心から広がる
    ui.text(x + 6, y + h * 1.5 - 6, "赤", "red", MID, shade=True)
    ui.text(x + w * 3 - 6, y + h * 1.5 - 6, "青", "blue", MID, 1, shade=True)
    ui.text(x + w * 1.5, y + h * 1.5 - 6, "拠点", "gold", MID, 0.5, shade=True)
    r = home["rules"]
    land = [
        ("gold_dark", "拠点", "ここを取り合う"),
        ("wall", "壁", "弾も視線も通さない"),
        ("leaf", "茂み", "中の敵は見えない。ただし"),
        ("", "", f"{r['bush']:g}m以内か、撃った直後は見える"),
        ("wave", "水", f"走る速さが{r['water'] * 10:.0f}割に落ちる"),
    ]
    for i, (color, name, s) in enumerate(land):
        at = y + h * 3 + 14 + i * 16
        if color:
            pyxel.rect(x, at + 1, 8, 8, C[color])
        ui.text(x + 14, at, name, "lime")
        ui.text(x + 42, at, s)

    goal = dict(zip(home["respawns"], home["goals"]))
    x, y = 264, TOP
    y = section(ui, x, y, "ラウンドの取り方", [
        "自分のチームだけが拠点に居る間、支配時間がたまる。",
        "両チームが居る間は、どちらもたまらない。",
        f"先に合計{goal[None]}秒(復帰なしは{goal[0]}秒)ためたチームの勝ち。",
        f"{home['duration']}秒で時間切れ。支配時間が長い方の勝ち。",
        "時間切れで支配時間が同じなら、取り直し。",
    ])  # fmt: skip
    y = table(ui, x, y, "試合形式", [(best_of(n), f"{n}ラウンド先取" if n > 1 else "1ラウンドで決着") for n in home["targets"]], 40)
    back = f"{r['respawn']:g}秒後に自陣から復帰する。体力も弾も満タン"
    text = {None: f"何度でも、{back}", 1: "復帰は1人1回。2度目に倒れると退場", 0: "1度倒れると退場"}
    y = table(ui, x, y, "倒れたときの復帰", [(revival(n), text[n]) for n in home["respawns"]], 50)
    ui.text(x + 2, y - 5, "全員が退場したチームは、その場で負け。")


def fighting(app) -> None:
    ui, r = app.ui, app.home["rules"]
    far = app.home["guns"]
    traits = [
        ("近いほど強い。", f"{far[0]['full']:g}mより遠いと威力が落ちる。"),
        ("どの距離でも威力が同じ。", "クセがなく扱いやすい。"),
        ("遠くまで正確に当たる。", f"{far[2]['hip']:g}mより近いと狙いがぶれる。"),
    ]
    for i, g in enumerate(app.home["guns"]):
        x = 16 + i * (CARD + 10)
        ui.window(x, TOP, CARD, 164, "edge")
        ui.text(x + 12, TOP + 10, GUN_NAMES[i], GUN[i], MID)
        pyxel.blt(x + CARD / 2 - GUN_W / 2, TOP + 40 - GUN_H / 2, app.guns[i], 0, 0, GUN_W, GUN_H, HOLE, scale=3)
        rows = [("威力", f"{g['damage']:g}({math.ceil(r['hp'] / g['damage'])}発で倒す)"), ("撃つ間隔", f"{g['interval']:g}秒"), ("装弾数", f"{g['capacity']}発"), ("走る速さ", f"{g['speed']:g}倍")]
        for k, (name, s) in enumerate(rows):
            ui.text(x + 12, TOP + 64 + k * 15, name, "dim")
            ui.text(x + 66, TOP + 64 + k * 15, s)
        for k, s in enumerate(traits[i]):
            ui.text(x + 12, TOP + 130 + k * 14, s, GUN[i])
    section(ui, 16, TOP + 176, "戦いの決まり", [
        f"体力は{r['hp']}。当たった弾の{r['headshot'] * 100:g}%は頭に当たり、一発で倒す。",
        f"{r['melee']:g}m以内の敵は、武器で殴る。当たれば一発で倒す。どの銃でも、弾がなくても殴れる。",
        "撃つときは足が止まる。",
        f"弾を込めるのに{r['reload']:g}秒かかる。走りながら込められるが、その間は撃てない。",
        "銃はラウンドの合間にだけ持ち替えられる。どれにするかは、裏で練習試合をして選手が決める。",
    ])  # fmt: skip


def players(app) -> None:
    ui, names, r = app.ui, app.home["names"], app.home["rules"]
    for i, t in enumerate(app.teams["front"]):
        x = 16 + i * (CARD + 10)
        ui.window(x, TOP, CARD, 72, "edge")
        at = x + 12 + ui.text(x + 12, TOP + 9, t["called"][0], TEAM[0], MID)
        at += ui.text(at + 6, TOP + 10, "/", "dim") + 12
        ui.text(at, TOP + 9, t["called"][1], TEAM[1], MID)
        ui.text(x + 12, TOP + 28, PLANS[t["label"]])
        for k, g in enumerate(t["guns"]):
            pyxel.blt(x + 12 + k * 35, TOP + 48, app.guns[g], 0, 0, GUN_W, GUN_H, HOLE)
    ui.text(16, TOP + 78, "同じチームでも、赤と青で呼び名が違う。銃の絵は、下の表の順に並んだ初期装備。", "dim")
    y = TOP + 102
    ui.text(16, y, "選手", "gold", MID)
    for i, (role, s) in enumerate(ROLES):
        at = y + 18 + i * 15
        ui.text(18, at, role, "lime")
        ui.text(64, at, names[0][i], "red")
        ui.text(110, at, names[1][i], "blue")
        ui.text(156, at, s)
    section(ui, 16, y + 102, "選手に見えているもの", [
        f"選手は自分で考えて動く。見えるのは前の{r['sight']:g}度だけで、壁の向こうは見えない。",
        f"{r['steps']:g}m以内で動く敵は足音で、撃った敵は銃声で気づく。",
        "見つけた敵の場所は、味方全員にすぐ伝わる。",
    ])  # fmt: skip


def controls(app) -> None:
    ui = app.ui
    y = table(ui, 16, TOP, "観戦の操作", KEYS, 52, 16)
    section(ui, 16, y + 6, "画面の見方", [
        "選手の前の扇形は、見えている範囲。",
        "地面の赤と青は、それぞれのチームが近い場所。",
        "左右の縦の棒は、支配時間。",
        "最後まで見たラウンドは、リプレイに残る(新しい60件)。",
    ])  # fmt: skip
    ui.window(332, TOP, 292, 191, "edge")
    y = section(ui, 344, TOP + 11, "赤への指示", [
        "設定で「入」にした試合で、赤にだけ出せる。",
        "Tキーか「指示」ボタンで、文章で書く。",
        "書いている間、試合は止まる。",
        "次の指示を出すまで、ラウンドをまたいで続く。",
        "「リセット」で、元の戦い方に戻る。",
        "作戦が変わるだけで、強くなるとは限らない。",
    ])  # fmt: skip
    ui.text(344, y, "伝わること", "gold", MID)
    ui.text(346, y + 18, "広がる / 拠点を守る / 攻める / 回り込む / 引く")
    ui.text(346, y + 38, "例: 横から回り込め。危なくなったら下がれ", "dim", SMALL)


PAGES = [("勝ち方", winning), ("銃と戦い", fighting), ("チームと選手", players), ("操作と指示", controls)]
