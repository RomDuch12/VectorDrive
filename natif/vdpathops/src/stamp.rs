//! Empreinte de l'outil dans la carte des hauteurs : le noyau de `cam/simulate.py` (`_stamp_segment`,
//! `_stamp_batch`), de `cam/linkprev.py` (tuiles de « seulement le reste » : impression des parcours d'avant,
//! matière enlevée par un morceau) et du contrôle des rapides (`cam/rapid_check.py`, par `simulate`).
//!
//! Même calcul que le code numpy, cellule par cellule, avec les mêmes opérations flottantes dans le même ordre
//! (pas de FMA, `hypot` de la bibliothèque C comme numpy) : résultat identique au bit près. Conventions reprises :
//! fenêtre de calcul (bornes `floor`/`ceil` de Python ou de numpy selon l'appel), `np.clip`, `np.minimum` (NaN
//! propagé), cartes `float64` ou `float32` (minimum en double puis arrondi en simple, comme numpy), profil
//! `inf` au-delà du rayon de l'outil. Seule différence : les cellules où l'outil ne peut pas toucher (hors de
//! la bande du segment, valeur `inf`, minimum inchangé) ne sont pas parcourues.
//!
//! Échange avec Python : la carte est un tableau numpy lu par le protocole tampon (2D, ou 3D pour les tuiles),
//! modifié sur place ; les segments un tableau `float64` (K, 7) : ax ay az bx by bz rayon de la fenêtre.

use std::collections::HashMap;

use pyo3::buffer::PyBuffer;
use pyo3::exceptions::{PyOverflowError, PyTypeError, PyValueError};
use pyo3::prelude::*;

use crate::gil;

/// Version des fonctions d'empreinte (lue par `cam/stamp_native.py` : un moteur plus ancien n'est pas employé).
pub const STAMP_API: i32 = 1;

/// Segment seul : bornes de Python (`min`/`max`, `int(math.floor(…))`), plongée verticale jusqu'en bas.
const SEGMENT: u8 = 0;
/// Lot (`_stamp_batch`) : bornes de numpy (`np.minimum`, `astype(int)`), valeurs non finies ignorées.
const BATCH: u8 = 1;
/// Morceau de `linkprev` (`_surface`) : bornes de Python, segment de longueur nulle à la cote de son départ.
const SURFACE: u8 = 2;

/// Au-delà, le calcul se fait sans le verrou de Python (module `gil` : ≈ 3 ns par cellule pour une fraise droite,
/// 500 000 cellules ≈ 1,5 ms ; en dessous, rendre le verrou coûterait plus que le calcul quand un autre fil Python
/// travaille).
const FREE_GIL_CELLS: i64 = 500_000;

// --- comparaisons de numpy ----------------------------------------------------------------------------------------

#[inline(always)]
fn np_min(a: f64, b: f64) -> f64 {
    if a <= b || a.is_nan() { a } else { b }
}

#[inline(always)]
fn np_max(a: f64, b: f64) -> f64 {
    if a >= b || a.is_nan() { a } else { b }
}

/// `np.clip(x, 0.0, 1.0)` (NaN gardé).
#[inline(always)]
fn np_clip01(x: f64) -> f64 {
    if x.is_nan() {
        x
    } else if x > 0.0 {
        if x < 1.0 { x } else { 1.0 }
    } else {
        0.0
    }
}

/// `min(a, b)` de Python (le premier si égaux ou NaN en second).
#[inline(always)]
fn py_min(a: f64, b: f64) -> f64 {
    if b < a { b } else { a }
}

#[inline(always)]
fn py_max(a: f64, b: f64) -> f64 {
    if b > a { b } else { a }
}

/// Ordre de `np.searchsorted` (NaN en dernier).
#[inline(always)]
fn np_less(a: f64, b: f64) -> bool {
    a < b || (b.is_nan() && !a.is_nan())
}

fn searchsorted_left(v: &[f64], x: f64) -> usize {
    let (mut lo, mut hi) = (0usize, v.len());
    while lo < hi {
        let mid = lo + (hi - lo) / 2;
        if np_less(v[mid], x) { lo = mid + 1 } else { hi = mid }
    }
    lo
}

#[derive(Debug, Clone, Copy)]
enum IntErr {
    Nan,
    Inf,
}

impl IntErr {
    fn to_py(self) -> PyErr {
        match self {
            IntErr::Nan => PyValueError::new_err("cannot convert float NaN to integer"),
            IntErr::Inf => PyOverflowError::new_err("cannot convert float infinity to integer"),
        }
    }
}

/// `int(x)` de Python sur un flottant entier (borné à i64 : même résultat après les bornes de la grille).
#[inline(always)]
fn py_int(x: f64) -> Result<i64, IntErr> {
    if x.is_nan() {
        Err(IntErr::Nan)
    } else if x.is_infinite() {
        Err(IntErr::Inf)
    } else {
        Ok(x as i64)
    }
}

