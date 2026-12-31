//! 観戦と振り返りのための記録。

use crate::grid::{Vec2, r2, v2};
use crate::policy::{Choice, NF, NW};
use crate::rules::team_of;
use crate::senses::foes;
use crate::world::{Shot, World};

type Guess = (f64, usize, usize, [Option<usize>; 5]);

/// 観戦用の1コマ。
pub struct Frame {
    pub t: f64,
    pub land: [f64; 2],
    pub control: [f64; 2],
    pub zone: i32,
    pub shots: Vec<Shot>,
    pub players: Vec<PlayerFrame>,
    /// [赤, 青] の推測 (敵がいるかもしれない範囲の割合, 生きている敵の数, そのうち本当に範囲の中にいる数, 敵ごとの分かっている銃)。推測の確かさを調べるため
    pub belief: [Guess; 2],
}
pub struct PlayerFrame {
    pub p: Vec2,
    pub dir: f64,
    pub hp: i32,
    pub action: usize,
    pub reload: f64,
    /// 復帰するまでの秒数。生きていれば0、もう復帰できないなら-1
    pub back: f64,
    pub visible: Vec<usize>,
    /// 見えていないが知っている敵 (番号, 確かめてからの秒数, 0=見た 1=足音 2=撃たれて気づいた)
    pub known: Vec<(usize, f64, u8)>,
}
impl World {
    pub fn snapshot(&self, shots: Vec<Shot>) -> Frame {
        let near = |v: Vec2| v2(r2(v.x), r2(v.y));
        let players = self.players.iter().map(|p| PlayerFrame {
            p: near(p.p),
            dir: r2(p.dir),
            hp: p.hp,
            action: p.action,
            reload: r2(p.reload),
            back: if p.alive {
                0.0
            } else if p.respawn_at.is_infinite() {
                -1.0
            } else {
                r2((p.respawn_at - self.t).max(0.0))
            },
            visible: if p.alive { p.seen().collect() } else { vec![] },
            known: p.known.iter().filter(|k| p.alive && !p.sees(k.idx)).map(|k| (k.idx, r2(self.t - k.t), if k.shot { 2 } else { u8::from(k.heard) })).collect(),
        });
        Frame {
            t: self.t,
            land: self.land.map(r2),
            control: self.control.map(r2),
            zone: self.zone,
            shots: shots.into_iter().map(|(i, a, b, h)| (i, near(a), near(b), h)).collect(),
            players: players.collect(),
            belief: [0, 1].map(|team| {
                let (b, foes) = (&self.belief[team], self.players[foes(team * 5)].iter().filter(|p| p.alive));
                (r2(b.share), b.left, foes.filter(|p| b.near(self.map, p.idx, p.p)).count(), b.guns)
            }),
        }
    }
}

pub struct Record {
    pub frames: Vec<Frame>,
    /// 判断が反映された時刻、選手、そのとき「負ける危険」が「倒される危険」をどれだけ上回っていたか
    pub bold: Vec<(f64, usize, f64)>,
    /// 各重みが、そのラウンドの判断をどれだけ左右していたか [赤, 青]。候補どうしが競っていた判断で、値の大きかった材料ほど大きい
    pub influence: [[f64; NW]; 2],
    /// まだどのコマにも入れていない弾
    shots: Vec<Shot>,
}
impl Record {
    pub fn new(world: &World) -> Self {
        Record { frames: vec![world.snapshot(vec![])], bold: vec![], influence: [[0.0; NW]; 2], shots: vec![] }
    }
    /// 判断を1つ書き留める。
    pub fn review(&mut self, t: f64, who: usize, bold: f64, choice: &Choice) {
        self.bold.push((t, who, bold));
        let (u, total) = (&mut self.influence[team_of(who)], choice.probs.iter().sum::<f64>());
        for (a, p) in choice.probs.iter().enumerate().filter(|(_, p)| **p > 0.0) {
            let w = p / total * (1.0 - p / total);
            for f in 0..NF {
                u[a * NF + f] += w * choice.x[f].abs();
            }
        }
    }
    /// 計算1回分の弾をためる。frame が true なら、ためた弾と一緒に1コマを残す。
    pub fn capture(&mut self, world: &World, frame: bool) {
        self.shots.extend(&world.shots);
        if frame {
            self.frames.push(world.snapshot(std::mem::take(&mut self.shots)));
        }
    }
}
