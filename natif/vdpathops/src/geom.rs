//! Tracés du dessin (`core/geom.py`) : transformer, englober, aplatir une suite de segments ; déformer un tracé
//! (enveloppe, enveloppe par courbes, courber le long d'un tracé : `core/envelope.py`, `coons.py`, `pathbend.py`) ; en
//! faire le chemin d'affichage de Qt (`ui/canvas.to_qpath`) ; mesurer la distance de points à un tracé
//! (`core/parallel.py`).
//!
//! Même résultat que le Python, au bit près : mêmes opérations flottantes, dans le même ordre ; `min` et `max` de Python
//! (le premier gagne, NaN compris) ; `hypot` de Python (`math.hypot`, qui n'est pas celui de la bibliothèque C) refait
//! ici ; `sin`, `cos`, `pow`, `fmod` de la bibliothèque C, comme Python. Tout ce qui sort de l'ordinaire (coordonnée qui
//! n'est pas un `float`, segment d'une autre classe, nombre non fini, division par zéro) rend None : l'appelant refait le
//! calcul en Python, qui rend ou lève ce qu'il a toujours rendu ou levé.
//!
//! Les segments (dataclasses figées à emplacements) sont lus et posés par les descripteurs de leur classe, sans passer
//! par la recherche d'attribut ni par `__init__` : l'essentiel du temps est la création des objets Python.

use crate::gil;
use pyo3::exceptions::PyTypeError;
use pyo3::ffi;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyList};
use std::hint::black_box;
use std::os::raw::c_int;

/// Version de ce module, lue par `core/geom_native.py`.
pub const GEOM_API: i32 = 1;
/// Déformation : à partir de ce nombre de segments, le verrou de Python est rendu pendant le calcul.
const GIL_MIN: usize = 1024;

pub(crate) type P = (f64, f64);

extern "C" {
    fn pow(x: f64, y: f64) -> f64;
}

/// `x ** 2` de Python (`pow` de la bibliothèque C, jamais remplacé par x·x).
#[inline]
pub(crate) fn sq(x: f64) -> f64 {
    unsafe { pow(x, black_box(2.0)) }
}

#[inline]
fn two_sum(a: f64, b: f64) -> P {
    let x = a + b;
    (x, (a - x) + b)
}

/// `math.hypot(x, y)` de Python 3.12 et 3.13 (`vector_norm`, produits et sommes sans perte).
pub(crate) fn hypot(x: f64, y: f64) -> f64 {
    let (x, y) = (x.abs(), y.abs());
    let max = if y > x { y } else { x };
    if x.is_infinite() || y.is_infinite() {
        return f64::INFINITY;
    }
    if x.is_nan() || y.is_nan() {
        return f64::NAN;
    }
    if max == 0.0 {
        return max;
    }
    if max < f64::MIN_POSITIVE {
        return f64::MIN_POSITIVE * hypot(x / f64::MIN_POSITIVE, y / f64::MIN_POSITIVE);
    }
    // max = m·2^e, m dans [0,5 ; 1[ : échelle 2^-e
    let e = ((max.to_bits() >> 52) & 0x7ff) as i64 - 1022;
    let scale = if e < 1023 { f64::from_bits(((1023 - e) as u64) << 52) } else { 2f64.powi(-1022) * 2f64.powi((1022 - e) as i32) };
    let (mut csum, mut f1, mut f2) = (1.0, 0.0, 0.0);
    for v in [x, y] {
        let v = v * scale;
        let hi = v * v;
        let lo = v.mul_add(v, -hi);
        let s = two_sum(csum, hi);
        csum = s.0;
        f1 += lo;
        f2 += s.1;
    }
    let h = (csum - 1.0 + (f1 + f2)).sqrt();
    let hi = -h * h;
    let lo = (-h).mul_add(h, -hi);
    let s = two_sum(csum, hi);
    csum = s.0;
    f1 += lo;
    f2 += s.1;
    let r = csum - 1.0 + (f1 + f2);
    (h + r / (2.0 * h)) / scale
}

/// `dist(p, q) <= tol` : tranché par les carrés quand c'est net.
#[inline]
pub(crate) fn within(dx: f64, dy: f64, tol: f64) -> bool {
    let (d2, t2) = (dx * dx + dy * dy, tol * tol);
    if t2 > 1e-280 && t2 < 1e280 && tol > 0.0 {
        if d2 < t2 * (1.0 - 1e-12) {
            return true;
        }
        if d2 > t2 * (1.0 + 1e-12) {
            return false;
        }
    }
    hypot(dx, dy) <= tol
}

#[inline]
pub(crate) fn lerp(p: P, q: P, t: f64) -> P {
    (p.0 + (q.0 - p.0) * t, p.1 + (q.1 - p.1) * t)
}

const EPS: f64 = 1e-9;

/// `_seg_dist(p, a, b) <= tol`
#[inline]
pub(crate) fn near_seg(p: P, a: P, b: P, tol: f64) -> bool {
    let (dx, dy) = (b.0 - a.0, b.1 - a.1);
    let l2 = dx * dx + dy * dy;
    if l2 < EPS * EPS {
        return within(a.0 - p.0, a.1 - p.1, tol);
    }
    let v = ((p.0 - a.0) * dx + (p.1 - a.1) * dy) / l2;
    let v = if v < 1.0 { v } else { 1.0 };
    let t = if v > 0.0 { v } else { 0.0 };
    let q = (a.0 + t * dx, a.1 + t * dy);
    within(q.0 - p.0, q.1 - p.1, tol)
}

#[derive(Clone, Copy)]
pub(crate) enum Seg {
    L(P, P),
    C([P; 4]),
    Q([P; 3], f64),
}

pub(crate) fn cubic_point(c: &[P; 4], t: f64) -> P {
    let u = 1.0 - t;
    let (a, b, d, e) = (u * u * u, 3.0 * u * u * t, 3.0 * u * t * t, t * t * t);
    (a * c[0].0 + b * c[1].0 + d * c[2].0 + e * c[3].0, a * c[0].1 + b * c[1].1 + d * c[2].1 + e * c[3].1)
}

pub(crate) fn cubic_split(c: &[P; 4]) -> ([P; 4], [P; 4]) {
    let t = 0.5;
    let (p01, p12, p23) = (lerp(c[0], c[1], t), lerp(c[1], c[2], t), lerp(c[2], c[3], t));
    let (p012, p123) = (lerp(p01, p12, t), lerp(p12, p23, t));
    let m = lerp(p012, p123, t);
    ([c[0], p01, p012, m], [m, p123, p23, c[3]])
}

pub(crate) fn conic_point(c: &[P; 3], w: f64, t: f64) -> Option<P> {
    let u = 1.0 - t;
    let (b0, b1, b2) = (u * u, 2.0 * u * t * w, t * t);
    let s = b0 + b1 + b2;
    if s == 0.0 {
        return None;
    }
    Some(((b0 * c[0].0 + b1 * c[1].0 + b2 * c[2].0) / s, (b0 * c[0].1 + b1 * c[1].1 + b2 * c[2].1) / s))
}

type Q = ([P; 3], f64);

pub(crate) fn conic_split(c: &[P; 3], w: f64) -> Option<(Q, Q)> {
    let ((x0, y0), (x1, y1), (x2, y2)) = (c[0], c[1], c[2]);
    if 1.0 + w == 0.0 || 2.0 + 2.0 * w == 0.0 || (1.0 + w) / 2.0 < 0.0 {
        return None;
    }
    let a = ((x0 + w * x1) / (1.0 + w), (y0 + w * y1) / (1.0 + w));
    let b = ((w * x1 + x2) / (1.0 + w), (w * y1 + y2) / (1.0 + w));
    let m = ((x0 + 2.0 * w * x1 + x2) / (2.0 + 2.0 * w), (y0 + 2.0 * w * y1 + y2) / (2.0 + 2.0 * w));
    let nw = ((1.0 + w) / 2.0).sqrt();
    Some((([c[0], a, m], nw), ([m, b, c[2]], nw)))
}

