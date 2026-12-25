//! La 3D et les images (`core/vol_native.py`) : tris des maillages (sommets confondus, arêtes partagées, morceaux),
//! cartes de hauteurs, distance d'un point à une surface, lecture d'un STEP (entités, B-splines, bords des faces),
//! vectorisation d'une image (contours, trait central, ajustement de courbes), retouches d'une carte de relief.
//!
//! Même résultat que le code Python, au bit près : mêmes opérations flottantes dans le même ordre, sommes par paquets
//! de numpy (`pairwise`), `pow` et `hypot` de la bibliothèque C pour ce qui vient de numpy, `vector_norm` de CPython
//! pour `math.hypot`. Les raccourcis ne sautent qu'un calcul dont l'issue est sûre. Une entrée hors de l'ordinaire
//! (valeur non finie, démesurée) est rendue au code Python (`None`).

use std::collections::HashMap;
use std::hint::black_box;

use pyo3::buffer::{Element, PyBuffer};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyDict, PyList, PyString, PyTuple};

use crate::gil;

/// Version de ces fonctions (lue par `core/vol_native.py`).
pub const VOL_API: i32 = 1;

/// Éléments au-delà desquels un calcul rend le verrou de Python.
const FREE_GIL: usize = 60_000;
/// Au-delà, les marges des raccourcis ne seraient plus sûres.
const HUGE: f64 = 1e9;

type Out<'py> = Bound<'py, PyBytes>;

// --- tampons -------------------------------------------------------------------------------------------------------

fn read<T: Element>(py: Python<'_>, o: &Bound<'_, PyAny>, width: usize) -> PyResult<Vec<T>> {
    let b = PyBuffer::<T>::get(o)?;
    if !b.is_c_contiguous() || b.item_count() % width != 0 {
        return Err(PyValueError::new_err("tableau contigu attendu"));
    }
    b.to_vec(py)
}

/// Des nombres ordinaires (finis, pas démesurés), ou None.
fn floats(py: Python<'_>, o: &Bound<'_, PyAny>, width: usize) -> PyResult<Option<Vec<f64>>> {
    let v = read::<f64>(py, o, width)?;
    Ok(if v.iter().all(|a| a.abs() < HUGE) { Some(v) } else { None })
}

fn bytes_f64<'py>(py: Python<'py>, v: &[f64]) -> PyResult<Out<'py>> {
    PyBytes::new_with(py, 8 * v.len(), |b| {
        b.chunks_exact_mut(8).zip(v).for_each(|(c, x)| c.copy_from_slice(&x.to_ne_bytes()));
        Ok(())
    })
}

fn bytes_i64<'py>(py: Python<'py>, v: &[i64]) -> PyResult<Out<'py>> {
    PyBytes::new_with(py, 8 * v.len(), |b| {
        b.chunks_exact_mut(8).zip(v).for_each(|(c, x)| c.copy_from_slice(&x.to_ne_bytes()));
        Ok(())
    })
}

fn threads(work: usize, one: usize) -> usize {
    let cores = std::thread::available_parallelism().map_or(1, |n| n.get());
    (work / one.max(1)).clamp(1, cores.min(8))
}

// --- calcul comme numpy et CPython ---------------------------------------------------------------------------------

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

/// `math.hypot(x, y)` de CPython 3.12 et suivants (`vector_norm`), valeurs ordinaires ; NaN sinon.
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

#[inline]
fn cube(x: f64) -> f64 {
    x.powf(black_box(3.0))
}

/// La somme de numpy (`DOUBLE_pairwise_sum`) de f(0) … f(n - 1).
fn pairwise(from: usize, n: usize, f: &impl Fn(usize) -> f64) -> f64 {
    if n < 8 {
        return (from..from + n).fold(0.0, |s, i| s + f(i));
    }
    if n <= 128 {
        let mut r = [0.0; 8];
        (0..8).for_each(|k| r[k] = f(from + k));
        let mut i = 8;
        while i < n - n % 8 {
            (0..8).for_each(|k| r[k] += f(from + i + k));
            i += 8;
        }
        let mut s = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
        while i < n {
            s += f(from + i);
            i += 1;
        }
        return s;
    }
    let mut h = n / 2;
    h -= h % 8;
    pairwise(from, h, f) + pairwise(from + h, n - h, f)
}

/// Pour la sonde de `core/vol_native.py` : `np.power(x, 3)`, `np.hypot`, `math.hypot`.
#[pyfunction]
fn vol_math(x: f64, y: f64) -> (f64, f64, f64) {
    (cube(x), x.hypot(y), py_hypot(x, y))
}

/// Pour la sonde : la somme de numpy d'un tableau.
#[pyfunction]
fn vol_sum(py: Python<'_>, a: &Bound<'_, PyAny>) -> PyResult<f64> {
    let v = read::<f64>(py, a, 1)?;
    Ok(pairwise(0, v.len(), &|i| v[i]))
}

// --- tris des maillages --------------------------------------------------------------------------------------------

/// Tri stable par clé (base 65 536 ; les chiffres tous égaux sont sautés) : les rangs, dans l'ordre des clés.
fn radix(keys: &[u64]) -> Vec<u32> {
    let n = keys.len();
    let mut a: Vec<(u64, u32)> = keys.iter().enumerate().map(|(i, &k)| (k, i as u32)).collect();
    if n < 4096 {
        a.sort_unstable();
        return a.into_iter().map(|p| p.1).collect();
    }
    let (or, and) = keys.iter().fold((0u64, !0u64), |(o, a), k| (o | k, a & k));
    let mut b = vec![(0u64, 0u32); n];
    for d in 0..6 {
        let shift = 11 * d;
        if ((or ^ and) >> shift) & 0x7ff == 0 {
            continue;
        }
        let mut at = [0usize; 2048];
        a.iter().for_each(|p| at[((p.0 >> shift) & 0x7ff) as usize] += 1);
        let mut s = 0;
        at.iter_mut().for_each(|c| s += std::mem::replace(c, s));
        for p in &a {
            let k = ((p.0 >> shift) & 0x7ff) as usize;
            b[at[k]] = *p;
            at[k] += 1;
        }
        std::mem::swap(&mut a, &mut b);
    }
    a.into_iter().map(|p| p.1).collect()
}

/// `np.unique(codes, return_index=True, return_inverse=True)` d'entiers ≥ 0 : (premiers rangs, inverse).
#[pyfunction]
fn vol_unique<'py>(py: Python<'py>, codes: &Bound<'py, PyAny>) -> PyResult<Option<(Out<'py>, Out<'py>)>> {
    let c = read::<i64>(py, codes, 1)?;
    if c.len() >= u32::MAX as usize || c.iter().any(|&k| k < 0) {
        return Ok(None);
    }
    let (first, inv) = gil::run(py, c.len() > FREE_GIL, || {
        let k: Vec<u64> = c.iter().map(|&k| k as u64).collect();
        let order = radix(&k);
        let (mut first, mut inv) = (Vec::new(), vec![0i64; k.len()]);
        let mut last = None;
        for &i in &order {
            if last != Some(k[i as usize]) {
                last = Some(k[i as usize]);
                first.push(i64::from(i));
            }
            inv[i as usize] = first.len() as i64 - 1;
        }
        (first, inv)
    });
    Ok(Some((bytes_i64(py, &first)?, bytes_i64(py, &inv)?)))
}

/// Les arêtes des triangles (sommets idx (n, 3)) dans l'ordre 01…, 12…, 20… : leurs rangs triés par (plus petit
/// sommet, plus grand), stables (`np.lexsort`), et le début de chaque groupe d'arêtes identiques.
#[pyfunction]
fn vol_edges<'py>(py: Python<'py>, idx: &Bound<'py, PyAny>) -> PyResult<Option<(Out<'py>, Out<'py>)>> {
    let v = read::<i64>(py, idx, 3)?;
    let n = v.len() / 3;
    let Some(&top) = v.iter().max() else { return Ok(None) };
    if n >= (u32::MAX / 3) as usize || top >= 1 << 32 || v.iter().any(|&k| k < 0) {
        return Ok(None);
    }
    let (order, starts) = gil::run(py, n > FREE_GIL / 3, || {
        let bits = 64 - (top as u64).leading_zeros();
        let mut key = Vec::with_capacity(3 * n);
        for (p, q) in [(0, 1), (1, 2), (2, 0)] {
            key.extend(v.chunks_exact(3).map(|t| {
                let (a, b) = (t[p] as u64, t[q] as u64);
                a.min(b) << bits | a.max(b)
            }));
        }
        let order = radix(&key);
        let mut starts = Vec::new();
        for (i, &e) in order.iter().enumerate() {
            if i == 0 || key[order[i - 1] as usize] != key[e as usize] {
                starts.push(i as i64);
            }
        }
        (order.into_iter().map(i64::from).collect::<Vec<_>>(), starts)
    });
    Ok(Some((bytes_i64(py, &order)?, bytes_i64(py, &starts)?)))
}

/// Morceaux d'un graphe à n sommets, liens (a, b) : le plus petit sommet de son morceau, pour chaque sommet.
#[pyfunction]
fn vol_components<'py>(
    py: Python<'py>,
    n: usize,
    a: &Bound<'py, PyAny>,
    b: &Bound<'py, PyAny>,
) -> PyResult<Option<Out<'py>>> {
    let (a, b) = (read::<i64>(py, a, 1)?, read::<i64>(py, b, 1)?);
    if a.len() != b.len() || n >= u32::MAX as usize || a.iter().chain(&b).any(|&k| k < 0 || k as usize >= n) {
        return Ok(None);
    }
    let lab = gil::run(py, n > FREE_GIL, || {
        let mut up: Vec<u32> = (0..n as u32).collect();
        fn root(up: &mut [u32], mut i: u32) -> u32 {
            while up[i as usize] != i {
                up[i as usize] = up[up[i as usize] as usize];
                i = up[i as usize];
            }
            i
        }
        for (&p, &q) in a.iter().zip(&b) {
            let (p, q) = (root(&mut up, p as u32), root(&mut up, q as u32));
            up[p.max(q) as usize] = p.min(q);
        }
        (0..n as u32).map(|i| i64::from(root(&mut up, i))).collect::<Vec<_>>()
    });
    Ok(Some(bytes_i64(py, &lab)?))
}

// --- cartes de hauteurs --------------------------------------------------------------------------------------------

/// Un triangle vu de dessus, prêt pour une carte : nœuds j0..=j1 (colonnes), i0..=i1 (lignes), sommets.
struct Tile {
    j0: usize,
    j1: usize,
    i0: usize,
    i1: usize,
    t: [f64; 9],
    det: f64,
}

