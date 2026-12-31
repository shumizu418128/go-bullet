//! 移動の経路探索。

use crate::grid::{Bits, Grid, Vec2, WATER, clear_walk, solid};
use std::f64::consts::SQRT_2;

const DIRS: [(i32, i32); 8] = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)];

/// 各マスの隣接先と移動コスト。地形は試合中に変わらないので一度だけ作る。
pub struct Links {
    from: Vec<u32>,
    to: Vec<(u32, f64)>,
}
impl Links {
    pub fn new(g: &Grid) -> Self {
        let (mut from, mut to) = (vec![], vec![]);
        for i in 0..g.w * g.h {
            let (x, y) = ((i % g.w) as i32, (i / g.w) as i32);
            from.push(to.len() as u32);
            for (dx, dy) in DIRS {
                let cell = g.at(x + dx, y + dy);
                let diagonal = dx != 0 && dy != 0;
                // 角はすり抜けない
                if solid(cell) || (diagonal && (solid(g.at(x + dx, y)) || solid(g.at(x, y + dy)))) {
                    continue;
                }
                let len = (if diagonal { SQRT_2 } else { 1.0 }) * (if cell == WATER { 1.7 } else { 1.0 });
                to.push((((y + dy) * g.w as i32 + x + dx) as u32, len));
            }
        }
        from.push(to.len() as u32);
        Links { from, to }
    }
}

/// 経路探索の作業場所。毎回メモリを確保しないよう使い回す。
#[derive(Default)]
pub struct Flood {
    pub cost: Vec<f64>,
    prev: Vec<u32>,
    heap: Vec<(f64, u32)>,
    extra: Vec<f32>,
}
const NONE: u32 = u32::MAX;

impl Flood {
    /// start から max までの移動コストを cost に求める(Dijkstra法)。
    pub fn spread(&mut self, g: &Grid, links: &Links, start: usize, max: f64) {
        self.run::<false>(g, links, start, NONE as usize, max);
    }
    /// goal があるときは、残りの直線距離を足した値で調べる順を決める(A*法)。目的地と逆の方向を調べずに済む。
    fn run<const EXTRA: bool>(&mut self, g: &Grid, links: &Links, start: usize, goal: usize, max: f64) {
        let Flood { cost, prev, heap, extra } = self;
        cost.clear();
        cost.resize(g.w * g.h, f64::INFINITY);
        prev.clear();
        prev.resize(g.w * g.h, NONE);
        heap.clear();
        let (aimed, gx, gy) = (goal != NONE as usize, (goal % g.w) as i32, (goal / g.w) as i32);
        let rest = |i: usize| {
            if !aimed {
                return 0.0;
            }
            let (dx, dy) = ((((i % g.w) as i32 - gx).abs()) as f64, (((i / g.w) as i32 - gy).abs()) as f64);
            if dx > dy { dx + dy * 0.41421 } else { dy + dx * 0.41421 }
        };
        cost[start] = 0.0;
        heap.push((0.0, start as u32));
        // 二分ヒープ(最小値をすぐ取り出せる木)。同じ値のときの取り出し順が経路を左右するので、自前で持つ
        while let Some(&(c, i)) = heap.first() {
            let last = heap.pop().unwrap();
            let n = heap.len();
            if n > 0 {
                let mut p = 0;
                loop {
                    let l = 2 * p + 1;
                    let (mut m, mut mk) = (p, last.0);
                    if l < n && heap[l].0 < mk {
                        (m, mk) = (l, heap[l].0);
                    }
                    if l + 1 < n && heap[l + 1].0 < mk {
                        m = l + 1;
                    }
                    if m == p {
                        break;
                    }
                    heap[p] = heap[m];
                    p = m;
                }
                heap[p] = last;
            }
            let i = i as usize;
            if c > cost[i] + rest(i) + 1e-6 {
                continue;
            }
            if i == goal || c > max {
                break;
            }
            for &(j, len) in &links.to[links.from[i] as usize..links.from[i + 1] as usize] {
                let to = j as usize;
                let nc = cost[i] + len + if EXTRA { f64::from(extra[to]) } else { 0.0 };
                if nc >= cost[to] {
                    continue;
                }
                cost[to] = nc;
                prev[to] = i as u32;
                let key = nc + rest(to);
                let mut p = heap.len();
                heap.push((key, j));
                while p > 0 {
                    let u = (p - 1) / 2;
                    if heap[u].0 <= key {
                        break;
                    }
                    heap[p] = heap[u];
                    p = u;
                }
                heap[p] = (key, j);
            }
        }
    }
    /// from から to への経路(マスの番号)。
    /// 味方の近くを少し高コストにして一列になるのを防ぎ、seen(敵の射線が通るマス)も避けて遮蔽伝いに進む。
    #[allow(clippy::too_many_arguments)]
    pub fn path(&mut self, g: &Grid, links: &Links, from: Vec2, to: Vec2, crowd: &[Vec2], seen: &[&Bits], seen_cost: f64) -> Vec<u16> {
        let (s, e) = (nearest_free(g, from, |_| true).unwrap(), nearest_free(g, to, |_| true).unwrap());
        if crowd.is_empty() && seen.is_empty() {
            self.run::<false>(g, links, s, e, f64::INFINITY);
        } else {
            self.extra.clear();
            self.extra.resize(g.w * g.h, 0.0);
            let extra = &mut self.extra;
            for c in crowd {
                for dy in -2..=2 {
                    for dx in -2..=2 {
                        let (x, y) = (c.x.floor() as i32 + dx, c.y.floor() as i32 + dy);
                        if x >= 0 && y >= 0 && x < g.w as i32 && y < g.h as i32 {
                            let q = &mut extra[y as usize * g.w + x as usize];
                            *q = (f64::from(*q) + 0.8) as f32;
                        }
                    }
                }
            }
            for f in seen {
                f.each(|i| extra[i] = (f64::from(extra[i]) + seen_cost) as f32);
            }
            self.run::<true>(g, links, s, e, f64::INFINITY);
        }
        let mut cells = vec![];
        if s != e && self.prev[e] == NONE {
            return cells;
        }
        let mut i = e;
        while i != s {
            cells.push(i as u16);
            if self.prev[i] == NONE {
                break;
            }
            i = self.prev[i] as usize;
        }
        cells.reverse();
        cells
    }
}

/// 経路のうち、直線で行ける最も遠い点を返す。
pub fn steer(g: &Grid, from: Vec2, path: &[Vec2], i: usize) -> usize {
    (i + 1..path.len().min(i + 10)).rev().find(|&j| clear_walk(g, from, path[j])).unwrap_or(i)
}
/// p に一番近い、歩けて ok を満たすマス。
pub fn nearest_free(g: &Grid, p: Vec2, ok: impl Fn(usize) -> bool) -> Option<usize> {
    if p.x >= 0.0 && p.y >= 0.0 && p.x < g.w as f64 && p.y < g.h as f64 {
        let c = g.cell(p);
        if !solid(g.cells[c]) && ok(c) {
            return Some(c);
        }
    }
    let (mut best, mut bd) = (None, f64::INFINITY);
    for i in (0..g.cells.len()).filter(|&i| !solid(g.cells[i])) {
        let q = g.center(i);
        let d = (q.x - p.x) * (q.x - p.x) + (q.y - p.y) * (q.y - p.y);
        if d < bd && ok(i) {
            (best, bd) = (Some(i), d);
        }
    }
    best
}
