//! 1ラウンドの進行役。時間を進め、各選手に判断させ、記録と採点をする。

use crate::flags::Flags;
use crate::grid::Rng;
use crate::knowledge::{Knowledge, Observation};
use crate::maps::GameMap;
use crate::options;
use crate::policy::{Brain, Choice};
use crate::record::Record;
use crate::rules::{self as R, ACTIONS, PLAYERS, team_of};
use crate::world::{Outcome, Plan, Winner, World};

/// 判断の間隔と、判断してから動き出すまでの反応時間(秒)。毎秒5回、0.2秒遅れ。
const EVERY: f64 = 1.0 / 5.0;
const DELAY: f64 = 0.2;

pub struct Spec {
    pub map: &'static GameMap,
    pub seed: u32,
    pub swap: bool,
    pub duration: f64,
    pub flags: [Flags; 2],
    pub respawns: Option<u32>,
    /// 10人の銃
    pub guns: [usize; PLAYERS],
}
struct Pending {
    at: f64,
    who: usize,
    choice: Choice,
    plan: Plan,
    bold: f64,
}
/// 1チームの成績。目的は [勝つ力, 連携, 陣取り]。acts は選手ごとの、各行動に使った時間(0.2秒刻みの回数)。
pub struct Score {
    pub win: f64,
    pub obj: [f64; 3],
    pub acts: [[u32; ACTIONS]; 5],
    /// 戦い方 [南北への広がり(0〜1), 拠点の中にいた時間の割合]。片方を伸ばすともう片方が下がるので、進化でチームの違いが出る
    pub style: [f64; 2],
}
pub struct Game<'a> {
    pub world: World,
    pub record: Option<Record>,
    brains: [&'a Brain; 2],
    /// 試合の途中で赤の頭脳を切り替える (時刻, 新しい頭脳)。時刻の順に並べる。指示を出した時刻までは、切り替えない試合と完全に同じになる
    turns: &'a [(f64, Brain)],
    rng: Rng,
    next_at: [f64; PLAYERS],
    waiting: Vec<Pending>,
    ticks: u32,
    pub acts: [[u32; ACTIONS]; PLAYERS],
}

impl<'a> Game<'a> {
    /// record が false なら記録を残さない。大量の試合を回すとき用。
    pub fn new(brains: [&'a Brain; 2], s: &Spec, record: bool) -> Self {
        let world = World::new(s.map, s.seed, s.duration, s.swap, s.flags, brains.map(Brain::style), s.respawns, s.guns);
        let record = record.then(|| Record::new(&world));
        // 10人の判断の時刻をずらす
        let next_at = std::array::from_fn(|i| (i % 5 * 2 + team_of(i)) as f64 * 0.02);
        Game { world, record, brains, turns: &[], rng: Rng(s.seed ^ 0x5eed), next_at, waiting: vec![], ticks: 0, acts: [[0; ACTIONS]; PLAYERS] }
    }

    /// 途中で切り替える赤の頭脳を渡す。
    pub fn with_turns(mut self, turns: &'a [(f64, Brain)]) -> Self {
        self.turns = turns;
        self
    }

    fn tick(&mut self) {
        let t = self.world.t;
        while let Some(((at, brain), rest)) = self.turns.split_first() {
            if *at > t + 1e-9 {
                break;
            }
            (self.brains[0], self.world.style[0], self.turns) = (brain, brain.style(), rest);
        }
        for d in self.waiting.extract_if(.., |d| d.at <= t) {
            self.world.apply(d.who, d.choice.action, d.plan);
            if let Some(r) = &mut self.record {
                r.review(t, d.who, d.bold, &d.choice);
            }
        }
        for j in 0..PLAYERS {
            self.decide((j + self.ticks as usize) % PLAYERS);
        }
        self.world.step();
        if self.ticks.is_multiple_of(4) {
            for p in self.world.players.iter().filter(|p| p.alive) {
                self.acts[p.idx][p.action] += 1;
            }
        }
        self.ticks += 1;
        if let Some(r) = &mut self.record {
            r.capture(&self.world, self.ticks.is_multiple_of(R::FRAME_EVERY) || self.world.result.is_some());
        }
    }
    fn decide(&mut self, i: usize) {
        let (w, p) = (&mut self.world, i);
        let me = &w.players[p];
        if !me.alive || (me.reload > 0.0 && !w.flags[team_of(i)].walkload) || w.t < self.next_at[i] || self.waiting.iter().any(|d| d.who == i) {
            return;
        }
        self.next_at[i] = w.t + EVERY;
        let k = Knowledge::of(w, i);
        if k.hiding() {
            return;
        }
        let (options, plan) = options::build(w.map, &mut w.flood, &k);
        let o = Observation::of(&k, w.map);
        let choice = self.brains[team_of(i)].choose(&o, &options, &options::lean(&k), &mut self.rng);
        self.waiting.push(Pending { at: w.t + DELAY, who: i, choice, plan, bold: o.defeat - o.death });
    }

    /// 決着まで進める。
    pub fn play(&mut self) -> Outcome {
        loop {
            self.tick();
            if let Some(r) = self.world.result {
                return r;
            }
        }
    }
    pub fn score(&self, team: usize) -> Score {
        let (w, s, foe) = (&self.world, &self.world.stats[team], &self.world.stats[1 - team]);
        let win = match w.result.map(|r| r.winner) {
            Some(Winner::Red) => 1.0 - team as f64,
            Some(Winner::Blue) => team as f64,
            _ => 0.5,
        };
        // 連携: 味方と一緒に当てた弾の割合(別の角度から挟んだ弾は2倍に数える)と、味方の近くにいた時間の割合
        let coop = 0.5 * if s.hits > 0.0 { (s.joint + s.cross) / 2.0 / s.hits } else { 0.0 } + 0.5 * if s.time > 0.0 { s.near / s.time } else { 0.0 };
        // 陣取り: 押さえた場所の差(試合の平均)と、拠点の支配時間の差
        let (land, point) = (s.land / (w.t / 0.5).max(1.0), (w.control[team] - w.control[1 - team]) / w.goal);
        // 勝敗だけでは差がつきにくいので、撃破の割合(倒した数 ÷ 両チームの撃破数)を3割混ぜる
        let all = s.kills + foe.kills;
        Score {
            win,
            obj: [0.7 * win + 0.3 * if all > 0.0 { s.kills / all } else { 0.5 }, coop, 0.5 + (land + 0.5 * point).clamp(-1.0, 1.0) / 2.0],
            acts: std::array::from_fn(|i| self.acts[team * 5 + i]),
            style: [s.wide / s.time.max(1.0) / w.map.center.y, s.held / s.time.max(1.0)],
        }
    }
}
