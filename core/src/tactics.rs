//! FPSの立ち回りの基本。どれも本人の知識(Knowledge)だけから決める。

use crate::belief::Belief;
use crate::grid::{Bits, Few, Grid, Vec2, ang_diff, angle_to, clear_shot, clear_sight, clear_walk, dist, solid, v2};
use crate::knowledge::Knowledge;
use crate::maps::GameMap;
use crate::nav::Flood;
use crate::rules::{self as R, GUNS};

const STEPS: [(f64, f64); 4] = [(1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0)];

/// threat から p へ射線が通るか。
pub fn exposed(g: &Grid, threat: Vec2, p: Vec2) -> bool {
    g.field(g.cell(threat)).has(g.cell(p))
}

/// 居場所を把握している敵。age は最後に確かめてからの秒数。
#[derive(Clone, Copy, Default)]
pub struct Threat {
    pub idx: usize,
    pub p: Vec2,
    pub age: f64,
    /// 撃つのを見て分かった銃
    pub gun: Option<usize>,
}
pub type Threats = Few<Threat, 5>;
/// 今も警戒すべき敵。見えている敵と、3秒以内に自分か味方が見た敵。新しい順、近い順。
pub fn threats_of(k: &Knowledge) -> Threats {
    let mut t = k.visible;
    k.remembered.iter().filter(|e| e.age < 3.0).for_each(|e| t.push(*e));
    t.sort_by(|a, b| a.age.total_cmp(&b.age).then_with(|| dist(k.p, a.p).total_cmp(&dist(k.p, b.p))));
    t
}
/// 把握しているどの敵からも撃たれない位置か。
pub fn safe_from(g: &Grid, p: Vec2, threats: &[Threat]) -> bool {
    threats.iter().all(|t| !exposed(g, t.p, p))
}

/// 撃ち合う位置。peek で撃ち、hide に隠れる。
#[derive(Clone, Copy)]
pub struct Post {
    pub hide: Vec2,
    pub peek: Vec2,
}

/// 移動コスト max までで行けるマスを、左上から順に訪ねる。
fn reachable(map: &GameMap, flood: &mut Flood, from: Vec2, max: f64, mut f: impl FnMut(usize, Vec2, f64)) {
    let (g, r) = (&map.grid, max.ceil() as i32);
    flood.spread(g, &map.links, g.cell(from), max);
    let (cx, cy) = (from.x.floor() as i32, from.y.floor() as i32);
    for y in (cy - r).max(0)..=(cy + r).min(g.h as i32 - 1) {
        for x in (cx - r).max(0)..=(cx + r).min(g.w as i32 - 1) {
            let i = y as usize * g.w + x as usize;
            if flood.cost[i] <= max {
                f(i, v2(f64::from(x) + 0.5, f64::from(y) + 0.5), flood.cost[i]);
            }
        }
    }
}
fn crowd(k: &Knowledge, p: Vec2) -> f64 {
    k.allies.iter().map(|a| dist(a.p, p)).fold(0.0, |s, d| {
        s + if d < 1.5 {
            6.0
        } else if d < 3.0 {
            1.2
        } else {
            0.0
        }
    })
}

/// 別々の射線とみなす角度の差(約35度)。これ以上ずれると、1つの遮蔽物では両方を防ぎにくい。
const CROSS: f64 = 0.6;
pub fn crossed(target: Vec2, a: Vec2, b: Vec2) -> bool {
    ang_diff(angle_to(target, a), angle_to(target, b)).abs() > CROSS
}
/// その場か、一歩出れば target を撃てるか。遮蔽の裏で構えている味方も射線を持つとみなす。
fn has_line(g: &Grid, p: Vec2, target: Vec2) -> bool {
    std::iter::once((0.0, 0.0)).chain(STEPS).map(|(x, y)| v2(p.x + x, p.y + y)).any(|q| !solid(g.under(q)) && exposed(g, target, q))
}
/// 実際に見られうるか。視覚の判定と同じく、中心と左右の肩を調べる。
pub fn body_seen(g: &Grid, threat: Vec2, p: Vec2) -> bool {
    let a = angle_to(threat, p);
    [0.0, 0.3, -0.3].iter().any(|o| clear_sight(g, threat, v2(p.x - a.sin() * o, p.y + a.cos() * o), false))
}
/// 角から肩だけ見えてしまう位置か。中心の射線は切れていても、視界には入る。
fn shoulder(g: &Grid, threat: Vec2, p: Vec2) -> bool {
    let a = angle_to(threat, p);
    let (x, y) = (a.sin() * 0.35, a.cos() * 0.35);
    clear_shot(g, threat, v2(p.x - x, p.y + y)) || clear_shot(g, threat, v2(p.x + x, p.y - y))
}

