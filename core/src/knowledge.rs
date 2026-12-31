//! 選手1人が知っていること。候補の作成、移動先の決定、頭脳への入力は、
//! World(全体の真実)ではなく必ずこの型だけを受け取る。

use crate::belief::Belief;
use crate::flags::Flags;
use crate::grid::{Few, Vec2, angle_to, dist, r1, r2, round, sector};
use crate::maps::GameMap;
use crate::rules::{self as R, PLAYERS, RELOAD, team_of};
use crate::style::Style;
use crate::tactics::{Threat, exposed, safe_from, territory, threats_of};
use crate::world::{Plan, World};

/// 知っている敵。age は最後に確かめてからの秒数。
#[derive(Clone, Copy, Default)]
pub struct Ally {
    pub p: Vec2,
    pub on_point: bool,
    pub eta: f64,
    pub reloading: bool,
    /// 止まっていて撃てる状態か
    pub covering: bool,
    pub action: usize,
    pub gun: usize,
}
#[derive(Clone, Copy, Default)]
pub struct Sound {
    pub gunshot: bool,
    /// 向きを基準にした8方向の番号
    pub sector: i32,
    t: f64,
}
/// 倒される危険と、試合に負ける危険の天秤。どちらも0〜1で、本人が知っていることだけから見積もる。
/// bold(負ける危険 − 倒される危険)が正なら、撃たれるのを覚悟で前へ出る方が得と考える。
#[derive(Clone, Copy, Default)]
pub struct Risk {
    pub death: f64,
    pub defeat: f64,
    pub bold: f64,
    pub all_in: bool,
}
/// 拠点を取られて負けが迫ったときや、拠点が空いているときに、撃たずに走り込む人数
const RUNNERS: usize = 2;
/// 空いた拠点へ走り込む条件。倒される危険がこれ未満で、敵にこの秒数を超えて先を越されない
const SEIZE_DEATH: f64 = 0.8;
const SEIZE_LATE: f64 = 0.5;
/// 拠点に残る条件。倒される危険が style.guard 未満なら残る。懸かっているものが大きいほど、ここまで上乗せする
const GUARD_STAKE: f64 = 0.3;
/// 遠距離の銃の選手が援護に回るのに要る、拠点に入る味方の人数
const TAKERS: usize = 2;
/// 居場所が絞れているとみなす、範囲の広さ(マス)と、少人数とみなす敵の数
const NARROW: u32 = 60;
const FEW: usize = 3;
/// 外へ広がる条件。敵の居場所の範囲が、床のこの割合より狭く、把握している敵がこの距離より遠い
const SPREAD_SHARE: f64 = 0.6;
const SPREAD_GAP: f64 = 8.0;
/// 残り時間から決める構え。時間切れは支配時間の長い方が勝つので、負けている側は急ぎ、勝っている側は時間を稼ぐ。
#[derive(Clone, Copy, PartialEq)]
pub enum Tempo {
    Normal,
    /// もう待てない。今すぐ拠点を取り返さないと間に合わない
    Rush,
    /// このまま終われば勝ち。深追いせず、支配させないことだけを考える
    Stall,
}
/// 急ぎ始める余裕(秒)。移動と逆転に要る秒数に、敵を追い出す分として CLEAR を足して、残り時間と比べる
const RUSH_SLACK: f64 = 9.0;
const CLEAR: f64 = 3.0;
/// 余裕がこれを切ったら最後の勝負。ふだんは2人だけの走り込みを、全員で行う
const LAST_SLACK: f64 = 5.0;
/// 勝っている側が時間稼ぎに切り替える残り時間(秒)
const STALL_LEFT: f64 = 15.0;
pub struct Knowledge {
    pub idx: usize,
    pub team: usize,
    /// 0=西側から出発、1=東側から出発
    pub side: usize,
    pub p: Vec2,
    pub dir: f64,
    pub hp: i32,
    pub hurt: i32,
    /// 残弾。満タンを30に直した数。歩きながら込めている間は、敵がいれば0(撃てない)、いなければ30(着く頃には撃てる)とみなす
    pub ammo: i32,
    /// 歩きながら弾を込めている最中か
    pub loading: bool,
    pub gun: usize,
    pub action: usize,
    pub plan: Plan,
    pub flank_stage: usize,
    pub on_point: bool,
    /// 敵だけが拠点を押さえていて、支配時間が進んでいる(得点表示で全員が分かる)
    pub enemy_holds: bool,
    pub flags: Flags,
    pub style: Style,
    pub seconds_left: f64,
    pub control: [f64; 2],
    /// 勝つのに要る支配時間
    pub goal: f64,
    pub visible: Few<Threat, 5>,
    pub remembered: Few<Threat, 5>,
    pub sounds: Few<Sound, 10>,
    pub allies: Few<Ally, 4>,
    pub risk: Risk,
    /// 拠点が空いていて、自分が敵より先に着けそうか
    pub opening: bool,
    /// 自分が出ると拠点に味方がいなくなるので、中に残ると決めたか
    pub guard: bool,
    pub tempo: Tempo,
    /// 遠距離の銃なので、拠点は味方に任せ、離れた所から援護するか
    pub support: bool,
    /// 拠点は味方に任せ、外へ広がって場所を押さえるか
    pub spread: bool,
    /// どの敵からも見えない場所にいると推測できるか
    pub hidden: bool,
}

