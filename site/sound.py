"""BGMと効果音。曲は Pyxel の自動作曲(gen_bgm)で作る。実況の声はブラウザ側(bridge.js)で鳴らす。"""

import pyxel

BGM = (0, 1, 2, 3)  # 曲に使うチャンネル
SE = (4, 5, 6)  # 効果音に使うチャンネル
CLOCK = (7,)  # 秒読みに使うチャンネル。撃破などの音を途切れさせないよう、分けておく
LOUD, SOFT = 0.055, 0.022  # 曲の音量。実況が話している間は小さくする
PUNCH = 0.28  # 効果音の音量。Pyxel の標準は 0.125
# 曲調の番号(0〜7)、キーの上げ幅、つなげる曲の番号。1曲は10〜20秒なので、4つつないで飽きにくくする
TRACKS = {
    "menu": (0, 0, (3, 8, 3, 21)),
    "battle0": (6, 0, (1, 5, 1, 12)),
    "battle1": (6, 2, (7, 18, 7, 30)),
    "battle2": (6, -2, (24, 9, 24, 41)),
    "climax": (7, 3, (2, 11, 2, 27)),
    "break": (0, 3, (5, 14, 5, 26)),  # ラウンドの合間、統計を見る間
    "victory": (1, 2, (4, 16, 4, 33)),
}
# 効果音。チャンネルごとの (音の高さ, 音色, 音量, 効果, 1音の長さ)。長さは120で1秒
EFFECTS = {
    # 撃破。何度も鳴り、実況とも重なるので、0.3秒前後の短い音にする
    "kill": [("g3c3f2c2g1c1", "s", "776543", "nnnnnf", 5), ("c3g1c1c1", "n", "7653", "nnnf", 6)],
    "headshot": [("c4g4g4g4g4g4", "p", "777653", "nnvvvf", 7), ("e3c4c4c4c4c4", "s", "665432", "nnnnnf", 7), ("c4c2c1c1", "n", "7643", "nnnf", 6)],
    # 武器で殴った。低く重い一打の後に、短い余韻
    "melee": [("g1c1c1c0c0", "p", "77753", "nnnff", 7), ("c4c2c1c1", "n", "7762", "nnff", 7), ("c2g1c1c1", "s", "7642", "nnff", 7)],
    # ラウンド最初の撃破。鋭い一撃の後に、短い合図が2つ続く
    "first": [("g4c3c2c4c4g4g4g4g4", "s", "775677764", "nnfnnvvvf", 8), ("c3c2c1g3g3c4c4c4c4", "p", "775666653", "nnfnnvvvf", 8), ("c4c2c1c1c1c1", "n", "776532", "nnnnnf", 8)],
    # 時間切れまでの秒読み。残り10秒の知らせ、1秒ごとの音、残り3秒からの高い音
    "alarm": [("a3a3ra3a3ra4a4a4a4", "p", "7707707764", "nnnnnnnnnf", 6)],
    "tick": [("e3e3", "p", "62", "nf", 5)],
    "tock": [("b3b3b3", "p", "763", "nnf", 6)],
    "whoosh": [("c1e1g1c2e2g2c3e3g3c4", "n", "1223345677", "n", 5)],
    "crash": [("c3g2c2g1c1c1c1c1", "n", "77765432", "f", 12), ("c1c1c0c0", "p", "7654", "f", 20)],
    "drum": [("c1rc1rc1c1c1c1c1c1c1c1c1c1c1c1", "n", "3040445556667777", "f", 9)],
    "start": [("c3c4c4c4c4c4", "s", "777654", "vvvvvf", 14), ("g2g3g3g3g3g3", "s", "666543", "vvvvvf", 14), ("c2c1g0c0c0c0", "n", "776543", "f", 14)],
    # 支配が10秒に達したとき。駆け上がって、高い音で止まる
    "surge": [("c3e3g3c4e4g4g4g4", "s", "55667764", "nnnnnvvf", 7), ("c2c2g2g2c3c3c3c3", "p", "55666653", "nnnnnvvf", 7), ("c1e1g1c2c3g1c1c1", "n", "23467532", "nnnnnnnf", 7)],
    "round": [("c3e3g3c4rg3c4c4c4", "s", "777777765", "nnnnnnvvf", 11), ("g2c3e3g3re3g3g3g3", "p", "666666654", "nnnnnnvvf", 11), ("c1c1c1c2rc1c2c2c2", "t", "7", "nnnnnnnnf", 11)],
    "draw": [("e3d3c3b2b2b2", "p", "766543", "nnnvvf", 18)],
    "fanfare": [
        ("g3g3g3rg3rg3rc4c4c4c4b-3b-3b-3b-3d4d4d4d4c4rd4re4e4e4e4e4e4e4e4", "s", "7", "nnnnnnnnnnnnnnnnnnnnnnnnvvvvvvvf", 9),
        ("e3e3e3re3re3re3e3e3e3f3f3f3f3f3f3f3f3g3rg3rg3g3g3g3g3g3g3g3", "s", "5", "nnnnnnnnnnnnnnnnnnnnnnnnvvvvvvvf", 9),
        ("c2c2c2rc2rc2rc2c2g1g1b-1b-1f1f1b-1b-1f1f1g1rg1rc2c2c1c1c2c2c1c1", "t", "7", "n", 9),
    ],
}  # fmt: skip