/// Hauteurs des triangles dans les lignes `rows` de la carte (nx colonnes) ; `x` et `y` : la place des nœuds.
fn raster(
    tiles: &[Tile],
    h: &mut [f64],
    top: usize,
    nx: usize,
    res: f64,
    x: impl Fn(usize) -> f64,
    y: impl Fn(usize) -> f64,
) {
    let rows = h.len() / nx;
    for k in tiles {
        let [ax, ay, az, bx, by, bz, cx, cy, cz] = k.t;
        let (a1, b1, a2, b2) = (by - cy, cx - bx, cy - ay, ax - cx);
        for i in k.i0.max(top)..=k.i1.min((top + rows).wrapping_sub(1)) {
            let dy = y(i) - cy;
            // les nœuds de cette ligne qui peuvent être dans le triangle : chaque part est une droite en x
            let (mut lo, mut hi) = (k.j0 as f64, k.j1 as f64);
            let x_lo = x(k.j0);
            for (a, b, whole) in [(a1, b1, 0.0), (a2, b2, 0.0), (-a1 - a2, -b1 - b2, 1.0)] {
                let slope = a * res / k.det;
                let first = (a * (x_lo - cx) + b * dy) / k.det + whole;
                let sum = (a * (x_lo - cx)).abs() + (a * res * (k.j1 - k.j0) as f64).abs() + (b * dy).abs();
                let big = sum / k.det.abs();
                let slack = 1e-9 + 1e-12 * (big + 1.0);
                if slope.abs() <= 1e-13 * (big + 1.0) {
                    if first < -slack - slope.abs() * (k.j1 - k.j0 + 1) as f64 {
                        hi = -1.0;
                    }
                    continue;
                }
                let at = k.j0 as f64 + (-slack - first) / slope;
                if slope > 0.0 {
                    lo = lo.max(at.floor() - 2.0);
                } else {
                    hi = hi.min(at.ceil() + 2.0);
                }
            }
            if hi < lo {
                continue;
            }
            let row = &mut h[(i - top) * nx..(i - top + 1) * nx];
            for j in (lo as usize).max(k.j0)..=(hi as usize).min(k.j1) {
                let dx = x(j) - cx;
                let l1 = (a1 * dx + b1 * dy) / k.det;
                let l2 = (a2 * dx + b2 * dy) / k.det;
                let l3 = 1.0 - l1 - l2;
                if l1 >= -1e-9 && l2 >= -1e-9 && l3 >= -1e-9 {
                    let z = l1 * az + l2 * bz + l3 * cz;
                    if z > row[j] {
                        row[j] = z;
                    }
                }
            }
        }
    }
}

fn bands(
    tiles: &[Tile],
    ny: usize,
    nx: usize,
    res: f64,
    x: impl Fn(usize) -> f64 + Copy + Sync,
    y: impl Fn(usize) -> f64 + Copy + Sync,
) -> Vec<f64> {
    let mut h = vec![f64::NEG_INFINITY; ny * nx];
    let work: usize = tiles.iter().map(|k| (k.i1 - k.i0 + 1) * (8 + (k.j1 - k.j0) / 3)).sum();
    let n = threads(work, 300_000).min(ny.max(1));
    if n < 2 {
        raster(tiles, &mut h, 0, nx, res, x, y);
        return h;
    }
    // des bandes fines, prises tour à tour : le travail est rarement égal d'un bord à l'autre
    let size = ny.div_ceil(4 * n);
    let todo = std::sync::Mutex::new(h.chunks_mut(size * nx).enumerate());
    std::thread::scope(|s| {
        for _ in 0..n {
            s.spawn(|| loop {
                let next = todo.lock().map(|mut t| t.next());
                let Ok(Some((k, part))) = next else { break };
                raster(tiles, part, k * size, nx, res, x, y);
            });
        }
    });
    h
}

fn grid(nx: usize, ny: usize, tris: &[f64], res: f64) -> bool {
    nx > 0 && ny > 0 && nx.saturating_mul(ny) <= 1 << 28 && !tris.is_empty() && res > 1e-9
}

/// `solids.heights` : la carte (ny × nx) des triangles (n, 3, 3) déjà choisis, −inf ailleurs.
#[pyfunction]
fn vol_heights<'py>(
    py: Python<'py>,
    tris: &Bound<'py, PyAny>,
    x0: f64,
    y1: f64,
    res: f64,
    nx: usize,
    ny: usize,
) -> PyResult<Option<Out<'py>>> {
    let Some(t) = floats(py, tris, 9)? else { return Ok(None) };
    if !grid(nx, ny, &t, res) || x0.abs() >= HUGE || y1.abs() >= HUGE {
        return Ok(None);
    }
    let h = py.allow_threads(|| {
        let mut tiles = Vec::with_capacity(t.len() / 9);
        for q in t.chunks_exact(9) {
            let [ax, ay, _, bx, by, _, cx, cy, _] = *q else { continue };
            let int = |v: f64| v.trunc() as i64;             // int() de Python
            let j0 = int((ax.min(bx).min(cx) - x0) / res - 0.5).max(0);
            let j1 = (int((ax.max(bx).max(cx) - x0) / res - 0.5) + 1).min(nx as i64 - 1);
            let i0 = int((y1 - ay.max(by).max(cy)) / res - 0.5).max(0);
            let i1 = (int((y1 - ay.min(by).min(cy)) / res - 0.5) + 1).min(ny as i64 - 1);
            let det = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy);
            if j1 < j0 || i1 < i0 || det.abs() < 1e-18 {
                continue;
            }
            tiles.push(Tile { j0: j0 as usize, j1: j1 as usize, i0: i0 as usize, i1: i1 as usize,
                              t: q.try_into().unwrap_or([0.0; 9]), det });
        }
        bands(&tiles, ny, nx, res, |j| x0 + (j as f64 + 0.5) * res, |i| y1 - (i as f64 + 0.5) * res)
    });
    Ok(Some(bytes_f64(py, &h)?))
}

/// `cam.advanced.heightmap_from_triangles` : la plus haute face en chaque nœud (ny × nx), −inf hors de la pièce.
#[pyfunction]
fn vol_heightmap<'py>(
    py: Python<'py>,
    tris: &Bound<'py, PyAny>,
    x0: f64,
    y0: f64,
    nx: usize,
    ny: usize,
    res: f64,
) -> PyResult<Option<Out<'py>>> {
    let Some(t) = floats(py, tris, 9)? else { return Ok(None) };
    if !grid(nx, ny, &t, res) || x0.abs() >= HUGE || y0.abs() >= HUGE {
        return Ok(None);
    }
    let h = py.allow_threads(|| {
        let mut tiles = Vec::with_capacity(t.len() / 9);
        for q in t.chunks_exact(9) {
            let [ax, ay, _, bx, by, _, cx, cy, _] = *q else { continue };
            let j0 = (((ax.min(bx).min(cx) - x0) / res).floor() as i64).max(0);
            let j1 = (((ax.max(bx).max(cx) - x0) / res).ceil() as i64).min(nx as i64 - 1);
            let i0 = (((ay.min(by).min(cy) - y0) / res).floor() as i64).max(0);
            let i1 = (((ay.max(by).max(cy) - y0) / res).ceil() as i64).min(ny as i64 - 1);
            let det = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy);
            if j1 < j0 || i1 < i0 || det.abs() < 1e-12 {
                continue;
            }
            tiles.push(Tile { j0: j0 as usize, j1: j1 as usize, i0: i0 as usize, i1: i1 as usize,
                              t: q.try_into().unwrap_or([0.0; 9]), det });
        }
        bands(&tiles, ny, nx, res, |j| x0 + j as f64 * res, |i| y0 + i as f64 * res)
    });
    Ok(Some(bytes_f64(py, &h)?))
}

// --- distance à une surface ----------------------------------------------------------------------------------------

type V3 = [f64; 3];

#[inline]
fn sub(a: V3, b: V3) -> V3 {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}

#[inline]
fn dot(a: V3, b: V3) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

#[inline]
fn ratio(num: f64, den: f64) -> f64 {
    if den.abs() > 1e-300 { num / den } else { 0.0 }
}

/// `solids._closest_on_triangles` : le point du triangle le plus proche de p.
#[inline]
fn closest(p: V3, t: &[V3; 3]) -> V3 {
    let [a, b, c] = *t;
    let (ab, ac) = (sub(b, a), sub(c, a));
    let (ap, bp, cp) = (sub(p, a), sub(p, b), sub(p, c));
    let (d1, d2, d3, d4, d5, d6) = (dot(ab, ap), dot(ac, ap), dot(ab, bp), dot(ac, bp), dot(ab, cp), dot(ac, cp));
    let along = |o: V3, d: V3, k: f64| [o[0] + d[0] * k, o[1] + d[1] * k, o[2] + d[2] * k];
    if d1 <= 0.0 && d2 <= 0.0 {
        return a;
    }
    if d3 >= 0.0 && d4 <= d3 {
        return b;
    }
    let vc = d1 * d4 - d3 * d2;
    if vc <= 0.0 && d1 >= 0.0 && d3 <= 0.0 {
        return along(a, ab, ratio(d1, d1 - d3));
    }
    if d6 >= 0.0 && d5 <= d6 {
        return c;
    }
    let vb = d5 * d2 - d1 * d6;
    if vb <= 0.0 && d2 >= 0.0 && d6 <= 0.0 {
        return along(a, ac, ratio(d2, d2 - d6));
    }
    let va = d3 * d6 - d5 * d4;
    if va <= 0.0 && d4 - d3 >= 0.0 && d5 - d6 >= 0.0 {
        return along(b, sub(c, b), ratio(d4 - d3, (d4 - d3) + (d5 - d6)));
    }
    let den = va + vb + vc;
    along(along(a, ab, ratio(vb, den)), ac, ratio(vc, den))
}

#[derive(Clone, Copy)]
struct Boxed {
    lo: V3,
    hi: V3,
}

impl Boxed {
    const NONE: Boxed = Boxed { lo: [f64::INFINITY; 3], hi: [f64::NEG_INFINITY; 3] };

    fn add(&mut self, o: &Boxed) {
        for k in 0..3 {
            self.lo[k] = self.lo[k].min(o.lo[k]);
            self.hi[k] = self.hi[k].max(o.hi[k]);
        }
    }

    /// Carré de l'écart du point à la boîte.
    #[inline]
    fn gap2(&self, p: V3) -> f64 {
        (0..3).map(|k| (self.lo[k] - p[k]).max(p[k] - self.hi[k]).max(0.0)).map(|d| d * d).sum()
    }

    /// Même tri que Python : la boîte du triangle touche celle du paquet.
    #[inline]
    fn meets(&self, lo: V3, hi: V3) -> bool {
        (0..3).all(|k| self.hi[k] >= lo[k] && self.lo[k] <= hi[k])
    }
}

