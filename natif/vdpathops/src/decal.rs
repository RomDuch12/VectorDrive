//! Courbes parallèles exactes (`core/parallel.py` : Décaler, trait double, contour du trait) : la parallèle brute d'un
//! contour, ses croisements avec elle-même, les morceaux restés à la bonne distance, rechaînés ; et le contrôle d'un
//! décalage (un sommet trop près du tracé). Points minimaux (`core/curvefit.py`) : points des morceaux, recherche des
//! arcs, contrôle de l'écart. Croisements (`core/intersect.py`) : tracés aplatis, contours qui ne se recoupent pas.
//!
//! Même résultat que le Python au bit près : mêmes opérations flottantes dans le même ordre, sommes de Python refaites
//! ici, `sin`, `cos`, `atan2`, `acos`, `pow` de la bibliothèque C comme lui. Les longueurs n'y servent qu'à trancher
//! (« plus long que… ») : une borne suffit, et un cas serré rend la main. Sort de l'ordinaire (segment d'une autre
//! classe, poids nul, valeur non finie, courbe réduite à un point, deux croisements presque confondus) : None,
//! l'appelant refait tout en Python.

use crate::geom::{below, conic_cubics, conic_point, conic_split, cubic_point, cubic_split, hypot, lerp, near_seg, sq,
                  to_segment, within, Seg, SegKit, Track, P};
use crate::gil;
use pyo3::buffer::PyBuffer;
use pyo3::prelude::*;
use pyo3::types::{PyByteArray, PyList};
use std::collections::HashMap;
use std::f64::consts::PI;
use std::hint::black_box;
use std::sync::OnceLock;

/// Version de ce module, lue par `core/decal_native.py`.
pub const DECAL_API: i32 = 2;
/// À partir de ce nombre de segments, le verrou de Python est rendu pendant le calcul.
const GIL_MIN: usize = 60;
const EPS_T: f64 = 1e-9;

// --- segments --------------------------------------------------------------------------------------------------------

fn start(s: &Seg) -> P {
    match s {
        Seg::L(a, _) => *a,
        Seg::C(c) => c[0],
        Seg::Q(c, _) => c[0],
    }
}

fn end(s: &Seg) -> P {
    match s {
        Seg::L(_, b) => *b,
        Seg::C(c) => c[3],
        Seg::Q(c, _) => c[2],
    }
}

fn controls(s: &Seg) -> ([P; 4], usize) {
    match s {
        Seg::L(a, b) => ([*a, *b, *b, *b], 2),
        Seg::C(c) => (*c, 4),
        Seg::Q(c, _) => ([c[0], c[1], c[2], c[2]], 3),
    }
}

/// `seg.point(t)` (poids strictement positif, contrôlé à l'entrée : jamais de division par zéro)
#[inline]
fn point(s: &Seg, t: f64) -> P {
    match s {
        Seg::L(a, b) => lerp(*a, *b, t),
        Seg::C(c) => cubic_point(c, t),
        Seg::Q(c, w) => conic_point(c, *w, t).unwrap_or((f64::NAN, f64::NAN)),
    }
}

fn dist(p: P, q: P) -> f64 {
    hypot(q.0 - p.0, q.1 - p.1)
}

/// `dist(p, q) < tol`
#[inline]
fn closer(p: P, q: P, tol: f64) -> bool {
    let (dx, dy) = (q.0 - p.0, q.1 - p.1);
    let (d2, t2) = (dx * dx + dy * dy, tol * tol);
    if t2 > 1e-280 && t2 < 1e280 {
        if d2 < t2 * (1.0 - 1e-12) {
            return true;
        }
        if d2 > t2 * (1.0 + 1e-12) {
            return false;
        }
    }
    hypot(dx, dy) < tol
}

fn with_start(s: &Seg, p: P) -> Seg {
    match s {
        Seg::L(_, b) => Seg::L(p, *b),
        Seg::C(c) => Seg::C([p, c[1], c[2], c[3]]),
        Seg::Q(c, w) => Seg::Q([p, c[1], c[2]], *w),
    }
}

fn with_end(s: &Seg, p: P) -> Seg {
    match s {
        Seg::L(a, _) => Seg::L(*a, p),
        Seg::C(c) => Seg::C([c[0], c[1], c[2], p]),
        Seg::Q(c, w) => Seg::Q([c[0], c[1], p], *w),
    }
}

/// `v > 0` borné à [0, 1] comme `min(1.0, max(0.0, v))` de Python
#[inline]
fn unit(v: f64) -> f64 {
    let v = if v > 0.0 { v } else { 0.0 };
    if v < 1.0 { v } else { 1.0 }
}

fn left(v: P) -> P {
    let n = hypot(v.0, v.1);
    if n > 1e-15 { (-v.1 / n, v.0 / n) } else { (0.0, 0.0) }
}

fn start_tangent(s: &Seg) -> P {
    let (p, n) = controls(s);
    for q in &p[1..n] {
        let v = (q.0 - p[0].0, q.1 - p[0].1);
        if !within(v.0, v.1, 1e-12) {
            return v;
        }
    }
    (0.0, 0.0)
}

fn end_tangent(s: &Seg) -> P {
    let (p, n) = controls(s);
    for q in p[..n - 1].iter().rev() {
        let v = (p[n - 1].0 - q.0, p[n - 1].1 - q.1);
        if !within(v.0, v.1, 1e-12) {
            return v;
        }
    }
    (0.0, 0.0)
}

/// `trim.split_at`
fn split_at(s: &Seg, t: f64) -> (Seg, Seg) {
    match s {
        Seg::L(a, b) => {
            let m = lerp(*a, *b, t);
            (Seg::L(*a, m), Seg::L(m, *b))
        }
        Seg::C(c) => {
            let (p01, p12, p23) = (lerp(c[0], c[1], t), lerp(c[1], c[2], t), lerp(c[2], c[3], t));
            let (p012, p123) = (lerp(p01, p12, t), lerp(p12, p23, t));
            let m = lerp(p012, p123, t);
            (Seg::C([c[0], p01, p012, m]), Seg::C([m, p123, p23, c[3]]))
        }
        Seg::Q(c, w) => {
            let mix = |a: [f64; 3], b: [f64; 3]| {
                [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t]
            };
            let h0 = [c[0].0, c[0].1, 1.0];
            let h1 = [c[1].0 * w, c[1].1 * w, *w];
            let h2 = [c[2].0, c[2].1, 1.0];
            let (a, b) = (mix(h0, h1), mix(h1, h2));
            let m = mix(a, b);
            let pm = (m[0] / m[2], m[1] / m[2]);
            (Seg::Q([c[0], (a[0] / a[2], a[1] / a[2]), pm], a[2] / m[2].sqrt()),
             Seg::Q([pm, (b[0] / b[2], b[1] / b[2]), c[2]], b[2] / m[2].sqrt()))
        }
    }
}

/// `trim.sub_segment`
fn sub_segment(s: &Seg, t0: f64, t1: f64) -> Seg {
    if t0 <= EPS_T && t1 >= 1.0 - EPS_T {
        return *s;
    }
    if let Seg::Q(c, w) = s {
        let t0 = if t0 > 0.0 { t0 } else { 0.0 };
        let t1 = if t1 < 1.0 { t1 } else { 1.0 };
        let h = [[c[0].0, c[0].1, 1.0], [c[1].0 * w, c[1].1 * w, *w], [c[2].0, c[2].1, 1.0]];
        let blossom = |a: f64, b: f64| {
            let (c0, c1, c2) = ((1.0 - a) * (1.0 - b), (1.0 - a) * b + a * (1.0 - b), a * b);
            let g = |k: usize| c0 * h[0][k] + c1 * h[1][k] + c2 * h[2][k];
            [g(0), g(1), g(2)]
        };
        let (q0, q1, q2) = (blossom(t0, t0), blossom(t0, t1), blossom(t1, t1));
        return Seg::Q([(q0[0] / q0[2], q0[1] / q0[2]), (q1[0] / q1[2], q1[1] / q1[2]), (q2[0] / q2[2], q2[1] / q2[2])],
                      q1[2] / (q0[2] * q2[2]).sqrt());
    }
    let mut r = *s;
    if t1 < 1.0 - EPS_T {
        r = split_at(&r, t1).0;
    }
    if t0 > EPS_T {
        r = split_at(&r, t0 / t1).1;
    }
    r
}

