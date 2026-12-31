//! マップの組み立て。設計図(defs.rs)の西半分から、東半分を対称に作る。両チームの地形条件が必ず同じになる。

use crate::defs::{DEFS, Def};
use crate::grid::{self, Bits, Grid, Vec2, clear_shot, dist, length, round, solid, v2};
use crate::nav::{Flood, Links, nearest_free};
use std::sync::{LazyLock, OnceLock};

/// 設計図の寸法と、実際に使う寸法。左右対称にするため、どちらも奇数にする。
const BASE: (f64, f64) = (57.0, 35.0);
pub const W: usize = 69;
pub const H: usize = 43;
/// 後退先を探す移動コストの上限
pub const NEAR: f64 = 16.0;

/// 迂回路。入口a、途中b、拠点の横にある終点end。
#[derive(Clone, Copy)]
pub struct Route {
    pub a: Vec2,
    pub b: Vec2,
    pub end: Vec2,
}
/// 陣地の広さを測る点。拠点に近いほど重い。
pub struct Sample {
    pub p: Vec2,
    pub weight: f64,
}
pub struct GameMap {
    pub def: &'static Def,
    pub grid: Grid,
    /// 拠点の中心に壁を置く前の地形。中心までの距離や、中心を狙えるかどうかは、こちらで調べる
    pub bare: Grid,
    pub links: Links,
    pub center: Vec2,
    pub radius: f64,
    /// 設計図に対する縦横の倍率
    pub scale: f64,
    /// 出発地点。[西, 東]
    pub spawns: [[Vec2; 5]; 2],
    /// 各マスから拠点の中心への移動コスト
    pub to_point: Vec<f64>,
    /// 迂回路。[西, 東][北, 南]
    pub flank: [[Route; 2]; 2],
    /// 拠点内で壁に接する位置と、全体で壁に接する位置
    pub point_spots: Vec<Vec2>,
    pub cover_spots: Vec<Vec2>,
    /// 離れた所から拠点の中を狙える位置 [西, 東]。weight は、拠点のうち見えている割合
    pub watch: [Vec<Sample>; 2],
    /// 選手が入れるマスと、そのうち拠点の中のもの
    pub walkable: Bits,
    pub point_cells: Vec<usize>,
    pub point_area: Bits,
    pub samples: Vec<Sample>,
    pub samples_all: f64,
    /// 迂回路の固定区間 [西, 東][北, 南][a→b, b→end]
    legs: [[[Vec<u16>; 2]; 2]; 2],
    /// 各マスから近くの隠れ場所の候補地への移動コスト(候補地の番号, コスト)。必要になったときに一度だけ計算する
    #[allow(clippy::type_complexity)]
    spot_costs: Vec<OnceLock<Box<[(u16, f64)]>>>,
    /// 各マスから迂回路のaとbへの経路。これも一度だけ計算する
    entries: Vec<OnceLock<Box<[u16]>>>,
}
pub static MAPS: LazyLock<Vec<GameMap>> = LazyLock::new(|| DEFS.iter().map(build).collect());

impl GameMap {
    pub fn near_spots(&self, flood: &mut Flood, cell: usize) -> &[(u16, f64)] {
        self.spot_costs[cell].get_or_init(|| {
            flood.spread(&self.grid, &self.links, cell, NEAR);
            self.cover_spots.iter().enumerate().map(|(i, s)| (i as u16, flood.cost[self.grid.cell(*s)])).filter(|q| q.1 <= NEAR).collect()
        })
    }
    /// 今いる場所から迂回路の入口(leg=0)か途中(leg=1)への経路。
    pub fn entry(&self, flood: &mut Flood, from: Vec2, side: usize, north_south: usize, leg: usize) -> &[u16] {
        let cell = self.grid.cell(from);
        self.entries[cell * 8 + side * 4 + north_south * 2 + leg].get_or_init(|| {
            let r = &self.flank[side][north_south];
            flood.path(&self.grid, &self.links, from, if leg == 0 { r.a } else { r.b }, &[], &[], 0.0).into()
        })
    }
    pub fn leg(&self, side: usize, north_south: usize, leg: usize) -> &[u16] {
        &self.legs[side][north_south][leg]
    }
    pub fn eta(&self, p: Vec2) -> f64 {
        ((self.to_point[self.grid.cell(p)] - self.radius) / crate::rules::SPEED).max(0.0)
    }
    pub fn on_point(&self, p: Vec2) -> bool {
        dist(p, self.center) <= self.radius
    }
}

