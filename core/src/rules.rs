//! 試合のルールと、行動の番号。

pub const DT: f64 = 0.05;
/// 勝つのに要る、拠点の支配時間(秒)。復帰なしの試合は20秒たつ前に全滅で決まり、離れて撃つ遠距離の銃ばかりが強くなるので、半分にする。
pub const fn control_to_win(respawns: Option<u32>) -> f64 {
    if matches!(respawns, Some(0)) { 10.0 } else { 20.0 }
}
pub const HP: i32 = 100;
/// 残弾は、銃の装弾数にかかわらず「満タンなら30」に直して判断に使う
pub const CAPACITY: i32 = 30;
pub const RELOAD_SEC: f64 = 1.5;
/// 近くに敵がいないとき、残弾(満タンを30に直した数)がこれ以下なら、足を止めずに弾を込める
pub const WALK_LOAD: i32 = 21;
/// どの敵からも見えない場所にいると推測できるときは、残弾がここまで減ったら込める
pub const CALM_LOAD: i32 = 26;
/// 倒れてから自陣で復帰するまでの秒数
pub const RESPAWN_SEC: f64 = 5.0;
pub const SPEED: f64 = 3.6;
pub const WATER_SPEED: f64 = 2.16;
pub const RADIUS: f64 = 0.4;
pub const FOV_DEG: f64 = 100.0;
pub const MEMORY_SEC: f64 = 8.0;
pub const MEMORY_MAX: usize = 4;
/// 足音が聞こえる距離と、そのうち居場所まで分かる距離
pub const FOOTSTEP_RANGE: f64 = 12.0;
pub const FOOTSTEP_LOCATE: f64 = 9.0;
pub const GUNSHOT_RANGE: f64 = 40.0;
pub const SOUND_SEC: f64 = 1.0;
/// 1秒に処理できる音や報告の件数(撃っている間は半分)と、ためておける上限
pub const ATTENTION_PER_SEC: f64 = 3.0;
pub const ATTENTION_FIRING: f64 = 1.5;
pub const ATTENTION_MAX: f64 = 3.0;
pub const CALL_EVERY: f64 = 0.5;
/// 緊密な報告(radio)の間隔、届くまでの秒数、位置の誤差
pub const RADIO_EVERY: f64 = 0.2;
pub const RADIO_DELAY: f64 = 0.1;
pub const RADIO_BLUR: f64 = 0.3;
/// 陣取りで、1人が押さえられるとみなす距離と、広がるときに歩いてよい距離
pub const LAND_REACH: f64 = 16.0;
pub const AREA_WALK: f64 = 14.0;
/// 撃たれて引っ込むかどうかの目安にする、中距離の銃の威力
pub const DAMAGE: i32 = 5;
/// 武器で殴る攻撃。どの銃でも同じ性能で、弾を使わず、リロード中や走りながらでも出せる。当たれば即死
pub const MELEE_REACH: f64 = 2.0;
/// 間合いに入ってから殴るまでの秒数(最短と、ばらつきの幅)。ばらつきがないと、向かい合った2人がいつも相打ちになる
pub const MELEE_WIND: (f64, f64) = (0.15, 0.25);
/// 殴ってから、次に殴れるまでの最短の秒数
pub const MELEE_GAP: f64 = 0.5;
/// 見えている敵がこの距離まで近づいたら、殴りに踏み込む
pub const MELEE_STEP: f64 = 4.0;
/// 拠点の中で、壁の裏にいる敵がこの距離より近ければ、回り込むか待つかを選ぶ
pub const STALK_RANGE: f64 = 5.0;
/// 殴る攻撃ができる前の決まり。この距離以内の命中だけ、威力が10倍になる(melee を切ったときだけ使う)
pub const POINT_BLANK: f64 = 2.0;
pub const POINT_BLANK_MUL: i32 = 10;
/// 命中した弾が頭に当たる確率。頭なら即死
pub const HEADSHOT: f64 = 0.025;
pub const TURN_DEG_PER_SEC: f64 = 720.0;
pub const BUSH_REVEAL_RANGE: f64 = 4.0;
/// 何回の計算ごとに1コマを記録するか
pub const FRAME_EVERY: u32 = 2;

