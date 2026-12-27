//! Calcul des parcours hors trochoïdal (`cam/usin_native.py`) : distance de beaucoup de points aux parois d'une région,
//! points d'une grille dans une région, compensation d'un outil sur une carte de hauteurs.
//!
//! Mêmes valeurs que shapely et numpy, au bit près :
//! - `usin_near` : la formule de `geos::algorithm::Distance::pointToSegment`, le plus petit résultat de tous les
//!   segments ; une grille de cases dit seulement lesquels ne peuvent pas être plus près ;
//! - `usin_inside` : la parité des bords croisés, ligne par ligne ; un point trop près d'un bord pour que l'arrondi
//!   soit sans effet est rendu « à demander » (2) : shapely répond pour lui ;
//! - `usin_inside_at` : de même, pour des points quelconques ;
//! - `usin_compensate` : `max(T, P − profil)` décalage après décalage, dans l'ordre du code Python.

use pyo3::buffer::PyBuffer;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;

use crate::gil;

/// Version des fonctions (lue par `cam/usin_native.py`).
pub const USIN_API: i32 = 1;
/// Au-delà, laissé au code Python.
const LIMIT: f64 = 1e9;
/// Cases de la grille au plus.
const MAX_CELLS: f64 = 4.0e6;
/// Points en dessous desquels un seul fil calcule.
const PAR_MIN: usize = 20_000;
/// Fils au plus : le reste du poste garde la main.
const MAX_THREADS: usize = 8;

pub(crate) fn floats(py: Python<'_>, o: &Bound<'_, PyAny>) -> PyResult<Vec<f64>> {
    PyBuffer::<f64>::get(o)?.to_vec(py)
}

pub(crate) fn sane(v: &[f64]) -> bool {
    v.iter().all(|x| x.abs() <= LIMIT)
}

fn threads(work: usize) -> usize {
    if work < PAR_MIN {
        return 1;
    }
    std::thread::available_parallelism().map_or(1, |n| n.get()).min(MAX_THREADS).min(work / (PAR_MIN / 2)).max(1)
}

/// `out` (des lignes de `width` valeurs) rempli par `f(ligne, valeurs)`, partagé entre les fils.
pub(crate) fn fill<T: Send, F: Fn(usize, &mut [T]) + Sync>(out: &mut [T], width: usize, work: usize, f: F) {
    if out.is_empty() || width == 0 {
        return;
    }
    let rows = out.len() / width;
    let share = rows.div_ceil(threads(work)).max(1);
    if share >= rows {
        out.chunks_mut(width).enumerate().for_each(|(k, row)| f(k, row));
        return;
    }
    std::thread::scope(|s| {
        for (t, part) in out.chunks_mut(share * width).enumerate() {
            let f = &f;
            s.spawn(move || part.chunks_mut(width).enumerate().for_each(|(k, row)| f(t * share + k, row)));
        }
    });
}

pub(crate) fn raw(v: &[f64]) -> Vec<u8> {
    v.iter().flat_map(|x| x.to_ne_bytes()).collect()
}

// --- distance aux parois ---------------------------------------------------------------------------------------------

pub(crate) type Seg = [f64; 4];

#[inline]
fn point_dist(px: f64, py: f64, x: f64, y: f64) -> f64 {
    let (dx, dy) = (px - x, py - y);
    (dx * dx + dy * dy).sqrt()
}

/// `geos::algorithm::Distance::pointToSegment`.
#[inline]
fn segment_dist(px: f64, py: f64, s: &Seg) -> f64 {
    let [ax, ay, bx, by] = *s;
    if ax == bx && ay == by {
        return point_dist(px, py, ax, ay);
    }
    let (dx, dy) = (bx - ax, by - ay);
    let len2 = dx * dx + dy * dy;
    let r = ((px - ax) * dx + (py - ay) * dy) / len2;
    if r <= 0.0 {
        return point_dist(px, py, ax, ay);
    }
    if r >= 1.0 {
        return point_dist(px, py, bx, by);
    }
    let q = ((ay - py) * dx - (ax - px) * dy) / len2;
    q.abs() * len2.sqrt()
}

/// Les segments de chaque case ; `start` : où commence chacune dans `items`.
pub(crate) struct Grid {
    segs: Vec<Seg>,
    x0: f64,
    y0: f64,
    c: f64,
    nx: i64,
    ny: i64,
    start: Vec<u32>,
    items: Vec<u32>,
}