/// Arbre de boîtes : un nœud est une feuille (`count` > 0, triangles `at`..) ou deux fils (`at`, `at` + 1).
struct Node {
    b: Boxed,
    at: u32,
    count: u32,
}

struct Tree {
    nodes: Vec<Node>,
    ids: Vec<u32>,
    boxes: Vec<Boxed>,
    /// triangles très effilés, dont le point calculé peut tomber hors du triangle : jamais écartés par l'arbre
    odd: Vec<u32>,
}

const LEAF: usize = 6;

impl Tree {
    fn new(tris: &[[V3; 3]]) -> Tree {
        let boxes: Vec<Boxed> = tris.iter().map(|t| {
            let mut b = Boxed::NONE;
            t.iter().for_each(|p| b.add(&Boxed { lo: *p, hi: *p }));
            b
        }).collect();
        let (mut ids, mut odd) = (Vec::new(), Vec::new());
        for (i, t) in tris.iter().enumerate() {
            let (u, v, w) = (sub(t[1], t[0]), sub(t[2], t[0]), sub(t[2], t[1]));
            let n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
            let side2 = dot(u, u).max(dot(v, v)).max(dot(w, w));
            if dot(n, n) > 1e-6 * side2 * side2 { ids.push(i as u32) } else { odd.push(i as u32) }
        }
        let mut t = Tree { nodes: vec![Node { b: Boxed::NONE, at: 0, count: 0 }], ids, boxes, odd };
        let mut todo = vec![(0usize, 0usize, t.ids.len())];
        while let Some((k, from, to)) = todo.pop() {
            let (mut b, mut mid) = (Boxed::NONE, Boxed::NONE);
            for &i in &t.ids[from..to] {
                let c = t.boxes[i as usize];
                b.add(&c);
                let m = [c.lo[0] + c.hi[0], c.lo[1] + c.hi[1], c.lo[2] + c.hi[2]];
                mid.add(&Boxed { lo: m, hi: m });
            }
            t.nodes[k].b = b;
            if to - from <= LEAF {
                (t.nodes[k].at, t.nodes[k].count) = (from as u32, (to - from) as u32);
                continue;
            }
            let ax = (0..3).max_by(|&p, &q| (mid.hi[p] - mid.lo[p]).total_cmp(&(mid.hi[q] - mid.lo[q]))).unwrap_or(0);
            let half = (to - from) / 2;
            let boxes = &t.boxes;
            t.ids[from..to].select_nth_unstable_by(half, |&p, &q| {
                let c = |i: u32| boxes[i as usize].lo[ax] + boxes[i as usize].hi[ax];
                c(p).total_cmp(&c(q))
            });
            let at = t.nodes.len();
            t.nodes[k].at = at as u32;
            t.nodes.push(Node { b: Boxed::NONE, at: 0, count: 0 });
            t.nodes.push(Node { b: Boxed::NONE, at: 0, count: 0 });
            todo.push((at, from, from + half));
            todo.push((at + 1, from + half, to));
        }
        t
    }

    /// Le triangle le plus proche parmi ceux dont la boîte touche (lo, hi) : (carré, rang, point) ; à égalité, le
    /// plus petit rang. `margin` : très au-dessus de l'erreur du point calculé.
    fn nearest(
        &self,
        tris: &[[V3; 3]],
        p: V3,
        lo: V3,
        hi: V3,
        margin: f64,
        stack: &mut Vec<(f64, u32)>,
    ) -> (f64, u32, V3) {
        let mut best = (f64::INFINITY, u32::MAX, [0.0; 3]);
        let mut far = f64::INFINITY;
        let mut look = |i: u32, far: &mut f64| {
            if !self.boxes[i as usize].meets(lo, hi) {
                return;
            }
            let q = closest(p, &tris[i as usize]);
            let w = sub(q, p);
            let d = w[0] * w[0] + w[1] * w[1] + w[2] * w[2];
            if d < best.0 || (d == best.0 && i < best.1) {
                best = (d, i, q);
                let r = d.sqrt() + margin;
                *far = r * r;
            }
        };
        self.odd.iter().for_each(|&i| look(i, &mut far));
        stack.clear();
        if !self.ids.is_empty() {
            stack.push((0.0, 0));
        }
        while let Some((gap, k)) = stack.pop() {
            let n = &self.nodes[k as usize];
            if gap > far || !n.b.meets(lo, hi) {
                continue;
            }
            if n.count > 0 {
                for &i in &self.ids[n.at as usize..(n.at + n.count) as usize] {
                    if self.boxes[i as usize].gap2(p) <= far {
                        look(i, &mut far);
                    }
                }
                continue;
            }
            let (a, b) = (n.at, n.at + 1);
            let (ga, gb) = (self.nodes[a as usize].b.gap2(p), self.nodes[b as usize].b.gap2(p));
            if ga <= gb {
                stack.push((gb, b));
                stack.push((ga, a));
            } else {
                stack.push((ga, a));
                stack.push((gb, b));
            }
        }
        best
    }
}

/// `solids.surface_distance` : pour chaque point (n, 3), sa distance aux triangles (m, 3, 3) et le point atteint.
/// `order`, `chunk`, `r0` : les paquets et la première portée du code Python, dont dépend le choix entre égaux.
#[pyfunction]
fn vol_surface<'py>(
    py: Python<'py>,
    points: &Bound<'py, PyAny>,
    tris: &Bound<'py, PyAny>,
    order: &Bound<'py, PyAny>,
    r0: f64,
    chunk: usize,
) -> PyResult<Option<(Out<'py>, Out<'py>)>> {
    let (Some(p), Some(t)) = (floats(py, points, 3)?, floats(py, tris, 9)?) else { return Ok(None) };
    let order = read::<i64>(py, order, 1)?;
    let n = p.len() / 3;
    if order.len() != n || order.iter().any(|&i| i < 0 || i as usize >= n) || chunk == 0 || t.is_empty()
        || !(r0 > 0.0 && r0 < HUGE) {
        return Ok(None);
    }
    let (dist, near) = py.allow_threads(|| {
        let tris: Vec<[V3; 3]> = t.chunks_exact(9)
            .map(|q| [[q[0], q[1], q[2]], [q[3], q[4], q[5]], [q[6], q[7], q[8]]]).collect();
        let tree = Tree::new(&tris);
        let (mut low, mut high) = ([f64::INFINITY; 3], [f64::NEG_INFINITY; 3]);    // toutes les boîtes sont touchées…
        for b in &tree.boxes {
            for k in 0..3 {
                low[k] = low[k].min(b.hi[k]);
                high[k] = high[k].max(b.lo[k]);
            }
        }
        let margin = 1e-6 * p.iter().chain(&t).fold(1.0_f64, |m, v| m.max(v.abs()));
        let packs: Vec<&[i64]> = order.chunks(chunk).collect();
        let next = std::sync::atomic::AtomicUsize::new(0);
        let work = || {
            let (mut out, mut stack) = (Vec::new(), Vec::new());
            loop {
                let k = next.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
                let Some(pack) = packs.get(k) else { return out };
                let at = |i: i64| { let i = 3 * i as usize; [p[i], p[i + 1], p[i + 2]] };
                let (mut lo0, mut hi0) = ([f64::INFINITY; 3], [f64::NEG_INFINITY; 3]);
                for &i in *pack {
                    let q = at(i);
                    for k in 0..3 {
                        lo0[k] = lo0[k].min(q[k]);
                        hi0[k] = hi0[k].max(q[k]);
                    }
                }
                let mut r = r0;
                loop {
                    let (lo, hi) = (lo0.map(|v| v - r), hi0.map(|v| v + r));
                    let all = (0..3).all(|k| lo[k] <= low[k] && hi[k] >= high[k]);    // … par ce paquet
                    let mut got = Vec::with_capacity(pack.len());
                    for &i in *pack {
                        let b = tree.nearest(&tris, at(i), lo, hi, margin, &mut stack);
                        if !all && b.0 > r * r {
                            break;
                        }
                        got.push((i as usize, b.0.sqrt(), b.2));
                    }
                    if got.len() == pack.len() {
                        out.extend(got);
                        break;
                    }
                    r *= 2.0;
                }
            }
        };
        let (mut dist, mut near) = (vec![0.0; n], vec![0.0; 3 * n]);
        std::thread::scope(|s| {
            let more: Vec<_> = (1..threads(n, 200)).map(|_| s.spawn(work)).collect();
            let mut all = vec![work()];
            all.extend(more.into_iter().filter_map(|h| h.join().ok()));
            for (i, d, q) in all.into_iter().flatten() {
                dist[i] = d;
                near[3 * i..3 * i + 3].copy_from_slice(&q);
            }
        });
        (dist, near)
    });
    Ok(Some((bytes_f64(py, &dist)?, bytes_f64(py, &near)?)))
}

// --- vectorisation : bords des pixels ------------------------------------------------------------------------------

struct Image {
    b: Vec<u8>,
    w: usize,
    h: usize,
}

impl Image {
    fn read(py: Python<'_>, ink: &Bound<'_, PyAny>, h: usize, w: usize) -> PyResult<Image> {
        let v = read::<u8>(py, ink, 1)?;
        if v.len() != h * w {
            return Err(PyValueError::new_err("image : taille"));
        }
        // une bordure de fond d'un pixel tout autour
        let mut b = vec![0u8; (h + 2) * (w + 2)];
        for r in 0..h {
            for (o, i) in b[(r + 1) * (w + 2) + 1..].iter_mut().zip(&v[r * w..(r + 1) * w]) {
                *o = u8::from(*i != 0);
            }
        }
        Ok(Image { b, w: w + 2, h: h + 2 })
    }
}

