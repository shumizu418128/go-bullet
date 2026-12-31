"""演出の部品。文字の動き、光、紙吹雪など。どれも経過秒数だけから描く。"""

import math

import pyxel
from ui import MID, C, Ui, W

BOTTOM = 301  # 演出を出す範囲の下端(字幕の上)


def ease(u: float) -> float:
    """0から1へ、はじめ速く、終わりはゆっくり。"""
    u = max(0.0, min(1.0, u))
    return 1 - (1 - u) ** 3


def slam(t: float, size: float) -> float:
    """奥から叩きつけられる文字の大きさ。着地した後は、わずかに脈打つ。"""
    return size * (1 + 3 * (1 - t / 0.14)) if t < 0.14 else size * (1 + 0.05 * math.exp(-(t - 0.14) * 4) * math.cos(t * 40))


def noise(i: int) -> float:
    """番号ごとに決まった、0〜1のばらばらな値。"""
    return math.sin(i * 127.1 + 11.7) * 43758.5453 % 1


def flash(t: float) -> None:
    if 0 <= t < 0.25:
        pyxel.dither(1 - t / 0.25)
        pyxel.rect(0, 0, W, BOTTOM, C["white"])
        pyxel.dither(1)


def shade(depth: float) -> None:
    pyxel.dither(depth)
    pyxel.rect(0, 0, W, BOTTOM, C["black"])
    pyxel.dither(1)


def rays(t: float, x: float, y: float, a: int, b: int, n: int = 12) -> None:
    """中心から広がって回る光。"""
    for k in range(n * 2):
        u, v = (t * 0.35 + (k + o) * math.pi / n for o in (0, 1))
        pyxel.tri(x, y, x + math.cos(u) * 480, y + math.sin(u) * 480, x + math.cos(v) * 480, y + math.sin(v) * 480, a if k % 2 else b)


def streaks(t: float, x: float, w: float, top: int, bottom: int, color: int, way: int) -> None:
    """横に流れる勢いの線。"""
    for k in range((bottom - top) // 9):
        far = 30 + noise(k) * 90
        at = (noise(k + 50) * w + way * t * (500 + noise(k + 90) * 500)) % (w + far) - far
        a, b = max(0, at), min(w, at + far)
        if a < b:
            pyxel.line(x + a, top + k * 9 + 4, x + b, top + k * 9 + 4, color)


def ticker(ui: Ui, t: float, y: int, words: str, way: int, color: str = "gold") -> None:
    """文字が流れ続ける帯。"""
    pyxel.rect(0, y, W, 17, C[color])
    pyxel.rect(0, y + 1, W, 1, C["black"])
    pyxel.rect(0, y + 15, W, 1, C["black"])
    s = words + " ★ "
    w = ui.width(s, MID)
    x = (way * t * 90) % w - w
    while x < W:
        ui.text(x, y + 2, s, "black", MID)
        x += w


def confetti(t: float, colors: tuple[str, ...]) -> None:
    for i in range(180):
        fall = 40 + noise(i) * 70
        y = (noise(i + 200) * BOTTOM + t * fall) % (BOTTOM + 60) - 30
        if y < t * 260 - 30:  # 上から順に降りはじめる
            x = noise(i + 400) * W + math.sin(t * 3 + i) * 8
            wide = abs(math.sin(t * 6 + i)) > 0.5  # くるくる裏返る
            pyxel.rect(x, y, 5 if wide else 2, 3 if wide else 5, C[colors[i % len(colors)]])


def fireworks(t: float, colors: tuple[str, ...]) -> None:
    for k in range(6):
        u = t + k * 0.27
        n, age = int(u / 1.5) * 7 + k, u % 1.5
        x, y = 50 + noise(n) * (W - 100), 30 + noise(n + 31) * 130
        if age < 0.3:  # 打ち上げ
            pyxel.line(x, y + (0.3 - age) * 500, x, y + (0.3 - age) * 500 + 10, C["gold"])
        elif age < 1.3:
            far = ease((age - 0.3) / 0.8) * 70
            for j in range(20):
                a, r = j * math.pi / 10, far * (1 if j % 2 else 0.6)
                size = 4 if age < 0.8 else 3 if age < 1.1 else 2
                pyxel.rect(x + math.cos(a) * r, y + math.sin(a) * r + (age - 0.3) ** 2 * 18, size, size, C[colors[(n + j % 2) % len(colors)]])


def squad(faces: list, x: float, y: float, gap: float, scale: int, t: float, wild: bool) -> None:
    """並んだ5人。wild なら跳ね回る。"""
    for i in range(5):
        hop = abs(math.sin(t * (7 if wild else 4) + i * 0.9)) * (16 if wild else 4)
        img = faces[0][1 + int(t * 8 + i) % 2 if wild else 0]
        pyxel.dither(0.5)
        pyxel.elli(x + (i - 2) * gap - 16, y + 15, 32, 7, C["black"])
        pyxel.dither(1)
        pyxel.blt(x + (i - 2) * gap - 4.5, y - 4.5 - hop, img, 0, 0, 9, 9, C["floor"], scale=scale)
