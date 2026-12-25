//! Les parcours à l'écran : tracés de la fenêtre de dessin (`ui/canvas._bands_of`, avec `Toolpath.polylines` et
//! `cam/travel.split`) et tampon de la vue 3D (`ui/view3d.path_batch`).
//!
//! Mêmes valeurs que le code Python au bit près : mêmes opérations flottantes dans le même ordre. Un mouvement ou une
//! valeur hors de l'ordinaire (`post::Reader`) : None, et le code Python fait tout le travail.

use pyo3::prelude::*;
use pyo3::types::{PyByteArray, PyBytes, PyList};

use crate::fao;
use crate::gil;
use crate::post::{Kind, Mv, Reader};

/// Version de ces fonctions (lue par `core/vif_native.py`).
pub const VIF_API: i32 = 1;

/// `travel.EPS`
const EPS: f64 = 1e-6;
/// À partir de ce nombre de mouvements, le verrou de Python est rendu pendant le calcul.
const GIL_MOVES: usize = 20_000;

/// x, y, z et le rang du mouvement (vue 3D ; coupé au prorata, comme les autres)
type Pt = [f64; 4];

/// Nature d'un tracé (`travel.split`)
#[derive(Clone, Copy, PartialEq)]
enum What {
    Rapid,
    Feed,
    Air,
    Danger,
}

/// Des tracés bout à bout : leurs points, et (nature, début, fin) de chacun.
#[derive(Default)]
struct Runs {
    pts: Vec<Pt>,
    runs: Vec<(What, usize, usize)>,
}

impl Runs {
    /// Les points `seq` à la suite du dernier tracé, commencé depuis `from`, s'il est de même nature (le premier, déjà
    /// là, est sauté) ; sinon un nouveau tracé.
    fn add(&mut self, from: usize, what: What, seq: &[Pt]) {
        let joins = self.runs.len() > from && self.runs[self.runs.len() - 1].0 == what;
        if joins {
            self.pts.extend_from_slice(&seq[1..]);
            let end = self.pts.len();
            if let Some(r) = self.runs.last_mut() {
                r.2 = end;
            }
        } else {
            let at = self.pts.len();
            self.pts.extend_from_slice(seq);
            self.runs.push((what, at, self.pts.len()));
        }
    }
}

/// `Toolpath.polylines(tol)`, le rang de chaque mouvement (depuis `first`) avec ses points.
fn polylines(ms: &[Mv], tol: f64, first: usize) -> Option<Runs> {
    let mut out = Runs { pts: Vec::with_capacity(ms.len() + ms.len() / 4), runs: Vec::new() };
    let (mut a, mut b) = (Vec::new(), Vec::new());
    for (k, w) in ms.windows(2).enumerate() {
        let (prev, m) = (&w[0], &w[1]);
        let g = (first + k + 1) as f64;
        let what = if m.kind == Kind::Rapid { What::Rapid } else { What::Feed };
        if out.runs.last().map(|r| r.0) != Some(what) {
            out.runs.push((what, out.pts.len(), 0));
            out.pts.push([prev.p[0], prev.p[1], prev.p[2], g - 1.0]);
        }
        if m.arc() {
            a.clear();
            b.clear();
            fao::arc(prev.p, m.p, m.c, m.kind == Kind::Ccw, tol, &mut a, &mut b)?;
            out.pts.extend(b.chunks_exact(3).map(|p| [p[0], p[1], p[2], g]));
        } else {
            out.pts.push([m.p[0], m.p[1], m.p[2], g]);
        }
        let end = out.pts.len();
        if let Some(r) = out.runs.last_mut() {
            r.2 = end;
        }
    }
    Some(out)
}

/// `travel.cut_runs` : une avance coupée au haut du brut `top`, ajoutée à `out`.
fn cut_runs(pts: &[Pt], top: f64, out: &mut Runs) {
    let (hi, lo) = (top + EPS, top - EPS);
    let from = out.runs.len();
    if !pts.iter().any(|p| p[2] > hi) {
        out.add(from, What::Feed, pts);
        return;
    }
    let mut last = 0;
    for k in 1..pts.len() {
        let (a, b) = (pts[k - 1], pts[k]);
        let (za, zb) = (a[2], b[2]);
        if !(za > hi || zb > hi) {
            continue;
        }
        if k - 1 > last {
            out.add(from, What::Feed, &pts[last..k]);
        }
        if za.min(zb) >= lo {
            out.add(from, What::Air, &[a, b]);
        } else {
            let t = (top - za) / (zb - za);
            let c = [0, 1, 2, 3].map(|i| a[i] + (b[i] - a[i]) * t);
            let (one, two) = if za > zb { (What::Air, What::Feed) } else { (What::Feed, What::Air) };
            out.add(from, one, &[a, c]);
            out.add(from, two, &[c, b]);
        }
        last = k;
    }
    if last < pts.len() - 1 {
        out.add(from, What::Feed, &pts[last..]);
    }
}