/// `Conic.circle_params` : (centre, rayon) ; None : pas un arc de cercle.
fn circle(c: &[P; 3], w: f64) -> Option<(P, f64)> {
    const TOL: f64 = 1e-7;
    const SHAPE_TOL: f64 = 1e-5;
    const SHAPE_MAX: f64 = 1e-3;
    if !(0.0 < w && w < 1.0) {
        return None;
    }
    let (p0, p1, p2) = (c[0], c[1], c[2]);
    let (d0, d2) = (dist(p0, p1), dist(p2, p1));
    if (d0 - d2).abs() > TOL * d0.max(1.0) {
        return None;
    }
    let chord = dist(p0, p2);
    if chord < 1e-9 {
        return None;
    }
    let q = conic_point(c, w, 0.5)?;
    let (mx, my) = ((p0.0 + p2.0) / 2.0, (p0.1 + p2.1) / 2.0);
    let half = w.acos();
    let r = chord / 2.0 / half.sin();
    let (vx, vy) = (mx - p1.0, my - p1.1);
    let nv = hypot(vx, vy);
    if nv < 1e-9 {
        return None;
    }
    let h = r * half.cos();
    let o = (mx + vx / nv * h, my + vy / nv * h);
    let cap = SHAPE_MAX.max(TOL);
    let lim = (TOL * r.max(1.0)).min(cap);
    let off = |o: P, p: P, r: f64| (dist(o, p) - r).abs();
    if off(o, p0, r) <= lim && off(o, p2, r) <= lim && off(o, q, r) <= lim {
        return Some((o, r));
    }
    let a = chord / 2.0;
    let (ux, uy) = (mx - q.0, my - q.1);
    let f = hypot(ux, uy);
    if f < 1e-9 {
        return None;
    }
    let r = (a * a + f * f) / (2.0 * f);
    let o = (q.0 + ux / f * r, q.1 + uy / f * r);
    let lim = (TOL * r.max(1.0)).min(cap);
    if off(o, p0, r) > lim || off(o, p2, r) > lim {
        return None;
    }
    let lim = (TOL.max(SHAPE_TOL) * r.max(1.0)).min(cap);
    if off(o, conic_point(c, w, 0.25)?, r) > lim || off(o, conic_point(c, w, 0.75)?, r) > lim {
        return None;
    }
    Some((o, r))
}

/// `geom.arc_conics(center, r, r, start_deg, sweep_deg)`
fn arc(center: P, r: f64, start_deg: f64, sweep_deg: f64) -> Vec<Seg> {
    if sweep_deg.abs() < 1e-12 {
        return Vec::new();
    }
    let rad = PI / 180.0;
    let n = (sweep_deg.abs() / 90.0 - 1e-9).ceil().max(1.0);
    let step = sweep_deg * rad / n;
    let w = (step / 2.0).cos();
    let mut t = start_deg * rad;
    let (e, f, zero) = (0.0 + center.0, 0.0 + center.1, black_box(0.0));
    let put = |x: f64, y: f64| (r * x + zero * y + e, zero * x + r * y + f);
    let mut out = Vec::new();
    for _ in 0..n as usize {
        let (a0, a1) = (t, t + step);
        let k = 1.0 / w;
        let mid = a0 + step / 2.0;
        out.push(Seg::Q([put(a0.cos(), a0.sin()), put(mid.cos() * k, mid.sin() * k), put(a1.cos(), a1.sin())], w));
        t = a1;
    }
    out
}

// --- parallèle d'un segment ------------------------------------------------------------------------------------------

/// B'(t), B''(t)
#[inline]
fn cubic_d(c: &[P; 4], t: f64) -> (P, P) {
    let u = 1.0 - t;
    let one = |a: f64, b: f64, d: f64, e: f64| {
        (3.0 * (u * u * (b - a) + 2.0 * u * t * (d - b) + t * t * (e - d)),
         6.0 * (u * (d - 2.0 * b + a) + t * (e - 2.0 * d + b)))
    };
    let (x, y) = (one(c[0].0, c[1].0, c[2].0, c[3].0), one(c[0].1, c[1].1, c[2].1, c[3].1));
    ((x.0, y.0), (x.1, y.1))
}

/// Point et dérivée de la courbe parallèle ; None : cubique réduite à un point.
fn offset_point(c: &[P; 4], t: f64, d: f64) -> Option<(P, P)> {
    let b = cubic_point(c, t);
    let ((mut dx, mut dy), (mut ex, mut ey)) = cubic_d(c, t);
    let mut s2 = dx * dx + dy * dy;
    if s2 < 1e-24 {
        let tt = if t < 0.5 { (t + 1e-6).min(1.0) } else { (t - 1e-6).max(0.0) };
        ((dx, dy), (ex, ey)) = cubic_d(c, tt);
        s2 = dx * dx + dy * dy;
        if s2 < 1e-24 {
            return None;
        }
    }
    let s = s2.sqrt();
    let n = (-dy / s, dx / s);
    let k = dx * ex + dy * ey;
    let nx = -(ey * s2 - dy * k) / (s2 * s);
    let ny = (ex * s2 - dx * k) / (s2 * s);
    Some(((b.0 + d * n.0, b.1 + d * n.1), (dx + d * nx, dy + d * ny)))
}

fn offset_cubic(c: &[P; 4], d: f64, tol: f64, t0: f64, t1: f64, depth: u32, out: &mut Vec<Seg>) -> Option<()> {
    let ((a, da), (b, db)) = (offset_point(c, t0, d)?, offset_point(c, t1, d)?);
    let h = t1 - t0;
    let k = [a, (a.0 + da.0 * h / 3.0, a.1 + da.1 * h / 3.0), (b.0 - db.0 * h / 3.0, b.1 - db.1 * h / 3.0), b];
    let mut fits = true;
    if depth < 18 {
        for u in [0.2, 0.4, 0.5, 0.6, 0.8] {
            let (p, q) = (cubic_point(&k, u), offset_point(c, t0 + u * h, d)?.0);
            if !within(q.0 - p.0, q.1 - p.1, tol) {
                fits = false;
                break;
            }
        }
    }
    if fits {
        out.push(Seg::C(k));
        return Some(());
    }
    let m = (t0 + t1) / 2.0;
    offset_cubic(c, d, tol, t0, m, depth + 1, out)?;
    offset_cubic(c, d, tol, m, t1, depth + 1, out)
}

/// `offset_segment`
fn offset_segment(s: &Seg, d: f64, tol: f64, out: &mut Vec<Seg>) -> Option<()> {
    match s {
        Seg::L(a, b) => {
            let n = left((b.0 - a.0, b.1 - a.1));
            if n != (0.0, 0.0) {
                out.push(Seg::L((a.0 + d * n.0, a.1 + d * n.1), (b.0 + d * n.0, b.1 + d * n.1)));
            }
            Some(())
        }
        Seg::Q(c, w) => {
            if let Some((o, r)) = circle(c, *w) {
                let n = left(start_tangent(s));
                let side = if (c[0].0 - o.0) * n.0 + (c[0].1 - o.1) * n.1 > 0.0 { 1.0 } else { -1.0 };
                let nr = r + d * side;
                if nr > 1e-9 {
                    let k = nr / r;
                    let g = |q: P| (o.0 + (q.0 - o.0) * k, o.1 + (q.1 - o.1) * k);
                    out.push(Seg::Q([g(c[0]), g(c[1]), g(c[2])], *w));
                }
                return Some(());
            }
            let mut cubics = Vec::new();
            conic_cubics(c, *w, tol / 10.0, &mut cubics)?;
            for c in &cubics {
                offset_cubic(c, d, tol, 0.0, 1.0, 0, out)?;
            }
            Some(())
        }
        Seg::C(c) => offset_cubic(c, d, tol, 0.0, 1.0, 0, out),
    }
}

