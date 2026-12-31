"""マップと選手をドット絵で描く。"""

import math

import pyxel
from playback import SWING, Playback
from ui import DARK, GUN, LAND, MID, TEAM, C, Ui

WALL, BUSH, WATER = "1", "3", "4"
S = 7  # 1マスの大きさ
BLOCK = 3  # 陣地の色を塗る単位(マス)
NEAR = 16**2  # この距離(16m)より遠い所は、どちらの陣地でもない
FEW = 4  # 立っているのが両チーム合わせて何人以下なら、地図を拡大するか
CLOSEUP = 2.5  # 一番寄ったときの倍率
AROUND, ABOVE = 5, 8  # 拡大しても、選手の周りと上にこれだけ(m)は見えるようにする。上は、名前と王手の知らせが重なりにくいよう広めに取る
HOLE = C["floor"]  # 地形の絵のうち、陣地の色を透かす部分

INK = {"K": "black", "S": "skin", "W": "white"}  # ほかに H=チームの色、D=チームの暗い色
# 選手の絵。[正面, 背中, 右向き]。赤は丸いヘルメット、青は角ばったつば付きの帽子で、色に頼らず見分けられる
HEADS = (
    ("..KKKKK..|.KHHWHHK.|.KHHHHHK.|.KSKSKSK.|.KSSSSSK.", "..KKKKK..|.KHHWHHK.|.KHHHHHK.|.KHHHHHK.|.KDHHHDK.", "..KKKKK..|.KHHWHHK.|.KHHHHHK.|.KHSSKSK.|.KSSSSSK."),
    (".KKKKKKK.|.KHHHHHK.|KHHHHHHHK|KKSKSKSKK|.KSSSSSK.", ".KKKKKKK.|.KHHHHHK.|KHHHHHHHK|KKDDDDDKK|.KSSSSSK.", ".KKKKKKK.|.KHHHHHKK|.KHHHHHHH|.KDSSKSK.|.KSSSSSK."),
)
BODY = "..KDHDK..|.KDDHDDK.|..KDDDK.."
LEGS = ("..KD.DK..", "..KDK....", "....KDK..")  # 立ち、歩き2コマ
# 銃の絵。[近距離, 中距離, 遠距離]。太く短い散弾銃、曲がった弾倉の小銃、照準器と二脚の付いた長い狙撃銃。A=銃の色、D=その暗い色、G=銃身、K=金具、W=レンズ
GUNS = (
    ".....................|.....................|AAA..KGGGGGGGGGGG....|AAAAKKGGGGGGGGGGG....|AAAAAAKKKKKKKKKKK....|AAAAAAA.DAAAAAD......|AA..DD..DAAAAAD......|D....D...............|.....................",
    ".............K.......|......KKKK...KK......|AA...AAAAAAAAAGGG....|AAAAAAAAAAAAAAGGGGG..|AAAAAAAAADDDDDGGG....|AA...DD.KKK...........|D....DD..KKK..........|.....DD...KKK.........|...........KK........",
    "......KKKKKKW........|......KKKKKKW........|........K.K..........|AA...AAAAAAAAGGGGGGGG|AAAAAAAAAAAAAA......K|AAAAADDDDD...K.......|AA...DD.....K.K......|D....D.....K...K.....|.....................",
)
GUN_W, GUN_H = 23, 11  # 縁を付けた大きさ
GUN_NAMES = ["近距離", "中距離", "遠距離"]
# マップ上での銃。(手元、先端、太さ)。短く太い、中くらい、長く細い
BARREL = ((2, 7, 4), (2, 9, 2), (1, 15, 1))
GRAVE = "..KKK..|.KWWWK.|KWWHWWK|KWHHHWK|KWWHWWK|KWWHWWK|KKKKKKK"


