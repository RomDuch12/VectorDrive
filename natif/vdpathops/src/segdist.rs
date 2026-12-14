//! Distances de points à un ensemble de segments : le noyau du contrôle du programme relu (`cam/postcheck.py`,
//! `samples` et `deviation`).
//!
//! Repris et adapté de CADCraft (ArtCraft Team and the CADCraft contributors, MIT OR Apache-2.0, employé sous MIT) :
//! - `crates/geom/src/curve.rs`, `Line::param_of`, `Line::closest`, `Line::dist` (l. 25-44) et
//!   `crates/geom/src/vec.rs`, `Vec2::lerp` : la projection d'un point sur un segment, bornée à ses bouts — ici
//!   `near_xy`, en carrés (pas de racine), pour dire si un segment est à moins de `r` d'un point en XY ;
//! - `crates/geom/src/region.rs`, `key` (l. 47-52) : les cases comptées depuis le coin de la boîte englobante (un
//!   dessin loin de l'origine ne sature pas les indices) — ici la grille de recherche `Grid`.
//! Écrit pour VectorDrive : la grille en tableaux (cases, puis segments de chaque case), la recherche par anneaux
//! autour du point, le partage entre les cœurs.
//!
//! Résultat, comparé au code Python (`STRtree.query(..., predicate='dwithin')` de shapely puis numpy) :
//! - `samples` : les mêmes points, au bit près (mêmes opérations que `np.linalg.norm`, `np.ceil`, `np.linspace`) ;
//! - `deviation` : pour chaque point, le plus petit écart 3D aux segments à moins de `r` en XY, calculé par les
//!   mêmes opérations que numpy dans le même ordre (aucune fonction de bibliothèque : +, −, ×, ÷, racine) — même
//!   écart et même point au bit près. Seule différence possible : un segment à `r` exactement (au dernier bit) d'un
//!   point peut être compté ici et pas par GEOS, ou l'inverse ; cela ne joue que pour un point déjà à plus de `r`
//!   de tout le reste, donc un contrôle déjà en défaut (« plus de 1 mm » ou « 1,000 mm »).
//! Un segment plus loin en XY que le meilleur écart 3D trouvé ne peut pas faire mieux (l'écart 3D vaut au moins
//! l'écart XY) : la recherche s'arrête à cet anneau, sans changer le minimum.

use pyo3::buffer::PyBuffer;
use pyo3::exceptions::PyTypeError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;

use crate::gil;

/// Version des fonctions de distance (lue par `cam/segdist_native.py`).
pub const SEGDIST_API: i32 = 1;

/// Au-delà, les carrés débordent ou la grille n'a plus de sens : laissé au code Python.
const LIMIT: f64 = 1e15;
/// Segment plus court : un point (CADCraft, `EPS`).
const EPS: f64 = 1e-9;
/// Cases de la grille au plus.
const MAX_CELLS: f64 = 2.0e6;
/// Borne des indices de case d'un point (bien au-delà de la grille et de ses anneaux).
const FAR: i64 = 1 << 40;
/// Points d'échantillonnage rendus au plus (au-delà : au code Python).
const MAX_OUT: usize = 5_000_000;
/// En dessous, un seul fil.
const PAR_MIN: usize = 20_000;
/// Points + segments en dessous desquels l'écart se calcule sans rendre le verrou de Python (module `gil` : la
/// grille seule coûte jusqu'à 2 ms ; 1 000 points sur 1 000 segments ≈ 3,5 ms).
const GIL_MIN_DEV: usize = 4_096;
/// Segments + points rendus en dessous desquels l'échantillonnage garde le verrou (≈ 30 ns chacun).
const GIL_MIN_SAMPLES: u64 = 100_000;

#[derive(Clone, Copy)]
struct Seg {
    ax: f64,
    ay: f64,
    az: f64,
    dx: f64,
    dy: f64,
    dz: f64,
    /// diviseur de la projection 3D : `np.where(L2 > 0, L2, 1.0)`
    den: f64,
}