/// `round(x, 6)` de Python : le décimal le plus proche (le pair, à égalité), relu.
fn round6(x: f64) -> f64 {
    format!("{x:.6}").parse().unwrap_or(x)
}

/// Le haut du brut d'un parcours (`travel.Top`) : `top` (None : inconnu), et `travel.alert_floor`.
struct Ground {
    top: Option<f64>,
    floor: f64,
    lows: Vec<f64>,
}

impl Ground {
    /// `travel.rapid_runs`, ajouté à `out`.
    fn rapid_runs(&self, pts: &[Pt], out: &mut Runs) {
        let lim = self.floor - EPS;
        let from = out.runs.len();
        if pts.iter().all(|p| p[2] >= lim) {
            out.add(from, What::Rapid, pts);
            return;
        }
        for w in pts.windows(2) {
            let (a, b) = (&w[0], &w[1]);
            let bad = a[2].min(b[2]) < lim
                && ((a[0] - b[0]).abs() > 1e-6 || (a[1] - b[1]).abs() > 1e-6)
                && !((a[2] - b[2]).abs() <= EPS && !self.lows.is_empty() && self.lows.contains(&round6(a[2])));
            out.add(from, if bad { What::Danger } else { What::Rapid }, w);
        }
    }
}

// --- fenêtre de dessin --------------------------------------------------------------------------------------------

/// Un `QPainterPath` tel que Qt l'écrit dans un flux : éléments de `moveTo` et `lineTo` appelés un à un.
#[derive(Default)]
struct Trace {
    el: Vec<(bool, f64, f64)>,                           // (début de ligne ?, x, y)
    start: usize,
}

/// `==` de Qt entre deux valeurs d'un point (`QPointF`).
fn alike(a: f64, b: f64) -> bool {
    if a == 0.0 || b == 0.0 {
        (a - b).abs() <= 1e-12
    } else {
        (a - b).abs() * 1e12 <= a.abs().min(b.abs())
    }
}

impl Trace {
    fn move_to(&mut self, p: &Pt) {
        if self.el.last().is_some_and(|l| l.0) {
            self.el.pop();
        }
        self.start = self.el.len();
        self.el.push((true, p[0], p[1]));
    }

    fn line_to(&mut self, p: &Pt) {
        if let Some(l) = self.el.last() {
            if !(alike(p[0], l.1) && alike(p[1], l.2)) {
                self.el.push((false, p[0], p[1]));
            }
        }
    }

    fn line(&mut self, pts: &[Pt]) {
        self.move_to(&pts[0]);
        pts[1..].iter().for_each(|p| self.line_to(p));
    }

    /// Flux de Qt : nombre d'éléments, (nature, x, y) de chacun, début du dernier contour, remplissage (`OddEvenFill`).
    fn bytes(&self) -> Vec<u8> {
        let mut b = Vec::with_capacity(12 + 20 * self.el.len());
        b.extend((self.el.len() as i32).to_be_bytes());
        for (start, x, y) in &self.el {
            b.extend(i32::from(!start).to_be_bytes());
            b.extend(x.to_be_bytes());
            b.extend(y.to_be_bytes());
        }
        b.extend((self.start as i32).to_be_bytes());
        b.extend(0_i32.to_be_bytes());
        b
    }
}

