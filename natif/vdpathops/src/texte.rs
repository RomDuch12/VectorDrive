//! Textes et contours : ajustement d'une suite de points par des Bézier (`core/fitcurve.py` : Simplifier,
//! Approximation, points minimaux des décalages et des booléens), longueurs de beaucoup de courbes
//! (`core/geom.py` : `batch_lengths`), première place libre d'une plaque en grille (`core/nesting_shape.py` :
//! imbrication selon la forme).
//!
//! Même résultat que le Python au bit près : mêmes opérations flottantes dans le même ordre, sommes par moitiés de
//! numpy refaites ici, `pow` et `hypot` de la bibliothèque C comme lui. Une valeur non finie rend None : l'appelant
//! refait le calcul en Python.

use crate::gil;
use pyo3::buffer::PyBuffer;
use pyo3::prelude::*;
use std::hint::black_box;

/// Version de ce module, lue par `core/texte_native.py`.
pub const TEXTE_API: i32 = 1;
/// Ajustement : à partir de ce nombre de points, le verrou de Python est rendu pendant le calcul.
const GIL_POINTS: usize = 2000;

type P = (f64, f64);

/// `x ** 3` de numpy (`pow` de la bibliothèque C, jamais remplacé par x·x·x).
#[inline]
fn cube(x: f64) -> f64 {
    x.powf(black_box(3.0))
}

/// `np.hypot` (celui de la bibliothèque C)
#[inline]
fn np_hypot(x: f64, y: f64) -> f64 {
    x.hypot(y)
}

// --- ajustement ------------------------------------------------------------------------------------------------------

/// `np.add.reduce` d'un tableau d'un seul tenant (sommes par moitiés).
fn pairwise(a: &[f64]) -> f64 {
    let n = a.len();
    if n < 8 {
        let mut r = 0.0;
        for v in a {
            r += v;
        }
        r
    } else if n <= 128 {
        let mut r = [a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7]];
        let whole = n - n % 8;
        for k in (8..whole).step_by(8) {
            for (j, s) in r.iter_mut().enumerate() {
                *s += a[k + j];
            }
        }
        let mut res = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
        for v in &a[whole..] {
            res += v;
        }
        res
    } else {
        let mut half = n / 2;
        half -= half % 8;
        pairwise(&a[..half]) + pairwise(&a[half..])
    }
}

type Ctrl = [P; 4];

/// Les Bézier passant à `tol` des points (`fitcurve.fit_points`).
struct Fit {
    tol: f64,
    out: Vec<Ctrl>,
    buf: Vec<f64>,
}

#[inline]
fn bez(k: &Ctrl, u: f64) -> P {
    let m = 1.0 - u;
    let (a, b, c, d) = (cube(m), 3.0 * (m * m) * u, 3.0 * m * (u * u), cube(u));
    (a * k[0].0 + b * k[1].0 + c * k[2].0 + d * k[3].0, a * k[0].1 + b * k[1].1 + c * k[2].1 + d * k[3].1)
}

impl Fit {
    fn generate(&mut self, p: &[P], u: &[f64], t0: P, t1: P) -> Ctrl {
        let (p0, p3) = (p[0], p[p.len() - 1]);
        let n = p.len();
        // cinq sommes sur n × 2 valeurs, rangées point après point comme numpy
        self.buf.clear();
        self.buf.resize(10 * n, 0.0);
        let (s00, rest) = self.buf.split_at_mut(2 * n);
        let (s01, rest) = rest.split_at_mut(2 * n);
        let (s11, rest) = rest.split_at_mut(2 * n);
        let (sx0, sx1) = rest.split_at_mut(2 * n);
        for i in 0..n {
            let (uu, m) = (u[i], 1.0 - u[i]);
            let (b0, b1, b2, b3) = (cube(m), 3.0 * (m * m) * uu, 3.0 * m * (uu * uu), cube(uu));
            let (l, r) = (b0 + b1, b2 + b3);
            let a0 = (t0.0 * b1, t0.1 * b1);
            let a1 = (t1.0 * b2, t1.1 * b2);
            let t = (p[i].0 - (p0.0 * l + p3.0 * r), p[i].1 - (p0.1 * l + p3.1 * r));
            s00[2 * i] = a0.0 * a0.0;
            s00[2 * i + 1] = a0.1 * a0.1;
            s01[2 * i] = a0.0 * a1.0;
            s01[2 * i + 1] = a0.1 * a1.1;
            s11[2 * i] = a1.0 * a1.0;
            s11[2 * i + 1] = a1.1 * a1.1;
            sx0[2 * i] = t.0 * a0.0;
            sx0[2 * i + 1] = t.1 * a0.1;
            sx1[2 * i] = t.0 * a1.0;
            sx1[2 * i + 1] = t.1 * a1.1;
        }
        let (c00, c01, c11, x0, x1) = (pairwise(s00), pairwise(s01), pairwise(s11), pairwise(sx0), pairwise(sx1));
        let det = c00 * c11 - c01 * c01;
        let seg = np_hypot(p3.0 - p0.0, p3.1 - p0.1);
        let (mut al, mut ar) = (0.0, 0.0);
        if det.abs() > 1e-18 {
            al = (x0 * c11 - x1 * c01) / det;
            ar = (c00 * x1 - c01 * x0) / det;
        }
        let eps = 1e-6 * seg;
        if al < eps || ar < eps {
            al = seg / 3.0;
            ar = al;
        }
        [p0, (p0.0 + t0.0 * al, p0.1 + t0.1 * al), (p3.0 + t1.0 * ar, p3.1 + t1.1 * ar), p3]
    }

