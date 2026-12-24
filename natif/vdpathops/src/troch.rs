//! Usinage trochoïdal (`cam/trochoidal.py`) : ce que les boucles ont dégagé (distance d'un point au plus proche disque
//! libre, droite dégagée, part libre d'un cercle) et le plus long pas dont l'engagement tient dans l'angle demandé.
//!
//! Même résultat que le code Python, au bit près : mêmes opérations flottantes dans le même ordre, `hypot`, `acos` et
//! `asin` de la bibliothèque C pour ce qui vient de numpy, `vector_norm` de CPython pour `math.hypot`, la distance d'un
//! point à une ligne de GEOS pour ce qui vient de shapely. Les raccourcis ne font que sauter un calcul dont l'issue est
//! sûre (marge très au-dessus des arrondis). Une valeur non finie ou démesurée est rendue au code Python (`None`).

use std::f64::consts::PI;

use pyo3::buffer::PyBuffer;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;

use crate::gil;

/// Version de ces fonctions (lue par `cam/troch_native.py`).
pub const TROCH_API: i32 = 1;

/// Couples point × disque au-delà desquels les distances se calculent sans le verrou de Python.
const FREE_GIL_PAIRS: usize = 4_000_000;
/// Points voisins traités ensemble dans `gap`, segments voisins d'une même boîte dans `Wall`.
const BATCH: usize = 32;
const CHUNK: usize = 16;
/// Au-delà, les marges des raccourcis ne seraient plus sûres.
const HUGE: f64 = 1e7;

fn sane(v: &[f64]) -> bool {
    v.iter().all(|a| a.abs() < HUGE)
}

#[inline]
fn dl_mul(x: f64, y: f64) -> (f64, f64) {
    let z = x * y;
    (z, x.mul_add(y, -z))
}

#[inline]
fn dl_fast_sum(a: f64, b: f64) -> (f64, f64) {
    let x = a + b;
    (x, (a - x) + b)
}

/// `math.hypot(x, y)` de CPython 3.12 et suivants (`vector_norm`), valeurs ordinaires ; NaN sinon : jamais « ça tient ».
fn py_hypot(x: f64, y: f64) -> f64 {
    let (x, y) = (x.abs(), y.abs());
    let max = if y > x { y } else { x };
    if max == 0.0 {
        return 0.0;
    }
    if !(1e-300..1e300).contains(&max) {
        return f64::NAN;
    }
    let e = ((max.to_bits() >> 52) & 0x7ff) as i64 - 1022;
    let scale = f64::from_bits(((1023 - e) as u64) << 52);
    let (mut csum, mut frac1, mut frac2) = (1.0_f64, 0.0_f64, 0.0_f64);
    for v in [x, y] {
        let v = v * scale;
        let (hi, lo) = dl_mul(v, v);
        let (shi, slo) = dl_fast_sum(csum, hi);
        csum = shi;
        frac1 += lo;
        frac2 += slo;
    }
    let mut h = (csum - 1.0 + (frac1 + frac2)).sqrt();
    let (hi, lo) = dl_mul(-h, h);
    let (shi, slo) = dl_fast_sum(csum, hi);
    csum = shi;
    frac1 += lo;
    frac2 += slo;
    let d = csum - 1.0 + (frac1 + frac2);
    h += d / (2.0 * h);
    h / scale
}

/// Pour la sonde de `cam/troch_native.py` : `np.hypot`, `np.arccos` et `np.arcsin` (x borné), `math.hypot`.
#[pyfunction]
fn troch_math(x: f64, y: f64) -> (f64, f64, f64, f64) {
    let c = x.clamp(-1.0, 1.0);
    (x.hypot(y), c.acos(), c.asin(), py_hypot(x, y))
}

// --- disques dégagés-----------------------------------------------------------------------------------------------

/// Un disque où le centre de l'outil est libre.
#[derive(Clone, Copy)]
struct Disc {
    x: f64,
    y: f64,
    r: f64,
}