/// `astype(int)` de numpy sur x86-64 : hors des entiers 64 bits (NaN, infini), la valeur « indéfinie » i64::MIN.
#[inline(always)]
fn np_int(x: f64) -> i64 {
    if x >= -9223372036854775808.0 && x < 9223372036854775808.0 { x as i64 } else { i64::MIN }
}

// --- outil ------------------------------------------------------------------------------------------------------

/// Profil de l'outil (`cam.advanced.tool_profile`) : hauteur de sa surface au-dessus de la pointe à la distance d
/// de l'axe ; `inf` au-delà de `rb + 1e-12`. kind : 0 plat, 1 boule (p1 = rayon), 2 cône (p1 = demi-pointe,
/// p2 = tan du demi-angle), 3 outil profilé (table des hauteurs et des rayons de `profile_table`).
#[pyclass(frozen, module = "vdpathops")]
pub struct StampTool {
    kind: u8,
    rlim: f64,
    hi2: f64,
    lo2: f64,
    p1: f64,
    p2: f64,
    hs: Vec<f64>,
    rs: Vec<f64>,
    /// profil lisse (boule, cône) dont l'écart dû à `sqrt(d²)` au lieu de `hypot` reste sous 1e-9 mm : tri
    /// rapide des cellules qui ne changent pas (voir `run`)
    approx: bool,
    /// plus bas du profil (0 sauf outil profilé) : borne de la cote de l'outil sur tout un segment
    pmin: f64,
}

/// Marge du tri rapide (mm) : bien au-delà de l'écart entre le profil approché et le profil exact (< 1e-9 mm).
const APPROX_MARGIN: f64 = 1e-6;
/// Cotes au-delà desquelles le tri rapide n'est pas employé (l'arrondi y dépasserait la marge).
const APPROX_MAX_Z: f64 = 1e6;

#[pymethods]
impl StampTool {
    #[new]
    #[pyo3(signature = (kind, rb, p1=0.0, p2=0.0, heights=None, radii=None))]
    fn new(kind: u8, rb: f64, p1: f64, p2: f64, heights: Option<Vec<f64>>, radii: Option<Vec<f64>>) -> PyResult<Self> {
        if kind > 3 {
            return Err(PyValueError::new_err("sorte d'outil inconnue (0 plat, 1 boule, 2 cône, 3 profil)"));
        }
        let (hs, rs) = (heights.unwrap_or_default(), radii.unwrap_or_default());
        if kind == 3 && (hs.is_empty() || hs.len() != rs.len()) {
            return Err(PyValueError::new_err("outil profilé : tables des hauteurs et des rayons de même longueur"));
        }
        let rlim = rb + 1e-12;
        // tri rapide sur le carré de la distance, avec une marge bien plus large que l'erreur de `hypot`
        let hi2 = if rlim >= 0.0 { let h = rlim * (1.0 + 1e-9); h * h } else { -1.0 };
        let lo2 = if rlim > 0.0 { let l = rlim * (1.0 - 1e-9); l * l } else { -1.0 };
        // écart de profil pour une distance fausse de 3 ulp (sqrt(d²) contre hypot) : boule, d·Δd/√(r² − d²) avec
        // d² < lo2, soit ≤ 2e-11·r ; cône, Δd / tan, soit ≤ 7e-16·r / tan — gardés sous 1e-9 mm
        let approx = rlim.is_finite() && p1.is_finite() && match kind {
            1 => rlim < 50.0,
            2 => p2 > 0.0 && rlim / p2 < 1e5,
            _ => false,
        };
        // plus bas du profil (borne exacte, arrondis compris) ; -inf : inconnu
        let pmin = match kind {
            0 => 0.0,
            1 if p1 >= 0.0 => 0.0,                       // p1 − √(≤ p1²) ≥ 0 (√ de fl(p1²) = p1)
            2 if p2 > 0.0 => 0.0,
            3 if hs.iter().all(|h| !h.is_nan()) => hs.iter().cloned().fold(f64::INFINITY, f64::min),
            _ => f64::NEG_INFINITY,
        };
        Ok(StampTool { kind, rlim, hi2, lo2, p1, p2, hs, rs, approx, pmin })
    }

    /// Le profil à la distance d (essais : comparé à `tool_profile`).
    fn profile(&self, d: f64) -> f64 {
        self.at(d)
    }
}

impl StampTool {
    #[inline(always)]
    fn at(&self, d: f64) -> f64 {
        if !(d <= self.rlim) {
            return f64::INFINITY;
        }
        match self.kind {
            1 => self.p1 - np_max(0.0, self.p1 * self.p1 - d * d).sqrt(),
            2 => np_max(0.0, d - self.p1) / self.p2,
            3 => {
                let k = searchsorted_left(&self.rs, d);
                if k < self.hs.len() { self.hs[k] } else { f64::INFINITY }
            }
            _ => 0.0,
        }
    }

    /// Profil lisse (boule, cône) à la distance d, dans le rayon (tri rapide seulement).
    #[inline(always)]
    fn smooth(&self, d: f64) -> f64 {
        if self.kind == 1 {
            self.p1 - np_max(0.0, self.p1 * self.p1 - d * d).sqrt()
        } else {
            np_max(0.0, d - self.p1) / self.p2
        }
    }

