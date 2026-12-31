//! 頭脳。判断材料に遺伝子の重みを掛け、性格を足した点数で行動を選ぶ。

use crate::grid::Rng;
use crate::knowledge::Observation;
use crate::rules::{self as R, ACTIONS, FLANK, HOLD, PUSH, RELOAD, RETREAT};
use crate::style::{PLAIN, STYLES, Style};

/// 判断材料の数、戦術の重みの数、性格の数、遺伝子の長さ
pub const NF: usize = 22;
pub const NW: usize = ACTIONS * NF;
pub const NT: usize = 6;
const HABITS: usize = NW + 5 * NT + NT;
pub const GENES: usize = HABITS + STYLES.len();

/// 性格の芯(勇敢さ、慎重さ、遊撃心、拠点愛、仲間思い、一途さ)。順に突撃役、慎重派、守り役、支え役、遊撃役。
const CORE: [[f64; NT]; 5] = [[0.9, 0.2, 0.3, 0.5, 0.3, 0.5], [0.3, 0.9, 0.3, 0.45, 0.6, 0.5], [0.45, 0.5, 0.1, 0.95, 0.5, 0.8], [0.4, 0.5, 0.3, 0.5, 0.95, 0.4], [0.6, 0.4, 0.95, 0.2, 0.15, 0.6]];

/// チームの頭脳。
/// 遺伝子の並び: [0, NW) 行動×判断材料の重み / 次の30個 5人×6種の性格のずれ / 次の6個 性格の効きの強さ / 残り 戦法(style.rs)
#[derive(Clone)]
pub enum Brain {
    Genes(Vec<f64>),
    /// 性格のない単純な操作。進化の練習相手と、強さを測る基準としてだけ使う
    Bot,
}
/// 選んだ行動。probs は点数を割合に直したもので、振り返り(学習)に使う。
pub struct Choice {
    pub action: usize,
    pub x: [f64; NF],
    pub probs: [f64; ACTIONS],
}

fn flag(b: bool) -> f64 {
    f64::from(u8::from(b))
}
/// 判断材料。だいたい0〜1に揃える。並びは go_bullet/policy.py の FEATURES と同じ。
pub fn features(o: &Observation) -> [f64; NF] {
    let c = |x: f64| x.clamp(0.0, 1.0);
    let n = |v: usize| v as f64;
    [
        1.0,
        c(n(o.seen) / 3.0),
        o.closest.map_or(0.0, |d| c(1.0 - d / 18.0)),
        c(n(o.remembered) / 3.0),
        c(1.0 - f64::from(o.hp) / 100.0),
        c(f64::from(o.hurt) / 40.0),
        c(1.0 - f64::from(o.ammo) / f64::from(R::CAPACITY)),
        flag(o.ammo == 0),
        flag(o.on_point),
        n(o.allies_on_point) / 4.0,
        n(o.allies_near) / 4.0,
        ((n(o.seen + o.remembered) - n(o.allies_near) - 1.0) / 3.0).clamp(-1.0, 1.0),
        c(o.theirs / o.goal),
        c(o.mine / o.goal),
        c(1.0 - o.seconds_left / 90.0),
        flag(o.side_sound),
        o.ally_eta.map_or(0.0, |e| c(1.0 - e / 6.0)),
        1.0 - n(o.allies) / 4.0,
        flag(o.in_cover),
        flag(o.ally_reloading),
        o.land[0] - o.land[1],
        o.defeat - o.death,
    ]
}

/// 性格が各行動の点数をどれだけ動かすか。行は性格、列は行動の順。
fn personality(x: &[f64; NF], current: usize) -> [[f64; ACTIONS]; NT] {
    let (seen, hurt, fire, ammo, on, allies_on, near, outnumbered, coming) = (x[1], x[4], x[5], x[6], x[8], x[9], x[10], x[11], x[16]);
    let off = 1.0 - on;
    let mut keep = [0.0; ACTIONS];
    keep[current] = if current == RELOAD { 0.0 } else { 0.7 };
    [
        [0.6 + 0.4 * seen, 0.4 * seen, 0.0, -1.0, 0.0],
        [-0.8 * hurt, 0.0, 0.0, 0.9 * hurt + 0.9 * fire, if seen > 0.0 { 0.3 } else { 1.0 } * ammo],
        [0.0, 0.0, 1.3 * off, 0.0, 0.0],
        [if on > 0.0 { 0.7 } else { 0.8 }, 0.8 * on, -0.8 * on, -0.5 * on, 0.0],
        [1.2 * allies_on.max(near) - 0.4, 0.6 * coming * off, -0.5 * near, 0.5 * outnumbered.max(0.0), 0.0],
        keep,
    ]
}

