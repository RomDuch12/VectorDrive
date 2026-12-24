//! Lissage en arcs des programmes machine : le noyau de `cam/arcfit.py` (`arc_of`, `fit_points`).
//!
//! Origine : VectorDrive, `vectordrive/cam/arcfit.py` (MIT OR Apache-2.0), porté ici en Rust tel quel — même
//! cercle par trois points, mêmes contrôles (rayon, sens, balayage, flèche), même recherche de l'arc le plus long
//! (doublement puis dichotomie), mêmes opérations flottantes dans le même ordre : les programmes écrits doivent
//! rester identiques caractère pour caractère, un autre découpage en arcs n'est pas permis.
//!
//! Étudiés pour ce chantier, sans rien en reprendre (ArtCraft, MIT OR Apache-2.0) : CADCraft
//! `crates/geom/src/curve.rs` (`bulge_to_arc`, `arc_to_bulge`), `crates/engine/src/cmd/modify2/pedit.rs`
//! (`fit_vertices`, deux arcs tangents par sommet) et VectorCraft `crates/trace/src/logo/geom.rs` (`circle_fit`,
//! cercle aux moindres carrés). Aucun n'ajuste des arcs à une tolérance sur une polyligne, et tous découperaient
//! autrement : ils ne peuvent pas remplacer le calcul dont dépendent les programmes.
//!
//! Ce qui est reproduit de numpy, pour l'identité au bit près :
//! - `np.hypot`, `np.arctan2`, `np.cos` : les fonctions de la bibliothèque C, comme ici (`f64::hypot`, `atan2`,
//!   `cos`) ; pas de FMA ;
//! - `%` de numpy : `fmod` ramené au signe du diviseur ;
//! - `da.sum()` : somme par paires (huit cumuls, blocs de 128), par tranches de 8192 éléments (tampon de numpy).
//! L'enveloppe Python (`cam/arcfit_native.py`) compare les deux chemins sur une sonde au premier appel et garde
//! le code Python au moindre écart.
//!
//! Hors du domaine sûr (coordonnée non finie ou énorme : des valeurs infinies ou NaN apparaîtraient en route),
//! les fonctions rendent « pas traité » et le code Python fait le travail.

use std::f64::consts::PI;

use pyo3::buffer::PyBuffer;
use pyo3::exceptions::PyTypeError;
use pyo3::prelude::*;

/// Version des fonctions d'ajustement en arcs (lue par `cam/arcfit_native.py`).
pub const ARCFIT_API: i32 = 1;

/// Au-delà, le calcul peut déborder (inf, NaN) : laissé au code Python.
const LIMIT: f64 = 1e30;
/// Tranche de la somme de numpy (taille de son tampon de réduction).
const SUM_CHUNK: usize = 8192;
/// Bloc de la somme par paires de numpy.
const PW_BLOCK: usize = 128;
/// Points en dessous desquels le verrou global de Python est gardé (module `gil` : 10 000 points ≈ 2 ms de
/// découpe ; le relâcher coûterait plus que le calcul dès qu'un autre fil Python travaille).
const GIL_MIN: usize = 16_384;
/// De même pour un seul essai d'arc (`arcfit_arc` : ≈ 2 ns par point).
const GIL_MIN_ARC: usize = 1_000_000;

pub(crate) type Fit = (f64, f64, bool);

pub(crate) struct Params {
    tol: f64,
    pub(crate) min_segments: usize,
    max_radius: f64,
    max_sweep: f64,
}

/// Tableaux de travail réemployés d'un essai d'arc à l'autre.
#[derive(Default)]
struct Scratch {
    e: Vec<f64>,
    dx: Vec<f64>,
    dy: Vec<f64>,
    da: Vec<f64>,
}

/// Centre du cercle par trois points ; None s'ils sont alignés (`arcfit._circle`).
fn circle(a: (f64, f64), m: (f64, f64), b: (f64, f64)) -> Option<(f64, f64)> {
    let (ax, ay) = a;
    let (bx, by) = m;
    let (cx, cy) = b;
    let d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by));
    if d.abs() < 1e-12 {
        return None;
    }
    let (a2, b2, c2) = (ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy);
    let ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d;
    let uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d;
    Some((ux, uy))
}

/// `a % b` de numpy (b > 0) : reste de `fmod`, ramené dans [0, b[.
fn np_mod(a: f64, b: f64) -> f64 {
    let mut m = a % b;
    if m != 0.0 {
        if m < 0.0 {
            m += b;
        }
    } else {
        m = 0.0;
    }
    m
}