    /// Le profil au décalage (px, py), d2 = px² + py² : `hypot` seulement près du bord (ou pour un profil non plat).
    #[inline(always)]
    fn at_xy(&self, px: f64, py: f64, d2: f64) -> f64 {
        if d2 > self.hi2 {
            return f64::INFINITY;
        }
        if self.kind == 0 && d2 < self.lo2 {
            return 0.0;
        }
        self.at(px.hypot(py))
    }
}

// --- carte ------------------------------------------------------------------------------------------------------

trait Px: Copy + Send + Sync + 'static {
    fn ld(self) -> f64;
    fn st(v: f64) -> Self;
}

impl Px for f64 {
    #[inline(always)]
    fn ld(self) -> f64 {
        self
    }
    #[inline(always)]
    fn st(v: f64) -> Self {
        v
    }
}

impl Px for f32 {
    #[inline(always)]
    fn ld(self) -> f64 {
        self as f64
    }
    #[inline(always)]
    fn st(v: f64) -> Self {
        v as f32
    }
}

/// Une carte (ou une tuile) : pointeur sur sa première cellule, pas des lignes et des colonnes en éléments.
#[derive(Clone, Copy)]
struct Grid<T> {
    p: *mut T,
    ny: i64,
    nx: i64,
    rs: isize,
    cs: isize,
}

// le tampon numpy reste tenu (PyBuffer) pendant tout le calcul
unsafe impl<T> Send for Grid<T> {}
unsafe impl<T> Sync for Grid<T> {}

impl<T: Px> Grid<T> {
    #[inline(always)]
    unsafe fn cell(&self, j: i64, i: i64) -> *mut T {
        self.p.offset(j as isize * self.rs + i as isize * self.cs)
    }
}

enum Buf {
    F64(PyBuffer<f64>),
    F32(PyBuffer<f32>),
}

fn check<T: pyo3::buffer::Element>(b: &PyBuffer<T>, ndim: usize) -> PyResult<()> {
    let item = std::mem::size_of::<T>() as isize;
    if b.dimensions() != ndim {
        return Err(PyTypeError::new_err(format!("carte : tableau à {ndim} dimensions attendu")));
    }
    if b.readonly() {
        return Err(PyTypeError::new_err("carte : tableau en lecture seule"));
    }
    if b.strides().iter().any(|s| s % item != 0) {
        return Err(PyTypeError::new_err("carte : pas des cellules non alignés"));
    }
    Ok(())
}

fn acquire(obj: &Bound<'_, PyAny>, ndim: usize) -> PyResult<Buf> {
    if let Ok(b) = PyBuffer::<f64>::get(obj) {
        check(&b, ndim)?;
        return Ok(Buf::F64(b));
    }
    match PyBuffer::<f32>::get(obj) {
        Ok(b) => {
            check(&b, ndim)?;
            Ok(Buf::F32(b))
        }
        Err(_) => Err(PyTypeError::new_err("carte : tableau numpy float64 ou float32 attendu")),
    }
}

/// La carte 2D d'un tampon, ou la tuile n d'un tampon 3D.
fn grid_of<T: pyo3::buffer::Element>(b: &PyBuffer<T>, tile: Option<usize>) -> Grid<T> {
    let item = std::mem::size_of::<T>() as isize;
    let (sh, st) = (b.shape(), b.strides());
    let base = b.buf_ptr() as *mut T;
    match tile {
        None => Grid { p: base, ny: sh[0] as i64, nx: sh[1] as i64, rs: st[0] / item, cs: st[1] / item },
        Some(n) => Grid {
            p: unsafe { base.offset(n as isize * (st[0] / item)) },
            ny: sh[1] as i64,
            nx: sh[2] as i64,
            rs: st[1] / item,
            cs: st[2] / item,
        },
    }
}

// --- segment ----------------------------------------------------------------------------------------------------

#[derive(Clone, Copy)]
struct Seg {
    ax: f64,
    ay: f64,
    az: f64,
    bx: f64,
    by: f64,
    bz: f64,
    r: f64,
}

impl Seg {
    fn finite(&self) -> bool {
        [self.ax, self.ay, self.az, self.bx, self.by, self.bz, self.r].iter().all(|v| v.is_finite())
    }
}

/// Fenêtre (i0, i1, j0, j1) du segment au rayon r, comme le code Python (ou numpy pour un lot) ; None : vide.
fn window(s: &Seg, x0: f64, y0: f64, res: f64, nx: i64, ny: i64, mode: u8) -> Result<Option<[i64; 4]>, IntErr> {
    let (c0, c1, c2, c3) = if mode == BATCH {
        let f0 = ((np_min(s.ax, s.bx) - s.r - x0) / res).floor();
        let f1 = ((np_max(s.ax, s.bx) + s.r - x0) / res).ceil();
        let f2 = ((np_min(s.ay, s.by) - s.r - y0) / res).floor();
        let f3 = ((np_max(s.ay, s.by) + s.r - y0) / res).ceil();
        (np_int(f0), np_int(f1), np_int(f2), np_int(f3))
    } else {
        let c0 = py_int(((py_min(s.ax, s.bx) - s.r - x0) / res).floor())?;
        let c1 = py_int(((py_max(s.ax, s.bx) + s.r - x0) / res).ceil())?;
        let c2 = py_int(((py_min(s.ay, s.by) - s.r - y0) / res).floor())?;
        let c3 = py_int(((py_max(s.ay, s.by) + s.r - y0) / res).ceil())?;
        (c0, c1, c2, c3)
    };
    let (i0, i1, j0, j1) = (c0.max(0), c1.min(nx - 1), c2.max(0), c3.min(ny - 1));
    if i1 < i0 || j1 < j0 { Ok(None) } else { Ok(Some([i0, i1, j0, j1])) }
}

