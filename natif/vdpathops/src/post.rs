//! Après le calcul d'un parcours : lissage en arcs des mouvements (`cam/arcfit.fit_moves`), temps estimé
//! (`cam/timing`), longueurs et encombrement (`cam/model.Toolpath`), nombres et mouvements d'un programme machine
//! (`cam/post_native`, appelé par les post-processeurs des plugins), avances ajoutées à un parcours
//! (`strategies.Emitter`).
//!
//! Même résultat que le code Python, au bit près : mêmes opérations flottantes dans le même ordre, fonctions de `math`
//! refaites comme CPython. Un mouvement d'un autre type, une valeur qui n'est ni un `float` ni un `int`, un nombre non
//! fini ou hors de portée : None, et le code Python fait tout le travail.

use pyo3::buffer::PyBuffer;
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::types::{PyBool, PyBytes, PyFloat, PyInt, PyList, PyString, PyTuple};
use std::f64::consts::PI;
use std::hint::black_box;

use crate::arcfit;
use crate::fao;

/// Version de ces fonctions (lue par `cam/post_native.py`).
pub const POST_API: i32 = 1;

/// Mouvements lus d'affilée sans laisser la main aux autres fils Python.
const YIELD_MOVES: usize = 16_384;

// --- fonctions de Python ------------------------------------------------------------------------------------------

/// `x ** 2` d'un `float` : la fonction `pow` de la bibliothèque C, qui n'est pas toujours x·x au dernier bit.
#[inline]
fn square(x: f64) -> f64 {
    x.powf(black_box(2.0))
}

/// `x % y` de deux `float`, y > 0.
#[inline]
fn py_mod(x: f64, y: f64) -> f64 {
    let m = x % y;
    if m == 0.0 {
        0.0
    } else if m < 0.0 {
        m + y
    } else {
        m
    }
}

/// `math.dist` de deux points de l'espace.
#[inline]
fn dist3(a: &[f64; 3], b: &[f64; 3]) -> Option<f64> {
    fao::py_norm([a[0] - b[0], a[1] - b[1], a[2] - b[2]])
}

/// Un `float` ou un `int` de Python (ni sous-classe, ni nombre de numpy, dont l'arithmétique n'est pas la même).
#[inline]
pub(crate) fn num(o: &Bound<'_, PyAny>) -> Option<f64> {
    if o.is_exact_instance_of::<PyFloat>() || o.is_exact_instance_of::<PyInt>() {
        o.extract::<f64>().ok()
    } else {
        None
    }
}

/// Pour la sonde de `cam/post_native.py` : x ** 2, x % 2π, la norme de (x, y, z).
#[pyfunction]
fn post_math(x: f64, y: f64, z: f64) -> (f64, f64, Option<f64>) {
    (square(x), py_mod(x, 2.0 * PI), fao::py_norm([x, y, z]))
}

// --- les mouvements -----------------------------------------------------------------------------------------------

#[derive(Clone, Copy, PartialEq)]
pub(crate) enum Kind {
    Rapid,
    Feed,
    Plunge,
    Cw,
    Ccw,
}

/// `Move.fin` : passe de finition ou non, ou avance propre (`model.Rate`).
#[derive(Clone, Copy, PartialEq)]
pub(crate) enum Fin {
    No,
    Yes,
    Rate(f64),
}

#[derive(Clone, Copy)]
pub(crate) struct Mv {
    pub(crate) kind: Kind,
    pub(crate) p: [f64; 3],
    pub(crate) c: [f64; 2],
    fin: Fin,
}

impl Mv {
    pub(crate) fn arc(&self) -> bool {
        matches!(self.kind, Kind::Cw | Kind::Ccw)
    }
}

/// Les classes `Move` et `Rate` de `cam/model.py`.
pub(crate) struct Reader<'a, 'py> {
    pub(crate) cls: &'a Bound<'py, PyAny>,
    pub(crate) rate: &'a Bound<'py, PyAny>,
}

impl<'py> Reader<'_, 'py> {
    /// Le mouvement lu ; None : au code Python.
    fn read(&self, m: &Bound<'py, PyAny>) -> PyResult<Option<Mv>> {
        let py = m.py();
        if !m.get_type().is(self.cls) {
            return Ok(None);
        }
        let kind = m.getattr(intern!(py, "kind"))?;
        let Ok(kind) = kind.downcast::<PyString>() else { return Ok(None) };
        let kind = match kind.to_str()? {
            "rapid" => Kind::Rapid,
            "feed" => Kind::Feed,
            "plunge" => Kind::Plunge,
            "arc_cw" => Kind::Cw,
            "arc_ccw" => Kind::Ccw,
            _ => return Ok(None),
        };
        let mut v = [0.0; 5];
        let names = [intern!(py, "x"), intern!(py, "y"), intern!(py, "z"), intern!(py, "cx"), intern!(py, "cy")];
        for (to, name) in v.iter_mut().zip(names) {
            match num(&m.getattr(name)?) {
                Some(x) if x.abs() < 1e12 => *to = x,
                _ => return Ok(None),
            }
        }
        let fin = m.getattr(intern!(py, "fin"))?;
        let fin = if let Ok(b) = fin.downcast_exact::<PyBool>() {
            if b.is_true() { Fin::Yes } else { Fin::No }
        } else if fin.get_type().is(self.rate) {
            match fin.extract::<f64>() {
                Ok(f) if f.is_finite() && f != 0.0 => Fin::Rate(f),
                _ => return Ok(None),
            }
        } else {
            return Ok(None);
        };
        Ok(Some(Mv { kind, p: [v[0], v[1], v[2]], c: [v[3], v[4]], fin }))
    }

    /// Tous les mouvements d'une liste.
    pub(crate) fn all(&self, moves: &Bound<'py, PyList>) -> PyResult<Option<Vec<Mv>>> {
        let mut out = Vec::with_capacity(moves.len());
        for (k, m) in moves.clone().iter().enumerate() {
            if k % YIELD_MOVES == YIELD_MOVES - 1 {
                crate::gil::breathe(m.py())?;
            }
            let Some(m) = self.read(&m)? else { return Ok(None) };
            out.push(m);
        }
        Ok(Some(out))
    }
}

/// `model.arc_sweep` : (rayon, angle de départ, balayage signé).
fn arc_sweep(p: &[f64; 3], m: &Mv) -> Option<(f64, f64, f64)> {
    let r = fao::py_hypot(p[0] - m.c[0], p[1] - m.c[1])?;
    let a0 = fao::py_atan2(p[1] - m.c[1], p[0] - m.c[0]);
    let mut sweep = fao::py_atan2(m.p[1] - m.c[1], m.p[0] - m.c[0]) - a0;
    if m.kind == Kind::Ccw {
        if sweep <= 1e-12 {
            sweep += 2.0 * PI;
        }
    } else if sweep >= -1e-12 {
        sweep -= 2.0 * PI;
    }
    Some((r, a0, sweep))
}

/// Longueur d'un mouvement parti de `p` (`arc_length`, `math.dist`).
fn length(p: &[f64; 3], m: &Mv) -> Option<f64> {
    if m.arc() {
        let (r, _, sweep) = arc_sweep(p, m)?;
        fao::py_hypot(r * sweep.abs(), m.p[2] - p[2])
    } else {
        dist3(p, &m.p)
    }
}

/// `Toolpath.lengths` : (longueur en avance, longueur en rapide).
#[pyfunction]
fn post_lengths<'py>(moves: &Bound<'py, PyList>, cls: &Bound<'py, PyAny>, rate: &Bound<'py, PyAny>)
    -> PyResult<Option<(f64, f64)>> {
    let Some(ms) = (Reader { cls, rate }).all(moves)? else { return Ok(None) };
    let (mut feed, mut rapid) = (0.0, 0.0);
    for w in ms.windows(2) {
        let Some(d) = length(&w[0].p, &w[1]) else { return Ok(None) };
        if w[1].kind == Kind::Rapid {
            rapid += d;
        } else {
            feed += d;
        }
    }
    Ok(Some((feed, rapid)))
}