/// Somme par paires de numpy (`pairwise_sum`) : huit cumuls, blocs de 128, moitiés au-delà.
fn pairwise(a: &[f64]) -> f64 {
    let n = a.len();
    if n < 8 {
        let mut res = 0.0;
        for x in a {
            res += *x;
        }
        return res;
    }
    if n <= PW_BLOCK {
        let mut r = [a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7]];
        let end = n - (n % 8);
        let mut i = 8;
        while i < end {
            for (j, v) in r.iter_mut().enumerate() {
                *v += a[i + j];
            }
            i += 8;
        }
        let mut res = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
        while i < n {
            res += a[i];
            i += 1;
        }
        return res;
    }
    let mut n2 = n / 2;
    n2 -= n2 % 8;
    pairwise(&a[..n2]) + pairwise(&a[n2..])
}

/// `ndarray.sum()` de numpy sur un tableau float64 contigu : tranches du tampon, chacune sommée par paires.
fn np_sum(a: &[f64]) -> f64 {
    let mut res = 0.0;
    for c in a.chunks(SUM_CHUNK) {
        res += pairwise(c);
    }
    res
}

/// (cx, cy, horaire ?) de l'arc qui suit les points `p` (x, y à la suite), ou None (`arcfit.arc_of`). Toutes les
/// valeurs sont finies ici (coordonnées bornées par `LIMIT`) : s'arrêter au premier contrôle manqué rend la même
/// réponse que les maximums de numpy.
fn arc_of(p: &[f64], q: &Params, s: &mut Scratch) -> Option<Fit> {
    let k = p.len() / 2;
    if k < q.min_segments.saturating_add(1) || k < 2 {
        return None;
    }
    let h = k / 2;
    let (cx, cy) = circle((p[0], p[1]), (p[2 * h], p[2 * h + 1]), (p[2 * k - 2], p[2 * k - 1]))?;
    let big_r = (p[0] - cx).hypot(p[1] - cy);
    if !(4.0 * q.tol < big_r && big_r < q.max_radius) {
        return None;
    }
    s.e.clear();
    s.dx.clear();
    s.dy.clear();
    for i in 0..k {
        let (dx, dy) = (p[2 * i] - cx, p[2 * i + 1] - cy);
        let e = (dx.hypot(dy) - big_r).abs();
        if e > q.tol {
            return None;
        }
        s.e.push(e);
        s.dx.push(dx);
        s.dy.push(dy);
    }
    s.da.clear();
    let (mut up, mut down) = (true, true);
    let mut prev = s.dy[0].atan2(s.dx[0]);
    for i in 1..k {
        let ang = s.dy[i].atan2(s.dx[i]);
        let da = np_mod((ang - prev) + PI, 2.0 * PI) - PI; // pas d'angle dans ]−π, π]
        up = up && da > 1e-12;
        down = down && da < -1e-12;
        if !(up || down) {
            return None;
        }
        s.da.push(da);
        prev = ang;
    }
    if np_sum(&s.da).abs() > q.max_sweep {
        return None;
    }
    for i in 0..k - 1 {
        // écart des sommets ; flèche de chaque segment
        if s.e[i].max(s.e[i + 1]) + big_r * (1.0 - (s.da[i].abs() / 2.0).cos()) > q.tol {
            return None;
        }
    }
    Some((cx, cy, s.da[0] < 0.0))
}

/// Découpe de la polyligne (`arcfit.fit_points`) : (j, None) droite jusqu'au point j, (j, arc) arc jusqu'à j.
pub(crate) fn fit_points(p: &[f64], q: &Params) -> Vec<(usize, Option<Fit>)> {
    let n = p.len() / 2;
    let ms = q.min_segments;
    let mut s = Scratch::default();
    let mut out = Vec::new();
    let mut i = 0usize;
    while i + 1 < n {
        let j = i.saturating_add(ms);
        let mut best: Option<(usize, Fit)> = None;
        if j < n {
            if let Some(fit) = arc_of(&p[2 * i..2 * (j + 1)], q, &mut s) {
                best = Some((j, fit));
                let (mut lo, mut step, mut hi) = (j, ms, None);
                while lo < n - 1 {
                    let k = (n - 1).min(lo.saturating_add(step));
                    match arc_of(&p[2 * i..2 * (k + 1)], q, &mut s) {
                        None => {
                            hi = Some(k);
                            break;
                        }
                        Some(f) => {
                            lo = k;
                            best = Some((k, f));
                            step = step.saturating_mul(2);
                        }
                    }
                }
                while let Some(top) = hi {
                    if top - lo <= 1 {
                        break;
                    }
                    let mid = (lo + top) / 2;
                    match arc_of(&p[2 * i..2 * (mid + 1)], q, &mut s) {
                        None => hi = Some(mid),
                        Some(f) => {
                            lo = mid;
                            best = Some((mid, f));
                        }
                    }
                }
            }
        }
        match best {
            None => {
                out.push((i + 1, None));
                i += 1;
            }
            Some((j, f)) => {
                out.push((j, Some(f)));
                i = j;
            }
        }
    }
    out
}

