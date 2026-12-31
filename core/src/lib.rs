//! GO BULLET の試合の計算。ブラウザの中で WebAssembly として動く。
//!
//! 入口は `go_bullet_call` の1つだけ。JSON の要求を受け取り、JSON で答える。
//! 要求は {"op":"info"}、{"op":"play","job":…,"turns":…}、{"op":"scores","jobs":…} の3種類。

pub mod belief;
mod defs;
pub mod flags;
pub mod game;
pub mod grid;
pub mod knowledge;
pub mod maps;
pub mod nav;
pub mod options;
pub mod policy;
pub mod record;
pub mod rules;
pub mod senses;
pub mod style;
pub mod tactics;
pub mod world;

use flags::{Flags, SKILLS};
use game::{Game, Spec};
use maps::MAPS;
use policy::{Brain, GENES};
use serde::Deserialize;
use serde_json::{Value, json};
use world::{Event, How, Outcome, Winner};

/// 試合の条件 (赤の遺伝子, 青の遺伝子, マップ, シード, 左右を入れ替えるか, 制限時間, 切る仕組み, 1人が復帰できる回数, 10人の銃)。
/// 遺伝子が null なら仮AI。切る仕組みは [赤, 青] それぞれ、flags.rs の名前を並べる。
type Job = (Option<Vec<f64>>, Option<Vec<f64>>, String, u32, bool, f64, [Vec<String>; 2], Option<u32>, [usize; 10]);

/// Job の遺伝子を、teams の番号に替えたもの
type Match = (usize, usize, String, u32, bool, f64, [Vec<String>; 2], Option<u32>, [usize; 10]);

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "lowercase")]
enum Ask {
    /// マップや戦法など、変わらない決まりごと
    Info,
    /// 1試合を最後まで計算し、観戦用の記録を返す。turns は、途中で切り替える赤の遺伝子 (時刻, 遺伝子) を時刻の順に並べたもの
    Play {
        job: Job,
        #[serde(default)]
        turns: Vec<(f64, Vec<f64>)>,
    },
    /// たくさんの試合を計算し、成績だけを返す。遺伝子は長いので teams に1度だけ書き、jobs では番号で指す
    Scores { teams: Vec<Option<Vec<f64>>>, jobs: Vec<Match> },
}

fn setup(j: Job) -> Result<([Brain; 2], Spec), String> {
    let (red, blue, map, seed, swap, duration, off, respawns, guns) = j;
    let brain = |g: Option<Vec<f64>>| match g {
        None => Ok(Brain::Bot),
        Some(g) if g.len() == GENES => Ok(Brain::Genes(g)),
        Some(g) => Err(format!("遺伝子の長さが違います: {} (正しくは {GENES})", g.len())),
    };
    let map = MAPS.iter().find(|m| m.def.id == map).ok_or_else(|| format!("マップがありません: {map}"))?;
    if guns.iter().any(|&n| n >= rules::GUNS.len()) {
        return Err("銃の番号が不正です".into());
    }
    let flag = |off: &[String]| Flags::without(off).map_err(|name| format!("仕組みの名前が違います: {name}"));
    let flags = [flag(&off[0])?, flag(&off[1])?];
    Ok(([brain(red)?, brain(blue)?], Spec { map, seed, swap, duration, flags, respawns, guns }))
}
/// 勝者(red / blue / draw)と、決まり方(control / timeout / wipe)
fn result(r: Outcome) -> (&'static str, &'static str) {
    let winner = match r.winner {
        Winner::Red => "red",
        Winner::Blue => "blue",
        Winner::Draw => "draw",
    };
    let how = match r.how {
        How::Control => "control",
        How::Timeout => "timeout",
        How::Wipe => "wipe",
    };
    (winner, how)
}
/// [赤, 青] の成績 (勝ち, [勝つ力, 連携, 陣取り], 選手ごとの行動の回数, [広がり, 拠点固め])
fn scores(g: &Game) -> Value {
    json!([0, 1].map(|t| {
        let s = g.score(t);
        (s.win, s.obj, s.acts, s.style)
    }))
}

fn info() -> Value {
    let maps: Vec<_> = MAPS
        .iter()
        .map(|m| {
            json!({
                "id": m.def.id, "name": m.def.name, "note": m.def.note, "w": m.grid.w, "h": m.grid.h,
                "cells": m.grid.cells.iter().map(|c| c.to_string()).collect::<String>(),
                "center": (m.center.x, m.center.y), "radius": m.radius, "spawns": m.spawns.map(|s| s.map(|p| (p.x, p.y))),
            })
        })
        .collect();
    let goals = [Some(0), Some(1), None].map(|n| rules::control_to_win(n) as u32);
    json!({
        "maps": maps,
        "skills": SKILLS.to_vec(),
        "styles": style::STYLES.to_vec(),
        // 勝つのに要る支配時間(秒)。[復帰なし, 1回まで, 無限]
        "goals": goals,
        // ルール説明の画面に出す数値。銃は、威力が落ち始める距離(full)と、狙いがぶれる距離(hip)も
        "guns": rules::GUNS.iter().map(|g| json!({"damage": g.damage, "interval": g.interval, "capacity": g.capacity, "speed": g.speed, "full": g.full, "hip": g.hip.0})).collect::<Vec<_>>(),
        "rules": {
            "hp": rules::HP, "reload": rules::RELOAD_SEC, "respawn": rules::RESPAWN_SEC, "headshot": rules::HEADSHOT, "melee": rules::MELEE_REACH,
            "sight": rules::FOV_DEG, "steps": rules::FOOTSTEP_RANGE, "bush": rules::BUSH_REVEAL_RANGE, "water": rules::WATER_SPEED / rules::SPEED,
        },
    })
}