/// `trace.trace_loops` : les boucles de sommets ; None : plus de `most` bords (au code Python de le dire).
fn loops(im: &Image, most: usize) -> Option<Vec<Vec<(f64, f64)>>> {
    let (w, h, b) = (im.w, im.h, &im.b);
    // départ (x, y) et sens de chaque bord, dans l'ordre des quatre listes de Python
    let mut e: Vec<(u32, u32, i32, i32)> = Vec::new();
    for up in [true, false] {
        for r in 0..h - 1 {
            for c in 0..w {
                let (over, under) = (b[r * w + c], b[(r + 1) * w + c]);
                if over != under && (under == 1) == up {
                    let (c, r) = (c as u32, r as u32 + 1);
                    e.push(if up { (c, r, 1, 0) } else { (c + 1, r, -1, 0) });
                }
            }
        }
    }
    for down in [true, false] {
        for r in 0..h {
            for c in 0..w - 1 {
                let (left, right) = (b[r * w + c], b[r * w + c + 1]);
                if left != right && (left == 1) == down {
                    let (c, r) = (c as u32 + 1, r as u32);
                    e.push(if down { (c, r, 0, 1) } else { (c, r + 1, 0, -1) });
                }
            }
        }
        if e.len() > most {
            return None;
        }
    }
    let key = |x: i64, y: i64| y as u64 * (w as u64 + 1) + x as u64;
    let start: Vec<u64> = e.iter().map(|s| key(s.0.into(), s.1.into())).collect();
    let end: Vec<u64> = e.iter()
        .map(|s| key(i64::from(s.0) + i64::from(s.2), i64::from(s.1) + i64::from(s.3))).collect();
    let (by_start, by_end) = (radix(&start), radix(&end));
    let mut span = vec![(0u32, 0u32); e.len()];
    let (mut lo, mut hi) = (0, 0);
    for &i in &by_end {
        let k = end[i as usize];
        while lo < by_start.len() && start[by_start[lo] as usize] < k {
            lo += 1;
        }
        hi = hi.max(lo);
        while hi < by_start.len() && start[by_start[hi] as usize] == k {
            hi += 1;
        }
        span[i as usize] = (lo as u32, hi as u32);
    }
    let mut used = vec![false; e.len()];
    let mut out = Vec::new();
    for e0 in 0..e.len() {
        if used[e0] {
            continue;
        }
        let (mut pts, mut k) = (Vec::new(), e0);
        loop {
            used[k] = true;
            pts.push((f64::from(e[k].0) - 1.0, f64::from(e[k].1) - 1.0));
            // en selle : virage à droite (repère image), le premier des égaux
            let (mut next, mut turn) = (usize::MAX, i32::MIN);
            for &c in &by_start[span[k].0 as usize..span[k].1 as usize] {
                let t = e[k].2 * e[c as usize].3 - e[k].3 * e[c as usize].2;
                if t > turn {
                    (next, turn) = (c as usize, t);
                }
            }
            if next == usize::MAX {
                return None;
            }
            if used[next] {
                break;
            }
            k = next;
        }
        out.push(pts);
    }
    Some(out)
}

fn argmax(d: impl Iterator<Item = f64>) -> (usize, f64) {
    d.enumerate().fold((0, f64::NEG_INFINITY), |b, (i, v)| if v > b.1 { (i, v) } else { b })
}

/// `trace._rdp` : rangs gardés, croissants.
fn rdp(p: &[(f64, f64)], tol: f64) -> Vec<usize> {
    let mut keep = vec![0, p.len() - 1];
    let mut todo = vec![(0, p.len() - 1)];
    while let Some((i, j)) = todo.pop() {
        if j <= i + 1 {
            continue;
        }
        let (a, b) = (p[i], p[j]);
        let ab = (b.0 - a.0, b.1 - a.1);
        let len = py_hypot(ab.0, ab.1);
        let (k, d) = if len < 1e-12 {
            argmax(p[i + 1..j].iter().map(|q| (q.0 - a.0).hypot(q.1 - a.1)))
        } else {
            argmax(p[i + 1..j].iter().map(|q| (ab.0 * (q.1 - a.1) - ab.1 * (q.0 - a.0)).abs() / len))
        };
        if d > tol {
            let m = i + 1 + k;
            keep.push(m);
            todo.push((i, m));
            todo.push((m, j));
        }
    }
    keep.sort_unstable();
    keep.dedup();
    keep
}

/// `trace.simplify_loop`.
fn simplify(p: &[(f64, f64)], tol: f64) -> Vec<(f64, f64)> {
    let n = p.len();
    let mid: Vec<_> = (0..n).map(|i| ((p[i].0 + p[(i + 1) % n].0) / 2.0, (p[i].1 + p[(i + 1) % n].1) / 2.0)).collect();
    if n < 4 {
        return mid;
    }
    let (i1, _) = argmax(mid.iter().map(|q| (q.0 - mid[0].0).hypot(q.1 - mid[0].1)));
    if i1 == 0 {
        return mid;
    }
    let mut b = mid[i1..].to_vec();
    b.push(mid[0]);
    let mut out = Vec::new();
    for part in [&mid[..=i1], &b[..]] {
        let k = rdp(part, tol);
        out.extend(k[..k.len() - 1].iter().map(|&i| part[i]));
    }
    out
}

fn flat(v: &[Vec<(f64, f64)>]) -> (Vec<f64>, Vec<i64>) {
    let mut ends = Vec::with_capacity(v.len());
    let mut out = Vec::with_capacity(2 * v.iter().map(Vec::len).sum::<usize>());
    for p in v {
        out.extend(p.iter().flat_map(|q| [q.0, q.1]));
        ends.push(out.len() as i64 / 2);
    }
    (out, ends)
}

type Lists<'py> = (Out<'py>, Out<'py>);

fn lists<'py>(py: Python<'py>, v: &[Vec<(f64, f64)>]) -> PyResult<Lists<'py>> {
    let (p, ends) = flat(v);
    Ok((bytes_f64(py, &p)?, bytes_i64(py, &ends)?))
}

/// Les contours d'encre d'une image (h × w octets) d'au moins `speckle` pixels : (boucles, boucles simplifiées à
/// `tol`), chacune (points, fins) ; None : au code Python.
#[pyfunction]
fn vol_outline<'py>(
    py: Python<'py>,
    ink: &Bound<'py, PyAny>,
    h: usize,
    w: usize,
    most: usize,
    speckle: f64,
    tol: f64,
) -> PyResult<Option<(Lists<'py>, Lists<'py>)>> {
    if h == 0 || w == 0 || h > 1 << 20 || w > 1 << 20 || !speckle.is_finite() || !tol.is_finite() {
        return Ok(None);
    }
    let im = Image::read(py, ink, h, w)?;
    let got = py.allow_threads(|| {
        let mut all = loops(&im, most)?;
        // sommets entiers : l'aire est exacte, comme celle de Python
        all.retain(|p| {
            let n = p.len();
            let s: f64 = (0..n).map(|i| p[i].0 * p[(i + 1) % n].1 - p[i].1 * p[(i + 1) % n].0).sum();
            !((0.5 * s).abs() < speckle)
        });
        let few = all.iter().map(|p| simplify(p, tol)).collect::<Vec<_>>();
        Some((all, few))
    });
    let Some((all, few)) = got else { return Ok(None) };
    Ok(Some((lists(py, &all)?, lists(py, &few)?)))
}

fn points(v: Vec<f64>) -> Vec<(f64, f64)> {
    v.chunks_exact(2).map(|q| (q[0], q[1])).collect()
}

/// `trace._rdp` d'une polyligne ouverte (n, 2) : les rangs gardés.
#[pyfunction]
fn vol_rdp(py: Python<'_>, p: &Bound<'_, PyAny>, tol: f64) -> PyResult<Option<Vec<usize>>> {
    Ok(floats(py, p, 2)?.filter(|v| !v.is_empty() && tol.is_finite()).map(|v| rdp(&points(v), tol)))
}

// --- vectorisation : trait central ---------------------------------------------------------------------------------

/// `trace.thin` : le squelette (Zhang et Suen), h × w octets. Seuls les pixels au bord de l'encre sont relus.
#[pyfunction]
fn vol_thin<'py>(py: Python<'py>, ink: &Bound<'py, PyAny>, h: usize, w: usize) -> PyResult<Option<Out<'py>>> {
    if h == 0 || w == 0 {
        return Ok(None);
    }
    let mut im = Image::read(py, ink, h, w)?;
    let out = py.allow_threads(move || {
        let s = im.w as isize;
        let ring = [-s, -s + 1, 1, s + 1, s, s - 1, -1, -s - 1];     // p2 … p9
        let around = |b: &[u8], i: usize| ring.map(|d| b[(i as isize + d) as usize]);
        let mut near: Vec<usize> = (0..im.b.len()).filter(|&i| im.b[i] == 1 && around(&im.b, i).contains(&0)).collect();
        let mut listed = vec![false; im.b.len()];
        near.iter().for_each(|&i| listed[i] = true);
        loop {
            let mut changed = false;
            for step in 0..2 {
                let mut kill = Vec::new();
                near.retain(|&i| {
                    let p = around(&im.b, i);
                    let n: u8 = p.iter().sum();
                    let turns = (0..8).filter(|&k| p[k] == 0 && p[(k + 1) % 8] == 1).count();
                    let [p2, _, p4, _, p6, _, p8, _] = p;
                    let c = if step == 0 { p2 * p4 * p6 == 0 && p4 * p6 * p8 == 0 }
                            else { p2 * p4 * p8 == 0 && p2 * p6 * p8 == 0 };
                    let gone = (2..=6).contains(&n) && turns == 1 && c;
                    if gone {
                        kill.push(i);
                    }
                    !gone
                });
                kill.iter().for_each(|&i| im.b[i] = 0);
                for &i in &kill {
                    changed = true;
                    for d in ring {
                        let q = (i as isize + d) as usize;
                        if im.b[q] == 1 && !listed[q] {
                            listed[q] = true;
                            near.push(q);
                        }
                    }
                }
            }
            if !changed {
                break;
            }
        }
        (1..=h).flat_map(|r| im.b[r * im.w + 1..r * im.w + 1 + w].iter().copied()).collect::<Vec<u8>>()
    });
    Ok(Some(PyBytes::new(py, &out)))
}

/// La somme de `sum()` de CPython 3.12 et suivants (compensée).
fn py_sum(v: impl Iterator<Item = f64>) -> f64 {
    let (mut s, mut c) = (0.0_f64, 0.0_f64);
    for x in v {
        let t = s + x;
        c += if s.abs() >= x.abs() { (s - t) + x } else { (x - t) + s };
        s = t;
    }
    if c != 0.0 { s + c } else { s }
}