def drawing(rows: str, team: int) -> pyxel.Image:
    lines = rows.split("|")
    img = pyxel.Image(len(lines[0]), len(lines))
    img.cls(HOLE)
    ink = INK | {"H": TEAM[team], "D": DARK[team]}
    for y, line in enumerate(lines):
        for x, k in enumerate(line):
            if k in ink:
                img.pset(x, y, C[ink[k]])
    return img


def arsenal() -> list[pyxel.Image]:
    """3種類の銃の絵。向きは右。どの背景でも形が分かるよう、黒い縁を付ける。"""
    out = []
    for kind, rows in enumerate(GUNS):
        img = pyxel.Image(GUN_W, GUN_H)
        img.cls(HOLE)
        ink = {"A": GUN[kind], "D": f"{GUN[kind]}_dark", "G": "wall_light", "K": "edge", "W": "white"}
        dots = [(x + 1, y + 1, ink[k]) for y, line in enumerate(rows.split("|")) for x, k in enumerate(line) if k in ink]
        for x, y, _ in dots:
            img.rect(x - 1, y, 3, 1, C["black"])
            img.rect(x, y - 1, 1, 3, C["black"])
        for x, y, color in dots:
            img.pset(x, y, C[color])
        out.append(img)
    return out


def thumbnail(m: dict) -> pyxel.Image:
    """マップの縮小図。1マスが1ドット。"""
    img = pyxel.Image(m["w"], m["h"])
    img.cls(C["floor"])
    img.circ(*m["center"], m["radius"], C["gold_dark"])
    color = {WALL: "wall", BUSH: "leaf", WATER: "wave"}
    for i, k in enumerate(m["cells"]):
        if k in color:
            img.pset(i % m["w"], i // m["w"], C[color[k]])
    return img


def terrain(m: dict) -> pyxel.Image:
    """床以外の地形。壁は石積み、ほかに茂みと水。"""
    w, h, cells = m["w"], m["h"], m["cells"]
    img = pyxel.Image(w * S, h * S)
    img.cls(HOLE)

    def at(x: int, y: int) -> str:
        return cells[y * w + x] if 0 <= x < w and 0 <= y < h else WALL

    for i, k in enumerate(cells):
        cx, cy = i % w, i // w
        x, y = cx * S, cy * S
        if k == WALL:
            for py in range(y, y + S):
                for px in range(x, x + S):
                    row, seam = py // 4, (px + py // 4 % 2 * 5) % 10
                    img.pset(px, py, C["wall_dark" if py % 4 == 3 or seam == 0 else "wall_light" if py % 4 == 0 and (row * 7 + (px + row % 2 * 5) // 10 * 3) % 5 == 0 else "wall"])
            if at(cx, cy - 1) != WALL:
                img.rect(x, y, S, 1, C["wall_light"])
            if at(cx, cy + 1) != WALL:
                img.rect(x, y + S - 2, S, 2, C["wall_dark"])
        elif k == WATER:
            img.rect(x, y, S, S, C["water"])
            if (cx + cy * 2) % 3 == 0:
                for d, color in ((0, "wave"), (2, "wave2")):
                    img.line(x + d, y + 3 + d // 2, x + 2 + d, y + 3 + d // 2, C[color])
                    img.line(x + 3 + d, y + 2 + d // 2, x + 4 + d, y + 2 + d // 2, C[color])
        elif k == BUSH:
            img.rect(x, y, S, S, C["bush"])
            for a, b in ((1, 1), (2, 2), (5, 1), (4, 4), (1, 5), (6, 5)):
                img.pset(x + a, y + b, C["leaf"])
        elif cx % 3 == 1 and cy % 3 == 1:
            img.pset(x + 3, y + 3, C["dot"])
    return img


class Field:
    def __init__(self, m: dict, ui: Ui, x: int, y: int):
        self.m, self.ui, self.x, self.y = m, ui, x, y
        self.image = terrain(m)
        self.bodies = [[[drawing(f"{head}|{BODY}|{legs}", team) for legs in LEGS] for head in HEADS[team]] for team in (0, 1)]
        self.graves = [drawing(GRAVE, team) for team in (0, 1)]
        w, h = m["w"], m["h"]
        self.blocks = [(bx, by, min(bx + 1.5, w), min(by + 1.5, h)) for by in range(0, h, BLOCK) for bx in range(0, w, BLOCK)]
        self.land: list[tuple[int, int, int]] = []
        self.land_at = -1
        self.watching: Playback | None = None
        self.zoom, self.focus, self.clock = 1.0, (w / 2, h / 2), 0.0  # 地図の倍率、画面の中央に映す場所、最後に動かした時刻

    def at(self, p) -> tuple[int, int]:
        """地図の上の場所が、画面のどこに映るか。"""
        z = S * self.zoom
        return self.x + round(self.m["w"] * S / 2 + (p[0] - self.focus[0]) * z), self.y + round(self.m["h"] * S / 2 + (p[1] - self.focus[1]) * z)

    def aim(self, play: Playback) -> None:
        """人数が減ったら、立っている全員が映る範囲でなるべく寄る。増えたら元に戻る。"""
        w, h = self.m["w"], self.m["h"]
        if play is not self.watching:
            self.watching, self.zoom, self.focus, self.clock = play, 1.0, (w / 2, h / 2), play.clock
        live = [play.spots[i] for i, p in enumerate(play.frame[5]) if p[3] > 0]
        zoom, focus = 1.0, (w / 2, h / 2)
        if 0 < len(live) <= FEW:
            (a, b), (c, d) = ((min(v), max(v)) for v in (tuple(p[k] for p in live) for k in (0, 1)))
            zoom, focus = max(1.0, min(CLOSEUP, w / (b - a + AROUND * 2), h / (d - c + ABOVE + AROUND))), ((a + b) / 2, (c - ABOVE + d + AROUND) / 2)
        elif not live:  # 相打ちで誰もいなくなったら、そのまま映し続ける
            zoom, focus = self.zoom, self.focus
        u = 1 - math.exp(-3 * max(1, play.speed) * max(0, play.clock - self.clock))  # 急に切り替えず、1秒ほどかけて寄る
        self.clock = play.clock
        self.zoom += (zoom - self.zoom) * u
        if abs(self.zoom - 1) < 0.005 and zoom == 1:
            self.zoom = 1.0
        # 地図の外は映さない
        self.focus = tuple(max(n / 2 / self.zoom, min(n - n / 2 / self.zoom, v + (to - v) * u)) for n, v, to in zip((w, h), self.focus, focus))

    def ground(self) -> None:
        """地形。拡大するときは、映る所だけを切り出して伸ばす。"""
        w, h, z = self.m["w"] * S, self.m["h"] * S, self.zoom
        u, v = (max(0, int(c * S - n / 2 / z) - 1) for c, n in zip(self.focus, (w, h)))
        uw, vh = min(w - u, int(w / z) + 3), min(h - v, int(h / z) + 3)
        cx, cy = self.at(((u + uw / 2) / S, (v + vh / 2) / S))
        pyxel.blt(cx - uw / 2, cy - vh / 2, self.image, u, v, uw, vh, HOLE, scale=z)

    def territory(self, frame: list, index: int) -> None:
        """陣地: 16m以内で先に着ける側の色を敷く。計算が重いので0.3秒ごとに塗り直す。"""
        if self.land_at < 0 or abs(index - self.land_at) >= 3:
            self.land_at, self.land = index, []
            teams = [[(p[0], p[1]) for p in frame[5][s * 5 : s * 5 + 5] if p[3] > 0] for s in (0, 1)]
            for bx, by, cx, cy in self.blocks:
                r, b = (min([(x - cx) ** 2 + (y - cy) ** 2 for x, y in t], default=NEAR) for t in teams)
                if min(r, b) < NEAR and r != b:
                    self.land.append((bx, by, C[LAND[r > b]]))
        for bx, by, col in self.land:
            (x, y), (x2, y2) = self.at((bx, by)), self.at((bx + BLOCK, by + BLOCK))
            pyxel.rect(x, y, x2 - x, y2 - y, col)

    def draw(self, play: Playback) -> None:
        m, frame, spots = self.m, play.frame, play.spots
        w, h = m["w"] * S, m["h"] * S
        self.aim(play)
        pyxel.clip(self.x, self.y, w, h)
        pyxel.rect(self.x, self.y, w, h, C["floor"])
        self.territory(frame, play.index)
        self.zone(frame[3], play.clock)
        # 少しずらして描いた2種類の波を、交互に水の色で隠して揺らす
        pyxel.pal(C["wave" if play.clock % 1.2 < 0.6 else "wave2"], C["water"])
        self.ground()
        pyxel.pal()
        for i, p in enumerate(frame[5]):
            if p[3] > 0:
                self.sight(i, spots[i])
        # 手前(下)の選手ほど後に描く
        for i in sorted(range(10), key=lambda i: spots[i][1]):
            if frame[5][i][3] > 0:
                self.player(i, frame[5][i], play)
            else:
                self.fallen(i, frame[5][i], play)
        self.shots(play)
        self.names(play)
        self.swings(play)
        self.bursts(play)
        self.talk(play)
        pyxel.clip()

    def zone(self, state: int, clock: float) -> None:
        """拠点。押さえているチームの色になり、縁の点線が回る。"""
        (cx, cy), r = self.at(self.m["center"]), self.m["radius"] * S * self.zoom
        pyxel.dither(0.5 if state in (0, 1) else 0.25)
        pyxel.circ(cx, cy, r, C[("red_dark", "blue_dark", "gold_dark", "raise")[state]])
        pyxel.dither(1)
        ring = C[("red", "blue", "gold", "dim")[state]]  # -1(無人)は最後の色
        turn = clock * 0.5 if state >= 0 else 0
        for k in range(32):
            a = turn + k * math.pi / 16
            pyxel.rect(cx + math.cos(a) * r - 1, cy + math.sin(a) * r - 1, 2, 2, ring)

    def ray(self, x: float, y: float, a: float, far: float) -> tuple[float, float]:
        """壁か地図の端に当たるまで、半マスずつ進んだ点。"""
        dx, dy, cells, w, h = math.cos(a) * 0.5, math.sin(a) * 0.5, self.m["cells"], self.m["w"], self.m["h"]
        for _ in range(int(far * 2)):
            if not (0 <= x + dx < w and 0 <= y + dy < h) or cells[int(y + dy) * w + int(x + dx)] == WALL:
                break
            x, y = x + dx, y + dy
        return x, y

    def sight(self, i: int, spot: tuple[float, float, float]) -> None:
        """視野。実際の視界は壁まで続くが、混み合わないよう手前だけを描く。"""
        x, y, d = spot
        edge = [self.at(self.ray(x, y, d + a * 0.29, 4)) for a in range(-3, 4)]
        pyxel.dither(0.5)
        for a, b in zip(edge, edge[1:]):
            pyxel.tri(*self.at(spot), *a, *b, C[DARK[i // 5]])
        pyxel.dither(1)

    def player(self, i: int, p: list, play: Playback) -> None:
        spot, side = play.spots[i], i // 5
        (px, py), dx, dy = self.at(spot), math.cos(spot[2]), math.sin(spot[2])
        # 向きは4通り。左向きは右向きの絵を裏返す
        view = 2 if abs(dx) > abs(dy) else 0 if dy > 0 else 1
        step = 1 + int(play.t * 7 + i) % 2 if play.moving[i] else 0
        z, img = self.zoom, self.bodies[side][view][step]
        y = py - 6 * z  # 頭の上端

        def gun() -> None:
            kind = play.guns[i]
            near, far, thick = BARREL[kind]
            swing = play.swing(i)
            turn = spot[2] if swing is None else spot[2] + swing * 2.6 - 1.3  # 殴るときは横に振り抜く
            dx, dy = math.cos(turn), math.sin(turn)
            wide, flat = max(1, round(thick * z)), abs(dx) > abs(dy)

            def rod(a: float, b: float, w: int, color: str, up: float = 0) -> None:
                """手元から a〜b の長さの棒。w は太さ、up は上へずらす量。"""
                for o in range(w):
                    u, v = (0, o - w // 2) if flat else (o - w // 2, 0)
                    pyxel.line(px + dx * a * z + u, py + (2 - up + dy * a) * z + v, px + dx * b * z + u, py + (2 - up + dy * b) * z + v, C[color])

            rod(near, far + 1 / z, wide + 2, "black")
            rod(near, far, wide, GUN[kind])
            if kind == 0:  # 太い銃口
                rod(far - 1.5, far, wide, "white")
            elif kind == 1:  # 下に突き出た弾倉
                rod(5, 6, round(2 * z), f"{GUN[kind]}_dark", -2)
            else:  # 照準器
                rod(4, 7, round(2 * z), "white", 2)

        if view == 1:  # 背中を向けているときは、銃が体の向こう側
            gun()
        pyxel.blt(px - 4 + (z - 1) * 0.5, y + 9 * (z - 1) / 2, img, 0, 0, -9 if view == 2 and dx < 0 else 9, 9, HOLE, scale=z)  # 拡大は絵の中心から広がる
        if view != 1:
            gun()
        wide = round(12 * z)
        pyxel.rect(px - wide // 2 - 1, y - 4, wide + 2, 3, C["black"])
        pyxel.rect(px - wide // 2, y - 3, max(1, wide * p[3] / 100), 1, C["leaf" if p[3] > 35 else "gold"])

    def names(self, play: Playback) -> None:
        """選手の名前。ほかの名前や選手に重なるときは省く。実況が触れている選手は talk が必ず出す。"""
        alive = [self.at(play.spots[i]) for i, p in enumerate(play.frame[5]) if p[3] > 0]
        up = round(6 * self.zoom) + 15  # 体力の棒の上
        used = [(x, y - up) for x, y in (self.at(play.spots[i]) for i in play.talk)]
        for i, p in enumerate(play.frame[5]):
            x, y = self.at(play.spots[i])
            y -= up
            if p[3] <= 0 or i in play.talk or any(abs(x - a) < 20 and -4 < b - y < 17 for a, b in alive):
                continue
            if all(abs(x - a) > 32 or abs(y - b) > 11 for a, b in used):
                self.ui.text(x, y, play.names[i], "text", align=0.5, shade=True)
                used.append((x, y))

    def fallen(self, i: int, p: list, play: Playback) -> None:
        """倒れた所に立つ墓標と、復帰までの秒数。退場した選手には秒数を出さない。"""
        x, y = self.at(p)
        pyxel.blt(x - 3, y - 4, self.graves[i // 5], 0, 0, 7, 7, HOLE, scale=self.zoom)
        if p[5] >= 0:
            self.ui.text(x, y - 12 - round(3 * self.zoom), str(math.ceil(p[5])), TEAM[i // 5], align=0.5, shade=True)

    def shots(self, play: Playback) -> None:
        for by, x1, y1, x2, y2, hit in play.shots():
            a, b, color = self.at((x1, y1)), self.at((x2, y2)), C[TEAM[by // 5]]
            if play.guns[by] == 0:  # 散弾は、数本に広がる
                turn, far = math.atan2(b[1] - a[1], b[0] - a[0]), math.hypot(b[0] - a[0], b[1] - a[1])
                for k in (-2, -1, 1, 2):
                    pyxel.line(*a, a[0] + math.cos(turn + k * 0.07) * far * 0.85, a[1] + math.sin(turn + k * 0.07) * far * 0.85, color)
            elif play.guns[by] == 2:  # 狙撃は、太く明るい1本
                for u, v in ((1, 0), (0, 1), (-1, 0), (0, -1)):
                    pyxel.line(a[0] + u, a[1] + v, b[0] + u, b[1] + v, color)
            pyxel.line(*a, *b, C["white"] if play.guns[by] == 2 else color)
            r = 2 if hit >= 0 else 1  # 当たった所には十字の火花
            for u, v in ((r, 0), (0, r)):
                pyxel.line(b[0] - u, b[1] - v, b[0] + u, b[1] + v, C["white" if hit >= 0 else "dim"])

    def swings(self, play: Playback) -> None:
        """武器で殴った軌跡と、当たった所の衝撃。"""
        z = self.zoom
        for t, by, victim in play.strikes:
            age = play.scene - t
            if not 0 <= age < 0.9:
                continue
            (ax, ay), (bx, by_) = self.at(play.spots[by]), self.at(play.spots[victim])
            if age < SWING:  # 振り抜いた後に残る、三日月形の軌跡
                turn, u = math.atan2(by_ - ay, bx - ax), age / SWING
                for k in range(int(24 * u) + 1):
                    a = turn - 1.3 + 2.6 * k / 24
                    thick = (1 + 3 * math.sin(math.pi * k / 24)) * z
                    if k / 24 > u - 0.7:
                        pyxel.rect(ax + math.cos(a) * 13 * z - thick / 2, ay + math.sin(a) * 13 * z - thick / 2, thick, thick, C["white" if k / 24 > u - 0.3 else TEAM[by // 5]])
                for k in range(8):  # とげのある星形の衝撃
                    a, far = k * math.pi / 4 + 0.4, (13 if k % 2 else 8) * (0.5 + u) * z
                    pyxel.line(bx + math.cos(a) * far * 0.4, by_ + math.sin(a) * far * 0.4, bx + math.cos(a) * far, by_ + math.sin(a) * far, C["gold"])
            both = any(u == t and k == victim and v == by for u, k, v in play.strikes)
            if age % 0.2 < 0.14 and not (both and by > victim):  # 相打ちなら、2人の間に1つだけ出す
                x, y = ((ax + bx) / 2, min(ay, by_)) if both else (bx, by_)
                self.ui.text(x, y - 24 - 6 * z - age * 7, "相打ち！" if both else "ドカッ！", "gold", MID, 0.5, shade=True)

    def bursts(self, play: Playback) -> None:
        """倒された瞬間に飛び散るドットと、ヘッドショットの表示。"""
        for t, _, victim, head in play.rec["kills"]:
            age = play.scene - t
            if not 0 <= age < 1.2:
                continue
            x, y = self.at(play.spots[victim])
            if age < 0.5:
                for k in range(8):
                    a, far = k * math.pi / 4, (3 + age * 36) * self.zoom
                    size = (3 if age < 0.2 else 2) * self.zoom
                    pyxel.rect(x + math.cos(a) * far - 1, y + math.sin(a) * far - 1, size, size, C["white" if k % 2 else TEAM[victim // 5]])
            if head and age % 0.2 < 0.14:
                self.ui.text(x, y - 24 - 6 * self.zoom - age * 7, "HEADSHOT!", "gold", MID, 0.5, shade=True)

    def talk(self, play: Playback) -> None:
        """実況が触れている選手。金の枠で囲み、名前の上で矢印を弾ませる。"""
        for i in play.talk:
            x, y = self.at(play.spots[i])
            r, up = round(11 * self.zoom) + int(play.clock * 5) % 2, round(6 * self.zoom)
            for u, v in ((-1, -1), (1, -1), (-1, 1), (1, 1)):  # 四隅だけの枠
                pyxel.line(x + u * r, y + v * r, x + u * (r - 4), y + v * r, C["gold"])
                pyxel.line(x + u * r, y + v * r, x + u * r, y + v * (r - 4), C["gold"])
            self.ui.text(x, y - 20 - up, play.names[i], "gold", MID, 0.5, shade=True)
            top = y - 27 - up - int(play.clock * 5) % 2 * 2
            pyxel.tri(x - 4, top, x + 4, top, x, top + 4, C["gold"])
