//! Contrôles avant et après l'écriture d'un programme : la lecture des lignes ordinaires d'un G-code
//! (`cam/ncread.read_iso`), la mise en segments des mouvements de coupe (`cam/postcheck.cut_segments`) et l'écart
//! entre l'outil et la matière le long d'un rapide (`cam/rapid_check._Probe.gaps`).
//!
//! Même résultat que le code Python, au bit près : mêmes opérations flottantes dans le même ordre, `hypot` de la
//! bibliothèque C pour ce qui vient de numpy, celui de CPython (`vector_norm`) pour ce qui vient de `math`. Tout ce
//! qui sort de l'ordinaire (mot de code peu courant, valeur non finie, arc indécis…) est rendu au code Python.

use pyo3::buffer::PyBuffer;
use pyo3::exceptions::{PyTypeError, PyValueError};
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyList, PyString, PyTuple};

use crate::gil;

/// Version de ces fonctions (lue par `cam/fao_native.py`).
pub const FAO_API: i32 = 1;

/// Cellules (points × pied de l'outil) au-delà desquelles l'écart se calcule sans le verrou de Python.
const FREE_GIL_CELLS: usize = 1_000_000;
/// Mouvements lus d'affilée sans laisser la main aux autres fils Python.
const YIELD_MOVES: usize = 16_384;

// --- fonctions de `math` (CPython 3.12 et suivants) ---------------------------------------------------------------

/// Produit exact : (x × y arrondi, erreur exacte) — `dl_mul` de CPython.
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

/// `math.hypot(x, y)` de CPython ; None : valeur trop petite ou trop grande pour cette version (au code Python).
#[inline]
pub(crate) fn py_hypot(x: f64, y: f64) -> Option<f64> {
    py_norm([x, y])
}