/// Encombrement des bouts des mouvements (`cuts` : hors rapides), avec le ventre des arcs (`arcs`) : pour x mini, y
/// mini, z mini, x maxi, y maxi, z maxi, (rang du mouvement qui la donne, ou −1, et la valeur). Vide : aucun point.
#[pyfunction]
fn post_box<'py>(moves: &Bound<'py, PyList>, cls: &Bound<'py, PyAny>, rate: &Bound<'py, PyAny>, arcs: bool, cuts: bool)
    -> PyResult<Option<Vec<(i64, f64)>>> {
    let Some(ms) = (Reader { cls, rate }).all(moves)? else { return Ok(None) };
    let mut out: Vec<(i64, f64)> = Vec::new();
    for (k, m) in ms.iter().enumerate() {
        if cuts && m.kind == Kind::Rapid {
            continue;
        }
        let k = k as i64;
        if out.is_empty() {
            out.extend(m.p.iter().chain(m.p.iter()).map(|v| (k, *v)));
            continue;
        }
        for i in 0..3 {
            let v = m.p[i];
            if v < out[i].1 {
                out[i] = (k, v);
            }
            if v > out[i + 3].1 {
                out[i + 3] = (k, v);
            }
        }
    }
    if arcs {
        for w in ms.windows(2).filter(|w| w[1].arc()) {
            let m = &w[1];
            let Some((r, a0, sweep)) = arc_sweep(&w[0].p, m) else { return Ok(None) };
            if r <= 1e-9 {
                continue;
            }
            for (k, (dx, dy)) in [(1.0, 0.0), (0.0, 1.0), (-1.0, 0.0), (0.0, -1.0)].into_iter().enumerate() {
                let turn = 1.0_f64.copysign(sweep) * (k as f64 * PI / 2.0 - a0);
                if py_mod(turn, 2.0 * PI) < sweep.abs() {
                    for (i, v) in [m.c[0] + r * dx, m.c[1] + r * dy].into_iter().enumerate() {
                        if v < out[i].1 {
                            out[i] = (-1, v);
                        }
                        if v > out[i + 3].1 {
                            out[i + 3] = (-1, v);
                        }
                    }
                }
            }
        }
    }
    Ok(Some(out))
}

/// Encombrement (x mini, y mini, x maxi, y maxi) des pas d'une suite (`rapid_check.Run.steps`) ; None : un cycle parmi
/// eux, ou une valeur à laisser au code Python.
#[pyfunction]
fn post_steps_box(steps: &Bound<'_, PyList>) -> PyResult<Option<(f64, f64, f64, f64)>> {
    let mut b: Option<[f64; 4]> = None;
    for s in steps.iter() {
        let Ok(s) = s.downcast::<PyTuple>() else { return Ok(None) };
        let (x, y) = (s.get_item(1)?, s.get_item(2)?);
        if !(x.is_exact_instance_of::<PyFloat>() && y.is_exact_instance_of::<PyFloat>()) {
            return Ok(None);
        }
        let (x, y) = (x.extract::<f64>()?, y.extract::<f64>()?);
        if !(x.is_finite() && y.is_finite()) {
            return Ok(None);
        }
        let b = b.get_or_insert([x, y, x, y]);
        if x < b[0] {
            b[0] = x;
        }
        if y < b[1] {
            b[1] = y;
        }
        if x > b[2] {
            b[2] = x;
        }
        if y > b[3] {
            b[3] = y;
        }
    }
    Ok(b.map(|b| (b[0], b[1], b[2], b[3])))
}

// --- temps --------------------------------------------------------------------------------------------------------

/// Les vitesses des coupes d'un parcours, demandées une fois au code Python : (finition ou avance propre, plongée ?).
struct Speeds<'a, 'py> {
    ask: &'a Bound<'py, PyAny>,
    known: Vec<(Fin, bool, f64)>,
}

impl Speeds<'_, '_> {
    /// La vitesse du mouvement de rang `k` (`ask(k)`), en mm/min.
    fn of(&mut self, k: usize, prev: &[f64; 3], m: &Mv) -> PyResult<Option<f64>> {
        let plunge = m.kind == Kind::Plunge
            || (m.p[2] < prev[2] - 1e-9 && {
                let Some(d) = fao::py_hypot(m.p[0] - prev[0], m.p[1] - prev[1]) else { return Ok(None) };
                d < 1e-6
            });
        if let Some(s) = self.known.iter().find(|s| s.0 == m.fin && s.1 == plunge) {
            return Ok(Some(s.2));
        }
        let v = self.ask.call1((k,))?.extract::<f64>()?;
        self.known.push((m.fin, plunge, v));
        Ok(Some(v))
    }
}

/// `timing.run_time`.
fn run_time(length: f64, speed: f64, accel: f64) -> f64 {
    if length <= 0.0 || speed <= 0.0 {
        0.0
    } else if accel <= 0.0 {
        length / speed
    } else if length >= speed * speed / accel {
        length / speed + speed / accel
    } else {
        2.0 * (length / accel).sqrt()
    }
}

/// `timing.path_seconds`. `ask(rang)` : la vitesse d'un mouvement de coupe (`timing._speeds`) ; `feeds` : avances
/// programmées d'un programme relu, une par mouvement ; `rapid` en mm/s.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
#[pyo3(signature = (moves, cls, rate, ask, feeds, accel, rapid, cos_lim))]
fn post_seconds<'py>(
    moves: &Bound<'py, PyList>,
    cls: &Bound<'py, PyAny>,
    rate: &Bound<'py, PyAny>,
    ask: &Bound<'py, PyAny>,
    feeds: Option<Vec<f64>>,
    accel: f64,
    rapid: f64,
    cos_lim: f64,
) -> PyResult<Option<f64>> {
    let Some(ms) = (Reader { cls, rate }).all(moves)? else { return Ok(None) };
    if feeds.as_ref().is_some_and(|f| f.len() != ms.len()) {
        return Ok(None);
    }
    let mut speeds = Speeds { ask, known: Vec::new() };
    let (mut total, mut run_len, mut run_speed) = (0.0, 0.0, 0.0_f64);
    let mut dir: Option<[f64; 3]> = None;
    let (mut from, mut to): (Vec<f64>, Vec<f64>) = (Vec::new(), Vec::new());
    for k in 1..ms.len() {
        let (prev, m) = (ms[k - 1].p, &ms[k]);
        let own = feeds.as_ref().map_or(0.0, |f| f[k]);
        let speed = if m.kind != Kind::Rapid && own > 0.0 {
            own / 60.0
        } else if m.kind == Kind::Rapid {
            rapid
        } else {
            let Some(v) = speeds.of(k, &prev, m)? else { return Ok(None) };
            v / 60.0
        };
        to.clear();
        if m.arc() {
            from.clear();
            if fao::arc(prev, m.p, m.c, m.kind == Kind::Ccw, 0.05, &mut from, &mut to).is_none() {
                return Ok(None);
            }
        } else {
            to.extend_from_slice(&m.p);
        }
        let mut a = prev;
        for b in to.chunks_exact(3) {
            let (dx, dy, dz) = (b[0] - a[0], b[1] - a[1], b[2] - a[2]);
            a = [b[0], b[1], b[2]];
            let l = (square(dx) + square(dy) + square(dz)).sqrt();
            if !l.is_finite() {
                return Ok(None);
            }
            if l < 1e-9 {
                continue;
            }
            let u = [dx / l, dy / l, dz / l];
            let same = dir.is_some_and(|r| {
                (speed - run_speed).abs() < 1e-9 && u[0] * r[0] + u[1] * r[1] + u[2] * r[2] >= cos_lim
            });
            if same {
                run_len += l;
            } else {
                total += run_time(run_len, run_speed, accel);
                (run_len, run_speed) = (l, speed);
            }
            dir = Some(u);
        }
    }
    Ok(Some(total + run_time(run_len, run_speed, accel)))
}