/// 一番点数の高い行動。同点なら先に並んでいる方。
fn best(scores: impl Iterator<Item = (usize, f64)>) -> (usize, f64) {
    scores.reduce(|a, b| if b.1 > a.1 { b } else { a }).unwrap()
}

impl Brain {
    pub fn style(&self) -> Style {
        match self {
            Brain::Genes(g) => Style::of(&g[HABITS..]),
            Brain::Bot => PLAIN,
        }
    }
    pub fn choose(&self, o: &Observation, options: &[usize], lean: &[f64; ACTIONS], rng: &mut Rng) -> Choice {
        let x = features(o);
        let Brain::Genes(g) = self else {
            let s = bot_scores(o);
            return Choice { action: best(options.iter().map(|&a| (a, s[a] + lean[a] + rng.next() * 0.8))).0, x, probs: [0.0; ACTIONS] };
        };
        let (member, p) = (o.idx % 5, personality(&x, o.action));
        let traits: [f64; NT] = std::array::from_fn(|t| (CORE[member][t] + g[NW + member * NT + t]).clamp(0.0, 1.0));
        let mut scores = [None; ACTIONS];
        for &a in options {
            let mut s = lean[a];
            for f in 0..NF {
                s += g[a * NF + f] * x[f];
            }
            for t in 0..NT {
                s += g[NW + 5 * NT + t] * traits[t] * p[t][a];
            }
            scores[a] = Some(s + (rng.next() - 0.5) * 0.1);
        }
        let (action, top) = best(options.iter().map(|&a| (a, scores[a].unwrap())));
        Choice { action, x, probs: scores.map(|s| s.map_or(0.0, |s| (s - top).exp())) }
    }
}
fn bot_scores(o: &Observation) -> [f64; ACTIONS] {
    let (n, close, urgent) = (o.idx % 5, o.closest.unwrap_or(99.0), o.theirs > 13.0 || o.seconds_left < 25.0);
    let mut s = [0.0; ACTIONS];
    (s[PUSH], s[HOLD], s[FLANK], s[RETREAT], s[RELOAD]) = (3.0, 1.0, 1.6, 0.0, -2.0);
    // 端の2人は迂回を好む
    if n == 0 || n == 4 {
        s[FLANK] += if o.on_point || urgent { 0.0 } else { 2.2 };
    }
    if o.seen > 0 {
        s[HOLD] += if o.ammo == 0 {
            -2.0
        } else if o.on_point {
            4.0
        } else if close < 9.0 {
            3.0
        } else {
            1.4
        };
    }
    if o.on_point {
        s[PUSH] += 1.0;
        s[FLANK] -= 3.0;
    }
    if o.allies_on_point >= 3 {
        s[PUSH] -= 1.5;
    }
    if urgent {
        s[PUSH] += 2.5;
    }
    if o.hp <= 55 && o.hurt > 0 {
        s[RETREAT] += if urgent { 3.0 } else { 6.0 };
    }
    // 傷ついたら無理に入らず、敵の支配が進むまで待つ
    if o.hp <= 55 && !urgent && o.allies_on_point == 0 {
        s[RETREAT] += 2.5;
    }
    if o.hp <= 30 && o.seen >= 2 {
        s[RETREAT] += 1.5;
    }
    if o.ammo == 0 {
        s[RELOAD] += 12.0;
    } else if o.ammo <= 10 && o.seen == 0 {
        s[RELOAD] += if o.footsteps { 5.0 } else { 8.0 };
    }
    // 行動が小刻みに揺れるのを抑える
    if o.action != RELOAD {
        s[o.action] += 0.9;
    }
    s
}
