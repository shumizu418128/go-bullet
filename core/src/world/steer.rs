//! 選んだ行動を、FPSの基本に沿った動きに落とし込む。ここで決めるのは目的地(goal)だけで、歩くのは walk.rs。

use super::{Phase, Player, World};
use crate::grid::{Vec2, clear_walk, dist};
use crate::knowledge::{Knowledge, Tempo};
use crate::options::choose_point_spot;
use crate::rules::{self as R, FLANK, HOLD, PUSH, RELOAD, RETREAT};
use crate::senses::shooter_of;
use crate::tactics::{Threats, body_seen, exposed, find_area, find_hide, find_post, find_shift, find_watch, near_cover, safe_from};

pub fn choose_goal(w: &mut World, i: usize, k: &Knowledge, threats: &mut Threats) {
    let (map, t) = (w.map, w.t);
    let shooting = k.contesting() && w.players[i].action == HOLD;
    // 拠点を押さえている敵を撃つと決めたら、その敵を基準に位置を取る。撃ってきた敵がいれば、そちらが先
    if shooting
        && shooter_of(w, &w.players[i]).is_none()
        && let Some(n) = threats.iter().position(|e| map.on_point(e.p))
    {
        threats.to_front(n);
    }
    let engaged = threats.first().is_some_and(|q| dist(k.p, q.p) < k.within(R::GUNS[k.gun].fight + k.style.range));
    let p = &mut w.players[i];
    // 行動の初期値は HOLD だが、まだ何も決めていないので、敵がいなければ遮蔽物を探しに動かない
    if k.flags.ready && !p.decided && threats.is_empty() {
        return p.go_to(None);
    }
    if p.action == RELOAD {
        return hide_to_load(w, i, k, threats);
    }
    if p.action == RETREAT {
        return p.go_to(p.plan.retreat);
    }
    // 引っ込んだつもりで丸見えなら、待たずに撃ち返し、その敵に合わせて位置を取り直す
    if p.post.is_some_and(|q| k.flags.careful && p.ammo > 0 && p.phase == Phase::Hide && t - p.back_at > 1.0 && dist(p.p, q.hide) < 0.5)
        && let Some(n) = threats.iter().position(|e| e.age < 0.6 && body_seen(&map.grid, e.p, p.p))
    {
        threats.to_front(n);
        p.post = None;
        p.post_at = -9.0;
        p.back_at = t;
    }
    if stalk(w, i, k, threats) {
        return;
    }
    // 天秤が振り切れたら(今行かなければ負ける)、遮蔽での撃ち合いをやめ、撃たずに拠点へ走り込む
    let action = w.players[i].action;
    if !k.risk.all_in && !(k.opening && action == PUSH) && engaged && t >= w.players[i].dash_until && fight(w, i, k, threats) {
        return;
    }
    let p = &mut w.players[i];
    p.post = None;
    if shooting && p.reload <= 0.0 && threats.iter().any(|q| p.sees(q.idx) && dist(k.p, q.p) < k.within(p.gun().reach)) {
        return p.go_to(None); // 遠くても、見えているなら足を止めて撃ち続ける
    }
    match action {
        HOLD | PUSH if k.support && !map.watch[k.side].is_empty() => watch(w, i, k),
        HOLD | PUSH if k.spread && spread(w, i, k) => {}
        HOLD => hold(w, i, k),
        // 近距離の銃は、回り込んだ先で構えず、そのまま拠点へ入る
        FLANK if k.close_only() && w.players[i].flank_stage == 2 => push(w, i, k),
        FLANK => flank(w, i),
        _ => push(w, i, k),
    }
}

/// 弾を込める間の居場所。隠れ終えたら、残りの秒数で行ける範囲で、射線に出ないまま位置を変える。
fn hide_to_load(w: &mut World, i: usize, k: &Knowledge, threats: &Threats) {
    let (map, t, g) = (w.map, w.t, &w.map.grid);
    let (p, inside) = (&mut w.players[i], |q: Vec2| k.may_go(map, q, 0.3));
    if threats.is_empty() {
        let q = p.goal.filter(|q| inside(*q)).or_else(|| if k.guard { None } else { near_cover(map, k, 3.0) });
        return p.go_to(q);
    }
    // 隠れ場所は、今の場所が危なくなったときだけ選び直す
    let bad = |q: Vec2| t - p.spot_at > 0.4 && (!safe_from(g, q, threats) || (k.flags.careful && dist(p.p, q) < 0.4 && threats.iter().any(|e| e.age < 0.6 && body_seen(g, e.p, p.p))));
    if p.spot_at < 0.0 || p.goal.is_none_or(|q| bad(q) || !inside(q)) {
        p.go_to(find_hide(map, &mut w.flood, k, threats, 8.0, inside));
        p.spot_at = t;
    } else if k.loading
        && p.goal.is_some_and(|q| dist(k.p, q) < 0.4)
        && safe_from(g, k.p, threats)
        && let Some(q) = find_shift(map, &mut w.flood, k, threats, p.reload * R::SPEED, inside)
    {
        p.go_to(Some(q));
        p.spot_at = t;
    }
}

