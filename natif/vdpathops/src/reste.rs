//! Restes de calcul Python (`core/reste_native.py`) : chaînage des arêtes de l'axe médian (`advanced._medial_axis`),
//! relief d'un balayage entre deux chemins (`sweep.two_rails_field`).
//!
//! Mêmes valeurs que Python et numpy, au bit près : mêmes opérations dans le même ordre, `round(v, 5)` par l'écriture
//! décimale exacte, `hypot` de la bibliothèque C. Une valeur hors de l'ordinaire : None, le code Python fait le calcul.

use std::collections::hash_map::Entry;
use std::collections::HashMap;

use pyo3::buffer::PyBuffer;
use pyo3::prelude::*;
use pyo3::types::PyBytes;

use crate::gil;

/// Version des fonctions (lue par `core/reste_native.py`).
pub const RESTE_API: i32 = 1;
/// Au-delà, laissé au code Python.
const LIMIT: f64 = 1e9;

fn floats(py: Python<'_>, o: &Bound<'_, PyAny>) -> PyResult<Vec<f64>> {
    PyBuffer::<f64>::get(o)?.to_vec(py)
}

fn sane(v: &[f64]) -> bool {
    v.iter().all(|x| x.abs() <= LIMIT)
}

fn raw(v: &[f64]) -> Vec<u8> {
    v.iter().flat_map(|x| x.to_ne_bytes()).collect()
}

// --- axe médian ------------------------------------------------------------------------------------------------------

/// `round(v, 5)` de Python : la valeur décimale exacte arrondie, au pair à égalité. Loin d'une égalité, l'entier le plus
/// proche de v × 10⁵ est sûr, et sa division par 10⁵ (deux entiers exacts) est le nombre le plus proche du décimal.
#[inline]
fn round5(v: f64) -> f64 {
    let t = v * 1e5;
    let n = t.round();
    if n.abs() < 9e15 && n != 0.0 && ((t - n).abs() - 0.5).abs() > 1e-3 + t.abs() * 1e-15 && t.abs() < 1e12 {
        return n / 1e5;
    }
    format!("{v:.5}").parse().unwrap_or(f64::NAN)
}

type P = (f64, f64);

/// Le même nœud que Python : 0 et −0 sont égaux.
#[inline]
fn key(p: P) -> (u64, u64) {
    ((p.0 + 0.0).to_bits(), (p.1 + 0.0).to_bits())
}

/// Voisins d'un nœud, dans l'ordre où ils arrivent : (n° du nœud, son point tel qu'il est écrit dans l'arête).
struct Node {
    at: P,
    next: Vec<(u32, P)>,
}

struct Walk {
    nodes: Vec<Node>,
    used: std::collections::HashSet<(u32, u32)>,
    out: Vec<f64>,
    ends: Vec<f64>,
}

impl Walk {
    fn seen(&self, a: u32, b: u32) -> bool {
        self.used.contains(&(a.min(b), a.max(b)))
    }

    fn walk(&mut self, start: u32, nxt: (u32, P)) {
        let from = self.nodes[start as usize].at;
        self.out.extend([from.0, from.1, nxt.1 .0, nxt.1 .1]);
        self.used.insert((start.min(nxt.0), start.max(nxt.0)));
        let (mut prev, mut cur) = (start, nxt.0);
        while let [a, b] = self.nodes[cur as usize].next[..] {
            let n2 = if b.0 == prev { a } else { b };
            if !self.used.insert((cur.min(n2.0), cur.max(n2.0))) {
                break;
            }
            self.out.extend([n2.1 .0, n2.1 .1]);
            prev = cur;
            cur = n2.0;
        }
        self.ends.push((self.out.len() / 2) as f64);
    }
}

fn node(ids: &mut HashMap<(u64, u64), u32>, nodes: &mut Vec<Node>, p: P) -> u32 {
    match ids.entry(key(p)) {
        Entry::Occupied(e) => *e.get(),
        Entry::Vacant(e) => {
            nodes.push(Node { at: p, next: Vec::new() });
            *e.insert(nodes.len() as u32 - 1)
        }
    }
}