impl Disc {
    /// Distance du point au disque, comme `np.hypot(…) - r`.
    #[inline]
    fn gap(&self, px: f64, py: f64) -> f64 {
        (px - self.x).hypot(py - self.y) - self.r
    }

    /// `gap ≤ eps` ; la racine n'est calculée que près de la limite.
    #[inline]
    fn holds(&self, px: f64, py: f64, eps: f64) -> bool {
        let (dx, dy, lim) = (px - self.x, py - self.y, self.r + eps);
        let (s, l2) = (dx * dx + dy * dy, lim * lim);
        if lim > 1e-9 {
            if s < l2 * (1.0 - 1e-9) {
                return true;
            }
            if s > l2 * (1.0 + 1e-9) {
                return false;
            }
        }
        self.gap(px, py) <= eps
    }
}

fn floats(py: Python<'_>, o: &Bound<'_, PyAny>) -> PyResult<Vec<f64>> {
    let b = PyBuffer::<f64>::get(o)?;
    if !b.is_c_contiguous() {
        return Err(PyValueError::new_err("tableau float64 contigu attendu"));
    }
    b.to_vec(py)
}

/// Les `n` premiers disques d'un tableau (m, 3) retenus par `keep` ; None : valeur non finie.
fn discs(py: Python<'_>, c: &Bound<'_, PyAny>, n: usize, keep: impl Fn(&Disc) -> bool) -> PyResult<Option<Vec<Disc>>> {
    let b = PyBuffer::<f64>::get(c)?;
    let cells = b.as_slice(py).ok_or_else(|| PyValueError::new_err("disques : tableau contigu attendu"))?;
    if b.dimensions() != 2 || b.shape()[1] != 3 || n > b.shape()[0] {
        return Err(PyValueError::new_err("disques : tableau (n, 3) attendu"));
    }
    let mut out = Vec::new();
    for q in cells[..3 * n].chunks_exact(3) {
        let d = Disc { x: q[0].get(), y: q[1].get(), r: q[2].get() };
        if !sane(&[d.x, d.y, d.r]) {
            return Ok(None);
        }
        if keep(&d) {
            out.push(d);
        }
    }
    Ok(Some(out))
}

/// Boîte (x0, y0, x1, y1) d'une suite de points.
fn bounds(p: &[f64]) -> [f64; 4] {
    p.chunks_exact(2).fold([f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY], |b, q| {
        [b[0].min(q[0]), b[1].min(q[1]), b[2].max(q[0]), b[3].max(q[1])]
    })
}

/// Le disque est-il à moins de `d` de la boîte (même tri que `Clearing.gap`) ?
#[inline]
fn close(c: &Disc, b: &[f64; 4], d: f64) -> bool {
    c.x + c.r >= b[0] - d && c.x - c.r <= b[2] + d && c.y + c.r >= b[1] - d && c.y - c.r <= b[3] + d
}

fn gaps(near: &[Disc], p: &[f64]) -> Vec<f64> {
    let mut out = Vec::with_capacity(p.len() / 2);
    let mut mine: Vec<Disc> = Vec::new();
    for part in p.chunks(2 * BATCH) {
        // du disque à la boîte de ces points : au moins `low`, au plus `low` + sa diagonale
        let b = bounds(part);
        let diag = (b[2] - b[0]).hypot(b[3] - b[1]);
        let low = |c: &Disc| {
            let dx = (b[0] - c.x).max(c.x - b[2]).max(0.0);
            let dy = (b[1] - c.y).max(c.y - b[3]).max(0.0);
            (dx * dx + dy * dy).sqrt() - c.r
        };
        let most = near.iter().map(low).fold(f64::INFINITY, f64::min) + diag + 1e-6;
        mine.clear();
        mine.extend(near.iter().filter(|c| low(c) <= most));
        for q in part.chunks_exact(2) {
            let mut best = f64::INFINITY;
            for c in &mine {
                let (dx, dy, lim) = (q[0] - c.x, q[1] - c.y, best + c.r + 1e-6);
                if lim > 0.0 && dx * dx + dy * dy <= lim * lim {
                    let g = c.gap(q[0], q[1]);
                    if g < best {
                        best = g;
                    }
                }
            }
            out.push(best);
        }
    }
    out
}