/// `timing.cumulative` d'un parcours commencé au temps `t` : le temps au bout de chaque mouvement (`rapid` : mm/min).
#[pyfunction]
#[pyo3(signature = (moves, cls, rate, ask, feeds, rapid, t))]
fn post_cumul<'py>(
    moves: &Bound<'py, PyList>,
    cls: &Bound<'py, PyAny>,
    rate: &Bound<'py, PyAny>,
    ask: &Bound<'py, PyAny>,
    feeds: Option<Vec<f64>>,
    rapid: f64,
    t: f64,
) -> PyResult<Option<Vec<f64>>> {
    let Some(ms) = (Reader { cls, rate }).all(moves)? else { return Ok(None) };
    if feeds.as_ref().is_some_and(|f| f.len() != ms.len()) {
        return Ok(None);
    }
    let mut speeds = Speeds { ask, known: Vec::new() };
    let mut t = t;
    let mut out = Vec::with_capacity(ms.len());
    for (k, m) in ms.iter().enumerate() {
        if k > 0 {
            let prev = ms[k - 1].p;
            let Some(l) = length(&prev, m) else { return Ok(None) };
            let own = feeds.as_ref().map_or(0.0, |f| f[k]);
            let v = if m.kind == Kind::Rapid {
                rapid
            } else if own > 0.0 {
                own
            } else {
                let Some(v) = speeds.of(k, &prev, m)? else { return Ok(None) };
                v
            };
            let v = v / 60.0;
            t += l / (if 1e-6 > v { 1e-6 } else { v });
        }
        out.push(t);
    }
    Ok(Some(out))
}

// --- lissage en arcs ----------------------------------------------------------------------------------------------

/// Les réglages du lissage et la liste en cours de `arcfit.fit_moves`.
struct Fitter<'a, 'py> {
    cls: &'a Bound<'py, PyAny>,
    moves: &'a Bound<'py, PyList>,
    ms: &'a [Mv],
    params: arcfit::Params,
    out: Vec<Bound<'py, PyAny>>,
}

impl Fitter<'_, '_> {
    /// `arcfit._flush` : la suite d'avances [from, to[, partie du bout du mouvement d'avant.
    fn flush(&mut self, from: usize, to: usize) -> PyResult<()> {
        let py = self.moves.py();
        if to - from < self.params.min_segments {
            for k in from..to {
                self.out.push(self.moves.get_item(k)?);
            }
            return Ok(());
        }
        let p: Vec<f64> = self.ms[from - 1..to].iter().flat_map(|m| [m.p[0], m.p[1]]).collect();
        let head = self.moves.get_item(from)?;
        for (j, fit) in arcfit::fit_points(&p, &self.params) {
            match fit {
                None => self.out.push(self.moves.get_item(from + j - 1)?),
                Some((cx, cy, cw)) => {
                    let kind = if cw { intern!(py, "arc_cw") } else { intern!(py, "arc_ccw") };
                    let (z, fin) = (head.getattr(intern!(py, "z"))?, head.getattr(intern!(py, "fin"))?);
                    self.out.push(self.cls.call1((kind, p[2 * j], p[2 * j + 1], z, cx, cy, fin))?);
                }
            }
        }
        Ok(())
    }
}

/// `arcfit.fit_moves` : les suites d'avances à Z constant ajustées en arcs, le reste inchangé (les mêmes objets).
#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn post_fit<'py>(
    py: Python<'py>,
    moves: &Bound<'py, PyList>,
    cls: &Bound<'py, PyAny>,
    rate: &Bound<'py, PyAny>,
    tol: f64,
    min_segments: usize,
    max_radius: f64,
    max_sweep: f64,
) -> PyResult<Option<Bound<'py, PyList>>> {
    let Some(params) = arcfit::params(tol, min_segments, max_radius, max_sweep) else { return Ok(None) };
    let Some(ms) = (Reader { cls, rate }).all(moves)? else { return Ok(None) };
    let mut f = Fitter { cls, moves, ms: &ms, params, out: Vec::with_capacity(ms.len()) };
    let mut run: Option<usize> = None; // le premier mouvement de la suite en cours
    for k in 0..ms.len() {
        if k > 0 && ms[k].kind == Kind::Feed && (ms[k].p[2] - ms[k - 1].p[2]).abs() < 1e-9 {
            if let Some(a) = run.filter(|a| ms[*a].fin != ms[k].fin) {
                f.flush(a, k)?;
                run = None;
            }
            run.get_or_insert(k);
        } else {
            if let Some(a) = run.take() {
                f.flush(a, k)?;
            }
            f.out.push(moves.get_item(k)?);
        }
    }
    if let Some(a) = run {
        f.flush(a, ms.len())?;
    }
    Ok(Some(PyList::new(py, f.out)?))
}

// --- nombres d'un programme ---------------------------------------------------------------------------------------

/// v · 10^n arrondi à l'entier, au plus près de la valeur exacte de v, au pair à égalité : (entier, égalité proche ?).
/// « Égalité proche » : l'écriture décimale la plus courte de v pourrait finir juste au milieu. None : hors de portée.
fn scaled(v: f64, n: u32) -> Option<(u64, bool)> {
    if !(v.abs() < 1e12) || n > 6 {
        return None;
    }
    let bits = v.to_bits();
    let e = ((bits >> 52) & 0x7ff) as u32;
    let frac = bits & ((1 << 52) - 1);
    let (m, s) = if e == 0 { (frac, 1074) } else { (frac | 1 << 52, 1075 - e) }; // |v| < 2^52 : s > 0
    if s >= 120 {
        return Some((0, false)); // v · 10^6 < 2^-40
    }
    let ten = 10u128.pow(n);
    let x = u128::from(m) * ten; // < 2^73
    let (q, rest, half) = ((x >> s) as u64, x & ((1 << s) - 1), 1u128 << (s - 1));
    let up = rest > half || rest == half && q & 1 == 1;
    Some((q + u64::from(up), rest.abs_diff(half) <= ten))
}

/// `q` (nombre de 10^-n) écrit avec ses `n` décimales, les zéros de la fin retirés ; `dot` : le point reste.
fn put(neg: bool, q: u64, n: u32, dot: bool) -> String {
    if q == 0 {
        return if dot { "0.".into() } else { "0".into() };
    }
    let ten = 10u64.pow(n);
    let mut s = String::with_capacity(12);
    if neg {
        s.push('-');
    }
    s.push_str(&(q / ten).to_string());
    let (mut f, mut n) = (q % ten, n as usize);
    if f == 0 {
        if dot {
            s.push('.');
        }
        return s;
    }
    while f % 10 == 0 {
        f /= 10;
        n -= 1;
    }
    s.push('.');
    let d = f.to_string();
    s.extend(std::iter::repeat_n('0', n - d.len()));
    s.push_str(&d);
    s
}

/// `f'{v:.{n}f}'` sans les zéros de la fin, le point gardé ; « 0. » pour zéro (`nombre` des plugins de fraiseuses).
fn iso_number(v: f64, n: u32) -> Option<String> {
    let (q, _) = scaled(v, n)?;
    Some(put(v < 0.0, q, n, true))
}

/// `post_nb` d'une valeur déjà multipliée.
fn nb(v: f64, n: u32) -> Option<String> {
    if !(v.abs() < 1e8) || n > 5 {
        return None;
    }
    let (mut q, near) = scaled(v, n)?;
    if near {
        // l'écriture la plus courte (la même que celle de Python sous 15 chiffres) finit-elle au milieu ?
        let s = format!("{}", v.abs());
        if let Some((i, f)) = s.split_once('.') {
            if f.len() == n as usize + 1 && f.ends_with('5') {
                let down: u64 = format!("{i}{}", &f[..n as usize]).parse().ok()?;
                q = down + (down & 1);
            }
        }
    }
    Some(put(v < 0.0, q, n, false))
}

/// x · m arrondi à `n` décimales sur son écriture décimale la plus courte, au pair à égalité, écrit sans zéros ni point
/// inutiles (`format_nb` des plugins Datron) ; None : au code Python.
#[pyfunction]
fn post_nb(x: &Bound<'_, PyAny>, m: f64, n: u32) -> Option<String> {
    nb(num(x)? * m, n)
}

/// Pour les essais : `iso_number`.
#[pyfunction]
fn post_number(v: f64, n: u32) -> Option<String> {
    iso_number(v, n)
}

// --- mouvements d'un programme G-code -----------------------------------------------------------------------------

const G: usize = 0;
const F: usize = 4;

/// L'écrivain des plugins de fraiseuses (`gcode.Ecrivain`) : les mots en vigueur (G, X, Y, Z, avance) et la position.
struct Iso {
    p: [f64; 3],
    held: Vec<Option<String>>,
    modal: [bool; 5],
    words: [String; 5],
    dec: u32,
    arcs: bool,
    eps: f64,
    chord: f64,
    short: f64,
    out: Vec<String>,
}