// --- croisements -----------------------------------------------------------------------------------------------------

/// `x ** 3` de numpy (`pow` de la bibliothèque C, jamais remplacé par x·x·x)
#[inline]
fn cube(x: f64) -> f64 {
    x.powf(black_box(3.0))
}

/// `np.linspace(0, 1, k + 1)[i]`
#[inline]
fn step_at(i: usize, k: usize) -> f64 {
    if i == k { 1.0 } else { i as f64 * (1.0 / k as f64) }
}

/// t, u, u³, 3u²t, 3ut², t³ de chaque point, par nombre de points (2 à 33)
type Row = [f64; 6];
fn bases(n: usize) -> &'static [Row] {
    static ALL: OnceLock<Vec<Vec<Row>>> = OnceLock::new();
    &ALL.get_or_init(|| (0..34).map(|n| (0..n).map(|i| {
        let t = if n < 2 { 0.0 } else { step_at(i, n - 1) };
        let u = 1.0 - t;
        [t, u, cube(u), 3.0 * u * u * t, 3.0 * u * t * t, cube(t)]
    }).collect()).collect())[n]
}

/// Somme de Python (3.12 et suivants : compensée)
pub(crate) fn py_sum(v: impl Iterator<Item = f64>) -> f64 {
    let (mut s, mut c) = (0.0f64, 0.0f64);
    for x in v {
        let t = s + x;
        c += if s.abs() >= x.abs() { (s - t) + x } else { (x - t) + s };
        s = t;
    }
    if c != 0.0 && c.is_finite() { s + c } else { s }
}

fn curve_at(s: &Seg, r: &Row) -> P {
    let [t, u, a, b, c, d] = *r;
    match s {
        Seg::L(p, q) => if t == 0.0 { *p } else { *q },
        Seg::C(k) => (a * k[0].0 + b * k[1].0 + c * k[2].0 + d * k[3].0,
                      a * k[0].1 + b * k[1].1 + c * k[2].1 + d * k[3].1),
        Seg::Q(k, w) => {
            let (a, b, c) = (u * u, 2.0 * w * u * t, t * t);
            let s = a + b + c;
            ((a * k[0].0 + b * k[1].0 + c * k[2].0) / s, (a * k[0].1 + b * k[1].1 + c * k[2].1) / s)
        }
    }
}

/// `trim._samples` : les points rangés à la suite dans `out` ; leur nombre.
fn samples(s: &Seg, out: &mut Vec<P>) -> usize {
    let n = if let Seg::L(..) = s {
        2
    } else {
        let (p, n) = controls(s);
        let l = py_sum((1..n).map(|i| hypot(p[i].0 - p[i - 1].0, p[i].1 - p[i - 1].1)));
        ((l / 0.25).ceil() + 1.0).clamp(5.0, 33.0) as usize
    };
    out.extend(bases(n).iter().map(|r| curve_at(s, r)));
    n
}

fn deriv(s: &Seg, t: f64) -> P {
    let h = 1e-7;
    let (a, b) = (if t - h > 0.0 { t - h } else { 0.0 }, if t + h < 1.0 { t + h } else { 1.0 });
    let (p, q) = (point(s, a), point(s, b));
    ((q.0 - p.0) / (b - a), (q.1 - p.1) / (b - a))
}

/// `trim._newton`, ses résultats à garder (écart de 1e-7 au plus) ou rien
fn newton(sa: &Seg, sb: &Seg, mut ta: f64, mut tb: f64) -> Option<P> {
    for _ in 0..30 {
        let (a, b) = (point(sa, ta), point(sb, tb));
        let (fx, fy) = (a.0 - b.0, a.1 - b.1);
        if closer((0.0, 0.0), (fx, fy), 1e-12) {
            break;
        }
        let (da, db) = (deriv(sa, ta), deriv(sb, tb));
        let det = -da.0 * db.1 + da.1 * db.0;
        if det.abs() < 1e-18 {
            break;
        }
        let dta = (-fx * -db.1 + fy * -db.0) / det;
        let dtb = (-da.0 * fy + da.1 * fx) / det;
        ta = unit(ta + dta);
        tb = unit(tb + dtb);
    }
    let (a, b) = (point(sa, ta), point(sb, tb));
    within(a.0 - b.0, a.1 - b.1, 1e-7).then_some((ta, tb))
}

/// `trim.segment_crossings`
fn segment_crossings(sa: &Seg, sb: &Seg) -> Vec<P> {
    let (mut p, mut q) = (Vec::with_capacity(33), Vec::with_capacity(33));
    let (na, nb) = (samples(sa, &mut p), samples(sb, &mut q));
    let (ba, bb) = (bases(na), bases(nb));
    let lines = matches!((sa, sb), (Seg::L(..), Seg::L(..)));
    let mut out = Vec::new();
    for i in 0..na - 1 {
        let r = (p[i + 1].0 - p[i].0, p[i + 1].1 - p[i].1);
        for j in 0..nb - 1 {
            let s = (q[j + 1].0 - q[j].0, q[j + 1].1 - q[j].1);
            let den = r.0 * s.1 - r.1 * s.0;
            if !(den.abs() > 1e-18) {
                continue;
            }
            let w = (q[j].0 - p[i].0, q[j].1 - p[i].1);
            let t = (w.0 * s.1 - w.1 * s.0) / den;
            let u = (w.0 * r.1 - w.1 * r.0) / den;
            if !(t >= -1e-6 && t <= 1.0 + 1e-6 && u >= -1e-6 && u <= 1.0 + 1e-6) {
                continue;
            }
            let ta = ba[i][0] + (ba[i + 1][0] - ba[i][0]) * unit(t);
            let tb = bb[j][0] + (bb[j + 1][0] - bb[j][0]) * unit(u);
            if lines {
                out.push((ta, tb));
            } else {
                out.extend(newton(sa, sb, ta, tb));
            }
        }
    }
    out.sort_by(|a, b| a.0.total_cmp(&b.0).then(a.1.total_cmp(&b.1)));
    let mut uniq: Vec<P> = Vec::new();
    for (ta, tb) in out {
        if uniq.last().is_none_or(|l| (ta - l.0).abs() > 1e-7 || (tb - l.1).abs() > 1e-7) {
            uniq.push((ta, tb));
        }
    }
    uniq
}

/// Produit exact de deux nombres : (arrondi, reste)
#[inline]
fn two_prod(a: f64, b: f64) -> P {
    let p = a * b;
    (p, a.mul_add(b, -p))
}

#[inline]
fn two_diff(a: f64, b: f64) -> P {
    let x = a - b;
    let v = a - x;
    (x, (a - (x + v)) + (v - b))
}

/// Côté de c par rapport à [a, b] (−1, 0, 1), comme GEOS : le calcul simple s'il est net, sinon en double précision
/// doublée ; None : trop serré pour en répondre.
fn side(a: P, b: P, c: P) -> Option<i32> {
    let (l, r) = ((a.0 - c.0) * (b.1 - c.1), (a.1 - c.1) * (b.0 - c.0));
    let det = l - r;
    let sum = l.abs() + r.abs();
    if det.abs() > 1e-15 * sum {
        return Some(if det > 0.0 { 1 } else { -1 });
    }
    let mul = |p: P, q: P| {
        let (h, e) = two_prod(p.0, q.0);
        (h, e + (p.0 * q.1 + p.1 * q.0))
    };
    let (p, q) = (mul(two_diff(a.0, c.0), two_diff(b.1, c.1)), mul(two_diff(a.1, c.1), two_diff(b.0, c.0)));
    let d = (p.0 - q.0) + (p.1 - q.1);                  // (p.0 et q.0 sont voisins : leur différence est exacte)
    if d == 0.0 {
        return Some(0);
    }
    if d.abs() < 1e-29 * sum {
        return None;
    }
    Some(if d > 0.0 { 1 } else { -1 })
}

/// Deux arêtes se touchent-elles ? (prédicat `intersects` de GEOS ; leurs cadres se touchent déjà)
fn touch(a0: P, a1: P, b0: P, b1: P) -> Option<bool> {
    if side(a0, a1, b0)? * side(a0, a1, b1)? > 0 {
        return Some(false);
    }
    Some(side(b0, b1, a0)? * side(b0, b1, a1)? <= 0)
}

