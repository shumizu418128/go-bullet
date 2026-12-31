"""色、文字、ボタン。640×360 のドット絵として描き、ブラウザが整数倍に拡大する。"""

import pyxel

W, H = 640, 360
PALETTE = {
    "back": 0x10101E, "panel": 0x1C1C34, "raise": 0x30305A, "edge": 0x6468A0, "dim": 0xA0A4CC, "text": 0xF4F0E0, "white": 0xFFFFFF, "black": 0x000000,
    "red": 0xF85848, "red_dark": 0x98283C, "red_land": 0x3C1C2A, "blue": 0x50A0F8, "blue_dark": 0x2850A0, "blue_land": 0x182650, "gold": 0xF8D040, "gold_dark": 0x806020,
    "floor": 0x24243C, "dot": 0x383858, "wall": 0x8088A8, "wall_light": 0xB0B8D0, "wall_dark": 0x484E70,
    "water": 0x106870, "wave": 0x40B0B0, "wave2": 0x40B0B0, "bush": 0x1C6034, "leaf": 0x48A848, "skin": 0xF8C898,
    "orange": 0xF88830, "orange_dark": 0xA04818, "lime": 0xA0E050, "lime_dark": 0x4C8830, "violet": 0xD888F8, "violet_dark": 0x8040B8,
}  # fmt: skip
C = {name: i for i, name in enumerate(PALETTE)}
TEAM, DARK, LAND = ("red", "blue"), ("red_dark", "blue_dark"), ("red_land", "blue_land")
GUN = ("orange", "lime", "violet")  # 銃の色。近距離、中距離、遠距離。どの画面でも同じ色を使う
SMALL, MID, BIG = 10, 12, 24  # 文字の大きさ。BIG は MID を2倍に拡大したもの


class Ui:
    """押された所は update で控え、draw で使う。描画が1コマ飛んでも、クリックを取りこぼさない。"""

    def __init__(self, folder: str):
        self.fonts = {n: pyxel.Font(f"{folder}umplus_j{n}r.bdf") for n in (SMALL, MID)}
        self.click: tuple[int, int] | None = None

    def width(self, s: str, size: int) -> int:
        return self.fonts[MID].text_width(s) * 2 if size == BIG else self.fonts[size].text_width(s)

    def text(self, x: float, y: float, s: str, color: str = "text", size: int = SMALL, align: float = 0, shade: bool = False) -> int:
        """align は x をどこに合わせるか(0=左端、0.5=中央、1=右端)。shade は地図の上でも読めるよう縁を付ける。"""
        w = self.width(s, size)
        x, y = int(x - w * align), int(y)
        if size == BIG:
            self.big(x, y, s, color)
            return w
        if shade:
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1)):
                pyxel.text(x + dx, y + dy, s, C["black"], self.fonts[size])
        pyxel.text(x, y, s, C[color], self.fonts[size])
        return w

    def big(self, x: int, y: int, s: str, color: str) -> None:
        """2倍の文字。小さな絵に書いてから、影を付けて拡大する。"""
        w, h, key = self.width(s, MID), 14, C["back"]
        if not w:
            return
        img = pyxel.Image(w, h)
        for d, c in ((2, C["black"]), (0, C[color])):
            img.cls(key)
            img.text(0, 0, s, c, self.fonts[MID])
            pyxel.blt(x + w / 2 + d, y + h / 2 + d, img, 0, 0, w, h, key, scale=2)  # 拡大は絵の中心から広がる

    def stamp(self, x: float, y: float, s: str, color: str, scale: float, low: str = "", edge: str = "black", rotate: float = 0) -> None:
        """演出用の大きな文字。(x, y) が中心。low を渡すと下半分の色が変わり、金属の飾り文字のようになる。"""
        w, h = self.width(s, MID) + 4, 16
        img = pyxel.Image(w, h)
        img.cls(C["back"])
        font = self.fonts[MID]
        for dx, dy in ((-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1)):
            img.text(2 + dx, 2 + dy, s, C[edge], font)
        img.text(2, 2, s, C[color], font)
        if low:
            img.clip(0, 8, w, 8)
            img.text(2, 2, s, C[low], font)
        pyxel.blt(x - w / 2, y - h / 2, img, 0, 0, w, h, C["back"], rotate=rotate, scale=scale)

    def over(self, x: float, y: float, w: float, h: float) -> bool:
        return x <= pyxel.mouse_x < x + w and y <= pyxel.mouse_y < y + h

    def hit(self, x: float, y: float, w: float, h: float) -> bool:
        """この枠が押されたか。押されたら、重なったほかの枠には渡さない。"""
        if not self.click or not (x <= self.click[0] < x + w and y <= self.click[1] < y + h):
            return False
        self.click = None
        return True

    def window(self, x: float, y: float, w: float, h: float, color: str = "text") -> None:
        """昔のRPG風の、角の丸い枠。"""
        pyxel.rect(x + 1, y, w - 2, h, C["back"])
        pyxel.rect(x, y + 1, w, h - 2, C["back"])
        pyxel.rectb(x + 2, y + 1, w - 4, h - 2, C[color])
        pyxel.rectb(x + 1, y + 2, w - 2, h - 4, C[color])
        pyxel.rectb(x + 2, y + 2, w - 4, h - 4, C["back"])

    def button(self, x: float, y: float, w: float, h: float, label: str, on: bool = False, enabled: bool = True, size: int = SMALL) -> bool:
        x, w = int(x), int(w)
        hover = enabled and self.over(x, y, w, h)
        pyxel.rect(x + 1, y, w - 2, h, C["black"])
        pyxel.rect(x, y + 1, w, h - 2, C["black"])
        pyxel.rect(x + 1, y + 1, w - 2, h - 3, C["gold" if on else "edge" if hover else "raise"])
        pyxel.line(x + 1, y + 1, x + w - 2, y + 1, C["text" if on else "edge"])  # 上の縁だけ明るくして、出っ張って見せる
        self.text(x + w / 2, y + (h - size) // 2, label, "black" if on else "text" if enabled else "edge", size, 0.5)
        return enabled and self.hit(x, y, w, h)

    def pointer(self) -> None:
        """マウスの矢印。Pyxel 標準のものは、配色を変えると色が崩れる。"""
        x, y = pyxel.mouse_x, pyxel.mouse_y
        for i, n in enumerate((1, 2, 3, 4, 5, 6, 7, 8, 5, 2)):
            pyxel.line(x, y + i, x + n, y + i, C["black"])
            if 0 < i < 9:
                pyxel.line(x + 1, y + i, x + n - 1, y + i, C["white"])