/// `gcode._balayage` : (angle de départ, angle balayé signé) ; départ et arrivée confondus : un tour.
fn turn(p: &[f64; 3], m: &Mv, eps: f64) -> Option<(f64, f64)> {
    let a0 = fao::py_atan2(p[1] - m.c[1], p[0] - m.c[0]);
    let mut t = py_mod(fao::py_atan2(m.p[1] - m.c[1], m.p[0] - m.c[0]) - a0, 2.0 * PI);
    if m.kind == Kind::Cw {
        t -= 2.0 * PI;
    }
    if fao::py_hypot(m.p[0] - p[0], m.p[1] - p[1])? <= eps {
        t = if m.kind == Kind::Cw { -2.0 * PI } else { 2.0 * PI };
    }
    Some((a0, t))
}

/// `gcode.segments` : l'arc en petits segments, le dernier au bout exact.
fn segments(p: &[f64; 3], m: &Mv, chord: f64, eps: f64, out: &mut Vec<[f64; 3]>) -> Option<()> {
    out.clear();
    let r = fao::py_hypot(p[0] - m.c[0], p[1] - m.c[1])?;
    let (a0, t) = turn(p, m, eps)?;
    let angle = if r > eps {
        let v = 1.0 - (if r < chord { r } else { chord }) / r;
        2.0 * (if v > -1.0 { v } else { -1.0 }).acos()
    } else {
        PI
    };
    let n = (t.abs() / (if 0.01 > angle { 0.01 } else { angle })).ceil();
    let n = if n > 2.0 { n } else { 2.0 };
    if !(n < 1e6) {
        return None;
    }
    for k in 1..n as u32 {
        let k = f64::from(k);
        let a = a0 + t * k / n;
        out.push([m.c[0] + r * a.cos(), m.c[1] + r * a.sin(), p[2] + (m.p[2] - p[2]) * k / n]);
    }
    out.push(m.p);
    Some(())
}

/// `gcode._avance` : l'avance d'un mouvement de coupe ; `feeds` : (plongée, coupe, finition).
fn feed_of(p: &[f64; 3], m: &Mv, feeds: (f64, f64, f64), eps: f64) -> Option<f64> {
    let straight = fao::py_hypot(m.p[0] - p[0], m.p[1] - p[1])? < eps && m.p[2] < p[2] - eps;
    Some(if m.kind == Kind::Plunge || straight {
        feeds.0
    } else {
        match m.fin {
            Fin::Rate(f) => f,
            Fin::Yes => feeds.2,
            Fin::No => feeds.1,
        }
    })
}

impl Iso {
    /// Le mot, ou None s'il est déjà en vigueur.
    fn modal(&mut self, k: usize, value: String) -> Option<String> {
        if self.modal[k] && self.held[k].as_ref() == Some(&value) {
            return None;
        }
        let word = match k {
            G => value.clone(),
            F => format!("{}{value}", self.words[4]),
            _ => format!("{}{value}", ['X', 'Y', 'Z'][k - 1]),
        };
        self.held[k] = Some(value);
        Some(word)
    }

    fn go(&mut self, word: usize, to: [Option<f64>; 3], feed: Option<f64>, centre: Option<[f64; 2]>) -> Option<()> {
        let mut line: Vec<String> = Vec::with_capacity(7);
        let from = self.p;
        for (k, v) in to.iter().enumerate() {
            if let Some(v) = v {
                let s = iso_number(*v, self.dec)?;
                line.extend(self.modal(k + 1, s));
                self.p[k] = *v;
            }
        }
        if line.is_empty() && centre.is_none() {
            return Some(());
        }
        if let Some(c) = centre {
            line.push(format!("I{}", iso_number(c[0] - from[0], self.dec)?));
            line.push(format!("J{}", iso_number(c[1] - from[1], self.dec)?));
        }
        if let Some(f) = feed {
            let f = iso_number(f, 1)?;
            line.extend(self.modal(F, f));
        }
        if let Some(g) = self.modal(G, self.words[word].clone()) {
            line.insert(0, g);
        }
        self.out.push(line.join(" "));
        Some(())
    }

    fn rapid(&mut self, p: [f64; 3]) -> Option<()> {
        if p[2] > self.p[2] + self.eps {
            self.go(0, [None, None, Some(p[2])], None, None)?;
        }
        self.go(0, [Some(p[0]), Some(p[1]), None], None, None)?;
        if p[2] < self.p[2] - self.eps {
            self.go(0, [None, None, Some(p[2])], None, None)?;
        }
        Some(())
    }

    fn line(&mut self, p: [f64; 3], feed: f64) -> Option<()> {
        self.go(1, [Some(p[0]), Some(p[1]), Some(p[2])], Some(feed), None)
    }

    fn end(&mut self, word: usize, x: f64, y: f64, c: [f64; 2], feed: f64) -> Option<()> {
        self.held[1] = None; // un arc dit toujours son arrivée
        self.held[2] = None;
        self.go(word, [Some(x), Some(y), None], Some(feed), Some(c))
    }

    fn arc(&mut self, m: &Mv, feed: f64) -> Option<()> {
        let p = self.p;
        let r = fao::py_hypot(p[0] - m.c[0], p[1] - m.c[1])?;
        let short = fao::py_hypot(m.p[0] - p[0], m.p[1] - p[1])? < self.short;
        let whole = turn(&p, m, self.eps)?.1.abs() > PI;
        // plus court que `short` : arrondie, l'arrivée peut tomber derrière le départ (un tour entier)
        if r <= self.eps || short && !whole {
            return self.line(m.p, feed);
        }
        if !self.arcs || (m.p[2] - p[2]).abs() > self.eps {
            let mut pts = Vec::new();
            segments(&p, m, self.chord, self.eps, &mut pts)?;
            return pts.into_iter().try_for_each(|q| self.line(q, feed));
        }
        let word = if m.kind == Kind::Cw { 2 } else { 3 };
        if short {
            // un tour entier, ou presque : deux demi-tours
            self.end(word, 2.0 * m.c[0] - p[0], 2.0 * m.c[1] - p[1], m.c, feed)?;
        }
        self.end(word, m.p[0], m.p[1], m.c, feed)
    }
}

/// Les mouvements d'un parcours en G-code, ajoutés à `lines` (la boucle de `gcode.ecrire`). `held` : les mots
/// en vigueur (G, X, Y, Z, avance), `modal` : ceux que la machine garde, `words` : rapide, droite, arc horaire, arc
/// anti-horaire, adresse de l'avance ; `feeds` : (plongée, coupe, finition) ; `short` : un arc plus court s'écrit en
/// ligne droite. Rend (position, mots en vigueur) ; None : rien d'ajouté, au code Python.
#[pyfunction]
#[allow(clippy::too_many_arguments, clippy::type_complexity)]
fn post_iso<'py>(
    py: Python<'py>,
    moves: &Bound<'py, PyList>,
    cls: &Bound<'py, PyAny>,
    rate: &Bound<'py, PyAny>,
    lines: &Bound<'py, PyList>,
    pos: (f64, f64, f64),
    held: Vec<Option<String>>,
    modal: [bool; 5],
    words: [String; 5],
    dec: u32,
    arcs: bool,
    feeds: (f64, f64, f64),
    eps: f64,
    chord: f64,
    short: f64,
) -> PyResult<Option<((f64, f64, f64), Vec<Option<String>>)>> {
    let p = [pos.0, pos.1, pos.2];
    if held.len() != 5 || !p.iter().all(|v| v.is_finite()) || dec == 0 {
        return Ok(None);
    }
    let Some(ms) = (Reader { cls, rate }).all(moves)? else { return Ok(None) };
    let w = Iso { p, held, modal, words, dec, arcs, eps, chord, short, out: Vec::with_capacity(ms.len()) };
    let done = py.allow_threads(move || {
        let mut w = w;
        for m in &ms {
            if m.kind == Kind::Rapid {
                w.rapid(m.p)?;
                continue;
            }
            let feed = feed_of(&w.p, m, feeds, w.eps)?;
            if m.arc() {
                w.arc(m, feed)?;
            } else {
                w.line(m.p, feed)?;
            }
        }
        Some(w)
    });
    let Some(w) = done else { return Ok(None) };
    for s in &w.out {
        lines.append(s)?;
    }
    Ok(Some(((w.p[0], w.p[1], w.p[2]), w.held)))
}