/// `Clearing.gap` : distance de chaque point (n, 2) au plus proche disque libre, en octets ; None : au code Python.
#[pyfunction]
fn troch_gap<'py>(
    py: Python<'py>,
    c: &Bound<'py, PyAny>,
    n: usize,
    points: &Bound<'py, PyAny>,
    d: f64,
) -> PyResult<Option<Bound<'py, PyBytes>>> {
    let p = floats(py, points)?;
    if p.is_empty() || p.len() % 2 != 0 || !sane(&p) || !sane(&[d]) {
        return Ok(None);
    }
    let b = bounds(&p);
    let Some(near) = discs(py, c, n, |q| close(q, &b, d))? else { return Ok(None) };
    let out = gil::run(py, near.len().saturating_mul(p.len()) >= 2 * FREE_GIL_PAIRS, || gaps(&near, &p));
    let raw: Vec<u8> = out.iter().flat_map(|v| v.to_ne_bytes()).collect();
    Ok(Some(PyBytes::new(py, &raw)))
}

/// `Clearing.holder` : le disque qui tient le mieux le point (le premier, à égalité) ; None : au code Python.
#[pyfunction]
fn troch_holder(py: Python<'_>, c: &Bound<'_, PyAny>, n: usize, x: f64, y: f64) -> PyResult<Option<usize>> {
    let Some(all) = discs(py, c, n, |_| true)? else { return Ok(None) };
    if all.is_empty() || !sane(&[x, y]) {
        return Ok(None);
    }
    let (mut best, mut at) = (f64::INFINITY, 0);
    for (i, q) in all.iter().enumerate() {
        let (dx, dy, lim) = (q.x - x, q.y - y, best + q.r + 1e-6);
        if lim > 0.0 && dx * dx + dy * dy <= lim * lim {
            let g = dx.hypot(dy) - q.r;
            if g < best {
                (best, at) = (g, i);
            }
        }
    }
    Ok(Some(at))
}

/// `Clearing.free_line` : la droite de `a` à `b`, coupée en `n1` puis en `n2`, est-elle toute dans le dégagé ?
#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn troch_free_line(
    py: Python<'_>,
    c: &Bound<'_, PyAny>,
    n: usize,
    a: (f64, f64),
    b: (f64, f64),
    n1: usize,
    n2: usize,
    d: f64,
    eps: f64,
) -> PyResult<Option<bool>> {
    if !sane(&[a.0, a.1, b.0, b.1, d]) || !(1e-3..HUGE).contains(&d) || n1 == 0 || n2 == 0 || n1.max(n2) > 100_000 {
        return Ok(None);
    }
    let box_ = bounds(&[a.0, a.1, b.0, b.1]);
    let Some(near) = discs(py, c, n, |q| close(q, &box_, d))? else { return Ok(None) };
    let mut last = 0;
    for m in [n1, n2] {
        let step = 1.0 / m as f64; // np.linspace(0, 1, m + 1)
        for i in 0..=m {
            let t = if i == m { 1.0 } else { i as f64 * step };
            let (x, y) = (a.0 * (1.0 - t) + b.0 * t, a.1 * (1.0 - t) + b.1 * t);
            if near.get(last).is_some_and(|q| q.holds(x, y, eps)) {
                continue;
            }
            match near.iter().position(|q| q.holds(x, y, eps)) {
                Some(k) => last = k,
                None => return Ok(Some(false)),
            }
        }
    }
    Ok(Some(true))
}

// --- distance d'un point à des lignes (GEOS) -----------------------------------------------------------------------

struct Line {
    env: [f64; 4],
    pts: Vec<(f64, f64)>,
    boxes: Vec<[f64; 4]>,
}

/// Les lignes dont la distance donne le rayon permis en un point.
#[pyclass(frozen, module = "vdpathops")]
pub struct TrochWall {
    lines: Vec<Line>,
}

