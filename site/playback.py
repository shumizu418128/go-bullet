"""試合の記録を再生する。先の展開は、再生が追いつくまで画面に出さない。"""

import math
import re
from bisect import bisect_right

CAPTION_HOLD = 1.5  # 言い終えた字幕を残しておく秒数
SWING = 0.3  # 殴る動きを見せる秒数
SURGE = 10  # 支配が合計で何秒に達したら、勢いづいた演出を出すか
LINGER = 0.2  # 撃破でラウンドが終わったとき、その瞬間を見せるために、決着の演出を遅らせる秒数
TYPING = 45  # 字幕を1秒に何文字ずつ出すか


class Playback:
    def __init__(self, rec: dict, live: bool):
        self.rec, self.live = rec, live
        self.frames, self.times = rec["frames"], [f[0] for f in rec["frames"]]
        self.names = [n for t in rec["teams"] for n in t["names"]]
        self.guns = [g for t in rec["teams"] for g in t.get("guns", [1] * 5)]  # 0=近距離 1=中距離 2=遠距離。銃ができる前の記録は、全員が中距離
        self.swapped = {s * 5 + i for s, t in enumerate(rec["teams"]) for i, _ in t.get("swaps", [])}  # このラウンドの前に持ち替えた選手
        self.strikes = rec.get("strikes", [])  # 武器で殴った撃破 (時刻, 殴った選手, 倒れた選手)。できる前の記録にはない
        self.first = self.opening(rec["kills"])  # ラウンド最初の撃破
        self.called = re.compile(f"([赤青](?:の(?:{'|'.join(self.names)}))?|{'|'.join(self.names)})")  # 字幕で色を付ける、チームと選手の呼び名
        self.goal = rec.get("goal", 20)  # 勝つのに要る支配時間
        # 支配が SURGE 秒に達した時刻。10秒で勝つ試合では決着と重なるので、出さない
        self.surged = [next((f[0] for f in self.frames if f[2][s] >= SURGE - 1e-6 and self.goal > SURGE), math.inf) for s in (0, 1)]
        self.end = self.times[-1]
        self.t = 0.0  # 再生位置(試合の中の秒)
        self.seen = 0.0  # これまでに見た一番先の位置
        self.linger = LINGER if rec["result"].get("reason") == "wipe" else 0.0
        self.after = -self.linger  # 決着の演出が始まってからの実時間。最後の撃破を見せている間は負。最後の実況を順に出すためにも使う
        self.clock = 0.0  # 演出用の実時間
        self.paused = False
        self.stats: dict | None = None  # 決着の後に数える、このラウンドの統計
        self.speed = 1.0
        self.said = -1  # 最後に読み上げた文
        self.move(0)

    @property
    def over(self) -> bool:
        return self.t >= self.end

    @property
    def ended(self) -> bool:
        """決着の演出に入ったか。撃破で終わったときは、試合が止まってから少し遅れる。"""
        return self.over and self.after >= 0

    @property
    def scene(self) -> float:
        """撃破や弾を描くための時刻。試合が終わった後も進み、最後の撃破が途中で固まらない。"""
        return self.t + self.after + self.linger

    def move(self, dt: float) -> None:
        """実時間で dt 秒進める。"""
        self.clock += dt
        if not self.paused:
            if self.over:
                self.after += dt
            self.t = min(self.end, self.t + dt * self.speed)
        self.seen = max(self.seen, self.t)
        self.index = min(max(0, bisect_right(self.times, self.t) - 1), len(self.frames) - 1)
        self.frame = self.frames[self.index]
        self._spots()
        self._caption()

    def seek(self, t: float) -> None:
        """好きな位置へ移る。初めて見る試合では、まだ見ていない所へは進めない。"""
        self.t = max(0.0, min(self.seen if self.live else self.end, t))
        self.after = -self.linger
        self.said = -1
        self.move(0)

    def swap(self, rec: dict) -> None:
        """途中で指示が出て、この先が変わった記録に差し替える。見ていた所までは同じなので、続きから再生する。"""
        t, clock, said, old = self.seen, self.clock, self.said, self.rec["lines"]
        kept = old[said] if 0 <= said < len(old) else None
        speed, paused = self.speed, self.paused
        self.__init__(rec, self.live)
        self.t = self.seen = min(t, self.end)
        self.clock, self.speed, self.paused = clock, speed, paused
        self.move(0)
        # もう読み上げた文は、読み直さない
        self.said = next((i for i, x in enumerate(rec["lines"]) if kept and x[0] == kept[0] and x[2] == kept[2]), -1)

    def _spots(self) -> None:
        """選手の位置と向き。記録は0.1秒ごとなので、間を補ってなめらかに動かす。"""
        a, b = self.frame, self.frames[min(self.index + 1, len(self.frames) - 1)]
        u = (self.t - a[0]) / (b[0] - a[0]) if b[0] > a[0] else 0
        self.spots, self.moving = [], []
        for p, q in zip(a[5], b[5]):
            self.moving.append(abs(q[0] - p[0]) + abs(q[1] - p[1]) > 0.1)
            if p[3] <= 0 or q[3] <= 0:
                self.spots.append((p[0], p[1], p[2]))
            else:
                turn = (q[2] - p[2] + math.pi) % (2 * math.pi) - math.pi
                self.spots.append((p[0] + (q[0] - p[0]) * u, p[1] + (q[1] - p[1]) * u, p[2] + turn * u))

    def _caption(self) -> None:
        # 最後の撃破を見せている間は、決着の実況もまだ出さない
        lines, now = self.rec["lines"], self.t + self.after if self.ended else self.t - 1e-6 * self.over
        self.line = bisect_right(lines, now, key=lambda x: x[0]) - 1
        self.now = now
        line = lines[self.line] if self.line >= 0 else None
        self.caption = line[2] if line and (self.over or now < line[1] + CAPTION_HOLD) else ""
        self.talking = bool(line) and now < line[1]  # 実況が話している最中か
        self.letters = int((now - line[0]) * TYPING / max(1, self.speed)) + 1 if line else 0  # 字幕を何文字目まで出すか
        self.talk = line[3] if line and now < line[1] + 0.3 else []

    def shots(self) -> list:
        """今見えている弾。0.16秒だけ残す。"""
        return [s for f in self.frames[max(0, self.index - 1) : self.index + 1] if self.scene - f[0] < 0.16 for s in f[4]]

    @staticmethod
    def opening(kills: list) -> list:
        """最初の撃破。両チームが同時に倒したときは、それぞれの1つ目を返す。"""
        same = [k for k in kills if k[0] == kills[0][0]]
        return same[:1] + [k for k in same if k[1] // 5 != same[0][1] // 5][:1]

    def fell(self, before: float) -> str:
        """before から今までに起きた撃破の効果音。ラウンド最初の撃破、殴った、ヘッドショット、ふつうの撃破の順に優先する。なければ空文字。"""
        heads = [head for t, _, _, head in self.rec["kills"] if before < t <= self.t]
        if self.first and before < self.first[0][0] <= self.t:
            return "first"
        if any(before < t <= self.t for t, _, _ in self.strikes):
            return "melee"
        return "headshot" if any(heads) else "kill" if heads else ""

    def swing(self, i: int) -> float | None:
        """選手が武器を振っている最中なら、振り始めを0、振り終わりを1とした進み具合。"""
        return next(((self.scene - t) / SWING for t, by, _ in self.strikes if by == i and 0 <= self.scene - t < SWING), None)

    def surges(self, before: float) -> bool:
        """before から今までに、支配が10秒に達したチームがあるか。"""
        return any(before < t <= self.t for t in self.surged)

    def lives(self, i: int) -> int:
        """復帰に限りがある試合で、選手に残っている命。今の1つと、まだ使っていない復帰の回数。倒れている間は、使える復帰の回数だけ。"""
        return self.rec["respawns"] + 1 - sum(victim == i and t <= self.frame[0] + 1e-6 for t, _, victim, _ in self.rec["kills"])

    def to_say(self) -> str | None:
        """今読み始めるべき文。始まりを大きく過ぎた文は読まない。"""
        if self.line < 0 or self.line == self.said or self.paused:
            return None
        self.said = self.line
        line = self.rec["lines"][self.line]
        return line[2] if self.now - line[0] < 0.8 * max(1, self.speed) and self.speed <= 2 else None

    def wins(self) -> list[int]:
        """勝ち星。決着の場面まで来たら、このラウンドの分も数える。"""
        winner = self.rec["result"]["winner"] if self.ended else ""
        return [n + (winner == t) for n, t in zip(self.rec["series"]["wins"], ("red", "blue"))]