/// Contrôle des mouvements d'un parcours avant de l'écrire (la boucle de `gcode.controler`) : (x mini, x maxi, y mini,
/// y maxi, z mini, z maxi), arcs suivis ; None : une avance hors de ]0,05 ; `feed_max`] ou une cote qui n'est pas un
/// nombre — le code Python le redira avec ses mots.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn post_iso_check<'py>(
    moves: &Bound<'py, PyList>,
    cls: &Bound<'py, PyAny>,
    rate: &Bound<'py, PyAny>,
    z: f64,
    feeds: (f64, f64, f64),
    feed_max: f64,
    eps: f64,
    chord: f64,
) -> PyResult<Option<Vec<f64>>> {
    let Some(ms) = (Reader { cls, rate }).all(moves)? else { return Ok(None) };
    let Some(first) = ms.first() else { return Ok(None) };
    let mut p = [first.p[0], first.p[1], z];
    let mut b: Option<Vec<f64>> = None;
    let mut pts = Vec::new();
    for m in &ms {
        if m.kind != Kind::Rapid {
            match feed_of(&p, m, feeds, eps) {
                Some(f) if 0.05 < f && f <= feed_max => {}
                _ => return Ok(None),
            }
        }
        if m.arc() {
            if segments(&p, m, chord, eps, &mut pts).is_none() {
                return Ok(None);
            }
        } else {
            pts.clear();
            pts.push(m.p);
        }
        for q in &pts {
            let b = b.get_or_insert_with(|| q.iter().flat_map(|v| [*v, *v]).collect());
            for k in 0..3 {
                if q[k] < b[2 * k] {
                    b[2 * k] = q[k];
                }
                if q[k] > b[2 * k + 1] {
                    b[2 * k + 1] = q[k];
                }
            }
        }
        p = m.p;
    }
    Ok(b)
}

// --- avances d'un parcours en calcul ------------------------------------------------------------------------------

/// `Emitter.feed(p[0], p[1], z)` pour chaque point de `pts[start:]` : les avances ajoutées à `moves`. Rend la nouvelle
/// position ; None : rien d'ajouté, au code Python.
#[pyfunction]
fn post_feeds<'py>(
    cls: &Bound<'py, PyAny>,
    moves: &Bound<'py, PyList>,
    pos: &Bound<'py, PyAny>,
    pts: &Bound<'py, PyList>,
    start: usize,
    z: &Bound<'py, PyAny>,
    fin: bool,
) -> PyResult<Option<Bound<'py, PyAny>>> {
    let py = moves.py();
    let Ok(at) = pos.downcast_exact::<PyTuple>() else { return Ok(None) };
    let Some(zv) = num(z) else { return Ok(None) };
    if at.len() != 3 {
        return Ok(None);
    }
    let mut from = [0.0; 3];
    for (k, v) in from.iter_mut().enumerate() {
        let Some(x) = num(&at.get_item(k)?) else { return Ok(None) };
        *v = x;
    }
    let mut new = Vec::with_capacity(pts.len());
    for p in pts.iter().skip(start) {
        let Ok(p) = p.downcast_exact::<PyTuple>() else { return Ok(None) };
        if p.len() < 2 {
            return Ok(None);
        }
        let (x, y) = (p.get_item(0)?, p.get_item(1)?);
        let (Some(xv), Some(yv)) = (num(&x), num(&y)) else { return Ok(None) };
        let to = [xv, yv, zv];
        let Some(d) = dist3(&from, &to) else { return Ok(None) };
        if d < 1e-9 {
            continue;
        }
        new.push((x, y));
        from = to;
    }
    let kind = intern!(py, "feed");
    let mut last = None;
    for (x, y) in new {
        let m = if fin { cls.call1((kind, &x, &y, z, 0.0, 0.0, true))? } else { cls.call1((kind, &x, &y, z))? };
        moves.append(m)?;
        last = Some((x, y));
    }
    Ok(Some(match last {
        Some((x, y)) => PyTuple::new(py, [&x, &y, z])?.into_any(),
        None => pos.clone(),
    }))
}

/// Les points (x, y…) d'une liste de tuples : leurs nombres, et leurs objets Python ; None : au code Python.
type Points<'py> = (Vec<[f64; 2]>, Vec<(Bound<'py, PyAny>, Bound<'py, PyAny>)>);

fn points<'py>(pts: &Bound<'py, PyList>) -> PyResult<Option<Points<'py>>> {
    let (mut v, mut own) = (Vec::with_capacity(pts.len()), Vec::with_capacity(pts.len()));
    for p in pts.iter() {
        let Ok(p) = p.downcast_exact::<PyTuple>() else { return Ok(None) };
        if p.len() < 2 {
            return Ok(None);
        }
        let (x, y) = (p.get_item(0)?, p.get_item(1)?);
        let (Some(xv), Some(yv)) = (num(&x), num(&y)) else { return Ok(None) };
        v.push([xv, yv]);
        own.push((x, y));
    }
    Ok(Some((v, own)))
}

/// `strategies._cum` : l'abscisse de chaque point d'une polyligne. None : au code Python.
#[pyfunction]
fn post_cum(pts: &Bound<'_, PyList>) -> PyResult<Option<Vec<f64>>> {
    let mut out = Vec::with_capacity(pts.len());
    let mut s = 0.0;
    let mut from: Option<[f64; 2]> = None;
    for p in pts.iter() {
        let Ok(p) = p.downcast_exact::<PyTuple>() else { return Ok(None) };
        if p.len() < 2 {
            return Ok(None);
        }
        let (Some(x), Some(y)) = (num(&p.get_item(0)?), num(&p.get_item(1)?)) else { return Ok(None) };
        if let Some(a) = from {
            let Some(d) = fao::py_norm([a[0] - x, a[1] - y]) else { return Ok(None) };
            s += d;
        }
        out.push(s);
        from = Some([x, y]);
    }
    Ok(if out.is_empty() { None } else { Some(out) })
}

/// `strategies._ramp_lap` d'un anneau à fond plat, sans pontet, après la descente à `z_from` : la pente (`turns` tours
/// entiers et `rest` mm), le reste du tour à la cote, et avec `clean` le retour à la cote sur la partie en pente.
/// Rend la nouvelle position ; None : rien d'ajouté, au code Python.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn post_ramp<'py>(
    cls: &Bound<'py, PyAny>,
    moves: &Bound<'py, PyList>,
    pos: &Bound<'py, PyAny>,
    spts: &Bound<'py, PyList>,
    sabs: Vec<f64>,
    z_from: f64,
    z: &Bound<'py, PyAny>,
    run: f64,
    turns: usize,
    rest: f64,
    clean: bool,
    fin: bool,
) -> PyResult<Option<Bound<'py, PyAny>>> {
    let py = moves.py();
    let Ok(at) = pos.downcast_exact::<PyTuple>() else { return Ok(None) };
    let Some(zv) = num(z) else { return Ok(None) };
    if at.len() != 3 || spts.len() != sabs.len() || sabs.len() < 2 || !(run > 0.0 && run.is_finite()) {
        return Ok(None);
    }
    let mut from = [0.0; 3];
    for (k, v) in from.iter_mut().enumerate() {
        let Some(x) = num(&at.get_item(k)?) else { return Ok(None) };
        *v = x;
    }
    let Some((mut v, mut own)) = points(spts)? else { return Ok(None) };
    let whole = sabs[sabs.len() - 1];
    // (rang du point, cote ; None : celle du fond, l'objet d'origine)
    let mut new: Vec<(usize, Option<f64>)> = Vec::with_capacity((turns + 2) * v.len() + 2);
    let mut feed = |v: &[[f64; 2]], k: usize, h: Option<f64>| -> Option<()> {
        let to = [v[k][0], v[k][1], h.unwrap_or(zv)];
        if dist3(&from, &to)? >= 1e-9 {
            new.push((k, h));
            from = to;
        }
        Some(())
    };
    let depth = |gone: f64| {
        let t = gone / run;
        let h = z_from + (zv - z_from) * if t < 1.0 { t } else { 1.0 };
        if zv > h { None } else { Some(h) }
    };
    let n = v.len();
    for turn in 0..turns {
        for k in 1..n {
            if feed(&v, k, depth(turn as f64 * whole + sabs[k])).is_none() {
                return Ok(None);
            }
        }
    }
    // la suite passe par le bout de la pente : un point ajouté (rang n) s'il tombe au milieu d'un côté (`_split_at`)
    let mut order: Vec<(usize, f64)> = Vec::with_capacity(n + 1);
    let mut end = 0;
    if rest > 1e-9 {
        order.push((0, 0.0));
        let mut cut = if rest < whole { Some(rest) } else { None };
        for k in 1..n {
            if let Some(c) = cut.filter(|c| *c < sabs[k] - 1e-9) {
                if c > order[order.len() - 1].1 + 1e-9 {
                    let Some(j) = (1..n).find(|j| sabs[*j] >= c - 1e-12) else { return Ok(None) };
                    let (a, b, l) = (v[j - 1], v[j], sabs[j] - sabs[j - 1]);
                    let t = if l <= 0.0 { 0.0 } else { (c - sabs[j - 1]) / l };
                    let p = [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
                    v.push(p);
                    own.push((p[0].into_pyobject(py)?.into_any(), p[1].into_pyobject(py)?.into_any()));
                    order.push((n, c));
                }
                cut = None;
            }
            order.push((k, sabs[k]));
        }
        let Some(k) = order.iter().position(|(_, s)| *s >= rest - 1e-9) else { return Ok(None) };
        end = k;
        for (i, s) in &order[1..=k] {
            if feed(&v, *i, depth(turns as f64 * whole + s)).is_none() {
                return Ok(None);
            }
        }
        for (i, _) in &order[k + 1..] {
            if feed(&v, *i, None).is_none() {
                return Ok(None);
            }
        }
    }
    if clean && turns > 0 {
        for k in 1..n {
            if feed(&v, k, None).is_none() {
                return Ok(None);
            }
        }
    } else if clean && end > 0 {
        for (i, _) in &order[1..=end] {
            if feed(&v, *i, None).is_none() {
                return Ok(None);
            }
        }
    }
    let kind = intern!(py, "feed");
    let mut last = None;
    for (k, h) in new {
        let (x, y) = &own[k];
        let h = match h {
            Some(h) => h.into_pyobject(py)?.into_any(),
            None => z.clone(),
        };
        let m = if fin { cls.call1((kind, x, y, &h, 0.0, 0.0, true))? } else { cls.call1((kind, x, y, &h))? };
        moves.append(m)?;
        last = Some((k, h));
    }
    Ok(Some(match last {
        Some((k, h)) => PyTuple::new(py, [&own[k].0, &own[k].1, &h])?.into_any(),
        None => pos.clone(),
    }))
}