/// 拠点の中で、壁のすぐ裏に敵がいる。互いに待つだけでは時間切れになるので、回り込むか角で待つかを約1秒ごとに決め直す。
/// 負けそうなほど回り込み、倒されそうなほど待つ。回り込むなら true。
fn stalk(w: &mut World, i: usize, k: &Knowledge, threats: &Threats) -> bool {
    let (map, t, p) = (w.map, w.t, &mut w.players[i]);
    if !k.flags.stalk || !matches!(p.action, PUSH | HOLD) || !k.on_point {
        return false;
    }
    let behind_wall = |q: Vec2| map.on_point(q) && dist(k.p, q) < R::STALK_RANGE && !clear_walk(&map.grid, k.p, q);
    let Some(e) = threats.iter().find(|e| e.age < 1.5 && behind_wall(e.p)) else { return false };
    if t >= p.stalk_at {
        let chance = match k.tempo {
            Tempo::Normal => ((0.5 + k.risk.bold * 0.5).clamp(0.25, 0.85) + k.style.prowl).clamp(0.05, 0.95),
            Tempo::Rush => 0.95,
            Tempo::Stall => 0.1,
        };
        p.stalk = w.rng.next() < chance;
        p.stalk_at = t + 0.8 + w.rng.next() * 0.6;
    }
    if p.stalk {
        p.post = None;
        p.go_to(Some(e.p));
    }
    p.stalk
}

fn hold(w: &mut World, i: usize, k: &Knowledge) {
    let (map, t, p) = (w.map, w.t, &mut w.players[i]);
    if t - p.spot_at > 2.0 || p.goal.is_some_and(|q| !k.may_go(map, q, 0.0)) {
        p.go_to(if k.guard { Some(choose_point_spot(map, k)) } else { near_cover(map, k, 3.5) });
        p.spot_at = t;
    }
}

/// 拠点は味方に任せ、離れた所から援護する。
fn watch(w: &mut World, i: usize, k: &Knowledge) {
    let (map, t, p) = (w.map, w.t, &mut w.players[i]);
    if t - p.spot_at > 2.0 || p.goal.is_none() {
        p.go_to(find_watch(map, k));
        p.spot_at = t;
    }
}

/// 拠点は味方に任せ、外へ広がって場所を押さえる。良い場所がなければ false。
fn spread(w: &mut World, i: usize, k: &Knowledge) -> bool {
    let (map, t) = (w.map, w.t);
    if t - w.players[i].spot_at > 2.0 || w.players[i].goal.is_none() {
        let Some(q) = find_area(map, k, &w.belief[k.team]) else { return false };
        w.players[i].go_to(Some(q));
        w.players[i].spot_at = t;
    }
    true
}

fn flank(w: &mut World, i: usize) {
    let p = &mut w.players[i];
    let r = &w.map.flank[p.side][p.plan.flank];
    let points = [r.a, r.b, r.end];
    if p.flank_stage < 2 && dist(p.p, points[p.flank_stage]) < 2.0 {
        p.flank_stage += 1;
    }
    p.go_to(Some(points[p.flank_stage]));
}

/// 拠点へ進む。手前では、少し遅れて来る味方を待ち、足並みを揃えて入る。
fn push(w: &mut World, i: usize, k: &Knowledge) {
    let (map, t, p) = (w.map, w.t, &mut w.players[i]);
    let eta = map.eta(p.p);
    let late = k.allies.iter().any(|a| a.action == PUSH && !a.on_point && a.eta > eta + 0.8 && a.eta < eta + 3.5);
    if !k.opening && !k.on_point && eta < 1.6 && eta > 0.3 && late && !k.allies.iter().any(|a| a.on_point) {
        let patience = match k.tempo {
            Tempo::Rush => 0.0,
            _ if k.risk.bold > 0.0 => 1.0,
            _ => 3.0,
        } * k.style.patience;
        if t - *p.wait_from.get_or_insert(t) < patience {
            if t - p.spot_at > 1.0 {
                p.go_to(near_cover(map, k, 3.0));
                p.spot_at = t;
            }
            return;
        }
    }
    if t - p.spot_at > 2.0 || p.goal.is_none() {
        p.go_to(Some(choose_point_spot(map, k)));
        p.spot_at = t;
    }
}