/// Colonnes de la ligne y où la capsule (segment épaissi de rr) peut toucher, élargies d'une cellule ; None : aucune.
#[allow(clippy::too_many_arguments)]
fn band(s: &Seg, rr: f64, y: f64, x0: f64, res: f64, i0: i64, i1: i64) -> Option<(i64, i64)> {
    let (mut lo, mut hi) = (f64::INFINITY, f64::NEG_INFINITY);
    for (cx, cy) in [(s.ax, s.ay), (s.bx, s.by)] {
        let dy = y - cy;
        if dy.abs() <= rr {
            let w = (rr * rr - dy * dy).max(0.0).sqrt();
            lo = lo.min(cx - w);
            hi = hi.max(cx + w);
        }
    }
    let (vx, vy) = (s.bx - s.ax, s.by - s.ay);
    let l = vx.hypot(vy);
    if l > 0.0 {
        let (nx, ny) = (-vy / l * rr, vx / l * rr);
        let c = [(s.ax + nx, s.ay + ny), (s.bx + nx, s.by + ny), (s.bx - nx, s.by - ny), (s.ax - nx, s.ay - ny)];
        for k in 0..4 {
            let ((px, py), (qx, qy)) = (c[k], c[(k + 1) % 4]);
            if (py - y) * (qy - y) <= 0.0 {
                if py == qy {
                    lo = lo.min(px.min(qx));
                    hi = hi.max(px.max(qx));
                } else {
                    let x = px + (y - py) * (qx - px) / (qy - py);
                    lo = lo.min(x);
                    hi = hi.max(x);
                }
            }
        }
    }
    if !(lo <= hi) {
        return None;
    }
    let c0 = (((lo - x0) / res).floor() as i64).saturating_sub(1).max(i0);
    let c1 = (((hi - x0) / res).ceil() as i64).saturating_add(1).min(i1);
    if c1 < c0 { None } else { Some((c0, c1)) }
}

/// Ce que fait le noyau d'une cellule : creuser (`np.minimum`) ou mesurer (plus grande épaisseur enlevée).
#[derive(Clone, Copy, PartialEq)]
enum Op {
    Cut,
    Gain,
}

/// Le calcul d'un segment sur sa fenêtre `w` : creuse la carte (Op::Cut) ou rend le plus grand H − cote de
/// l'outil (Op::Gain, NaN propagé comme `ndarray.max`).
#[allow(clippy::too_many_arguments)]
fn run<T: Px>(g: &Grid<T>, s: &Seg, tool: &StampTool, x0: f64, y0: f64, res: f64, mode: u8, w: [i64; 4], op: Op)
    -> f64 {
    let (vx, vy, vz) = (s.bx - s.ax, s.by - s.ay, s.bz - s.az);
    let l2 = vx * vx + vy * vy;
    let along = l2 > 1e-18;
    // segment vertical : jusqu'au bas (simulation) ou à la cote du départ (morceau de `linkprev`)
    let t0 = if mode != SURFACE && s.bz < s.az { 1.0 } else { 0.0 };
    let [i0, i1, j0, j1] = w;
    // hors de la bande du segment la cote de l'outil est `inf` : minimum inchangé, cellule sautée
    let rr = tool.rlim * (1.0 + 1e-9) + 2.0 * res + 1e-9;
    let finite = s.finite() && x0.is_finite() && y0.is_finite() && res.is_finite();
    let banded = op == Op::Cut && i1 - i0 >= 16 && finite && res > 0.0 && rr.is_finite();
    // la cote de l'outil ne descend nulle part sous lb : t ∈ [0, 1], fl(t·vz) entre 0 et vz, fl(az + ·) et
    // fl(· + profil) croissants — une cellule déjà à lb ou plus bas ne change pas (NaN : rien n'est sauté)
    let lb = if finite { s.az.min(s.az + vz) + tool.pmin } else { f64::NAN };
    let mut m = f64::NEG_INFINITY;
    for j in j0..=j1 {
        let y = y0 + (j as f64) * res;
        let (c0, c1) = if banded {
            match band(s, rr, y, x0, res, i0, i1) {
                Some(c) => c,
                None => continue,
            }
        } else {
            (i0, i1)
        };
        let dy = y - s.ay;
        for i in c0..=c1 {
            unsafe {
                let q = g.cell(j, i);
                let h = (*q).ld();
                let low = match op {
                    Op::Cut => h <= lb,
                    // mesurer : seul compte max(0, plus grand écart) ; h − v ≤ fl(h − lb)
                    Op::Gain => h - lb <= np_max(m, 0.0),
                };
                if low {
                    continue;
                }
                let x = x0 + (i as f64) * res;
                let t = if along { np_clip01(((x - s.ax) * vx + dy * vy) / l2) } else { t0 };
                let (px, py) = (x - (s.ax + t * vx), y - (s.ay + t * vy));
                let z = s.az + t * vz;
                let d2 = px * px + py * py;
                // tri rapide : la cote approchée (sqrt(d²), à moins de 1e-9 mm de l'exacte) montre que la cellule
                // ne change pas (creuser : cote au-dessus de la matière ; mesurer : écart sous le plus grand) — la
                // cote exacte (`hypot`, comme numpy) n'est calculée que pour les autres : résultat inchangé
                if tool.approx && d2 < tool.lo2 && z.abs() < APPROX_MAX_Z && h.abs() < APPROX_MAX_Z {
                    let va = z + tool.smooth(d2.sqrt());
                    let same = match op {
                        Op::Cut => va > h + APPROX_MARGIN,
                        Op::Gain => h - va < np_max(m, 0.0) - APPROX_MARGIN,
                    };
                    if same {
                        continue;
                    }
                }
                let v = z + tool.at_xy(px, py, d2);
                match op {
                    Op::Gain => m = np_max(m, h - v),
                    Op::Cut => {
                        if mode == BATCH && !v.is_finite() {
                            continue;
                        }
                        if !(h <= v || h.is_nan()) {
                            *q = T::st(v);
                        }
                    }
                }
            }
        }
    }
    m
}