/// `trace.skeleton_paths` : ((points, fins), fermées).
#[pyfunction]
fn vol_skeleton<'py>(
    py: Python<'py>,
    sk: &Bound<'py, PyAny>,
    h: usize,
    w: usize,
    least: f64,
) -> PyResult<Option<(Lists<'py>, Vec<bool>)>> {
    if h == 0 || w == 0 || !least.is_finite() {
        return Ok(None);
    }
    let im = Image::read(py, sk, h, w)?;
    let (paths, closed) = py.allow_threads(|| {
        let s = im.w as isize;
        let step = [1, -1, s, -s, s + 1, -s + 1, s - 1, -s - 1];
        let back = [1usize, 0, 3, 2, 7, 6, 5, 4];
        let on = |i: usize, d: isize| im.b[(i as isize + d) as usize] == 1;
        let mut ink: Vec<usize> = (0..im.b.len()).filter(|&i| im.b[i] == 1).collect();
        let mut near = vec![0u8; im.b.len()];                 // voisins utiles, un bit par sens
        for &i in &ink {
            for k in 0..8 {
                let side = k < 4 || {
                    let dx = if k == 4 || k == 5 { 1 } else { -1 };
                    let dy = if k == 4 || k == 6 { s } else { -s };
                    !on(i, dx) && !on(i, dy)
                };
                if on(i, step[k]) && side {
                    near[i] |= 1 << k;
                }
            }
        }
        ink.sort_unstable_by_key(|&i| (i % im.w, i / im.w));
        let count = |i: usize| near[i].count_ones();
        let mut seen = vec![0u8; im.b.len()];
        let (mut paths, mut closed) = (Vec::new(), Vec::new());
        let walk = |a: usize, k: usize, seen: &mut [u8]| {
            let go = |i: usize, k: usize| (i as isize + step[k]) as usize;
            let mark = |i: usize, k: usize, seen: &mut [u8]| {
                seen[i] |= 1 << k;
                seen[go(i, k)] |= 1 << back[k];
            };
            mark(a, k, seen);
            let (mut prev, mut cur) = (a, go(a, k));
            let mut pts = vec![a, cur];
            while count(cur) == 2 {
                let next = (0..8).find(|&k| near[cur] >> k & 1 == 1 && go(cur, k) != prev && seen[cur] >> k & 1 == 0);
                let Some(k) = next else { break };
                mark(cur, k, seen);
                (prev, cur) = (cur, go(cur, k));
                pts.push(cur);
                if cur == a {
                    break;
                }
            }
            pts
        };
        let centre = |i: &usize| ((i % im.w) as f64 - 1.0 + 0.5, (i / im.w) as f64 - 1.0 + 0.5);
        for &a in ink.iter().filter(|&&i| count(i) != 2) {
            for k in 0..8 {
                if near[a] >> k & 1 == 0 || seen[a] >> k & 1 == 1 {
                    continue;
                }
                let pts = walk(a, k, &mut seen);
                let (one, two) = (count(pts[0]) == 1, count(pts[pts.len() - 1]) == 1);
                let len = py_sum(pts.windows(2).map(|p| {
                    let d = p[0].abs_diff(p[1]);
                    if d == 1 || d == im.w { 1.0 } else { std::f64::consts::SQRT_2 }
                }));
                if (one || two) && len < least && !(one && two && len >= 1.0) {
                    continue;
                }
                paths.push(pts.iter().map(centre).collect::<Vec<_>>());
                closed.push(false);
            }
        }
        for &a in &ink {                                      // boucles sans nœud
            for k in 0..8 {
                if near[a] >> k & 1 == 1 && seen[a] >> k & 1 == 0 {
                    let pts = walk(a, k, &mut seen);
                    if pts.len() > 3 && pts[pts.len() - 1] == pts[0] {
                        paths.push(pts[..pts.len() - 1].iter().map(centre).collect());
                        closed.push(true);
                    }
                }
            }
        }
        (paths, closed)
    });
    Ok(Some((lists(py, &paths)?, closed)))
}

// --- ajustement de courbes -----------------------------------------------------------------------------------------

type P2 = [f64; 2];
type Ctrl = [P2; 4];

fn unit(v: P2) -> P2 {
    let n = v[0].hypot(v[1]);
    if n > 1e-15 { [v[0] / n, v[1] / n] } else { v }
}

fn chord(p: &[P2]) -> Option<Vec<f64>> {
    let mut d = Vec::with_capacity(p.len());
    d.push(0.0);
    let mut s = 0.0;
    for q in p.windows(2) {
        s += (q[1][0] - q[0][0]).hypot(q[1][1] - q[0][1]);
        d.push(s);
    }
    if !(s > 0.0) {
        return None;
    }
    d.iter_mut().for_each(|v| *v /= s);
    Some(d)
}

fn generate(p: &[P2], u: &[f64], t0: P2, t1: P2) -> Ctrl {
    let (p0, p3) = (p[0], p[p.len() - 1]);
    let mut a0 = Vec::with_capacity(u.len());
    let mut a1 = Vec::with_capacity(u.len());
    let mut tmp = Vec::with_capacity(u.len());
    for (q, &u) in p.iter().zip(u) {
        let m = 1.0 - u;
        let (b0, b1, b2, b3) = (cube(m), 3.0 * (m * m) * u, 3.0 * m * (u * u), cube(u));
        a0.push([t0[0] * b1, t0[1] * b1]);
        a1.push([t1[0] * b2, t1[1] * b2]);
        let at = |k: usize| q[k] - (p0[k] * (b0 + b1) + p3[k] * (b2 + b3));
        tmp.push([at(0), at(1)]);
    }
    let sum = |a: &[P2], b: &[P2]| pairwise(0, 2 * a.len(), &|i| a[i / 2][i % 2] * b[i / 2][i % 2]);
    let (c00, c01, c11) = (sum(&a0, &a0), sum(&a0, &a1), sum(&a1, &a1));
    let (x0, x1) = (sum(&tmp, &a0), sum(&tmp, &a1));
    let det = c00 * c11 - c01 * c01;
    let seg = (p3[0] - p0[0]).hypot(p3[1] - p0[1]);
    let (mut al, mut ar) = (0.0, 0.0);
    if det.abs() > 1e-18 {
        (al, ar) = ((x0 * c11 - x1 * c01) / det, (c00 * x1 - c01 * x0) / det);
    }
    let eps = 1e-6 * seg;
    if al < eps || ar < eps {
        (al, ar) = (seg / 3.0, seg / 3.0);
    }
    [p0, [p0[0] + t0[0] * al, p0[1] + t0[1] * al], [p3[0] + t1[0] * ar, p3[1] + t1[1] * ar], p3]
}

/// Écart de chaque point à la courbe, sous son paramètre.
#[inline]
fn offset(c: &Ctrl, u: f64, q: P2) -> P2 {
    let m = 1.0 - u;
    let (b0, b1, b2, b3) = (cube(m), 3.0 * (m * m) * u, 3.0 * m * (u * u), cube(u));
    let at = |k: usize| b0 * c[0][k] + b1 * c[1][k] + b2 * c[2][k] + b3 * c[3][k] - q[k];
    [at(0), at(1)]
}

fn error(p: &[P2], c: &Ctrl, u: &[f64]) -> (f64, usize) {
    let (k, d) = argmax((1..p.len() - 1).map(|i| {
        let e = offset(c, u[i], p[i]);
        e[0].hypot(e[1])
    }));
    (d, k + 1)
}

fn reparam(p: &[P2], c: &Ctrl, u: &mut [f64]) {
    let n = u.len();
    let mut top = f64::NEG_INFINITY;
    for (i, (v, &q)) in u.iter_mut().zip(p).enumerate() {
        let (t, m) = (*v, 1.0 - *v);
        let e = offset(c, t, q);
        let d1 = |k: usize| {
            3.0 * ((m * m) * (c[1][k] - c[0][k]) + 2.0 * m * t * (c[2][k] - c[1][k]) + (t * t) * (c[3][k] - c[2][k]))
        };
        let d2 = |k: usize| {
            6.0 * (m * (c[2][k] - 2.0 * c[1][k] + c[0][k]) + t * (c[3][k] - 2.0 * c[2][k] + c[1][k]))
        };
        let (a, b) = ([d1(0), d1(1)], [d2(0), d2(1)]);
        let num = e[0] * a[0] + e[1] * a[1];
        let den = (a[0] * a[0] + a[1] * a[1]) + (e[0] * b[0] + e[1] * b[1]);
        let step = if den.abs() > 1e-15 { num / den } else { 0.0 };
        let mut x = (t - step).max(0.0).min(1.0);
        if i == 0 {
            x = 0.0;
        } else if i == n - 1 {
            x = 1.0;
        }
        top = if x > top { x } else { top };
        *v = top;
    }
}

/// `fitcurve.fit_points` ; None : points confondus, valeur non finie (au code Python).
fn fit(p: &[P2], t0: P2, t1: P2, tol: f64, depth: usize, out: &mut Vec<Ctrl>) -> Option<()> {
    let n = p.len();
    if n == 2 {
        let d = (p[1][0] - p[0][0]).hypot(p[1][1] - p[0][1]) / 3.0;
        out.push([p[0], [p[0][0] + t0[0] * d, p[0][1] + t0[1] * d], [p[1][0] + t1[0] * d, p[1][1] + t1[1] * d], p[1]]);
        return Some(());
    }
    if n < 2 {
        return None;
    }
    let mut u = chord(p)?;
    let mut c = generate(p, &u, t0, t1);
    let (mut err, mut k) = error(p, &c, &u);
    if !err.is_finite() {
        return None;
    }
    if err <= tol {
        out.push(c);
        return Some(());
    }
    if err <= tol * 16.0 {
        for _ in 0..12 {
            reparam(p, &c, &mut u);
            c = generate(p, &u, t0, t1);
            (err, k) = error(p, &c, &u);
            if !err.is_finite() {
                return None;
            }
            if err <= tol {
                out.push(c);
                return Some(());
            }
        }
    }
    if depth > 40 {
        let (a, b) = (p[0], p[n - 1]);
        out.push([a, [a[0] + (b[0] - a[0]) / 3.0, a[1] + (b[1] - a[1]) / 3.0],
                  [b[0] + (a[0] - b[0]) / 3.0, b[1] + (a[1] - b[1]) / 3.0], b]);
        return Some(());
    }
    let gap = |i: usize, j: usize| unit([p[i][0] - p[j][0], p[i][1] - p[j][1]]);
    let mut tc = gap(k - 1, k + 1);
    if tc == [0.0, 0.0] {
        tc = gap(k - 1, k);
    }
    fit(&p[..=k], t0, tc, tol, depth + 1, out)?;
    fit(&p[k..], [-tc[0], -tc[1]], t1, tol, depth + 1, out)
}

/// `fitcurve.fit_points` : les points de contrôle (n × 4 × 2).
#[pyfunction]
fn vol_fit<'py>(
    py: Python<'py>,
    p: &Bound<'py, PyAny>,
    t0: (f64, f64),
    t1: (f64, f64),
    tol: f64,
) -> PyResult<Option<Out<'py>>> {
    let Some(v) = floats(py, p, 2)? else { return Ok(None) };
    if ![t0.0, t0.1, t1.0, t1.1, tol].iter().all(|a| a.abs() < HUGE) {
        return Ok(None);
    }
    let out = gil::run(py, v.len() > 4000, || {
        let p: Vec<P2> = v.chunks_exact(2).map(|q| [q[0], q[1]]).collect();
        let mut out = Vec::new();
        fit(&p, [t0.0, t0.1], [t1.0, t1.1], tol, 0, &mut out)?;
        Some(out.into_iter().flatten().flatten().collect::<Vec<f64>>())
    });
    out.map(|o| bytes_f64(py, &o)).transpose()
}