/// La norme de CPython (`math.hypot`, et `math.dist` sur les écarts) ; None comme `py_hypot`.
pub(crate) fn py_norm<const N: usize>(v: [f64; N]) -> Option<f64> {
    let v = v.map(f64::abs);
    let max = v.iter().fold(0.0_f64, |a, b| if *b > a { *b } else { a });
    if v.iter().all(|x| *x == 0.0) {
        return Some(0.0);
    }
    if !(v.iter().all(|x| x.is_finite()) && (1e-300..1e300).contains(&max)) {
        return None;
    }
    let e = ((max.to_bits() >> 52) & 0x7ff) as i64 - 1022; // frexp : max = m × 2^e, 0,5 ≤ m < 1
    let scale = f64::from_bits(((1023 - e) as u64) << 52);
    let (mut csum, mut frac1, mut frac2) = (1.0_f64, 0.0_f64, 0.0_f64);
    for v in v {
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
    Some(h / scale)
}

/// `math.atan2(y, x)` de CPython, x et y finis.
pub(crate) fn py_atan2(y: f64, x: f64) -> f64 {
    if y == 0.0 {
        return if 1.0_f64.copysign(x) == 1.0 { 0.0_f64.copysign(y) } else { std::f64::consts::PI.copysign(y) };
    }
    y.atan2(x)
}

/// Pour la sonde de `cam/fao_native.py` : `math.hypot`, `math.atan2`, `math.cos`, `math.sin`, `math.acos`.
#[pyfunction]
fn fao_math(x: f64, y: f64) -> (Option<f64>, f64, f64, f64, f64) {
    (py_hypot(x, y), py_atan2(y, x), x.cos(), x.sin(), x.acos())
}

// --- lecture des lignes ordinaires --------------------------------------------------------------------------------

/// Les mots d'une ligne ordinaire.
#[derive(Default, Clone, Copy)]
struct Words {
    g: Option<u8>,
    f: Option<f64>,
    x: Option<f64>,
    y: Option<f64>,
    z: Option<f64>,
    i: Option<f64>,
    j: Option<f64>,
}

/// La ligne découpée en mots N, G0 à G3, X, Y, Z, I, J, F, chacun une fois au plus ; None : autre chose (au code
/// Python). Ligne vide : aucun mot.
fn words(s: &str) -> Option<Words> {
    let b = s.as_bytes();
    let mut w = Words::default();
    let mut n_seen = false;
    let blank = |c: u8| c == b' ' || c == b'\t';
    let mut k = 0;
    while k < b.len() {
        if blank(b[k]) {
            k += 1;
            continue;
        }
        let letter = b[k];
        k += 1;
        while k < b.len() && blank(b[k]) {
            k += 1;
        }
        let from = k;
        if k < b.len() && (b[k] == b'-' || b[k] == b'+') {
            k += 1;
        }
        let whole = k;
        while k < b.len() && b[k].is_ascii_digit() {
            k += 1;
        }
        let mut digits = k - whole;
        if k < b.len() && b[k] == b'.' {
            k += 1;
            let part = k;
            while k < b.len() && b[k].is_ascii_digit() {
                k += 1;
            }
            digits += k - part;
        }
        if digits == 0 || (k < b.len() && !blank(b[k]) && !b[k].is_ascii_uppercase()) {
            return None;
        }
        let v: f64 = s[from..k].parse().ok()?;
        if !v.is_finite() {
            return None;
        }
        let slot = match letter {
            b'N' if !n_seen => {
                n_seen = true;
                continue;
            }
            b'G' if w.g.is_none() => {
                w.g = Some(if v == 0.0 {
                    0
                } else if v == 1.0 {
                    1
                } else if v == 2.0 {
                    2
                } else if v == 3.0 {
                    3
                } else {
                    return None;
                });
                continue;
            }
            b'F' => &mut w.f,
            b'X' => &mut w.x,
            b'Y' => &mut w.y,
            b'Z' => &mut w.z,
            b'I' => &mut w.i,
            b'J' => &mut w.j,
            _ => return None,
        };
        if slot.replace(v).is_some() {
            return None;
        }
    }
    Some(w)
}

/// `ncread.arc_center` : (cx, cy, absolus ?, tranché ?) ; None : distance hors de portée (au code Python).
fn arc_center(x: f64, y: f64, nx: f64, ny: f64, i: f64, j: f64, ij_abs: Option<bool>)
    -> Option<(f64, f64, bool, bool)> {
    match ij_abs {
        Some(true) => return Some((i, j, true, true)),
        Some(false) => return Some((x + i, y + j, false, true)),
        None => {}
    }
    let gap = |cx: f64, cy: f64| -> Option<(f64, f64)> {
        let (r0, r1) = (py_hypot(x - cx, y - cy)?, py_hypot(nx - cx, ny - cy)?);
        let far = if r1 > r0 { r1 } else { r0 };
        let t = 1e-4 * far;
        Some(((r0 - r1).abs(), if t > 0.005 { t } else { 0.005 }))
    };
    let (e_rel, t_rel) = gap(x + i, y + j)?;
    let (e_abs, t_abs) = gap(i, j)?;
    if e_abs <= t_abs && e_rel > 10.0 * t_rel {
        return Some((i, j, true, true));
    }
    if e_rel <= t_rel && e_abs > 10.0 * t_abs {
        return Some((x + i, y + j, false, true));
    }
    Some((x + i, y + j, false, false))
}

/// `ncread.ij_gaps`.
fn ij_gaps(x: f64, y: f64, nx: f64, ny: f64, i: f64, j: f64) -> Option<(f64, f64)> {
    let gap = |cx: f64, cy: f64| Some((py_hypot(x - cx, y - cy)? - py_hypot(nx - cx, ny - cy)?).abs());
    Some((gap(i, j)?, gap(x + i, y + j)?))
}

type IsoState = (usize, f64, f64, f64, u8, f64, Option<bool>, bool, Option<(f64, f64)>);

/// Les lignes ordinaires `rows[start:]` d'un G-code en cotes absolues, plan XY, sans cycle en cours, lues d'affilée
/// (`limit` au plus) : leurs mouvements (`cls`), avances et numéros de ligne ajoutés aux trois listes. S'arrête à la
/// première ligne qui sort de l'ordinaire. Rend (lignes lues depuis le début, x, y, z, mouvement modal, avance, lecture
/// apprise des centres d'arcs, centres absolus vus ?, écarts cumulés des arcs indécis dans chaque lecture ou None).
/// `gaps` : ces écarts avant ces lignes.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
#[pyo3(signature = (rows, start, limit, cls, moves, feeds, lines, x, y, z, motion, feed, scale, ij_abs, ij_mode, ij_seen, gaps))]
fn fao_iso(
    py: Python<'_>,
    rows: &Bound<'_, PyList>,
    start: usize,
    limit: usize,
    cls: &Bound<'_, PyAny>,
    moves: &Bound<'_, PyList>,
    feeds: &Bound<'_, PyList>,
    lines: &Bound<'_, PyList>,
    x: f64,
    y: f64,
    z: f64,
    motion: u8,
    feed: f64,
    scale: f64,
    ij_abs: Option<bool>,
    ij_mode: Option<bool>,
    ij_seen: bool,
    gaps: Option<(f64, f64)>,
) -> PyResult<IsoState> {
    let (mut x, mut y, mut z, mut motion, mut feed) = (x, y, z, motion, feed);
    let (mut ij_mode, mut ij_seen, mut gaps) = (ij_mode, ij_seen, gaps);
    let end = rows.len().min(start.saturating_add(limit));
    let mut at = start;
    while at < end {
        let row = rows.get_item(at)?;
        let Ok(row) = row.downcast::<PyString>() else { break };
        let Ok(text) = row.to_str() else { break };
        let Some(w) = words(text) else { break };
        let turn = w.g.unwrap_or(motion);
        if turn > 3 {
            break;
        }
        let new_feed = w.f.map_or(feed, |v| v * scale);
        if w.x.is_none() && w.y.is_none() && w.z.is_none() {
            (motion, feed) = (turn, new_feed);
            at += 1;
            continue;
        }
        let of = |v: Option<f64>, old: f64| v.map_or(old, |v| v * scale);
        let (nx, ny, nz) = (of(w.x, x), of(w.y, y), of(w.z, z));
        let item = if turn >= 2 {
            if w.i.is_none() && w.j.is_none() {
                break;
            }
            let (i, j) = (of(w.i, 0.0), of(w.j, 0.0));
            let Some((cx, cy, is_abs, sure)) = arc_center(x, y, nx, ny, i, j, ij_abs) else { break };
            let (cx, cy, is_abs) = match (sure, ij_mode) {
                (true, _) => {
                    if ij_abs.is_none() {
                        ij_mode = Some(is_abs);
                    }
                    (cx, cy, is_abs)
                }
                (false, Some(true)) => (i, j, true), // cercle entier, petit arc : la lecture des arcs d'avant
                (false, Some(false)) => (x + i, y + j, false),
                (false, None) => {
                    let Some((ga, gr)) = ij_gaps(x, y, nx, ny, i, j) else { break };
                    let (a, r) = gaps.unwrap_or((0.0, 0.0));
                    gaps = Some((a + ga, r + gr));
                    (cx, cy, is_abs)
                }
            };
            ij_seen |= is_abs;
            let kind = if turn == 2 { intern!(py, "arc_cw") } else { intern!(py, "arc_ccw") };
            cls.call1((kind, nx, ny, nz, cx, cy))?
        } else {
            let kind = if turn == 0 {
                intern!(py, "rapid")
            } else if (nx - x).abs() < 1e-9 && (ny - y).abs() < 1e-9 && nz < z {
                intern!(py, "plunge")
            } else {
                intern!(py, "feed")
            };
            cls.call1((kind, nx, ny, nz))?
        };
        (x, y, z, motion, feed) = (nx, ny, nz, turn, new_feed);
        at += 1;
        moves.append(item)?;
        feeds.append(feed)?;
        lines.append(at)?;
    }
    Ok((at, x, y, z, motion, feed, ij_mode, ij_seen, gaps))
}

// --- segments de coupe --------------------------------------------------------------------------------------------

/// `model.arc_points(p, arc, tol)` à la suite de `p`, les segments ajoutés à `a` et `b`. None : au code Python.
pub(crate) fn arc(p: [f64; 3], q: [f64; 3], c: [f64; 2], ccw: bool, tol: f64, a: &mut Vec<f64>, b: &mut Vec<f64>)
    -> Option<()> {
    use std::f64::consts::PI;
    let r = py_hypot(p[0] - c[0], p[1] - c[1])?;
    let a0 = py_atan2(p[1] - c[1], p[0] - c[0]);
    let mut sweep = py_atan2(q[1] - c[1], q[0] - c[0]) - a0;
    if ccw {
        if sweep <= 1e-12 {
            sweep += 2.0 * PI;
        }
    } else if sweep >= -1e-12 {
        sweep -= 2.0 * PI;
    }
    let mut last = p;
    let mut put = |to: [f64; 3]| {
        a.extend_from_slice(&last);
        b.extend_from_slice(&to);
        last = to;
    };
    if r > 1e-9 {
        let step = if tol < r {
            let v = 1.0 - tol / r;
            2.0 * (if v > -1.0 { v } else { -1.0 }).acos()
        } else {
            PI / 4.0
        };
        let n = (sweep.abs() / (if 1e-6 > step { 1e-6 } else { step })).ceil();
        if !n.is_finite() {
            return None;
        }
        let n = n.clamp(1.0, 10000.0) as u32;
        let nf = f64::from(n);
        for k in 1..n {
            let k = f64::from(k);
            let t = a0 + sweep * k / nf;
            put([c[0] + r * t.cos(), c[1] + r * t.sin(), p[2] + (q[2] - p[2]) * k / nf]);
        }
    }
    put(q);
    Some(())
}

/// `postcheck.cut_segments` : (départs, arrivées) des segments de coupe des listes de mouvements `paths`, en octets
/// float64 (n, 3). None : une valeur non finie (au code Python).
#[pyfunction]
fn fao_cut_segments<'py>(
    py: Python<'py>,
    paths: &Bound<'py, PyList>,
    tol: f64,
) -> PyResult<Option<(Bound<'py, PyBytes>, Bound<'py, PyBytes>)>> {
    let (mut a, mut b): (Vec<f64>, Vec<f64>) = (Vec::new(), Vec::new());
    let mut seen = 0usize;
    for moves in paths.iter() {
        let moves = moves.downcast::<PyList>()?.clone();
        let mut prev: Option<[f64; 3]> = None;
        for m in moves.iter() {
            seen += 1;
            if seen % YIELD_MOVES == 0 {
                py.allow_threads(|| {});
            }
            let get = |name: &Bound<'py, PyString>| -> PyResult<f64> { m.getattr(name)?.extract::<f64>() };
            let p = [get(intern!(py, "x"))?, get(intern!(py, "y"))?, get(intern!(py, "z"))?];
            if !p.iter().all(|v| v.is_finite()) {
                return Ok(None);
            }
            if let Some(q) = prev {
                let kind = m.getattr(intern!(py, "kind"))?;
                let kind = kind.downcast::<PyString>()?.to_str()?;
                match kind {
                    "rapid" => {}
                    "arc_cw" | "arc_ccw" => {
                        let c = [get(intern!(py, "cx"))?, get(intern!(py, "cy"))?];
                        if !(c[0].is_finite() && c[1].is_finite())
                            || arc(q, p, c, kind == "arc_ccw", tol, &mut a, &mut b).is_none()
                        {
                            return Ok(None);
                        }
                    }
                    _ => {
                        a.extend_from_slice(&q);
                        b.extend_from_slice(&p);
                    }
                }
            }
            prev = Some(p);
        }
    }
    Ok(Some((bytes(py, &a), bytes(py, &b))))
}