/// `_bands_of` : les tracés des `n` tranches, des rapides, des avances hors matière, des rapides dans la matière.
fn bands(ms: &[Mv], tol: f64, n: usize, ground: &Ground) -> Option<Vec<Trace>> {
    let lines = polylines(ms, tol, 0)?;
    // `travel.split` : un tracé tout au-dessus du brut reste de l'usinage
    let top = ground.top.filter(|top| {
        let lim = top - EPS;
        lines.runs.iter().any(|r| r.0 == What::Feed && lines.pts[r.1 + 1..r.2].iter().any(|p| p[2] < lim))
    });
    let mut cut = Runs { pts: Vec::with_capacity(lines.pts.len()), runs: Vec::with_capacity(lines.runs.len()) };
    for (what, i, j) in &lines.runs {
        let pts = &lines.pts[*i..*j];
        match (what, top) {
            (What::Rapid, _) => ground.rapid_runs(pts, &mut cut),
            (_, Some(top)) => cut_runs(pts, top, &mut cut),
            _ => {
                let from = cut.runs.len();
                cut.add(from, What::Feed, pts);
            }
        }
    }
    drop(lines);
    let mut deep = f64::INFINITY;
    for (_, i, j) in cut.runs.iter().filter(|r| r.0 != What::Rapid) {
        for p in &cut.pts[*i..*j] {
            if p[2] < deep {
                deep = p[2];
            }
        }
    }
    let span = if deep < -1e-9 { -deep } else { 0.0 };
    let mut out: Vec<Trace> = (0..n + 3).map(|_| Trace::default()).collect();
    for (what, i, j) in &cut.runs {
        let pts = &cut.pts[*i..*j];
        match what {
            What::Rapid => out[n].line(pts),
            What::Air => out[n + 1].line(pts),
            What::Danger => out[n + 2].line(pts),
            What::Feed => {
                let mut cur = usize::MAX;
                for w in pts.windows(2) {
                    let z = w[1][2];
                    let b = if span != 0.0 && z < 0.0 { ((-z / span * n as f64) as usize).min(n - 1) } else { 0 };
                    if b != cur {
                        out[b].move_to(&w[0]);
                        cur = b;
                    }
                    out[b].line_to(&w[1]);
                }
            }
        }
    }
    Some(out)
}

/// `ui/canvas._bands_of` d'un parcours, haut du brut compris : `n` tranches d'avances, rapides, avances hors matière,
/// rapides dans la matière — chacun un `QPainterPath` en octets pour `QDataStream`, ou None s'il est vide.
#[pyfunction]
#[pyo3(signature = (moves, cls, rate, tol, n, top, floor, lows))]
#[allow(clippy::too_many_arguments, clippy::type_complexity)]
fn vif_bands<'py>(py: Python<'py>, moves: &Bound<'py, PyList>, cls: &Bound<'py, PyAny>, rate: &Bound<'py, PyAny>,
                  tol: f64, n: usize, top: Option<f64>, floor: f64, lows: Vec<f64>)
                  -> PyResult<Option<Vec<Option<Bound<'py, PyBytes>>>>> {
    if !(tol > 0.0 && tol.is_finite() && floor.is_finite() && top.is_none_or(f64::is_finite) && (1..=64).contains(&n)) {
        return Ok(None);
    }
    let Some(ms) = (Reader { cls, rate }).all(moves)? else { return Ok(None) };
    let ground = Ground { top, floor, lows };
    let got = gil::run(py, ms.len() >= GIL_MOVES, || {
        bands(&ms, tol, n, &ground).map(|t| t.iter().map(|t| (!t.el.is_empty()).then(|| t.bytes())).collect::<Vec<_>>())
    });
    Ok(got.map(|v| v.into_iter().map(|b| b.map(|b| PyBytes::new(py, &b))).collect()))
}

// --- vue 3D -------------------------------------------------------------------------------------------------------

type Rgb = [f64; 3];

/// Ce que `path_batch` rend de tous les parcours.
#[derive(Default)]
struct Batch {
    row: Vec<f32>,
    /// (début, nombre, rang du parcours, rapide sans alerte ?) de chaque morceau
    meta: Vec<(usize, usize, usize, bool)>,
    /// (début, fin) des déplacements, à la suite
    away: Vec<i64>,
    alerts: Vec<usize>,
}

struct Style {
    exag: f64,
    dz: f64,
    rapids: bool,
    /// dégradé de la surface au fond : (fond, couleur en haut, couleur au fond)
    depth: Option<(f64, Rgb, Rgb)>,
    rapid: Rgb,
    alert: Rgb,
}