fn seg_of(v: &[f64]) -> Seg {
    Seg { ax: v[0], ay: v[1], az: v[2], bx: v[3], by: v[4], bz: v[5], r: v[6] }
}

/// Segments (K, 7) lus d'un tableau numpy float64 contigu.
fn segments(obj: &Bound<'_, PyAny>) -> PyResult<Vec<Seg>> {
    let b = PyBuffer::<f64>::get(obj).map_err(|_| PyTypeError::new_err("segments : tableau float64 (K, 7) attendu"))?;
    if b.dimensions() != 2 || b.shape()[1] != 7 || !b.is_c_contiguous() {
        return Err(PyTypeError::new_err("segments : tableau float64 (K, 7) contigu attendu"));
    }
    let v: Vec<f64> = b.to_vec(obj.py())?;
    Ok(v.chunks_exact(7).map(seg_of).collect())
}

fn cells(w: &[i64; 4]) -> i64 {
    (w[1] - w[0] + 1).saturating_mul(w[3] - w[2] + 1)
}

/// Cellules à peu près couvertes par les fenêtres des segments, avant tout calcul (verrou rendu ou gardé).
fn rough_cells(segs: &[Seg], res: f64) -> f64 {
    let side = |d: f64, r: f64| (d.abs() + 2.0 * r) / res + 2.0;
    segs.iter()
        .map(|s| side(s.ax - s.bx, s.r) * side(s.ay - s.by, s.r))
        .map(|c| if c >= 0.0 { c } else { 0.0 })                // NaN : segment ignoré par le calcul
        .sum()
}

fn big(segs: &[Seg], res: f64) -> bool {
    rough_cells(segs, res) >= FREE_GIL_CELLS as f64
}

fn above(s: &Seg, top: Option<f64>) -> bool {
    matches!(top, Some(t) if s.az >= t && s.bz >= t)
}

/// Fils de calcul au plus (cœurs de la machine, au plus 16).
fn workers() -> usize {
    std::thread::available_parallelism().map(|n| n.get()).unwrap_or(1).clamp(1, 16)
}

/// `job` sur `nw` fils, le fil appelant compris. `job` prend ses morceaux à un compteur partagé jusqu'à épuisement :
/// si le système refuse un fil (ressources), on n'en demande pas d'autre et ceux qui tournent — au pire le fil
/// appelant seul — font tout le travail, sans panique.
fn on_threads<F: Fn() + Sync>(nw: usize, job: F) {
    let job = &job;
    std::thread::scope(|sc| {
        for _ in 1..nw {
            if std::thread::Builder::new().spawn_scoped(sc, job).is_err() {
                break;
            }
        }
        job();
    });
}

/// Cellules au-delà desquelles un paquet de segments est partagé entre les cœurs.
const PARALLEL_CELLS: i64 = 4_000_000;