/// 遮蔽物を使った撃ち合い。出て撃ち、引っ込む。戦える場所が近くになければ false。
fn fight(w: &mut World, i: usize, k: &Knowledge, threats: &Threats) -> bool {
    let (map, t, main) = (w.map, w.t, threats[0].p);
    let (g, bold, here) = (&map.grid, k.risk.bold > 0.0, map.to_point[map.grid.cell(k.p)]);
    let p = &mut w.players[i];
    // 近くに遮蔽がないまま敵が見えているなら、背を向けて走らず、止まって撃つ(止まる方が当たる)
    let stand_and_shoot = |p: &mut Player| {
        let stand = k.flags.careful && p.visible != 0 && p.ammo != 0;
        if stand {
            p.go_to(None);
        }
        stand
    };
    let inside = |q: Vec2| k.may_go(map, q, 0.0);
    let stale = p.post.is_none_or(|q| (t - p.post_at > 0.8 && exposed(g, main, q.hide)) || !inside(q.hide) || !inside(q.peek));
    if stale {
        if t - p.post_at < 0.4 && p.post.is_none() {
            return stand_and_shoot(p); // 見つからなかった直後は探し直さない
        }
        let push = p.action == PUSH && !k.support;
        let ok = |n: usize, q: Vec2| {
            if k.guard { dist(q, map.center) <= map.radius - 1.0 } else { !push || if k.on_point { dist(q, map.center) < map.radius + 0.3 } else { map.to_point[n] <= here + 1.5 } }
        };
        p.post = find_post(map, &mut w.flood, k, threats, if push { 6.0 } else { 5.0 }, ok);
        p.post_at = t;
        if p.post.is_none() {
            return stand_and_shoot(p);
        }
        // 撃ち返すと決めた直後は、撃たれていても顔を出す
        p.phase = if !p.hurt.is_empty() && p.back_at != t { Phase::Hide } else { Phase::Peek };
        p.phase_at = t;
        p.phase_end = t + 1.6;
    }
    let post = p.post.unwrap();
    let helper = k.allies.iter().any(|a| a.covering && dist(a.p, p.p) < 14.0);
    let mate_reloading = k.allies.iter().any(|a| a.reloading && dist(a.p, p.p) < 10.0);
    let hurt: i32 = p.hurt.iter().filter(|h| h.0 > p.phase_at).map(|h| h.1).sum();
    if p.phase == Phase::Peek {
        // 撃たれたら引っ込む。味方がリロード中なら、多少の被弾は受け入れて援護を続ける
        let bearable = if bold {
            6.0
        } else if mate_reloading {
            4.0
        } else {
            2.0
        };
        if f64::from(hurt) >= f64::from(R::DAMAGE) * bearable * k.style.grit || t > p.phase_end || p.ammo == 0 || p.reload > 0.0 {
            p.phase = Phase::Hide;
            p.phase_at = t;
            p.phase_end = t + (if hurt > 0 { 0.9 } else { 0.5 } + w.rng.next() * 0.3) * if bold { 0.5 } else { 1.0 };
        }
    } else if t > p.phase_end && p.ammo > 0 && p.reload <= 0.0 {
        // 前へ出たい選手は、援護してくれる味方がいるとき(いなければ4秒後)に次の遮蔽物へ移る
        let wants = (p.action == PUSH && !k.on_point && !k.support) || (p.action == FLANK && p.flank_stage < 2);
        let haste = if bold {
            0.25
        } else if k.flags.weigh && k.enemy_holds {
            0.4
        } else {
            1.0
        };
        if wants && t - p.post_at > if helper { 2.0 } else { 4.0 } * haste {
            p.dash_until = t + if bold { 2.0 } else { 1.3 };
            p.post = None;
            p.spot_at = -9.0;
            p.post_at = -9.0;
            return false;
        }
        p.phase = Phase::Peek;
        p.phase_at = t;
        p.phase_end = t + 1.5 + w.rng.next() * 0.6;
    }
    p.go_to(Some(if p.phase == Phase::Peek { post.peek } else { post.hide }));
    true
}

/// この一歩が「撃つためでもないのに、安全な場所から把握済みの敵の射線へ出る」動きか。
pub fn reckless(w: &mut World, i: usize, k: &Knowledge, threats: &Threats) -> bool {
    let (g, t, p) = (&w.map.grid, w.t, &mut w.players[i]);
    let mut fresh = threats.iter().filter(|e| e.age < 2.0).peekable();
    let since = p.stop_from.take();
    if !k.flags.careful || fresh.peek().is_none() || t < p.go_until || t < p.dash_until || (p.post.is_some() && p.phase == Phase::Peek && p.ammo > 0) {
        return false;
    }
    let in_sight = |q: Vec2| fresh.clone().any(|e| exposed(g, e.p, q));
    if in_sight(p.p) || !p.path.iter().skip(p.path_i).take(2).any(|q| in_sight(*q)) {
        return false;
    }
    let from = since.unwrap_or(t);
    // 援護がいれば0.6秒、いなければ1.5秒様子を見てから渡る。長く待つと主導権を失って負ける。リロードと後退では出ていかない
    let wait = if k.urgent() {
        0.3
    } else if k.allies.iter().any(|a| a.covering && dist(a.p, p.p) < 14.0) {
        0.6
    } else {
        1.5
    };
    if p.action != RELOAD && p.action != RETREAT && t - from > wait {
        p.go_until = t + 1.5;
        return false;
    }
    p.stop_from = Some(from);
    true
}