/// `Conic.to_cubics(tol)`
pub(crate) fn conic_cubics(c: &[P; 3], w: f64, tol: f64, out: &mut Vec<[P; 4]>) -> Option<()> {
    if (w - 1.0).abs() < 1e-12 {
        out.push([c[0], lerp(c[0], c[1], 2.0 / 3.0), lerp(c[2], c[1], 2.0 / 3.0), c[2]]);
        return Some(());
    }
    let mut pile = vec![((*c, w), 0)];
    while let Some(((s, w), depth)) = pile.pop() {
        let div = 3.0 * (1.0 + w);
        if div == 0.0 {
            return None;
        }
        let k = 4.0 * w / div;
        let g = [s[0], lerp(s[0], s[1], k), lerp(s[2], s[1], k), s[2]];
        let mut ok = true;
        if depth < 12 {
            for t in [0.25, 0.5, 0.75] {
                let (a, b) = (cubic_point(&g, t), conic_point(&s, w, t)?);
                if !within(b.0 - a.0, b.1 - a.1, tol) {
                    ok = false;
                    break;
                }
            }
        }
        if ok {
            out.push(g);
        } else {
            let (a, b) = conic_split(&s, w)?;
            pile.push((b, depth + 1));
            pile.push((a, depth + 1));
        }
    }
    Some(())
}

// --- encombrement ----------------------------------------------------------------------------------------------------

/// (plus petit, plus grand) comme `min` et `max` de Python : le premier gagne à égalité, NaN gardé s'il est premier.
#[derive(Clone, Copy)]
struct Span(f64, f64);

impl Span {
    fn new(a: f64, b: f64) -> Span {
        let mut s = Span(a, a);
        s.add(b);
        s
    }
    #[inline]
    fn add(&mut self, v: f64) {
        if v < self.0 {
            self.0 = v;
        }
        if v > self.1 {
            self.1 = v;
        }
    }
}

fn seg_box(s: &Seg) -> Option<(Span, Span)> {
    match s {
        Seg::L(a, b) => Some((Span::new(a.0, b.0), Span::new(a.1, b.1))),
        Seg::C(c) => {
            let one = |g: fn(&P) -> f64| {
                let (a, b, cc, d) = (g(&c[0]), g(&c[1]), g(&c[2]), g(&c[3]));
                let mut sp = Span::new(a, d);
                let qa = -a + 3.0 * b - 3.0 * cc + d;
                let qb = 2.0 * (a - 2.0 * b + cc);
                let qc = b - a;
                let mut add = |t: f64| {
                    if 0.0 < t && t < 1.0 {
                        sp.add(g(&cubic_point(c, t)));
                    }
                };
                if qa.abs() < 1e-12 {
                    if qb.abs() >= 1e-12 {
                        add(-qc / qb);
                    }
                } else {
                    let disc = qb * qb - 4.0 * qa * qc;
                    if disc >= 0.0 {
                        let r = disc.sqrt();
                        add((-qb + r) / (2.0 * qa));
                        add((-qb - r) / (2.0 * qa));
                    }
                }
                sp
            };
            Some((one(|p| p.0), one(|p| p.1)))
        }
        Seg::Q(c, w) => {
            let w = *w;
            let (d0, d1, d2) = (1.0, 2.0 * w - 2.0, 2.0 - 2.0 * w);
            let one = |g: fn(&P) -> f64| -> Option<Span> {
                let (a0, a1, a2) = (g(&c[0]), g(&c[1]), g(&c[2]));
                let mut sp = Span::new(a0, a2);
                let (n0, n1, n2) = (a0, 2.0 * w * a1 - 2.0 * a0, a0 - 2.0 * w * a1 + a2);
                let a = n2 * d1 - n1 * d2;
                let b = 2.0 * (n2 * d0 - n0 * d2);
                let cc = n1 * d0 - n0 * d1;
                let mut scale = a.abs();
                for v in [b.abs(), cc.abs(), 1e-300] {
                    if v > scale {
                        scale = v;
                    }
                }
                let mut add = |t: f64| -> Option<()> {
                    if 0.0 < t && t < 1.0 {
                        sp.add(g(&conic_point(c, w, t)?));
                    }
                    Some(())
                };
                if a.abs() <= 1e-14 * scale {
                    if b.abs() > 1e-14 * scale {
                        add(-cc / b)?;
                    }
                } else {
                    let disc = b * b - 4.0 * a * cc;
                    if disc >= 0.0 {
                        let q = -0.5 * (b + disc.sqrt().copysign(b));
                        add(q / a)?;
                        if q != 0.0 {
                            add(cc / q)?;
                        }
                    }
                }
                Some(sp)
            };
            Some((one(|p| p.0)?, one(|p| p.1)?))
        }
    }
}

// --- déformations ----------------------------------------------------------------------------------------------------

/// Une courbe parcourue à vitesse constante (`coons._Side`).
struct Side {
    s: Vec<f64>,
    x: Vec<f64>,
    y: Vec<f64>,
}

impl Side {
    /// `np.interp` d'un seul nombre fini (abscisses croissantes).
    fn interp(&self, t: f64, f: &[f64]) -> f64 {
        let (s, n) = (&self.s, self.s.len());
        if t < s[0] {
            return f[0];
        }
        if t > s[n - 1] {
            return f[n - 1];
        }
        if t.is_nan() {
            return t; // (comme `np.interp`)
        }
        let j = s.partition_point(|v| *v <= t) - 1;
        if j == n - 1 || s[j] == t {
            return f[j];
        }
        let slope = (f[j + 1] - f[j]) / (s[j + 1] - s[j]);
        slope * (t - s[j]) + f[j]
    }

    fn point(&self, t: f64) -> P {
        let (s, x, y, n) = (&self.s, &self.x, &self.y, self.s.len());
        if n > 1 && t < 0.0 {
            let k = t / s[1];
            return (x[0] + k * (x[1] - x[0]), y[0] + k * (y[1] - y[0]));
        }
        if n > 1 && t > 1.0 {
            let k = (t - 1.0) / (1.0 - s[n - 2]);
            return (x[n - 1] + k * (x[n - 1] - x[n - 2]), y[n - 1] + k * (y[n - 1] - y[n - 2]));
        }
        (self.interp(t, x), self.interp(t, y))
    }
}

/// Le tracé à suivre (`pathbend.Guide`) : ses tables.
struct Guide {
    closed: bool,
    length: f64,
    s: Vec<f64>,
    x: Vec<f64>,
    y: Vec<f64>,
    tx: Vec<f64>,
    ty: Vec<f64>,
    sa: Vec<f64>,
    a: Vec<f64>,
}

impl Guide {
    fn wrap(&self, mut s: f64) -> f64 {
        s %= self.length;
        if s < 0.0 {
            s += self.length;
        }
        s
    }

