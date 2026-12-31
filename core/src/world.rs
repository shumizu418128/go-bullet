//! 試合の世界。0.05秒ずつ時間を進める。移動先は steer、歩きは walk、攻撃は combat、復帰と採点と決着はここで計算する。

mod combat;
mod steer;
mod walk;

use crate::belief::{self, Belief};
use crate::flags::Flags;
use crate::grid::{Rng, Vec2, dist, round};
use crate::knowledge::Knowledge;
use crate::maps::GameMap;
use crate::nav::Flood;
use crate::rules::{self as R, FLANK, HOLD, PLAYERS, PUSH, RELOAD, RETREAT, team_of};
use crate::senses::{Known, Report, foes, perceive};
use crate::style::Style;
use crate::tactics::{Post, exposed, territory, threats_of};
use std::f64::consts::PI;

/// 行動に付ける移動計画。flank は迂回路の向き(0=北、1=南)。
#[derive(Clone, Copy, Default)]
pub struct Plan {
    pub flank: usize,
    pub retreat: Option<Vec2>,
}
#[derive(Clone, Copy, PartialEq)]
enum Phase {
    Peek,
    Hide,
}

pub struct Player {
    pub idx: usize,
    /// 0=西側から出発、1=東側から出発
    pub side: usize,
    pub p: Vec2,
    pub dir: f64,
    pub hp: i32,
    pub ammo: i32,
    pub gun: usize,
    pub alive: bool,
    /// 復帰する時刻。生きている間と、もう復帰できないときは無限大
    pub respawn_at: f64,
    pub moving: bool,
    pub action: usize,
    /// 出発か復帰の後、最初の判断が反映されたか
    decided: bool,
    pub plan: Plan,
    pub reload: f64,
    cooldown: f64,
    /// 殴ろうとしている敵と、殴れる時刻。swung は最後に殴った時刻
    swing: Option<(usize, f64)>,
    swung: f64,
    pub last_fired: f64,
    goal: Option<Vec2>,
    path: Vec<Vec2>,
    path_i: usize,
    repath_at: f64,
    pub flank_stage: usize,
    spot_at: f64,
    /// 見えている敵(番号ごとに1ビット)、照準の位置、見え始めた時刻
    pub visible: u16,
    pub aim: [Vec2; 5],
    pub seen_since: [Option<f64>; 5],
    pub known: Vec<Known>,
    /// 敵ごとの、最後に聞いた足音と銃声 (方向, 時刻)
    pub steps: [Option<(f64, f64)>; 5],
    pub gunshots: [Option<(f64, f64)>; 5],
    /// 直近2秒に受けたダメージ (時刻, 量)
    pub hurt: Vec<(f64, i32)>,
    post: Option<Post>,
    phase: Phase,
    phase_at: f64,
    phase_end: f64,
    post_at: f64,
    dash_until: f64,
    /// 壁の裏の敵へ回り込むと決めたか。stalk_at に決め直す
    stalk: bool,
    stalk_at: f64,
    wait_from: Option<f64>,
    aim_at: Option<usize>,
    /// 敵ごとの、最後に当てられた時刻と撃った位置
    hit_by: [Option<(f64, Vec2)>; 5],
    stop_from: Option<f64>,
    go_until: f64,
    burst_end: f64,
    back_at: f64,
    pub shot_by: Option<(usize, f64)>,
    pub mind: f64,
    pub mind_at: f64,
    pub missed_at: f64,
    pub inbox: Vec<Report>,
    pub called_at: f64,
    pub called: [f64; 5],
}
impl Player {
    fn new(map: &GameMap, idx: usize, swap: bool, gun: usize) -> Self {
        let side = if (team_of(idx) == 0) != swap { 0 } else { 1 };
        Player {
            idx,
            side,
            p: map.spawns[side][idx % 5],
            dir: if side == 0 { 0.0 } else { PI },
            hp: R::HP,
            ammo: R::GUNS[gun].capacity,
            gun,
            alive: true,
            respawn_at: f64::INFINITY,
            moving: false,
            action: HOLD,
            decided: false,
            plan: Plan::default(),
            reload: 0.0,
            cooldown: 0.0,
            swing: None,
            swung: -9.0,
            last_fired: -9.0,
            goal: None,
            path: vec![],
            path_i: 0,
            repath_at: 0.0,
            flank_stage: 0,
            spot_at: -9.0,
            visible: 0,
            aim: [Vec2::default(); 5],
            seen_since: [None; 5],
            known: vec![],
            steps: [None; 5],
            gunshots: [None; 5],
            hurt: vec![],
            post: None,
            phase: Phase::Hide,
            phase_at: 0.0,
            phase_end: 0.0,
            post_at: -9.0,
            dash_until: 0.0,
            stalk: false,
            stalk_at: 0.0,
            wait_from: None,
            aim_at: None,
            hit_by: [None; 5],
            stop_from: None,
            go_until: 0.0,
            burst_end: -9.0,
            back_at: -9.0,
            shot_by: None,
            mind: R::ATTENTION_MAX,
            mind_at: 0.0,
            missed_at: -9.0,
            inbox: vec![],
            called_at: -9.0,
            called: [-9.0; 5],
        }
    }
    pub fn gun(&self) -> &'static R::Gun {
        &R::GUNS[self.gun]
    }
    pub fn sees(&self, idx: usize) -> bool {
        self.visible >> idx & 1 == 1
    }
    /// 見えている敵の番号。
    pub fn seen(&self) -> impl Iterator<Item = usize> + use<> {
        let v = self.visible;
        (0..PLAYERS).filter(move |i| v >> i & 1 == 1)
    }
    /// 目的地を決める。None なら立ち止まる。
    fn go_to(&mut self, q: Option<Vec2>) {
        match q {
            Some(q) if self.goal.is_none_or(|g| dist(g, q) > 0.1) => {
                self.goal = Some(q);
                self.path.clear();
                self.repath_at = 0.0;
            }
            None => self.goal = None,
            _ => {}
        }
    }
}