    /// (plus grand écart hors des bouts, son rang) ; None : valeur non finie.
    fn error(p: &[P], k: &Ctrl, u: &[f64]) -> Option<(f64, usize)> {
        let n = p.len();
        let (mut best, mut at) = (f64::NEG_INFINITY, 1);
        for i in 1..n - 1 {
            let q = bez(k, u[i]);
            let d = np_hypot(q.0 - p[i].0, q.1 - p[i].1);
            if !d.is_finite() {
                return None;
            }
            if d > best {
                best = d;
                at = i;
            }
        }
        Some((best, at))
    }

    fn reparam(p: &[P], k: &Ctrl, u: &mut [f64]) {
        let n = p.len();
        let mut last = 0.0;
        for i in 0..n {
            let t = u[i];
            let m = 1.0 - t;
            let b = bez(k, t);
            let q = (b.0 - p[i].0, b.1 - p[i].1);
            let (a0, a1, a2) = (m * m, 2.0 * m * t, t * t);
            let d1 = |g: fn(&P) -> f64| {
                3.0 * (a0 * (g(&k[1]) - g(&k[0])) + a1 * (g(&k[2]) - g(&k[1])) + a2 * (g(&k[3]) - g(&k[2])))
            };
            let d2 = |g: fn(&P) -> f64| {
                6.0 * (m * (g(&k[2]) - 2.0 * g(&k[1]) + g(&k[0])) + t * (g(&k[3]) - 2.0 * g(&k[2]) + g(&k[1])))
            };
            let (q1, q2) = ((d1(|p| p.0), d1(|p| p.1)), (d2(|p| p.0), d2(|p| p.1)));
            let num = q.0 * q1.0 + q.1 * q1.1;
            let den = (q1.0 * q1.0 + q1.1 * q1.1) + (q.0 * q2.0 + q.1 * q2.1);
            let step = if den.abs() > 1e-15 { num / den } else { 0.0 };
            let mut v = t - step;
            if v < 0.0 {
                v = 0.0;
            }
            if v > 1.0 {
                v = 1.0;
            }
            if i == 0 {
                v = 0.0;
            } else if i == n - 1 {
                v = 1.0;
            }
            if v > last {
                last = v;
            }
            u[i] = last;
        }
    }