/// Les mouvements de coupe `steps[start:]` d'une suite (`rapid_check.Run.steps` : genre, x, y, z, cx, cy, ligne) à la
/// suite du point `prev`, jusqu'au premier rapide ou cycle (`limit` au plus) : (rang d'après, segments sous le haut du
/// brut `top` en octets float64 (n, 6)), arcs découpés à `tol`. None : une valeur non finie (au code Python).
#[pyfunction]
fn fao_cut_rows<'py>(
    py: Python<'py>,
    steps: &Bound<'py, PyList>,
    start: usize,
    limit: usize,
    prev: (f64, f64, f64),
    top: f64,
    tol: f64,
) -> PyResult<Option<(usize, Bound<'py, PyBytes>)>> {
    let mut last = [prev.0, prev.1, prev.2];
    if !last.iter().all(|v| v.is_finite()) {
        return Ok(None);
    }
    let (mut rows, mut a, mut b): (Vec<f64>, Vec<f64>, Vec<f64>) = (Vec::new(), Vec::new(), Vec::new());
    let end = steps.len().min(start.saturating_add(limit));
    let mut at = start;
    while at < end {
        let s = steps.get_item(at)?;
        let s = s.downcast::<PyTuple>()?;
        let kind = s.get_item(0)?;
        let kind = kind.downcast::<PyString>()?.to_str()?;
        if kind == "rapid" || kind == "area" {
            break;
        }
        let get = |k: usize| -> PyResult<f64> { s.get_item(k)?.extract::<f64>() };
        let p = [get(1)?, get(2)?, get(3)?];
        if !p.iter().all(|v| v.is_finite()) {
            return Ok(None);
        }
        if last[2] < top || p[2] < top {
            a.clear();
            b.clear();
            if kind == "arc_cw" || kind == "arc_ccw" {
                let c = [get(4)?, get(5)?];
                if !(c[0].is_finite() && c[1].is_finite())
                    || arc(last, p, c, kind == "arc_ccw", tol, &mut a, &mut b).is_none()
                {
                    return Ok(None);
                }
            } else {
                a.extend_from_slice(&last);
                b.extend_from_slice(&p);
            }
            for (a, b) in a.chunks_exact(3).zip(b.chunks_exact(3)) {
                if a[2] < top || b[2] < top {
                    rows.extend_from_slice(a);
                    rows.extend_from_slice(b);
                }
            }
        }
        last = p;
        at += 1;
    }
    Ok(Some((at, bytes(py, &rows))))
}