impl Seg {
    fn new(a: &[f64], b: &[f64]) -> Seg {
        let (dx, dy, dz) = (b[0] - a[0], b[1] - a[1], b[2] - a[2]);
        let l2 = dx * dx + dy * dy + dz * dz;
        Seg { ax: a[0], ay: a[1], az: a[2], dx, dy, dz, den: if l2 > 0.0 { l2 } else { 1.0 } }
    }

    /// Le segment est-il à moins de `r` du point en XY (`r2` = r²) ? D'après CADCraft `Line::dist` : projection
    /// bornée aux bouts, segment de longueur nulle pris pour un point.
    fn near_xy(&self, px: f64, py: f64, r2: f64) -> bool {
        let l2 = self.dx * self.dx + self.dy * self.dy;
        let t = if l2 <= EPS * EPS { 0.0 } else { ((px - self.ax) * self.dx + (py - self.ay) * self.dy) / l2 };
        let t = t.clamp(0.0, 1.0);
        let (ex, ey) = (self.ax + self.dx * t - px, self.ay + self.dy * t - py);
        ex * ex + ey * ey <= r2
    }

    /// Écart 3D du point au segment, par les opérations de `postcheck.deviation` (numpy) dans le même ordre.
    fn dist3(&self, px: f64, py: f64, pz: f64) -> f64 {
        let num = (px - self.ax) * self.dx + (py - self.ay) * self.dy + (pz - self.az) * self.dz;
        let t = (num / self.den).clamp(0.0, 1.0);
        let (ex, ey, ez) = (px - (self.ax + t * self.dx), py - (self.ay + t * self.dy), pz - (self.az + t * self.dz));
        (ex * ex + ey * ey + ez * ez).sqrt()
    }
}

/// Grille de recherche : les segments de chaque case (cases comptées depuis le coin de la boîte des segments).
struct Grid {
    x0: f64,
    y0: f64,
    c: f64,
    nx: i64,
    ny: i64,
    start: Vec<u32>,
    items: Vec<u32>,
}

impl Grid {
    fn col(&self, x: f64) -> i64 {
        ((x - self.x0) / self.c).floor() as i64
    }

    fn row(&self, y: f64) -> i64 {
        ((y - self.y0) / self.c).floor() as i64
    }

    /// Les cases que le segment traverse (un peu plus larges que nécessaire : jamais une de moins).
    fn cover(&self, s: &Seg, mut f: impl FnMut(usize)) {
        let m = self.c * 1e-3;
        let (bx, by) = (s.ax + s.dx, s.ay + s.dy);
        let i0 = self.col(s.ax.min(bx) - m).clamp(0, self.nx - 1);
        let i1 = self.col(s.ax.max(bx) + m).clamp(0, self.nx - 1);
        for i in i0..=i1 {
            let (mut y0, mut y1) = (s.ay.min(by), s.ay.max(by));
            if s.dx != 0.0 && i1 > i0 {
                // la part du segment dans la colonne
                let xl = self.x0 + i as f64 * self.c - m;
                let xr = self.x0 + (i + 1) as f64 * self.c + m;
                let ta = ((xl - s.ax) / s.dx).clamp(0.0, 1.0);
                let tb = ((xr - s.ax) / s.dx).clamp(0.0, 1.0);
                let (ya, yb) = (s.ay + ta * s.dy, s.ay + tb * s.dy);
                y0 = ya.min(yb);
                y1 = ya.max(yb);
            }
            let j0 = self.row(y0 - m).clamp(0, self.ny - 1);
            let j1 = self.row(y1 + m).clamp(0, self.ny - 1);
            for j in j0..=j1 {
                f((j * self.nx + i) as usize);
            }
        }
    }

