//! Courbes, une à la fois : la longueur d'une cubique ou d'une conique (`core/geom.py` : `Cubic.length`,
//! `Conic.length`) et le contrôle des côtés droits d'une suite de Bézier ajustées (`core/fitcurve.py` : `_held`).
//!
//! Même résultat que le Python au bit près : mêmes opérations flottantes dans le même ordre, `math.hypot` et la somme
//! compensée de CPython (3.12 et suivants) refaits, `hypot` de la bibliothèque C pour ce qui vient de numpy. Une valeur
//! non finie rend None, ou « à voir » : l'appelant refait le calcul en Python.

use crate::{decal, geom};
use pyo3::buffer::PyBuffer;
use pyo3::prelude::*;

/// Version de ce module, lue par `core/texte_native.py`.
pub const VRAP_API: i32 = 1;

/// Abscisses et poids de Gauss-Legendre à 8 points sur [0, 1] (`geom._GL_X`, `geom._GL_W`).
const GL: [(f64, f64); 8] = [
    (0.0198550717512319, 0.0506142681451881),
    (0.1016667612931866, 0.1111905172266872),
    (0.2372337950418355, 0.1568533229389436),
    (0.4082826787521751, 0.1813418916891810),
    (0.5917173212478249, 0.1813418916891810),
    (0.7627662049581645, 0.1568533229389436),
    (0.8983332387068134, 0.1111905172266872),
    (0.9801449282487681, 0.0506142681451881),
];

/// `geom._integrate_speed`
fn integrate(speed: impl Fn(f64) -> f64) -> f64 {
    let (mut total, h) = (0.0, 1.0 / 16.0);
    for k in 0..16 {
        let a = k as f64 * h;
        total += h * decal::py_sum(GL.iter().map(|&(x, w)| w * speed(a + h * x)));
    }
    total
}

/// La longueur d'une cubique (huit nombres) ou d'une conique qui n'est pas un arc de cercle (six et son poids) ; None :
/// en Python.
#[pyfunction]
fn curve_length(c: Vec<f64>) -> Option<f64> {
    let got = match *c.as_slice() {
        [x0, y0, x1, y1, x2, y2, x3, y3] => {
            let (ax, bx, cx) = (x1 - x0, x2 - x1, x3 - x2);
            let (ay, by, cy) = (y1 - y0, y2 - y1, y3 - y2);
            integrate(|t| {
                let u = 1.0 - t;
                let (p, q, r) = (u * u, 2.0 * u * t, t * t);
                geom::hypot(3.0 * (p * ax + q * bx + r * cx), 3.0 * (p * ay + q * by + r * cy))
            })
        }
        [x0, y0, x1, y1, x2, y2, w] => integrate(|t| {
            let u = 1.0 - t;
            let (b0, b1, b2) = (u * u, 2.0 * u * t * w, t * t);
            let (e0, e1, e2) = (-2.0 * u, 2.0 * w * (1.0 - 2.0 * t), 2.0 * t);
            let (d, dd) = (b0 + b1 + b2, e0 + e1 + e2);
            let (nx, ny) = (b0 * x0 + b1 * x1 + b2 * x2, b0 * y0 + b1 * y1 + b2 * y2);
            let (mx, my) = (e0 * x0 + e1 * x1 + e2 * x2, e0 * y0 + e1 * y1 + e2 * y2);
            geom::hypot(mx * d - nx * dd, my * d - ny * dd) / (d * d)
        }),
        _ => return None,
    };
    got.is_finite().then_some(got)
}

/// `fitcurve._held` garde-t-il tels quels ces segments ajustés sur la ligne `line` (n × 2) ? `ends` : leurs arrivées ;
/// `curves` : les huit nombres de ceux qui sont des Bézier ; `basis` : les quatre poids de Bernstein des points
/// contrôlés de chacune ; `limit` : l'écart permis (mm). Faux aussi dans le doute.
#[pyfunction]
fn fit_holds(
    py: Python<'_>, line: &Bound<'_, PyAny>, ends: Vec<(f64, f64)>, curves: Vec<Option<[f64; 8]>>,
    basis: Vec<[f64; 4]>, limit: f64,
) -> PyResult<bool> {
    let buf = PyBuffer::<f64>::get(line)?;
    if buf.dimensions() != 2 || buf.shape()[1] != 2 || ends.len() != curves.len() {
        return Ok(false);
    }
    let v = buf.to_vec(py)?;
    if !v.iter().all(|x| x.is_finite()) || !limit.is_finite() {
        return Ok(false);
    }
    let p: Vec<(f64, f64)> = v.chunks_exact(2).map(|c| (c[0], c[1])).collect();
    let mut a = 0;
    for (end, curve) in ends.iter().zip(&curves) {
        let near = p.iter().enumerate().skip(a + 1).find(|(_, q)| (q.0 - end.0).hypot(q.1 - end.1) < 1e-9);
        let Some((b, _)) = near else {
            return Ok(true); // pas un morceau de la ligne : tout est rendu tel quel
        };
        let run = &p[a..=b];
        a = b;
        let Some(c) = curve else { continue };
        if run.windows(2).all(|w| (w[1].0 - w[0].0).hypot(w[1].1 - w[0].1) <= limit) {
            continue;
        }
        if !c.iter().all(|x| x.is_finite()) || bulges(c, run, &basis, limit) {
            return Ok(false);
        }
    }
    Ok(true)
}

/// Un des points de la Bézier est-il à plus de `limit` de tous les côtés de la ligne ? D'un point au suivant, le côté
/// proche est voisin : la recherche part de lui, dans les deux sens.
fn bulges(c: &[f64; 8], run: &[(f64, f64)], basis: &[[f64; 4]], limit: f64) -> bool {
    let sides = run.len() - 1;
    let mut at = 0;
    for b in basis {
        let q = (
            b[0] * c[0] + b[1] * c[2] + b[2] * c[4] + b[3] * c[6],
            b[0] * c[1] + b[1] * c[3] + b[2] * c[5] + b[3] * c[7],
        );
        let close = |k: usize| {
            let (a, z) = (run[k], run[k + 1]);
            let (dx, dy) = (z.0 - a.0, z.1 - a.1);
            let (wx, wy) = (q.0 - a.0, q.1 - a.1);
            let t = ((wx * dx + wy * dy) / (dx * dx + dy * dy).max(1e-30)).clamp(0.0, 1.0);
            let (ex, ey) = (wx - t * dx, wy - t * dy);
            (ex * ex + ey * ey).sqrt() <= limit
        };
        let found = (0..sides).find_map(|k| {
            let (up, down) = (at + k, at.wrapping_sub(k));
            if up < sides && close(up) {
                Some(up)
            } else if down < sides && close(down) {
                Some(down)
            } else {
                None
            }
        });
        match found {
            Some(k) => at = k,
            None => return true,
        }
    }
    false
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("VRAP_API", VRAP_API)?;
    m.add_function(wrap_pyfunction!(curve_length, m)?)?;
    m.add_function(wrap_pyfunction!(fit_holds, m)?)?;
    Ok(())
}
