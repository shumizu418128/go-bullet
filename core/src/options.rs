//! 選べる行動と、その移動計画。本人の知識だけから作る。

use crate::grid::{Few, Vec2, angle_to, clear_shot, dist, length, solid, v2};
use crate::knowledge::{Knowledge, Tempo};
use crate::maps::{GameMap, NEAR};
use crate::nav::Flood;
use crate::rules::{self as R, ACTIONS, FLANK, HOLD, PUSH, RELOAD, RETREAT};
use crate::tactics::{Threats, threats_of};
use crate::world::Plan;

/// 見えている敵と、覚えているすべての敵。
fn everyone(k: &Knowledge) -> Threats {
    let mut t = k.visible;
    k.remembered.iter().for_each(|e| t.push(*e));
    t
}
/// p のすぐ隣(threat 側)に遮蔽物があるか、壁で射線が切れているか。
fn sheltered(map: &GameMap, p: Vec2, threat: Vec2) -> f64 {
    if !clear_shot(&map.grid, threat, p) {
        return 1.0;
    }
    let a = angle_to(p, threat);
    if solid(map.grid.under(v2(p.x + a.cos() * 1.1, p.y + a.sin() * 1.1))) { 0.5 } else { 0.0 }
}

/// 拠点の中で、どこに陣取るか。
pub fn choose_point_spot(map: &GameMap, k: &Knowledge) -> Vec2 {
    let threats = everyone(k);
    // 全員が同じ場所を目指さないよう、背番号ごとに好みをずらす
    let mine = v2(map.center.x, map.center.y + ((k.idx % 5) as f64 - 2.0) * 1.6 * map.scale);
    let (mut best, mut bs) = (map.center, f64::INFINITY);
    for &s in &map.point_spots {
        let mut c = dist(k.p, s) * 0.5;
        k.allies.iter().filter(|a| dist(a.p, s) < 1.6).for_each(|_| c += 6.0);
        threats.iter().for_each(|t| c -= sheltered(map, s, t.p) * 3.0);
        c += dist(s, mine) * 0.6;
        if c < bs {
            (bs, best) = (c, s);
        }
    }
    best
}

fn choose_retreat(map: &GameMap, flood: &mut Flood, k: &Knowledge) -> Vec2 {
    let (threats, g) = (everyone(k), &map.grid);
    let home = |p: Vec2| if k.side == 0 { p.x } else { g.w as f64 - p.x };
    let score = |p: Vec2, cost: f64| cost - threats.iter().fold(0.0, |s, t| s + sheltered(map, p, t.p) * 9.0) + (home(p) - home(k.p)) * 0.35;
    let (mut best, mut bs) = (None, f64::INFINITY);
    let cell = g.cell(k.p);
    for &(i, c) in map.near_spots(flood, cell) {
        let s = map.cover_spots[i as usize];
        if home(s) > home(k.p) + 1.0 || k.allies.iter().any(|a| dist(a.p, s) < 1.2) {
            continue;
        }
        // 完全に隠れられたとしても今の最良に届かないなら、射線を調べるまでもない
        if c - threats.len() as f64 * 9.0 + (home(s) - home(k.p)) * 0.35 >= bs {
            continue;
        }
        let v = score(s, c);
        if v < bs {
            (bs, best) = (v, Some(s));
        }
    }
    // 毎回の再計算で行き先が揺れないよう、十分に良くなる場合だけ変える
    if let (RETREAT, Some(cur), Some(_)) = (k.action, k.plan.retreat, best) {
        flood.spread(g, &map.links, cell, NEAR);
        if score(cur, flood.cost[g.cell(cur)]) < bs + 4.0 {
            return cur;
        }
    }
    best.unwrap_or_else(|| g.center(cell))
}

struct FlankInfo {
    len: f64,
    score: f64,
}
fn flank_info(map: &GameMap, flood: &mut Flood, k: &Knowledge, ns: usize) -> FlankInfo {
    let g = &map.grid;
    let direct = (k.p.x - map.center.x).abs() < 11.0 * map.scale;
    let (first, second) = if direct { (map.entry(flood, k.p, k.side, ns, 1), &[][..]) } else { (map.entry(flood, k.p, k.side, ns, 0), map.leg(k.side, ns, 0)) };
    let threats = everyone(k);
    let (mut len, mut at, mut seen, mut samples) = (0.0, k.p, 0.0, 0.0);
    for (i, &c) in first.iter().chain(second).chain(map.leg(k.side, ns, 1)).enumerate() {
        let q = g.center(c as usize);
        len += length(q.x - at.x, q.y - at.y);
        at = q;
        if i % 3 == 0 {
            samples += 1.0;
            if threats.iter().any(|t| clear_shot(g, t.p, q)) {
                seen += 1.0;
            }
        }
    }
    let near = |a: Vec2| if ns == 0 { a.y < map.center.y - 5.0 * map.scale } else { a.y > map.center.y + 5.0 * map.scale };
    let allies = k.allies.iter().filter(|a| near(a.p)).count() as f64;
    let ratio = if samples > 0.0 { seen / samples } else { 0.0 };
    FlankInfo { len, score: len + ratio * 25.0 - allies * 2.0 }
}