    fn build(segs: &[Seg], r: f64) -> Option<Grid> {
        let (mut x0, mut y0, mut x1, mut y1) = (f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY);
        let mut total = 0.0;
        for s in segs {
            let (bx, by) = (s.ax + s.dx, s.ay + s.dy);
            x0 = x0.min(s.ax.min(bx));
            y0 = y0.min(s.ay.min(by));
            x1 = x1.max(s.ax.max(bx));
            y1 = y1.max(s.ay.max(by));
            total += s.dx.abs() + s.dy.abs();
        }
        // case : le huitième du rayon ; plus grande si les segments, mis bout à bout, en rempliraient trop
        let mut c = (r / 8.0).max(total / (4.0 * segs.len() as f64 + 1.0e6));
        // très loin de l'origine, une cote n'est connue qu'à son dernier bit : la case reste bien plus grande que lui
        // (marges de `cover` et de `nearest`)
        c = c.max(1e-11 * x0.abs().max(x1.abs()).max(y0.abs()).max(y1.abs()));
        let (w, h) = (x1 - x0, y1 - y0);
        for _ in 0..64 {
            let cells = ((w / c).floor() + 1.0) * ((h / c).floor() + 1.0);
            if cells <= MAX_CELLS {
                break;
            }
            c *= (cells / MAX_CELLS).sqrt() * 1.01;
        }
        if !c.is_finite() || c <= 0.0 || ((w / c).floor() + 1.0) * ((h / c).floor() + 1.0) > MAX_CELLS {
            return None;
        }
        let (nx, ny) = ((w / c).floor() as i64 + 1, (h / c).floor() as i64 + 1);
        let cells = (nx * ny) as usize;
        let mut g = Grid { x0, y0, c, nx, ny, start: Vec::new(), items: Vec::new() };
        let mut count = vec![0u32; cells]; // un segment compte une fois par case : jamais plus que de segments
        for s in segs {
            g.cover(s, |k| count[k] += 1);
        }
        let mut start = Vec::with_capacity(cells + 1);
        let mut acc = 0u64;
        for n in &count {
            start.push(acc as u32);
            acc += *n as u64;
        }
        // la taille des cases borne déjà ce total (quelques entrées par segment) : garde contre une mémoire démesurée
        if acc > u32::MAX as u64 || acc > 64 * segs.len() as u64 + 16_000_000 {
            return None;
        }
        start.push(acc as u32);
        let mut fill = count;
        fill.copy_from_slice(&start[..cells]);
        g.start = start;
        let mut items = vec![0u32; acc as usize];
        for (id, s) in segs.iter().enumerate() {
            g.cover(s, |k| {
                items[fill[k] as usize] = id as u32;
                fill[k] += 1;
            });
        }
        g.items = items;
        Some(g)
    }

    /// Plus petit écart 3D du point aux segments à moins de `r` en XY (inf : aucun). `seen` : dernier point qui a
    /// vu chaque segment (un segment tient dans plusieurs cases), `id` le rang du point + 1.
    fn nearest(&self, segs: &[Seg], p: &[f64], r: f64, seen: &mut [u32], id: u32) -> f64 {
        let (px, py, pz) = (p[0], p[1], p[2]);
        let r2 = r * r;
        // un point très loin de la grille : case bornée (aucune case à sa portée, pas de débordement d'indice)
        let (ci, cj) = (self.col(px).clamp(-FAR, FAR), self.row(py).clamp(-FAR, FAR));
        let mut best = f64::INFINITY;
        let mut k: i64 = 0;
        loop {
            // toute case de l'anneau k est à (k − 1) cases au moins du point (marge : arrondis, cases élargies)
            let low = if k == 0 { 0.0 } else { (k - 1) as f64 * self.c * (1.0 - 1e-9) - 2e-3 * self.c };
            if low > best.min(r) {
                return best;
            }
            let (i0, i1, j0, j1) = (ci - k, ci + k, cj - k, cj + k);
            for j in j0.max(0)..=j1.min(self.ny - 1) {
                let edge = j == j0 || j == j1;
                let mut i = i0;
                while i <= i1 {
                    if i >= 0 && i < self.nx {
                        let cell = (j * self.nx + i) as usize;
                        for &sid in &self.items[self.start[cell] as usize..self.start[cell + 1] as usize] {
                            let mark = &mut seen[sid as usize];
                            if *mark == id {
                                continue;
                            }
                            *mark = id;
                            let s = &segs[sid as usize];
                            if s.near_xy(px, py, r2) {
                                let d = s.dist3(px, py, pz);
                                if d < best {
                                    best = d;
                                }
                            }
                        }
                    }
                    // rangées du haut et du bas : toutes les cases ; entre les deux : les deux bords
                    i += if edge || k == 0 { 1 } else { 2 * k };
                }
            }
            k += 1; // `low` croît avec k : la boucle finit au plus tard à l'anneau du rayon r
        }
    }
}