/// `strategies._start_nearest` : le rang du sommet le plus proche de (hx, hy), le premier à égalité, sans le dernier point
/// (le retour au départ). None : au code Python.
#[pyfunction]
fn post_start(pts: &Bound<'_, PyList>, hx: &Bound<'_, PyAny>, hy: &Bound<'_, PyAny>) -> PyResult<Option<usize>> {
    let (Some(hx), Some(hy)) = (num(hx), num(hy)) else { return Ok(None) };
    let n = pts.len().saturating_sub(1);
    let mut v: Vec<[f64; 2]> = Vec::with_capacity(n);
    let mut low = f64::INFINITY;
    for p in pts.iter().take(n) {
        let Ok(p) = p.downcast_exact::<PyTuple>() else { return Ok(None) };
        if p.len() < 2 {
            return Ok(None);
        }
        let (Some(x), Some(y)) = (num(&p.get_item(0)?), num(&p.get_item(1)?)) else { return Ok(None) };
        let d = [x - hx, y - hy];
        let d2 = d[0] * d[0] + d[1] * d[1];
        if !d2.is_finite() || (d2 < 1e-280 && d2 > 0.0) {
            return Ok(None);
        }
        low = low.min(d2);
        v.push(d);
    }
    let mut best: Option<(f64, usize)> = None;           // `math.dist` pour les seuls sommets qui peuvent l'être
    for (i, d) in v.iter().enumerate() {
        if d[0] * d[0] + d[1] * d[1] > low * (1.0 + 1e-12) {
            continue;
        }
        let Some(r) = fao::py_hypot(d[0], d[1]) else { return Ok(None) };
        if best.is_none_or(|b| r < b.0) {
            best = Some((r, i));
        }
    }
    Ok(best.map(|b| b.1))
}

/// `strategies.begin_at` : l'anneau fermé `pts`, qui part du point le plus près de (mx, my), ajouté s'il tombe au
/// milieu d'un côté. None : au code Python.
#[pyfunction]
fn post_ring<'py>(pts: &Bound<'py, PyList>, mx: &Bound<'py, PyAny>, my: &Bound<'py, PyAny>)
    -> PyResult<Option<Bound<'py, PyList>>> {
    let py = pts.py();
    let (Some(mx), Some(my)) = (num(mx), num(my)) else { return Ok(None) };
    let mut v: Vec<[f64; 2]> = Vec::with_capacity(pts.len());
    let mut items = Vec::with_capacity(pts.len());
    for p in pts.iter() {
        let Ok(p) = p.downcast_exact::<PyTuple>() else { return Ok(None) };
        if p.len() < 2 {
            return Ok(None);
        }
        let (Some(x), Some(y)) = (num(&p.get_item(0)?), num(&p.get_item(1)?)) else { return Ok(None) };
        if !(x.is_finite() && y.is_finite()) {
            return Ok(None);
        }
        v.push([x, y]);
        items.push(if p.len() == 2 { p.clone() } else { p.get_slice(0, 2) });
    }
    if v.len() < 2 {
        return Ok(None);
    }
    let mut best: Option<(f64, usize, [f64; 2])> = None;
    for (i, w) in v.windows(2).enumerate() {
        let (a, b) = (w[0], w[1]);
        let (ux, uy) = (b[0] - a[0], b[1] - a[1]);
        let uu = ux * ux + uy * uy;
        let t = if uu < 1e-18 {
            0.0
        } else {
            let t = ((mx - a[0]) * ux + (my - a[1]) * uy) / uu;
            let t = if t < 1.0 { t } else { 1.0 };
            if t > 0.0 { t } else { 0.0 }
        };
        let q = [a[0] + t * ux, a[1] + t * uy];
        let Some(d) = fao::py_hypot(q[0] - mx, q[1] - my) else { return Ok(None) };
        if best.is_none_or(|b| d < b.0 - 1e-12) {
            best = Some((d, i, q));
        }
    }
    let Some((_, i, q)) = best else { return Ok(None) };
    let n = v.len() - 1;
    let start = PyTuple::new(py, q)?;
    let mut out = vec![start.clone()];
    let mut last = q;
    for k in (i + 1..n).chain(0..i + 1) {
        let Some(d) = fao::py_hypot(v[k][0] - last[0], v[k][1] - last[1]) else { return Ok(None) };
        if d > 1e-9 {
            out.push(items[k].clone());
            last = v[k];
        }
    }
    let Some(d) = fao::py_hypot(last[0] - q[0], last[1] - q[1]) else { return Ok(None) };
    if out.len() > 1 && d <= 1e-9 {
        out.pop();
    }
    out.push(start);
    Ok(Some(PyList::new(py, out)?))
}

// --- mouvements d'un programme SimPL ------------------------------------------------------------------------------

/// Un point d'un parcours Datron (`DatronPcr.points`) : (nature, x, y, z, cx, cy).
fn point(p: &Bound<'_, PyAny>) -> Option<(i64, [f64; 5])> {
    let p = p.downcast_exact::<PyTuple>().ok()?;
    if p.len() != 6 {
        return None;
    }
    let t = p.get_item(0).ok()?;
    if !t.is_exact_instance_of::<PyInt>() {
        return None;
    }
    let mut v = [0.0; 5];
    for (k, to) in v.iter_mut().enumerate() {
        *to = num(&p.get_item(k + 1).ok()?)?;
    }
    Some((t.extract().ok()?, v))
}

/// `datron._tiny_arc` : un arc plus court que deux pas `step` du format ? None : à si peu d'un tour entier
/// (`_whole_turn`), au code Python (deux demi-tours).
fn tiny_arc(x0: f64, y0: f64, x: f64, y: f64, c: [f64; 2], cw: bool, step: f64) -> Option<bool> {
    if fao::py_hypot(x - x0, y - y0)? >= 2.0 * step {
        return Some(false);
    }
    let (a0, a1) = (fao::py_atan2(y0 - c[1], x0 - c[0]), fao::py_atan2(y - c[1], x - c[0]));
    let sweep = py_mod(if cw { a0 - a1 } else { a1 - a0 }, 2.0 * PI);
    (sweep >= 1e-12 && sweep <= PI).then_some(true)
}

