"""mulberry32: シードが同じなら、Rust 側と同じ列を返す乱数。"""

M = 0xFFFFFFFF


class Rng:
    def __init__(self, seed: int):
        self.a = seed & M

    def __call__(self) -> float:
        """0以上1未満の乱数。"""
        self.a = (self.a + 0x6D2B79F5) & M
        t = self.a
        t = (t ^ (t >> 15)) * (t | 1) & M
        t ^= (t + ((t ^ (t >> 7)) * (t | 61) & M)) & M
        return (t ^ (t >> 14)) / 4294967296

    def below(self, n: int) -> int:
        return int(self() * n)