impl Grid {
    pub(crate) fn new(segs: Vec<Seg>) -> Option<Self> {
        let (mut x0, mut y0, mut x1, mut y1) = (f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY);
        for s in &segs {
            x0 = x0.min(s[0].min(s[2]));
            x1 = x1.max(s[0].max(s[2]));
            y0 = y0.min(s[1].min(s[3]));
            y1 = y1.max(s[1].max(s[3]));
        }
        let (w, h) = (x1 - x0, y1 - y0);
        let want = (2.0 * segs.len() as f64).clamp(1.0, MAX_CELLS);
        let c = (w * h / want).sqrt().max(w.max(h) / want).max(1e-6);
        let (nx, ny) = ((w / c).floor() as i64 + 1, (h / c).floor() as i64 + 1);
        if (nx as f64) * (ny as f64) > 4.0 * MAX_CELLS {
            return None;
        }
        let start = vec![0; (nx * ny) as usize + 1];
        let mut g = Grid { segs: Vec::new(), x0, y0, c, nx, ny, start, items: Vec::new() };
        let mut count = vec![0u32; (nx * ny) as usize];
        let mut total = 0usize;
        for s in &segs {
            g.cover(s, |k| {
                count[k] += 1;
                total += 1;
            });
        }
        if total > u32::MAX as usize / 2 {
            return None;
        }
        for (k, n) in count.iter().enumerate() {
            g.start[k + 1] = g.start[k] + n;
        }
        let mut at: Vec<u32> = g.start[..count.len()].to_vec();
        let mut items = vec![0u32; total];
        for (i, s) in segs.iter().enumerate() {
            g.cover(s, |k| {
                items[at[k] as usize] = i as u32;
                at[k] += 1;
            });
        }
        g.items = items;
        g.segs = segs;
        Some(g)
    }

    fn cell(&self, v: f64, from: f64, n: i64) -> i64 {
        (((v - from) / self.c).floor() as i64).clamp(0, n - 1)
    }

    /// Les cases que le segment traverse, un peu élargies : jamais une de moins.
    fn cover(&self, s: &Seg, mut f: impl FnMut(usize)) {
        let m = self.c * 1e-3;
        let (dx, dy) = (s[2] - s[0], s[3] - s[1]);
        let i0 = self.cell(s[0].min(s[2]) - m, self.x0, self.nx);
        let i1 = self.cell(s[0].max(s[2]) + m, self.x0, self.nx);
        for i in i0..=i1 {
            let (mut lo, mut hi) = (s[1].min(s[3]), s[1].max(s[3]));
            if i1 > i0 && dx != 0.0 {
                let left = self.x0 + i as f64 * self.c - m;
                let right = left + self.c + 2.0 * m;
                let ya = s[1] + ((left - s[0]) / dx).clamp(0.0, 1.0) * dy;
                let yb = s[1] + ((right - s[0]) / dx).clamp(0.0, 1.0) * dy;
                lo = ya.min(yb);
                hi = ya.max(yb);
            }
            for j in self.cell(lo - m, self.y0, self.ny)..=self.cell(hi + m, self.y0, self.ny) {
                f((j * self.nx + i) as usize);
            }
        }
    }

    fn row(&self, j: i64, i0: i64, i1: i64, x: f64, y: f64, best: &mut f64) {
        if j < 0 || j >= self.ny || i0 > i1 {
            return;
        }
        let (a, b) = ((j * self.nx + i0) as usize, (j * self.nx + i1) as usize);
        for &k in &self.items[self.start[a] as usize..self.start[b + 1] as usize] {
            let d = segment_dist(x, y, &self.segs[k as usize]);
            if d < *best {
                *best = d;
            }
        }
    }