pub const PUSH: usize = 0;
pub const HOLD: usize = 1;
pub const FLANK: usize = 2;
pub const RETREAT: usize = 3;
pub const RELOAD: usize = 4;
pub const ACTIONS: usize = 5;
/// 選手の人数。0〜4が赤、5〜9が青
pub const PLAYERS: usize = 10;
/// 選手の番号からチーム(0=赤、1=青)を求める。
pub const fn team_of(i: usize) -> usize {
    i / 5
}

/// 銃の性能。ラウンド中は持ち替えられない。
#[derive(Clone, Copy)]
pub struct Gun {
    pub damage: f64,
    /// 次の弾を撃つまでの秒数
    pub interval: f64,
    /// 弾のばらつき(度)
    pub spread: f64,
    /// この距離より近いと、ばらつきが hip.1 に変わる(遠距離の銃は、近くでは狙いが定まらない)
    pub hip: (f64, f64),
    pub capacity: i32,
    /// 敵が見えてから撃てるまでの秒数。長いと、止まってから撃つまでがもたついて見える(中距離は、0.22秒だと止まってから初弾まで平均0.26秒、0.05秒なら0.15秒)。遠距離を0.2秒まで縮めると、復帰なしで全員が遠距離のチームが勝ちすぎる(近距離に65%、中距離に62%)
    pub aim: f64,
    /// 移動の速さの倍率
    pub speed: f64,
    /// これより遠いと威力が下がり始め、reach で最低(floor倍)になる
    pub full: f64,
    pub reach: f64,
    pub floor: f64,
    /// 足を止めて撃ち合う距離
    pub fight: f64,
    /// 撃ち合いで取りたい間合い(近すぎる、遠すぎる)
    pub ideal: (f64, f64),
    /// 性能を生かせる距離。0番目より近い敵とは戦いにくいので、拠点には入らず離れて援護する。1番目より遠い敵には、撃たずに近づく
    pub good: (f64, f64),
}
impl Gun {
    /// 近づかないと力を出せない銃か。
    pub fn close_only(&self) -> bool {
        self.good.1 < FAR
    }
    pub fn spread_at(&self, d: f64) -> f64 {
        if d < self.hip.0 { self.hip.1 } else { self.spread }
    }
    pub fn damage_at(&self, d: f64) -> f64 {
        let u = ((d - self.full) / (self.reach - self.full)).clamp(0.0, 1.0);
        self.damage * (1.0 - (1.0 - self.floor) * u)
    }
}
const FAR: f64 = 999.0;
/// 近距離、中距離、遠距離。
/// 3つがなるべく互角になるように決めてある。ばらばらの編成で1丁だけ中距離から替えると、勝率は復帰なし・1回まで・無限の順に、近距離で-1・0・+6%、遠距離で-2・-5・-7%動く(各1440試合)。
/// 全員でそろえて戦ったときの勝率は、同じ順に、中距離が近距離に61・72・47%、中距離が遠距離に50・58・78%、遠距離が近距離に50・46・16%(各400試合)。
/// 値やマップを変えるときは、この両方を3つのルールで測る。遠距離の強さは hip の距離が一番効く(今のマップでは、14.5mだと1丁替えの勝率が7〜13%下がるほど弱い。12mだと1人あたりの撃破が近・中距離の1.3倍になり、復帰なしで遠距離ばかりが強くなる)。
pub const GUNS: [Gun; 3] = [
    Gun { damage: 20.0, interval: 0.4, spread: 5.0, hip: (0.0, 0.0), capacity: 8, aim: 0.05, speed: 1.2, full: 9.0, reach: 17.0, floor: 0.3, fight: 11.0, ideal: (1.5, 7.0), good: (0.0, 9.0) },
    Gun { damage: 5.0, interval: 0.14, spread: 2.6, hip: (0.0, 0.0), capacity: 30, aim: 0.05, speed: 1.0, full: FAR, reach: FAR + 1.0, floor: 1.0, fight: 17.0, ideal: (4.0, 14.0), good: (0.0, FAR) },
    Gun {
        damage: 50.0,
        interval: 2.15,
        spread: 0.5,
        hip: (12.5, 9.0),
        capacity: 5,
        aim: 0.4,
        speed: 0.95,
        full: FAR,
        reach: FAR + 1.0,
        floor: 1.0,
        fight: 40.0,
        ideal: (9.0, 30.0),
        good: (12.5, FAR),
    },
];