    fn point(&self, mut s: f64) -> P {
        let n = self.s.len();
        if self.closed {
            s = self.wrap(s);
        } else if s <= 0.0 {
            return (self.x[0] + s * self.tx[0], self.y[0] + s * self.ty[0]);
        } else if s >= self.length {
            let d = s - self.length;
            return (self.x[n - 1] + d * self.tx[n - 1], self.y[n - 1] + d * self.ty[n - 1]);
        }
        let i = self.s.partition_point(|v| *v <= s).saturating_sub(1).min(n - 2);
        let h = self.s[i + 1] - self.s[i];
        if h <= 0.0 {
            return (self.x[i], self.y[i]);
        }
        let u = (s - self.s[i]) / h;
        let (u2, u3) = (u * u, u * u * u);
        let (a, b) = (2.0 * u3 - 3.0 * u2 + 1.0, (u3 - 2.0 * u2 + u) * h);
        let (c, d) = (3.0 * u2 - 2.0 * u3, (u3 - u2) * h);
        (a * self.x[i] + b * self.tx[i] + c * self.x[i + 1] + d * self.tx[i + 1],
         a * self.y[i] + b * self.ty[i] + c * self.y[i + 1] + d * self.ty[i + 1])
    }

    fn normal(&self, mut s: f64) -> P {
        let (sa, t, n) = (&self.sa, &self.a, self.sa.len());
        if self.closed {
            s = self.wrap(s);
        }
        let a = if s <= sa[0] {
            t[0]
        } else if s >= sa[n - 1] {
            t[n - 1]
        } else if s.is_nan() {
            s // (`Map::all` rend alors la main à Python)
        } else {
            let j = sa.partition_point(|v| *v <= s) - 1;
            t[j] + (t[j + 1] - t[j]) * (s - sa[j]) / (sa[j + 1] - sa[j])
        };
        (-a.sin(), a.cos())
    }
}

enum Map {
    /// `envelope.mapping` : sorte, boîte, intensité
    Shape { kind: String, x0: f64, y0: f64, y1: f64, w: f64, h: f64, k: f64, xc: f64 },
    /// `coons.mapping` : boîte, côtés bas, haut, gauche, droit, coins 00, 10, 11, 01
    Patch { x0: f64, y0: f64, w: f64, h: f64, sides: [Side; 4], c: [P; 4] },
    /// `pathbend.mapping`
    Bend { guide: Guide, base: f64, x0: f64, sx: f64, rf: f64, hs: f64, off: f64 },
}

impl Map {
    fn at(&self, p: P) -> P {
        let (x, y) = p;
        match self {
            Map::Bend { guide, base, x0, sx, rf, hs, off } => {
                let s = base + (x - x0) * sx;
                let h = (y - rf) * hs + off;
                let (px, py) = guide.point(s);
                let (nx, ny) = guide.normal(s);
                (px + h * nx, py + h * ny)
            }
            Map::Patch { x0, y0, w, h, sides, c } => {
                let (u, v) = ((x - x0) / w, (y - y0) / h);
                let (b, t) = (sides[0].point(u), sides[1].point(u));
                let (l, r) = (sides[2].point(v), sides[3].point(v));
                let (a0, a1) = ((1.0 - u) * (1.0 - v), u * (1.0 - v));
                let (a2, a3) = (u * v, (1.0 - u) * v);
                let one = |b: f64, t: f64, l: f64, r: f64, g: fn(&P) -> f64| {
                    (1.0 - v) * b + v * t + (1.0 - u) * l + u * r
                        - (a0 * g(&c[0]) + a1 * g(&c[1]) + a2 * g(&c[2]) + a3 * g(&c[3]))
                };
                (x0 + w * one(b.0, t.0, l.0, r.0, |p| p.0), y0 + h * one(b.1, t.1, l.1, r.1, |p| p.1))
            }
            Map::Shape { kind, x0, y0, y1, w, h, k, xc } => {
                let pi = std::f64::consts::PI;
                let (w, h, k, xc) = (*w, *h, *k, *xc);
                let (u, v) = ((x - x0) / w, (y - y0) / h);
                let bump = 1.0 - sq(2.0 * u - 1.0);
                match kind.as_str() {
                    "arc" => return (x, y + k * h * bump),
                    "arche" => return (x, y + v * k * h * bump),
                    "bombe" => return (x, y + (2.0 * v - 1.0) * k * h * bump),
                    "pince" => return (x, y - (2.0 * v - 1.0) * k * h * bump),
                    "vague" => return (x, y + k * h * (2.0 * pi * u).sin()),
                    "trapeze" => return (xc + (x - xc) * (1.0 - k * v), y),
                    "arc_bas" => return (x, y - (1.0 - v) * k * h * bump),
                    "coquille_bas" => return (x, y - (1.0 - v) * k * h * (1.0 - bump)),
                    "coquille_haut" => return (x, y + v * k * h * (1.0 - bump)),
                    "drapeau" => return (x, y + k * h * u * (2.0 * pi * u).sin()),
                    "poisson" => return (x, y + (2.0 * v - 1.0) * k * h * 0.5 * (1.5 * pi * u).sin()),
                    "montee" => return (x, y + k * h * u * u),
                    _ => {}
                }
                let bump_v = 1.0 - sq(2.0 * v - 1.0);
                let side = if h < w { h } else { w };
                match kind.as_str() {
                    "gonfler" => {
                        return (x + (2.0 * u - 1.0) * k * side * 0.5 * bump_v, y + (2.0 * v - 1.0) * k * h * 0.5 * bump)
                    }
                    "compresser" => {
                        return (x + (2.0 * u - 1.0) * k * side * 0.5 * bump_v, y - (2.0 * v - 1.0) * k * h * 0.5 * bump)
                    }
                    _ => {}
                }
                let (cx, cy) = (xc, (y0 + y1) / 2.0);
                let (dx, dy) = ((x - cx) / (w / 2.0), (y - cy) / (h / 2.0));
                let low = |v: f64| if v < 1.0 { v } else { 1.0 };
                match kind.as_str() {
                    "oeil" => {
                        let r = low(hypot(dx, dy) / 2f64.sqrt());
                        let g = 1.0 + k * (1.0 - r * r);
                        (cx + (x - cx) * g, cy + (y - cy) * g)
                    }
                    "torsion" => {
                        let rr = low(hypot(x - cx, y - cy) / (side / 2.0));
                        let a = k * pi * sq(1.0 - rr);
                        let (ca, sa) = (a.cos(), a.sin());
                        (cx + (x - cx) * ca - (y - cy) * sa, cy + (x - cx) * sa + (y - cy) * ca)
                    }
                    _ => (x, y),
                }
            }
        }
    }

    /// `envelope._jac(f, p)` appliquée à la dérivée d
    fn tangent(&self, p: P, d: P) -> P {
        let eps = 1e-6;
        let (a, b) = (self.at((p.0 + eps, p.1)), self.at((p.0 - eps, p.1)));
        let (c, e) = (self.at((p.0, p.1 + eps)), self.at((p.0, p.1 - eps)));
        let j = ((a.0 - b.0) / (2.0 * eps), (c.0 - e.0) / (2.0 * eps), (a.1 - b.1) / (2.0 * eps), (c.1 - e.1) / (2.0 * eps));
        (j.0 * d.0 + j.1 * d.1, j.2 * d.0 + j.3 * d.1)
    }