    /// La plus petite distance : les cases par anneaux autour du point, tant qu'une autre peut être plus près.
    pub(crate) fn near(&self, x: f64, y: f64) -> f64 {
        let (ci, cj) = (self.cell(x, self.x0, self.nx), self.cell(y, self.y0, self.ny));
        let mut best = f64::INFINITY;
        let mut k = 0i64;
        loop {
            let (i0, i1) = ((ci - k).max(0), (ci + k).min(self.nx - 1));
            self.row(cj - k, i0, i1, x, y, &mut best);
            if k > 0 {
                self.row(cj + k, i0, i1, x, y, &mut best);
                for j in (cj - k + 1).max(0)..=(cj + k - 1).min(self.ny - 1) {
                    if ci - k >= 0 {
                        self.row(j, ci - k, ci - k, x, y, &mut best);
                    }
                    if ci + k < self.nx {
                        self.row(j, ci + k, ci + k, x, y, &mut best);
                    }
                }
            }
            // ce qui n'a pas été vu est au-delà d'un des quatre côtés du carré, là où la grille continue
            let mut free = f64::INFINITY;
            if ci - k > 0 {
                free = free.min(x - (self.x0 + (ci - k) as f64 * self.c));
            }
            if ci + k < self.nx - 1 {
                free = free.min(self.x0 + (ci + k + 1) as f64 * self.c - x);
            }
            if cj - k > 0 {
                free = free.min(y - (self.y0 + (cj - k) as f64 * self.c));
            }
            if cj + k < self.ny - 1 {
                free = free.min(self.y0 + (cj + k + 1) as f64 * self.c - y);
            }
            if best <= free - self.c * 1e-3 || free == f64::INFINITY {
                return best;
            }
            k += 1;
        }
    }
}

/// La distance de chaque point (n, 2) au plus proche des segments (m, 4), en octets ; None : au code Python.
#[pyfunction]
fn usin_near<'py>(py: Python<'py>, points: &Bound<'py, PyAny>, segs: &Bound<'py, PyAny>)
    -> PyResult<Option<Bound<'py, PyBytes>>> {
    let (p, s) = (floats(py, points)?, floats(py, segs)?);
    if p.len() % 2 != 0 || s.len() % 4 != 0 || s.is_empty() || !sane(&p) || !sane(&s) {
        return Ok(None);
    }
    let segs: Vec<Seg> = s.chunks_exact(4).map(|q| [q[0], q[1], q[2], q[3]]).collect();
    let got = gil::run(py, p.len() / 2 + segs.len() > 4096, || {
        let g = Grid::new(segs)?;
        let mut out = vec![0.0f64; p.len() / 2];
        let n = out.len();
        fill(&mut out, 1, n, |k, v| v[0] = g.near(p[2 * k], p[2 * k + 1]));
        Some(raw(&out))
    });
    Ok(got.map(|b| PyBytes::new(py, &b)))
}

// --- points d'une grille dans une région -----------------------------------------------------------------------------

/// Pour chaque point (xs[i], ys[j]) : 1 dans la région, 0 dehors, 2 à demander à shapely (trop près d'un bord). `xy` :
/// les sommets des anneaux à la suite, `ends` : rang d'après le dernier de chacun ; `xs` croissants. Octets (ny × nx).
#[pyfunction]
fn usin_inside<'py>(py: Python<'py>, xy: &Bound<'py, PyAny>, ends: Vec<usize>, xs: &Bound<'py, PyAny>,
    ys: &Bound<'py, PyAny>) -> PyResult<Option<Bound<'py, PyBytes>>> {
    let (v, xs, ys) = (floats(py, xy)?, floats(py, xs)?, floats(py, ys)?);
    let sorted = |a: &[f64]| a.windows(2).all(|w| w[0] < w[1]);
    if v.len() % 2 != 0 || !sane(&v) || !sane(&xs) || !sane(&ys) || !sorted(&xs) || !sorted(&ys) {
        return Ok(None);
    }
    let mut from = 0;
    for &to in &ends {
        if to < from || 2 * to > v.len() {
            return Err(PyValueError::new_err("anneaux : points et rangs ne vont pas ensemble"));
        }
        from = to;
    }
    let out = gil::run(py, true, || {
        let big = v.iter().chain(&xs).chain(&ys).fold(1.0f64, |m, x| m.max(x.abs()));
        let eps = 1e-11 * big;
        // par ligne : les abscisses des bords croisés, et les zones à demander
        let mut cross: Vec<Vec<f64>> = vec![Vec::new(); ys.len()];
        let mut ask: Vec<Vec<(f64, f64)>> = vec![Vec::new(); ys.len()];
        let mut from = 0;
        for &to in &ends {
            for k in from + 1..to {
                let (ax, ay, bx, by) = (v[2 * k - 2], v[2 * k - 1], v[2 * k], v[2 * k + 1]);
                let (lo, hi) = (ay.min(by), ay.max(by));
                let first = ys.partition_point(|&y| y < lo);
                for (j, &y) in ys.iter().enumerate().skip(first) {
                    if y > hi {
                        break;
                    }
                    if ay == by {                        // un bord à plat sur la ligne : tout son long
                        ask[j].push((ax.min(bx) - eps, ax.max(bx) + eps));
                    } else if y == ay || y == by {       // un sommet sur la ligne
                        let x = if y == ay { ax } else { bx };
                        ask[j].push((x - eps, x + eps));
                    }
                    if lo <= y && y < hi {
                        let x = ax + (y - ay) / (by - ay) * (bx - ax);
                        cross[j].push(x);
                        ask[j].push((x - eps, x + eps));
                    }
                }
            }
            from = to;
        }
        let (cross, ask) = (&cross, &ask);
        let mut out = vec![0u8; xs.len() * ys.len()];
        let work = out.len() / 16;
        fill(&mut out, xs.len(), work, |j, row| {
            let mut c = cross[j].clone();
            c.sort_by(f64::total_cmp);
            for (n, &x) in c.iter().enumerate().filter(|(n, _)| n % 2 == 0) {
                let a = xs.partition_point(|&q| q < x);
                let b = c.get(n + 1).map_or(a, |&x2| xs.partition_point(|&q| q < x2));
                row[a..b.max(a)].fill(1);
            }
            for &(x0, x1) in &ask[j] {
                let a = xs.partition_point(|&q| q < x0);
                let b = xs.partition_point(|&q| q <= x1);
                row[a..b.max(a)].fill(2);
            }
        });
        out
    });
    Ok(Some(PyBytes::new(py, &out)))
}