/// Les segments sur une carte, dans l'ordre (les fenêtres d'abord : à la première borne non entière, comme Python,
/// seuls les segments d'avant sont imprimés puis l'erreur est rendue). Gros paquet : la carte en bandes de lignes
/// partagées entre les cœurs, chaque bande reçoit tous ses segments dans l'ordre — chaque cellule voit la même
/// suite de minimums qu'en un seul fil, le résultat est le même au bit près.
#[allow(clippy::too_many_arguments)]
fn cut_all<T: Px>(g: &Grid<T>, segs: &[Seg], tool: &StampTool, x0: f64, y0: f64, res: f64, top: Option<f64>, mode: u8)
    -> Result<(), IntErr> {
    let mut todo: Vec<(usize, [i64; 4])> = Vec::with_capacity(segs.len());
    let mut err = None;
    let mut work = 0i64;
    for (k, s) in segs.iter().enumerate() {
        if above(s, top) {
            continue;
        }
        match window(s, x0, y0, res, g.nx, g.ny, mode) {
            Ok(Some(w)) => {
                work = work.saturating_add(cells(&w));
                todo.push((k, w));
            }
            Ok(None) => {}
            Err(e) => {
                err = Some(e);
                break;
            }
        }
    }
    let nw = workers();
    if nw <= 1 || work < PARALLEL_CELLS || g.ny < 2 * nw as i64 {
        for &(k, w) in &todo {
            run(g, &segs[k], tool, x0, y0, res, mode, w, Op::Cut);
        }
    } else {
        // bandes plus nombreuses que les fils (charge inégale selon l'endroit) ; prises au fur et à mesure
        let nb = (nw * 4) as i64;
        let h = (g.ny + nb - 1) / nb;
        let next = std::sync::atomic::AtomicI64::new(0);
        on_threads(nw, || loop {
            let b = next.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
            let (ja, jb) = (b * h, ((b + 1) * h - 1).min(g.ny - 1));
            if ja >= g.ny {
                break;
            }
            for &(k, w) in &todo {
                let (j0, j1) = (w[2].max(ja), w[3].min(jb));
                if j0 <= j1 {
                    run(g, &segs[k], tool, x0, y0, res, mode, [w[0], w[1], j0, j1], Op::Cut);
                }
            }
        });
    }
    match err {
        Some(e) => Err(e),
        None => Ok(()),
    }
}

/// Creuse dans la carte `h` (numpy 2D, float64 ou float32, modifiée sur place) la trace de l'outil sur le
/// segment a → b, fenêtre au rayon r ; `top` : rien si les deux bouts sont à cette cote ou plus haut.
#[pyfunction]
#[pyo3(signature = (h, ax, ay, az, bx, by, bz, r, tool, x0, y0, res, top=None, mode=0))]
#[allow(clippy::too_many_arguments)]
fn stamp_segment(py: Python<'_>, h: &Bound<'_, PyAny>, ax: f64, ay: f64, az: f64, bx: f64, by: f64, bz: f64, r: f64,
                 tool: &Bound<'_, StampTool>, x0: f64, y0: f64, res: f64, top: Option<f64>, mode: u8) -> PyResult<()> {
    let s = Seg { ax, ay, az, bx, by, bz, r };
    if above(&s, top) {
        return Ok(());
    }
    let t = tool.get();
    let buf = acquire(h, 2)?;
    macro_rules! go {
        ($b:expr) => {{
            let g = grid_of($b, None);
            if let Some(w) = window(&s, x0, y0, res, g.nx, g.ny, mode).map_err(IntErr::to_py)? {
                if cells(&w) > FREE_GIL_CELLS {
                    py.allow_threads(|| run(&g, &s, t, x0, y0, res, mode, w, Op::Cut));
                } else {
                    run(&g, &s, t, x0, y0, res, mode, w, Op::Cut);
                }
            }
        }};
    }
    match &buf {
        Buf::F64(b) => go!(b),
        Buf::F32(b) => go!(b),
    }
    Ok(())
}

/// Les segments `segs` (float64 (K, 7)) dans la carte `h`, sans le verrou de Python (gros paquet) ; `mode` 1 : comme
/// `_stamp_batch` (valeurs non finies ignorées), 0 : comme `_stamp_segment` l'un après l'autre.
#[pyfunction]
#[pyo3(signature = (h, segs, tool, x0, y0, res, top=None, mode=1))]
#[allow(clippy::too_many_arguments)]
fn stamp_many(py: Python<'_>, h: &Bound<'_, PyAny>, segs: &Bound<'_, PyAny>, tool: &Bound<'_, StampTool>, x0: f64,
              y0: f64, res: f64, top: Option<f64>, mode: u8) -> PyResult<()> {
    let sv = segments(segs)?;
    let t = tool.get();
    let buf = acquire(h, 2)?;
    let free = big(&sv, res);
    let out = match &buf {
        Buf::F64(b) => {
            let g = grid_of(b, None);
            gil::run(py, free, || cut_all(&g, &sv, t, x0, y0, res, top, mode))
        }
        Buf::F32(b) => {
            let g = grid_of(b, None);
            gil::run(py, free, || cut_all(&g, &sv, t, x0, y0, res, top, mode))
        }
    };
    out.map_err(IntErr::to_py)
}

// --- tuiles de `linkprev` ---------------------------------------------------------------------------------------