    /// `envelope.map_segment` d'une droite ou d'une cubique ; None : un nombre n'est plus fini.
    fn segment(&self, seg: &Seg, tol: f64, depth: u32, out: &mut Vec<Seg>) -> Option<()> {
        let (p, q, dp, dq) = match seg {
            Seg::L(a, b) => {
                let d = (b.0 - a.0, b.1 - a.1);
                (*a, *b, d, d)
            }
            Seg::C(c) => (c[0], c[3], deriv(c, 0.0), deriv(c, 1.0)),
            Seg::Q(..) => return None,
        };
        let (a, b) = (self.at(p), self.at(q));
        let (ta, tb) = (self.tangent(p, dp), self.tangent(q, dq));
        let c = [a, (a.0 + ta.0 / 3.0, a.1 + ta.1 / 3.0), (b.0 - tb.0 / 3.0, b.1 - tb.1 / 3.0), b];
        if !c.iter().all(|p| p.0.is_finite() && p.1.is_finite()) {
            return None;
        }
        let far = |u: f64| {
            let s = match seg {
                Seg::L(a, b) => lerp(*a, *b, u),
                Seg::C(c) => cubic_point(c, u),
                Seg::Q(..) => unreachable!(),
            };
            let (g, f) = (cubic_point(&c, u), self.at(s));
            !within(f.0 - g.0, f.1 - g.1, tol)
        };
        if depth < 14 && (far(0.25) || far(0.5) || far(0.75)) {
            let (s1, s2) = match seg {
                Seg::L(a, b) => {
                    let m = lerp(*a, *b, 0.5);
                    (Seg::L(*a, m), Seg::L(m, *b))
                }
                Seg::C(c) => {
                    let (a, b) = cubic_split(c);
                    (Seg::C(a), Seg::C(b))
                }
                Seg::Q(..) => return None,
            };
            self.segment(&s1, tol, depth + 1, out)?;
            return self.segment(&s2, tol, depth + 1, out);
        }
        out.push(if straight(&c, tol) { Seg::L(c[0], c[3]) } else { Seg::C(c) });
        Some(())
    }

    fn all(&self, segs: &[Seg], tol: f64, step: Option<f64>) -> Option<Vec<Seg>> {
        let mut out = Vec::with_capacity(segs.len() * 2);
        let (mut cub, mut cut) = (Vec::new(), Vec::new());
        for s in segs {
            cub.clear();
            match (s, step) {
                (Seg::Q(c, w), None) => {
                    conic_cubics(c, *w, tol / 10.0, &mut cub)?;
                    for c in &cub {
                        self.segment(&Seg::C(*c), tol, 0, &mut out)?;
                    }
                }
                (_, None) => self.segment(s, tol, 0, &mut out)?,
                (_, Some(step)) => {
                    cut.clear();
                    match s {
                        Seg::Q(c, w) => {
                            conic_cubics(c, *w, 1e-4, &mut cub)?;
                            for c in &cub {
                                presplit(c, step, 0, &mut cut)?;
                            }
                        }
                        Seg::C(c) => presplit(c, step, 0, &mut cut)?,
                        Seg::L(a, b) => {
                            let n = if step == f64::INFINITY { 1.0 } else { ((b.0 - a.0).abs() / step).ceil() };
                            if n <= 1.0 {
                                cut.push(*s);
                            } else if n > 1e7 {
                                return None;
                            } else {
                                let mut p = *a;
                                for i in 1..n as usize {
                                    let q = lerp(*a, *b, i as f64 / n);
                                    cut.push(Seg::L(p, q));
                                    p = q;
                                }
                                cut.push(Seg::L(p, *b));
                            }
                        }
                    }
                    for c in &cut {
                        self.segment(c, tol, 0, &mut out)?;
                    }
                }
            }
        }
        let good = |p: &P| p.0.is_finite() && p.1.is_finite();
        if !out.iter().all(|s| match s {
            Seg::L(a, b) => good(a) && good(b),
            Seg::C(c) => c.iter().all(good),
            Seg::Q(c, _) => c.iter().all(good),
        }) {
            return None; // coordonnées démesurées : au code Python, avec son résultat ou son erreur
        }
        Some(out)
    }
}

/// `pathbend._presplit` d'une cubique
fn presplit(c: &[P; 4], step: f64, depth: u32, out: &mut Vec<Seg>) -> Option<()> {
    let mut sp = Span::new(c[0].0, c[1].0);
    sp.add(c[2].0);
    sp.add(c[3].0);
    if step == f64::INFINITY || sp.1 - sp.0 <= step {
        out.push(Seg::C(*c));
        return Some(());
    }
    if depth > 24 {
        return None;
    }
    let (a, b) = cubic_split(c);
    presplit(&a, step, depth + 1, out)?;
    presplit(&b, step, depth + 1, out)
}

/// `envelope._deriv` d'une cubique
fn deriv(c: &[P; 4], t: f64) -> P {
    let u = 1.0 - t;
    let one = |a: f64, b: f64, d: f64, e: f64| 3.0 * (u * u * (b - a) + 2.0 * u * t * (d - b) + t * t * (e - d));
    (one(c[0].0, c[1].0, c[2].0, c[3].0), one(c[0].1, c[1].1, c[2].1, c[3].1))
}

/// `envelope._straight`
fn straight(c: &[P; 4], tol: f64) -> bool {
    let ab = (c[3].0 - c[0].0, c[3].1 - c[0].1);
    let l = hypot(ab.0, ab.1);
    if l < 1e-12 {
        return false;
    }
    for q in [c[1], c[2]] {
        if (ab.0 * (q.1 - c[0].1) - ab.1 * (q.0 - c[0].0)).abs() / l > tol * 0.01 {
            return false;
        }
        let s = (ab.0 * (q.0 - c[0].0) + ab.1 * (q.1 - c[0].1)) / (l * l);
        if !(-1e-9 <= s && s <= 1.0 + 1e-9) {
            return false;
        }
    }
    true
}

// --- objets Python ---------------------------------------------------------------------------------------------------

type Obj = *mut ffi::PyObject;

/// Un objet neuf qui n'est pas encore rangé : relâché s'il est abandonné.
struct Own(Obj);

impl Own {
    fn new(py: Python<'_>, o: Obj) -> PyResult<Own> {
        if o.is_null() { Err(PyErr::fetch(py)) } else { Ok(Own(o)) }
    }
    fn give(self) -> Obj {
        let o = self.0;
        std::mem::forget(self);
        o
    }
}

impl Drop for Own {
    fn drop(&mut self) {
        unsafe { ffi::Py_DECREF(self.0) }
    }
}

/// L'emplacement d'un champ (descripteur de la classe) et ses deux fonctions.
struct Slot {
    descr: Py<PyAny>,
    get: ffi::descrgetfunc,
    set: ffi::descrsetfunc,
}

impl Slot {
    fn new(cls: &Bound<'_, PyAny>, name: &str) -> PyResult<Slot> {
        let descr = cls.getattr(name)?;
        if descr.get_type().name()? != "member_descriptor" {
            return Err(PyTypeError::new_err("champ sans emplacement"));
        }
        unsafe {
            let t = ffi::Py_TYPE(descr.as_ptr());
            let (g, s) = (ffi::PyType_GetSlot(t, ffi::Py_tp_descr_get), ffi::PyType_GetSlot(t, ffi::Py_tp_descr_set));
            if g.is_null() || s.is_null() {
                return Err(PyTypeError::new_err("descripteur sans accès"));
            }
            Ok(Slot { descr: descr.unbind(),
                      get: std::mem::transmute::<*mut std::os::raw::c_void, ffi::descrgetfunc>(g),
                      set: std::mem::transmute::<*mut std::os::raw::c_void, ffi::descrsetfunc>(s) })
        }
    }

    #[inline]
    unsafe fn read(&self, py: Python<'_>, o: Obj) -> PyResult<Own> {
        Own::new(py, (self.get)(self.descr.as_ptr(), o, ffi::Py_TYPE(o) as Obj))
    }

    #[inline]
    unsafe fn write(&self, py: Python<'_>, o: Obj, v: Own) -> PyResult<()> {
        let r: c_int = (self.set)(self.descr.as_ptr(), o, v.0);
        if r < 0 { Err(PyErr::fetch(py)) } else { Ok(()) }
    }
}

struct Class {
    cls: Py<PyAny>,
    slots: Vec<Slot>,
}

