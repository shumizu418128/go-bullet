//! 記憶と注意。自分で得た情報(見た・撃たれた・聞いた)は最優先で、必ず処理する。
//! 見た敵はすぐ味方全員に伝え、いつまでも覚えている。radio を切ったときだけ、報告は残った注意力で処理し、情報が集中すると聞き逃す。

use crate::grid::{BUSH, Rng, Vec2, ang_diff, angle_to, cast_ray, clear_sight, dist, length, solid, v2};
use crate::maps::GameMap;
use crate::nav::nearest_free;
use crate::rules::{self as R, PLAYERS, team_of};
use crate::world::{Player, World};
use std::f64::consts::PI;

/// 知っている敵。t は確かめた時刻、by は確かめた選手。
#[derive(Clone, Copy)]
pub struct Known {
    pub idx: usize,
    pub p: Vec2,
    pub t: f64,
    pub by: usize,
    /// 見たのではなく、足音などから推定した
    pub heard: bool,
    /// 撃たれて気づいた
    pub shot: bool,
    /// 見えていた間の速さ
    vel: Vec2,
    /// 予測した今の位置と、予測した時刻
    pub guess: Option<Vec2>,
    guess_at: f64,
}
impl Known {
    fn new(idx: usize, p: Vec2, t: f64, by: usize, heard: bool) -> Self {
        Known { idx, p, t, by, heard, shot: false, vel: v2(0.0, 0.0), guess: None, guess_at: -9.0 }
    }
}
/// 味方からの報告。声なので少し遅れて届き、位置も大まか。聞き取れないまま0.6秒たつと消える。
#[derive(Clone, Copy)]
pub struct Report {
    pub idx: usize,
    p: Vec2,
    t: f64,
    by: usize,
    heard: bool,
    /// 動いていた向きと速さ
    vel: Vec2,
    due: f64,
}

impl Player {
    pub fn knows(&self, idx: usize) -> Option<&Known> {
        self.known.iter().find(|k| k.idx == idx)
    }
    /// 知っている敵を書き換える。並び順は最初に知った順のまま。
    fn learn(&mut self, k: Known) {
        match self.known.iter_mut().find(|q| q.idx == k.idx) {
            Some(q) => *q = k,
            None => self.known.push(k),
        }
    }
}

/// 位置の誤差を付ける。壁の中になったら近くの床へ寄せる。
fn blur(map: &GameMap, rng: &mut Rng, q: Vec2, r: f64) -> Vec2 {
    let g = &map.grid;
    let a = rng.next() * PI * 2.0;
    let d = rng.next() * r;
    let v = v2((q.x + a.cos() * d).min(g.w as f64 - 0.5).max(0.5), (q.y + a.sin() * d).min(g.h as f64 - 0.5).max(0.5));
    if solid(g.under(v)) { g.center(nearest_free(g, v, |_| true).unwrap()) } else { v }
}

/// 撃たれたら、どこから撃たれたかに即座に気づく。何より優先し、注意力も要らない。
pub fn feel_hit(w: &mut World, to: usize, from: usize) {
    let (t, at) = (w.t, w.players[from].p);
    let p = &mut w.players[to];
    p.shot_by = Some((from, t));
    if !p.sees(from) {
        p.learn(Known { shot: true, ..Known::new(from, blur(w.map, &mut w.rng, at, 0.5), t, to, true) });
    }
}
/// 直近1秒に自分を撃った敵。居場所を把握しているものだけ。
pub fn shooter_of(w: &World, p: &Player) -> Option<usize> {
    p.shot_by.filter(|(idx, t)| w.t - t < 1.0 && p.knows(*idx).is_some()).map(|s| s.0)
}