#[inline]
fn point_dist(px: f64, py: f64, q: (f64, f64)) -> f64 {
    let (dx, dy) = (px - q.0, py - q.1);
    (dx * dx + dy * dy).sqrt()
}

/// `geos::algorithm::Distance::pointToSegment`.
#[inline]
fn segment_dist(px: f64, py: f64, a: (f64, f64), b: (f64, f64)) -> f64 {
    if a == b {
        return point_dist(px, py, a);
    }
    let (dx, dy) = (b.0 - a.0, b.1 - a.1);
    let len2 = dx * dx + dy * dy;
    let r = ((px - a.0) * dx + (py - a.1) * dy) / len2;
    if r <= 0.0 {
        return point_dist(px, py, a);
    }
    if r >= 1.0 {
        return point_dist(px, py, b);
    }
    let s = ((a.1 - py) * dx - (a.0 - px) * dy) / len2;
    s.abs() * len2.sqrt()
}

#[inline]
fn box_dist2(b: &[f64; 4], x: f64, y: f64) -> f64 {
    let dx = (b[0] - x).max(x - b[2]).max(0.0);
    let dy = (b[1] - y).max(y - b[3]).max(0.0);
    dx * dx + dy * dy
}

impl TrochWall {
    fn dist(&self, x: f64, y: f64) -> f64 {
        let mut min = f64::INFINITY;
        for l in &self.lines {
            if box_dist2(&l.env, x, y).sqrt() > min {
                continue;
            }
            for (k, b) in l.boxes.iter().enumerate() {
                let lim = min + 1e-6; // au-delà, aucun segment de la boîte ne peut être plus près
                if box_dist2(b, x, y) > lim * lim {
                    continue;
                }
                let from = k * CHUNK;
                for w in l.pts[from..(from + CHUNK + 1).min(l.pts.len())].windows(2) {
                    let d = segment_dist(x, y, w[0], w[1]);
                    if d < min {
                        min = d;
                    }
                }
            }
            if min <= 0.0 {
                return min;
            }
        }
        min
    }
}

#[pymethods]
impl TrochWall {
    /// `xy` : coordonnées (n, 2) à la suite ; `ends` : rang d'après le dernier point de chaque ligne.
    #[new]
    fn new(py: Python<'_>, xy: &Bound<'_, PyAny>, ends: Vec<usize>) -> PyResult<Self> {
        let v = floats(py, xy)?;
        if !sane(&v) || v.len() % 2 != 0 {
            return Err(PyValueError::new_err("ligne : coordonnées finies attendues"));
        }
        let all: Vec<(f64, f64)> = v.chunks_exact(2).map(|q| (q[0], q[1])).collect();
        let (mut lines, mut from) = (Vec::new(), 0);
        for to in ends {
            if to < from + 2 || to > all.len() {
                return Err(PyValueError::new_err("ligne : deux points au moins"));
            }
            let pts = all[from..to].to_vec();
            let boxes = (0..pts.len() - 1)
                .step_by(CHUNK)
                .map(|k| bounds(&v[2 * (from + k)..2 * (from + (k + CHUNK + 1).min(pts.len()))]))
                .collect();
            lines.push(Line { env: bounds(&v[2 * from..2 * to]), pts, boxes });
            from = to;
        }
        if lines.is_empty() || from != all.len() {
            return Err(PyValueError::new_err("ligne : points et rangs ne vont pas ensemble"));
        }
        Ok(TrochWall { lines })
    }

    /// Pour la sonde et les essais : `shapely` donne-t-il la même distance ?
    fn distance(&self, x: f64, y: f64) -> f64 {
        self.dist(x, y)
    }