impl Class {
    fn new(cls: &Bound<'_, PyAny>, names: &[&str]) -> PyResult<Class> {
        cls.downcast::<pyo3::types::PyType>()?;
        Ok(Class { cls: cls.clone().unbind(), slots: names.iter().map(|n| Slot::new(cls, n)).collect::<PyResult<_>>()? })
    }
    #[inline]
    unsafe fn alloc(&self, py: Python<'_>) -> PyResult<Own> {
        Own::new(py, ffi::PyType_GenericAlloc(self.cls.as_ptr() as *mut ffi::PyTypeObject, 0))
    }
}

#[inline]
unsafe fn exact_float(o: Obj) -> Option<f64> {
    if o.is_null() || ffi::PyFloat_CheckExact(o) == 0 {
        return None;
    }
    Some(ffi::PyFloat_AsDouble(o))
}

/// Un `float` ou un petit entier (`Affine.translation` en a) ; None : un autre nombre, qui changerait le type rendu.
#[inline]
fn num(o: &Bound<'_, PyAny>) -> Option<f64> {
    unsafe {
        if ffi::PyLong_CheckExact(o.as_ptr()) != 0 {
            return o.extract::<i64>().ok().filter(|v| v.abs() < 1 << 53).map(|v| v as f64);
        }
        exact_float(o.as_ptr())
    }
}

#[inline]
unsafe fn xy(o: &Own) -> Option<P> {
    if ffi::PyTuple_CheckExact(o.0) == 0 || ffi::PyTuple_Size(o.0) != 2 {
        return None;
    }
    Some((exact_float(ffi::PyTuple_GetItem(o.0, 0))?, exact_float(ffi::PyTuple_GetItem(o.0, 1))?))
}

#[inline]
unsafe fn tuple(py: Python<'_>, v: &[f64]) -> PyResult<Own> {
    let t = Own::new(py, ffi::PyTuple_New(v.len() as ffi::Py_ssize_t))?;
    for (i, x) in v.iter().enumerate() {
        let f = Own::new(py, ffi::PyFloat_FromDouble(*x))?;
        ffi::PyTuple_SetItem(t.0, i as ffi::Py_ssize_t, f.give());
    }
    Ok(t)
}

/// Les trois classes de segments de `core/geom.py`.
#[pyclass(frozen, module = "vdpathops")]
pub(crate) struct SegKit {
    line: Class,
    cubic: Class,
    conic: Class,
}

impl SegKit {
    /// Le segment lu ; None : à faire en Python. `ends` : son point d'arrivée, tel quel.
    #[inline]
    unsafe fn read(&self, py: Python<'_>, o: Obj, end: Option<&mut Option<Own>>) -> PyResult<Option<Seg>> {
        let t = ffi::Py_TYPE(o) as Obj;
        let pt = |s: &Slot| -> PyResult<(Own, Option<P>)> {
            let v = s.read(py, o)?;
            let p = xy(&v);
            Ok((v, p))
        };
        let (seg, last) = if t == self.line.cls.as_ptr() {
            let (a, (o1, b)) = (pt(&self.line.slots[0])?.1, pt(&self.line.slots[1])?);
            match (a, b) {
                (Some(a), Some(b)) => (Seg::L(a, b), o1),
                _ => return Ok(None),
            }
        } else if t == self.cubic.cls.as_ptr() {
            let s = &self.cubic.slots;
            let (a, b, c, (o1, d)) = (pt(&s[0])?.1, pt(&s[1])?.1, pt(&s[2])?.1, pt(&s[3])?);
            match (a, b, c, d) {
                (Some(a), Some(b), Some(c), Some(d)) => (Seg::C([a, b, c, d]), o1),
                _ => return Ok(None),
            }
        } else if t == self.conic.cls.as_ptr() {
            let s = &self.conic.slots;
            let (a, b, (o1, c)) = (pt(&s[0])?.1, pt(&s[1])?.1, pt(&s[2])?);
            let w = s[3].read(py, o)?;
            match (a, b, c, exact_float(w.0)) {
                (Some(a), Some(b), Some(c), Some(w)) => (Seg::Q([a, b, c], w), o1),
                _ => return Ok(None),
            }
        } else {
            return Ok(None);
        };
        if let Some(e) = end {
            *e = Some(last);
        }
        Ok(Some(seg))
    }

    #[inline]
    unsafe fn make(&self, py: Python<'_>, s: &Seg) -> PyResult<Own> {
        let put = |c: &Class, pts: &[P]| -> PyResult<Own> {
            let o = c.alloc(py)?;
            for (s, p) in c.slots.iter().zip(pts) {
                s.write(py, o.0, tuple(py, &[p.0, p.1])?)?;
            }
            Ok(o)
        };
        match s {
            Seg::L(a, b) => put(&self.line, &[*a, *b]),
            Seg::C(c) => put(&self.cubic, c),
            Seg::Q(c, w) => {
                let o = put(&self.conic, c)?;
                self.conic.slots[3].write(py, o.0, Own::new(py, ffi::PyFloat_FromDouble(*w))?)?;
                Ok(o)
            }
        }
    }

    /// Tous les segments de `segs[lo:hi]`, de coordonnées ordinaires ; None : à faire en Python.
    pub(crate) fn load(&self, segs: &Bound<'_, PyList>, lo: usize, hi: usize) -> PyResult<Option<Vec<Seg>>> {
        let hi = hi.min(segs.len());
        let mut out = Vec::with_capacity(hi.saturating_sub(lo));
        for i in lo..hi {
            let s = unsafe { self.read(segs.py(), ffi::PyList_GetItem(segs.as_ptr(), i as ffi::Py_ssize_t), None)? };
            match s {
                Some(s) if below(&s, 1e60) => out.push(s),
                _ => return Ok(None),
            }
        }
        Ok(Some(out))
    }
}

impl SegKit {
    /// La liste Python de ces segments.
    pub(crate) fn list<'py>(&self, py: Python<'py>, segs: &[Seg]) -> PyResult<Bound<'py, PyList>> {
        unsafe {
            let out = Own::new(py, ffi::PyList_New(segs.len() as ffi::Py_ssize_t))?;
            for (i, s) in segs.iter().enumerate() {
                ffi::PyList_SetItem(out.0, i as ffi::Py_ssize_t, self.make(py, s)?.give());
            }
            Ok(Bound::from_owned_ptr(py, out.give()).downcast_into_unchecked())
        }
    }
}

/// Toutes les coordonnées (et le poids) sous `max` en valeur absolue : ni NaN, ni infini, ni dépassement en route.
pub(crate) fn below(s: &Seg, max: f64) -> bool {
    let ok = |p: &P| p.0.abs() < max && p.1.abs() < max;
    match s {
        Seg::L(a, b) => ok(a) && ok(b),
        Seg::C(c) => c.iter().all(ok),
        Seg::Q(c, w) => c.iter().all(ok) && w.abs() < max,
    }
}

#[pymethods]
impl SegKit {
    #[new]
    fn new(line: &Bound<'_, PyAny>, cubic: &Bound<'_, PyAny>, conic: &Bound<'_, PyAny>) -> PyResult<SegKit> {
        Ok(SegKit { line: Class::new(line, &["p0", "p1"])?, cubic: Class::new(cubic, &["p0", "p1", "p2", "p3"])?,
                    conic: Class::new(conic, &["p0", "p1", "p2", "w"])? })
    }