type Bounds = (f64, f64, f64, f64);

fn bounds(p: &[P]) -> Bounds {
    p.iter().fold((f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY),
                  |b, p| (b.0.min(p.0), b.1.min(p.1), b.2.max(p.0), b.3.max(p.1)))
}

#[inline]
fn apart(a: &Bounds, b: &Bounds) -> bool {
    a.0 > b.2 || b.0 > a.2 || a.1 > b.3 || b.1 > a.3
}

/// `round(x, digits)` de Python
fn py_round(x: f64, digits: usize) -> f64 {
    format!("{x:.digits$}").parse().unwrap_or(f64::NAN)
}

/// Les paramètres, arrondis à 1e-12, où le contour se recoupe (`trim.self_crossings`) ; None : deux croisements presque
/// confondus, dont l'ordre de recherche déciderait.
fn self_cuts(segs: &[Seg], closed: bool) -> Option<Vec<f64>> {
    let n = segs.len();
    let mut cuts = Vec::new();
    if n < 3 {
        return Some(cuts);
    }
    let mut pts: Vec<P> = Vec::new();
    let mut at = Vec::with_capacity(n + 1);
    let mut boxes = Vec::with_capacity(n);
    for s in segs {
        let k = pts.len();
        at.push(k);
        samples(s, &mut pts);
        boxes.push(bounds(&pts[k..]));
    }
    at.push(pts.len());
    if !pts.iter().all(|p| p.0.is_finite() && p.1.is_finite()) {
        return None;
    }
    let mut order: Vec<usize> = (0..n).collect();
    order.sort_by(|a, b| boxes[*a].0.total_cmp(&boxes[*b].0));
    let mut seen: HashMap<(u64, u64), P> = HashMap::new();
    let mut first: Vec<usize> = Vec::new();
    for (o, &x) in order.iter().enumerate() {
        let bx = boxes[x];
        for &y in &order[o + 1..] {
            let by = boxes[y];
            if by.0 > bx.2 {
                break;
            }
            if apart(&bx, &by) {
                continue;
            }
            let (i, j) = if x < y { (x, y) } else { (y, x) };
            if j < i + 2 || closed && i == 0 && j == n - 1 {
                continue;
            }
            let (p, q) = (&pts[at[i]..at[i + 1]], &pts[at[j]..at[j + 1]]);
            let (ta, tb) = (bases(p.len()), bases(q.len()));
            first.clear();
            first.extend((0..q.len() - 1).filter(|e| !apart(&bounds(&q[*e..*e + 2]), &boxes[i])));
            for a in 0..p.len() - 1 {
                let ba = bounds(&p[a..a + 2]);
                if apart(&ba, &boxes[j]) {
                    continue;
                }
                for &b in &first {
                    if apart(&ba, &bounds(&q[b..b + 2])) {
                        continue;
                    }
                    let (r, s) = ((p[a + 1].0 - p[a].0, p[a + 1].1 - p[a].1),
                                  (q[b + 1].0 - q[b].0, q[b + 1].1 - q[b].1));
                    let den = r.0 * s.1 - r.1 * s.0;
                    if !(den.abs() > 1e-18) || !touch(p[a], p[a + 1], q[b], q[b + 1])? {
                        continue;
                    }
                    let w = (q[b].0 - p[a].0, q[b].1 - p[a].1);
                    let u = unit((w.0 * s.1 - w.1 * s.0) / den);
                    let v = unit((w.0 * r.1 - w.1 * r.0) / den);
                    let mut t = (ta[a][0] + (ta[a + 1][0] - ta[a][0]) * u, tb[b][0] + (tb[b + 1][0] - tb[b][0]) * v);
                    if !matches!((&segs[i], &segs[j]), (Seg::L(..), Seg::L(..))) {
                        match newton(&segs[i], &segs[j], t.0, t.1) {
                            Some(r) => t = r,
                            None => continue,
                        }
                    }
                    let (ga, gb) = (i as f64 + t.0, j as f64 + t.1);
                    if gb - ga <= 1e-7 || closed && ga < 1e-7 && gb > n as f64 - 1e-7 {
                        continue;
                    }
                    let cut = (py_round(ga, 12), py_round(gb, 12));
                    let key = ((py_round(ga, 7) + 0.0).to_bits(), (py_round(gb, 7) + 0.0).to_bits());
                    match seen.get(&key) {
                        None => {
                            seen.insert(key, cut);
                            cuts.push(cut.0);
                            cuts.push(cut.1);
                        }
                        Some(old) if *old == cut => {}
                        Some(_) => return None,
                    }
                }
            }
        }
    }
    Some(cuts)
}

// --- la parallèle brute ----------------------------------------------------------------------------------------------

/// `_without_specks`
fn without_specks(segs: &[Seg], closed: bool, eps: f64) -> Vec<Seg> {
    let mut out: Vec<Seg> = Vec::with_capacity(segs.len());
    for s in segs {
        let (p, n) = controls(s);
        if p[..n].iter().all(|q| within(q.0 - p[0].0, q.1 - p[0].1, eps)) {
            continue;
        }
        match out.last() {
            Some(l) if end(l) != p[0] => {
                let e = end(l);
                out.push(with_start(s, e));
            }
            _ => out.push(*s),
        }
    }
    let n = out.len();
    if n == 0 {
        return out;
    }
    if closed {
        if n > 1 && end(&out[n - 1]) != start(&out[0]) {
            out[n - 1] = with_end(&out[n - 1], start(&out[0]));
        }
    } else {
        let (a, b) = (start(&segs[0]), end(&segs[segs.len() - 1]));
        if start(&out[0]) != a {
            out[0] = with_start(&out[0], a);
        }
        if end(&out[n - 1]) != b {
            out[n - 1] = with_end(&out[n - 1], b);
        }
    }
    out
}

/// Un segment de la parallèle brute ; vrai : un pont provisoire par le sommet d'origine (`_Bridge`).
type Raw = (Seg, bool);

/// `_join`, raccords arrondis
fn join(acc: &mut Vec<Raw>, nxt: &mut Vec<Raw>, vertex: P, d: f64, t_in: P, t_out: P) {
    if acc.is_empty() || nxt.is_empty() {
        return;
    }
    let (a, b) = (end(&acc[acc.len() - 1].0), start(&nxt[0].0));
    if closer(a, b, 1e-9) {
        nxt[0] = (with_start(&nxt[0].0, a), false);
        return;
    }
    let deg = 180.0 / PI;
    let theta = (t_in.0 * t_out.1 - t_in.1 * t_out.0).atan2(t_in.0 * t_out.0 + t_in.1 * t_out.1) * deg;
    if theta * d < 0.0 || theta.abs() > 179.9 {
        let va = (a.0 - vertex.0, a.1 - vertex.1);
        let mut bow = arc(vertex, d.abs(), va.1.atan2(va.0) * deg, -(theta.abs().copysign(d)));
        if let Some(n) = bow.len().checked_sub(1) {
            bow[0] = with_start(&bow[0], a);
            bow[n] = with_end(&bow[n], b);
            acc.extend(bow.into_iter().map(|s| (s, false)));
            return;
        }
    }
    for i in (acc.len().saturating_sub(3)..acc.len()).rev() {
        for j in 0..nxt.len().min(3) {
            let hits = segment_crossings(&acc[i].0, &nxt[j].0);
            let Some(mut best) = hits.first().copied() else { continue };
            for h in &hits[1..] {
                if h.0 > best.0 || h.0 == best.0 && -h.1 > -best.1 {
                    best = *h;
                }
            }
            let (ta, tb) = best;
            let cut = if ta < 1.0 - 1e-12 { (split_at(&acc[i].0, ta).0, false) } else { acc[i] };
            let right = if tb > 1e-12 { split_at(&nxt[j].0, tb).1 } else { nxt[j].0 };
            acc.truncate(i);
            let e = end(&cut.0);
            acc.push(cut);
            nxt.drain(..=j);
            nxt.insert(0, (with_start(&right, e), false));
            return;
        }
    }
    if closer(a, b, 0.05 * d.abs()) {
        acc.push((Seg::L(a, b), false));
        return;
    }
    acc.push((Seg::L(a, vertex), true));
    acc.push((Seg::L(vertex, b), true));
}