    /// Les distances de points (n, 2), en octets ; None : au code Python.
    fn distances<'py>(&self, py: Python<'py>, points: &Bound<'py, PyAny>) -> PyResult<Option<Bound<'py, PyBytes>>> {
        let p = floats(py, points)?;
        if p.len() % 2 != 0 || !sane(&p) {
            return Ok(None);
        }
        let work = p.len() / 2 * self.lines.iter().map(|l| l.boxes.len()).sum::<usize>();
        let raw: Vec<u8> = gil::run(py, work >= FREE_GIL_PAIRS / 2, || {
            p.chunks_exact(2).flat_map(|q| self.dist(q[0], q[1]).to_ne_bytes()).collect()
        });
        Ok(Some(PyBytes::new(py, &raw)))
    }
}

// --- engagement et pas ---------------------------------------------------------------------------------------------

/// Les tables de `cam/trochoidal.py` : la moitié montante d'une boucle, et les points d'une boucle entière.
#[pyclass(frozen, module = "vdpathops")]
pub struct TrochKernel {
    cos: Vec<f64>,
    sin: Vec<f64>,
    ring: Vec<(f64, f64)>,
}

/// Une boucle déjà faite (rayon `ra`), l'outil (`rr`), et l'angle à tenir ; `q2` : `(ra + rr) ** 2` fait par Python.
struct Bite {
    ra: f64,
    rr: f64,
    q2: f64,
    angle: f64,
    lim: f64,
}

impl Bite {
    fn new(ra: f64, rr: f64, q2: f64, angle: f64) -> Self {
        let half = angle * PI / 180.0 / 2.0;
        Bite { ra, rr, q2, angle, lim: if half < PI { half.cos() } else { -2.0 } }
    }
}

impl TrochKernel {
    /// L'arc engagé (°) au point `i` de la boucle, comme `engagement`.
    #[inline]
    fn arc(&self, b: &Bite, v: f64, r: f64, i: usize) -> f64 {
        let (x, y) = (v + r * self.cos[i], r * self.sin[i]);
        let d = x.hypot(y).max(1e-12);
        let t = if d > b.ra { ((b.q2 - d * d - b.rr * b.rr) / (2.0 * d * b.rr)).clamp(-1.0, 1.0).acos() } else { 0.0 };
        let lean = (v * self.sin[i] / d).clamp(-1.0, 1.0).asin();
        (2.0 * t).min(t + lean) * (180.0 / PI)
    }

    /// `engagement(ra, v, r, R) <= angle` ; `hint` : le point qui dépassait la dernière fois, regardé en premier.
    fn fits(&self, b: &Bite, v: f64, r: f64, hint: &mut usize) -> bool {
        if v + r <= b.ra + 1e-12 {
            return 0.0 <= b.angle;
        }
        if !(self.arc(b, v, r, *hint) <= b.angle) {
            return false;
        }
        for (i, (c, s)) in self.cos.iter().zip(&self.sin).enumerate() {
            let (x, y) = (v + r * c, r * s);
            let d2 = x * x + y * y;
            let w = 2.0 * d2.sqrt().max(1e-12) * b.rr;
            // deux fois l'angle `t` est déjà sous la limite : le reste n'a pas à être calculé
            if (b.q2 - d2 - b.rr * b.rr) / w > b.lim + 1e-9 * (1.0 + b.q2 / w) {
                continue;
            }
            if !(self.arc(b, v, r, i) <= b.angle) {
                *hint = i;
                return false;
            }
        }
        true
    }
}