/// Les droites et les arcs à plat qui se suivent dès `points[start]`, comme `EcrivainV7.write_pcr` les écrit. `state` :
/// (X, Y et Z écrits en dernier, avance en cours, position) ; `fins` : rangs des passes de finition, None si le
/// parcours n'a qu'une avance ; `arcs` : arcs écrits par leur centre ; `step` : le pas du format (`tiny_arc`).
/// Rend (rang d'après, points écrits, z, état).
#[pyfunction]
#[allow(clippy::too_many_arguments, clippy::type_complexity)]
#[pyo3(signature = (points, start, lines, state, u, n, fins, arcs, step))]
fn post_simpl_v7(
    points: &Bound<'_, PyList>,
    start: usize,
    lines: &Bound<'_, PyList>,
    state: (String, String, String, String, f64, f64),
    u: f64,
    n: u32,
    fins: Option<&Bound<'_, PyAny>>,
    arcs: bool,
    step: f64,
) -> PyResult<(usize, usize, Option<f64>, (String, String, String, String, f64, f64))> {
    let (mut x_old, mut y_old, mut z_old, mut feed, mut px, mut py) = state;
    let (mut k, mut wrote, mut z_now) = (start, 0, None);
    while k < points.len() {
        let Some((mut t, [x, y, z, cx, cy])) = point(&points.get_item(k)?) else { break };
        if t == 2 || t == 3 {
            if k == 0 {
                break; // (un arc en premier point : aucun départ)
            }
            match tiny_arc(px, py, x, y, [cx, cy], t == 2, step) {
                Some(tiny) => t = if tiny { 1 } else { t },
                None => break,
            }
        }
        let (Some(sx), Some(sy), Some(sz)) = (nb(x * u, n), nb(y * u, n), nb(z * u, n)) else { break };
        let (sx, sy, sz) = (format!(" X={sx}"), format!(" Y={sy}"), format!(" Z={sz}"));
        let (nx, ny, nz) = (sx != x_old, sy != y_old, sz != z_old);
        let line = match t {
            1 if !(nx || ny || nz) => {
                (px, py) = (x, y); // le départ exact du suivant
                k += 1;
                continue;
            }
            1 => {
                let mut s = String::from("Line");
                for (new, w) in [(nx, &sx), (ny, &sy), (nz, &sz)] {
                    if new {
                        s.push_str(w);
                    }
                }
                s
            }
            2 | 3 if arcs && (nx || ny) && !nz => {
                let (Some(i), Some(j)) = (nb((cx - px) * u, n), nb((cy - py) * u, n)) else { break };
                format!("Arc {}{sx}{sy} dX={i} dY={j}", if t == 2 { "CW" } else { "CCW" })
            }
            _ => break,
        };
        let word = if !nz {
            match fins {
                Some(f) if !f.contains(k)? => " Roughing",
                _ => " Finishing",
            }
        } else if nx || ny {
            " Ramp"
        } else {
            " Plunge"
        };
        if feed != word {
            lines.append(format!("Feed{word}"))?;
            feed = word.into();
        }
        lines.append(line)?;
        (x_old, y_old, z_old, px, py, z_now) = (sx, sy, sz, x, y, Some(z));
        k += 1;
        wrote += 1;
    }
    Ok((k, wrote, z_now, (x_old, y_old, z_old, feed, px, py)))
}

/// Les mêmes suites, comme `datron._Writer.write_pcr` les écrit. `state` : (x, y, z, avance en cours). Rend (rang
/// d'après, état).
#[pyfunction]
#[allow(clippy::too_many_arguments, clippy::type_complexity)]
#[pyo3(signature = (points, start, lines, state, u, n, fins, eps, step))]
fn post_simpl(
    points: &Bound<'_, PyList>,
    start: usize,
    lines: &Bound<'_, PyList>,
    state: (f64, f64, f64, String),
    u: f64,
    n: u32,
    fins: Option<&Bound<'_, PyAny>>,
    eps: f64,
    step: f64,
) -> PyResult<(usize, (f64, f64, f64, String))> {
    let (mut px, mut py, mut pz, mut feed) = state;
    let mut k = start;
    let (Some(mut x_old), Some(mut y_old)) = (nb(px * u, n), nb(py * u, n)) else {
        return Ok((k, (px, py, pz, feed)));
    };
    while k < points.len() {
        let Some((mut t, [x, y, z, cx, cy])) = point(&points.get_item(k)?) else { break };
        if t == 2 || t == 3 {
            match tiny_arc(px, py, x, y, [cx, cy], t == 2, step) {
                Some(tiny) => t = if tiny { 1 } else { t },
                None => break,
            }
        }
        let (Some(sx), Some(sy)) = (nb(x * u, n), nb(y * u, n)) else { break };
        let (moved, level) = (sx != x_old || sy != y_old, (z - pz).abs() <= eps);
        let flat = match fins {
            Some(f) if !f.contains(k)? => "Roughing",
            _ => "Finishing",
        };
        let cut = match t {
            1 if moved && level => Some((flat, format!("Line X={sx} Y={sy}"))),
            1 if level => None,
            1 => {
                let Some(sz) = nb(z * u, n) else { break };
                Some(if moved {
                    ("Ramp", format!("Line X={sx} Y={sy} Z={sz}"))
                } else {
                    ("Plunge", format!("Line Z={sz}"))
                })
            }
            2 | 3 if moved && level && fao::py_hypot(cx - px, cy - py).is_some_and(|r| r > 1e-9) => {
                let (Some(i), Some(j)) = (nb((cx - px) * u, n), nb((cy - py) * u, n)) else { break };
                Some((flat, format!("Arc {} X={sx} Y={sy} dX={i} dY={j}", if t == 2 { "CW" } else { "CCW" })))
            }
            _ => break,
        };
        if let Some((word, line)) = cut {
            if feed != word {
                lines.append(format!("Feed {word}"))?;
                feed = word.into();
            }
            lines.append(line)?;
        }
        (px, py, pz, x_old, y_old) = (x, y, z, sx, sy);
        k += 1;
    }
    Ok((k, (px, py, pz, feed)))
}

/// Les points Datron (nature, x, y, z, cx, cy, en mètres) d'une suite de mouvements (`datron.pcrs_from_toolpaths`, arcs
/// gardés). None : au code Python, un mouvement à avance propre compris.
#[pyfunction]
#[allow(clippy::type_complexity)]
fn post_points<'py>(moves: &Bound<'py, PyList>, cls: &Bound<'py, PyAny>, rate: &Bound<'py, PyAny>)
    -> PyResult<Option<Vec<(u8, f64, f64, f64, f64, f64)>>> {
    let Some(ms) = (Reader { cls, rate }).all(moves)? else { return Ok(None) };
    if ms.iter().any(|m| matches!(m.fin, Fin::Rate(_))) {
        return Ok(None);
    }
    Ok(Some(ms.iter().map(|m| {
        let (t, c) = match m.kind {
            Kind::Rapid => (0, [0.0, 0.0]),
            Kind::Cw => (2, m.c),
            Kind::Ccw => (3, m.c),
            _ => (1, [0.0, 0.0]),
        };
        (t, m.p[0] / 1000.0, m.p[1] / 1000.0, m.p[2] / 1000.0, c[0] / 1000.0, c[1] / 1000.0)
    }).collect()))
}