/// 視覚・聴覚・記憶・味方との共有を更新する。
pub fn perceive(w: &mut World) {
    for i in 0..PLAYERS {
        look(w, i);
    }
    for i in 0..PLAYERS {
        if w.players[i].alive {
            remember(w, i);
            attend(w, i);
        }
    }
    for i in 0..PLAYERS {
        if w.players[i].alive {
            if w.flags[team_of(i)].radio { share(w, i) } else { call_out(w, i) }
        }
    }
    for i in 0..PLAYERS {
        if w.players[i].alive && w.flags[team_of(i)].predict {
            let mut known = std::mem::take(&mut w.players[i].known);
            known.retain_mut(|k| w.players[i].sees(k.idx) || predict(w, &w.players[i], k));
            w.players[i].known = known;
        }
    }
}

fn look(w: &mut World, i: usize) {
    let (g, me) = (&w.map.grid, &w.players[i]);
    let (mut visible, mut aim) = (0, me.aim);
    if me.alive {
        for e in w.players[foes(i)].iter().filter(|e| e.alive) {
            let a = angle_to(me.p, e.p);
            if ang_diff(me.dir, a).abs() > R::FOV_DEG / 2.0 * (PI / 180.0) {
                continue;
            }
            // 中心と左右の肩のどれかが見えれば「見えた」とする。照準もその位置に合わせる
            let revealed = w.t - e.last_fired < 0.6;
            let part = [0.0, 0.3, -0.3].iter().map(|o| v2(e.p.x - a.sin() * o, e.p.y + a.cos() * o)).find(|q| clear_sight(g, me.p, *q, revealed));
            if let Some(q) = part {
                visible |= 1 << e.idx;
                aim[e.idx % 5] = q;
            }
        }
    }
    let (t, p) = (w.t, &mut w.players[i]);
    p.visible = visible;
    if !p.alive {
        return;
    }
    p.aim = aim;
    for idx in foes(i) {
        let since = &mut p.seen_since[idx % 5];
        *since = if visible >> idx & 1 == 1 { since.or(Some(t)) } else { None };
    }
    p.hurt.retain(|h| t - h.0 <= 2.0);
}
/// 相手チームの選手の番号の範囲。
pub fn foes(i: usize) -> std::ops::Range<usize> {
    if i < 5 { 5..10 } else { 0..5 }
}

/// 見えている敵を記憶に書き込む。動く速さも覚え、見失った後の予測に使う。
fn remember(w: &mut World, i: usize) {
    for idx in w.players[i].seen() {
        let (t, at) = (w.t, w.players[idx].p);
        let p = &mut w.players[i];
        let mut k = Known::new(idx, at, t, i, false);
        if let Some(old) = p.knows(idx).filter(|o| !o.heard && o.by == i) {
            let dt = t - old.t;
            if dt > 0.0 && dt < 0.15 {
                let mix = |v: f64, was: f64| was * 0.7 + v * 0.3;
                k.vel = v2(mix((at.x - old.p.x) / dt, old.vel.x), mix((at.y - old.p.y) / dt, old.vel.y));
            }
        }
        p.learn(k);
    }
}