impl Knowledge {
    pub fn of(w: &World, i: usize) -> Self {
        let (p, map) = (&w.players[i], w.map);
        let mut k = Knowledge {
            idx: i,
            team: team_of(i),
            side: p.side,
            p: p.p,
            dir: p.dir,
            hp: p.hp,
            hurt: p.hurt.iter().map(|h| h.1).sum(),
            ammo: (p.ammo * R::CAPACITY + p.gun().capacity - 1) / p.gun().capacity,
            loading: w.flags[team_of(i)].walkload && p.reload > 0.0,
            gun: p.gun,
            action: p.action,
            plan: p.plan,
            flank_stage: p.flank_stage,
            on_point: map.on_point(p.p),
            enemy_holds: w.zone == 1 - team_of(i) as i32,
            flags: w.flags[team_of(i)],
            style: w.style[team_of(i)],
            seconds_left: (w.duration - w.t).max(0.0),
            control: w.control,
            goal: w.goal,
            visible: Few::default(),
            remembered: Few::default(),
            sounds: Few::default(),
            allies: Few::default(),
            risk: Risk::default(),
            opening: false,
            guard: false,
            tempo: Tempo::Normal,
            support: false,
            spread: false,
            hidden: false,
        };
        let b = &w.belief[k.team];
        let gun_of = |idx: usize| b.guns[idx % 5].filter(|_| k.flags.infer);
        // 古い記憶は、今の居場所の範囲が絞れている間だけ、位置として使う
        let fresh = |idx: usize, age: f64| age <= R::MEMORY_SEC || (k.flags.infer && b.area(idx).count() <= NARROW);
        k.hidden = k.flags.infer && b.safe(map, p.p);
        for idx in p.seen() {
            k.visible.push(Threat { idx, p: w.players[idx].p, age: 0.0, gun: gun_of(idx) });
        }
        for q in p.known.iter().filter(|q| !p.sees(q.idx) && fresh(q.idx, w.t - q.t)) {
            k.remembered.push(Threat { idx: q.idx, p: q.guess.unwrap_or(q.p), age: w.t - q.t, gun: gun_of(q.idx) });
        }
        if k.loading {
            k.ammo = if threats_of(&k).is_empty() { R::CAPACITY } else { 0 };
        }
        // 同じ方向の同じ種類の音は、新しい1つにまとめる
        for (gunshot, heard) in [(false, &p.steps), (true, &p.gunshots)] {
            for (ang, t) in heard.iter().flatten() {
                let s = Sound { gunshot, sector: sector(p.dir, *ang), t: *t };
                match k.sounds.iter_mut().find(|q| q.gunshot == gunshot && q.sector == s.sector) {
                    Some(q) => q.t = q.t.max(s.t),
                    None => k.sounds.push(s),
                }
            }
        }
        k.sounds.sort_by(|a, b| b.gunshot.cmp(&a.gunshot).then(b.t.total_cmp(&a.t)).then(a.sector.cmp(&b.sector)));
        let first = team_of(i) * 5;
        for a in w.players[first..first + 5].iter().filter(|a| a.alive && a.idx != i) {
            let reloading = a.reload > 0.0;
            k.allies.push(Ally { p: a.p, on_point: map.on_point(a.p), eta: map.eta(a.p), reloading, covering: !reloading && !a.moving && a.ammo > 0, action: a.action, gun: a.gun });
        }
        if k.flags.clock {
            k.tempo = k.read_clock(map);
        }
        if k.flags.weigh {
            k.risk = k.estimate(map);
        }
        k.opening = k.flags.seize && w.zone == -1 && k.can_seize(map);
        k.guard = k.flags.guard && k.should_stay(map, w.duration);
        k.support = k.flags.gunwise && k.can_support(map);
        k.spread = k.flags.area && k.can_spread(map, b);
        k
    }