fn bytes<'py>(py: Python<'py>, v: &[f64]) -> Bound<'py, PyBytes> {
    // un tableau de flottants vu comme ses octets : même mémoire, aucun alignement demandé
    PyBytes::new(py, unsafe { std::slice::from_raw_parts(v.as_ptr().cast::<u8>(), std::mem::size_of_val(v)) })
}

// --- écart entre l'outil et la matière ----------------------------------------------------------------------------

#[inline(always)]
fn np_min(a: f64, b: f64) -> f64 {
    if a <= b || a.is_nan() { a } else { b }
}

#[inline(always)]
fn np_max(a: f64, b: f64) -> f64 {
    if a >= b || a.is_nan() { a } else { b }
}

struct Cell {
    di: i64,
    dj: i64,
    /// plus basse hauteur du profil dans cette cellule (`_Probe.prof_lo`)
    lo: f64,
    /// peut être sous la pointe
    tip: bool,
    /// sûrement sous un bout plat (profil nul), où que soit le point dans sa cellule
    sure: bool,
}

/// Le pied d'un outil sur la grille (`rapid_check._Probe`), pour les écarts de `gaps`. Outil : sorte 0 plat, 1 boule
/// (p1 = rayon), 2 cône (p1 = demi-pointe, p2 = tan du demi-angle), 3 profilé (tables), rayon du corps `rb`.
#[pyclass(frozen, module = "vdpathops")]
pub struct RapidProbe {
    cells: Vec<Cell>,
    last_tip: usize,
    kind: u8,
    rlim: f64,
    p1: f64,
    p2: f64,
    hs: Vec<f64>,
    rs: Vec<f64>,
    tip_r: f64,
    res: f64,
    no_matter: f64,
    cut_eps: f64,
}