/// (plus grand des plus petits écarts, rang du premier point qui l'atteint) pour les points `p[lo..hi]`.
fn worst(g: &Grid, segs: &[Seg], p: &[f64], r: f64, lo: usize, hi: usize) -> (f64, usize) {
    let mut seen = vec![0u32; segs.len()];
    let (mut d, mut at) = (f64::NEG_INFINITY, lo);
    for k in lo..hi {
        let b = g.nearest(segs, &p[3 * k..3 * k + 3], r, &mut seen, (k - lo) as u32 + 1);
        if b > d {
            d = b;
            at = k;
        }
    }
    (d, at)
}

fn deviation(p: &[f64], a: &[f64], b: &[f64], r: f64) -> Option<(f64, usize)> {
    let segs: Vec<Seg> = a.chunks_exact(3).zip(b.chunks_exact(3)).map(|(a, b)| Seg::new(a, b)).collect();
    let n = p.len() / 3;
    if segs.is_empty() || n == 0 || n >= u32::MAX as usize || segs.len() >= u32::MAX as usize {
        return None;
    }
    let g = Grid::build(&segs, r)?;
    let threads = if n < PAR_MIN { 1 } else { std::thread::available_parallelism().map_or(1, |t| t.get()).min(8) };
    let step = n.div_ceil(threads);
    let bounds: Vec<(usize, usize)> =
        (0..threads).map(|t| (t * step, ((t + 1) * step).min(n))).filter(|(lo, hi)| lo < hi).collect();
    let mut parts: Vec<Option<(f64, usize)>> = vec![None; bounds.len()];
    std::thread::scope(|sc| {
        let mut handles = Vec::new();
        for (t, &(lo, hi)) in bounds.iter().enumerate().skip(1) {
            let (g, segs) = (&g, &segs);
            // un fil refusé par le système : sa tranche est faite plus bas par le fil appelant
            if let Ok(h) = std::thread::Builder::new().spawn_scoped(sc, move || worst(g, segs, p, r, lo, hi)) {
                handles.push((t, h));
            }
        }
        parts[0] = Some(worst(&g, &segs, p, r, bounds[0].0, bounds[0].1));
        for (t, h) in handles {
            parts[t] = h.join().ok();
        }
    });
    let (mut d, mut at) = (f64::NEG_INFINITY, 0usize);
    for (t, &(lo, hi)) in bounds.iter().enumerate() {
        let (pd, pk) = match parts[t] {
            Some(v) => v,
            None => worst(&g, &segs, p, r, lo, hi),
        };
        if pd > d {
            d = pd;
            at = pk;
        }
    }
    Some((d, at))
}

/// Le plan de `fill` : intervalles de chaque segment, total des points, un sur `stride` ; None : au code Python.
type Plan = (Vec<u64>, u64, u64);

fn plan(a: &[f64], b: &[f64], step: f64, max_points: usize) -> Option<Plan> {
    let mut counts: Vec<u64> = Vec::with_capacity(a.len() / 3);
    let mut total: u64 = 0;
    for (a, b) in a.chunks_exact(3).zip(b.chunks_exact(3)) {
        let (dx, dy, dz) = (b[0] - a[0], b[1] - a[1], b[2] - a[2]);
        let q = ((dx * dx + dy * dy + dz * dz).sqrt() / step).ceil();
        if !(q <= 1.0e9) {
            return None;
        }
        let k = if q < 1.0 { 1 } else { q as u64 };
        counts.push(k);
        total += k + 1;
    }
    let stride = if total as usize > max_points { (total as f64 / max_points as f64).ceil() as u64 } else { 1 };
    if stride == 0 || (total / stride) as usize > MAX_OUT {
        return None;
    }
    Some((counts, total, stride))
}