/// Une région et ses côtés rangés par cases, pour y chercher beaucoup de points.
struct Zone {
    grid: Grid,
    /// Les abscisses des côtés que croise la ligne médiane de chaque rangée de cases, croissantes.
    cross: Vec<Vec<f64>>,
    /// Son cadre, un peu élargi : x0, y0, x1, y1.
    frame: [f64; 4],
    eps: f64,
}

impl Zone {
    fn new(segs: Vec<Seg>) -> Option<Self> {
        let mut f = [f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];
        for s in &segs {
            f = [f[0].min(s[0].min(s[2])), f[1].min(s[1].min(s[3])),
                 f[2].max(s[0].max(s[2])), f[3].max(s[1].max(s[3]))];
        }
        let eps = 1e-11 * f.iter().fold(1.0f64, |m, x| m.max(x.abs()));
        let grid = Grid::new(segs)?;
        if eps * 4.0 > grid.c * 1e-3 {                   // (la marge des cases, `Grid::cover`)
            return None;
        }
        let mut cross: Vec<Vec<f64>> = vec![Vec::new(); grid.ny as usize];
        for &[ax, ay, bx, by] in &grid.segs {
            for j in grid.cell(ay.min(by), grid.y0, grid.ny)..=grid.cell(ay.max(by), grid.y0, grid.ny) {
                let y = grid.y0 + (j as f64 + 0.5) * grid.c;
                if (ay > y) != (by > y) {
                    cross[j as usize].push(ax + (y - ay) / (by - ay) * (bx - ax));
                }
            }
        }
        cross.iter_mut().for_each(|c| c.sort_by(f64::total_cmp));
        Some(Zone { grid, cross, frame: [f[0] - eps, f[1] - eps, f[2] + eps, f[3] + eps], eps })
    }

    /// 1 : dans la région ; 0 : dehors ; 2 : trop près d'un bord. La parité des côtés croisés à gauche sur la ligne
    /// médiane de la rangée, puis de là jusqu'au point, tout droit, dans sa case.
    fn at(&self, x: f64, y: f64) -> u8 {
        let (g, eps, f) = (&self.grid, self.eps, &self.frame);
        if !(x >= f[0] && x <= f[2] && y >= f[1] && y <= f[3]) {
            return 0;                                    // (un point à l'infini, ou qui n'en est pas un, aussi)
        }
        let (i, j) = (g.cell(x, g.x0, g.nx), g.cell(y, g.y0, g.ny));
        let cross = &self.cross[j as usize];
        let n = cross.partition_point(|&q| q < x - eps);
        if cross.get(n).is_some_and(|&q| q <= x + eps) {
            return 2;
        }
        let mid = g.y0 + (j as f64 + 0.5) * g.c;
        let mut odd = n % 2 == 1;
        let k = (j * g.nx + i) as usize;
        for &s in &g.items[g.start[k] as usize..g.start[k + 1] as usize] {
            let [ax, ay, bx, by] = g.segs[s as usize];
            if x < ax.min(bx) - eps || x > ax.max(bx) + eps {
                continue;
            }
            let (dx, dy) = (bx - ax, by - ay);
            if y >= ay.min(by) - eps && y <= ay.max(by) + eps
                && (dx * (y - ay) - dy * (x - ax)).abs() <= eps * (dx.abs() + dy.abs()) {
                return 2;
            }
            if (ax > x) != (bx > x) {
                let at = ay + (x - ax) / dx * dy;
                if (at - y).abs() <= eps || (at - mid).abs() <= eps {
                    return 2;
                }
                odd ^= (at > y) != (at > mid);
            }
        }
        odd as u8
    }
}