/// Points (n, 2) lus d'un tableau numpy float64 contigu ; None hors du domaine sûr.
fn points(obj: &Bound<'_, PyAny>) -> PyResult<Option<Vec<f64>>> {
    let b = PyBuffer::<f64>::get(obj).map_err(|_| PyTypeError::new_err("points : tableau float64 (n, 2) attendu"))?;
    if b.dimensions() != 2 || b.shape()[1] != 2 || !b.is_c_contiguous() {
        return Err(PyTypeError::new_err("points : tableau float64 (n, 2) contigu attendu"));
    }
    let v: Vec<f64> = b.to_vec(obj.py())?;
    if v.iter().all(|x| x.is_finite() && x.abs() <= LIMIT) {
        Ok(Some(v))
    } else {
        Ok(None)
    }
}

pub(crate) fn params(tol: f64, min_segments: usize, max_radius: f64, max_sweep: f64) -> Option<Params> {
    // un arc suit au moins un segment (sinon la recherche n'avancerait pas) ; le code Python prend les autres cas
    if min_segments < 1 {
        return None;
    }
    Some(Params { tol, min_segments, max_radius, max_sweep })
}

/// `arcfit.fit_points` : liste de (j, None) ou (j, (cx, cy, horaire)) ; None : pas traité (au code Python).
#[pyfunction]
#[pyo3(signature = (pts, tol, min_segments=3, max_radius=500.0, max_sweep=1.9 * PI))]
fn arcfit_points(
    py: Python<'_>,
    pts: &Bound<'_, PyAny>,
    tol: f64,
    min_segments: usize,
    max_radius: f64,
    max_sweep: f64,
) -> PyResult<Option<Vec<(usize, Option<Fit>)>>> {
    let (Some(p), Some(q)) = (points(pts)?, params(tol, min_segments, max_radius, max_sweep)) else {
        return Ok(None);
    };
    if p.len() < 2 * GIL_MIN {
        return Ok(Some(fit_points(&p, &q)));
    }
    Ok(Some(py.allow_threads(move || fit_points(&p, &q))))
}

/// `arcfit.arc_of` : (traité ?, None ou (cx, cy, horaire)).
#[pyfunction]
#[pyo3(signature = (pts, tol, min_segments=3, max_radius=500.0, max_sweep=1.9 * PI))]
fn arcfit_arc(
    py: Python<'_>,
    pts: &Bound<'_, PyAny>,
    tol: f64,
    min_segments: usize,
    max_radius: f64,
    max_sweep: f64,
) -> PyResult<(bool, Option<Fit>)> {
    let (Some(p), Some(q)) = (points(pts)?, params(tol, min_segments, max_radius, max_sweep)) else {
        return Ok((false, None));
    };
    if p.len() < 2 * GIL_MIN_ARC {
        return Ok((true, arc_of(&p, &q, &mut Scratch::default())));
    }
    Ok((true, py.allow_threads(move || arc_of(&p, &q, &mut Scratch::default()))))
}

/// Sonde de l'enveloppe Python : pour des points (x, y), les briques du calcul telles que le moteur les fait —
/// hypot(x, y), atan2(y, x), cos(|x| / 2), pas d'angle de x ramené dans ]−π, π], somme des x — à comparer au bit
/// près avec numpy (bibliothèque C, modulo et somme) ; None hors du domaine sûr.
#[pyfunction]
#[allow(clippy::type_complexity)]
fn arcfit_probe(pts: &Bound<'_, PyAny>) -> PyResult<Option<(Vec<f64>, Vec<f64>, Vec<f64>, Vec<f64>, f64)>> {
    let Some(p) = points(pts)? else {
        return Ok(None);
    };
    let x: Vec<f64> = p.chunks_exact(2).map(|c| c[0]).collect();
    let h = p.chunks_exact(2).map(|c| c[0].hypot(c[1])).collect();
    let a = p.chunks_exact(2).map(|c| c[1].atan2(c[0])).collect();
    let c = x.iter().map(|v| (v.abs() / 2.0).cos()).collect();
    let m = x.iter().map(|v| np_mod(v + PI, 2.0 * PI) - PI).collect();
    Ok(Some((h, a, c, m, np_sum(&x))))
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("ARCFIT_API", ARCFIT_API)?;
    m.add_function(wrap_pyfunction!(arcfit_probe, m)?)?;
    m.add_function(wrap_pyfunction!(arcfit_points, m)?)?;
    m.add_function(wrap_pyfunction!(arcfit_arc, m)?)?;
    Ok(())
}