/// 手近で一番良い撃ち合いの位置を探す。ほかの敵にさらされず、味方と違う角度から撃てる場所を好む。
pub fn find_post(map: &GameMap, flood: &mut Flood, k: &Knowledge, threats: &[Threat], max: f64, ok: impl Fn(usize, Vec2) -> bool) -> Option<Post> {
    let (g, main, careful) = (&map.grid, threats[0].p, k.flags.careful);
    let gun = &GUNS[k.gun];
    let (near, far) = if k.flags.gunwise { (gun.ideal.0.max(gun.good.0), gun.ideal.1) } else { gun.ideal };
    let (near, far) = ((near + k.style.range).max(0.0), far + k.style.range);
    // 相手の銃が分かっていれば、その得意な距離を外す。近距離からは離れ、遠距離には詰める
    let (near, far) = match threats[0].gun.map(|n| &GUNS[n]) {
        Some(foe) if foe.close_only() && !gun.close_only() => (near.max(foe.good.1 + 1.0), far.max(foe.good.1 + 6.0)),
        Some(foe) if foe.good.0 > 0.0 && gun.good.0 == 0.0 => (near, far.min(foe.good.0 - 2.0)),
        _ => (near, far),
    };
    let worst = k.within(f64::INFINITY); // これより遠い位置からは撃たない
    let view = g.field(g.cell(main));
    let mut mates = Few::<Vec2, 4>::default();
    k.allies.iter().filter(|a| has_line(g, a.p, main)).for_each(|a| mates.push(a.p));
    let (mut best, mut bs) = (None, f64::INFINITY);
    reachable(map, flood, k.p, max, |i, p, c| {
        if !ok(i, p) || view.has(i) {
            return;
        }
        let (mut peek, mut pb) = (None, f64::INFINITY);
        for q in STEPS.map(|(dx, dy)| v2(p.x + dx, p.y + dy)) {
            if solid(g.under(q)) || !view.has(g.cell(q)) {
                continue;
            }
            let s = threats.iter().filter(|t| exposed(g, t.p, q)).count() as f64 + dist(q, main) * 0.01;
            if s < pb {
                (pb, peek) = (s, Some(q));
            }
        }
        let Some(peek) = peek else { return };
        if dist(peek, main) > worst {
            return;
        }
        let (d, cross) = (dist(peek, main), mates.iter().any(|m| crossed(main, *m, peek)));
        let mut s = c * 0.6 + crowd(k, p) + if d < near { (near - d) * 2.0 } else { 0.0 } + if d > far { d - far } else { 0.0 } - if cross { k.style.pincer } else { 0.0 };
        for t in &threats[1..] {
            if exposed(g, t.p, peek) {
                s += if careful { 3.0 } else { 2.5 };
            }
            if exposed(g, t.p, p) {
                s += if careful { 6.0 } else { 4.0 };
            }
        }
        if careful && s < bs && shoulder(g, main, p) {
            s += 1.5; // 引っ込んでも肩が出る場所は避ける
        }
        if s < bs {
            (bs, best) = (s, Some(Post { hide: p, peek }));
        }
    });
    best
}
/// 把握しているすべての敵から隠れられる、一番近い場所。リロードと立て直しに使う。
pub fn find_hide(map: &GameMap, flood: &mut Flood, k: &Knowledge, threats: &[Threat], max: f64, ok: impl Fn(Vec2) -> bool) -> Option<Vec2> {
    let g = &map.grid;
    let (mut best, mut bs) = (None, f64::INFINITY);
    reachable(map, flood, k.p, max, |_, p, c| {
        if !ok(p) {
            return;
        }
        let bad = threats.iter().filter(|t| exposed(g, t.p, p)).count() as f64;
        // 角のすぐ内側だと肩が出るので、周囲の見通しも少し見る
        let edge = threats.first().map_or(0, |t| STEPS.iter().map(|(x, y)| v2(p.x + x, p.y + y)).filter(|q| !solid(g.under(*q)) && exposed(g, t.p, *q)).count()) as f64;
        let s = c + bad * 12.0 + edge * 0.7 + crowd(k, p) * 0.5;
        if s < bs {
            (bs, best) = (s, Some(p));
        }
    });
    best
}
/// 隠れて弾を込める間に移る先。途中もずっと敵の射線に入らない所だけを通って、拠点へ近づく。拠点の中では、敵に覚えられた場所から離れる。
pub fn find_shift(map: &GameMap, flood: &mut Flood, k: &Knowledge, threats: &[Threat], max: f64, ok: impl Fn(Vec2) -> bool) -> Option<Vec2> {
    let g = &map.grid;
    let here = map.to_point[g.cell(k.p)];
    let (mut best, mut bs) = (None, -1.0);
    reachable(map, flood, k.p, max, |n, p, c| {
        let s = crowd(k, p) * 0.5 - if k.on_point { c.min(3.0) } else { here - map.to_point[n] };
        if s >= bs || !ok(p) || (k.on_point && !map.on_point(p)) || !clear_walk(g, k.p, p) {
            return;
        }
        let safe = |u: f64| safe_from(g, v2(k.p.x + (p.x - k.p.x) * u, k.p.y + (p.y - k.p.y) * u), threats);
        if safe(1.0) && safe(0.5) && safe(0.25) && safe(0.75) {
            (bs, best) = (s, Some(p));
        }
    });
    best
}
/// 敵の位置が不明なときに寄っておく、近くの遮蔽物。
pub fn near_cover(map: &GameMap, k: &Knowledge, max: f64) -> Option<Vec2> {
    let (mut best, mut bs) = (None, max);
    for &s in &map.cover_spots {
        let d = dist(k.p, s);
        if d < bs && d + crowd(k, s) < bs {
            (bs, best) = (d + crowd(k, s), Some(s));
        }
    }
    best
}