    /// `[s.transformed(m) for s in segs]`, m = (a, b, c, d, e, f) ; None : à faire en Python.
    #[allow(clippy::too_many_arguments)]
    fn transform<'py>(&self, segs: &Bound<'py, PyList>, a: &Bound<'py, PyAny>, b: &Bound<'py, PyAny>,
                      c: &Bound<'py, PyAny>, d: &Bound<'py, PyAny>, e: &Bound<'py, PyAny>, f: &Bound<'py, PyAny>)
                      -> PyResult<Option<Bound<'py, PyList>>> {
        let py = segs.py();
        let (Some(a), Some(b), Some(c), Some(d), Some(e), Some(f)) = (num(a), num(b), num(c), num(d), num(e), num(f))
        else {
            return Ok(None);
        };
        let g = |p: P| (a * p.0 + c * p.1 + e, b * p.0 + d * p.1 + f);
        unsafe {
            let n = ffi::PyList_Size(segs.as_ptr());
            let out = Own::new(py, ffi::PyList_New(n))?;
            for i in 0..n {
                let s = match self.read(py, ffi::PyList_GetItem(segs.as_ptr(), i), None)? {
                    Some(Seg::L(p, q)) => Seg::L(g(p), g(q)),
                    Some(Seg::C(k)) => Seg::C([g(k[0]), g(k[1]), g(k[2]), g(k[3])]),
                    Some(Seg::Q(k, w)) => Seg::Q([g(k[0]), g(k[1]), g(k[2])], w),
                    None => return Ok(None),
                };
                ffi::PyList_SetItem(out.0, i, self.make(py, &s)?.give());
            }
            Ok(Some(Bound::from_owned_ptr(py, out.give()).downcast_into_unchecked()))
        }
    }

    /// Encombrement exact de la suite de segments ; None : à faire en Python.
    fn bbox(&self, segs: &Bound<'_, PyList>) -> PyResult<Option<(f64, f64, f64, f64)>> {
        let mut all: Option<(Span, Span)> = None;
        unsafe {
            for i in 0..ffi::PyList_Size(segs.as_ptr()) {
                let s = match self.read(segs.py(), ffi::PyList_GetItem(segs.as_ptr(), i), None)? {
                    Some(s) => s,
                    None => return Ok(None),
                };
                let Some((x, y)) = seg_box(&s) else { return Ok(None) };
                match &mut all {
                    None => all = Some((x, y)),
                    Some((ax, ay)) => {
                        for (a, v) in [(ax, x), (ay, y)] {
                            if v.0 < a.0 {
                                a.0 = v.0;
                            }
                            if v.1 > a.1 {
                                a.1 = v.1;
                            }
                        }
                    }
                }
            }
        }
        Ok(all.map(|(x, y)| (x.0, y.0, x.1, y.1)))
    }

    /// Points de l'aplatissement de la suite de segments, sans le départ ; None : à faire en Python.
    fn flatten<'py>(&self, segs: &Bound<'py, PyList>, tol: f64) -> PyResult<Option<Bound<'py, PyList>>> {
        let py = segs.py();
        let out = PyList::empty(py);
        let put = |o: Own| -> PyResult<()> {
            if unsafe { ffi::PyList_Append(out.as_ptr(), o.0) } < 0 { Err(PyErr::fetch(py)) } else { Ok(()) }
        };
        let (mut cub, mut con): (Vec<([P; 4], u32)>, Vec<(Q, u32)>) = (Vec::new(), Vec::new());
        for i in 0..segs.len() {
            let mut end = None;
            let s = unsafe { self.read(py, ffi::PyList_GetItem(segs.as_ptr(), i as ffi::Py_ssize_t), Some(&mut end))? };
            let (Some(s), Some(end)) = (s, end) else { return Ok(None) };
            if !below(&s, f64::INFINITY) {
                return Ok(None);
            }
            match s {
                Seg::L(..) => put(end)?,
                Seg::C(c) => {
                    cub.push((c, 0));
                    while let Some((c, depth)) = cub.pop() {
                        if depth >= 16 || near_seg(c[1], c[0], c[3], tol) && near_seg(c[2], c[0], c[3], tol) {
                            if !cub.is_empty() {             // le dernier : le point d'arrivée lui-même
                                put(unsafe { tuple(py, &[c[3].0, c[3].1])? })?;
                            }
                        } else {
                            let (a, b) = cubic_split(&c);
                            cub.push((b, depth + 1));
                            cub.push((a, depth + 1));
                        }
                    }
                    put(end)?;
                }
                Seg::Q(c, w) => {
                    con.clear();
                    con.push(((c, w), 0));
                    while let Some(((c, w), depth)) = con.pop() {
                        let Some(m) = conic_point(&c, w, 0.5) else { return Ok(None) };
                        let flat = depth >= 16 || near_seg(m, c[0], c[2], tol) && {
                            let Some(q) = conic_point(&c, w, 0.25) else { return Ok(None) };
                            near_seg(q, c[0], c[2], tol)
                        };
                        if flat {
                            if !con.is_empty() {
                                put(unsafe { tuple(py, &[c[2].0, c[2].1])? })?;
                            }
                        } else {
                            let Some((a, b)) = conic_split(&c, w) else { return Ok(None) };
                            con.push((b, depth + 1));
                            con.push((a, depth + 1));
                        }
                    }
                    put(end)?;
                }
            }
        }
        Ok(Some(out))
    }

    /// `core/pathops.to_ops` : les opérations `(code, valeurs)` du moteur de tracés, arcs exacts en cubiques à 1e-4 mm ;
    /// `contours` : [(segments, fermé)]. None : à faire en Python.
    #[allow(clippy::type_complexity)]
    fn ops(&self, py: Python<'_>, contours: Vec<(Bound<'_, PyList>, bool)>) -> PyResult<Option<Vec<(u8, Vec<f64>)>>> {
        let (mut out, mut cub) = (Vec::new(), Vec::new());
        for (segs, closed) in &contours {
            for i in 0..segs.len() {
                let s = unsafe { self.read(py, ffi::PyList_GetItem(segs.as_ptr(), i as ffi::Py_ssize_t), None)? };
                let Some(s) = s else { return Ok(None) };
                if !below(&s, 1e60) {
                    return Ok(None);
                }
                if i == 0 {
                    let p = match &s { Seg::L(a, _) => *a, Seg::C(c) => c[0], Seg::Q(c, _) => c[0] };
                    out.push((0, vec![p.0, p.1]));
                }
                match &s {
                    Seg::L(_, b) => out.push((1, vec![b.0, b.1])),
                    Seg::C(c) => out.push((3, vec![c[1].0, c[1].1, c[2].0, c[2].1, c[3].0, c[3].1])),
                    Seg::Q(c, w) if (w - 1.0).abs() < 1e-12 => out.push((2, vec![c[1].0, c[1].1, c[2].0, c[2].1])),
                    Seg::Q(c, w) => {
                        cub.clear();
                        if conic_cubics(c, *w, 1e-4, &mut cub).is_none() {
                            return Ok(None);
                        }
                        out.extend(cub.iter().map(|c| (3, vec![c[1].0, c[1].1, c[2].0, c[2].1, c[3].0, c[3].1])));
                    }
                }
            }
            if *closed && !segs.is_empty() {
                out.push((4, vec![]));
            }
        }
        Ok(Some(out))
    }

    /// Le `QPainterPath` de `ui/canvas.to_qpath`, pair-impair, en octets à lire par `QDataStream` ; `contours` :
    /// [(segments, fermé)]. None : à faire en Python.
    fn qpath(&self, py: Python<'_>, contours: Vec<(Bound<'_, PyList>, bool)>) -> PyResult<Option<Py<PyBytes>>> {
        let mut q = Flow { el: Vec::new(), start: 0 };
        for (segs, closed) in &contours {
            for i in 0..segs.len() {
                let s = unsafe { self.read(py, ffi::PyList_GetItem(segs.as_ptr(), i as ffi::Py_ssize_t), None)? };
                let Some(s) = s else { return Ok(None) };
                if !below(&s, 1e60) {
                    return Ok(None);
                }
                if i == 0 {
                    q.move_to(match &s { Seg::L(a, _) => *a, Seg::C(c) => c[0], Seg::Q(c, _) => c[0] });
                }
                let ok = match &s {
                    Seg::L(_, b) => q.line_to(*b),
                    Seg::C(c) => q.cubic_to(c[1], c[2], c[3]),
                    Seg::Q(c, w) if (w - 1.0).abs() < 1e-12 => {
                        let (a, b, e) = (q.last(), c[1], c[2]);
                        let third = |u: P| ((u.0 + 2.0 * b.0) / 3.0, (u.1 + 2.0 * b.1) / 3.0);
                        match (same(a, b), same(b, e)) {
                            (Some(false), _) | (_, Some(false)) => q.cubic_to(third(a), third(e), e),
                            (Some(true), Some(true)) => Some(()),
                            _ => None,
                        }
                    }
                    Seg::Q(c, w) => q.arc(c, *w),
                };
                if ok.is_none() {
                    return Ok(None);
                }
            }
            if *closed && !segs.is_empty() && q.close().is_none() {
                return Ok(None);
            }
        }
        if q.el.is_empty() {
            return Ok(None);
        }
        Ok(Some(PyBytes::new(py, &q.bytes(true)).unbind()))
    }

    /// Les segments `segs[lo:hi]` déformés par `warp` (`envelope.map_segment` de chacun ; `step` : coupés d'abord,
    /// `pathbend._presplit`) ; None : à faire en Python.
    #[pyo3(signature = (segs, lo, hi, warp, tol, step=None))]
    fn warp<'py>(&self, segs: &Bound<'py, PyList>, lo: usize, hi: usize, warp: &Warp, tol: f64, step: Option<f64>)
                 -> PyResult<Option<Bound<'py, PyList>>> {
        let py = segs.py();
        if !(tol > 0.0) || step.is_some_and(|s| !(s > 0.0)) {
            return Ok(None);
        }
        let Some(list) = self.load(segs, lo, hi)? else { return Ok(None) };
        let Some(got) = gil::run(py, list.len() >= GIL_MIN, || warp.map.all(&list, tol, step)) else { return Ok(None) };
        self.list(py, &got).map(Some)
    }
}