/// Carte en tuiles de `linkprev._Tiles` : `block` (n, T, T) (les tuiles en sont des vues), `keys` les (i, j) de
/// chaque tuile dans l'ordre de `block`, origine (x0, y0), pas `res`, côté d'une tuile `side` (= T · res).
#[pyclass(frozen, module = "vdpathops")]
pub struct TileMap {
    buf: Buf,
    keys: HashMap<(i64, i64), usize>,
    bounds: [i64; 4],
    x0: f64,
    y0: f64,
    res: f64,
    side: f64,
}

/// Les tuiles (i, j) que recouvre la fenêtre du segment (`_Tiles.parts`) : (tuiles présentes, une manque-t-elle ?).
type Parts = (Vec<(usize, f64, f64)>, bool);

impl TileMap {
    fn parts(&self, s: &Seg) -> Result<Parts, IntErr> {
        let i0 = py_int(((py_min(s.ax, s.bx) - s.r - self.x0) / self.side).floor())?;
        let i1 = py_int(((py_max(s.ax, s.bx) + s.r - self.x0) / self.side).floor())?;
        let j0 = py_int(((py_min(s.ay, s.by) - s.r - self.y0) / self.side).floor())?;
        let j1 = py_int(((py_max(s.ay, s.by) + s.r - self.y0) / self.side).floor())?;
        let mut out = Vec::new();
        if i1 < i0 || j1 < j0 {
            return Ok((out, false));
        }
        let [bi0, bi1, bj0, bj1] = self.bounds;
        for i in i0.max(bi0)..=i1.min(bi1) {
            for j in j0.max(bj0)..=j1.min(bj1) {
                if let Some(&n) = self.keys.get(&(i, j)) {
                    out.push((n, self.x0 + (i as f64) * self.side, self.y0 + (j as f64) * self.side));
                }
            }
        }
        let wanted = ((i1 as i128) - (i0 as i128) + 1) * ((j1 as i128) - (j0 as i128) + 1);
        let missing = wanted > out.len() as i128;
        Ok((out, missing))
    }

    /// Les segments répartis sur leurs tuiles (dans l'ordre de `parts`, arrêt à la première borne non entière),
    /// puis chaque tuile creusée avec ses segments dans l'ordre — les tuiles entre les cœurs : chaque cellule voit
    /// la même suite de minimums qu'en un seul fil.
    fn stamp_all(&self, segs: &[Seg], tool: &StampTool, top: f64) -> Result<(), IntErr> {
        let n = self.keys.len();
        let mut per: Vec<Vec<usize>> = vec![Vec::new(); n];
        let mut origin = vec![(0.0f64, 0.0f64); n];
        let mut err = None;
        let mut pairs = 0usize;
        for (k, s) in segs.iter().enumerate() {
            match self.parts(s) {
                Ok((parts, _)) => {
                    if s.az >= top && s.bz >= top {
                        continue;                        // `_stamp_segment` : au-dessus de la pièce
                    }
                    for (m, tx, ty) in parts {
                        per[m].push(k);
                        origin[m] = (tx, ty);
                        pairs += 1;
                    }
                }
                Err(e) => {
                    err = Some(e);
                    break;
                }
            }
        }
        let res = self.res;
        let first: std::sync::Mutex<Option<IntErr>> = std::sync::Mutex::new(None);
        let one = |tile: &dyn Fn(usize) -> TileRef, m: usize| {
            let (tx, ty) = origin[m];
            for &k in &per[m] {
                let s = &segs[k];
                let got = match tile(m) {
                    TileRef::F64(g) => window(s, tx, ty, res, g.nx, g.ny, SEGMENT)
                        .map(|w| w.map(|w| run(&g, s, tool, tx, ty, res, SEGMENT, w, Op::Cut))),
                    TileRef::F32(g) => window(s, tx, ty, res, g.nx, g.ny, SEGMENT)
                        .map(|w| w.map(|w| run(&g, s, tool, tx, ty, res, SEGMENT, w, Op::Cut))),
                };
                if let Err(e) = got {
                    first.lock().unwrap().get_or_insert(e);
                    return;
                }
            }
        };
        let busy: Vec<usize> = (0..n).filter(|&m| !per[m].is_empty()).collect();
        let nw = workers().min(busy.len());
        self.with_tiles(|tile| {
            if nw <= 1 || pairs < 2048 {
                for &m in &busy {
                    one(tile, m);
                }
            } else {
                let next = std::sync::atomic::AtomicUsize::new(0);
                on_threads(nw, || loop {
                    let b = next.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
                    if b >= busy.len() {
                        break;
                    }
                    one(tile, busy[b]);
                });
            }
        });
        match err.or(first.into_inner().unwrap()) {
            Some(e) => Err(e),
            None => Ok(()),
        }
    }

    fn with_tiles<R>(&self, f: impl FnOnce(&(dyn Fn(usize) -> TileRef + Sync)) -> R) -> R {
        match &self.buf {
            Buf::F64(b) => f(&|n| TileRef::F64(grid_of(b, Some(n)))),
            Buf::F32(b) => f(&|n| TileRef::F32(grid_of(b, Some(n)))),
        }
    }
}

enum TileRef {
    F64(Grid<f64>),
    F32(Grid<f32>),
}