/// Les arêtes (k, 4), arrondies à 1e-5, chaînées par leurs nœuds de degré 2 : (points des lignes à la suite, rang d'après
/// le dernier de chacune), en octets ; None : au code Python.
#[pyfunction]
fn axis_chains<'py>(py: Python<'py>, edges: &Bound<'py, PyAny>)
    -> PyResult<Option<(Bound<'py, PyBytes>, Bound<'py, PyBytes>)>> {
    let e = floats(py, edges)?;
    if e.len() % 4 != 0 || e.len() / 4 > u32::MAX as usize / 4 || !sane(&e) {
        return Ok(None);
    }
    let (out, ends) = gil::run(py, e.len() > 16_384, || {
        let mut ids = HashMap::new();
        let mut nodes: Vec<Node> = Vec::new();
        for q in e.chunks_exact(4) {
            let (a, b) = ((round5(q[0]), round5(q[1])), (round5(q[2]), round5(q[3])));
            if a == b {
                continue;                                // arête nulle
            }
            let ia = node(&mut ids, &mut nodes, a);
            nodes[ia as usize].next.push((0, b));        // (le n° de b : juste après, dans l'ordre de Python)
            let ib = node(&mut ids, &mut nodes, b);
            nodes[ib as usize].next.push((ia, a));
            if let Some(last) = nodes[ia as usize].next.last_mut() {
                last.0 = ib;
            }
        }
        let n = nodes.len() as u32;
        let mut w = Walk { nodes, used: Default::default(), out: Vec::new(), ends: Vec::new() };
        for round in 0..2 {                              // d'abord depuis les bouts et les carrefours, puis les boucles
            for v in 0..n {
                let k = w.nodes[v as usize].next.len();
                if round == 0 && k == 2 {
                    continue;
                }
                for i in 0..k {
                    let nxt = w.nodes[v as usize].next[i];
                    if !w.seen(v, nxt.0) {
                        w.walk(v, nxt);
                    }
                }
            }
        }
        (raw(&w.out), raw(&w.ends))
    });
    Ok(Some((PyBytes::new(py, &out), PyBytes::new(py, &ends))))
}

// --- balayage entre deux chemins ---------------------------------------------------------------------------------------

/// `np.interp(x, xp, fp)` (x fini, xp croissant).
fn interp(x: f64, xp: &[f64], fp: &[f64]) -> f64 {
    let n = xp.len();
    if x > xp[n - 1] {
        return fp[n - 1];
    }
    if x < xp[0] {
        return fp[0];
    }
    let j = xp.partition_point(|&q| q <= x) - 1;
    if j == n - 1 || xp[j] == x {
        return fp[j];
    }
    let slope = (fp[j + 1] - fp[j]) / (xp[j + 1] - xp[j]);
    let r = slope * (x - xp[j]) + fp[j];
    if r.is_nan() {
        let r = slope * (x - xp[j + 1]) + fp[j + 1];
        if r.is_nan() && fp[j] == fp[j + 1] {
            return fp[j];
        }
        return r;
    }
    r
}

struct Section {
    x: Vec<f64>,
    h: Vec<f64>,
    w: f64,
}

/// (hauteurs, atteint) de `sweep.two_rails_field` : `a` et `b`, les stations (n, 2) des deux chemins ; `xs`, `ys` : la
/// grille ; `x1`, `h1`, `x2`, `h2` : les deux profils (le second vide : un seul). Lignes `j0` à `j1` de la grille.
#[pyfunction]
#[pyo3(signature = (a, b, xs, ys, x1, h1, x2, h2, proportional, j0, j1))]
#[allow(clippy::too_many_arguments)]
fn rails_field<'py>(py: Python<'py>, a: &Bound<'py, PyAny>, b: &Bound<'py, PyAny>, xs: &Bound<'py, PyAny>,
    ys: &Bound<'py, PyAny>, x1: &Bound<'py, PyAny>, h1: &Bound<'py, PyAny>, x2: &Bound<'py, PyAny>,
    h2: &Bound<'py, PyAny>, proportional: bool, j0: usize, j1: usize)
    -> PyResult<Option<(Bound<'py, PyBytes>, Bound<'py, PyBytes>)>> {
    let (a, b, xs, ys) = (floats(py, a)?, floats(py, b)?, floats(py, xs)?, floats(py, ys)?);
    let section = |x: Vec<f64>, h: Vec<f64>| {
        let last = x.last().copied().unwrap_or(0.0);
        Section { w: if last == 0.0 { 1.0 } else { last }, x, h }
    };
    let s1 = section(floats(py, x1)?, floats(py, h1)?);
    let s2 = section(floats(py, x2)?, floats(py, h2)?);
    let up = |v: &[f64]| v.windows(2).all(|w| w[0] < w[1]);
    let fit = |s: &Section| s.x.len() == s.h.len() && up(&s.x) && sane(&s.x) && sane(&s.h);
    if a.len() != b.len() || a.len() % 2 != 0 || a.len() < 4 || xs.is_empty() || j0 > j1 || j1 > ys.len()
        || ![&a, &b, &xs, &ys].iter().all(|v| sane(v)) || !up(&xs) || s1.x.is_empty() || !fit(&s1) || !fit(&s2) {
        return Ok(None);
    }
    let (h, ok) = gil::run(py, true, || rails(&a, &b, &xs, &ys, &s1, &s2, proportional, j0, j1));
    Ok(Some((PyBytes::new(py, &raw(&h)), PyBytes::new(py, &ok))))
}