/// 自分で聞いた音を必ず処理し、残った注意力で味方の報告を近い敵のものから処理する。
fn attend(w: &mut World, i: usize) {
    let (t, locate, radio) = (w.t, w.flags[team_of(i)].steps, w.flags[team_of(i)].radio);
    let p = &mut w.players[i];
    let gain = if t - p.last_fired < 0.3 { R::ATTENTION_FIRING } else { R::ATTENTION_PER_SEC };
    p.mind = (p.mind + (t - p.mind_at).max(0.0) * gain).min(R::ATTENTION_MAX);
    p.mind_at = t;
    for idx in foes(i) {
        let e = &w.players[idx];
        let (at, moving, fired) = (e.p, e.moving, e.last_fired);
        if !e.alive || w.players[i].sees(idx) {
            continue;
        }
        let p = &mut w.players[i];
        let d = dist(p.p, at);
        let old = |h: &[Option<(f64, f64)>; 5]| h[idx % 5].map_or(-9.0, |s| s.1);
        // 足音: 動いている敵だけが出す。近ければ位置まで、遠ければ方向だけ分かる
        if moving && d <= R::FOOTSTEP_RANGE {
            let place = locate && d <= R::FOOTSTEP_LOCATE;
            if if place { p.knows(idx).is_none_or(|o| t - o.t >= 0.5) } else { t - old(&p.steps) > 0.7 } {
                p.mind = (p.mind - 1.0).max(0.0);
                p.steps[idx % 5] = Some((angle_to(p.p, at), t));
                if place {
                    p.learn(Known::new(idx, blur(w.map, &mut w.rng, at, d * 0.15), t, i, true));
                }
            }
        }
        // 銃声: 方向だけ分かる
        if t - fired < 0.1 && fired >= 0.0 && d <= R::GUNSHOT_RANGE && t - old(&p.gunshots) > 0.7 {
            p.mind = (p.mind - 1.0).max(0.0);
            p.gunshots[idx % 5] = Some((angle_to(p.p, at), t));
        }
    }
    let p = &mut w.players[i];
    let waiting = p.inbox.len();
    p.inbox.retain(|r| t - r.due <= 0.6);
    let mut missed = p.inbox.len() < waiting;
    let mut reports: Vec<(f64, usize)> = p.inbox.iter().enumerate().filter(|(_, r)| r.due <= t).map(|(n, r)| (dist(p.p, r.p), n)).collect();
    reports.sort_by(|a, b| a.0.total_cmp(&b.0));
    for &(_, n) in &reports {
        if !radio {
            if p.mind < 1.0 {
                missed = true;
                break;
            }
            p.mind -= 1.0;
        }
        let r = p.inbox[n];
        p.inbox[n].due = f64::NAN; // 聞き終えた印
        if p.knows(r.idx).is_none_or(|o| o.t < r.t - if radio { 0.05 } else { 0.2 }) {
            p.learn(Known { vel: r.vel, ..Known::new(r.idx, r.p, r.t, r.by, r.heard) });
        }
    }
    p.inbox.retain(|r| !r.due.is_nan());
    if missed {
        p.missed_at = t;
    }
    for h in p.steps.iter_mut().chain(&mut p.gunshots) {
        *h = h.filter(|s| t - s.1 <= R::SOUND_SEC);
    }
    if radio {
        return; // いつまでも、何人でも覚えている
    }
    p.known.retain(|k| t - k.t <= R::MEMORY_SEC);
    // 視界の外の敵を覚えていられる数には限りがある。また聞きの古いものから忘れる
    let room = R::MEMORY_MAX.saturating_sub(p.visible.count_ones() as usize).max(1);
    let mut hidden: Vec<Known> = p.known.iter().filter(|k| !p.sees(k.idx)).copied().collect();
    if hidden.len() > room {
        hidden.sort_by(|a, b| (b.by == i).cmp(&(a.by == i)).then(b.t.total_cmp(&a.t)));
        p.known.retain(|k| !hidden[room..].iter().any(|h| h.idx == k.idx));
    }
}

/// 知っている敵の位置を、味方全員にまとめて伝える。人から聞いた話も伝えるので、復帰したばかりの味方にもすぐ行き渡る。
/// 伝えるのは、最後に確かめた位置と時刻、動いていた向き。相手がもっと新しく知っている敵については言わない。
fn share(w: &mut World, i: usize) {
    let t = w.t;
    if t - w.players[i].called_at < R::RADIO_EVERY {
        return;
    }
    w.players[i].called_at = t;
    for n in 0..w.players[i].known.len() {
        let k = w.players[i].known[n];
        for a in (team_of(i) * 5..team_of(i) * 5 + 5).filter(|&a| a != i) {
            let mate = &w.players[a];
            let told = mate.inbox.iter().any(|r| r.idx == k.idx && r.t >= k.t - 0.05);
            if !mate.alive || told || mate.knows(k.idx).is_some_and(|o| o.t >= k.t - 0.05) {
                continue;
            }
            let p = if k.by == i { blur(w.map, &mut w.rng, k.p, R::RADIO_BLUR) } else { k.p };
            w.players[a].inbox.push(Report { idx: k.idx, p, t: k.t, by: k.by, heard: k.heard, vel: k.vel, due: t + R::RADIO_DELAY });
        }
    }
}