impl Batch {
    fn path(&mut self, ti: usize, lines: &Runs, ground: &Ground, feed: Rgb, st: &Style) {
        let mut cut = Runs::default();
        for (what, i, j) in &lines.runs {
            let rapid = *what == What::Rapid;
            if rapid && !st.rapids {
                continue;
            }
            cut.pts.clear();
            cut.runs.clear();
            let pts = &lines.pts[*i..*j];
            match (rapid, ground.top) {
                (true, _) => ground.rapid_runs(pts, &mut cut),
                (false, Some(top)) => cut_runs(pts, top, &mut cut),
                _ => cut.add(0, What::Feed, pts),
            }
            let first = self.row.len() / 9;
            let mut warn = false;
            for (state, i, j) in &cut.runs {
                match state {
                    What::Rapid | What::Air => self.away.extend([(first + i) as i64, (first + j) as i64]),
                    What::Danger => warn = true,
                    What::Feed => {}
                }
                for p in &cut.pts[*i..*j] {
                    let z = (if p[2] < 0.0 { p[2] * st.exag } else { p[2] }) + st.dz;
                    let col = match (state, rapid, &st.depth) {
                        (What::Danger, _, _) => st.alert,
                        (_, true, _) => st.rapid,
                        (_, _, Some((deep, up, down))) => {
                            let t = (p[2] / deep).clamp(0.0, 1.0);
                            [0, 1, 2].map(|k| (1.0 - t) * up[k] + t * down[k])
                        }
                        _ => feed,
                    };
                    self.row.extend([p[0] as f32, p[1] as f32, z as f32, 0.0, p[3] as f32, 1.0,
                                     col[0] as f32, col[1] as f32, col[2] as f32]);
                }
            }
            if warn {
                self.alerts.push(ti);
            }
            self.meta.push((first, cut.pts.len(), ti, rapid && !warn));
        }
    }
}

/// `ui/view3d.path_batch`, sans la couleur ni la longueur des déplacements (`away`, faites par numpy) : `paths` :
/// (mouvements, haut du brut ou None, cote d'alerte, cotes permises, couleur) de chaque parcours. Rend (tableau n × 9
/// en float32, morceaux, déplacements, parcours à alerte).
#[pyfunction]
#[pyo3(signature = (paths, cls, rate, tol, exag, dz, rapids, depth, rapid, alert))]
#[allow(clippy::too_many_arguments, clippy::type_complexity)]
fn vif_batch<'py>(py: Python<'py>, paths: Vec<(Bound<'py, PyList>, Option<f64>, f64, Vec<f64>, Rgb)>,
                  cls: &Bound<'py, PyAny>, rate: &Bound<'py, PyAny>, tol: f64, exag: f64, dz: f64, rapids: bool,
                  depth: Option<(Rgb, Rgb)>, rapid: Rgb, alert: Rgb)
                  -> PyResult<Option<(Bound<'py, PyByteArray>, Vec<(usize, usize, usize, bool)>,
                                      Bound<'py, PyBytes>, Vec<usize>)>> {
    if !(tol > 0.0 && tol.is_finite() && exag.is_finite() && dz.is_finite()) {
        return Ok(None);
    }
    let mut all = Vec::with_capacity(paths.len());
    for (moves, top, floor, lows, feed) in paths {
        if !(floor.is_finite() && top.is_none_or(f64::is_finite)) {
            return Ok(None);
        }
        let Some(ms) = (Reader { cls, rate }).all(&moves)? else { return Ok(None) };
        all.push((ms, Ground { top, floor, lows }, feed));
    }
    let total: usize = all.iter().map(|a| a.0.len()).sum();
    let got = gil::run(py, total >= GIL_MOVES, move || {
        let cuts = |ms: &[Mv]| ms.iter().filter(|m| m.kind != Kind::Rapid).fold(f64::INFINITY, |a, m| a.min(m.p[2]));
        let deep = all.iter().map(|a| cuts(&a.0)).fold(f64::INFINITY, f64::min);
        let deep = if deep < -1e-9 { deep } else { -1.0 };
        let st = Style { exag, dz, rapids, depth: depth.map(|(up, down)| (deep, up, down)), rapid, alert };
        let mut b = Batch { row: Vec::with_capacity(total * 10), ..Batch::default() };
        let mut first = 0;
        for (ti, (ms, mut ground, feed)) in all.into_iter().enumerate() {
            // `travel.descends` : un tracé tout au-dessus du brut, rien à en dire
            ground.top = ground.top.filter(|top| cuts(&ms) < top - EPS);
            let lines = polylines(&ms, tol, first)?;
            first += ms.len();
            drop(ms);
            b.path(ti, &lines, &ground, feed, &st);
        }
        Some(b)
    });
    let Some(b) = got else { return Ok(None) };
    let row = PyByteArray::new_with(py, b.row.len() * 4, |to| {
        for (to, v) in to.chunks_exact_mut(4).zip(&b.row) {
            to.copy_from_slice(&v.to_ne_bytes());
        }
        Ok(())
    })?;
    let away: Vec<u8> = b.away.iter().flat_map(|v| v.to_ne_bytes()).collect();
    Ok(Some((row, b.meta, PyBytes::new(py, &away), b.alerts)))
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("VIF_API", VIF_API)?;
    m.add_function(wrap_pyfunction!(vif_bands, m)?)?;
    m.add_function(wrap_pyfunction!(vif_batch, m)?)?;
    Ok(())
}
