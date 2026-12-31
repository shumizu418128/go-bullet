//! 攻撃とダメージ。狙う相手を選び、撃つか殴り、当たった相手を倒すまで。

use super::{Event, World};
use crate::grid::{self, RAD, Vec2, ang_diff, angle_to, cast_ray, dist, round, solid, v2};
use crate::rules::{self as R, PLAYERS, team_of};
use crate::senses::{feel_hit, foes, shooter_of};
use crate::tactics::crossed;
use std::f64::consts::PI;

/// 狙う敵とその照準。近くて向きが合う敵を優先し、味方が撃っている敵には集中する。拠点を取られている間は、押さえている敵を優先する。
pub fn pick_target(w: &World, i: usize) -> Option<(usize, Vec2)> {
    let p = &w.players[i];
    if p.visible == 0 {
        return None;
    }
    let (shooter, first) = (shooter_of(w, p), team_of(i) * 5);
    let held = w.flags[team_of(i)].contest && w.zone == 1 - team_of(i) as i32;
    let (mut best, mut bs) = (None, f64::INFINITY);
    for idx in p.seen() {
        let focus = w.players[first..first + 5].iter().any(|a| a.idx != i && a.alive && a.aim_at == Some(idx) && w.t - a.last_fired < 0.8);
        let aim = p.aim[idx % 5];
        let s = dist(p.p, aim) + ang_diff(p.dir, angle_to(p.p, aim)).abs() * 6.0
            - if focus { 3.0 } else { 0.0 }
            - if shooter == Some(idx) { 8.0 } else { 0.0 }
            - if held && w.map.on_point(aim) { 6.0 } else { 0.0 };
        if s < bs {
            (bs, best) = (s, Some((idx, aim)));
        }
    }
    best
}

/// 手が届く敵を武器で殴る。間合いに入って一呼吸おいてから殴り、殴ったら相手の番号を返す。
/// 手が届く敵がいれば near が true になり、その間は撃たない。
fn strike(w: &mut World, i: usize) -> (bool, Option<usize>) {
    let (g, t, p) = (&w.map.grid, w.t, &w.players[i]);
    let gap = |e: usize| dist(p.p, w.players[e].p);
    let open = |e: usize| cast_ray(g, p.p, angle_to(p.p, w.players[e].p), gap(e), |c, _| solid(c)) >= gap(e);
    let near = p.seen().filter(|&e| w.players[e].alive && gap(e) <= R::MELEE_REACH && open(e));
    let Some(e) = near.reduce(|a, b| if gap(b) < gap(a) { b } else { a }) else {
        w.players[i].swing = None;
        return (false, None);
    };
    let facing = ang_diff(p.dir, angle_to(p.p, w.players[e].p)).abs() < 60.0 * RAD;
    let ready = match p.swing {
        Some((who, at)) if who == e => at,
        _ => (t + R::MELEE_WIND.0 + w.rng.next() * R::MELEE_WIND.1).max(p.swung + R::MELEE_GAP),
    };
    let p = &mut w.players[i];
    if t < ready || !facing {
        p.swing = Some((e, ready));
        return (true, None);
    }
    (p.swing, p.swung) = (None, t);
    (true, Some(e))
}

/// 全員の攻撃を先に計算してからダメージを入れる。処理順による有利不利をなくし、相打ちも起こる。
pub fn attack(w: &mut World) {
    let mut hits = vec![];
    for i in (0..PLAYERS).filter(|&i| w.players[i].alive).collect::<Vec<_>>() {
        if w.flags[team_of(i)].melee {
            let (near, hit) = strike(w, i);
            hits.extend(hit.map(|to| Hit { from: i, to, melee: true }));
            if near {
                continue;
            }
        }
        hits.extend(fire(w, i).map(|to| Hit { from: i, to, melee: false }));
    }
    let alive: Vec<usize> = (0..PLAYERS).filter(|&i| w.players[i].alive).collect();
    for hit in hits {
        wound(w, hit);
    }
    for i in alive {
        if w.players[i].hp <= 0 {
            fall(w, i);
        }
    }
}

struct Hit {
    from: usize,
    to: usize,
    melee: bool,
}