    fn run(&mut self, p: &[P], t0: P, t1: P, depth: u32) -> Option<()> {
        let n = p.len();
        if n == 2 {
            let d = np_hypot(p[1].0 - p[0].0, p[1].1 - p[0].1) / 3.0;
            self.out.push([p[0], (p[0].0 + t0.0 * d, p[0].1 + t0.1 * d), (p[1].0 + t1.0 * d, p[1].1 + t1.1 * d), p[1]]);
            return Some(());
        }
        if n < 2 {
            return None;
        }
        let mut u = Vec::with_capacity(n);
        u.push(0.0);
        let mut s = 0.0;
        for w in p.windows(2) {
            let d = np_hypot(w[1].0 - w[0].0, w[1].1 - w[0].1);
            s = if u.len() == 1 { d } else { s + d };
            u.push(s);
        }
        if !(s > 0.0 && s.is_finite()) {
            return None;
        }
        for v in u.iter_mut() {
            *v /= s;
        }
        let mut k = self.generate(p, &u, t0, t1);
        let (mut err, mut at) = Fit::error(p, &k, &u)?;
        if err <= self.tol {
            self.out.push(k);
            return Some(());
        }
        if err <= self.tol * 16.0 {
            for _ in 0..12 {
                Fit::reparam(p, &k, &mut u);
                k = self.generate(p, &u, t0, t1);
                (err, at) = Fit::error(p, &k, &u)?;
                if err <= self.tol {
                    self.out.push(k);
                    return Some(());
                }
            }
        }
        let (a, b) = (p[0], p[n - 1]);
        if depth > 40 {
            self.out.push([a, (a.0 + (b.0 - a.0) / 3.0, a.1 + (b.1 - a.1) / 3.0),
                           (b.0 + (a.0 - b.0) / 3.0, b.1 + (a.1 - b.1) / 3.0), b]);
            return Some(());
        }
        let unit = |v: P| {
            let l = np_hypot(v.0, v.1);
            if l > 1e-15 { (v.0 / l, v.1 / l) } else { v }
        };
        let mut tc = unit((p[at - 1].0 - p[at + 1].0, p[at - 1].1 - p[at + 1].1));
        if tc.0 == 0.0 && tc.1 == 0.0 {
            tc = unit((p[at - 1].0 - p[at].0, p[at - 1].1 - p[at].1));
        }
        drop(u);
        self.run(&p[..=at], t0, tc, depth + 1)?;
        self.run(&p[at..], (-tc.0, -tc.1), t1, depth + 1)
    }
}

/// `fitcurve._to_segment` : la cubique est-elle une droite ?
fn is_line(k: &Ctrl, tol: f64) -> bool {
    let ab = (k[3].0 - k[0].0, k[3].1 - k[0].1);
    let l = np_hypot(ab.0, ab.1);
    if !(l > 1e-12) {
        return false;
    }
    let q = [(k[1].0 - k[0].0, k[1].1 - k[0].1), (k[2].0 - k[0].0, k[2].1 - k[0].1)];
    q.iter().all(|q| (ab.0 * q.1 - ab.1 * q.0).abs() / l <= tol * 0.25)
        && q.iter().all(|q| {
            let a = (q.0 * ab.0 + q.1 * ab.1) / (l * l);
            (-1e-9..=1.0 + 1e-9).contains(&a)
        })
}

/// Les segments ajustés aux points (tableau n × 2) : [(droite ?, quatre points)] ; None : à faire en Python.
#[pyfunction]
#[allow(clippy::type_complexity)]
fn fit_segments(
    py: Python<'_>, points: &Bound<'_, PyAny>, t0: P, t1: P, tol: f64,
) -> PyResult<Option<Vec<(bool, P, P, P, P)>>> {
    let buf = PyBuffer::<f64>::get(points)?;
    if buf.dimensions() != 2 || buf.shape()[1] != 2 {
        return Ok(None);
    }
    let v = buf.to_vec(py)?;
    if v.iter().chain(&[t0.0, t0.1, t1.0, t1.1, tol]).any(|x| !x.is_finite() || x.abs() > 1e100) {
        return Ok(None);
    }
    let p: Vec<P> = v.chunks_exact(2).map(|c| (c[0], c[1])).collect();
    Ok(gil::run(py, p.len() >= GIL_POINTS, move || {
        let mut f = Fit { tol, out: Vec::new(), buf: Vec::new() };
        f.run(&p, t0, t1, 0)?;
        if f.out.iter().flatten().any(|q| !(q.0.is_finite() && q.1.is_finite())) {
            return None;
        }
        Some(f.out.iter().map(|k| (is_line(k, tol), k[0], k[1], k[2], k[3])).collect())
    }))
}

// --- longueurs -------------------------------------------------------------------------------------------------