    /// 空いている拠点へ、敵より先に着けそうか。誰も居ないことは得点表示で分かり、敵の位置は本人が知っている分だけで見積もる。
    fn can_seize(&self, map: &GameMap) -> bool {
        let eta = map.eta(self.p);
        !self.on_point
            && eta < self.style.seize
            && self.risk.death < SEIZE_DEATH
            && threats_of(self).iter().all(|t| map.eta(t.p) + SEIZE_LATE > eta)
            && self.allies.iter().filter(|a| a.eta < eta).count() < RUNNERS
    }

    /// 離れて援護に回ってよいか。拠点に入る味方が2人以上いて、急ぐ場面でもないときだけ。
    /// 拠点に味方がいるか、中の敵を狙えることも条件にする。これがないと、外から見ているだけで拠点を取られ、勝率が最大で17%下がる。
    /// 遠距離の銃ばかりのチームでも誰かが拠点を取るよう、同じ銃どうしなら拠点に近い人が入る。
    fn can_support(&self, map: &GameMap) -> bool {
        let far_only = |gun: usize| R::GUNS[gun].good.0 > 0.0;
        let eta = map.eta(self.p);
        let takers = self.allies.iter().filter(|a| !far_only(a.gun) || a.eta < eta).count();
        let useful = self.allies.iter().any(|a| a.on_point) || self.visible.iter().any(|e| map.on_point(e.p));
        let rushed = self.guard || self.opening || self.risk.all_in || self.tempo == Tempo::Rush;
        far_only(self.gun) && takers >= TAKERS && useful && !rushed
    }
    /// 外へ広がってよいか。拠点を味方が押さえていて、残りの敵が少なく、居場所の見当がつき、自分が撃ち合いの最中でもないときだけ。
    /// 敵が多いときや撃ち合いの最中に散ると、各個に倒されて勝率が下がる。近距離の銃は、外で構えても力を出せないので広がらない。
    fn can_spread(&self, map: &GameMap, b: &Belief) -> bool {
        let known = (1..=FEW).contains(&b.left) && b.share < SPREAD_SHARE;
        let held = !self.enemy_holds && self.allies.iter().any(|a| a.on_point);
        let calm = || self.hurt == 0 && threats_of(self).iter().all(|e| dist(e.p, self.p) > SPREAD_GAP && !exposed(&map.grid, e.p, self.p));
        let rushed = self.guard || self.opening || self.support || self.risk.all_in || self.tempo == Tempo::Rush;
        known && held && !rushed && !self.close_only() && calm()
    }
    /// 近づかないと力を出せない銃か。
    pub fn close_only(&self) -> bool {
        self.flags.gunwise && R::GUNS[self.gun].close_only()
    }
    /// 撃つ価値のある距離。gun の届く距離(limit)のうち、性能を生かせる所まで。
    pub fn within(&self, limit: f64) -> f64 {
        if self.flags.gunwise { limit.min(R::GUNS[self.gun].good.1) } else { limit }
    }

    /// 残り時間と支配時間の差(どちらも得点表示で分かる)から、急ぐか、時間を稼ぐかを決める。
    fn read_clock(&self, map: &GameMap) -> Tempo {
        let lead = self.control[self.team] - self.theirs();
        if lead <= 0.0 && self.slack(map) < RUSH_SLACK {
            Tempo::Rush
        } else if lead > 0.0 && self.seconds_left < STALL_LEFT {
            Tempo::Stall
        } else {
            Tempo::Normal
        }
    }
    /// 今すぐ向かったとして、逆転までにあと何秒余るか。
    fn slack(&self, map: &GameMap) -> f64 {
        self.seconds_left - map.eta(self.p) - (self.theirs() - self.control[self.team]) - CLEAR
    }
    /// 勝っている側から見て、相手が残り時間をすべて使っても追いつけないか。
    pub fn safe_lead(&self) -> bool {
        self.control[self.team] - self.theirs() > self.seconds_left
    }