// --- lecture d'un STEP ---------------------------------------------------------------------------------------------

/// `step3d._bases` en un point : (intervalle, valeurs non nulles).
#[inline]
fn bases(p: usize, knots: &[f64], u: f64, out: &mut [f64; 16]) -> usize {
    let n = knots.len() - p - 2;
    let k = knots.partition_point(|&v| v <= u).saturating_sub(1).max(p).min(n);
    let (mut left, mut right) = ([0.0; 16], [0.0; 16]);
    out[0] = 1.0;
    for j in 1..=p {
        left[j] = u - knots[k + 1 - j];
        right[j] = knots[k + j] - u;
        let mut saved = 0.0;
        for r in 0..j {
            let den: f64 = right[r + 1] + left[j - r];
            let tmp = if den.abs() > 1e-14 { out[r] / den } else { 0.0 };
            out[r] = saved + right[r + 1] * tmp;
            saved = left[j - r] * tmp;
        }
        out[j] = saved;
    }
    k
}

/// `step3d._eval_bspline_surface` : points (n, 3) de la surface aux paramètres uv (n, 2).
#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn vol_bspline<'py>(
    py: Python<'py>,
    pu: usize,
    pv: usize,
    poles: &Bound<'py, PyAny>,
    weights: &Bound<'py, PyAny>,
    ku: &Bound<'py, PyAny>,
    kv: &Bound<'py, PyAny>,
    uv: &Bound<'py, PyAny>,
) -> PyResult<Option<Out<'py>>> {
    let (Some(p), Some(w)) = (floats(py, poles, 3)?, floats(py, weights, 1)?) else { return Ok(None) };
    let (Some(ku), Some(kv), Some(uv)) = (floats(py, ku, 1)?, floats(py, kv, 1)?, floats(py, uv, 2)?) else {
        return Ok(None);
    };
    let sorted = |k: &[f64]| k.windows(2).all(|v| v[0] <= v[1]);
    if !(1..16).contains(&pu) || !(1..16).contains(&pv) || ku.len() < 2 * pu + 2 || kv.len() < 2 * pv + 2 {
        return Ok(None);
    }
    let (nu, nv) = (ku.len() - pu - 1, kv.len() - pv - 1);
    if w.len() != nu * nv || p.len() != 3 * nu * nv || !sorted(&ku) || !sorted(&kv) {
        return Ok(None);
    }
    let out = gil::run(py, uv.len() > 2 * 20_000, || {
        let mut out = Vec::with_capacity(uv.len() / 2 * 3);
        let (mut bu, mut bv) = ([0.0; 16], [0.0; 16]);
        for q in uv.chunks_exact(2) {
            let (iu, iv) = (bases(pu, &ku, q[0], &mut bu), bases(pv, &kv, q[1], &mut bv));
            let (mut num, mut den) = ([0.0; 3], 0.0);
            for i in 0..=pu {
                for j in 0..=pv {
                    let at = (iu - pu + i) * nv + iv - pv + j;
                    let k = w[at] * bu[i] * bv[j];
                    for c in 0..3 {
                        num[c] += p[3 * at + c] * k;
                    }
                    den += k;
                }
            }
            let den = if den == 0.0 { 1.0 } else { den };
            out.extend(num.map(|v| v / den));
        }
        out
    });
    Ok(Some(bytes_f64(py, &out)?))
}

/// Pour chaque point (n, 3), le rang du plus proche des points `g` (m, 3), le premier des égaux.
#[pyfunction]
fn vol_nearest<'py>(py: Python<'py>, g: &Bound<'py, PyAny>, points: &Bound<'py, PyAny>) -> PyResult<Option<Out<'py>>> {
    let (Some(g), Some(p)) = (floats(py, g, 3)?, floats(py, points, 3)?) else { return Ok(None) };
    if g.is_empty() {
        return Ok(None);
    }
    let out = gil::run(py, g.len() * (p.len() / 3) > 9_000_000, || {
        p.chunks_exact(3).map(|q| {
            let mut best = (0, f64::INFINITY);
            for (i, c) in g.chunks_exact(3).enumerate() {
                let (x, y, z) = (c[0] - q[0], c[1] - q[1], c[2] - q[2]);
                let d = x * x + y * y + z * z;
                if d < best.1 {
                    best = (i, d);
                }
            }
            best.0 as i64
        }).collect::<Vec<_>>()
    });
    Ok(Some(bytes_i64(py, &out)?))
}

/// `round(x, 7)` de Python, −0 ramené à 0 (clés de dictionnaire).
fn round7(x: f64) -> f64 {
    let t = x * 1e7;
    let r = t.round();
    let v = if ((t - t.floor()) - 0.5).abs() > 1e-3 && t.abs() < 1e12 {
        r / 1e7                                               // loin d'un demi : l'arrondi est sûr
    } else {
        format!("{x:.7}").parse().unwrap_or(x)
    };
    v + 0.0
}

/// La clé d'une coordonnée (`step3d._sur_le_bord`) : modulo la période, la couture comptée une fois.
fn seam(x: f64, p: f64) -> f64 {
    if p == 0.0 {
        return round7(x);
    }
    let mut m = x % p;                                        // `%` de Python : du signe de p
    if m != 0.0 && (m < 0.0) != (p < 0.0) {
        m += p;
    }
    let k = round7(m);
    if (k - round7(p)).abs() < 1e-7 { 0.0 } else { k }
}

/// Pour chaque sommet uv (n, 2), le rang du premier point de bord `edge` (m, 2) au même endroit (1e-7), −1 sinon.
#[pyfunction]
fn vol_seam<'py>(
    py: Python<'py>,
    uv: &Bound<'py, PyAny>,
    edge: &Bound<'py, PyAny>,
    period_u: f64,
    period_v: f64,
) -> PyResult<Option<Out<'py>>> {
    let (Some(uv), Some(edge)) = (floats(py, uv, 2)?, floats(py, edge, 2)?) else { return Ok(None) };
    if !period_u.is_finite() || !period_v.is_finite() {
        return Ok(None);
    }
    let key = |q: &[f64]| (seam(q[0], period_u).to_bits(), seam(q[1], period_v).to_bits());
    let mut at = HashMap::with_capacity(edge.len() / 2);
    for (i, q) in edge.chunks_exact(2).enumerate() {
        at.entry(key(q)).or_insert(i as i64);
    }
    let out: Vec<i64> = uv.chunks_exact(2).map(|q| at.get(&key(q)).copied().unwrap_or(-1)).collect();
    Ok(Some(bytes_i64(py, &out)?))
}