/// Les longueurs de cubiques (tableau n × 8) ou de coniques (n × 7, le poids en dernier) aux points `nodes` et poids
/// `weights` : `geom.batch_lengths`. Une valeur démesurée passe comme dans numpy (l'infini reste l'infini).
#[pyfunction]
fn curve_lengths(
    py: Python<'_>, curves: &Bound<'_, PyAny>, nodes: Vec<f64>, weights: Vec<f64>,
) -> PyResult<Option<Vec<f64>>> {
    let buf = PyBuffer::<f64>::get(curves)?;
    if buf.dimensions() != 2 || !matches!(buf.shape()[1], 7 | 8) || nodes.len() != weights.len() {
        return Ok(None);
    }
    let width = buf.shape()[1];
    let v = buf.to_vec(py)?;
    Ok(Some(gil::run(py, v.len() >= 8 * GIL_POINTS, move || {
        if width == 7 {
            return conic_lengths(&v, &nodes, &weights);
        }
        // les trois poids de chaque point ne dépendent pas de la courbe
        let base: Vec<(f64, f64, f64, f64)> = nodes.iter().zip(&weights).map(|(&t, &w)| {
            let u = 1.0 - t;
            (u * u, 2.0 * u * t, t * t, w)
        }).collect();
        let mut row = vec![0.0; base.len()];
        v.chunks_exact(8).map(|c| {
            let (ax, bx, dx) = (c[2] - c[0], c[4] - c[2], c[6] - c[4]);
            let (ay, by, dy) = (c[3] - c[1], c[5] - c[3], c[7] - c[5]);
            for (r, &(p, q, s, w)) in row.iter_mut().zip(&base) {
                *r = np_hypot(3.0 * (p * ax + q * bx + s * dx), 3.0 * (p * ay + q * by + s * dy)) * w;
            }
            pairwise(&row)
        }).collect()
    })))
}

fn conic_lengths(v: &[f64], nodes: &[f64], weights: &[f64]) -> Vec<f64> {
    let mut row = vec![0.0; nodes.len()];
    v.chunks_exact(7).map(|c| {
        let w = c[6];
        for ((r, &t), &g) in row.iter_mut().zip(nodes).zip(weights) {
            let u = 1.0 - t;
            let (b0, b1, b2) = (u * u, 2.0 * u * t * w, t * t);
            let (e0, e1, e2) = (-2.0 * u, 2.0 * w * (1.0 - 2.0 * t), 2.0 * t);
            let (d, dd) = (b0 + b1 + b2, e0 + e1 + e2);
            let (nx, ny) = (b0 * c[0] + b1 * c[2] + b2 * c[4], b0 * c[1] + b1 * c[3] + b2 * c[5]);
            let (mx, my) = (e0 * c[0] + e1 * c[2] + e2 * c[4], e0 * c[1] + e1 * c[3] + e2 * c[5]);
            *r = np_hypot(mx * d - nx * dd, my * d - ny * dd) / (d * d) * g;
        }
        pairwise(&row)
    }).collect()
}

// --- imbrication selon la forme --------------------------------------------------------------------------------

/// Une grille d'octets (0 : vide) lue d'un tableau numpy à deux dimensions.
fn cells(py: Python<'_>, grid: &Bound<'_, PyAny>) -> PyResult<Option<(usize, usize, Vec<u8>)>> {
    let buf = PyBuffer::<u8>::get(grid)?;
    if buf.dimensions() != 2 {
        return Ok(None);
    }
    let (h, w) = (buf.shape()[0], buf.shape()[1]);
    Ok(if h == 0 || w == 0 { None } else { Some((h, w, buf.to_vec(py)?)) })
}

/// Un objet : par ligne, ses suites de cases pleines [début, longueur[, les plus longues lignes d'abord.
#[pyclass(frozen)]
struct NestMask {
    h: usize,
    w: usize,
    runs: Vec<(usize, usize, usize)>,
}

#[pymethods]
impl NestMask {
    #[staticmethod]
    fn of(py: Python<'_>, grid: &Bound<'_, PyAny>) -> PyResult<Option<NestMask>> {
        let Some((h, w, v)) = cells(py, grid)? else { return Ok(None) };
        let mut runs = Vec::new();
        for (r, row) in v.chunks_exact(w).enumerate() {
            let mut x = 0;
            while x < w {
                if row[x] == 0 {
                    x += 1;
                    continue;
                }
                let start = x;
                while x < w && row[x] != 0 {
                    x += 1;
                }
                runs.push((r, start, x - start));
            }
        }
        runs.sort_by_key(|&(r, x, n)| (std::cmp::Reverse(n), r, x));
        Ok(Some(NestMask { h, w, runs }))
    }
}