struct Map<'a> {
    h: &'a [f64],
    h0: &'a [f64],
    ny: i64,
    nx: i64,
    x0: f64,
    y0: f64,
    peak: f64,
}

impl RapidProbe {
    /// `advanced.tool_profile`.
    #[inline(always)]
    fn at(&self, d: f64) -> f64 {
        if !(d <= self.rlim) {
            return f64::INFINITY;
        }
        match self.kind {
            1 => self.p1 - np_max(0.0, self.p1 * self.p1 - d * d).sqrt(),
            2 => np_max(0.0, d - self.p1) / self.p2,
            3 => {
                let k = self.rs.partition_point(|r| *r < d);
                if k < self.hs.len() { self.hs[k] } else { f64::INFINITY }
            }
            _ => 0.0,
        }
    }

    /// Un point : (écart, haut de la matière sous la pointe, vierge ?). Une cellule dont l'écart ne peut pas passer
    /// sous le plus petit déjà trouvé n'est pas calculée ; le minimum rendu est le même (son profil vaut au moins `lo`,
    /// la matière au plus `peak`, et l'arrondi garde l'ordre).
    fn one(&self, m: &Map, cells: &[Cell], q: &[f64]) -> (f64, f64, bool) {
        let ci = ((q[0] - m.x0) / self.res).round_ties_even() as i64;
        let cj = ((q[1] - m.y0) / self.res).round_ties_even() as i64;
        let (mut g, mut u, mut v) = (f64::INFINITY, self.no_matter, false);
        for (n, c) in cells.iter().enumerate() {
            if n > self.last_tip && q[2] + c.lo - m.peak >= g {
                break; // rangées par `lo` : les suivantes sont plus hautes encore
            }
            let (i, j) = (ci + c.di, cj + c.dj);
            let (h, h0) = if i >= 0 && i < m.nx && j >= 0 && j < m.ny {
                let k = (j * m.nx + i) as usize;
                (m.h[k], m.h0[k])
            } else {
                (self.no_matter, self.no_matter)
            };
            if c.sure {
                g = np_min(g, q[2] + 0.0 - h);
                u = np_max(u, h);
                v |= h >= h0 - self.cut_eps && h0 > self.no_matter / 2.0;
                continue;
            }
            if !c.tip && q[2] + c.lo - h >= g {
                continue;
            }
            let d = (m.x0 + i as f64 * self.res - q[0]).hypot(m.y0 + j as f64 * self.res - q[1]);
            g = np_min(g, q[2] + self.at(d) - h);
            if d <= self.tip_r + 1e-9 {
                u = np_max(u, h);
                v |= h >= h0 - self.cut_eps && h0 > self.no_matter / 2.0;
            }
        }
        (g + 0.0, u + 0.0, v)
    }
}