/// Une déformation du plan, prête à servir (`SegKit.warp`).
#[pyclass(frozen, module = "vdpathops")]
struct Warp {
    map: Map,
}

type Table = (Vec<f64>, Vec<f64>, Vec<f64>);

#[pymethods]
impl Warp {
    /// `envelope.mapping` : une des seize formes ; `size` : largeur et hauteur (au moins 1e-9).
    #[staticmethod]
    fn shape(kind: String, bbox: (f64, f64, f64, f64), size: P, k: f64) -> Warp {
        let (x0, y0, x1, y1) = bbox;
        Warp { map: Map::Shape { kind, x0, y0, y1, w: size.0, h: size.1, k, xc: (x0 + x1) / 2.0 } }
    }

    /// `coons.mapping` : côtés bas, haut, gauche, droit (s, x, y) ; None si un côté ne convient pas.
    #[staticmethod]
    fn patch(origin: P, size: P, sides: Vec<Table>, corners: Vec<P>) -> Option<Warp> {
        let sides: Vec<Side> = sides.into_iter().map(|(s, x, y)| Side { s, x, y }).collect();
        let good = |s: &Side| {
            !s.s.is_empty() && s.x.len() == s.s.len() && s.y.len() == s.s.len() && s.s.windows(2).all(|w| w[0] < w[1])
                && s.x.iter().chain(&s.y).chain(&s.s).all(|v| v.is_finite())
        };
        if !sides.iter().all(good) {
            return None;
        }
        Some(Warp { map: Map::Patch { x0: origin.0, y0: origin.1, w: size.0, h: size.1, sides: sides.try_into().ok()?,
                                      c: corners.try_into().ok()? } })
    }

    /// `pathbend.mapping` : tables du tracé (S, X, Y), (TX, TY), angle (SA, A) ; pose (base, x0, sx, ref, hs, off).
    #[staticmethod]
    fn bend(closed: bool, length: f64, sxy: Table, t: (Vec<f64>, Vec<f64>), sa: (Vec<f64>, Vec<f64>),
            pose: (f64, f64, f64, f64, f64, f64)) -> Option<Warp> {
        let g = Guide { closed, length, s: sxy.0, x: sxy.1, y: sxy.2, tx: t.0, ty: t.1, sa: sa.0, a: sa.1 };
        let n = g.s.len();
        if n < 2 || [&g.x, &g.y, &g.tx, &g.ty].iter().any(|v| v.len() != n) || g.sa.len() != g.a.len()
            || g.sa.is_empty() || !(length > 0.0) || !g.s.windows(2).all(|w| w[0] <= w[1])
            || !g.sa.windows(2).all(|w| w[0] < w[1]) {
            return None;
        }
        let (base, x0, sx, rf, hs, off) = pose;
        Some(Warp { map: Map::Bend { guide: g, base, x0, sx, rf, hs, off } })
    }

    /// L'image d'un point (essais).
    fn at(&self, x: f64, y: f64) -> P {
        self.map.at((x, y))
    }
}

// --- affichage -------------------------------------------------------------------------------------------------------

/// Le chemin d'affichage (`QPainterPath`) tel que Qt l'écrit dans un flux : mêmes éléments que `moveTo`, `lineTo`,
/// `cubicTo`, `quadTo` et `closeSubpath` appelés un à un.
struct Flow {
    el: Vec<(u32, P)>,
    start: usize,
}

/// `==` de Qt entre deux points, égaux à 1e-12 près ; None : trop près de la limite pour trancher ici.
fn same(a: P, b: P) -> Option<bool> {
    if a == b {
        return Some(true);
    }
    let far = |a: f64, b: f64| (a - b).abs() > 1e-9 * (1.0 + a.abs());
    if far(a.0, b.0) || far(a.1, b.1) { Some(false) } else { None }
}

impl Flow {
    fn last(&self) -> P {
        self.el[self.el.len() - 1].1
    }

    fn move_to(&mut self, p: P) {
        if let Some(l) = self.el.last_mut() {
            if l.0 == 0 {
                l.1 = p;
                self.start = self.el.len() - 1;
                return;
            }
        }
        self.start = self.el.len();
        self.el.push((0, p));
    }

    fn line_to(&mut self, p: P) -> Option<()> {
        if !same(self.last(), p)? {
            self.el.push((1, p));
        }
        Some(())
    }

    fn cubic_to(&mut self, a: P, b: P, c: P) -> Option<()> {
        let empty = match same(self.last(), a) {
            Some(false) => false,
            k => match same(a, b) {
                Some(false) => false,
                l => match same(b, c) {
                    Some(false) => false,
                    m => k? && l? && m?,
                },
            },
        };
        if !empty {
            self.el.extend([(2, a), (3, b), (3, c)]);
        }
        Some(())
    }

    fn close(&mut self) -> Option<()> {
        let (a, b) = (self.el[self.start].1, self.last());
        if a == b {
            return Some(());
        }
        let one = |a: f64, b: f64| -> Option<bool> {          // `qFuzzyCompare`
            let (d, m) = ((a - b).abs() * 1e12, if a.abs() < b.abs() { a.abs() } else { b.abs() });
            if d <= 0.1 * m { Some(true) } else if d >= 10.0 * m { Some(false) } else { None }
        };
        let shut = match (one(a.0, b.0), one(a.1, b.1)) {
            (Some(false), _) | (_, Some(false)) => false,
            (Some(true), Some(true)) => true,
            _ => return None,
        };
        if shut {
            let n = self.el.len() - 1;
            self.el[n].1 = a;
        } else {
            self.el.push((1, a));
        }
        Some(())
    }