/// `_largest` : le plus grand v ≤ `most` où ok(v), croissant.
fn largest(most: f64, mut ok: impl FnMut(f64) -> bool) -> f64 {
    if ok(most) {
        return most;
    }
    let (mut lo, mut hi) = (0.0, most);
    for _ in 0..24 {
        let mid = (lo + hi) / 2.0;
        if ok(mid) {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    lo
}

#[pymethods]
impl TrochKernel {
    #[new]
    fn new(cos: Vec<f64>, sin: Vec<f64>, ring_cos: Vec<f64>, ring_sin: Vec<f64>) -> PyResult<Self> {
        if cos.is_empty() || cos.len() != sin.len() || ring_cos.is_empty() || ring_cos.len() != ring_sin.len() {
            return Err(PyValueError::new_err("tables de tailles différentes"));
        }
        Ok(TrochKernel { cos, sin, ring: ring_cos.into_iter().zip(ring_sin).collect() })
    }

    /// Le plus grand `v` ≤ `most` qui tient dans l'angle. `how` : 0 pas entre deux boucles de rayon `ra` (`step_of`),
    /// 1 boucle qui grandit, tangente derrière (`widening`), 2 agrandie sur place (`swell`). None : au code Python.
    fn largest(&self, how: u8, angle: f64, ra: f64, rr: f64, q2: f64, most: f64) -> Option<f64> {
        if !sane(&[angle, ra, rr, q2, most]) || rr <= 0.0 {
            return None;
        }
        let b = Bite::new(ra, rr, q2, angle);
        let (mut h, mut h2) = (0, 0);
        match how {
            0 => Some(largest(most, |v| self.fits(&b, v, ra, &mut h))),
            1 => Some(largest(most, |v| self.fits(&b, v, ra + v, &mut h))),
            2 => Some(largest(most, |g| {
                self.fits(&b, 0.0, ra + g, &mut h) && self.fits(&b, g / 2.0, ra + g / 2.0, &mut h2)
            })),
            _ => None,
        }
    }

    /// Un pas de `Clearing.walk` : la plus longue abscisse de la polyligne `p` (longueurs `seg`, cumulées `cum`) où une
    /// boucle tient après celle de centre `at` et de rayon `ra`. `even` : pas des boucles toutes de même rayon ; sinon
    /// le rayon permis est `base` + `sign` × distance à `wall`, pas sous `least`. None : au code Python.
    #[allow(clippy::too_many_arguments)]
    #[pyo3(signature = (p, seg, cum, done, hi, at, ra, ease, d_tool, angle, rr, q2, even=None, wall=None, base=0.0, sign=1.0, least=f64::NEG_INFINITY))]
    fn step(
        &self,
        py: Python<'_>,
        p: &Bound<'_, PyAny>,
        seg: &Bound<'_, PyAny>,
        cum: &Bound<'_, PyAny>,
        done: f64,
        hi: f64,
        at: (f64, f64),
        ra: f64,
        ease: f64,
        d_tool: f64,
        angle: f64,
        rr: f64,
        q2: f64,
        even: Option<f64>,
        wall: Option<&TrochWall>,
        base: f64,
        sign: f64,
        least: f64,
    ) -> PyResult<Option<f64>> {
        let (pb, sb, cb) = (PyBuffer::<f64>::get(p)?, PyBuffer::<f64>::get(seg)?, PyBuffer::<f64>::get(cum)?);
        let (Some(p), Some(seg), Some(cum)) = (pb.as_slice(py), sb.as_slice(py), cb.as_slice(py)) else {
            return Ok(None);
        };
        let m = seg.len();
        if m == 0 || cum.len() != m + 1 || p.len() != 2 * (m + 1) {
            return Err(PyValueError::new_err("polyligne et longueurs de tailles différentes"));
        }
        if !sane(&[done, hi, at.0, at.1, ra, d_tool, angle, rr, q2, base]) || rr <= 0.0 || !(ease > 0.0) {
            return Ok(None);
        }
        if even.is_none() && wall.is_none() {
            return Ok(None);
        }
        let b = Bite::new(ra, rr, q2, angle);
        let mut hint = 0;
        let mut fits = |v: f64| {
            let k = cum.partition_point(|c| c.get() <= v).saturating_sub(1).min(m - 1);
            let len = seg[k].get();
            let t = if len > 1e-15 { (v - cum[k].get()) / len } else { 0.0 };
            let (x0, y0) = (p[2 * k].get(), p[2 * k + 1].get());
            let x = x0 + (p[2 * k + 2].get() - x0) * t;
            let y = y0 + (p[2 * k + 3].get() - y0) * t;
            let d = py_hypot(x - at.0, y - at.1) / ease;
            let Some(wall) = wall.filter(|_| even.is_none()) else { return even.is_some_and(|e| d <= e) };
            let mut r = base + sign * wall.dist(x, y);
            if r < least {
                r = least;
            }
            let tangent = ra + 0.95 * d;
            if tangent < r {
                r = tangent;
            }
            d <= ra + 0.9 * r + 1e-12 && self.fits(&b, d, r, &mut hint)
        };
        if fits(hi) {
            return Ok(Some(hi));
        }
        let (mut lo, mut hi) = (done, hi);
        for _ in 0..30 {
            let mid = (lo + hi) / 2.0;
            if fits(mid) {
                lo = mid;
            } else {
                hi = mid;
            }
            if hi - lo < 1e-5 * d_tool {
                break;
            }
        }
        Ok(Some(lo))
    }

    /// La part déjà dégagée du cercle de centre (x, y) et de rayon `r` (`Clearing.loop`) : (cas, points libres
    /// d'affilée, dernier, premier) ; cas 0 : tout est libre, 1 : rien ne l'est, 2 : une part. `own` : seulement d'après
    /// ce disque. None : au code Python.
    #[allow(clippy::too_many_arguments)]
    #[pyo3(signature = (c, n, x, y, r, ccw, d, eps, own=None))]
    fn free_run(
        &self,
        py: Python<'_>,
        c: &Bound<'_, PyAny>,
        n: usize,
        x: f64,
        y: f64,
        r: f64,
        ccw: bool,
        d: f64,
        eps: f64,
        own: Option<usize>,
    ) -> PyResult<Option<(u8, usize, usize, usize)>> {
        if !sane(&[x, y, r]) || !(1e-3..HUGE).contains(&d) {
            return Ok(None);
        }
        let pts: Vec<f64> = self.ring.iter().flat_map(|q| [x + r * q.0, y + r * q.1]).collect();
        let free: Vec<bool> = if let Some(i) = own {
            let Some(all) = discs(py, c, n, |_| true)? else { return Ok(None) };
            let Some(q) = all.get(i) else { return Ok(None) };
            pts.chunks_exact(2).map(|p| (p[0] - q.x).hypot(p[1] - q.y) <= q.r + eps).collect()
        } else {
            let b = bounds(&pts);
            let Some(near) = discs(py, c, n, |q| close(q, &b, d))? else { return Ok(None) };
            let mut last = 0;
            pts.chunks_exact(2)
                .map(|p| {
                    if near.get(last).is_some_and(|q| q.holds(p[0], p[1], eps)) {
                        return true;
                    }
                    let found = near.iter().position(|q| q.holds(p[0], p[1], eps));
                    last = found.unwrap_or(last);
                    found.is_some()
                })
                .collect()
        };
        let m = free.len();
        if own.is_none() && free.iter().all(|f| *f) {
            return Ok(Some((0, m, 0, 0)));
        }
        if !free.iter().any(|f| *f) {
            return Ok(Some((1, 0, 0, 0)));
        }
        let order = |k: usize| if ccw { k % m } else { m - 1 - k % m };
        // depuis un point encore dans la matière : la plus longue part libre (la dernière, à égalité)
        let first = (0..m).find(|k| !free[order(*k)]).unwrap_or(0);
        let (mut len, mut from, mut k) = (0, 0, 0);
        while k < m {
            let start = k;
            while k < m && free[order(first + k)] {
                k += 1;
            }
            if k > start && k - start >= len {
                (len, from) = (k - start, start);
            }
            k += 1;
        }
        Ok(Some((2, len, order(first + from + len - 1), order(first + from))))
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("TROCH_API", TROCH_API)?;
    m.add_class::<TrochWall>()?;
    m.add_class::<TrochKernel>()?;
    m.add_function(wrap_pyfunction!(troch_math, m)?)?;
    m.add_function(wrap_pyfunction!(troch_gap, m)?)?;
    m.add_function(wrap_pyfunction!(troch_holder, m)?)?;
    m.add_function(wrap_pyfunction!(troch_free_line, m)?)?;
    Ok(())
}