/// `parallel_raw` ; vide : rien à cette distance.
fn raw_parallel(all: &[Seg], closed: bool, d: f64, tol: f64) -> Option<Vec<Raw>> {
    let segs = without_specks(all, closed, (d.abs() / 100.0).min(1e-3));
    let mut parts: Vec<(usize, Vec<Raw>)> = Vec::new();
    for (i, s) in segs.iter().enumerate() {
        let mut got = Vec::new();
        offset_segment(s, d, tol, &mut got)?;
        if !got.is_empty() {
            parts.push((i, got.into_iter().map(|s| (s, false)).collect()));
        }
    }
    let Some((i0, head)) = parts.first() else { return Some(Vec::new()) };
    let (i0, k) = (*i0, head.len());
    let mut acc = head.clone();
    let mut prev = i0;
    for (i, nxt) in parts.iter_mut().skip(1) {
        join(&mut acc, nxt, start(&segs[*i]), d, end_tangent(&segs[prev]), start_tangent(&segs[*i]));
        acc.append(nxt);
        prev = *i;
    }
    if closed {
        let mut nxt: Vec<Raw> = acc[..k.min(acc.len())].to_vec();
        let k = nxt.len();
        join(&mut acc, &mut nxt, start(&segs[i0]), d, end_tangent(&segs[prev]), start_tangent(&segs[i0]));
        if acc.len() >= k {
            nxt.extend_from_slice(&acc[k..]);
        }
        acc = nxt;
        if let Some(n) = acc.len().checked_sub(1) {
            let (a, b) = (end(&acc[n].0), start(&acc[0].0));
            if !within(b.0 - a.0, b.1 - a.1, 1e-9) && closer(a, b, 1e-6) {
                acc[n] = (with_end(&acc[n].0, b), false);
            }
        }
    }
    Some(acc)
}

// --- nettoyage -------------------------------------------------------------------------------------------------------

/// `_polyline(c, 1e-4)`
fn polyline(segs: &[Seg], closed: bool) -> Vec<P> {
    let tol = 1e-4;
    let mut out = vec![start(&segs[0])];
    for s in segs {
        let acc = match s {
            Seg::L(_, b) => {
                out.push(*b);
                continue;
            }
            Seg::C(c) => {
                let g = |a: P, b: P, c: P| hypot(a.0 - 2.0 * b.0 + c.0, a.1 - 2.0 * b.1 + c.1);
                6.0 * g(c[0], c[1], c[2]).max(g(c[1], c[2], c[3]))
            }
            Seg::Q(c, w) => {
                let flat = hypot(c[0].0 - 2.0 * c[1].0 + c[2].0, c[0].1 - 2.0 * c[1].1 + c[2].1);
                2.0 * flat * (1.0 / sq(w.max(1e-3))).max(1.0)
            }
        };
        let k = (acc / (8.0 * tol)).sqrt().ceil().clamp(2.0, 4000.0) as usize;
        for i in 1..=k {
            let t = step_at(i, k);
            let u = 1.0 - t;
            out.push(curve_at(s, &[t, u, cube(u), 3.0 * u * u * t, 3.0 * u * t * t, cube(t)]));
        }
    }
    let (a, b) = (out[0], out[out.len() - 1]);
    if closed && (a.0 - b.0).hypot(a.1 - b.1) > 1e-12 {
        out.push(a);
    }
    out
}

/// `trim.piece`
fn piece(segs: &[Raw], g0: f64, mut g1: f64) -> Vec<Seg> {
    let n = segs.len();
    if g1 <= g0 + 1e-12 {
        g1 += n as f64;
    }
    let mut out = Vec::new();
    let mut g = g0;
    while g < g1 - 1e-12 {
        let i = (g + 1e-12).floor();
        let t0 = g - i;
        let stop = if i + 1.0 < g1 { i + 1.0 } else { g1 };
        let t1 = stop - i;
        if t1 - t0 > 1e-12 {
            out.push(sub_segment(&segs[i as usize % n].0, if t0 > 0.0 { t0 } else { 0.0 },
                                 if t1 < 1.0 { t1 } else { 1.0 }));
        }
        g = stop;
    }
    out
}

/// Ces segments font-ils en tout au moins `lim` de long ? Leurs cordes et leurs polygones le bornent ; None : trop
/// serré.
fn longer(segs: &[Seg], lim: f64) -> Option<bool> {
    let (mut low, mut high) = (0.0, 0.0);
    for s in segs {
        low += (1..=4).map(|i| dist(point(s, (i - 1) as f64 / 4.0), point(s, i as f64 / 4.0))).sum::<f64>();
        let (p, n) = controls(s);
        high += (1..n).map(|i| dist(p[i - 1], p[i])).sum::<f64>();
    }
    if low > lim * (1.0 + 1e-6) {
        Some(true)
    } else if high < lim * (1.0 - 1e-6) {
        Some(false)
    } else {
        None
    }
}

/// `_far_runs` (huit sondes par segment)
fn far_runs(raw: &[Raw], closed: bool, g0: f64, g1: f64, r: f64, lim: f64, line: &Track) -> Option<Vec<P>> {
    let n = raw.len();
    let ok = |g: f64| {
        let mut i = g.floor();
        if !closed && i >= n as f64 {
            i = n as f64 - 1.0;
        }
        line.one(point(&raw[i as usize % n].0, g - i)) >= lim
    };
    let m = ((g1 - g0) * 8.0).ceil().max(16.0) as usize;
    let step = (g1 - g0) / m as f64;
    let gs: Vec<f64> = (0..=m).map(|i| if i == m { g1 } else { i as f64 * step + g0 }).collect();
    let good: Vec<bool> = gs.iter().map(|g| ok(*g)).collect();
    let mut runs = Vec::new();
    let mut from = good[0].then_some(g0);
    for a in 0..m {
        if good[a] == good[a + 1] {
            continue;
        }
        let (mut lo, mut hi) = (gs[a], gs[a + 1]);
        for _ in 0..40 {
            let mid = (lo + hi) / 2.0;
            if ok(mid) == good[a] {
                lo = mid;
            } else {
                hi = mid;
            }
        }
        if good[a] {
            runs.push((from?, lo));
            from = None;
        } else {
            from = Some(hi);
        }
    }
    if let Some(s) = from {
        runs.push((s, g1));
    }
    let mut out = Vec::new();
    for (a, b) in runs {
        if b - a > 1e-9 && longer(&piece(raw, a, b), 0.05 * r)? {
            out.push((a, b));
        }
    }
    Some(out)
}

/// `_chain`
fn chain(pieces: Vec<Vec<Seg>>) -> Vec<Vec<Seg>> {
    let head = |s: &Vec<Seg>| start(&s[0]);
    let tail = |s: &Vec<Seg>| end(&s[s.len() - 1]);
    let glue = |a: &mut Vec<Seg>, b: Vec<Seg>| {
        let e = end(&a[a.len() - 1]);
        a.push(with_start(&b[0], e));
        a.extend_from_slice(&b[1..]);
    };
    let mut left: std::collections::VecDeque<Vec<Seg>> = pieces.into();
    let mut out: Vec<Vec<Seg>> = Vec::new();
    while let Some(mut cur) = left.pop_front() {
        loop {
            let e = tail(&cur);
            let Some(k) = left.iter().position(|p| closer(head(p), e, 1e-6)) else { break };
            if closer(head(&cur), e, 1e-6) {
                break;
            }
            if let Some(p) = left.remove(k) {
                glue(&mut cur, p);
            }
        }
        out.push(cur);
    }
    'again: while out.len() > 1 {
        for i in 0..out.len() {
            for j in 0..out.len() {
                if i != j && closer(tail(&out[i]), head(&out[j]), 1e-6) && !closer(head(&out[i]), tail(&out[i]), 1e-6) {
                    let b = std::mem::take(&mut out[j]);
                    glue(&mut out[i], b);
                    out.remove(j);
                    continue 'again;
                }
            }
        }
        break;
    }
    out
}