#[derive(Clone, Copy, PartialEq)]
enum Token<'a> {
    Text(&'a str),
    Ref(i64),
    Enum(&'a str),
    Num(f64),
    Word(&'a str),
    Mark(u8),
}

struct Build<'a, 'py> {
    py: Python<'py>,
    refs: &'a Bound<'py, PyAny>,
    enums: &'a Bound<'py, PyAny>,
    known: HashMap<&'a str, Bound<'py, PyAny>>,
}

/// Une valeur illisible : l'entité est sautée ; trop imbriquée : au code Python ; erreur de Python : transmise.
enum Bad {
    Skip,
    Deep,
    Err(PyErr),
}

impl From<PyErr> for Bad {
    fn from(e: PyErr) -> Bad {
        Bad::Err(e)
    }
}

impl<'a, 'py> Build<'a, 'py> {
    fn value(&mut self, t: &[Token<'a>], i: usize, depth: usize) -> Result<(Bound<'py, PyAny>, usize), Bad> {
        let py = self.py;
        Ok((match *t.get(i).ok_or(Bad::Skip)? {
            Token::Mark(b'(') => {
                let (l, j) = self.list(t, i, depth)?;
                return Ok((l.into_any(), j));
            }
            Token::Mark(b'$' | b'*') => py.None().into_bound(py),
            Token::Mark(_) => return Err(Bad::Skip),
            Token::Num(v) => v.into_pyobject(py).map_err(PyErr::from)?.into_any(),
            Token::Ref(n) => self.refs.call1((n,))?,
            Token::Enum(s) => match self.known.get(s) {
                Some(v) => v.clone(),
                None => {
                    let v = self.enums.call1((s,))?;
                    self.known.insert(s, v.clone());
                    v
                }
            },
            Token::Text(s) => if s.contains("''") { PyString::new(py, &s.replace("''", "'")) }
                              else { PyString::new(py, s) }.into_any(),
            Token::Word(s) => {
                let name = PyString::intern(py, s).into_any();
                if t.get(i + 1) == Some(&Token::Mark(b'(')) {
                    let (l, j) = self.list(t, i + 1, depth)?;
                    return Ok((PyTuple::new(py, [name, l.into_any()])?.into_any(), j));
                }
                name
            }
        }, i + 1))
    }

    fn list(&mut self, t: &[Token<'a>], i: usize, depth: usize) -> Result<(Bound<'py, PyList>, usize), Bad> {
        if depth > 100 {
            return Err(Bad::Deep);
        }
        let mut i = i + 1;
        let mut out = Vec::new();
        loop {
            match t.get(i).ok_or(Bad::Skip)? {
                Token::Mark(b')') => return Ok((PyList::new(self.py, out)?, i + 1)),
                Token::Mark(b',') => i += 1,
                _ => {
                    let (v, j) = self.value(t, i, depth + 1)?;
                    out.push(v);
                    i = j;
                }
            }
        }
    }
}

fn digits(b: &[u8], mut i: usize) -> usize {
    while b.get(i).is_some_and(u8::is_ascii_digit) {
        i += 1;
    }
    i
}

/// Fin du nombre qui commence en i (signe compris), ou None.
fn number(b: &[u8], i: usize) -> Option<usize> {
    let from = i + usize::from(matches!(b[i], b'+' | b'-'));
    let whole = digits(b, from);
    let mut end = if whole > from {
        if b.get(whole) == Some(&b'.') { digits(b, whole + 1) } else { whole }
    } else if b.get(from) == Some(&b'.') && b.get(from + 1).is_some_and(u8::is_ascii_digit) {
        digits(b, from + 1)
    } else {
        return None;
    };
    if matches!(b.get(end), Some(b'e' | b'E')) {
        let e = end + 1 + usize::from(matches!(b.get(end + 1), Some(b'+' | b'-')));
        if digits(b, e) > e {
            end = digits(b, e);
        }
    }
    Some(end)
}

/// `stepread.lire_entites` du texte de la section DATA : {n: (TYPE, args)}. `tick(position)` : appelée tous les
/// 200 000 octets, entre deux entités. None : au code Python (référence démesurée, liste trop imbriquée, caractère
/// hors ASCII entre deux jetons).
#[pyfunction]
#[pyo3(signature = (text, refs, enums, tick=None))]
fn vol_step<'py>(
    text: &Bound<'py, PyString>,
    refs: &Bound<'py, PyAny>,
    enums: &Bound<'py, PyAny>,
    tick: Option<&Bound<'py, PyAny>>,
) -> PyResult<Option<Bound<'py, PyDict>>> {
    let py = text.py();
    let whole = text.to_str()?;
    let b = whole.as_bytes();
    let out = PyDict::new(py);
    let mut build = Build { py, refs, enums, known: HashMap::new() };
    let word = |mut i: usize| {
        while b.get(i).is_some_and(|c| c.is_ascii_alphanumeric() || *c == b'_') {
            i += 1;
        }
        i
    };
    let letter = |i: usize| b.get(i).is_some_and(|c| c.is_ascii_alphabetic() || *c == b'_');
    let mut t: Vec<Token> = Vec::new();
    let (mut i, mut depth, mut next) = (0, 0i64, 0);
    // une chaîne sans fin est relue à chaque apostrophe : une seule fois ici
    let mut open = false;
    while i < b.len() {
        let c = b[i];
        match c {
            b'\'' => {
                let mut j = i + 1;
                if !open {
                    loop {
                        match b[j..].iter().position(|&c| c == b'\'') {
                            None => {
                                open = true;
                                break;
                            }
                            Some(k) if b.get(j + k + 1) == Some(&b'\'') => j += k + 2,
                            Some(k) => {
                                j += k + 1;
                                break;
                            }
                        }
                    }
                }
                if open {
                    return Ok(None);
                }
                t.push(Token::Text(&whole[i + 1..j - 1]));
                i = j;
            }
            b'#' => {
                let j = digits(b, i + 1);
                if j == i + 1 {
                    i = j;
                    continue;
                }
                let Ok(n) = whole[i + 1..j].parse::<i64>() else { return Ok(None) };
                t.push(Token::Ref(n));
                i = j;
            }
            b'.' if letter(i + 1) && b.get(word(i + 1)) == Some(&b'.') => {
                let j = word(i + 1);
                t.push(Token::Enum(&whole[i + 1..j]));
                i = j + 1;
            }
            b'0'..=b'9' | b'.' | b'+' | b'-' => match number(b, i) {
                Some(j) => {
                    let Ok(v) = whole[i..j].parse::<f64>() else { return Ok(None) };
                    t.push(Token::Num(v));
                    i = j;
                }
                None => i += 1,
            },
            b'(' | b')' | b',' | b'=' | b'$' | b'*' | b';' => {
                i += 1;
                depth += i64::from(c == b'(') - i64::from(c == b')');
                if c != b';' || depth != 0 {
                    t.push(Token::Mark(c));
                    continue;
                }
                if t == [Token::Word("ENDSEC")] {
                    break;
                }
                if let [Token::Ref(n), Token::Mark(b'='), _, ..] = t[..] {
                    match build.value(&t, 2, 0) {
                        Ok((v, _)) => {
                            if v.is_instance_of::<PyTuple>() {
                                out.set_item(n, v)?;
                            } else if let Ok(l) = v.downcast::<PyList>() {
                                if !l.is_empty() && l.iter().all(|c| c.is_instance_of::<PyTuple>()) {
                                    let d = PyDict::new(py);
                                    for c in l.iter() {
                                        d.set_item(c.get_item(0)?, c.get_item(1)?)?;
                                    }
                                    out.set_item(n, ("*", d))?;
                                }
                            }
                        }
                        Err(Bad::Skip) => {}
                        Err(Bad::Deep) => return Ok(None),
                        Err(Bad::Err(e)) => return Err(e),
                    }
                }
                t.clear();
                if let Some(f) = tick.filter(|_| i >= next) {
                    next = i + 200_000;
                    f.call1((i,))?;
                }
            }
            _ if letter(i) => {
                let j = word(i);
                t.push(Token::Word(&whole[i..j]));
                i = j;
            }
            _ if c.is_ascii() => i += 1,
            _ => return Ok(None),
        }
    }
    Ok(Some(out))
}

// --- reliefs : retouches d'une carte de hauteurs -------------------------------------------------------------------

/// `f(ligne, sa partie de `out`)` pour chaque ligne de `width` cases, sur plusieurs fils si `work` le vaut.
fn each_row<T: Send>(out: &mut [T], width: usize, work: usize, f: impl Fn(usize, &mut [T]) + Sync) {
    if out.is_empty() || width == 0 {
        return;
    }
    let share = (out.len() / width).div_ceil(threads(work, 300_000)).max(1);
    if share * width >= out.len() {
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

fn map_of(py: Python<'_>, a: &Bound<'_, PyAny>, h: usize, w: usize) -> PyResult<Option<Vec<f64>>> {
    let v = floats(py, a, 1)?;
    if h == 0 || w == 0 || v.as_ref().is_some_and(|v| h.checked_mul(w) != Some(v.len())) {
        return Ok(None);
    }
    Ok(v)
}

fn mask_of(py: Python<'_>, a: &Bound<'_, PyAny>, n: usize) -> PyResult<Vec<u8>> {
    let v = read::<u8>(py, a, 1)?;
    if v.len() != n {
        return Err(PyValueError::new_err("masque : taille"));
    }
    Ok(v)
}

/// `galbe._inside` : 1 dedans, 0 dehors, 2 : à moins d'une marge d'un bord, à demander à GEOS. `ends` : la fin de chaque
/// anneau (fermé) dans `xy`. Parité des bords traversés sur la ligne, comme GEOS.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn vol_inside<'py>(
    py: Python<'py>,
    xy: &Bound<'py, PyAny>,
    ends: &Bound<'py, PyAny>,
    x0: f64,
    y1: f64,
    res: f64,
    nx: usize,
    ny: usize,
) -> PyResult<Option<Out<'py>>> {
    let ends = read::<i64>(py, ends, 1)?;
    let Some(p) = floats(py, xy, 2)?.map(points) else { return Ok(None) };
    let big = p.iter().fold(x0.abs().max(y1.abs()), |m, q| m.max(q.0.abs()).max(q.1.abs())) + res * nx.max(ny) as f64;
    if !(big < 1e6 && res > 1e-6) || nx == 0 || ny == 0 || nx.saturating_mul(ny) > 1 << 28 {
        return Ok(None);
    }
    let near = 1e-9 * big.max(1.0);                          // l'erreur sur le point traversé : moins de 1e-14 × big
    let mut from = 0;
    let mut sides: Vec<[f64; 4]> = Vec::with_capacity(p.len());
    for &e in &ends {
        let e = e as usize;
        if e < from || e > p.len() {
            return Ok(None);
        }
        sides.extend(p[from..e].windows(2).map(|s| [s[0].0, s[0].1, s[1].0, s[1].1]));
        from = e;
    }
    let out = py.allow_threads(|| {
        let x = |i: usize| x0 + (i as f64 + 0.5) * res;
        let y = |j: usize| y1 - (j as f64 + 0.5) * res;
        // les lignes que chaque côté peut toucher, une de plus de part et d'autre
        let row = |v: f64, n: usize| v.clamp(0.0, n as f64) as usize;
        let span = |s: &[f64; 4]| (row(((y1 - s[1].max(s[3])) / res - 0.5).floor() - 1.0, ny),
                                   row(((y1 - s[1].min(s[3])) / res - 0.5).ceil() + 2.0, ny));
        let mut first = vec![0usize; ny + 1];
        sides.iter().for_each(|s| (span(s).0..span(s).1).for_each(|j| first[j + 1] += 1));
        (0..ny).for_each(|j| first[j + 1] += first[j]);
        if first[ny] > 1 << 27 {
            return None;
        }
        let mut at = first.clone();
        let mut list = vec![0u32; first[ny]];
        for (k, s) in sides.iter().enumerate() {
            for j in span(s).0..span(s).1 {
                list[at[j]] = k as u32;
                at[j] += 1;
            }
        }
        let mut out = vec![0u8; nx * ny];
        each_row(&mut out, nx, nx * ny / 4 + 8 * list.len(), |j, line| {
            let yj = y(j);
            let (mut cross, mut doubt) = (Vec::new(), Vec::new());
            for &k in &list[first[j]..first[j + 1]] {
                let [ax, ay, bx, by] = sides[k as usize];
                if ay == by {
                    if ay == yj {
                        doubt.push((ax.min(bx), ax.max(bx)));
                    }
                    continue;
                }
                if ay == yj {
                    doubt.push((ax, ax));
                }
                if by == yj {
                    doubt.push((bx, bx));
                }
                if (ay > yj) != (by > yj) {
                    let c = ax + (yj - ay) / (by - ay) * (bx - ax);
                    cross.push(c);
                    doubt.push((c, c));
                }
            }
            if cross.is_empty() && doubt.is_empty() {
                return;
            }
            // la première case à droite de v
            let right = |v: f64| {
                let mut i = row(((v - x0) / res - 0.5).floor(), nx);
                while i > 0 && x(i - 1) > v {
                    i -= 1;
                }
                while i < nx && x(i) <= v {
                    i += 1;
                }
                i
            };
            let mut cut: Vec<usize> = cross.iter().map(|&c| right(c)).collect();
            cut.sort_unstable();
            cut.chunks_exact(2).for_each(|c| line[c[0]..c[1]].fill(1));
            if cut.len() % 2 == 1 {                          // un anneau ouvert : jamais vu, tout à GEOS
                line.fill(2);
            }
            for (a, b) in doubt {
                line[right(a - near)..right(b + near)].fill(2);
            }
        });
        Some(out)
    });
    Ok(out.map(|v| PyBytes::new(py, &v)))
}

/// `galbe._edt` : la distance (cases) de chaque case du masque à la plus proche case dehors, exacte (Meijster, sur des
/// entiers : la racine du même nombre que le code Python).
#[pyfunction]
fn vol_edt<'py>(py: Python<'py>, mask: &Bound<'py, PyAny>, h: usize, w: usize) -> PyResult<Option<Out<'py>>> {
    if h == 0 || w == 0 || h + w > 1 << 20 {
        return Ok(None);
    }
    let m = mask_of(py, mask, h * w)?;
    let out = py.allow_threads(|| {
        let mut g: Vec<i64> = m.iter().map(|&b| if b != 0 { (h + w) as i64 } else { 0 }).collect();
        for i in w..h * w {
            g[i] = g[i].min(g[i - w] + 1);
        }
        for i in (0..(h - 1) * w).rev() {
            g[i] = g[i].min(g[i + w] + 1);
        }
        let mut out = vec![0.0f64; h * w];
        each_row(&mut out, w, h * w * 8, |j, row| {
            let g = &g[j * w..(j + 1) * w];
            let f = |x: i64, i: usize| (x - i as i64) * (x - i as i64) + g[i] * g[i];
            let mut top: Vec<(usize, i64)> = vec![(0, 0)];                // (colonne, première case qu'elle gagne)
            for u in 1..w {
                while top.last().is_some_and(|&(s, t)| f(t, s) > f(t, u)) {
                    top.pop();
                }
                let Some(&(s, _)) = top.last() else {
                    top.push((u, 0));
                    continue;
                };
                let (a, b) = (s as i64, u as i64);
                let t = 1 + (b * b - a * a + g[u] * g[u] - g[s] * g[s]).div_euclid(2 * (b - a));
                if t < w as i64 {
                    top.push((u, t));
                }
            }
            let mut q = top.len() - 1;
            for x in (0..w).rev() {
                while top[q].1 > x as i64 {
                    q -= 1;
                }
                row[x] = (f(x as i64, top[q].0) as f64).sqrt();
            }
        });
        out
    });
    Ok(Some(bytes_f64(py, &out)?))
}

/// Les huit voisins (ligne, colonne) dans l'ordre de `relief_ops.border`.
const AROUND: [(isize, isize); 8] = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)];