/// Une plaque : ses cases occupées, un bit par case, et les mêmes élargies de 2, 4, 8… cases vers la gauche
/// (`levels[k]`, case x : l'une des 2^k cases à partir de x est occupée).
#[pyclass]
struct NestBoard {
    h: usize,
    w: usize,
    words: usize,
    levels: Vec<Vec<u64>>,
}

/// `dst |= src` décalé de `by` cases vers la gauche (la case x reçoit la case x + by).
fn or_shifted(dst: &mut [u64], src: &[u64], by: usize) {
    let (w, b) = (by / 64, by % 64);
    let n = src.len();
    if w >= n {
        return;
    }
    if b == 0 {
        for (d, s) in dst.iter_mut().zip(&src[w..]) {
            *d |= s;
        }
        return;
    }
    for i in 0..n - w {
        let next = if i + w + 1 < n { src[i + w + 1] << (64 - b) } else { 0 };
        if i < dst.len() {
            dst[i] |= src[i + w] >> b | next;
        }
    }
}

#[pymethods]
impl NestBoard {
    #[staticmethod]
    fn of(py: Python<'_>, grid: &Bound<'_, PyAny>) -> PyResult<Option<NestBoard>> {
        let Some((h, w, v)) = cells(py, grid)? else { return Ok(None) };
        let words = w.div_ceil(64);
        let mut bits = vec![0u64; h * words];
        for (r, row) in v.chunks_exact(w).enumerate() {
            for (x, c) in row.iter().enumerate() {
                if *c != 0 {
                    bits[r * words + x / 64] |= 1 << (x % 64);
                }
            }
        }
        Ok(Some(NestBoard { h, w, words, levels: vec![bits] }))
    }

    /// La première place libre (ligne, colonne), du haut vers le bas puis de la gauche vers la droite.
    fn find(&mut self, py: Python<'_>, mask: &NestMask) -> Option<(usize, usize)> {
        if mask.h > self.h || mask.w > self.w {
            return None;
        }
        py.allow_threads(|| self.search(mask))
    }
}

impl NestBoard {
    fn search(&mut self, mask: &NestMask) -> Option<(usize, usize)> {
        let words = self.words;
        let longest = mask.runs.first().map_or(1, |r| r.2);
        while (2usize << (self.levels.len() - 1)) <= longest {
            let by = 1 << (self.levels.len() - 1);
            let mut wide = self.levels[self.levels.len() - 1].clone();
            for (d, s) in wide.chunks_exact_mut(words).zip(self.levels[self.levels.len() - 1].chunks_exact(words)) {
                or_shifted(d, s, by);
            }
            self.levels.push(wide);
        }
        let spots = self.w - mask.w + 1;                 // colonnes possibles : les bits 0 à spots − 1
        let used = spots.div_ceil(64);
        let tail = if spots % 64 == 0 { u64::MAX } else { (1 << (spots % 64)) - 1 };
        let mut hit = vec![0u64; used];
        for r in 0..=self.h - mask.h {
            hit.fill(0);
            let mut full = false;
            for (n, &(i, x, len)) in mask.runs.iter().enumerate() {
                let k = len.ilog2() as usize;
                let at = (r + i) * words;
                let row = &self.levels[k][at..at + words];
                or_shifted(&mut hit, row, x);
                if len > 1 << k {
                    or_shifted(&mut hit, row, x + len - (1 << k));
                }
                if n % 8 == 7 && blocked(&hit, tail) {
                    full = true;
                    break;
                }
            }
            if full || blocked(&hit, tail) {
                continue;
            }
            for (i, v) in hit.iter().enumerate() {
                if *v != u64::MAX {
                    return Some((r, i * 64 + (!v).trailing_zeros() as usize));
                }
            }
        }
        None
    }
}

fn blocked(hit: &[u64], tail: u64) -> bool {
    match hit.split_last() {
        Some((last, rest)) => last & tail == tail && rest.iter().all(|v| *v == u64::MAX),
        None => true,
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("TEXTE_API", TEXTE_API)?;
    m.add_function(wrap_pyfunction!(fit_segments, m)?)?;
    m.add_function(wrap_pyfunction!(curve_lengths, m)?)?;
    m.add_class::<NestMask>()?;
    m.add_class::<NestBoard>()?;
    Ok(())
}