/// `_close_gaps`
fn close_gaps(chains: Vec<Vec<Seg>>, limit: f64) -> Vec<Vec<Seg>> {
    let mut chains: std::collections::VecDeque<Vec<Seg>> = chains.into();
    let mut done = Vec::new();
    while let Some(mut cur) = chains.pop_front() {
        loop {
            let (e, own_start) = (end(&cur[cur.len() - 1]), start(&cur[0]));
            if closer(e, own_start, 1e-6) {
                break;
            }
            let mut best: Option<(usize, f64)> = None;
            for (i, c) in chains.iter().enumerate() {
                let d = dist(start(&c[0]), e);
                if best.is_none_or(|b| d < b.1) {
                    best = Some((i, d));
                }
            }
            let own = dist(own_start, e);
            match best {
                Some((i, d)) if d < if limit < own { limit } else { own } => {
                    if let Some(nxt) = chains.remove(i) {
                        cur.push(Seg::L(e, start(&nxt[0])));
                        cur.extend(nxt);
                    }
                }
                _ if own < limit => cur.push(Seg::L(e, own_start)),
                _ => break,
            }
        }
        done.push(cur);
    }
    done
}

type Loop = (Vec<Seg>, bool);

/// `_clean`
fn clean(raw: Vec<Raw>, closed: bool, d: f64, tol: f64, line: &Track) -> Option<Vec<Loop>> {
    let n = raw.len();
    let segs: Vec<Seg> = raw.iter().map(|r| r.0).collect();
    let mut cuts = self_cuts(&segs, closed)?;
    for (k, r) in raw.iter().enumerate() {
        if r.1 {
            cuts.push(k as f64);
            cuts.push((if closed { (k + 1) % n } else { k + 1 }) as f64);
        }
    }
    cuts.sort_by(f64::total_cmp);
    cuts.dedup();
    let whole = closed && cuts.is_empty();
    let mut b = Vec::with_capacity(cuts.len() + 2);
    if closed && !whole {
        b.extend_from_slice(&cuts);
        b.push(cuts[0] + n as f64);
    } else {
        b.push(0.0);
        b.extend_from_slice(&cuts);
        b.push(n as f64);
    }
    let r = d.abs();
    let lim = r - (10.0 * tol).max(1e-6);
    let mut spans: Vec<P> = Vec::new();
    let mut mixed = false;
    for (g0, g1) in b.windows(2).map(|w| (w[0], w[1])).filter(|(a, b)| b - a >= 1e-12) {
        if raw[((g0 + g1) / 2.0).floor() as usize % n].1 {
            continue;                                   // un pont : jamais gardé
        }
        let mut good = 0;
        for f in [0.25, 0.5, 0.75] {
            let gm = g0 + (g1 - g0) * f;
            let i = gm.floor();
            let p = point(&segs[i as usize % n], gm - i);
            if !(p.0.abs() < 1e100 && p.1.abs() < 1e100) {
                return None;
            }
            good += (line.one(p) >= lim) as u32;
        }
        match good {
            3 => spans.push((g0, g1)),
            0 => {}
            _ => {                                      // sondes en désaccord : une boucle que rien n'a vue
                mixed = true;
                spans.extend(far_runs(&raw, closed, g0, g1, r, lim, line)?);
            }
        }
    }
    if whole && !mixed {
        return Some(if spans.is_empty() { Vec::new() } else { vec![(segs, closed)] });
    }
    let mut out = chain(spans.iter().map(|(a, b)| piece(&raw, *a, *b)).filter(|p| !p.is_empty()).collect());
    if closed {
        out = close_gaps(out, r);
    }
    let mut res = Vec::new();
    for mut c in out {
        if !longer(&c, 1e-9)? {
            continue;
        }
        let k = c.len() - 1;
        let shut = closed && closer(end(&c[k]), start(&c[0]), 1e-6);
        if shut {
            c[k] = with_end(&c[k], start(&c[0]));
        }
        res.push((c, shut));
    }
    Some(res)
}

fn parallels(segs: &[Seg], closed: bool, ds: &[f64], tol: f64) -> Option<Vec<Vec<Loop>>> {
    let line = Track::from_points(polyline(segs, closed))?;
    ds.iter().map(|d| {
        let raw = raw_parallel(segs, closed, *d, tol)?;
        if raw.is_empty() {
            return Some(Vec::new());
        }
        if !raw.iter().all(|s| below(&s.0, 1e60)) {
            return None;
        }
        let out = clean(raw, closed, *d, tol, &line)?;
        out.iter().all(|c| c.0.iter().all(|s| below(s, 1e60))).then_some(out)
    }).collect()
}

// --- contrôle d'un décalage ------------------------------------------------------------------------------------------

/// Les points de `Contour.flatten(tol)`
fn flatten(segs: &[Seg], closed: bool, tol: f64) -> Option<Vec<P>> {
    let mut out = vec![start(segs.first()?)];
    let (mut cub, mut con) = (Vec::new(), Vec::new());
    for s in segs {
        match s {
            Seg::L(_, b) => out.push(*b),
            Seg::C(c) => {
                cub.push((*c, 0));
                while let Some((c, depth)) = cub.pop() {
                    if depth >= 16 || near_seg(c[1], c[0], c[3], tol) && near_seg(c[2], c[0], c[3], tol) {
                        out.push(c[3]);
                    } else {
                        let (a, b) = cubic_split(&c);
                        cub.push((b, depth + 1));
                        cub.push((a, depth + 1));
                    }
                }
            }
            Seg::Q(c, w) => {
                con.push(((*c, *w), 0));
                while let Some(((c, w), depth)) = con.pop() {
                    if depth >= 16 || near_seg(conic_point(&c, w, 0.5)?, c[0], c[2], tol)
                        && near_seg(conic_point(&c, w, 0.25)?, c[0], c[2], tol) {
                        out.push(c[2]);
                    } else {
                        let (a, b) = conic_split(&c, w)?;
                        con.push((b, depth + 1));
                        con.push((a, depth + 1));
                    }
                }
            }
        }
    }
    let (a, b) = (out[0], out[out.len() - 1]);
    if closed && !within(b.0 - a.0, b.1 - a.1, 1e-9) {
        out.push(a);
    }
    Some(out)
}

/// Un des points est-il à moins de `lim` d'une des lignes brisées ? Les segments rangés en cases de `lim` de côté au
/// moins : seules les neuf cases autour d'un point comptent. None : à faire en Python.
fn any_nearer(lines: &[Vec<P>], pts: &[Vec<P>], lim: f64, sides: bool) -> Option<bool> {
    let all = bounds(&lines.concat());
    let n: usize = lines.iter().map(|l| l.len()).sum();
    let (w, h) = (all.2 - all.0, all.3 - all.1);
    let cell = lim.max((w * h / n as f64).sqrt()).max(w.max(h) / 2000.0) * (1.0 + 1e-9);
    if !(cell > 1e-9 && cell < 1e9) {
        return None;
    }
    let (nx, ny) = ((w / cell) as i64 + 1, (h / cell) as i64 + 1);
    let col = |x: f64| ((x - all.0) / cell).floor() as i64;
    let row = |y: f64| ((y - all.1) / cell).floor() as i64;
    let mut cells: Vec<Vec<(P, P)>> = vec![Vec::new(); (nx * ny) as usize];
    for l in lines {
        for e in l.windows(2) {
            let b = bounds(e);
            for y in row(b.1).max(0)..=row(b.3).min(ny - 1) {
                for x in col(b.0).max(0)..=col(b.2).min(nx - 1) {
                    cells[(y * nx + x) as usize].push((e[0], e[1]));
                }
            }
        }
    }
    let near = |p: P| {
        let (x, y) = (col(p.0), row(p.1));
        ((y - 1).max(0)..=(y + 1).min(ny - 1)).any(|y| ((x - 1).max(0)..=(x + 1).min(nx - 1)).any(|x| {
            cells[(y * nx + x) as usize].iter().any(|(a, b)| to_segment(p, *a, *b) < lim)
        }))
    };
    // les sommets, et (`sides`) trois points de chaque côté assez long : un raccord droit peut couper sous la distance
    // entre deux bouts justes
    Some(pts.iter().any(|l| l.iter().any(|p| near(*p)) || sides && l.windows(2).any(|e| {
        let (a, b) = (e[0], e[1]);
        !within(b.0 - a.0, b.1 - a.1, 0.1 * lim) && [0.25, 0.5, 0.75].iter().any(|t| near(lerp(a, b, *t)))
    })))
}