/// Un morceau de `linkprev` sur une tuile (`_surface`) : None au-dessus de la pièce ou hors de la tuile.
fn surface_on(tr: &TileRef, s: &Seg, tool: &StampTool, tx: f64, ty: f64, res: f64, op: Op)
    -> Result<Option<f64>, IntErr> {
    if s.az >= 0.0 && s.bz >= 0.0 {
        return Ok(None);
    }
    Ok(match tr {
        TileRef::F64(g) => {
            window(s, tx, ty, res, g.nx, g.ny, SURFACE)?.map(|w| run(g, s, tool, tx, ty, res, SURFACE, w, op))
        }
        TileRef::F32(g) => {
            window(s, tx, ty, res, g.nx, g.ny, SURFACE)?.map(|w| run(g, s, tool, tx, ty, res, SURFACE, w, op))
        }
    })
}

#[pymethods]
impl TileMap {
    #[new]
    fn new(block: &Bound<'_, PyAny>, keys: Vec<(i64, i64)>, x0: f64, y0: f64, res: f64, side: f64) -> PyResult<Self> {
        let buf = acquire(block, 3)?;
        let n = match &buf {
            Buf::F64(b) => b.shape()[0],
            Buf::F32(b) => b.shape()[0],
        };
        if keys.len() != n {
            return Err(PyValueError::new_err("tuiles : autant de clés que de tuiles"));
        }
        let mut bounds = [i64::MAX, i64::MIN, i64::MAX, i64::MIN];
        for &(i, j) in &keys {
            bounds = [bounds[0].min(i), bounds[1].max(i), bounds[2].min(j), bounds[3].max(j)];
        }
        let keys = keys.into_iter().enumerate().map(|(n, k)| (k, n)).collect();
        Ok(TileMap { buf, keys, bounds, x0, y0, res, side })
    }

    /// Les segments (K, 7) imprimés dans les tuiles qu'ils recouvrent, l'un après l'autre (`_Tiles.stamp` →
    /// `simulate._stamp_segment`, `top` : rien au-dessus), sans le verrou de Python (gros paquet).
    #[pyo3(signature = (segs, tool, top=0.0))]
    fn stamp(&self, py: Python<'_>, segs: &Bound<'_, PyAny>, tool: &Bound<'_, StampTool>, top: f64) -> PyResult<()> {
        let sv = segments(segs)?;
        let t = tool.get();
        gil::run(py, big(&sv, self.res), || self.stamp_all(&sv, t, top)).map_err(IntErr::to_py)
    }

    /// Plus grande épaisseur de matière que le morceau a → b enlève (`_gain` sur `_Tiles.surfaces`), et une
    /// tuile manque-t-elle ? `inf_if_missing` : (inf, vrai) dès qu'une tuile manque (`_gain_on`).
    #[pyo3(signature = (ax, ay, az, bx, by, bz, r, tool, inf_if_missing=false))]
    #[allow(clippy::too_many_arguments)]
    fn gain(&self, ax: f64, ay: f64, az: f64, bx: f64, by: f64, bz: f64, r: f64, tool: &Bound<'_, StampTool>,
            inf_if_missing: bool) -> PyResult<(f64, bool)> {
        let s = Seg { ax, ay, az, bx, by, bz, r };
        let t = tool.get();
        let (parts, missing) = self.parts(&s).map_err(IntErr::to_py)?;
        if missing && inf_if_missing {
            return Ok((f64::INFINITY, true));
        }
        let mut best = 0.0f64;
        let res = self.res;
        self.with_tiles(|tile| -> Result<(), IntErr> {
            for (n, tx, ty) in parts {
                if let Some(m) = surface_on(&tile(n), &s, t, tx, ty, res, Op::Gain)? {
                    let g = if m > 0.0 { m } else { 0.0 };          // max(0.0, m) de Python : NaN → 0
                    if g > best {
                        best = g;
                    }
                }
            }
            Ok(())
        })
        .map_err(IntErr::to_py)?;
        Ok((best, missing))
    }

    /// La carte suit l'outil : le morceau a → b creusé dans ses tuiles (`np.minimum` des surfaces de `_surface`).
    #[allow(clippy::too_many_arguments)]
    fn apply(&self, ax: f64, ay: f64, az: f64, bx: f64, by: f64, bz: f64, r: f64, tool: &Bound<'_, StampTool>)
        -> PyResult<()> {
        let s = Seg { ax, ay, az, bx, by, bz, r };
        let t = tool.get();
        let (parts, _) = self.parts(&s).map_err(IntErr::to_py)?;
        let res = self.res;
        self.with_tiles(|tile| -> Result<(), IntErr> {
            for (n, tx, ty) in parts {
                surface_on(&tile(n), &s, t, tx, ty, res, Op::Cut)?;
            }
            Ok(())
        })
        .map_err(IntErr::to_py)
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("STAMP_API", STAMP_API)?;
    m.add_class::<StampTool>()?;
    m.add_class::<TileMap>()?;
    m.add_function(wrap_pyfunction!(stamp_segment, m)?)?;
    m.add_function(wrap_pyfunction!(stamp_many, m)?)?;
    Ok(())
}
