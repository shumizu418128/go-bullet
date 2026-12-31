//! マス目の地形、角度と距離、射線と視線、乱数。

use crate::rules;
use std::f64::consts::PI;

/// 度からラジアンへの倍率
pub const RAD: f64 = PI / 180.0;
use std::sync::OnceLock;

/// 床
pub const FLOOR: u8 = 0;
/// 壁。視線も弾も通さない
pub const WALL: u8 = 1;
/// 茂み。視線だけ遮る
pub const BUSH: u8 = 3;
/// 水場。足が遅くなる
pub const WATER: u8 = 4;

#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Vec2 {
    pub x: f64,
    pub y: f64,
}
pub const fn v2(x: f64, y: f64) -> Vec2 {
    Vec2 { x, y }
}

/// 横 x、縦 y の長さ。ブラウザには f64::hypot にあたる命令がなく、ソフトでの代用が計算時間の半分を占めたので、平方根で求める。
/// 差は最後の1桁だけ。ネイティブでは hypot のままにし、以前の版と完全に一致するかをテストできるようにする。
#[inline]
pub fn length(x: f64, y: f64) -> f64 {
    if cfg!(target_arch = "wasm32") { (x * x + y * y).sqrt() } else { x.hypot(y) }
}

/// 最大N個の小さな並び。メモリの確保なしで使えるので、毎回の計算で作り直しても速い。
#[derive(Clone, Copy)]
pub struct Few<T: Copy, const N: usize> {
    items: [T; N],
    len: usize,
}
impl<T: Copy + Default, const N: usize> Default for Few<T, N> {
    fn default() -> Self {
        Few { items: [T::default(); N], len: 0 }
    }
}
impl<T: Copy, const N: usize> Few<T, N> {
    pub fn push(&mut self, v: T) {
        self.items[self.len] = v;
        self.len += 1;
    }
    /// i番目を先頭へ移す。ほかの順番は変えない。
    pub fn to_front(&mut self, i: usize) {
        self.items[..=i].rotate_right(1);
    }
}
impl<T: Copy, const N: usize> std::ops::Deref for Few<T, N> {
    type Target = [T];
    fn deref(&self) -> &[T] {
        &self.items[..self.len]
    }
}
impl<T: Copy, const N: usize> std::ops::DerefMut for Few<T, N> {
    fn deref_mut(&mut self) -> &mut [T] {
        &mut self.items[..self.len]
    }
}

/// マスごとの「はい・いいえ」を1ビットずつ詰めた表。
#[derive(Clone)]
pub struct Bits(Box<[u64]>);
impl Bits {
    pub fn new(n: usize) -> Self {
        Bits(vec![0; n.div_ceil(64)].into())
    }
    pub fn clear(&mut self) {
        self.0.fill(0);
    }
    pub fn count(&self) -> u32 {
        self.0.iter().map(|w| w.count_ones()).sum()
    }
    pub fn is_empty(&self) -> bool {
        self.0.iter().all(|w| *w == 0)
    }
    pub fn add(&mut self, b: &Bits) {
        self.0.iter_mut().zip(&b.0).for_each(|(a, b)| *a |= b);
    }
    pub fn remove(&mut self, b: &Bits) {
        self.0.iter_mut().zip(&b.0).for_each(|(a, b)| *a &= !b);
    }
    /// 共通の「はい」があるか。
    pub fn meets(&self, b: &Bits) -> bool {
        self.0.iter().zip(&b.0).any(|(a, b)| a & b != 0)
    }
    /// 共通の「はい」の数。
    pub fn common(&self, b: &Bits) -> u32 {
        self.0.iter().zip(&b.0).map(|(a, b)| (a & b).count_ones()).sum()
    }
    /// b に含まれない「はい」があるか。
    pub fn any_outside(&self, b: &Bits) -> bool {
        self.0.iter().zip(&b.0).any(|(a, b)| a & !b != 0)
    }
    /// 番号を n だけ増やす(負なら減らす)。
    fn shifted(&self, n: isize) -> Bits {
        let (words, bits, len) = (n.unsigned_abs() / 64, n.unsigned_abs() % 64, self.0.len());
        let at = |i: Option<usize>| i.and_then(|i| self.0.get(i)).copied().unwrap_or(0);
        let word = |i: usize| {
            if n >= 0 {
                let low = i.checked_sub(words);
                at(low) << bits | if bits > 0 { at(low.and_then(|l| l.checked_sub(1))) >> (64 - bits) } else { 0 }
            } else {
                at(Some(i + words)) >> bits | if bits > 0 { at(Some(i + words + 1)) << (64 - bits) } else { 0 }
            }
        };
        Bits((0..len).map(word).collect())
    }
    /// 上下左右へ1マス広げる(open のマスだけ)。corner なら斜めにも広げる。交互に使うと、広がり方が円に近づく。
    /// 左右の端の列は open に含まれない決まりなので、行をまたいで広がることはない。
    pub fn grow(&mut self, open: &Bits, w: usize, corner: bool) {
        let keep = |mut b: Bits| {
            b.0.iter_mut().zip(&open.0).for_each(|(a, o)| *a &= o);
            b
        };
        let sides = |b: &Bits, n: isize| {
            let mut s = keep(b.shifted(n));
            s.add(&keep(b.shifted(-n)));
            s
        };
        let (row, col) = (sides(self, 1), sides(self, w as isize));
        if corner {
            let diagonal = sides(&row, w as isize);
            self.add(&diagonal);
            self.add(&sides(&col, 1));
        }
        self.add(&row);
        self.add(&col);
    }
    pub fn set(&mut self, i: usize) {
        self.0[i / 64] |= 1 << (i % 64);
    }
    #[inline]
    pub fn has(&self, i: usize) -> bool {
        self.0[i / 64] >> (i % 64) & 1 == 1
    }
    /// 「はい」のマスの番号を、小さい順に取り出す。
    pub fn each(&self, mut f: impl FnMut(usize)) {
        for (k, &word) in self.0.iter().enumerate() {
            let mut m = word;
            while m != 0 {
                f(k * 64 + m.trailing_zeros() as usize);
                m &= m - 1;
            }
        }
    }
}