    /// 拠点に残るべきか。考えるのは、味方のうちで奥にいる style.stay 人だけ。ほかの選手は、外へ出て援護してもよい。
    /// 残っても倒されるだけなら出る。どちらかの支配が進んでいるほど、残り時間が少ないほど、危なくても残る。
    fn should_stay(&self, map: &GameMap, duration: f64) -> bool {
        let depth = dist(self.p, map.center);
        let deeper = self.allies.iter().filter(|a| a.on_point && dist(a.p, map.center) < depth).count();
        let keeper = self.on_point && (deeper as f64) < self.style.stay;
        let stake = (self.control[0].max(self.control[1]) / self.goal).max(1.0 - self.seconds_left / duration).clamp(0.0, 1.0);
        let bar = match self.tempo {
            Tempo::Normal => self.style.guard + GUARD_STAKE * stake,
            _ if self.tempo == Tempo::Stall && self.safe_lead() => self.style.guard, // もう勝ちは動かないので、無理はしない
            _ => 1.0,
        };
        keeper && self.risk.death < bar
    }

    /// q へ行ってよいか。拠点に残ると決めた選手は、装填も撃ち合いも拠点の中(縁から edge 以上内側)で行う。
    pub fn may_go(&self, map: &GameMap, q: Vec2, edge: f64) -> bool {
        !self.guard || dist(q, map.center) <= map.radius - edge
    }

    pub fn theirs(&self) -> f64 {
        self.control[1 - self.team]
    }

    fn estimate(&self, map: &GameMap) -> Risk {
        let c01 = |x: f64| x.clamp(0.0, 1.0);
        let (mine, theirs) = (self.control[self.team], self.theirs());
        let eta = map.eta(self.p);
        // 負ける危険: 今すぐ向かったとして、間に合うまでの余裕が21秒なら0、1秒以下なら1
        let press = |slack: f64| c01(1.0 - (slack - 1.0) / 20.0);
        // 支配が止まっていても、残りが少なければ油断しない
        let mut defeat = if self.enemy_holds { press(self.goal - theirs - eta) } else { 0.4 * (theirs / self.goal) };
        if mine < theirs {
            defeat = defeat.max(press(self.seconds_left - eta - (theirs - mine))); // 時間切れで負ける
        }
        match self.tempo {
            Tempo::Rush => defeat = 1.0,
            // 支配されたら、追い抜かれる前に止めに行く。間に合うぎりぎりまでは引きつける
            Tempo::Stall if self.enemy_holds && !self.safe_lead() => defeat = defeat.max(c01(1.0 - (mine - theirs - eta - 1.0) / 6.0)),
            Tempo::Stall if self.safe_lead() => defeat = 0.0,
            _ => {}
        }
        // 倒される危険: 自分か拠点に射線を持つ敵の数を、援護できる味方の数と自分の体力で割り引く。殴られると即死なので、近い敵は重く見る
        let g = &map.grid;
        let power = 0.15
            + threats_of(self).iter().fold(0.0, |s, t| {
                s + if exposed(g, t.p, self.p) || exposed(&map.bare, t.p, map.center) { 1.0 } else { 0.5 } * menace(t.gun, dist(self.p, t.p))
                    + if dist(self.p, t.p) < R::POINT_BLANK + 1.5 { 1.0 } else { 0.0 }
            });
        let support = self.allies.iter().filter(|a| !a.reloading && dist(a.p, self.p) < 12.0).count() as f64;
        let ratio = power / ((1.0 + 0.7 * support) * (f64::from(self.hp) / f64::from(R::HP)).max(0.1) * if self.ammo < 8 { 0.7 } else { 1.0 });
        let death = ratio / (ratio + 1.2);
        let bold = defeat - death + self.style.daring;
        // 走り込むのは拠点に近い人だけ。後ろの人は、押さえている敵を撃って援護してもよい
        let last_chance = self.tempo == Tempo::Rush && self.slack(map) < LAST_SLACK;
        let first = last_chance || !self.contesting() || self.allies.iter().filter(|a| a.eta < map.eta(self.p)).count() < RUNNERS;
        Risk { death, defeat, bold, all_in: bold > 0.0 && defeat > 0.85 && !self.on_point && first }
    }

    /// 拠点を敵だけに押さえられていて、自分は外にいる。「撃つ・進む・隠れる」の3択で動く場面。
    pub fn contesting(&self) -> bool {
        self.flags.contest && self.enemy_holds && !self.on_point
    }

