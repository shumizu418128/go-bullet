//! 戦法。どのチームも同じ共通ルールで動くが、その強さはチームごとに違う。強さは遺伝子なので、進化で変わる。
//! 足すときは、ここに1行書くだけでよい。Python 側(go_bullet/policy.py)の範囲も、ここから作る。

macro_rules! style {
    ($($(#[$doc:meta])* $name:ident = $label:literal, $plain:literal, $low:literal, $high:literal;)*) => {
        #[derive(Clone, Copy)]
        pub struct Style {
            $($(#[$doc])* pub $name: f64,)*
        }
        /// (日本語の説明, ふつうの値, 下限, 上限)。遺伝子の並びと同じ順
        pub const STYLES: &[(&str, f64, f64, f64)] = &[$(($label, $plain, $low, $high),)*];
        pub const PLAIN: Style = Style { $($name: $plain,)* };

        impl Style {
            /// 遺伝子の、戦法の部分から作る。
            pub fn of(genes: &[f64]) -> Self {
                let mut g = genes.iter().copied();
                Style { $($name: g.next().unwrap(),)* }
            }
        }
    };
}

style! {
    /// 天秤に足す勇気。大きいほど、倒される危険を承知で前へ出る
    daring = "度胸", 0.0, -0.35, 0.35;
    /// 最後の1人が拠点に残る、倒される危険の上限
    guard = "拠点への執着", 0.7, 0.2, 1.0;
    /// 空いた拠点へ走り込む、到着までの秒数の上限
    seize = "走り込みの早さ", 4.0, 1.0, 7.0;
    /// 拠点の中に残って戦う人数の上限。奥にいる人から数える
    stay = "拠点に残る人数", 1.0, 1.0, 5.0;
    /// 味方と別の角度から撃てる位置を好む強さ。8を超えると、拠点を取られている間も回り込む
    pincer = "挟み撃ちの好み", 4.0, 0.0, 14.0;
    /// 撃ち合いの間合いを、銃の得意な距離からどれだけ遠くするか(m)
    range = "間合い", 0.0, -4.0, 8.0;
    /// 引っ込むまでに受けるダメージの倍率
    grit = "撃ち合いの粘り", 1.0, 0.5, 2.5;
    /// 拠点の手前で味方を待つ時間の倍率
    patience = "足並みをそろえる時間", 1.0, 0.0, 2.5;
    /// 壁の裏の敵へ回り込む確率に足す値
    prowl = "壁の裏への回り込み", 0.0, -0.4, 0.4;
}
