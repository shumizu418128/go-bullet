//! 歩く、止まる、向きを変える。壁や、ほかの選手との重なりもここで直す。

use super::combat::pick_target;
use super::steer::{choose_goal, reckless};
use super::{Phase, Player, World};
use crate::grid::{RAD, Vec2, WATER, ang_diff, angle_to, clear_walk, dist, length, solid, v2};
use crate::knowledge::{Knowledge, latest};
use crate::maps::GameMap;
use crate::nav::steer;
use crate::rules::{self as R, FLANK, HOLD, PLAYERS, PUSH, RELOAD, RETREAT, team_of};
use crate::senses::shooter_of;
use crate::tactics::{Threat, exposed, threats_of};
use std::f64::consts::PI;

/// 銃ごとの撃ち合う距離(fight)より遠い敵には、止まって短く撃っては進む。届かない敵(reach より遠い)や、銃の力を出せない敵(good より遠い)は撃たずに近づく。
/// 走り撃ちはできないので、撃つなら足を止める。遠い敵へ一度に撃つ秒数、その後に進む秒数、移動中でも応戦する距離。
const STOP_BURST: f64 = 0.9;
const STOP_GAP: f64 = 0.8;
const STOP_NEAR: f64 = 6.0;

/// 今は足を止めて撃つべきか。隠れる途中は走り抜ける。下がる・飛び出す途中は、目の前に敵がいるときだけ止まる。
fn stop_to_shoot(w: &mut World, i: usize, k: &Knowledge) -> bool {
    let p = &w.players[i];
    if p.reload > 0.0 || p.ammo <= 0 {
        return false;
    }
    let Some((_, aim)) = pick_target(w, i) else { return false };
    let (t, map, p) = (w.t, w.map, &mut w.players[i]);
    if p.post.is_some() && p.phase == Phase::Hide {
        return false;
    }
    if k.risk.all_in && dist(p.p, map.center) > map.radius {
        return false; // 今行かなければ負ける。拠点に入るまでは撃たずに走る
    }
    if let Some(post) = p.post
        && dist(p.p, post.peek) > 0.2
        && dist(p.p, post.peek) < 2.0
    {
        return false; // 顔を出す位置まで出切ってから撃つ
    }
    let d = dist(p.p, aim);
    if d < STOP_NEAR {
        return true;
    }
    if p.action == RETREAT || p.action == RELOAD || t < p.dash_until || (k.opening && p.action == PUSH) {
        return false;
    }
    if d < k.within(p.gun().fight) {
        return true;
    }
    if d > k.within(p.gun().reach) {
        return false;
    }
    // 遠い敵には、止まって短く撃っては進む
    if t >= p.burst_end + STOP_GAP {
        p.burst_end = t + STOP_BURST;
    }
    t < p.burst_end
}

/// 殴りに踏み込む相手の位置。見えていて、間に障害物がない、一番近い敵。下がると決めている間は、手が届く敵だけを相手にする。
fn lunge(w: &World, i: usize) -> Option<Vec2> {
    let p = &w.players[i];
    if !w.flags[team_of(i)].melee || p.visible == 0 {
        return None;
    }
    let far = if p.action == RETREAT { R::MELEE_REACH } else { R::MELEE_STEP };
    let near = p.seen().map(|e| p.aim[e % 5]).filter(|q| dist(p.p, *q) <= far && clear_walk(&w.map.grid, p.p, *q));
    near.reduce(|a, b| if dist(p.p, b) < dist(p.p, a) { b } else { a })
}
/// next へ1歩進み、進んだ向きを返す。
fn advance(map: &GameMap, p: &mut Player, next: Vec2) -> f64 {
    let heading = angle_to(p.p, next);
    let v = (if map.grid.under(p.p) == WATER { R::WATER_SPEED } else { R::SPEED } * p.gun().speed * R::DT).min(dist(p.p, next));
    p.p.x += heading.cos() * v;
    p.p.y += heading.sin() * v;
    p.moving = true;
    collide(map, p);
    heading
}