fn draw(d: &Def, kx: f64, ky: f64, k: f64, mid: Vec2) -> Vec<u8> {
    let (half, mut cells) = ((W as i32 - 1) / 2, vec![grid::FLOOR; W * H]);
    let mut set = |x: i32, y: i32, v: u8| {
        if x < 0 || x > half || y < 0 || y >= H as i32 {
            return;
        }
        let (x, y) = (x as usize, y as usize);
        cells[y * W + x] = v;
        cells[(if d.rotate { H - 1 - y } else { y }) * W + (W - 1 - x)] = v;
    };
    for ring in d.rings {
        for y in 0..H as i32 {
            for x in 0..=half {
                let (dx, dy) = (f64::from(x) + 0.5 - mid.x, f64::from(y) + 0.5 - mid.y);
                if (length(dx, dy) - ring.r * k).abs() > 0.75 {
                    continue;
                }
                let deg = (dy.atan2(dx) * 180.0 / std::f64::consts::PI + 360.0) % 360.0;
                if !ring.gaps.iter().any(|q| ((deg - q + 540.0) % 360.0 - 180.0).abs() < ring.width / 2.0 + 1.0) {
                    set(x, y, grid::WALL);
                }
            }
        }
    }
    for item in d.items.split(' ') {
        let n: Vec<f64> = item[1..].split(',').map(|v| v.parse().unwrap()).collect();
        let kind = match &item[..1] {
            "W" => grid::WALL,
            "B" => grid::BUSH,
            "M" => grid::WATER,
            _ => grid::FLOOR,
        };
        // 斜めに並ぶ壁。最初の1つの位置だけ引き伸ばし、続きは縦横に同じ数ずつずらす
        if &item[..1] == "D" {
            let (x, y, step) = (round(n[0] * kx) as i32, round(n[1] * ky) as i32, n[3] as i32);
            for i in 0..n[2] as i32 {
                set(x + i * step.abs(), y + i * step, grid::WALL);
            }
            continue;
        }
        // 両端の位置を引き伸ばしてから丸める。隣り合う部品は離れず、通路も元より狭くならない
        for y in round(n[1] * ky) as i32..round((n[1] + n[3]) * ky) as i32 {
            for x in round(n[0] * kx) as i32..round((n[0] + n[2]) * kx) as i32 {
                set(x, y, kind);
            }
        }
    }
    cells
}

/// 援護に使う位置の、拠点の中心からの距離と、見えていなければならない拠点の割合
const WATCH: (f64, f64) = (14.0, 30.0);
const WATCH_SEEN: f64 = 0.12;