/// 撃てる状態で狙う敵がいれば1発撃ち、当たった相手の番号を返す。
fn fire(w: &mut World, i: usize) -> Option<usize> {
    let (g, t) = (&w.map.grid, w.t);
    let p = &w.players[i];
    // 走り撃ちはできない
    if p.reload > 0.0 || p.ammo <= 0 || p.cooldown > 0.0 || p.moving {
        return None;
    }
    let (idx, aim) = pick_target(w, i)?;
    if t - p.seen_since[idx % 5].unwrap_or(t) < p.gun().aim {
        return None;
    }
    let (at, want, gun) = (p.p, angle_to(p.p, aim), p.gun());
    if dist(at, aim) > gun.reach {
        return None;
    }
    if ang_diff(p.dir, want).abs() > 7.0 * RAD {
        return None;
    }
    let spread = (-2.0 * (1.0 - w.rng.next()).ln()).sqrt() * (2.0 * PI * w.rng.next()).cos(); // 正規分布のばらつき
    let ang = want + spread * (gun.spread_at(dist(at, aim)) * RAD);
    let p = &mut w.players[i];
    p.ammo -= 1;
    p.cooldown = gun.interval;
    p.last_fired = t;
    p.aim_at = Some(idx);
    let (mut end, mut hit) = (cast_ray(g, at, ang, f64::INFINITY, |c, _| c == grid::WALL), None);
    for e in w.players[foes(i)].iter().filter(|e| e.alive) {
        let (dx, dy) = (e.p.x - at.x, e.p.y - at.y);
        let (along, off) = (dx * ang.cos() + dy * ang.sin(), (-dx * ang.sin() + dy * ang.cos()).abs());
        if along > 0.0 && along < end && off < R::RADIUS {
            (end, hit) = (along, Some(e.idx));
        }
    }
    w.shots.push((i, at, v2(at.x + ang.cos() * end, at.y + ang.sin() * end), hit));
    hit
}

/// 命中1つ分のダメージを入れ、連携を数える。
fn wound(w: &mut World, Hit { from, to, melee }: Hit) {
    if w.players[to].hp <= 0 {
        return;
    }
    let t = w.t;
    let (a, b) = (w.players[from].p, w.players[to].p);
    let blast = !w.flags[team_of(from)].melee && dist(a, b) <= R::POINT_BLANK;
    let (close, head) = (melee || blast, !melee && w.rng.next() < R::HEADSHOT);
    let amount = if melee || head { R::HP } else { round(w.players[from].gun().damage_at(dist(a, b))) as i32 * if blast { R::POINT_BLANK_MUL } else { 1 } };
    let v = &mut w.players[to];
    v.hp = (v.hp - amount).max(0);
    v.hurt.push((t, amount));
    feel_hit(w, to, from);
    if !melee {
        w.belief[team_of(to)].guns[from % 5] = Some(w.players[from].gun);
    }
    let (s, v) = (&mut w.stats[team_of(from)], &mut w.players[to]);
    s.hits += 1.0;
    // 2秒以内に別の味方も当てていれば「連携した命中」、別の角度からなら「挟んだ命中」
    let mut mates = v.hit_by.iter().enumerate().filter(|(n, _)| *n != from % 5).filter_map(|(_, h)| h.filter(|h| t - h.0 < 2.0)).peekable();
    if mates.peek().is_some() {
        s.joint += 1.0;
    }
    if mates.any(|h| crossed(b, h.1, a)) {
        s.cross += 1.0;
    }
    v.hit_by[from % 5] = Some((t, a));
    if v.hp == 0 {
        s.kills += 1.0;
        w.events.push(Event::Kill { t, killer: from, victim: to, close, head });
    }
}

/// 倒れた選手を退かせる。倒れる瞬間を見た人がいるチームだけが、記憶からその敵を消せる。
fn fall(w: &mut World, v: usize) {
    let p = &mut w.players[v];
    p.alive = false;
    p.moving = false;
    p.respawn_at = if w.respawns.is_none_or(|n| w.returned[v] < n) { w.t + R::RESPAWN_SEC } else { f64::INFINITY };
    let foes = &mut w.players[foes(v)];
    let witnessed = foes.iter().any(|p| p.sees(v));
    for p in foes {
        if witnessed || w.flags[team_of(p.idx)].radio {
            // 撃破は、報告し合っていれば全員に伝わる
            p.known.retain(|k| k.idx != v);
            p.inbox.retain(|r| r.idx != v);
        }
        p.visible &= !(1 << v);
    }
}