fn play(job: Job, turns: Vec<(f64, Vec<f64>)>) -> Result<Value, String> {
    let (brains, spec) = setup(job)?;
    if turns.iter().any(|(_, g)| g.len() != GENES) || !turns.is_sorted_by(|a, b| a.0 <= b.0) {
        return Err("途中で切り替える遺伝子が不正です".into());
    }
    let turns: Vec<_> = turns.into_iter().map(|(t, g)| (t, Brain::Genes(g))).collect();
    let mut game = Game::new([&brains[0], &brains[1]], &spec, true).with_turns(&turns);
    let end = game.play();
    let (w, r) = (&game.world, game.record.as_ref().unwrap());
    let frames: Vec<_> = r
        .frames
        .iter()
        .map(|f| {
            let players: Vec<_> = f.players.iter().map(|p| json!([p.p.x, p.p.y, p.dir, p.hp, p.action, p.reload, p.back, p.visible, p.known])).collect();
            let shots: Vec<_> = f.shots.iter().map(|(i, a, b, hit)| (*i, a.x, a.y, b.x, b.y, hit.map_or(-1, |h| h as i32))).collect();
            json!([f.t, f.land, f.control, f.zone, shots, players])
        })
        .collect();
    let events: Vec<_> = w
        .events
        .iter()
        .map(|e| match *e {
            Event::Kill { t, killer, victim, close, head } => ("kill", t, killer as i32, victim as i32, close, head),
            Event::Zone { t, state } => ("zone", t, state, -1, false, false),
        })
        .collect();
    let belief: Vec<_> = r.frames.iter().map(|f| f.belief).collect();
    Ok(json!({"frames": frames, "events": events, "belief": belief, "bold": r.bold, "result": result(end), "t": w.t, "control": w.control, "scores": scores(&game)}))
}

fn answer(ask: &[u8]) -> Result<Value, String> {
    match serde_json::from_slice(ask).map_err(|e| e.to_string())? {
        Ask::Info => Ok(info()),
        Ask::Play { job, turns } => play(job, turns),
        Ask::Scores { teams, jobs } => jobs
            .into_iter()
            .map(|(red, blue, map, seed, swap, duration, off, respawns, guns)| {
                let team = |i: usize| teams.get(i).cloned().ok_or("チームの番号が不正です");
                let (brains, spec) = setup((team(red)?, team(blue)?, map, seed, swap, duration, off, respawns, guns))?;
                let mut g = Game::new([&brains[0], &brains[1]], &spec, false);
                g.play();
                Ok(scores(&g))
            })
            .collect(),
    }
}

// ---------- JavaScript(とテストの Python)からの入口 ----------

/// 要求を書き込む場所を n バイト分用意する。
#[unsafe(no_mangle)]
pub extern "C" fn go_bullet_alloc(n: usize) -> *mut u8 {
    Box::into_raw(vec![0u8; n].into_boxed_slice()).cast()
}

/// 要求に答える。返すのは、先頭4バイトが長さ(リトルエンディアン)、続きが JSON の場所。失敗なら {"error": 理由}。
///
/// # Safety
/// ask は go_bullet_alloc(n) で得た場所。この呼び出しで解放される。
#[unsafe(no_mangle)]
pub unsafe extern "C" fn go_bullet_call(ask: *mut u8, n: usize) -> *mut u8 {
    let ask = unsafe { Box::from_raw(std::ptr::slice_from_raw_parts_mut(ask, n)) };
    let body = answer(&ask).unwrap_or_else(|e| json!({"error": e})).to_string();
    let mut out = (body.len() as u32).to_le_bytes().to_vec();
    out.extend_from_slice(body.as_bytes());
    Box::into_raw(out.into_boxed_slice()).cast()
}

/// 読み終えた答えを解放する。
///
/// # Safety
/// p は go_bullet_call が返した場所。
#[unsafe(no_mangle)]
pub unsafe extern "C" fn go_bullet_free(p: *mut u8) {
    let n = 4 + unsafe { u32::from_le_bytes(*p.cast::<[u8; 4]>()) } as usize;
    drop(unsafe { Box::from_raw(std::ptr::slice_from_raw_parts_mut(p, n)) });
}