// --- Python ----------------------------------------------------------------------------------------------------------

/// Segments ordinaires, poids strictement positifs ; None : à faire en Python.
fn load(kit: &SegKit, segs: &Bound<'_, PyList>) -> PyResult<Option<Vec<Seg>>> {
    Ok(kit.load(segs, 0, segs.len())?.filter(|v| v.iter().all(|s| !matches!(s, Seg::Q(_, w) if !(*w > 1e-9)))))
}

type Out<'py> = Vec<Vec<(Bound<'py, PyList>, bool)>>;

/// `parallel(contour, d, tol)` pour chaque distance de `ds`, raccords arrondis : [[(segments, fermé)…]…] ; `segs` :
/// ceux
/// du contour, fermeture comprise. None : à faire en Python.
#[pyfunction]
fn parallel_loops<'py>(kit: &SegKit, segs: &Bound<'py, PyList>, closed: bool, ds: Vec<f64>, tol: f64)
                       -> PyResult<Option<Out<'py>>> {
    let py = segs.py();
    let Some(v) = load(kit, segs)? else { return Ok(None) };
    if v.is_empty() || !(tol > 1e-9 && tol < 1.0) || !ds.iter().all(|d| d.abs() < 1e6 && d.abs() > 1e-9) {
        return Ok(None);
    }
    let Some(got) = gil::run(py, v.len() >= GIL_MIN, || parallels(&v, closed, &ds, tol)) else { return Ok(None) };
    got.iter().map(|loops| loops.iter().map(|(s, shut)| Ok((kit.list(py, s)?, *shut))).collect::<PyResult<Vec<_>>>())
        .collect::<PyResult<Vec<_>>>().map(Some)
}

/// `parallel.misses` : un point de `res` (`sides` : côtés compris) à moins de `lim` de `src` ? Contours : [(segments, fermé)], aplatis à `tol`.
/// None : à faire en Python.
#[pyfunction]
fn parallel_misses(py: Python<'_>, kit: &SegKit, res: Vec<(Bound<'_, PyList>, bool)>,
                   src: Vec<(Bound<'_, PyList>, bool)>,
                   tol: f64, lim: f64, sides: bool) -> PyResult<Option<bool>> {
    let mut both = Vec::new();
    for part in [&res, &src] {
        let mut got = Vec::new();
        for (segs, closed) in part {
            let Some(v) = load(kit, segs)? else { return Ok(None) };
            if !v.is_empty() {
                got.push((v, *closed));
            }
        }
        both.push(got);
    }
    if !(tol > 1e-9 && lim < 1e9) {
        return Ok(None);
    }
    let big = both.iter().flatten().map(|c| c.0.len()).sum::<usize>() >= 4 * GIL_MIN;
    Ok(gil::run(py, big, || {
        let mut flat = Vec::new();
        for part in &both {
            flat.push(part.iter().map(|(s, closed)| flatten(s, *closed, tol)).collect::<Option<Vec<_>>>()?);
        }
        if flat[0].is_empty() || flat[1].is_empty() || !(lim > 0.0) {
            return Some(false);
        }
        any_nearer(&flat[1], &flat[0], lim, sides)
    }))
}

// --- points minimaux (`core/curvefit.py`) ----------------------------------------------------------------------------

/// Les points de `curvefit._samples` de chaque segment, bout à bout (le départ d’un segment est l’arrivée du
/// précédent), et le rang où chacun commence, puis la fin.
fn run_flat(segs: &[Seg], tol: f64) -> Option<(Vec<P>, Vec<usize>)> {
    let (mut out, mut at) = (Vec::new(), vec![0]);
    for s in segs {
        let pts = match s {
            Seg::L(a, b) => vec![*a, ((a.0 + b.0) / 2.0, (a.1 + b.1) / 2.0), *b],
            _ => {
                let p = flatten(std::slice::from_ref(s), false, tol / 16.0)?;
                if p.len() < 5 { [0.0, 0.25, 0.5, 0.75, 1.0].iter().map(|t| point(s, *t)).collect() } else { p }
            }
        };
        out.extend_from_slice(&pts[if out.is_empty() { 0 } else { 1 }..]);
        at.push(out.len() - 1);
    }
    Some((out, at))
}

/// (points en octets, rang où chaque segment commence, puis la fin)
type Flat<'py> = (Bound<'py, PyByteArray>, Vec<usize>);

/// Les points d’une suite de segments, échantillonnés comme `curvefit._samples`, en octets (x, y, x, y…), et les rangs
/// où chaque segment commence, puis la fin. None : à faire en Python.
#[pyfunction]
fn run_points<'py>(kit: &SegKit, segs: &Bound<'py, PyList>, tol: f64) -> PyResult<Option<Flat<'py>>> {
    let Some(v) = load(kit, segs)? else { return Ok(None) };
    if v.is_empty() || !(tol > 1e-9) {
        return Ok(None);
    }
    let Some((pts, at)) = run_flat(&v, tol) else { return Ok(None) };
    Ok(Some((raw_points(segs.py(), &pts), at)))
}

/// Des points en octets : x, y, x, y…
fn raw_points<'py>(py: Python<'py>, pts: &[P]) -> Bound<'py, PyByteArray> {
    let mut raw = Vec::with_capacity(16 * pts.len());
    for p in pts {
        raw.extend_from_slice(&p.0.to_ne_bytes());
        raw.extend_from_slice(&p.1.to_ne_bytes());
    }
    PyByteArray::new(py, &raw)
}

// --- croisements (`core/intersect.py`) -------------------------------------------------------------------------------

/// Le départ du premier segment puis les points de `flatten(tol)` de chacun, en octets, et le rang où chaque segment
/// commence, puis la fin (`intersect._Flat`). None : à faire en Python.
#[pyfunction]
fn flat_points<'py>(kit: &SegKit, segs: &Bound<'py, PyList>, tol: f64) -> PyResult<Option<Flat<'py>>> {
    let Some(v) = load(kit, segs)? else { return Ok(None) };
    if v.is_empty() || !(tol > 1e-9) {
        return Ok(None);
    }
    let (mut out, mut at) = (vec![start(&v[0])], vec![0]);
    for s in &v {
        let Some(p) = flatten(std::slice::from_ref(s), false, tol) else { return Ok(None) };
        out.extend_from_slice(&p[1..]);
        at.push(out.len() - 1);
    }
    Ok(Some((raw_points(segs.py(), &out), at)))
}

/// Le contour ne se recoupe-t-il nulle part ? (`trim.self_crossings` sans aucun couple) ; None : à faire en Python.
#[pyfunction]
fn never_crosses(kit: &SegKit, segs: &Bound<'_, PyList>, closed: bool) -> PyResult<Option<bool>> {
    let Some(v) = load(kit, segs)? else { return Ok(None) };
    Ok(gil::run(segs.py(), v.len() > 500, || self_cuts(&v, closed)).map(|c| c.is_empty()))
}

/// v < lim ? None : trop près de la limite (à `gap` près) pour que le calcul de numpy en décide de même à coup sûr.
#[inline]
fn under(v: f64, lim: f64, gap: f64) -> Option<bool> {
    if (v - lim).abs() <= gap || v.is_nan() { None } else { Some(v < lim) }
}