pub struct Grid {
    pub w: usize,
    pub h: usize,
    pub cells: Vec<u8>,
    /// そのマスから射線が通るマスの表。必要になったときに一度だけ計算する
    fields: Vec<OnceLock<Bits>>,
}

pub fn solid(c: u8) -> bool {
    c == WALL
}
impl Grid {
    pub fn new(w: usize, h: usize, cells: Vec<u8>) -> Self {
        Grid { w, h, cells, fields: (0..w * h).map(|_| OnceLock::new()).collect() }
    }
    #[inline]
    pub fn at(&self, x: i32, y: i32) -> u8 {
        if x < 0 || y < 0 || x >= self.w as i32 || y >= self.h as i32 { WALL } else { self.cells[y as usize * self.w + x as usize] }
    }
    #[inline]
    pub fn under(&self, p: Vec2) -> u8 {
        self.at(p.x.floor() as i32, p.y.floor() as i32)
    }
    #[inline]
    pub fn cell(&self, p: Vec2) -> usize {
        p.y.floor() as usize * self.w + p.x.floor() as usize
    }
    pub fn center(&self, i: usize) -> Vec2 {
        v2((i % self.w) as f64 + 0.5, (i / self.w) as f64 + 0.5)
    }
    /// マスの中心どうしの射線。三角関数を使わず、整数だけで次に渡る境界を決める。
    fn open_cells(&self, ax: i32, ay: i32, bx: i32, by: i32) -> bool {
        let (dx, dy, w) = ((bx - ax).abs(), (by - ay).abs(), self.w as i32);
        let (sx, sy, end) = (if bx > ax { 1 } else { -1 }, if by > ay { w } else { -w }, by * w + bx);
        let (mut i, mut ex, mut ey) = (ay * w + ax, dy, dx);
        while i != end {
            if self.cells[i as usize] == WALL {
                return false;
            }
            if ex < ey {
                i += sx;
                ex += 2 * dy;
            } else {
                i += sy;
                ey += 2 * dx;
            }
        }
        true
    }
    /// そのマスから射線が通るマスの一覧。地形は変わらないので、一度計算したら使い回す。
    pub fn field(&self, cell: usize) -> &Bits {
        self.fields[cell].get_or_init(|| {
            let (cx, cy, mut f) = ((cell % self.w) as i32, (cell / self.w) as i32, Bits::new(self.w * self.h));
            for i in 0..self.w * self.h {
                if !solid(self.cells[i]) && self.open_cells(cx, cy, (i % self.w) as i32, (i / self.w) as i32) {
                    f.set(i);
                }
            }
            f
        })
    }
}