    /// 弾を込めるために隠れている場合ではないか。
    pub fn pressed(&self) -> bool {
        self.risk.bold > 0.0 || self.tempo == Tempo::Rush
    }
    /// 敵から隠れて弾を込めている最中か。込め終わるまで、ほかの行動は考えない。
    pub fn hiding(&self) -> bool {
        self.loading && self.action == RELOAD && !self.pressed() && !threats_of(self).is_empty()
    }

    /// 危険を承知で動くべき場面。敵の勝利か時間切れが近い。
    pub fn urgent(&self) -> bool {
        if self.flags.weigh { self.risk.bold > 0.0 } else { self.theirs() > self.goal - 7.0 || self.seconds_left < 15.0 }
    }
}

/// 相手の銃と距離から見た、撃ち合いの怖さ。銃が分からなければ1。
fn menace(gun: Option<usize>, d: f64) -> f64 {
    let Some(gun) = gun.map(|n| &R::GUNS[n]) else { return 1.0 };
    if d > gun.reach {
        0.2
    } else if d > gun.good.1 || d < gun.good.0 {
        0.7
    } else if gun.close_only() || gun.good.0 > 0.0 {
        1.25
    } else {
        1.0
    }
}

/// 頭脳への入力。人が口で伝えられる程度の細かさに丸めてある。
pub struct Observation {
    pub idx: usize,
    pub hp: i32,
    pub hurt: i32,
    pub ammo: i32,
    pub action: usize,
    pub on_point: bool,
    pub seconds_left: f64,
    pub mine: f64,
    pub theirs: f64,
    /// 勝つのに要る支配時間
    pub goal: f64,
    /// 見えている敵の数と、一番近い敵までの距離
    pub seen: usize,
    pub closest: Option<f64>,
    pub remembered: usize,
    /// 横や背後の音、足音
    pub side_sound: bool,
    pub footsteps: bool,
    pub allies: usize,
    pub allies_near: usize,
    pub allies_on_point: usize,
    pub ally_eta: Option<f64>,
    pub ally_reloading: bool,
    pub in_cover: bool,
    /// 押さえている陣地の割合 [自分たち, 相手]
    pub land: [f64; 2],
    pub death: f64,
    pub defeat: f64,
}
impl Observation {
    pub fn of(k: &Knowledge, map: &GameMap) -> Self {
        let threats = threats_of(k);
        let (mut ours, mut foes) = (Few::<Vec2, PLAYERS>::default(), Few::<Vec2, PLAYERS>::default());
        ours.push(k.p);
        k.allies.iter().for_each(|a| ours.push(a.p));
        k.visible.iter().chain(k.remembered.iter()).for_each(|e| foes.push(e.p));
        let away = |q: Vec2| round(dist(k.p, q));
        Observation {
            idx: k.idx,
            hp: k.hp,
            hurt: k.hurt,
            ammo: k.ammo,
            action: k.action,
            on_point: k.on_point,
            seconds_left: round(k.seconds_left),
            mine: r1(k.control[k.team]),
            theirs: r1(k.theirs()),
            goal: k.goal,
            seen: k.visible.len(),
            closest: k.visible.iter().map(|e| away(e.p)).reduce(f64::min),
            remembered: k.remembered.len(),
            side_sound: k.sounds.iter().any(|s| (2..=6).contains(&s.sector)),
            footsteps: k.sounds.iter().any(|s| !s.gunshot),
            allies: k.allies.len(),
            allies_near: k.allies.iter().filter(|a| away(a.p) <= 8.0).count(),
            allies_on_point: k.allies.iter().filter(|a| a.on_point).count(),
            ally_eta: k.allies.iter().filter(|a| !a.on_point).map(|a| a.eta).reduce(f64::min).map(r1),
            ally_reloading: k.allies.iter().any(|a| a.reloading),
            in_cover: !threats.is_empty() && safe_from(&map.grid, k.p, &threats),
            land: territory(map, &ours, &foes).map(r2),
            death: r2(k.risk.death),
            defeat: r2(k.risk.defeat),
        }
    }
}

/// 敵がいる方向(見張りの向き)。覚えている敵のうち、一番新しく、近いもの。
pub fn latest(k: &Knowledge, from: Vec2) -> Option<f64> {
    k.remembered.iter().min_by(|a, b| a.age.total_cmp(&b.age).then(dist(a.p, from).total_cmp(&dist(b.p, from)))).map(|t| angle_to(from, t.p))
}