/// 進化の採点に使うチームの成績。選手の判断には使わない。
#[derive(Clone, Copy, Default)]
pub struct Stats {
    pub hits: f64,
    pub joint: f64,
    pub cross: f64,
    pub near: f64,
    pub time: f64,
    pub land: f64,
    pub kills: f64,
    /// 拠点の中にいた時間と、拠点から南北へ離れていた距離の合計
    pub held: f64,
    pub wide: f64,
}
#[derive(Clone, Copy)]
pub enum Event {
    /// close: 武器で殴った(melee を切ったときは、至近距離の弾) / head: ヘッドショット
    Kill {
        t: f64,
        killer: usize,
        victim: usize,
        close: bool,
        head: bool,
    },
    Zone {
        t: f64,
        state: i32,
    },
}
#[derive(Clone, Copy, PartialEq)]
pub enum Winner {
    Red,
    Blue,
    Draw,
}
/// 決まり方。拠点の支配、時間切れ、全員の退場(復帰に限りがあるときだけ)。
#[derive(Clone, Copy, PartialEq)]
pub enum How {
    Control,
    Timeout,
    Wipe,
}
#[derive(Clone, Copy)]
pub struct Outcome {
    pub winner: Winner,
    pub how: How,
}
/// 撃った弾 (撃った人, 始点, 終点, 当たった人)
pub type Shot = (usize, Vec2, Vec2, Option<usize>);

pub struct World {
    pub map: &'static GameMap,
    pub t: f64,
    pub duration: f64,
    pub players: Vec<Player>,
    pub control: [f64; 2],
    /// 拠点の状態。-1=無人 0=赤 1=青 2=争奪中
    pub zone: i32,
    pub events: Vec<Event>,
    pub shots: Vec<Shot>,
    pub result: Option<Outcome>,
    pub rng: Rng,
    pub stats: [Stats; 2],
    pub land: [f64; 2],
    pub flags: [Flags; 2],
    pub style: [Style; 2],
    pub flood: Flood,
    /// チームごとの、見えない敵についての推測
    pub belief: [Belief; 2],
    /// 1人が復帰できる回数。None なら何度でも
    pub respawns: Option<u32>,
    /// 勝つのに要る支配時間
    pub goal: f64,
    /// 選手ごとの、これまでに復帰した回数
    returned: [u32; PLAYERS],
}