class Audio:
    def __init__(self):
        while len(pyxel.channels) <= max(CLOCK):
            pyxel.channels.append(pyxel.Channel())
        self.on = True
        self.track = ""
        self.songs: dict[str, list[list[pyxel.Sound]]] = {}
        self.effects: dict[str, list[pyxel.Sound]] = {}
        for ch in BGM:
            pyxel.channels[ch].gain = LOUD
        for ch in SE + CLOCK:
            pyxel.channels[ch].gain = PUNCH

    def song(self, name: str) -> list[list[pyxel.Sound]]:
        """チャンネルごとの曲。同じ曲調なら長さがそろうので、つないでもずれない。"""
        if name not in self.songs:
            preset, key, seeds = TRACKS[name]
            parts = [pyxel.gen_bgm(preset, key, 3, seed) for seed in seeds]
            self.songs[name] = [[melody(p[ch]) for p in parts] for ch in BGM]
        return self.songs[name]

    def music(self, name: str) -> None:
        """曲を切り替える。同じ曲なら流し続け、空文字なら止める。"""
        name = name if self.on else ""
        if name == self.track:
            return
        self.track = name
        for ch in BGM:
            pyxel.stop(ch)
        if name:
            for ch, sounds in zip(BGM, self.song(name)):
                pyxel.play(ch, sounds, loop=True)

    def duck(self, talking: bool) -> None:
        """実況の声が聞き取れるよう、話している間は曲を小さくする。"""
        goal = SOFT if talking else LOUD
        for ch in BGM:
            pyxel.channels[ch].gain += (goal - pyxel.channels[ch].gain) * 0.25

    def effect(self, name: str) -> None:
        if not self.on:
            return
        if name not in self.effects:
            self.effects[name] = [note(*x) for x in EFFECTS[name]]
        for ch, sound in zip(CLOCK if name in ("alarm", "tick", "tock") else SE, self.effects[name]):
            pyxel.play(ch, sound)

    def toggle(self) -> None:
        self.on = not self.on
        if not self.on:
            for ch in SE + CLOCK:
                pyxel.stop(ch)


def melody(mml: str) -> pyxel.Sound:
    s = pyxel.Sound()
    s.mml(mml)
    return s


def note(notes: str, tones: str, volumes: str, effects: str, speed: int) -> pyxel.Sound:
    s = pyxel.Sound()
    s.set(notes, tones, volumes, effects, speed)
    return s