/// 敵の位置を味方に伝える。1人が伝えられるのは0.5秒に1件で、同じ敵は1秒空ける。
fn call_out(w: &mut World, i: usize) {
    let (t, p) = (w.t, &mut w.players[i]);
    if t - p.called_at < R::CALL_EVERY {
        return;
    }
    let (mut best, mut bs) = (None, f64::INFINITY);
    for k in p.known.iter().filter(|k| k.by == i && t - k.t <= 0.3) {
        let last = p.called[k.idx % 5];
        let s = if k.heard { 4.0 } else { 0.0 } + last;
        if t - last >= 1.0 && s < bs {
            (bs, best) = (s, Some(*k));
        }
    }
    let Some(k) = best else { return };
    p.called_at = t;
    p.called[k.idx % 5] = t;
    for a in team_of(i) * 5..team_of(i) * 5 + 5 {
        if a != i && w.players[a].alive {
            let r = Report { idx: k.idx, p: blur(w.map, &mut w.rng, k.p, 0.8), t: k.t, by: i, heard: k.heard, vel: v2(0.0, 0.0), due: t + 0.25 };
            w.players[a].inbox.push(r);
        }
    }
}

/// 見失った敵の今の居場所を予測する。見えていた動きを延ばし、そこを見て誰もいなければ、
/// 移動できる範囲にある死角(壁の裏)のうち一番近い所へ考えを改める。死角もなければ忘れる(falseを返す)。
fn predict(w: &World, p: &Player, k: &mut Known) -> bool {
    if w.t - k.guess_at < 0.25 {
        return true;
    }
    let (g, flags) = (&w.map.grid, w.flags[team_of(p.idx)]);
    let (age, v) = (w.t - k.t, length(k.vel.x, k.vel.y));
    let (go, mut q) = (age.min(1.5) * v, k.p);
    if v > 0.8 {
        let a = k.vel.y.atan2(k.vel.x);
        let d = go.min((cast_ray(g, k.p, a, go + 0.5, |c, _| solid(c)) - 0.5).max(0.0));
        q = v2(k.p.x + a.cos() * d, k.p.y + a.sin() * d);
    }
    let (view, half) = (g.field(g.cell(p.p)), (R::FOV_DEG / 2.0 - 5.0) * PI / 180.0);
    let looked = |c: Vec2| view.has(g.cell(c)) && ang_diff(p.dir, angle_to(p.p, c)).abs() < half && g.under(c) != BUSH;
    if flags.infer {
        // 延ばした先がチームの推測した範囲の外なら、範囲の中の一番近い所にいると考える。同じ近さなら拠点寄り
        let area = w.belief[team_of(p.idx)].area(k.idx);
        if age > 0.3 && !area.has(g.cell(q)) {
            let (from, mut bs) = (q, f64::INFINITY);
            area.each(|i| {
                let c = g.center(i);
                let s = dist(from, c) + dist(c, w.map.center) * 0.1;
                if s < bs {
                    (bs, q) = (s, c);
                }
            });
        }
    } else if age > 0.3 && looked(q) {
        let r = 1.5 + (age * R::SPEED * 0.6).min(6.0);
        let (mut best, mut bs) = (None, f64::INFINITY);
        for y in (q.y - r).floor().max(0.0) as i32..=(q.y + r).min(g.h as f64 - 1.0) as i32 {
            for x in (q.x - r).floor().max(0.0) as i32..=(q.x + r).min(g.w as f64 - 1.0) as i32 {
                let c = v2(f64::from(x) + 0.5, f64::from(y) + 0.5);
                let d = dist(q, c);
                if d > r || solid(g.at(x, y)) || looked(c) {
                    continue;
                }
                let s = d + dist(c, w.map.center) * 0.1; // 同じ近さなら、拠点寄りにいると考える
                if s < bs {
                    (bs, best) = (s, Some(c));
                }
            }
        }
        match best {
            Some(c) => q = c,
            None if flags.radio => q = k.p,
            None => return false,
        }
    }
    (k.guess, k.guess_at) = (Some(q), w.t);
    true
}