/// 離れて援護する場所。拠点の中がよく見え、把握している敵に近づかれておらず、味方と重ならない所を選ぶ。
pub fn find_watch(map: &GameMap, k: &Knowledge) -> Option<Vec2> {
    let near = GUNS[k.gun].good.0;
    let threats = threats_of(k);
    let (mut best, mut bs) = (None, f64::INFINITY);
    for s in &map.watch[k.side] {
        let close = threats.iter().filter(|t| dist(t.p, s.p) < near).count() as f64;
        let c = dist(k.p, s.p) * 0.5 - s.weight * 12.0 + close * 8.0 + crowd(k, s.p);
        if c < bs {
            (bs, best) = (c, Some(s.p));
        }
    }
    best
}

/// 広く陣取るときに、拠点の縁から離れてよい距離と、敵がいるかもしれない範囲から空ける歩数
const AREA_BACK: f64 = 8.0;
const AREA_GAP: f64 = 4.0;
/// 広く陣取る場所。味方がまだ押さえていない場所を多く押さえ、敵が出てきそうな所を見張れる位置を選ぶ。
/// 行くのは、敵が近くにおらず、すぐ拠点へ戻れる(か、敵より先に戻れる)所だけ。
pub fn find_area(map: &GameMap, k: &Knowledge, b: &Belief) -> Option<Vec2> {
    let g = &map.grid;
    let limit = map.radius + (f64::from(b.to_point) - 2.0).max(AREA_BACK);
    // 味方が敵より先に着けない場所と、そこに敵が着くまでの歩数
    let mut open = vec![];
    for s in &map.samples {
        let foe = f64::from(b.steps[g.cell(s.p)]).min(R::LAND_REACH);
        if k.allies.iter().all(|a| dist(a.p, s.p) >= foe) {
            open.push((s, foe));
        }
    }
    let part = |view: &Bits, of: &Bits| f64::from(view.common(of)) / f64::from(of.count().max(1));
    let (mut best, mut bs) = (None, f64::INFINITY);
    // 場所が多いので、選手ごとに3つおきに調べる
    for &c in map.cover_spots.iter().skip(k.idx % 3).step_by(3) {
        let (cell, walk) = (g.cell(c), dist(k.p, c));
        if walk > R::AREA_WALK || f64::from(b.steps[cell]) < AREA_GAP || map.to_point[cell] > limit {
            continue;
        }
        let gain = open.iter().filter(|(q, foe)| dist(c, q.p) < *foe).map(|q| q.0.weight).sum::<f64>() / map.samples_all;
        let view = g.field(cell);
        let danger = if view.meets(&b.all) { 2.0 } else { 0.0 };
        let s = walk * 0.3 + crowd(k, c) + danger - gain * 60.0 - part(view, &b.front) * 12.0 - part(view, &map.point_area) * 6.0;
        if s < bs {
            (bs, best) = (s, Some(c));
        }
    }
    best
}

/// 押さえている場所の割合 [自分たち, 相手]。16m以内にいて、相手より先に着ける場所を自陣とみなす。
pub fn territory(map: &GameMap, mine: &[Vec2], theirs: &[Vec2]) -> [f64; 2] {
    let mut sum = [0.0, 0.0];
    let near = |ps: &[Vec2], q: Vec2| {
        ps.iter().fold(256.0, |m: f64, v| {
            let (dx, dy) = (v.x - q.x, v.y - q.y);
            m.min(dx * dx + dy * dy)
        })
    };
    for s in &map.samples {
        let (m, t) = (near(mine, s.p), near(theirs, s.p));
        if m < t {
            sum[0] += s.weight;
        } else if t < m {
            sum[1] += s.weight;
        }
    }
    sum.map(|v| v / map.samples_all)
}