/// `curvefit._fit_circle` trouve-t-il un cercle ? Les moindres carrés de numpy ne se refont pas au bit près : on ne
/// tranche que nettement (None sinon), et le cercle retenu est calculé en Python.
fn on_circle(p: &[P], tol: f64) -> Option<bool> {
    let n = p.len();
    if n < 3 {
        return Some(false);
    }
    let k = n as f64;
    let (s, e) = (p[0], p[n - 1]);
    let (dx, dy) = (e.0 - s.0, e.1 - s.1);
    let len = dx.hypot(dy);
    let m = p.iter().fold((0.0, 0.0), |a, q| (a.0 + q.0, a.1 + q.1));
    let m = (m.0 / k, m.1 / k);
    let (mut xx, mut xy, mut yy, mut xr, mut yr) = (0.0, 0.0, 0.0, 0.0, 0.0);
    for q in p {
        let (x, y) = (q.0 - m.0, q.1 - m.1);
        let r = x * x + y * y;
        xx += x * x;
        xy += x * y;
        yy += y * y;
        xr += x * r;
        yr += y * r;
    }
    let half = (xx + yy) / 2.0;
    let gap = ((xx - yy) / 2.0).hypot(xy);
    let (big, det) = (half + gap, xx * yy - xy * xy);
    if !(det > 1e-10 * big * big) {
        // presque alignés : un cercle immense (refusé), ou de diamètre la corde (loin des points du milieu)
        if len > 8.0 * tol {
            let wide = p.iter().map(|q| ((q.0 - s.0) * dy - (q.1 - s.1) * dx).abs() / len).fold(0.0, f64::max);
            let far = p.iter().map(|q| dist(*q, s).min(dist(*q, e))).fold(0.0, f64::max);
            if 1000.0 * R_MAX * wide < len * len && far > 4.0 * tol {
                return Some(false);
            }
        }
        return None;
    }
    let mut c = (m.0 + (xr * yy - yr * xy) / det / 2.0, m.1 + (yr * xx - xr * xy) / det / 2.0);
    if len > 1e-9 {
        let (nx, ny) = (-dy / len, dx / len);
        let mid = ((s.0 + e.0) / 2.0, (s.1 + e.1) / 2.0);
        let h = (c.0 - mid.0) * nx + (c.1 - mid.1) * ny;
        c = (mid.0 + nx * h, mid.1 + ny * h);
    }
    let r = (s.0 - c.0).hypot(s.1 - c.1);
    if !under(1e-6, r, 1e-8)? || !under(r, R_MAX, 1e-2 * R_MAX)? {
        return Some(false);
    }
    let off = p.iter().map(|q| ((q.0 - c.0).hypot(q.1 - c.1) - r).abs()).fold(0.0, f64::max);
    if !under(off, tol, 1e-4 * tol)? {
        return Some(false);
    }
    let mut last = (p[0].1 - c.1).atan2(p[0].0 - c.0);
    let (mut sweep, mut low, mut high) = (0.0, f64::INFINITY, f64::NEG_INFINITY);
    for q in &p[1..] {
        let a = (q.1 - c.1).atan2(q.0 - c.0);
        let mut d = a - last;
        last = a;
        if d > PI {
            d -= 2.0 * PI;
        } else if d < -PI {
            d += 2.0 * PI;
        }
        if d.abs() > PI - 1e-6 {
            return None;
        }
        sweep += d;
        low = d.min(low);
        high = d.max(high);
    }
    if !(sweep.abs() > 1e-6) {
        return None;
    }
    if under(if sweep > 0.0 { low } else { -high }, -1e-6, 1e-8)? {
        return Some(false);
    }
    if len <= 1e-9 { under((sweep.abs() - 2.0 * PI).abs(), 1e-3, 1e-6) } else { under(sweep.abs(), 2.0 * PI, 1e-6) }
}

/// `curvefit.R_MAX`
const R_MAX: f64 = 1e5;

fn table(py: Python<'_>, points: &Bound<'_, PyAny>) -> PyResult<Option<Vec<P>>> {
    let buf = PyBuffer::<f64>::get(points)?;
    if buf.dimensions() != 2 || buf.shape()[1] != 2 {
        return Ok(None);
    }
    let v = buf.to_vec(py)?;
    Ok(v.iter().all(|x| x.abs() < 1e60).then(|| v.chunks_exact(2).map(|c| (c[0], c[1])).collect()))
}

/// Les points d’un morceau lisse et les bornes de ses unités, pour y chercher des arcs (`curvefit._Run._longest_arc`).
#[pyclass(frozen, module = "vdpathops")]
struct ArcSearch {
    pts: Vec<P>,
    ends: Vec<usize>,
}

#[pymethods]
impl ArcSearch {
    /// `ends` : le rang du premier point de chaque unité, puis celui du dernier point de la dernière.
    #[staticmethod]
    fn of(py: Python<'_>, points: &Bound<'_, PyAny>, ends: Vec<usize>) -> PyResult<Option<ArcSearch>> {
        let Some(pts) = table(py, points)? else { return Ok(None) };
        let ok = ends.windows(2).all(|w| w[0] <= w[1]) && ends.last().is_some_and(|e| *e < pts.len());
        Ok(ok.then_some(ArcSearch { pts, ends }))
    }

    /// La fin de la plus longue suite d’unités depuis `u0` (avant `stop`) qui suit un cercle, 0 s’il n’y en a pas ;
    /// `line` : la première unité est une droite. None : à faire en Python.
    fn longest(&self, u0: usize, stop: usize, line: bool, tol: f64) -> Option<usize> {
        if u0 >= stop || stop >= self.ends.len() || !(tol > 0.0) {
            return None;
        }
        let fit = |v: usize| on_circle(&self.pts[self.ends[u0]..=self.ends[v]], tol);
        let mut lo = u0 + 1;
        let mut ok = fit(lo)?;
        if !ok && line && lo < stop {
            lo += 1;
            ok = fit(lo)?;
        }
        if !ok {
            return Some(0);
        }
        let (mut step, mut hi) = (1, None);
        while lo < stop {
            let v = stop.min(lo + step);
            if !fit(v)? {
                hi = Some(v);
                break;
            }
            lo = v;
            step *= 2;
        }
        if let Some(mut hi) = hi {
            while hi - lo > 1 {
                let mid = (lo + hi) / 2;
                if fit(mid)? { lo = mid } else { hi = mid }
            }
        }
        Some(lo)
    }
}

/// Chaque point de `a` est-il à `lim` au plus de la ligne `b` ? Les deux lignes se suivent : on repart du segment du
/// point précédent. None : trop près de la limite.
fn hugs(a: &[P], b: &[P], lim: f64) -> Option<bool> {
    let n = b.len() - 1;
    let (low, high) = (lim * (1.0 - 1e-12), lim * (1.0 + 1e-12));
    let mut at = 0;
    for p in a {
        let mut best = f64::INFINITY;
        for i in 0..n {
            let j = if at + i < n { at + i } else { at + i - n };
            let d = to_segment(*p, b[j], b[j + 1]);
            if d < best {
                best = d;
                if d <= low {
                    at = j;
                    break;
                }
            }
        }
        if best > low {
            return if best > high { Some(false) } else { None };
        }
    }
    Some(true)
}

/// `curvefit._deviation(a, b) <= lim` ; None : à faire en Python.
#[pyfunction]
fn lines_within(py: Python<'_>, a: &Bound<'_, PyAny>, b: &Bound<'_, PyAny>, lim: f64) -> PyResult<Option<bool>> {
    let (Some(a), Some(b)) = (table(py, a)?, table(py, b)?) else { return Ok(None) };
    if a.len() < 2 || b.len() < 2 || !(lim > 1e-12) {
        return Ok(None);
    }
    Ok(gil::run(py, a.len() + b.len() > 4000, || if hugs(&a, &b, lim)? { hugs(&b, &a, lim) } else { Some(false) }))
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("DECAL_API", DECAL_API)?;
    m.add_function(wrap_pyfunction!(parallel_loops, m)?)?;
    m.add_function(wrap_pyfunction!(parallel_misses, m)?)?;
    m.add_function(wrap_pyfunction!(run_points, m)?)?;
    m.add_function(wrap_pyfunction!(flat_points, m)?)?;
    m.add_function(wrap_pyfunction!(never_crosses, m)?)?;
    m.add_function(wrap_pyfunction!(lines_within, m)?)?;
    m.add_class::<ArcSearch>()?;
    Ok(())
}