impl World {
    #[allow(clippy::too_many_arguments)]
    pub fn new(map: &'static GameMap, seed: u32, duration: f64, swap: bool, flags: [Flags; 2], style: [Style; 2], respawns: Option<u32>, guns: [usize; PLAYERS]) -> Self {
        let mut w = World {
            map,
            t: 0.0,
            duration,
            players: (0..PLAYERS).map(|i| Player::new(map, i, swap, guns[i])).collect(),
            control: [0.0; 2],
            zone: -1,
            events: vec![],
            shots: vec![],
            result: None,
            rng: Rng(seed),
            stats: [Stats::default(); 2],
            land: [0.0; 2],
            flags,
            style,
            flood: Flood::default(),
            belief: [Belief::new(map), Belief::new(map)],
            respawns,
            goal: R::control_to_win(respawns),
            returned: [0; PLAYERS],
        };
        perceive(&mut w);
        belief::update(&mut w);
        w
    }

    /// 弾を込めている間の行動。近くに敵がいるときだけ RELOAD(隠れて込める)にする。いなければ今の行動を続け、負けそうなら込めながら進む。
    fn action_while_loading(&self, i: usize) -> usize {
        let (k, now) = (Knowledge::of(self, i), self.players[i].action);
        match now {
            FLANK if k.pressed() => FLANK,
            _ if k.pressed() => PUSH,
            _ if threats_of(&k).is_empty() => now,
            _ => RELOAD,
        }
    }
    /// 選ばれた行動を選手に反映する。判断が来るたびに呼ばれるので、同じ行動なら進行状況を保つ。
    pub fn apply(&mut self, i: usize, picked: usize, plan: Plan) {
        let walkload = self.flags[team_of(i)].walkload;
        let p = &self.players[i];
        if !p.alive || (p.reload > 0.0 && !walkload) || self.result.is_some() {
            return;
        }
        let action = if picked == RELOAD && walkload { self.action_while_loading(i) } else { picked };
        let (map, p) = (self.map, &mut self.players[i]);
        p.decided = true;
        if picked == RELOAD && p.reload <= 0.0 {
            if p.ammo >= p.gun().capacity {
                return;
            }
            p.reload = R::RELOAD_SEC;
        }
        let changed = p.action != action || (action == FLANK && p.plan.flank != plan.flank);
        let moved = action == RETREAT && plan.retreat.is_some_and(|r| p.goal.is_none_or(|g| dist(g, r) > 0.1));
        (p.action, p.plan) = (action, plan);
        if changed || moved {
            p.goal = None;
            p.path.clear();
            p.path_i = 0;
            p.spot_at = -9.0;
            p.post = None;
            p.post_at = -9.0;
        }
        if changed {
            let (r, dx) = (&map.flank[p.side][plan.flank], (p.p.x - map.center.x).abs());
            let past = dx < 11.0 * map.scale || ((p.p.y - r.a.y).abs() < 2.0 && dx < (r.a.x - map.center.x).abs());
            p.flank_stage = if dist(p.p, r.end) < 4.0 { 2 } else { usize::from(past) };
        }
    }

    pub fn step(&mut self) {
        if self.result.is_some() {
            return;
        }
        self.t = round((self.t + R::DT) * 1000.0) / 1000.0;
        self.shots.clear();
        for i in 0..PLAYERS {
            if !self.players[i].alive && self.t >= self.players[i].respawn_at {
                respawn(self, i);
            }
        }
        for i in 0..PLAYERS {
            let p = &mut self.players[i];
            if !p.alive {
                continue;
            }
            if p.reload > 0.0 {
                p.reload -= R::DT;
                if p.reload <= 0.0 {
                    p.reload = 0.0;
                    p.ammo = p.gun().capacity;
                }
            }
            p.cooldown = (p.cooldown - R::DT).max(0.0);
            walk::walk(self, i);
        }
        walk::separate(self);
        perceive(self);
        belief::update(self);
        combat::attack(self);
        score(self);
        zone_and_end(self);
    }
}