pub fn walk(w: &mut World, i: usize) {
    let map = w.map;
    let g = &map.grid;
    // 他の選手の実位置を使うと情報が漏れるので、動きも本人の知識から決める
    let k = Knowledge::of(w, i);
    let mut threats = threats_of(&k);
    // 撃ってきた敵が何よりも先。向き直り、その敵を基準に位置を取り直す
    let shooter = shooter_of(w, &w.players[i]).and_then(|s| threats.iter().position(|e| e.idx == s));
    let urgent_turn = shooter.is_some_and(|n| !w.players[i].sees(threats[n].idx));
    if let Some(n) = shooter {
        threats.to_front(n);
    }
    if k.flags.walkload && !k.loading && k.ammo <= if k.hidden { R::CALM_LOAD } else { R::WALK_LOAD } && k.hurt == 0 && threats.is_empty() {
        w.players[i].reload = R::RELOAD_SEC;
    }
    choose_goal(w, i, &k, &mut threats);

    w.players[i].moving = false;
    let mut heading = w.players[i].dir;
    let prey = lunge(w, i).filter(|q| k.may_go(map, *q, 0.0)); // 残ると決めたら、外の敵は追わない
    if let Some(q) = prey {
        if dist(k.p, q) > R::MELEE_REACH * 0.6 {
            heading = advance(map, &mut w.players[i], q);
        }
    } else if let Some(goal) = w.players[i].goal.filter(|q| dist(k.p, *q) > 0.12)
        && !stop_to_shoot(w, i, &k)
    {
        if w.t >= w.players[i].repath_at {
            let path = if clear_walk(g, k.p, goal) && dist(k.p, goal) < 2.5 {
                vec![goal]
            } else {
                let crowd: Vec<Vec2> = k.allies.iter().map(|a| a.p).filter(|a| dist(*a, k.p) > 0.1).collect();
                let seen: Vec<_> = threats.iter().take(3).map(|e| g.field(g.cell(e.p))).collect();
                let cells = w.flood.path(g, &map.links, k.p, goal, &crowd, &seen, if k.flags.careful { 2.0 } else { 1.2 });
                cells.into_iter().map(|c| g.center(c as usize)).collect()
            };
            let p = &mut w.players[i];
            p.path = path;
            p.path_i = 0;
            p.repath_at = w.t + 0.7;
        }
        let p = &mut w.players[i];
        while p.path_i + 1 < p.path.len() && dist(p.p, p.path[p.path_i]) < 0.35 {
            p.path_i += 1;
        }
        // 敵を把握している間は近道をせず、射線を避けた経路をそのままたどる
        if threats.is_empty() {
            p.path_i = steer(g, p.p, &p.path, p.path_i);
        }
        if let Some(next) = p.path.get(p.path_i).copied().filter(|q| dist(k.p, *q) > 0.1)
            && !reckless(w, i, &k, &threats)
        {
            heading = advance(map, &mut w.players[i], next);
        }
    }
    // 向き: 見えている敵 > 撃ち合い中の敵の方向 > 進行方向 > 音など
    let (target, p) = (pick_target(w, i), &w.players[i]);
    let danger = |e: &&Threat| e.age < 2.0 && exposed(g, e.p, p.p);
    let want = if let Some(q) = prey {
        angle_to(p.p, q)
    } else if urgent_turn {
        angle_to(p.p, threats[0].p)
    } else if let Some((_, aim)) = target {
        angle_to(p.p, aim)
    } else if let Some(e) = threats.iter().find(danger).filter(|_| k.flags.careful) {
        angle_to(p.p, e.p) // 撃たれうる敵には、移動中も体を向ける
    } else if !threats.is_empty() && (p.post.is_some() || !p.moving) {
        angle_to(p.p, threats[0].p)
    } else if !p.moving && (p.action != HOLD || !k.remembered.is_empty()) {
        watch_direction(w, p, &k)
    } else if let Some(s) = k.sounds.first().filter(|_| !p.moving) {
        p.dir + f64::from(s.sector) * PI / 4.0
    } else if k.support && !p.moving {
        angle_to(p.p, map.center) // 援護の位置に着いたら、拠点を見張る
    } else {
        heading
    };
    let (dir, lim) = (p.dir, R::TURN_DEG_PER_SEC * RAD * R::DT);
    w.players[i].dir = ang_diff(0.0, dir + ang_diff(dir, want).min(lim).max(-lim));
}
/// 見張る方向。味方がすでに見ている方向とは別の方向を受け持つ。
fn watch_direction(w: &World, p: &Player, k: &Knowledge) -> f64 {
    if let Some(a) = latest(k, p.p) {
        return a;
    }
    if let Some(s) = k.sounds.first() {
        return p.dir + f64::from(s.sector) * PI / 4.0;
    }
    let enemy_way = if p.side == 0 { 0.0 } else { PI };
    let base = if p.action == FLANK { angle_to(p.p, w.map.center) } else { enemy_way + ((p.idx % 5) as f64 - 2.0) * 0.6 };
    base + (w.t * 0.9 + p.idx as f64 * 1.3).sin() * 0.5
}

/// 円(選手)が壁のマスにめり込んだ分を押し戻す。
fn collide(map: &GameMap, p: &mut Player) {
    let (g, r, q) = (&map.grid, R::RADIUS, &mut p.p);
    q.x = q.x.min(g.w as f64 - r).max(r);
    q.y = q.y.min(g.h as f64 - r).max(r);
    let mut cy = (q.y - r).floor();
    while cy <= (q.y + r).floor() {
        let mut cx = (q.x - r).floor();
        while cx <= (q.x + r).floor() {
            if solid(g.at(cx as i32, cy as i32)) {
                let n = v2(q.x.min(cx + 1.0).max(cx), q.y.min(cy + 1.0).max(cy));
                let (dx, dy) = (q.x - n.x, q.y - n.y);
                let d = length(dx, dy);
                if d > 0.0 && d < r {
                    *q = v2(n.x + dx / d * r, n.y + dy / d * r);
                }
            }
            cx += 1.0;
        }
        cy += 1.0;
    }
}
/// 重なった選手どうしを押し離す。
pub fn separate(w: &mut World) {
    for i in 0..PLAYERS {
        for j in i + 1..PLAYERS {
            let (a, b, min) = (&w.players[i], &w.players[j], R::RADIUS * 2.0);
            if !a.alive || !b.alive {
                continue;
            }
            let d = dist(a.p, b.p);
            if d >= min {
                continue;
            }
            let ang = if d < 1e-6 { w.rng.next() * PI * 2.0 } else { angle_to(a.p, b.p) };
            let push = (min - d) / 2.0;
            for (n, sign) in [(i, -1.0), (j, 1.0)] {
                let p = &mut w.players[n].p;
                p.x += sign * (ang.cos() * push);
                p.y += sign * (ang.sin() * push);
            }
            collide(w.map, &mut w.players[i]);
            collide(w.map, &mut w.players[j]);
        }
    }
}
