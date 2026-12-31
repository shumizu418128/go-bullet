"""遺伝子の並びと、選手の性格。点数の計算そのものは Rust(core/src/policy.rs)にある。

遺伝子の並び(1チーム分):
    [0, NW)      行動×判断材料の重み。5人で共有する「チームの戦術」。-2.5〜2.5
    [NW, +30)    5人×6種の性格のずれ。±TRAIT_RANGE
    [.., +6)     性格の効きの強さ。下限があるので、性格を無効にはできない
    [.., 残り)   戦法。拠点に残る人数や撃ち合いの間合いなど、共通ルールの強さ。一覧は core/src/style.rs
"""

from .games import INFO

ACTIONS = ["PUSH", "HOLD", "FLANK", "RETREAT", "RELOAD"]
FEATURES = (
    "基本の好み 敵が見えている 敵が近い 敵の目撃情報 体力の減り 撃たれている 弾の減り 弾切れ 拠点にいる 拠点内の味方 近くの味方 "
    "数の不利 敵の支配が進行 自軍の支配が進行 残り時間の少なさ 横や背後の音 味方が到着間近 味方の脱落 遮蔽の陰にいる 味方がリロード中 陣地の優勢 負けの危険が勝る"
).split()
TRAITS = 6
TRAIT_RANGE = 0.2
NF = len(FEATURES)
NW = len(ACTIONS) * NF
PLAIN = NW + 5 * TRAITS + TRAITS  # 戦法の遺伝子が始まる位置。以前の進化結果は、ここまでの長さ
STYLES: list[tuple[str, float, float, float]] = [tuple(s) for s in INFO["styles"]]  # (説明, ふつうの値, 下限, 上限)
GENES = PLAIN + len(STYLES)


def bounds(i: int) -> tuple[float, float]:
    """i番目の遺伝子が取れる範囲。"""
    if i < NW:
        return -2.5, 2.5
    if i < PLAIN:
        return (-TRAIT_RANGE, TRAIT_RANGE) if i < NW + 5 * TRAITS else (1.5, 4)
    return STYLES[i - PLAIN][2:]


def extend(genes: list[float]) -> list[float]:
    """戦法の遺伝子がなかった頃のチームに、ふつうの値を足す。動きは変わらない。"""
    return [*genes, *(s[1] for s in STYLES)] if len(genes) == PLAIN else genes


def clip(i: int, v: float) -> float:
    lo, hi = bounds(i)
    return max(lo, min(hi, v))