/// Une carte (ny, nx) contiguë en float64.
fn plane(b: &PyBuffer<f64>) -> PyResult<(&[f64], i64, i64)> {
    if b.dimensions() != 2 || !b.is_c_contiguous() {
        return Err(PyTypeError::new_err("carte : tableau float64 (ny, nx) contigu attendu"));
    }
    // la carte n'est modifiée que par le fil qui contrôle, arrêté ici le temps du calcul
    let s = unsafe { std::slice::from_raw_parts(b.buf_ptr() as *const f64, b.item_count()) };
    Ok((s, b.shape()[0] as i64, b.shape()[1] as i64))
}

#[pymethods]
impl RapidProbe {
    #[new]
    #[allow(clippy::too_many_arguments)]
    fn new(
        di: Vec<i64>,
        dj: Vec<i64>,
        lo: Vec<f64>,
        tool: (u8, f64, f64, f64, Vec<f64>, Vec<f64>),
        tip_r: f64,
        res: f64,
        no_matter: f64,
        cut_eps: f64,
    ) -> PyResult<Self> {
        let (kind, rb, p1, p2, hs, rs) = tool;
        let sorted = lo.windows(2).all(|w| w[0] <= w[1]) && lo.iter().all(|v| v.is_finite());
        let grows = rs.iter().chain(&hs).all(|v| v.is_finite()) && rs.windows(2).all(|w| w[0] <= w[1])
            && hs.windows(2).all(|w| w[0] <= w[1]);
        if di.len() != dj.len() || di.len() != lo.len() || !sorted || !grows || kind > 3 || hs.len() != rs.len()
            || !(res > 0.0 && res.is_finite() && rb.is_finite() && p1.is_finite() && p2.is_finite() && tip_r.is_finite())
            || (kind == 2 && p2 <= 0.0)
        {
            return Err(PyValueError::new_err("pied d'outil illisible"));
        }
        let cells: Vec<Cell> = di.iter().zip(&dj).zip(&lo).map(|((&di, &dj), &lo)| {
            // au plus près, le point hors du centre de la cellule la plus proche
            let mid = (di as f64).hypot(dj as f64) * res;
            let (near, far) = (mid - res * 0.7072, mid + res * 0.7072);
            Cell { di, dj, lo, tip: near <= tip_r + 1e-6, sure: kind == 0 && far <= tip_r - 1e-6 && far <= rb - 1e-6 }
        }).collect();
        let last_tip = cells.iter().rposition(|c| c.tip).unwrap_or(0);
        Ok(RapidProbe { cells, last_tip, kind, rlim: rb + 1e-12, p1, p2, hs, rs, tip_r, res, no_matter, cut_eps })
    }