/// Points tous les `step` le long des segments, bouts compris (`postcheck.samples`), un sur k au-delà de `max_points`.
fn fill(a: &[f64], b: &[f64], counts: &[u64], total: u64, stride: u64) -> Vec<f64> {
    let mut out = Vec::with_capacity(3 * (total / stride + 1) as usize);
    let mut rank: u64 = 0;
    for ((a, b), &k) in a.chunks_exact(3).zip(b.chunks_exact(3)).zip(counts) {
        // np.linspace(0, 1, k + 1) : j × (1 / k), le dernier à 1
        let inv = 1.0 / k as f64;
        let mut j = (stride - rank % stride) % stride;
        while j <= k {
            let t = if j == k { 1.0 } else { j as f64 * inv + 0.0 };
            for c in 0..3 {
                out.push(a[c] + (b[c] - a[c]) * t);
            }
            j += stride;
        }
        rank += k + 1;
    }
    out
}

/// Tableau numpy float64 (n, 3) contigu ; None hors du domaine sûr.
fn rows3(obj: &Bound<'_, PyAny>) -> PyResult<Option<Vec<f64>>> {
    let b = PyBuffer::<f64>::get(obj).map_err(|_| PyTypeError::new_err("tableau float64 (n, 3) attendu"))?;
    if b.dimensions() != 2 || b.shape()[1] != 3 || !b.is_c_contiguous() {
        return Err(PyTypeError::new_err("tableau float64 (n, 3) contigu attendu"));
    }
    let v: Vec<f64> = b.to_vec(obj.py())?;
    if v.iter().all(|x| x.is_finite() && x.abs() <= LIMIT) {
        Ok(Some(v))
    } else {
        Ok(None)
    }
}

/// `postcheck.deviation` : (plus grand écart 3D des points aux segments, rang du point le plus loin) ; un point à
/// plus de `r` de tout segment en XY compte pour l'infini. None : pas traité (au code Python).
#[pyfunction]
fn segdist_deviation(
    py: Python<'_>,
    pts: &Bound<'_, PyAny>,
    a: &Bound<'_, PyAny>,
    b: &Bound<'_, PyAny>,
    r: f64,
) -> PyResult<Option<(f64, usize)>> {
    let (Some(p), Some(a), Some(b)) = (rows3(pts)?, rows3(a)?, rows3(b)?) else {
        return Ok(None);
    };
    if a.len() != b.len() || !(1e-6..=1e6).contains(&r) {
        return Ok(None);
    }
    let free = (p.len() + a.len()) / 3 >= GIL_MIN_DEV;
    Ok(gil::run(py, free, move || deviation(&p, &a, &b, r)))
}

/// `postcheck.samples` : les points (n, 3) en octets float64 ; None : pas traité (au code Python).
#[pyfunction]
fn segdist_samples<'py>(
    py: Python<'py>,
    a: &Bound<'py, PyAny>,
    b: &Bound<'py, PyAny>,
    step: f64,
    max_points: usize,
) -> PyResult<Option<Bound<'py, PyBytes>>> {
    let (Some(a), Some(b)) = (rows3(a)?, rows3(b)?) else {
        return Ok(None);
    };
    if a.len() != b.len() || !(step > 0.0 && step.is_finite()) || max_points == 0 {
        return Ok(None);
    }
    let Some((counts, total, stride)) = plan(&a, &b, step, max_points) else {
        return Ok(None);
    };
    let free = (counts.len() as u64).saturating_add(total / stride) >= GIL_MIN_SAMPLES;
    let out = gil::run(py, free, move || fill(&a, &b, &counts, total, stride));
    let mut raw = Vec::with_capacity(out.len() * 8);
    for v in &out {
        raw.extend_from_slice(&v.to_ne_bytes());
    }
    Ok(Some(PyBytes::new(py, &raw)))
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("SEGDIST_API", SEGDIST_API)?;
    m.add_function(wrap_pyfunction!(segdist_deviation, m)?)?;
    m.add_function(wrap_pyfunction!(segdist_samples, m)?)?;
    Ok(())
}