#[allow(clippy::too_many_arguments)]
fn rails(ra: &[f64], rb: &[f64], xs: &[f64], ys: &[f64], s1: &Section, s2: &Section, proportional: bool, j0: usize,
    j1: usize) -> (Vec<f64>, Vec<u8>) {
    let (n, nx) = (ra.len() / 2, xs.len());
    let two = !s2.x.is_empty();
    let mut h = vec![0.0f64; (j1 - j0) * nx];
    let mut ok = vec![0u8; (j1 - j0) * nx];
    let res = |v: &[f64]| if v.len() > 1 { (v[1] - v[0]).abs() } else { 1.0 };
    let (res_x, res_y) = (res(xs), res(ys));
    let at = |v: &[f64], i: usize| (v[2 * i], v[2 * i + 1]);
    let height = |v: f64, t: f64, width: f64| {
        let mut z = interp(v * s1.w, &s1.x, &s1.h);
        if two {
            z = (1.0 - t) * z + t * interp(v * s2.w, &s2.x, &s2.h);
        }
        if proportional {
            z = z * width / if two { (1.0 - t) * s1.w + t * s2.w } else { s1.w };
        }
        z
    };
    let clip = |v: f64| if v > 1.0 { 1.0 } else if v > 0.0 { v } else { 0.0 };
    for i in 0..n - 1 {
        let (a, b, c, d) = (at(ra, i), at(ra, i + 1), at(rb, i + 1), at(rb, i));
        let (lx, hx) = (a.0.min(b.0).min(c.0).min(d.0) - res_x, a.0.max(b.0).max(c.0).max(d.0) + res_x);
        let (ly, hy) = (a.1.min(b.1).min(c.1).min(d.1) - res_y, a.1.max(b.1).max(c.1).max(d.1) + res_y);
        let (i0, i1) = (xs.partition_point(|&x| x < lx), xs.partition_point(|&x| x <= hx));
        if i0 >= i1 {
            continue;
        }
        let (e, f) = ((b.0 - a.0, b.1 - a.1), (d.0 - a.0, d.1 - a.1));
        let g = (a.0 - b.0 + c.0 - d.0, a.1 - b.1 + c.1 - d.1);
        let cd = (c.0 - d.0, c.1 - d.1);
        let k2 = g.0 * f.1 - g.1 * f.0;
        let flat = k2.abs() < 1e-12;
        for (j, &y) in ys.iter().enumerate().take(j1).skip(j0) {
            if !(y >= ly && y <= hy) {
                continue;
            }
            let qy = y - a.1;
            for (ix, &x) in xs.iter().enumerate().take(i1).skip(i0) {
                let qx = x - a.0;
                let k1 = (e.0 * f.1 - e.1 * f.0) + (qx * g.1 - qy * g.0);
                let k0 = qx * e.1 - qy * e.0;
                let roots = if flat {
                    [-k0 / k1, f64::NAN]
                } else {
                    let q = k1 * k1 - 4.0 * k0 * k2;
                    if !(q >= 0.0) {
                        continue;
                    }
                    // deux nombres de même signe ajoutés, puis l'autre racine par le produit : rien ne s'annule
                    let s = -0.5 * (k1 + q.sqrt().copysign(k1));
                    [s / k2, k0 / s]
                };
                let cell = (j - j0) * nx + ix;
                for v in roots {
                    if !(v >= -1e-9 && v <= 1.0 + 1e-9) {
                        continue;
                    }
                    let (dx, dy) = (e.0 + g.0 * v, e.1 + g.1 * v);
                    let u = if dx.abs() >= dy.abs() { (qx - f.0 * v) / dx } else { (qy - f.1 * v) / dy };
                    if !(u >= -1e-9 && u <= 1.0 + 1e-9) {
                        continue;
                    }
                    let (cu, cv) = (clip(u), clip(v));
                    let t = (i as f64 + cu) / (n - 1) as f64;
                    let width = if proportional {
                        let (pa, pb) = ((a.0 + cu * e.0, a.1 + cu * e.1), (d.0 + cu * cd.0, d.1 + cu * cd.1));
                        (pb.0 - pa.0).hypot(pb.1 - pa.1)
                    } else {
                        0.0
                    };
                    let z = height(cv, t, width);
                    if ok[cell] == 0 || z > h[cell] {
                        h[cell] = z;
                    }
                    ok[cell] = 1;
                }
            }
        }
    }
    (h, ok)
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("RESTE_API", RESTE_API)?;
    m.add_function(wrap_pyfunction!(axis_chains, m)?)?;
    m.add_function(wrap_pyfunction!(rails_field, m)?)?;
    Ok(())
}