/// `datron.path_info` d'un parcours sans cycle : (z mini, x mini, y mini, x maxi, y maxi) en mm, arcs suivis.
#[pyfunction]
fn post_points_box(points: &Bound<'_, PyList>) -> PyResult<Option<(f64, f64, f64, f64, f64)>> {
    let mut b: Option<[f64; 5]> = None;
    let mut prev: Option<(f64, f64)> = None;
    for p in points.iter() {
        let Some((t, v)) = point(&p) else { return Ok(None) };
        let [x, y, z, cx, cy] = v.map(|c| c * 1000.0);
        if ![x, y, z, cx, cy].iter().all(|c| c.abs() < 1e12) {
            return Ok(None);
        }
        let b = b.get_or_insert([z, x, y, x, y]);
        if z < b[0] {
            b[0] = z;
        }
        let mut grow = |x: f64, y: f64| {
            if x < b[1] {
                b[1] = x;
            }
            if y < b[2] {
                b[2] = y;
            }
            if x > b[3] {
                b[3] = x;
            }
            if y > b[4] {
                b[4] = y;
            }
        };
        grow(x, y);
        if let (2 | 3, Some((x0, y0))) = (t, prev) {
            // `datron._arc_box`
            let Some(r) = fao::py_hypot(x0 - cx, y0 - cy) else { return Ok(None) };
            let (a0, a1) = (fao::py_atan2(y0 - cy, x0 - cx), fao::py_atan2(y - cy, x - cx));
            let mut sweep = py_mod(if t == 2 { a0 - a1 } else { a1 - a0 }, 2.0 * PI);
            if sweep < 1e-12 {
                sweep = 2.0 * PI;
            }
            for k in 0..4 {
                let a = f64::from(k) * PI / 2.0;
                if py_mod(if t == 2 { a0 - a } else { a - a0 }, 2.0 * PI) <= sweep + 1e-12 {
                    grow(cx + r * a.cos(), cy + r * a.sin());
                }
            }
        }
        prev = Some((x, y));
    }
    Ok(b.map(|b| (b[0], b[1], b[2], b[3], b[4])))
}

// --- simulation ---------------------------------------------------------------------------------------------------

/// Les coupes qui se suivent dès `moves[start]` (`limit` au plus), parties de `prev` : (rang d'après, segments sous le
/// haut du brut `top`, arcs suivis à `tol`, six float64 chacun). None : au code Python.
#[pyfunction]
#[allow(clippy::too_many_arguments, clippy::type_complexity)]
fn post_cut_rows<'py>(
    moves: &Bound<'py, PyList>,
    cls: &Bound<'py, PyAny>,
    rate: &Bound<'py, PyAny>,
    start: usize,
    limit: usize,
    prev: (f64, f64, f64),
    top: f64,
    tol: f64,
) -> PyResult<Option<(usize, Bound<'py, PyBytes>)>> {
    let py = moves.py();
    let reader = Reader { cls, rate };
    let mut p = [prev.0, prev.1, prev.2];
    let (mut from, mut to): (Vec<f64>, Vec<f64>) = (Vec::new(), Vec::new());
    let mut raw: Vec<u8> = Vec::new();
    let mut k = start;
    while k < moves.len() && k - start < limit {
        let Some(m) = reader.read(&moves.get_item(k)?)? else { break };
        if m.kind == Kind::Rapid {
            break;
        }
        from.clear();
        to.clear();
        if m.arc() {
            if fao::arc(p, m.p, m.c, m.kind == Kind::Ccw, tol, &mut from, &mut to).is_none() {
                break;
            }
        } else {
            from.extend_from_slice(&p);
            to.extend_from_slice(&m.p);
        }
        for (a, b) in from.chunks_exact(3).zip(to.chunks_exact(3)) {
            if !(a[2] >= top && b[2] >= top) {
                raw.extend(a.iter().chain(b).flat_map(|v| v.to_ne_bytes()));
            }
        }
        p = m.p;
        k += 1;
    }
    Ok(if k == start { None } else { Some((k, PyBytes::new(py, &raw))) })
}

// --- carte de hauteurs d'un maillage ------------------------------------------------------------------------------

/// Nœuds parcourus d'affilée par `post_heightmap` avant de laisser la main.
const MAP_NODES: usize = 4_000_000;

/// `advanced.heightmap_from_triangles` : les triangles `tris` (n, 9 à la suite) dès le rang `start`, dans la carte `h`
/// (ny, nx). Rend le rang d'après ; None : au code Python, sur une carte neuve.
#[pyfunction]
fn post_heightmap(
    py: Python<'_>,
    h: PyBuffer<f64>,
    tris: PyBuffer<f64>,
    start: usize,
    x0: f64,
    y0: f64,
    res: f64,
) -> PyResult<Option<usize>> {
    let shape = h.shape().to_vec();
    if shape.len() != 2 || shape[0] == 0 || shape[1] == 0 || !(res > 0.0 && x0.is_finite() && y0.is_finite()) {
        return Ok(None);
    }
    let (Some(cells), Some(tris)) = (h.as_mut_slice(py), tris.as_slice(py)) else { return Ok(None) };
    let (ny, nx) = (shape[0], shape[1]);
    let (mut k, mut work) = (start, 0);
    for t in tris.chunks_exact(9).skip(start) {
        let mut v = [0.0; 9];
        for (to, c) in v.iter_mut().zip(t) {
            *to = c.get();
        }
        if !v.iter().all(|c| c.abs() < 1e12) {
            return Ok(None);
        }
        k += 1;
        let (xs, ys, zs) = ([v[0], v[3], v[6]], [v[1], v[4], v[7]], [v[2], v[5], v[8]]);
        let span = |c: &[f64; 3], c0: f64, n: usize| {
            let (lo, hi) = (c[0].min(c[1]).min(c[2]), c[0].max(c[1]).max(c[2]));
            (((lo - c0) / res).floor().max(0.0), ((hi - c0) / res).ceil().min((n - 1) as f64))
        };
        let ((i0, i1), (j0, j1)) = (span(&xs, x0, nx), span(&ys, y0, ny));
        let den = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2]);
        if !(i1 >= i0 && j1 >= j0) || den.abs() < 1e-12 {
            continue;
        }
        let (i0, i1, j0, j1) = (i0 as usize, i1 as usize, j0 as usize, j1 as usize);
        let (a1, b1, a2, b2) = (ys[1] - ys[2], xs[2] - xs[1], ys[2] - ys[0], xs[0] - xs[2]);
        for j in j0..=j1 {
            let dy = (y0 + j as f64 * res) - ys[2];
            for (i, cell) in cells[j * nx + i0..=j * nx + i1].iter().enumerate() {
                let dx = (x0 + (i0 + i) as f64 * res) - xs[2];
                let l1 = (a1 * dx + b1 * dy) / den;
                let l2 = (a2 * dx + b2 * dy) / den;
                let l3 = 1.0 - l1 - l2;
                if l1 >= -1e-9 && l2 >= -1e-9 && l3 >= -1e-9 {
                    let (z, old) = (l1 * zs[0] + l2 * zs[1] + l3 * zs[2], cell.get());
                    if z > old {
                        cell.set(z);
                    } else if z == old && z.to_bits() != old.to_bits() {
                        return Ok(None); // 0 et −0 : lequel garde numpy dépend de sa boucle
                    }
                }
            }
        }
        work += (i1 - i0 + 1) * (j1 - j0 + 1);
        if work > MAP_NODES {
            break;
        }
    }
    Ok(Some(k))
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("POST_API", POST_API)?;
    m.add_function(wrap_pyfunction!(post_simpl_v7, m)?)?;
    m.add_function(wrap_pyfunction!(post_simpl, m)?)?;
    m.add_function(wrap_pyfunction!(post_points, m)?)?;
    m.add_function(wrap_pyfunction!(post_points_box, m)?)?;
    m.add_function(wrap_pyfunction!(post_cut_rows, m)?)?;
    m.add_function(wrap_pyfunction!(post_heightmap, m)?)?;
    m.add_function(wrap_pyfunction!(post_math, m)?)?;
    m.add_function(wrap_pyfunction!(post_lengths, m)?)?;
    m.add_function(wrap_pyfunction!(post_box, m)?)?;
    m.add_function(wrap_pyfunction!(post_steps_box, m)?)?;
    m.add_function(wrap_pyfunction!(post_seconds, m)?)?;
    m.add_function(wrap_pyfunction!(post_cumul, m)?)?;
    m.add_function(wrap_pyfunction!(post_fit, m)?)?;
    m.add_function(wrap_pyfunction!(post_nb, m)?)?;
    m.add_function(wrap_pyfunction!(post_number, m)?)?;
    m.add_function(wrap_pyfunction!(post_iso, m)?)?;
    m.add_function(wrap_pyfunction!(post_iso_check, m)?)?;
    m.add_function(wrap_pyfunction!(post_feeds, m)?)?;
    m.add_function(wrap_pyfunction!(post_cum, m)?)?;
    m.add_function(wrap_pyfunction!(post_ramp, m)?)?;
    m.add_function(wrap_pyfunction!(post_ring, m)?)?;
    m.add_function(wrap_pyfunction!(post_start, m)?)?;
    Ok(())
}