    /// `ui/canvas.conic_cubics_fast(c)` puis `cubicTo` de chaque morceau
    fn arc(&mut self, c: &[P; 3], w: f64) -> Option<()> {
        if !(0.0 < w && w < 1.0) {
            let mut cub = Vec::new();
            conic_cubics(c, w, 1e-3, &mut cub)?;
            return cub.iter().try_for_each(|c| self.cubic_to(c[1], c[2], c[3]));
        }
        let theta = 2.0 * w.acos();
        let sh = (theta / 2.0).sin();
        let chord = hypot(c[2].0 - c[0].0, c[2].1 - c[0].1);
        let r = if sh > 1e-12 { chord / (2.0 * sh) } else { 0.0 };
        let mut err = r * unsafe { pow(theta, black_box(6.0)) } / 55000.0;
        let mut depth = 0;
        while err > 1e-3 && depth < 6 {
            err /= 64.0;
            depth += 1;
        }
        self.arc_cut(c, w, depth)
    }

    fn arc_cut(&mut self, c: &[P; 3], w: f64, depth: u32) -> Option<()> {
        let [a0, a1, a2] = *c;
        if depth > 0 {
            let k = 1.0 + w;
            let m1 = ((a0.0 + w * a1.0) / k, (a0.1 + w * a1.1) / k);
            let m2 = ((w * a1.0 + a2.0) / k, (w * a1.1 + a2.1) / k);
            let mid = ((a0.0 + 2.0 * w * a1.0 + a2.0) / (2.0 * k), (a0.1 + 2.0 * w * a1.1 + a2.1) / (2.0 * k));
            let w2 = (k / 2.0).sqrt();
            self.arc_cut(&[a0, m1, mid], w2, depth - 1)?;
            return self.arc_cut(&[mid, m2, a2], w2, depth - 1);
        }
        let f = 4.0 * w / (3.0 * (1.0 + w));
        self.cubic_to((a0.0 + f * (a1.0 - a0.0), a0.1 + f * (a1.1 - a0.1)),
                      (a2.0 + f * (a1.0 - a2.0), a2.1 + f * (a1.1 - a2.1)), a2)
    }

    fn bytes(&self, evenodd: bool) -> Vec<u8> {
        let mut out = Vec::with_capacity(12 + 20 * self.el.len());
        out.extend((self.el.len() as i32).to_be_bytes());
        for (k, p) in &self.el {
            out.extend(k.to_be_bytes());
            out.extend(p.0.to_be_bytes());
            out.extend(p.1.to_be_bytes());
        }
        out.extend((self.start as i32).to_be_bytes());
        out.extend(((!evenodd) as i32).to_be_bytes());
        out
    }
}

// --- distance à un tracé ---------------------------------------------------------------------------------------------

/// Une ligne brisée, pour y mesurer la distance de points (`core/parallel._Track`) : le même calcul que GEOS
/// (`Distance::pointToSegment`, le plus petit des segments), les segments trop loin écartés par paquets.
#[pyclass(frozen, module = "vdpathops")]
pub(crate) struct Track {
    pts: Vec<P>,
    boxes: Vec<(f64, f64, f64, f64)>,
}

const PACK: usize = 16;

fn plain(p: P, q: P) -> f64 {
    let (dx, dy) = (p.0 - q.0, p.1 - q.1);
    (dx * dx + dy * dy).sqrt()
}

pub(crate) fn to_segment(p: P, a: P, b: P) -> f64 {
    if a == b {
        return plain(p, a);
    }
    let len2 = (b.0 - a.0) * (b.0 - a.0) + (b.1 - a.1) * (b.1 - a.1);
    let r = ((p.0 - a.0) * (b.0 - a.0) + (p.1 - a.1) * (b.1 - a.1)) / len2;
    if r <= 0.0 {
        return plain(p, a);
    }
    if r >= 1.0 {
        return plain(p, b);
    }
    let s = ((a.1 - p.1) * (b.0 - a.0) - (a.0 - p.0) * (b.1 - a.1)) / len2;
    s.abs() * len2.sqrt()
}

impl Track {
    /// La ligne de ces sommets (deux au moins, finis) ; None sinon.
    pub(crate) fn from_points(pts: Vec<P>) -> Option<Track> {
        if pts.len() < 2 || !pts.iter().all(|p| p.0.abs() < 1e100 && p.1.abs() < 1e100) {
            return None;
        }
        let boxes = (0..(pts.len() - 1).div_ceil(PACK)).map(|i| {
            let part = &pts[i * PACK..((i + 1) * PACK + 1).min(pts.len())];
            part.iter().fold((f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY),
                             |b, p| (b.0.min(p.0), b.1.min(p.1), b.2.max(p.0), b.3.max(p.1)))
        }).collect();
        Some(Track { pts, boxes })
    }

    pub(crate) fn one(&self, p: P) -> f64 {
        let low = |b: &(f64, f64, f64, f64)| {
            let dx = (b.0 - p.0).max(p.0 - b.2).max(0.0);
            let dy = (b.1 - p.1).max(p.1 - b.3).max(0.0);
            dx * dx + dy * dy
        };
        let (mut first, mut near) = (0, f64::INFINITY);
        for (i, b) in self.boxes.iter().enumerate() {
            let d = low(b);
            if d < near {
                (first, near) = (i, d);
            }
        }
        let mut best = f64::INFINITY;
        let run = |i: usize, best: &mut f64| {
            for k in i * PACK..((i + 1) * PACK).min(self.pts.len() - 1) {
                let d = to_segment(p, self.pts[k], self.pts[k + 1]);
                if d < *best {
                    *best = d;
                }
            }
        };
        run(first, &mut best);
        for (i, b) in self.boxes.iter().enumerate() {
            if i != first && low(b) <= best * best * (1.0 + 1e-9) + 1e-300 {
                run(i, &mut best);
            }
        }
        best
    }
}

#[pymethods]
impl Track {
    /// x, y des sommets (deux au moins, finis) ; None sinon.
    #[staticmethod]
    fn of(x: Vec<f64>, y: Vec<f64>) -> Option<Track> {
        if x.len() != y.len() {
            return None;
        }
        Track::from_points(x.into_iter().zip(y).collect())
    }

    /// Distance de chaque point ; None si l'un n'est pas fini.
    fn distances(&self, py: Python<'_>, x: Vec<f64>, y: Vec<f64>) -> Option<Vec<f64>> {
        if x.len() != y.len() || !x.iter().chain(&y).all(|v| v.abs() < 1e100) {
            return None;
        }
        let big = x.len() * self.boxes.len() > 1 << 20;
        Some(gil::run(py, big, || x.iter().zip(&y).map(|(x, y)| self.one((*x, *y))).collect()))
    }
}

/// `math.hypot` tel que refait ici : `core/geom_native.py` le compare au sien avant de se servir du reste.
#[pyfunction]
fn geom_hypot(pairs: Vec<P>) -> Vec<f64> {
    pairs.into_iter().map(|(x, y)| hypot(x, y)).collect()
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("GEOM_API", GEOM_API)?;
    m.add_class::<SegKit>()?;
    m.add_class::<Warp>()?;
    m.add_class::<Track>()?;
    m.add_function(wrap_pyfunction!(geom_hypot, m)?)?;
    Ok(())
}
