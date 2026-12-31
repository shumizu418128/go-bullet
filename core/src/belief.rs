//! チームの推測。見えなくなった敵が「今いるかもしれない範囲」を、チームが知りえたことだけから追いかける。
//!
//! 使う情報は、見た位置、足音や被弾で気づいた位置、撃った敵の銃、撃破の知らせ、出発地点と復帰までの秒数だけ。
//! 範囲は敵が歩ける速さで広がり、味方が見て誰もいなかった場所は消える。残った範囲のどこからも見えない場所が、安全な場所。

use crate::grid::{BUSH, Bits, RAD, Vec2, dist, length};
use crate::maps::GameMap;
use crate::rules as R;
use crate::senses::foes;
use crate::world::World;

/// 推測を見直す間隔(秒)。この間に、敵は1マス動くとみなす
const EVERY: f64 = 0.25;
/// 足音などで気づいた敵は、聞こえた位置からこの距離のどこかにいるとみなす
const HEARD_BLUR: f64 = 2.0;
/// 視野の端は見落としうるので、この角度だけ内側を「確かめた」とみなす
const EDGE_DEG: f64 = 5.0;
/// 敵がすぐ外へ出てくる場所とみなす、範囲の縁からの歩数
const FRONT: u8 = 5;
/// どの敵も着けない
pub const NEVER: u8 = u8::MAX;

pub struct Belief {
    /// 敵ごとの、いるかもしれない範囲。倒れている間は空
    area: [Bits; 5],
    /// 撃つところを見た(か、撃たれた)敵の銃。ラウンド中は変わらない
    pub guns: [Option<usize>; 5],
    /// 生きている敵の範囲を合わせたもの
    pub all: Bits,
    /// all が歩けるマスに占める割合
    pub share: f64,
    /// 各マスに、どれかの敵が着くまでの最短の歩数
    pub steps: Box<[u8]>,
    /// 拠点に、どれかの敵が着くまでの最短の歩数
    pub to_point: u8,
    /// 敵がすぐに出てきそうな場所
    pub front: Bits,
    /// 生きている敵の数
    pub left: usize,
    alive: [bool; 5],
    at: f64,
    odd: bool,
}

impl Belief {
    pub fn new(map: &GameMap) -> Self {
        let n = map.grid.w * map.grid.h;
        let none = || Bits::new(n);
        Belief {
            area: std::array::from_fn(|_| none()),
            guns: [None; 5],
            all: none(),
            share: 1.0,
            steps: vec![0; n].into(),
            to_point: 0,
            front: none(),
            left: 5,
            alive: [false; 5],
            at: f64::NEG_INFINITY,
            odd: false,
        }
    }
    /// 敵 idx がいるかもしれない範囲。
    pub fn area(&self, idx: usize) -> &Bits {
        &self.area[idx % 5]
    }
    /// p が、敵 idx がいるかもしれない範囲の中か、そのすぐ隣か。
    pub fn near(&self, map: &GameMap, idx: usize, p: Vec2) -> bool {
        let mut hit = false;
        self.area(idx).each(|i| hit |= dist(map.grid.center(i), p) < 1.5);
        hit
    }
    /// 生きているどの敵からも見えない場所か。
    pub fn safe(&self, map: &GameMap, p: Vec2) -> bool {
        !map.grid.field(map.grid.cell(p)).meets(&self.all)
    }
}

/// 両チームの推測を進める。
pub fn update(w: &mut World) {
    for team in 0..2 {
        if w.flags[team].infer || w.flags[team].area {
            see_guns(w, team);
            if w.t - w.belief[team].at >= EVERY - 1e-6 {
                follow(w, team);
            }
        }
    }
}

/// 撃つところを見た敵の銃を覚える。
fn see_guns(w: &mut World, team: usize) {
    let mates = team * 5..team * 5 + 5;
    let seen = w.players[mates].iter().fold(0, |s, p| s | p.visible);
    for e in foes(team * 5).filter(|e| seen >> e & 1 == 1) {
        if w.t - w.players[e].last_fired < 0.1 {
            w.belief[team].guns[e % 5] = Some(w.players[e].gun);
        }
    }
}

fn follow(w: &mut World, team: usize) {
    let (t, map, g) = (w.t, w.map, &w.map.grid);
    let b = &mut w.belief[team];
    (b.at, b.odd) = (t, !b.odd);
    let mates = || w.players[team * 5..team * 5 + 5].iter().filter(|p| p.alive);

    // 味方の誰かが見渡して、敵がいなかった場所
    let mut empty = Bits::new(g.w * g.h);
    let half = ((R::FOV_DEG / 2.0 - EDGE_DEG) * RAD).cos();
    for p in mates() {
        let (c, s) = (p.dir.cos(), p.dir.sin());
        g.field(g.cell(p.p)).each(|i| {
            let q = g.center(i);
            let (dx, dy) = (q.x - p.p.x, q.y - p.p.y);
            let d = length(dx, dy);
            if dx * c + dy * s >= half * d && (g.cells[i] != BUSH || d < R::BUSH_REVEAL_RANGE) {
                empty.set(i);
            }
        });
    }
    for e in foes(team * 5) {
        let (n, foe) = (e % 5, &w.players[e]);
        let back = foe.alive && !b.alive[n];
        b.alive[n] = foe.alive; // 撃破は全員に知らされ、復帰の時刻も決まっている
        if !foe.alive {
            b.area[n].clear();
            continue;
        }
        if back {
            b.area[n].clear();
            map.spawns[foe.side].iter().for_each(|s| b.area[n].set(g.cell(*s)));
        }
        if mates().any(|p| p.sees(e)) {
            b.area[n].clear();
            b.area[n].set(g.cell(foe.p));
            continue;
        }
        b.area[n].grow(&map.walkable, g.w, b.odd);
        let heard = mates().filter_map(|p| p.knows(e)).filter(|k| k.heard && t - k.t < EVERY).max_by(|x, y| x.t.total_cmp(&y.t));
        if let Some(k) = heard {
            b.area[n].clear();
            map.walkable.each(|i| {
                if dist(g.center(i), k.p) <= HEARD_BLUR {
                    b.area[n].set(i);
                }
            });
        } else if b.area[n].any_outside(&empty) {
            b.area[n].remove(&empty); // すべて消えるなら、どこかを見落としている。そのときは消さずに広げ続ける
        }
    }

    b.all.clear();
    b.area.iter().for_each(|a| b.all.add(a));
    b.left = b.alive.iter().filter(|a| **a).count();
    b.share = b.all.count() as f64 / map.walkable.count() as f64;
    // 範囲を1歩ずつ広げ、各マスに何歩で着かれるかを調べる
    b.steps.fill(NEVER);
    b.front.clear();
    let (mut reach, mut fresh, mut n) = (b.all.clone(), b.all.clone(), 0);
    while !fresh.is_empty() && n < NEVER {
        fresh.each(|i| b.steps[i] = n);
        if n > 0 && n <= FRONT {
            b.front.add(&fresh);
        }
        let before = reach.clone();
        reach.grow(&map.walkable, g.w, n % 2 == 0);
        fresh = reach.clone();
        fresh.remove(&before);
        n += 1;
    }
    b.to_point = map.point_cells.iter().map(|&i| b.steps[i]).min().unwrap_or(NEVER);
}