/// 拠点を押さえている敵を、今の場所の近くから撃てるか。撃ち合いで一度引っ込んだ間も、続けて狙えるとみなす。
fn can_shoot_holder(map: &GameMap, k: &Knowledge) -> bool {
    let reach = k.within(R::GUNS[k.gun].reach);
    let holder = |ts: &Threats| ts.iter().any(|e| map.on_point(e.p) && dist(k.p, e.p) < reach);
    k.ammo > 0 && !k.risk.all_in && (holder(&k.visible) || (k.action == HOLD && holder(&threats_of(k))))
}
fn in_danger(k: &Knowledge) -> bool {
    k.hurt > 0 || !threats_of(k).is_empty()
}
/// 拠点の状況に応じて足す点数。取られている間は3択になり、撃てるなら撃ち、倒される危険が負ける危険を上回るほど隠れ、逆なら進む。
/// どれを選ぶかは、これに戦術の重みと性格を足して決まる。
pub fn lean(k: &Knowledge) -> [f64; ACTIONS] {
    let mut s = [0.0; ACTIONS];
    if k.contesting() {
        s[HOLD] = 3.0;
        s[RETREAT] = -6.0 * k.risk.bold;
        s[PUSH] = 2.0 * k.risk.bold;
    }
    // 時間稼ぎ: 味方が拠点を見ているか、もう勝ちが動かないなら、前に出ずに構える
    if k.tempo == Tempo::Stall && k.risk.bold <= 0.0 && !k.enemy_holds && (k.safe_lead() || k.on_point || k.allies.iter().any(|a| a.on_point)) {
        s[HOLD] += 3.0;
        s[PUSH] -= 2.0;
    }
    if k.opening {
        s[PUSH] = 3.0; // 空いているうちに取る
    }
    // 銃の得意な距離: 遠距離は拠点に入らず構え、回り込まない。近距離は外で構えず詰める
    if k.support {
        s[HOLD] += 2.0;
        s[PUSH] -= 1.0;
        s[FLANK] -= 3.0;
    } else if k.close_only() && !k.on_point {
        s[HOLD] -= 1.5;
    }
    s
}

/// 選べる行動の一覧と、迂回・後退の行き先。
pub fn build(map: &GameMap, flood: &mut Flood, k: &Knowledge) -> (Few<usize, 5>, Plan) {
    let flanks = [flank_info(map, flood, k, 0), flank_info(map, flood, k, 1)];
    let mut f = if flanks[0].score <= flanks[1].score { 0 } else { 1 };
    // 迂回中は、反対側がはっきり有利にならない限り変えない
    if k.action == FLANK && flanks[k.plan.flank].score < flanks[f].score + 14.0 {
        f = k.plan.flank;
    }
    let plan = Plan { flank: f, retreat: Some(choose_retreat(map, flood, k)) };
    // 天秤: 敵が支配している間は、待つ手と下がる手を外す(上の3択で動く場合を除く)。支配が止まっていても、負ける危険の方が大きければ引かない
    let (go, holds) = (k.risk.bold > 0.0, k.flags.weigh && k.enemy_holds);
    // 拠点を取られている間は、押さえている敵を撃つ(HOLD)・進む(PUSH)・隠れる(RETREAT、弾が少なければRELOAD)から選ぶ
    let contest = k.contesting();
    let shoot = contest && can_shoot_holder(map, k);
    let keep = |a: usize| match a {
        FLANK | RETREAT if k.guard => false,
        RELOAD if k.loading => !k.pressed() && in_danger(k),     // もう込めている。選ぶのは、敵が来たので隠れるときだけ
        FLANK if k.tempo != Tempo::Normal => false,              // 回り道をする時間はない
        RELOAD if k.tempo == Tempo::Rush && k.ammo > 0 => false, // 撃ち切るまで攻める
        FLANK if k.opening => false,
        RELOAD if k.opening && k.ammo > 8 => false,
        HOLD if contest => shoot,
        FLANK if contest && k.style.pincer <= 8.0 => false,
        RETREAT if contest => !go && in_danger(k),
        RELOAD if shoot && k.ammo > 8 => false,
        PUSH => true,
        RETREAT => !holds && !go,
        HOLD => k.on_point || (!holds && !go),
        FLANK => !k.risk.all_in && !(go && k.on_point) && (!holds || (k.flank_stage < 2 && flanks[f].len / R::SPEED < (k.goal - k.theirs()) * 0.6)),
        // 敵が見えていて撃てるうちは、リロードを始めない。撃ち切るか、隠れてから行う。前へ出るべき時も、弾が残っているならしない
        _ => k.ammo < R::CAPACITY && !(k.flags.careful && k.ammo > 0 && !k.visible.is_empty()) && !(go && k.ammo > 8),
    };
    let mut options = Few::default();
    [PUSH, HOLD, FLANK, RETREAT, RELOAD].into_iter().filter(|a| keep(*a)).for_each(|a| options.push(a));
    (options, plan)
}
