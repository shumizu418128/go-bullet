"""画面と読み上げの両方で使う呼び名と、煽りの文。"""

SIDES = "赤青"
# 対戦紹介でチーム名の下に出す決めぜりふ
MOTTO = {
    "強襲": "守りごと、ぶち破る！",
    "挟撃": "前も後ろも、逃げ場なし！",
    "籠城": "この砦は、明け渡さない！",
    "速攻": "考える暇は、与えない！",
    "包囲": "全員で囲み、全員で討つ！",
    "占領": "この場所は、もらった！",
}


def best_of(target: int) -> str:
    """試合形式の呼び名。2ラウンド先取なら、最大3ラウンドなのでBO3。"""
    return f"BO{target * 2 - 1}"


def revival(respawns: int | None) -> str:
    """復帰の決まりの呼び名。"""
    return "無限" if respawns is None else f"{respawns}回まで" if respawns else "なし"


def verdict(winner: str) -> tuple[str, str]:
    """ラウンドの勝敗の (文, 色)。"""
    return {"red": ("赤の勝ち", "red"), "blue": ("青の勝ち", "blue")}.get(winner, ("引き分け", "dim"))


def hype(rec: dict) -> str:
    """ラウンド前の煽り。勝ち星から分かる事実だけで煽る。"""
    q = rec["series"]
    wins, target = q["wins"], q["target"]
    point = [w == target - 1 for w in wins]
    if target == 1:
        return "一発勝負！負けたら終わりだ！"
    if all(point):
        return "最終決戦！勝った方が、すべてを取る！"
    if any(point):
        s = point.index(True)
        return f"{SIDES[s]}、マッチポイント！{SIDES[1 - s]}はもう後がない！"
    if q["round"] == 1:
        return f"先に{target}つ取った方の勝ちだ！"
    if wins[0] == wins[1]:
        return f"{wins[0]}対{wins[1]}、まったくの互角！"
    s = int(wins[1] > wins[0])
    return f"{SIDES[s]}が{max(wins)}対{min(wins)}でリード！{SIDES[1 - s]}、巻き返せるか！"


def names(rec: dict) -> str:
    return "！".join(f"{SIDES[s]}、{t['label']}" for s, t in enumerate(rec["teams"])) + "！"


def is_climax(rec: dict) -> bool:
    """このラウンドで試合が決まるかもしれないか。"""
    return max(rec["series"]["wins"]) == rec["series"]["target"] - 1