fn build(d: &'static Def) -> GameMap {
    let (w, h) = (W as f64, H as f64);
    let (kx, ky) = (w / BASE.0, h / BASE.1);
    let k = (kx + ky) / 2.0;
    let (mid, radius) = (v2(w / 2.0, h / 2.0), d.r * k);
    let bare = Grid::new(W, H, draw(d, kx, ky, k, mid));
    // 拠点の中心には、どのマップでも壁を1マス置く。拠点の中を端から端まで撃ち抜かれにくくする
    let (hub, mut cells) = (bare.cell(mid), bare.cells.clone());
    cells[hub] = grid::WALL;
    let g = Grid::new(W, H, cells);
    let (links, mut flood) = (Links::new(&g), Flood::default());
    let flip = |p: Vec2| v2(w - p.x, if d.rotate { h - p.y } else { p.y });

    let west = [9.5, 13.5, 17.5, 21.5, 25.5].map(|y: f64| v2((2.5 * kx).floor() + 0.5, (y * ky).floor() + 0.5));
    let east = west.map(|p| v2(w - p.x, p.y));
    flood.spread(&bare, &Links::new(&bare), nearest_free(&bare, mid, |_| true).unwrap(), f64::INFINITY);
    let mut to_point = flood.cost.clone();
    to_point[hub] = f64::INFINITY;
    let ok = |i: usize| to_point[i].is_finite();
    let near = |x: f64, y: f64| g.center(nearest_free(&g, v2(x, y), ok).unwrap());
    let route = |north: bool| {
        let yy = |v: f64| if north { v } else { h - v };
        // 迂回の終点: 拠点の北(南)の外側で、拠点の中心を撃てる位置
        let (mut end, mut best) = (near(mid.x, yy(mid.y - radius - 3.0 * k)), f64::INFINITY);
        for i in (0..g.cells.len()).filter(|&i| !solid(g.cells[i]) && ok(i)) {
            let p = g.center(i);
            let dd = dist(p, mid);
            if dd < radius + 1.0 || dd > radius + 7.0 * k || (if north { p.y > mid.y - 3.5 * k } else { p.y < mid.y + 3.5 * k }) {
                continue;
            }
            let score = (p.x - mid.x).abs() + (dd - radius - 3.0 * k).abs() + if clear_shot(&bare, p, mid) { 0.0 } else { 20.0 };
            if score < best {
                (best, end) = (score, p);
            }
        }
        Route { a: near(mid.x - 12.0 * k, yy(3.5 * k)), b: near(mid.x - 3.0 * k, yy(4.5 * k)), end }
    };
    let (wn, ws) = (route(true), route(false));
    let fr = |r: Route| Route { a: flip(r.a), b: flip(r.b), end: flip(r.end) };
    let flank = [[wn, ws], if d.rotate { [fr(ws), fr(wn)] } else { [fr(wn), fr(ws)] }];

    let (mut cover_spots, mut inside) = (vec![], vec![]);
    for i in (0..g.cells.len()).filter(|&i| ok(i)) {
        let (x, y, p) = ((i % W) as i32, (i / W) as i32, g.center(i));
        if dist(p, mid) < radius - 0.6 {
            inside.push(p);
        }
        if [(1, 0), (-1, 0), (0, 1), (0, -1)].iter().any(|(a, b)| solid(g.at(x + a, y + b))) {
            cover_spots.push(p);
        }
    }
    // 選手の半径の分だけ端には寄れないので、一番外の列は除く
    let mut walkable = Bits::new(W * H);
    (0..g.cells.len()).filter(|&i| ok(i) && (1..W - 1).contains(&(i % W))).for_each(|i| walkable.set(i));
    let point_cells = inside.iter().map(|p| g.cell(*p)).collect();
    let mut point_area = Bits::new(W * H);
    inside.iter().for_each(|p| point_area.set(g.cell(*p)));
    let watch = [0.0, 1.0].map(|east| {
        let own = |p: Vec2| if east > 0.0 { p.x > mid.x + 2.0 } else { p.x < mid.x - 2.0 };
        let spots = cover_spots.iter().copied().filter(|p| own(*p) && (WATCH.0..WATCH.1).contains(&dist(*p, mid)));
        let seen = |p: Vec2| inside.iter().filter(|q| g.field(g.cell(p)).has(g.cell(**q))).count() as f64 / inside.len() as f64;
        spots.map(|p| Sample { p, weight: seen(p) }).filter(|s| s.weight >= WATCH_SEEN).collect::<Vec<_>>()
    });
    let close: Vec<Vec2> = cover_spots.iter().copied().filter(|p| dist(*p, mid) < radius - 0.6).collect();
    let samples: Vec<Sample> = (1..H as i32)
        .step_by(3)
        .flat_map(|y| (1..W as i32).step_by(3).map(move |x| (x, y)))
        .filter(|&(x, y)| !solid(g.at(x, y)))
        .map(|(x, y)| v2(f64::from(x) + 0.5, f64::from(y) + 0.5))
        .map(|p| Sample { p, weight: 1.0 + 2.0 * (1.0 - dist(p, mid) / (18.0 * k)).max(0.0) })
        .collect();
    let legs = flank.map(|s| s.map(|r| [(r.a, r.b), (r.b, r.end)].map(|(a, b)| flood.path(&g, &links, a, b, &[], &[], 0.0))));
    GameMap {
        def: d,
        links,
        center: mid,
        radius,
        scale: k,
        spawns: [west, east],
        flank,
        point_spots: if close.len() >= 5 { close } else { inside },
        cover_spots,
        watch,
        walkable,
        point_cells,
        point_area,
        samples_all: samples.iter().fold(0.0, |n, s| n + s.weight),
        samples,
        legs,
        spot_costs: (0..W * H).map(|_| OnceLock::new()).collect(),
        entries: (0..W * H * 8).map(|_| OnceLock::new()).collect(),
        to_point,
        grid: g,
        bare,
    }
}