/// 自陣で復帰させる。体力も弾も満タンに戻るが、倒れる前の記憶は残らない。
/// 出た瞬間に撃たれないよう、敵の射線が一番少ない地点を選ぶ。
fn respawn(w: &mut World, i: usize) {
    let (g, side, team) = (&w.map.grid, w.players[i].side, team_of(i));
    let own = w.map.spawns[side][i % 5];
    let cost = |s: Vec2| {
        let alive = |r: std::ops::Range<usize>| w.players[r].iter().filter(|p| p.alive);
        alive(foes(i)).filter(|e| exposed(g, e.p, s)).count() as f64 * 10.0 + if alive(team * 5..team * 5 + 5).any(|a| dist(a.p, s) < 1.0) { 5.0 } else { 0.0 } + dist(s, own) * 0.01
    };
    let spot = w.map.spawns[side].into_iter().reduce(|a, b| if cost(b) < cost(a) { b } else { a }).unwrap();
    w.returned[i] += 1;
    w.players[i] = Player { p: spot, mind_at: w.t, ..Player::new(w.map, i, (team == 0) != (side == 0), w.players[i].gun) };
}

/// 連携と陣地の採点。0.5秒ごとに測る。
fn score(w: &mut World) {
    if round(w.t / R::DT) as i64 % 10 != 0 {
        return;
    }
    let of = |t: usize| w.players[t * 5..t * 5 + 5].iter().filter(|p| p.alive).map(|p| p.p).collect::<Vec<_>>();
    let teams = [of(0), of(1)];
    let map = w.map;
    w.land = territory(w.map, &teams[0], &teams[1]);
    for (n, ps) in teams.iter().enumerate() {
        let s = &mut w.stats[n];
        s.land += w.land[n] - w.land[1 - n];
        s.time += ps.len() as f64;
        s.held += ps.iter().filter(|p| map.on_point(**p)).count() as f64;
        s.wide += ps.iter().map(|p| (p.y - map.center.y).abs()).sum::<f64>();
        s.near += ps.iter().enumerate().filter(|(a, p)| ps.iter().enumerate().any(|(b, q)| *a != b && dist(*q, **p) < 10.0)).count() as f64;
    }
}

/// 拠点の支配を進め、決着がついたかを調べる。
fn zone_and_end(w: &mut World) {
    let on = |t: usize| w.players[t * 5..t * 5 + 5].iter().any(|p| p.alive && w.map.on_point(p.p));
    let z = match (on(0), on(1)) {
        (true, true) => 2,
        (true, false) => 0,
        (false, true) => 1,
        _ => -1,
    };
    if z != w.zone {
        w.zone = z;
        w.events.push(Event::Zone { t: w.t, state: z });
    }
    if z == 0 || z == 1 {
        let c = &mut w.control[z as usize];
        *c = round((*c + R::DT) * 1000.0) / 1000.0;
    }
    let [red, blue] = w.control;
    let ahead = if red == blue {
        Winner::Draw
    } else if red > blue {
        Winner::Red
    } else {
        Winner::Blue
    };
    let control = red.max(blue) >= w.goal;
    let out = |t: usize| w.players[t * 5..t * 5 + 5].iter().all(|p| !p.alive && p.respawn_at.is_infinite());
    w.result = match (out(0), out(1)) {
        _ if control => Some(Outcome { winner: ahead, how: How::Control }),
        (true, true) => Some(Outcome { winner: Winner::Draw, how: How::Wipe }),
        (true, false) => Some(Outcome { winner: Winner::Blue, how: How::Wipe }),
        (false, true) => Some(Outcome { winner: Winner::Red, how: How::Wipe }),
        _ if w.t >= w.duration => Some(Outcome { winner: ahead, how: How::Timeout }),
        _ => None,
    };
}