fn around(i: usize, h: usize, w: usize) -> impl Iterator<Item = usize> {
    let (y, x) = ((i / w) as isize, (i % w) as isize);
    AROUND.into_iter().filter_map(move |(dy, dx)| {
        let (a, b) = (y + dy, x + dx);
        (a >= 0 && b >= 0 && a < h as isize && b < w as isize).then_some(a as usize * w + b as usize)
    })
}

/// `relief_ops.border`, dans la continuité : `known`, les cases dont la hauteur est donnée ; `todo`, celles à remplir.
#[pyfunction]
fn vol_border<'py>(
    py: Python<'py>,
    map: &Bound<'py, PyAny>,
    known: &Bound<'py, PyAny>,
    todo: &Bound<'py, PyAny>,
    h: usize,
    w: usize,
) -> PyResult<Option<Out<'py>>> {
    let Some(mut out) = map_of(py, map, h, w)? else { return Ok(None) };
    let (mut known, mut todo) = (mask_of(py, known, h * w)?, mask_of(py, todo, h * w)?);
    let out = py.allow_threads(move || {
        let mut front: Vec<usize> = (0..h * w)
            .filter(|&i| todo[i] != 0 && around(i, h, w).any(|q| known[q] != 0)).collect();
        while !front.is_empty() {
            // toute la rangée d'après la carte d'avant elle, puis posée
            let new: Vec<f64> = front.iter().map(|&i| {
                let (mut s, mut n) = (0.0, 0.0);
                for q in around(i, h, w).filter(|&q| known[q] != 0) {
                    s += out[q];
                    n += 1.0;
                }
                s / n
            }).collect();
            for (&i, v) in front.iter().zip(new) {
                out[i] = v;
                known[i] = 1;
                todo[i] = 0;
            }
            let mut next = Vec::new();
            for &i in &front {
                for q in around(i, h, w) {
                    if todo[q] == 1 {
                        todo[q] = 2;                         // déjà dans la rangée suivante
                        next.push(q);
                    }
                }
            }
            front = next;
        }
        out
    });
    Ok(Some(bytes_f64(py, &out)?))
}

/// Une cote et sa case, la plus basse d'abord dans un `BinaryHeap`.
#[derive(PartialEq)]
struct Low(f64, usize);

impl Eq for Low {}

impl PartialOrd for Low {
    fn partial_cmp(&self, o: &Low) -> Option<std::cmp::Ordering> {
        Some(self.cmp(o))
    }
}

impl Ord for Low {
    fn cmp(&self, o: &Low) -> std::cmp::Ordering {
        o.0.total_cmp(&self.0).then(o.1.cmp(&self.1))
    }
}

/// `relief_ops.fill_holes` : chaque case à la cote du passage le plus bas qui la relie au bord, la sienne au moins.
#[pyfunction]
fn vol_fill<'py>(py: Python<'py>, map: &Bound<'py, PyAny>, h: usize, w: usize) -> PyResult<Option<Out<'py>>> {
    let Some(mut out) = map_of(py, map, h, w)? else { return Ok(None) };
    let out = py.allow_threads(move || {
        let mut seen = vec![false; h * w];
        let mut heap = std::collections::BinaryHeap::new();
        for i in (0..h * w).filter(|i| i / w == 0 || i / w == h - 1 || i % w == 0 || i % w == w - 1) {
            seen[i] = true;
            heap.push(Low(out[i], i));
        }
        let mut level = Vec::new();                          // les cases noyées : à la même cote, sans passer par le tas
        while let Some(Low(z, i)) = heap.pop() {
            level.push(i);
            while let Some(i) = level.pop() {
                for q in around(i, h, w) {
                    if !seen[q] {
                        seen[q] = true;
                        if out[q] <= z {
                            out[q] = z;
                            level.push(q);
                        } else {
                            heap.push(Low(out[q], q));
                        }
                    }
                }
            }
        }
        out
    });
    Ok(Some(bytes_f64(py, &out)?))
}

/// Une passe de `galbe.smooth` : la moyenne 3 × 3 (bords répétés), dans `zone` seulement si elle est donnée.
#[pyfunction]
#[pyo3(signature = (map, zone, h, w))]
fn vol_mean<'py>(
    py: Python<'py>,
    map: &Bound<'py, PyAny>,
    zone: Option<&Bound<'py, PyAny>>,
    h: usize,
    w: usize,
) -> PyResult<Option<Out<'py>>> {
    let Some(m) = map_of(py, map, h, w)? else { return Ok(None) };
    let zone = zone.map(|z| mask_of(py, z, h * w)).transpose()?;
    let out = py.allow_threads(|| {
        let mut out = vec![0.0; h * w];
        each_row(&mut out, w, h * w * 4, |j, row| {
            let line = |k: usize| &m[k * w..(k + 1) * w];
            let near = [line(j.saturating_sub(1)), line(j), line((j + 1).min(h - 1))];
            for (i, v) in row.iter_mut().enumerate() {
                if zone.as_ref().is_some_and(|z| z[j * w + i] == 0) {
                    *v = near[1][i];
                    continue;
                }
                let (a, b) = (i.saturating_sub(1), (i + 1).min(w - 1));
                *v = near.iter().fold(0.0, |s, l| s + l[a] + l[i] + l[b]) / 9.0;
            }
        });
        out
    });
    Ok(Some(bytes_f64(py, &out)?))
}

/// `relief_wrap`, enroulement sphérique : la longueur du chemin de (ax, ay) à chaque point des lignes `ys` (colonnes
/// `xs`), mesurée sur la carte en `steps` pas.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn vol_rays<'py>(
    py: Python<'py>,
    map: &Bound<'py, PyAny>,
    h: usize,
    w: usize,
    at: (f64, f64, f64),
    xs: &Bound<'py, PyAny>,
    ys: &Bound<'py, PyAny>,
    from: (f64, f64),
    steps: usize,
) -> PyResult<Option<Out<'py>>> {
    let (Some(m), Some(xs), Some(ys)) = (map_of(py, map, h, w)?, floats(py, xs, 1)?, floats(py, ys, 1)?) else {
        return Ok(None);
    };
    let ((x0, y1, res), (ax, ay)) = (at, from);
    if !(res > 1e-9 && [x0, y1, ax, ay].iter().all(|v| v.abs() < HUGE)) || steps == 0 {
        return Ok(None);
    }
    let out = py.allow_threads(|| {
        let z = |x: f64, y: f64| {
            let fx = ((x - x0) / res - 0.5).max(0.0).min(w as f64 - 1.0);
            let fy = ((y1 - y) / res - 0.5).max(0.0).min(h as f64 - 1.0);
            let (i0, j0) = (fx as usize, fy as usize);
            let (i1, j1) = ((i0 + 1).min(w - 1), (j0 + 1).min(h - 1));
            let (u, v) = (fx - i0 as f64, fy - j0 as f64);
            (m[j0 * w + i0] * (1.0 - u) + m[j0 * w + i1] * u) * (1.0 - v)
                + (m[j1 * w + i0] * (1.0 - u) + m[j1 * w + i1] * u) * v
        };
        let start = z(ax, ay);
        let mut out = vec![0.0; xs.len() * ys.len()];
        each_row(&mut out, xs.len(), xs.len() * ys.len() * steps * 4, |j, row| {
            let dy = ys[j] - ay;
            for (v, &x) in row.iter_mut().zip(&xs) {
                let dx = x - ax;
                let step = dx.hypot(dy) / steps as f64;
                let mut before = start;
                for k in 1..=steps {
                    let t = k as f64 / steps as f64;
                    let now = z(ax + dx * t, ay + dy * t);
                    *v += step.hypot(now - before);
                    before = now;
                }
            }
        });
        out
    });
    Ok(Some(bytes_f64(py, &out)?))
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("VOL_API", VOL_API)?;
    m.add_function(wrap_pyfunction!(vol_math, m)?)?;
    m.add_function(wrap_pyfunction!(vol_sum, m)?)?;
    m.add_function(wrap_pyfunction!(vol_unique, m)?)?;
    m.add_function(wrap_pyfunction!(vol_edges, m)?)?;
    m.add_function(wrap_pyfunction!(vol_components, m)?)?;
    m.add_function(wrap_pyfunction!(vol_heights, m)?)?;
    m.add_function(wrap_pyfunction!(vol_heightmap, m)?)?;
    m.add_function(wrap_pyfunction!(vol_surface, m)?)?;
    m.add_function(wrap_pyfunction!(vol_outline, m)?)?;
    m.add_function(wrap_pyfunction!(vol_rdp, m)?)?;
    m.add_function(wrap_pyfunction!(vol_thin, m)?)?;
    m.add_function(wrap_pyfunction!(vol_skeleton, m)?)?;
    m.add_function(wrap_pyfunction!(vol_fit, m)?)?;
    m.add_function(wrap_pyfunction!(vol_bspline, m)?)?;
    m.add_function(wrap_pyfunction!(vol_nearest, m)?)?;
    m.add_function(wrap_pyfunction!(vol_seam, m)?)?;
    m.add_function(wrap_pyfunction!(vol_step, m)?)?;
    m.add_function(wrap_pyfunction!(vol_inside, m)?)?;
    m.add_function(wrap_pyfunction!(vol_edt, m)?)?;
    m.add_function(wrap_pyfunction!(vol_border, m)?)?;
    m.add_function(wrap_pyfunction!(vol_fill, m)?)?;
    m.add_function(wrap_pyfunction!(vol_mean, m)?)?;
    m.add_function(wrap_pyfunction!(vol_rays, m)?)?;
    Ok(())
}