#[inline]
pub fn dist(a: Vec2, b: Vec2) -> f64 {
    length(a.x - b.x, a.y - b.y)
}
#[inline]
pub fn angle_to(a: Vec2, b: Vec2) -> f64 {
    (b.y - a.y).atan2(b.x - a.x)
}
/// aからbへ回る角度。-π〜πに収める。
#[inline]
pub fn ang_diff(a: f64, b: f64) -> f64 {
    let mut d = (b - a) % (PI * 2.0);
    if d > PI {
        d -= PI * 2.0;
    }
    if d < -PI {
        d += PI * 2.0;
    }
    d
}
/// 四捨五入。0.5は必ず大きい方へ丸める。
#[inline]
pub fn round(x: f64) -> f64 {
    let f = x.floor();
    if x - f >= 0.5 { f + 1.0 } else { f }
}
pub fn r1(x: f64) -> f64 {
    round(x * 10.0) / 10.0
}
pub fn r2(x: f64) -> f64 {
    round(x * 100.0) / 100.0
}
/// 向きを基準にした8方向の番号。0が正面で、右回りに増える(y軸が下向きなので)。
pub fn sector(facing: f64, target: f64) -> i32 {
    (round(ang_diff(facing, target) / (PI / 4.0)) as i32).rem_euclid(8)
}

/// 光線が通るマスを順に訪ねる(DDA法: マス目の境界を1つずつ渡る方法)。
/// visit が true を返したら、そのマスの手前までの距離を返して止まる。
#[inline]
pub fn cast_ray(g: &Grid, p: Vec2, ang: f64, max: f64, mut visit: impl FnMut(u8, f64) -> bool) -> f64 {
    let (dy, dx) = ang.sin_cos();
    let (mut cx, mut cy) = (p.x.floor() as i32, p.y.floor() as i32);
    let (sx, sy) = (if dx > 0.0 { 1 } else { -1 }, if dy > 0.0 { 1 } else { -1 });
    let (ddx, ddy) = ((1.0 / dx).abs(), (1.0 / dy).abs());
    let edge = |d: f64, c: i32, v: f64, dd: f64| if d == 0.0 { f64::INFINITY } else { (if d > 0.0 { (c + 1) as f64 - v } else { v - c as f64 }) * dd };
    let (mut tx, mut ty, mut d) = (edge(dx, cx, p.x, ddx), edge(dy, cy, p.y, ddy), 0.0);
    while d <= max {
        if visit(g.at(cx, cy), d) {
            return d;
        }
        if tx < ty {
            d = tx;
            tx += ddx;
            cx += sx;
        } else {
            d = ty;
            ty += ddy;
            cy += sy;
        }
    }
    max
}
/// 壁だけを遮蔽とみなす射線。
pub fn clear_shot(g: &Grid, a: Vec2, b: Vec2) -> bool {
    let d = dist(a, b);
    cast_ray(g, a, angle_to(a, b), d, |c, _| c == WALL) >= d
}
/// 視線。茂みは手元1.5mを除いて視線を遮る。至近距離、または発砲直後の相手は茂みの中でも見える。
pub fn clear_sight(g: &Grid, a: Vec2, b: Vec2, revealed: bool) -> bool {
    let d = dist(a, b);
    let near = d <= rules::BUSH_REVEAL_RANGE;
    cast_ray(g, a, angle_to(a, b), d, |c, r| c == WALL || (c == BUSH && !near && r > 1.5 && !(revealed && d - r < 2.5))) >= d
}
/// 幅のある体が直線で通れるか。
pub fn clear_walk(g: &Grid, a: Vec2, b: Vec2) -> bool {
    let (ang, d) = (angle_to(a, b), dist(a, b));
    [-0.38, 0.38].iter().all(|o| cast_ray(g, v2(a.x - ang.sin() * o, a.y + ang.cos() * o), ang, d, |c, _| solid(c)) >= d)
}

/// mulberry32: シードが同じなら同じ列を返す乱数。
#[derive(Clone)]
pub struct Rng(pub u32);
impl Rng {
    #[allow(clippy::should_implement_trait)]
    pub fn next(&mut self) -> f64 {
        self.0 = self.0.wrapping_add(0x6d2b79f5);
        let mut t = self.0;
        t = (t ^ (t >> 15)).wrapping_mul(t | 1);
        t ^= t.wrapping_add((t ^ (t >> 7)).wrapping_mul(t | 61));
        f64::from(t ^ (t >> 14)) / 4294967296.0
    }
}