    /// `_Probe.gaps` : (écarts, hauts, vierges) des points (n, 3), en octets (float64, float64, booléens). `peak` : le
    /// plus haut du brut. None : une valeur non finie ou trop grande (au code Python).
    #[allow(clippy::too_many_arguments)]
    fn gaps<'py>(
        &self,
        py: Python<'py>,
        h: &Bound<'py, PyAny>,
        h0: &Bound<'py, PyAny>,
        points: &Bound<'py, PyAny>,
        x0: f64,
        y0: f64,
        need: f64,
        peak: f64,
    ) -> PyResult<Option<(Bound<'py, PyBytes>, Bound<'py, PyBytes>, Bound<'py, PyBytes>)>> {
        let (h, h0, p) = (PyBuffer::<f64>::get(h)?, PyBuffer::<f64>::get(h0)?, PyBuffer::<f64>::get(points)?);
        let (hs, ny, nx) = plane(&h)?;
        let (h0s, ny0, nx0) = plane(&h0)?;
        let (ps, _n, three) = plane(&p)?;
        let sane = |v: f64| v.abs() < 1e6;
        if (ny0, nx0) != (ny, nx) || three != 3 || self.cells.is_empty() {
            return Err(PyTypeError::new_err("cartes et points de tailles différentes"));
        }
        if !(ps.iter().all(|v| sane(*v)) && sane(x0) && sane(y0) && sane(need) && sane(peak)) {
            return Ok(None);
        }
        let m = self.cells.partition_point(|c| c.lo <= need).max(1);
        let map = Map { h: hs, h0: h0s, ny, nx, x0, y0, peak };
        let count = ps.len() / 3;
        let out = gil::run(py, count.saturating_mul(m) >= FREE_GIL_CELLS, || {
            let (mut g, mut u, mut v) = (Vec::with_capacity(count), Vec::with_capacity(count), Vec::with_capacity(count));
            for q in ps.chunks_exact(3) {
                let (a, b, c) = self.one(&map, &self.cells[..m], q);
                g.push(a);
                u.push(b);
                v.push(u8::from(c));
            }
            (g, u, v)
        });
        Ok(Some((bytes(py, &out.0), bytes(py, &out.1), PyBytes::new(py, &out.2))))
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("FAO_API", FAO_API)?;
    m.add_class::<RapidProbe>()?;
    m.add_function(wrap_pyfunction!(fao_math, m)?)?;
    m.add_function(wrap_pyfunction!(fao_iso, m)?)?;
    m.add_function(wrap_pyfunction!(fao_cut_segments, m)?)?;
    m.add_function(wrap_pyfunction!(fao_cut_rows, m)?)?;
    Ok(())
}