/// Pour chaque point (n, 2) : 1 dans la région, 0 dehors, 2 à demander à shapely (trop près d'un bord). `xy`, `ends` :
/// les anneaux, comme `usin_inside`. Octets (n) ; None : au code Python.
#[pyfunction]
fn usin_inside_at<'py>(py: Python<'py>, xy: &Bound<'py, PyAny>, ends: Vec<usize>, points: &Bound<'py, PyAny>)
    -> PyResult<Option<Bound<'py, PyBytes>>> {
    let (v, p) = (floats(py, xy)?, floats(py, points)?);
    if v.len() % 2 != 0 || p.len() % 2 != 0 || !sane(&v) {
        return Ok(None);
    }
    let mut segs: Vec<Seg> = Vec::with_capacity(v.len() / 2);
    let mut from = 0;
    for &to in &ends {
        if to < from || 2 * to > v.len() {
            return Err(PyValueError::new_err("anneaux : points et rangs ne vont pas ensemble"));
        }
        segs.extend((from + 1..to).map(|k| [v[2 * k - 2], v[2 * k - 1], v[2 * k], v[2 * k + 1]]));
        from = to;
    }
    if segs.is_empty() {
        return Ok(None);
    }
    let got = gil::run(py, p.len() / 2 + segs.len() > 4096, || {
        let zone = Zone::new(segs)?;
        let mut out = vec![0u8; p.len() / 2];
        let n = out.len();
        fill(&mut out, 1, n, |k, o| o[0] = zone.at(p[2 * k], p[2 * k + 1]));
        Some(out)
    });
    Ok(got.map(|b| PyBytes::new(py, &b)))
}

// --- compensation d'un outil sur une carte ---------------------------------------------------------------------------

/// Les lignes `j0` à `j1` de `advanced.compensate` : `p`, la carte (de largeur `wide`) bordée de `k` cases ; `offs` :
/// (ligne, colonne, profil) de chaque case sous l'outil, dans l'ordre du code Python.
#[pyfunction]
fn usin_compensate<'py>(py: Python<'py>, p: PyBuffer<f64>, k: usize, offs: Vec<(usize, usize, f64)>, j0: usize,
    j1: usize) -> PyResult<Bound<'py, PyBytes>> {
    let shape = p.shape().to_vec();
    if shape.len() != 2 || !p.is_c_contiguous() || shape[0] < 2 * k || shape[1] < 2 * k || j1 > shape[0] - 2 * k
        || j0 > j1 || offs.iter().any(|o| o.0 > 2 * k || o.1 > 2 * k) {
        return Err(PyValueError::new_err("carte : bornes"));
    }
    let (wide, nx) = (shape[1], shape[1] - 2 * k);
    let cells = p.as_slice(py).ok_or_else(|| PyValueError::new_err("carte : float64 attendu"))?;
    // seulement les lignes lues, copiées : le calcul se fait sans le verrou de Python
    let map: Vec<f64> = cells[j0 * wide..(j1 + 2 * k) * wide].iter().map(|c| c.get()).collect();
    let work = (j1 - j0) * nx * offs.len() / 16;
    let out = gil::run(py, work > 4096, || {
        let mut out = vec![f64::NEG_INFINITY; (j1 - j0) * nx];
        fill(&mut out, nx, work, |j, row| {
            for &(dy, dx, prof) in &offs {
                let from = (j + dy) * wide + dx;
                for (t, &h) in row.iter_mut().zip(&map[from..from + nx]) {
                    let v = h - prof;
                    *t = if *t > v { *t } else { v };    // à égalité le second, comme numpy : le signe d'un zéro
                }
            }
        });
        raw(&out)
    });
    Ok(PyBytes::new(py, &out))
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("USIN_API", USIN_API)?;
    m.add_function(wrap_pyfunction!(usin_near, m)?)?;
    m.add_function(wrap_pyfunction!(usin_inside, m)?)?;
    m.add_function(wrap_pyfunction!(usin_inside_at, m)?)?;
    m.add_function(wrap_pyfunction!(usin_compensate, m)?)?;
    Ok(())
}
