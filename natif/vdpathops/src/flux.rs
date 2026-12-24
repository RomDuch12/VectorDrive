//! Fichiers de tracés (`io/pdf.py`, `postscript.py`, `svg.py`, `hpgl.py`) : écrire les nombres et les opérateurs d'un
//! tracé, découper un flux en opérateurs, en faire des segments et des contours.
//!
//! Même résultat que le Python, à l'octet et au bit près : mêmes opérations flottantes dans le même ordre ; nombres
//! écrits comme `f'{v:.4f}'` (arrondi exact, au pair à égalité), calculés ici en entiers ; `math.hypot` de Python
//! appelé quand sa valeur compte ou quand un seuil n'est pas net ; `sin`, `acos`, `pow` de la bibliothèque C, comme Python
//! (sondés par `io/flux_native.py`). Tout ce qui sort de l'ordinaire (nombre démesuré ou non fini, segment d'une autre
//! classe, écriture inattendue) rend None, ou s'arrête avant : l'appelant refait ou poursuit en Python, avec ses
//! messages.

use crate::gil;
use pyo3::exceptions::PyTypeError;
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyFloat, PyList, PyString, PyTuple, PyType};
use std::collections::HashMap;
use std::hint::black_box;

/// Version de ce module, lue par `io/flux_native.py`.
pub const FLUX_API: i32 = 1;
/// Flux PDF : à partir de cette taille (octets), le verrou de Python est rendu pendant la découpe.
const GIL_MIN: usize = 1 << 17;
/// Coordonnées lues ou écrites : au-delà, en Python.
const BIG: f64 = 1e60;
/// `core/geom.EPS`
const EPS: f64 = 1e-9;
/// Tableaux emboîtés d'un flux PDF : au-delà, en Python.
const DEEP: usize = 32;

type P = (f64, f64);
type M = (f64, f64, f64, f64, f64, f64);

fn apply(m: &M, p: P) -> P {
    (m.0 * p.0 + m.2 * p.1 + m.4, m.1 * p.0 + m.3 * p.1 + m.5)
}

fn sane(m: &M) -> bool {
    [m.0, m.1, m.2, m.3, m.4, m.5].iter().all(|v| v.abs() < BIG)
}

fn lerp(p: P, q: P, t: f64) -> P {
    (p.0 + (q.0 - p.0) * t, p.1 + (q.1 - p.1) * t)
}

/// `x ** 2` de Python (`pow` de la bibliothèque C).
fn sq(x: f64) -> f64 {
    x.powf(black_box(2.0))
}

// --- écrire les nombres ----------------------------------------------------------------------------------------------

fn put_int(out: &mut Vec<u8>, mut v: u64) {
    let (mut buf, mut i) = ([0u8; 20], 20);
    loop {
        i -= 1;
        buf[i] = b'0' + (v % 10) as u8;
        v /= 10;
        if v == 0 {
            break;
        }
    }
    out.extend_from_slice(&buf[i..]);
}

/// `f'{v:.4f}'` sans zéros ni point à la fin, « 0 » pour « -0 ». v = m·2^-s est multiplié par 10 000 sans perte, puis
/// arrondi au plus proche, au pair à égalité.
fn put_num(out: &mut Vec<u8>, v: f64) -> Option<()> {
    if !(v.abs() < 1e14) {
        return None;
    }
    let bits = v.to_bits();
    let e = ((bits >> 52) & 0x7ff) as u32;
    let frac = bits & ((1 << 52) - 1);
    let (m, s) = if e == 0 { (frac, 1074) } else { (frac | 1 << 52, 1075 - e) };       // |v| < 2^47 : s > 0
    let q = if s >= 100 {
        0                                                                             // m·10000 < 2^67
    } else {
        let n = m as u128 * 10000;
        let (q, rest, half) = ((n >> s) as u64, n & ((1 << s) - 1), 1u128 << (s - 1));
        q + u64::from(rest > half || rest == half && q & 1 == 1)
    };
    if q == 0 {
        out.push(b'0');
        return Some(());
    }
    if v < 0.0 {
        out.push(b'-');
    }
    put_int(out, q / 10000);
    let (mut f, mut n) = (q % 10000, 4);
    if f != 0 {
        while f % 10 == 0 {
            f /= 10;
            n -= 1;
        }
        out.push(b'.');
        let mut digits = [b'0'; 4];
        for d in digits[..n].iter_mut().rev() {
            *d = b'0' + (f % 10) as u8;
            f /= 10;
        }
        out.extend_from_slice(&digits[..n]);
    }
    Some(())
}

fn text(v: Vec<u8>) -> Option<String> {
    String::from_utf8(v).ok()
}

// --- lire les nombres ------------------------------------------------------------------------------------------------

/// Fin de `[+-]?(\d+\.?\d*|\.\d+)` en `i`, puis de l'exposant `([eE][+-]?\d+)?` s'il est permis ; None : pas un nombre.
fn number_end(b: &[u8], i: usize, exponent: bool) -> Option<usize> {
    let digits = |mut j: usize| {
        while b.get(j).is_some_and(u8::is_ascii_digit) {
            j += 1;
        }
        j
    };
    let a = if matches!(b.get(i), Some(b'+' | b'-')) { i + 1 } else { i };
    let mut j = digits(a);
    if j > a {
        if b.get(j) == Some(&b'.') {
            j = digits(j + 1);
        }
    } else {
        if b.get(j) != Some(&b'.') {
            return None;
        }
        j = digits(j + 1);
        if j == a + 1 {
            return None;
        }
    }
    if exponent && matches!(b.get(j), Some(b'e' | b'E')) {
        let k = if matches!(b.get(j + 1), Some(b'+' | b'-')) { j + 2 } else { j + 1 };
        let end = digits(k);
        if end > k {
            return Some(end);
        }
    }
    Some(j)
}

fn float(b: &[u8]) -> Option<f64> {
    std::str::from_utf8(b).ok()?.parse().ok()
}

fn blank(c: u8) -> bool {
    matches!(c, b' ' | b'\t' | b'\n' | b'\r' | 0x0b | 0x0c)
}

// --- segments --------------------------------------------------------------------------------------------------------

enum Seg {
    L(P, P),
    C([P; 4]),
    Q([P; 3], f64),
}

impl Seg {
    fn start(&self) -> P {
        match self {
            Seg::L(a, _) => *a,
            Seg::C(c) => c[0],
            Seg::Q(c, _) => c[0],
        }
    }
}

fn point(o: &Bound<'_, PyAny>) -> PyResult<Option<P>> {
    let Ok(t) = o.downcast_exact::<PyTuple>() else { return Ok(None) };
    if t.len() != 2 {
        return Ok(None);
    }
    let (x, y) = (t.get_item(0)?, t.get_item(1)?);
    let (Ok(x), Ok(y)) = (x.downcast_exact::<PyFloat>(), y.downcast_exact::<PyFloat>()) else { return Ok(None) };
    let p = (x.value(), y.value());
    Ok((p.0.abs() < BIG && p.1.abs() < BIG).then_some(p))
}

fn conic_point(c: &[P; 3], w: f64, t: f64) -> P {
    let u = 1.0 - t;
    let (b0, b1, b2) = (u * u, 2.0 * u * t * w, t * t);
    let s = b0 + b1 + b2;
    ((b0 * c[0].0 + b1 * c[1].0 + b2 * c[2].0) / s, (b0 * c[0].1 + b1 * c[1].1 + b2 * c[2].1) / s)
}

fn cubic_point(c: &[P; 4], t: f64) -> P {
    let u = 1.0 - t;
    let (a, b, d, e) = (u * u * u, 3.0 * u * u * t, 3.0 * u * t * t, t * t * t);
    (a * c[0].0 + b * c[1].0 + d * c[2].0 + e * c[3].0, a * c[0].1 + b * c[1].1 + d * c[2].1 + e * c[3].1)
}

/// `math.hypot` de Python : le même nombre, quelle que soit sa version.
struct Hypot<'a, 'py>(&'a Bound<'py, PyAny>);

impl Hypot<'_, '_> {
    fn dist(&self, p: P, q: P) -> PyResult<f64> {
        self.0.call1((q.0 - p.0, q.1 - p.1))?.extract()
    }

    /// `dist(p, q) > tol` : tranché par les carrés quand c'est net.
    fn far(&self, p: P, q: P, tol: f64) -> PyResult<bool> {
        let (dx, dy) = (q.0 - p.0, q.1 - p.1);
        let (d2, t2) = (dx * dx + dy * dy, tol * tol);
        if d2 > t2 * (1.0 + 1e-9) {
            Ok(true)
        } else if d2 < t2 * (1.0 - 1e-9) {
            Ok(false)
        } else {
            Ok(self.dist(p, q)? > tol)
        }
    }

    /// `Conic.to_cubics()` (0,1 µm), pour un poids positif.
    fn cubics(&self, c: &[P; 3], w: f64, out: &mut Vec<[P; 4]>) -> PyResult<()> {
        if (w - 1.0).abs() < 1e-12 {
            out.push([c[0], lerp(c[0], c[1], 2.0 / 3.0), lerp(c[2], c[1], 2.0 / 3.0), c[2]]);
            return Ok(());
        }
        let mut pile = vec![(*c, w, 0)];
        while let Some((s, w, depth)) = pile.pop() {
            let k = 4.0 * w / (3.0 * (1.0 + w));
            let g = [s[0], lerp(s[0], s[1], k), lerp(s[2], s[1], k), s[2]];
            let mut ok = true;
            if depth < 12 {
                for t in [0.25, 0.5, 0.75] {
                    if self.far(cubic_point(&g, t), conic_point(&s, w, t), 1e-4)? {
                        ok = false;
                        break;
                    }
                }
            }
            if ok {
                out.push(g);
                continue;
            }
            let ((x0, y0), (x1, y1), (x2, y2)) = (s[0], s[1], s[2]);
            let a = ((x0 + w * x1) / (1.0 + w), (y0 + w * y1) / (1.0 + w));
            let b = ((w * x1 + x2) / (1.0 + w), (w * y1 + y2) / (1.0 + w));
            let m = ((x0 + 2.0 * w * x1 + x2) / (2.0 + 2.0 * w), (y0 + 2.0 * w * y1 + y2) / (2.0 + 2.0 * w));
            let nw = ((1.0 + w) / 2.0).sqrt();
            pile.push(([m, b, s[2]], nw, depth + 1));
            pile.push(([s[0], a, m], nw, depth + 1));
        }
        Ok(())
    }

    /// `Conic.circle_params()` : (rayon, balayage en degrés) d'un arc de cercle, ou None.
    fn circle(&self, c: &[P; 3], w: f64) -> PyResult<Option<P>> {
        const TOL: f64 = 1e-7;
        const SHAPE_TOL: f64 = ARC_SHAPE_TOL;
        const CAP: f64 = if ARC_SHAPE_MAX > TOL { ARC_SHAPE_MAX } else { TOL };
        let max1 = |v: f64| if v > 1.0 { v } else { 1.0 };
        let capped = |v: f64| if CAP < v { CAP } else { v };
        if !(0.0 < w && w < 1.0) {
            return Ok(None);
        }
        let (p0, p1, p2) = (c[0], c[1], c[2]);
        let (d0, d2) = (self.dist(p0, p1)?, self.dist(p2, p1)?);
        if (d0 - d2).abs() > TOL * max1(d0) {
            return Ok(None);
        }
        let chord = self.dist(p0, p2)?;
        if chord < EPS {
            return Ok(None);
        }
        let cross = (p1.0 - p0.0) * (p2.1 - p1.1) - (p1.1 - p0.1) * (p2.0 - p1.0);
        let sign = if cross > 0.0 { 1.0 } else { -1.0 };
        let q = conic_point(c, w, 0.5);
        let (mx, my) = ((p0.0 + p2.0) / 2.0, (p0.1 + p2.1) / 2.0);
        let half = w.acos();
        let r = chord / 2.0 / half.sin();
        let (vx, vy) = (mx - p1.0, my - p1.1);
        let nv = self.dist((0.0, 0.0), (vx, vy))?;
        if nv < EPS {
            return Ok(None);
        }
        let h = r * half.cos();
        let o = (mx + vx / nv * h, my + vy / nv * h);
        let off = |o: P, p: P, r: f64, lim: f64| -> PyResult<bool> { Ok((self.dist(o, p)? - r).abs() > lim) };
        let lim = capped(TOL * max1(r));
        if !off(o, p0, r, lim)? && !off(o, p2, r, lim)? && !off(o, q, r, lim)? {
            return Ok(Some((r, (2.0 * half).to_degrees() * sign)));
        }
        let a = chord / 2.0;
        let (ux, uy) = (mx - q.0, my - q.1);
        let f = self.dist((0.0, 0.0), (ux, uy))?;
        if f < EPS {
            return Ok(None);
        }
        let r = (a * a + f * f) / (2.0 * f);
        let o = (q.0 + ux / f * r, q.1 + uy / f * r);
        let lim = capped(TOL * max1(r));
        if off(o, p0, r, lim)? || off(o, p2, r, lim)? {
            return Ok(None);
        }
        let lim = capped((if SHAPE_TOL > TOL { SHAPE_TOL } else { TOL }) * max1(r));
        if off(o, conic_point(c, w, 0.25), r, lim)? || off(o, conic_point(c, w, 0.75), r, lim)? {
            return Ok(None);
        }
        Ok(Some((r, (2.0 * a.atan2(r - f)).to_degrees() * sign)))
    }
}

/// `core/geom.ARC_SHAPE_TOL` et `ARC_SHAPE_MAX`
const ARC_SHAPE_TOL: f64 = 1e-5;
const ARC_SHAPE_MAX: f64 = 1e-3;

/// Une classe de segments : les champs d'un objet neuf sont posés un à un par leur descripteur, comme `geom._NEW` et
/// `_SET` (moitié du temps de son `__init__`).
struct Class {
    cls: Py<PyAny>,
    set: Vec<Py<PyAny>>,
}

impl Class {
    fn is(&self, t: &Bound<'_, PyType>) -> bool {
        t.is(&self.cls)
    }

    fn make<'py>(&self, new: &Bound<'py, PyAny>, pts: &[P]) -> PyResult<Bound<'py, PyAny>> {
        let py = new.py();
        let o = new.call1((&self.cls,))?;
        for (set, p) in self.set.iter().zip(pts) {
            set.bind(py).call1((&o, *p))?;
        }
        Ok(o)
    }
}

/// Les classes de `core/geom.py` et `math.hypot`.
#[pyclass(frozen, module = "vdpathops")]
struct FluxKit {
    new: Py<PyAny>,
    line: Class,
    cubic: Class,
    conic: Class,
    contour: Py<PyAny>,
    hypot: Py<PyAny>,
}

/// Un contour lu : ses segments, fermé ou non.
type Lap = (Vec<Seg>, bool);

impl FluxKit {
    fn read(&self, s: &Bound<'_, PyAny>) -> PyResult<Option<Seg>> {
        let py = s.py();
        let t = s.get_type();
        let p = |name: &Bound<'_, PyString>| -> PyResult<Option<P>> { point(&s.getattr(name)?) };
        if self.line.is(&t) {
            let (Some(a), Some(b)) = (p(intern!(py, "p0"))?, p(intern!(py, "p1"))?) else { return Ok(None) };
            return Ok(Some(Seg::L(a, b)));
        }
        let cubic = self.cubic.is(&t);
        if !cubic && !self.conic.is(&t) {
            return Ok(None);
        }
        let (Some(a), Some(b), Some(c)) = (p(intern!(py, "p0"))?, p(intern!(py, "p1"))?, p(intern!(py, "p2"))?)
        else {
            return Ok(None);
        };
        if cubic {
            return Ok(p(intern!(py, "p3"))?.map(|d| Seg::C([a, b, c, d])));
        }
        let w = s.getattr(intern!(py, "w"))?;
        let Ok(w) = w.downcast_exact::<PyFloat>() else { return Ok(None) };
        let w = w.value();
        Ok((0.0 < w && w < 1e6).then_some(Seg::Q([a, b, c], w)))
    }

    /// Les contours non vides ; None : à faire en Python.
    fn laps(&self, contours: Vec<(Bound<'_, PyList>, bool)>) -> PyResult<Option<Vec<Lap>>> {
        let mut out = Vec::with_capacity(contours.len());
        for (list, closed) in contours {
            let mut segs = Vec::with_capacity(list.len());
            for s in list.iter() {
                let Some(s) = self.read(&s)? else { return Ok(None) };
                segs.push(s);
            }
            if !segs.is_empty() {
                out.push((segs, closed));
            }
        }
        Ok(Some(out))
    }
}

fn pair(out: &mut Vec<u8>, p: P, sep: u8) -> Option<()> {
    put_num(out, p.0)?;
    out.push(sep);
    put_num(out, p.1)
}

#[pymethods]
impl FluxKit {
    /// `line`, `cubic`, `conic` : (classe, pose de chaque champ) ; `new` : `object.__new__`.
    #[new]
    fn new(new: Py<PyAny>, line: (Py<PyAny>, Vec<Py<PyAny>>), cubic: (Py<PyAny>, Vec<Py<PyAny>>),
           conic: (Py<PyAny>, Vec<Py<PyAny>>), contour: Py<PyAny>, hypot: Py<PyAny>) -> PyResult<FluxKit> {
        if (line.1.len(), cubic.1.len(), conic.1.len()) != (2, 4, 4) {
            return Err(PyTypeError::new_err("champs de segment inattendus"));
        }
        let class = |c: (Py<PyAny>, Vec<Py<PyAny>>)| Class { cls: c.0, set: c.1 };
        Ok(FluxKit { new, line: class(line), cubic: class(cubic), conic: class(conic), contour, hypot })
    }

    /// Les opérateurs d'un tracé, un par ligne (`pdf.path_ops`, `postscript.write`) ; `words` : ceux de déplacer,
    /// droite, courbe, fermer. None : à faire en Python.
    fn lines(&self, py: Python<'_>, contours: Vec<(Bound<'_, PyList>, bool)>, m: M,
             words: (String, String, String, String)) -> PyResult<Option<Vec<String>>> {
        if !sane(&m) {
            return Ok(None);
        }
        let Some(laps) = self.laps(contours)? else { return Ok(None) };
        let hyp = Hypot(self.hypot.bind(py));
        let (mut out, mut cub) = (Vec::new(), Vec::new());
        let row = |pts: &[P], word: &str| -> Option<String> {
            let mut s = Vec::with_capacity(20 * pts.len() + word.len());
            for p in pts {
                pair(&mut s, apply(&m, *p), b' ')?;
                s.push(b' ');
            }
            s.extend_from_slice(word.as_bytes());
            text(s)
        };
        for (segs, closed) in &laps {
            let mut rows = vec![row(&[segs[0].start()], &words.0)];
            for s in segs {
                match s {
                    Seg::L(_, b) => rows.push(row(&[*b], &words.1)),
                    Seg::C(c) => rows.push(row(&c[1..], &words.2)),
                    Seg::Q(c, w) => {
                        cub.clear();
                        hyp.cubics(c, *w, &mut cub)?;
                        rows.extend(cub.iter().map(|c| row(&c[1..], &words.2)));
                    }
                }
            }
            for r in rows {
                let Some(r) = r else { return Ok(None) };
                out.push(r);
            }
            if *closed {
                out.push(words.3.clone());
            }
        }
        Ok(Some(out))
    }

    /// `svg.path_d` ; None : à faire en Python.
    fn svg(&self, py: Python<'_>, contours: Vec<(Bound<'_, PyList>, bool)>, height: f64) -> PyResult<Option<String>> {
        if !(height.abs() < BIG) {
            return Ok(None);
        }
        let Some(laps) = self.laps(contours)? else { return Ok(None) };
        let hyp = Hypot(self.hypot.bind(py));
        let mut out: Vec<u8> = Vec::new();
        let mut cub = Vec::new();
        let row = |out: &mut Vec<u8>, head: &[u8], pts: &[P]| -> Option<()> {
            if !out.is_empty() {
                out.push(b' ');
            }
            out.extend_from_slice(head);
            for (i, p) in pts.iter().enumerate() {
                if i > 0 {
                    out.push(b' ');
                }
                pair(out, (p.0, height - p.1), b',')?;
            }
            Some(())
        };
        for (segs, closed) in &laps {
            let mut ok = row(&mut out, b"M", &[segs[0].start()]);
            for s in segs {
                let done = match s {
                    Seg::L(_, b) => row(&mut out, b"L", &[*b]),
                    Seg::C(c) => row(&mut out, b"C", &c[1..]),
                    Seg::Q(c, w) if (w - 1.0).abs() < 1e-12 => row(&mut out, b"Q", &c[1..]),
                    Seg::Q(c, w) => match hyp.circle(c, *w)? {
                        Some((r, sweep)) => {
                            let mut head = vec![b'A'];
                            pair(&mut head, (r, r), b',').and_then(|()| {
                                head.extend_from_slice(b" 0 ");
                                head.extend_from_slice(if sweep.abs() > 180.0 { b"1 " } else { b"0 " });
                                head.extend_from_slice(if sweep > 0.0 { b"0 " } else { b"1 " });
                                row(&mut out, &head, &c[2..])
                            })
                        }
                        None => {
                            cub.clear();
                            hyp.cubics(c, *w, &mut cub)?;
                            cub.iter().try_for_each(|c| row(&mut out, b"C", &c[1..]))
                        }
                    },
                };
                ok = ok.and(done);
            }
            if ok.is_none() {
                return Ok(None);
            }
            if *closed {
                out.extend_from_slice(b" Z");
            }
        }
        Ok(text(out))
    }

    /// Les contours d'un chemin SVG (`svg.parse_path`). None : à faire en Python (chemin illisible
    /// compris : le message vient de là).
    fn svg_path<'py>(&self, py: Python<'py>, d: &str, m: M) -> PyResult<Option<Bound<'py, PyList>>> {
        if !sane(&m) {
            return Ok(None);
        }
        let Some(toks) = svg_tokens(d.as_bytes()) else { return Ok(None) };
        let mut b = Builder { kit: self, hyp: Hypot(self.hypot.bind(py)), m, cur: PyList::empty(py),
                              contours: PyList::empty(py), start: None, pos: None };
        if svg_run(&toks, &mut b)?.is_none() {
            return Ok(None);
        }
        b.flush(false)?;
        Ok(Some(b.contours))
    }

    /// Ajoute `run` (`pdf_ops`) au tracé en cours d'un `PathBuilder` : (segments en cours, départ, position) ; les
    /// contours finis vont dans `contours`. None, sans avoir rien touché : à faire en Python (`Run.ops`).
    #[allow(clippy::too_many_arguments)]
    #[pyo3(signature = (run, cur, contours, m, start, pos))]
    fn trace<'py>(&self, run: &Run, cur: Bound<'py, PyList>, contours: Bound<'py, PyList>, m: M,
                  start: Option<P>, pos: Option<P>) -> PyResult<Option<State<'py>>> {
        let near = |p: &Option<P>| p.is_none_or(|p| p.0.abs() < BIG && p.1.abs() < BIG);
        if !sane(&m) || !near(&start) || !near(&pos) {
            return Ok(None);
        }
        let mut b = Builder { kit: self, hyp: Hypot(self.hypot.bind(cur.py())), m, cur, contours, start, pos };
        let mut i = 0;
        for &k in &run.codes {
            let n = need(k);
            let Some(v) = run.nums.get(i..i + n) else { break };
            i += n;
            b.step(k, v)?;
        }
        Ok(Some((b.cur, b.start, b.pos)))
    }

    /// `hpgl._Pen.go` : (x, y, traits) après les déplacements `numbers` ; None : à faire en Python.
    fn pen<'py>(&self, py: Python<'py>, numbers: Vec<f64>, x: f64, y: f64, absolute: bool, down: bool, m: M)
                -> PyResult<Option<(f64, f64, Bound<'py, PyList>)>> {
        if !sane(&m) || !(x.abs() < BIG && y.abs() < BIG) || !numbers.iter().all(|v| v.abs() < BIG) {
            return Ok(None);
        }
        let segs = PyList::empty(py);
        let (new, mut p) = (self.new.bind(py), (x, y));
        for v in numbers.chunks_exact(2) {
            let prev = apply(&m, p);
            p = if absolute { (v[0], v[1]) } else { (p.0 + v[0], p.1 + v[1]) };
            if down {
                let q = apply(&m, p);
                if q != prev {
                    segs.append(self.line.make(new, &[prev, q])?)?;
                }
            }
        }
        Ok(Some((p.0, p.1, segs)))
    }
}

type State<'py> = (Bound<'py, PyList>, Option<P>, Option<P>);

/// `core/geom.PathBuilder`
struct Builder<'a, 'py> {
    kit: &'a FluxKit,
    hyp: Hypot<'a, 'py>,
    m: M,
    cur: Bound<'py, PyList>,
    contours: Bound<'py, PyList>,
    start: Option<P>,
    pos: Option<P>,
}

const MOVE: u8 = 0;
const LINE: u8 = 1;
const CURVE: u8 = 2;
const CLOSE: u8 = 3;
const CURVE_V: u8 = 4;
const CURVE_Y: u8 = 5;
const RECT: u8 = 6;
const RMOVE: u8 = 7;
const RLINE: u8 = 8;
const RCURVE: u8 = 9;

fn need(k: u8) -> usize {
    match k {
        CLOSE => 0,
        CURVE | RCURVE => 6,
        CURVE_V | CURVE_Y | RECT => 4,
        _ => 2,
    }
}

impl<'py> Builder<'_, 'py> {
    fn flush(&mut self, closed: bool) -> PyResult<()> {
        if !self.cur.is_empty() {
            let py = self.cur.py();
            let segs = std::mem::replace(&mut self.cur, PyList::empty(py));
            self.contours.append(self.kit.contour.bind(py).call1((segs, closed))?)?;
        }
        Ok(())
    }

    fn move_to(&mut self, p: P) -> PyResult<()> {
        self.flush(false)?;
        self.start = Some(p);
        self.pos = Some(p);
        Ok(())
    }

    fn straight(&self, a: P, b: P) -> PyResult<()> {
        let py = self.cur.py();
        self.cur.append(self.kit.line.make(self.kit.new.bind(py), &[apply(&self.m, a), apply(&self.m, b)])?)
    }

    fn line_to(&mut self, p: P) -> PyResult<()> {
        let Some(a) = self.pos else { return self.move_to(p) };
        if self.hyp.far(a, p, EPS)? {
            self.straight(a, p)?;
        }
        self.pos = Some(p);
        Ok(())
    }

    fn from(&mut self, c: P) -> PyResult<P> {
        match self.pos {
            Some(p) => Ok(p),
            None => self.move_to(c).map(|()| c),
        }
    }

    fn cubic_to(&mut self, c1: P, c2: P, p: P) -> PyResult<()> {
        let a = self.from(c1)?;
        let (py, m) = (self.cur.py(), &self.m);
        let pts = [apply(m, a), apply(m, c1), apply(m, c2), apply(m, p)];
        self.cur.append(self.kit.cubic.make(self.kit.new.bind(py), &pts)?)?;
        self.pos = Some(p);
        Ok(())
    }

    fn quad_to(&mut self, c: P, p: P) -> PyResult<()> {
        let a = self.from(c)?;
        self.conic(a, c, p, 1.0)?;
        self.pos = Some(p);
        Ok(())
    }

    fn conic(&self, a: P, c: P, p: P, w: f64) -> PyResult<()> {
        let (py, m, kind) = (self.cur.py(), &self.m, &self.kit.conic);
        let o = kind.make(self.kit.new.bind(py), &[apply(m, a), apply(m, c), apply(m, p)])?;
        if let Some(set) = kind.set.get(3) {
            set.bind(py).call1((&o, w))?;
        }
        self.cur.append(o)
    }

    /// `svg._svg_arc`, ses segments placés par la matrice ; la position ne bouge pas.
    fn svg_arc(&self, p0: P, p1: P, r: P, phi_deg: f64, large: bool, sweep: bool) -> PyResult<()> {
        let (mut rx, mut ry) = r;
        if self.hyp.dist(p0, p1)? < 1e-12 {
            return Ok(());
        }
        if rx < 1e-12 || ry < 1e-12 {
            return self.straight(p0, p1);
        }
        let phi = phi_deg.to_radians();
        let (co, si) = (phi.cos(), phi.sin());
        let (dx, dy) = ((p0.0 - p1.0) / 2.0, (p0.1 - p1.1) / 2.0);
        let x1 = co * dx + si * dy;
        let y1 = -si * dx + co * dy;
        let lam = (x1 * x1) / (rx * rx) + (y1 * y1) / (ry * ry);
        if lam > 1.0 {
            let s = lam.sqrt();
            (rx, ry) = (rx * s, ry * s);
        }
        let num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1;
        let den = rx * rx * y1 * y1 + ry * ry * x1 * x1;
        let mut coef = if den != 0.0 {
            let v = num / den;
            (if v > 0.0 { v } else { 0.0 }).sqrt()
        } else {
            0.0
        };
        if large == sweep {
            coef = -coef;
        }
        let cx1 = coef * rx * y1 / ry;
        let cy1 = -coef * ry * x1 / rx;
        let cx = co * cx1 - si * cy1 + (p0.0 + p1.0) / 2.0;
        let cy = si * cx1 + co * cy1 + (p0.1 + p1.1) / 2.0;
        let ang = |u: P, v: P| (u.0 * v.1 - u.1 * v.0).atan2(u.0 * v.0 + u.1 * v.1);
        let from = ((x1 - cx1) / rx, (y1 - cy1) / ry);
        let t1 = ang((1.0, 0.0), from);
        let mut dt = ang(from, ((-x1 - cx1) / rx, (-y1 - cy1) / ry));
        if !sweep && dt > 0.0 {
            dt -= 2.0 * std::f64::consts::PI;
        } else if sweep && dt < 0.0 {
            dt += 2.0 * std::f64::consts::PI;
        }
        // `geom.arc_conics` : coniques de 90° au plus, sur le cercle unité puis placées
        let (start_deg, sweep_deg) = (t1.to_degrees(), dt.to_degrees());
        if sweep_deg.abs() < 1e-12 {
            return Ok(());
        }
        let n = (sweep_deg.abs() / 90.0 - 1e-9).ceil().clamp(1.0, 5.0) as usize;
        let step = sweep_deg.to_radians() / n as f64;
        let w = (step / 2.0).cos();
        let mul = |a: &M, o: &M| -> M {
            (a.0 * o.0 + a.2 * o.1, a.1 * o.0 + a.3 * o.1, a.0 * o.2 + a.2 * o.3, a.1 * o.2 + a.3 * o.3,
             a.0 * o.4 + a.2 * o.5 + a.4, a.1 * o.4 + a.3 * o.5 + a.5)
        };
        let turn = (co, si, -si, co, 0.0 - co * 0.0 + si * 0.0, 0.0 - si * 0.0 - co * 0.0);
        let place = mul(&mul(&(1.0, 0.0, 0.0, 1.0, cx, cy), &turn),
                        &(rx, 0.0, 0.0, ry, 0.0 - rx * 0.0, 0.0 - ry * 0.0));
        let mut t = start_deg.to_radians();
        for i in 0..n {
            let a1 = t + step;
            let k = 1.0 / (step / 2.0).cos();
            let mid = t + step / 2.0;
            let a = if i == 0 { p0 } else { apply(&place, (t.cos(), t.sin())) };
            let b = if i + 1 == n { p1 } else { apply(&place, (a1.cos(), a1.sin())) };
            self.conic(a, apply(&place, (mid.cos() * k, mid.sin() * k)), b, w)?;
            t = a1;
        }
        Ok(())
    }

    fn close(&mut self) -> PyResult<()> {
        if let (false, Some(s), Some(p)) = (self.cur.is_empty(), self.start, self.pos) {
            if self.hyp.far(p, s, EPS)? {
                self.straight(p, s)?;
            }
            self.flush(true)?;
        }
        self.pos = self.start;
        Ok(())
    }

    /// Un opérateur de tracé et ses nombres, `need(k)` exactement.
    fn step(&mut self, k: u8, v: &[f64]) -> PyResult<()> {
        let o = self.pos.unwrap_or((0.0, 0.0));
        match (k, v) {
            (MOVE, &[x, y]) => self.move_to((x, y)),
            (LINE, &[x, y]) => self.line_to((x, y)),
            (CURVE, &[a, b, c, d, x, y]) => self.cubic_to((a, b), (c, d), (x, y)),
            (CLOSE, _) => self.close(),
            (CURVE_V, &[a, b, x, y]) => {
                let from = self.pos.unwrap_or((a, b));
                self.cubic_to(from, (a, b), (x, y))
            }
            (CURVE_Y, &[a, b, x, y]) => self.cubic_to((a, b), (x, y), (x, y)),
            (RECT, &[x, y, w, h]) => {
                self.move_to((x, y))?;
                self.line_to((x + w, y))?;
                self.line_to((x + w, y + h))?;
                self.line_to((x, y + h))?;
                self.close()
            }
            (RMOVE, &[x, y]) => self.move_to((o.0 + x, o.1 + y)),
            (RLINE, &[x, y]) => self.line_to((o.0 + x, o.1 + y)),
            (RCURVE, &[a, b, c, d, x, y]) => {
                self.cubic_to((o.0 + a, o.1 + b), (o.0 + c, o.1 + d), (o.0 + x, o.1 + y))
            }
            _ => Ok(()),
        }
    }
}

// --- SVG -------------------------------------------------------------------------------------------------------------

#[derive(Clone, Copy)]
enum Tok {
    Cmd(u8),
    Num(f64),
}

/// `svg._tokens(svg._arc_flags(d))` : les drapeaux d'un arc (4e et 5e valeurs) tiennent en un chiffre.
fn svg_tokens(d: &[u8]) -> Option<Vec<Tok>> {
    let mut out = Vec::with_capacity(d.len() / 5);
    let (mut i, mut arc, mut k) = (0, false, 0usize);
    while let Some(&c) = d.get(i) {
        if c.is_ascii_alphabetic() && c != b'e' && c != b'E' {
            out.push(Tok::Cmd(c));
            (arc, k) = (c == b'A' || c == b'a', 0);
            i += 1;
        } else if matches!(c, b' ' | b',' | b'\t' | b'\r' | b'\n') {
            i += 1;
        } else {
            let flag = arc && matches!(k % 7, 3 | 4) && matches!(c, b'0' | b'1');
            let e = if flag { i + 1 } else { number_end(d, i, true)? };
            if arc && d[i..e].contains(&b'E') {
                return None;                             // `_arc_flags` s'arrête à une majuscule
            }
            let v = float(&d[i..e])?;
            if !(v.abs() < BIG) {
                return None;
            }
            out.push(Tok::Num(v));
            i = e;
            k += 1;
        }
    }
    Some(out)
}

/// La boucle de `svg.parse_path` ; None : une erreur, à dire en Python.
fn svg_run(toks: &[Tok], b: &mut Builder<'_, '_>) -> PyResult<Option<()>> {
    let (mut i, mut cmd) = (0, 0u8);
    let (mut cur, mut start): (P, P) = ((0.0, 0.0), (0.0, 0.0));
    let (mut last_c, mut last_q): (Option<P>, Option<P>) = (None, None);
    while let Some(t) = toks.get(i) {
        if let Tok::Cmd(c) = t {
            cmd = *c;
            i += 1;
            if matches!(cmd, b'Z' | b'z') {
                b.close()?;
                cur = start;
                (last_c, last_q) = (None, None);
                continue;
            }
        }
        let n = match cmd.to_ascii_uppercase() {
            b'H' | b'V' => 1,
            b'M' | b'L' | b'T' => 2,
            b'S' | b'Q' => 4,
            b'C' => 6,
            b'A' => 7,
            _ => return Ok(None),
        };
        let mut v = [0.0; 7];
        for x in v.iter_mut().take(n) {
            let Some(Tok::Num(t)) = toks.get(i) else { return Ok(None) };
            *x = *t;
            i += 1;
        }
        let rel = cmd.is_ascii_lowercase();
        let o = if rel { cur } else { (0.0, 0.0) };
        let at = |k: usize| (o.0 + v[k], o.1 + v[k + 1]);
        let turn = |last: Option<P>| last.map_or(cur, |l| (2.0 * cur.0 - l.0, 2.0 * cur.1 - l.1));
        let (mut next_c, mut next_q) = (None, None);
        match cmd.to_ascii_uppercase() {
            b'M' => {
                cur = at(0);
                start = cur;
                b.move_to(cur)?;
                cmd = if rel { b'l' } else { b'L' };
            }
            b'L' => {
                cur = at(0);
                b.line_to(cur)?;
            }
            b'H' => {
                cur = (o.0 + v[0], cur.1);
                b.line_to(cur)?;
            }
            b'V' => {
                cur = (cur.0, o.1 + v[0]);
                b.line_to(cur)?;
            }
            b'C' => {
                b.cubic_to(at(0), at(2), at(4))?;
                next_c = Some(at(2));
                cur = at(4);
            }
            b'S' => {
                b.cubic_to(turn(last_c), at(0), at(2))?;
                next_c = Some(at(0));
                cur = at(2);
            }
            b'Q' => {
                b.quad_to(at(0), at(2))?;
                next_q = Some(at(0));
                cur = at(2);
            }
            b'T' => {
                let q = turn(last_q);
                b.quad_to(q, at(0))?;
                next_q = Some(q);
                cur = at(0);
            }
            _ => {
                let p = at(5);
                b.svg_arc(cur, p, (v[0].abs(), v[1].abs()), v[2], v[3] != 0.0, v[4] != 0.0)?;
                b.pos = Some(p);
                cur = p;
            }
        }
        (last_c, last_q) = (next_c, next_q);
        if !(cur.0.abs() < BIG && cur.1.abs() < BIG) {
            return Ok(None);
        }
    }
    Ok(Some(()))
}

// --- flux PDF --------------------------------------------------------------------------------------------------------

/// Une suite d'opérateurs de tracé d'un flux PDF, sans rien d'autre entre eux.
#[pyclass(frozen, module = "vdpathops")]
struct Run {
    codes: Vec<u8>,
    nums: Vec<f64>,
}

const PDF_WORDS: [(u8, &[u8]); 7] =
    [(MOVE, b"m"), (LINE, b"l"), (CURVE, b"c"), (CLOSE, b"h"), (CURVE_V, b"v"), (CURVE_Y, b"y"), (RECT, b"re")];

#[pymethods]
impl Run {
    /// Les opérations une à une, comme `pdf.fast_operations`.
    fn ops(&self) -> Vec<(Vec<f64>, &'static str)> {
        let mut i = 0;
        self.codes.iter().map(|&k| {
            let v = self.nums.get(i..i + need(k)).unwrap_or(&[]).to_vec();
            i += need(k);
            let word = PDF_WORDS.iter().find(|w| w.0 == k).map_or(&b"n"[..], |w| w.1);
            (v, std::str::from_utf8(word).unwrap_or("n"))
        }).collect()
    }
}

enum Val<'a> {
    Num(f64),
    Name(&'a [u8]),
    Raw(&'a [u8]),
    List(Vec<Val<'a>>),
}

enum Item<'a> {
    Op(Vec<Val<'a>>, &'a [u8]),
    Path(Run),
}

fn pdf_delim(c: u8) -> bool {
    blank(c) || matches!(c, 0 | b'/' | b'[' | b']' | b'<' | b'>' | b'(' | b')' | b'{' | b'}' | b'%')
}

/// Fin, après la « ) » fermante, de la chaîne ouverte juste avant `i` (`pdf._string_end`).
fn string_end(b: &[u8], mut i: usize) -> Option<usize> {
    let mut depth = 1;
    loop {
        match b.get(i)? {
            b'\\' => i += 1,
            b'(' => depth += 1,
            b')' => {
                depth -= 1;
                if depth == 0 {
                    return Some(i + 1);
                }
            }
            _ => {}
        }
        i += 1;
    }
}

/// La découpe de `pdf.fast_operations`, les suites d'opérateurs de tracé réunies ; None : à faire en Python, ou
/// par pypdf.
fn pdf_split(b: &[u8]) -> Option<Vec<Item<'_>>> {
    let complex = b.iter().any(|c| matches!(c, b'[' | b']' | b'<' | b'>' | b'(' | b')'));
    let letter = |i: usize| b.get(i).is_some_and(u8::is_ascii_alphabetic);
    if b.windows(2).enumerate().any(|(i, w)| {
        w == b"<<" || w == b"BI" && !letter(i + 2) && !(i > 0 && letter(i - 1))
    }) {
        return None;
    }
    let mut out = Vec::new();
    let mut args: Vec<Val> = Vec::new();
    let mut outer: Vec<Vec<Val>> = Vec::new();
    let mut run = Run { codes: Vec::new(), nums: Vec::new() };
    let mut i = 0;
    while let Some(&c) = b.get(i) {
        if blank(c) || c == 0 {
            i += 1;
            continue;
        }
        let word = |a: usize| b[a..].iter().position(|c| pdf_delim(*c)).map_or(b.len(), |n| a + n);
        match c {
            b'%' => {
                i = b[i..].iter().position(|c| matches!(c, b'\r' | b'\n')).map_or(b.len(), |n| i + n);
            }
            b'(' => {
                let e = string_end(b, i + 1)?;
                args.push(Val::Raw(&b[i + 1..e - 1]));
                i = e;
            }
            b'<' => {
                let n = b[i + 1..].iter().position(|c| !(c.is_ascii_hexdigit() || blank(*c) || *c == 0))?;
                if b[i + 1 + n] != b'>' {
                    return None;
                }
                args.push(Val::Raw(&b[i + 1..i + 1 + n]));
                i += n + 2;
            }
            b'[' => {
                if outer.len() >= DEEP {
                    return None;
                }
                outer.push(std::mem::take(&mut args));
                i += 1;
            }
            b']' => {
                let list = std::mem::replace(&mut args, outer.pop()?);
                args.push(Val::List(list));
                i += 1;
            }
            b'/' => {
                let e = word(i + 1);
                args.push(Val::Name(&b[i..e]));
                i = e;
            }
            b'{' | b'}' if !complex => i += 1,           // sautés, comme par l'expression régulière
            b'>' | b')' | b'{' | b'}' => return None,
            _ => {
                let e = word(i);
                let tok = &b[i..e];
                i = e;
                if number_end(tok, 0, false) == Some(tok.len()) {
                    args.push(Val::Num(float(tok)?));
                    continue;
                }
                if matches!(tok, b"true" | b"false" | b"null") || !outer.is_empty() {
                    return None;
                }
                if let Some((k, _)) = PDF_WORDS.iter().find(|w| w.1 == tok) {
                    let plain = |v: &Val| matches!(v, Val::Num(x) if x.abs() < BIG);
                    if args.len() == need(*k) && args.iter().all(plain) {
                        run.codes.push(*k);
                        for v in args.drain(..) {
                            if let Val::Num(x) = v {
                                run.nums.push(x);
                            }
                        }
                        continue;
                    }
                }
                if !run.codes.is_empty() {
                    out.push(Item::Path(std::mem::replace(&mut run, Run { codes: Vec::new(), nums: Vec::new() })));
                }
                out.push(Item::Op(std::mem::take(&mut args), tok));
            }
        }
    }
    let tail = || b.iter().rev().take_while(|c| blank(**c) || **c == 0).any(|c| *c == 0x0b);
    if !outer.is_empty() || complex && tail() {
        return None;                                     // (tabulation verticale à la fin : pas un blanc pour `pdf.py`)
    }
    if !run.codes.is_empty() {
        out.push(Item::Path(run));
    }
    Some(out)
}

fn latin(b: &[u8]) -> String {
    b.iter().map(|c| *c as char).collect()
}

/// `pdf._name`
fn pdf_name(b: &[u8]) -> String {
    if !b.contains(&b'#') {
        return latin(b);
    }
    let hex = |i: usize| b.get(i).and_then(|c| (*c as char).to_digit(16));
    let (mut raw, mut i) = (Vec::with_capacity(b.len()), 0);
    while i < b.len() {
        match (b[i], hex(i + 1), hex(i + 2)) {
            (b'#', Some(h), Some(l)) => {
                raw.push((h * 16 + l) as u8);
                i += 3;
            }
            (c, ..) => {
                raw.push(c);
                i += 1;
            }
        }
    }
    String::from_utf8(raw).unwrap_or_else(|e| latin(e.as_bytes()))
}

fn give<'py>(py: Python<'py>, vals: Vec<Val>) -> PyResult<Bound<'py, PyList>> {
    let out = PyList::empty(py);
    for v in vals {
        match v {
            Val::Num(x) => out.append(x)?,
            Val::Name(b) => out.append(pdf_name(b))?,
            Val::Raw(b) => out.append(PyBytes::new(py, b))?,
            Val::List(l) => out.append(give(py, l)?)?,   // `DEEP` niveaux au plus
        }
    }
    Ok(out)
}

/// Les opérations d'un flux PDF : `(opérandes, opérateur)`, et `(Run, None)` pour une suite de tracés. None : à
/// faire en Python.
#[pyfunction]
fn pdf_ops<'py>(py: Python<'py>, data: &[u8]) -> PyResult<Option<Bound<'py, PyList>>> {
    let Some(items) = gil::run(py, data.len() >= GIL_MIN, || pdf_split(data)) else { return Ok(None) };
    let out = PyList::empty(py);
    for it in items {
        match it {
            Item::Path(run) => out.append((run, py.None()))?,
            Item::Op(vals, op) => {
                let word = match std::str::from_utf8(op) {
                    Ok(s) if op.is_ascii() => PyString::intern(py, s),
                    _ => PyString::new(py, &latin(op)),
                };
                out.append((give(py, vals)?, word))?;
            }
        }
    }
    Ok(Some(out))
}

// --- PostScript ------------------------------------------------------------------------------------------------------

/// Les mots de tracé reconnus dans un fichier PostScript, et ce que chacun fait.
#[pyclass(frozen, module = "vdpathops")]
struct PsWords {
    words: HashMap<Vec<u8>, u8>,
}

#[pymethods]
impl PsWords {
    #[new]
    fn new(words: HashMap<String, u8>) -> PsWords {
        PsWords { words: words.into_iter().filter(|w| w.1 <= RCURVE && w.1 != RECT).map(|(k, v)| (k.into_bytes(), v))
                  .collect() }
    }

    /// Suit le tracé à partir de `at` tant qu'il n'y a que des nombres et des mots connus : comme `FluxKit.trace`, plus
    /// la place où reprendre, avant les nombres du premier mot laissé à Python.
    #[allow(clippy::too_many_arguments, clippy::type_complexity)]
    fn follow<'py>(&self, kit: &FluxKit, body: &[u8], at: usize, cur: Bound<'py, PyList>, contours: Bound<'py, PyList>,
                   start: P, pos: P, m: M) -> PyResult<(usize, State<'py>)> {
        let mut b = Builder { kit, hyp: Hypot(kit.hypot.bind(cur.py())), m, cur, contours, start: Some(start),
                              pos: Some(pos) };
        let (mut i, mut done) = (at, at);
        let mut nums: Vec<f64> = Vec::new();
        let fine = |p: Option<P>| p.is_some_and(|p| p.0.abs() < BIG && p.1.abs() < BIG);
        if !sane(&m) || !fine(b.start) || !fine(b.pos) {
            return Ok((at, (b.cur, b.start, b.pos)));
        }
        while let Some(&c) = body.get(i) {
            if blank(c) {
                i += 1;
                continue;
            }
            if c == b'%' {
                if body[i..].starts_with(b"%%Begin") {
                    break;
                }
                i = body[i..].iter().position(|c| matches!(c, b'\r' | b'\n')).map_or(body.len(), |n| i + n);
                continue;
            }
            let end = |c: &u8| {
                blank(*c) || matches!(c, b'[' | b']' | b'{' | b'}' | b'(' | b')' | b'<' | b'>' | b'%' | b'\\')
            };
            let e = body[i..].iter().position(end).map_or(body.len(), |n| i + n);
            if e == i || body.get(e) == Some(&b'\\') {
                break;
            }
            let tok = &body[i..e];
            i = e;
            if number_end(tok, 0, true) == Some(tok.len()) {
                match float(tok) {
                    Some(v) if v.abs() < BIG => nums.push(v),
                    _ => break,
                }
                continue;
            }
            let Some(&k) = self.words.get(tok) else { break };
            let n = need(k);
            if nums.len() < n || n == 0 && !nums.is_empty() || !fine(b.pos) {
                break;
            }
            b.step(k, &nums[nums.len() - n..])?;
            nums.clear();
            done = e;
        }
        Ok((done, (b.cur, b.start, b.pos)))
    }
}

// --- HPGL ------------------------------------------------------------------------------------------------------------

/// Les nombres d'une commande HPGL écrits à partir de `i` : (où ils finissent, nombres) ; None : un texte entre
/// guillemets, à lire en Python.
#[pyfunction]
fn hpgl_args(b: &[u8], i: usize) -> Option<(usize, Vec<f64>)> {
    let rest = b.get(i..)?;
    let n = rest.iter().position(|c| c.is_ascii_alphabetic() || matches!(c, b';' | b'"')).unwrap_or(rest.len());
    if rest.get(n) == Some(&b'"') {
        return None;
    }
    let (part, mut k, mut out) = (&rest[..n], 0, Vec::new());
    while k < n {
        match number_end(part, k, false) {
            Some(e) => {
                out.push(float(&part[k..e])?);
                k = e;
            }
            None => k += 1,
        }
    }
    Some((i + n, out))
}

/// `hpgl._thin` d'un tronçon
fn thin(pts: &[P], tol: f64) -> Vec<P> {
    let n = pts.len();
    if n < 3 {
        return pts.to_vec();
    }
    let mut keep = vec![false; n];
    keep[0] = true;
    keep[n - 1] = true;
    let (mut stack, t2) = (vec![(0, n - 1)], tol * tol);
    while let Some((a, b)) = stack.pop() {
        if b - a < 2 {
            continue;
        }
        let (ax, ay) = pts[a];
        let (dx, dy) = (pts[b].0 - ax, pts[b].1 - ay);
        let l2 = dx * dx + dy * dy;
        let (mut worst, mut at) = (-1.0, a);
        for (k, p) in pts.iter().enumerate().take(b).skip(a + 1) {
            let (px, py) = (p.0 - ax, p.1 - ay);
            let t = if l2 > 1e-18 { (px * dx + py * dy) / l2 } else { 0.0 };
            let d2 = if t <= 0.0 {
                px * px + py * py
            } else if t >= 1.0 {
                sq(px - dx) + sq(py - dy)
            } else {
                let c = px * dy - py * dx;
                c * c / l2
            };
            if d2 > worst {
                (worst, at) = (d2, k);
            }
        }
        if worst > t2 {
            keep[at] = true;
            stack.push((a, at));
            stack.push((at, b));
        }
    }
    pts.iter().zip(keep).filter(|p| p.1).map(|p| *p.0).collect()
}

/// Un tracé en droites (`hpgl.write_text`) : ses lignes PU et PD, allégé puis arrondi au pas du traceur (`units` par
/// mm, au pair à égalité) depuis (ox, oy) ; '' : rien à écrire ; None : à faire en Python.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn hpgl_track(pts: &Bound<'_, PyList>, ox: f64, oy: f64, tol: f64, chunk: usize, units: f64)
              -> PyResult<Option<String>> {
    if chunk < 3 || !(ox.abs() < 1e9 && oy.abs() < 1e9 && units.abs() < 1e4) {
        return Ok(None);
    }
    let mut all = Vec::with_capacity(pts.len());
    for p in pts.iter() {
        match point(&p)? {
            Some(p) if p.0.abs() < 1e9 && p.1.abs() < 1e9 => all.push(p),
            _ => return Ok(None),
        }
    }
    let steps = |pts: &[P]| {
        let mut out: Vec<(i64, i64)> = Vec::with_capacity(pts.len());
        for p in pts {
            let r = |v: f64| (v * units).round_ties_even() as i64;
            let q = (r(p.0 - ox), r(p.1 - oy));
            if out.last() != Some(&q) {
                out.push(q);
            }
        }
        out
    };
    let light = if all.len() > chunk {
        let mut out: Vec<P> = Vec::new();
        for a in (0..all.len() - 1).step_by(chunk - 1) {
            let part = thin(&all[a..(a + chunk).min(all.len())], tol);
            out.extend_from_slice(if out.is_empty() { &part } else { &part[1..] });
        }
        out
    } else {
        thin(&all, tol)
    };
    let mut ints = steps(&light);
    if ints.len() < 2 {
        ints = steps(&all);
    }
    if ints.len() < 2 {
        return Ok(Some(String::new()));
    }
    let mut out = Vec::with_capacity(12 * ints.len());
    for (i, q) in ints.iter().enumerate() {
        out.extend_from_slice(match i { 0 => b"PU", 1 => b"PD", _ => b"," });
        for (v, end) in [(q.0, &b","[..]), (q.1, if i == 0 { b";\n" } else { b"" })] {
            if v < 0 {
                out.push(b'-');
            }
            put_int(&mut out, v.unsigned_abs());
            out.extend_from_slice(end);
        }
    }
    out.push(b';');
    Ok(text(out))
}

// --- sondes ----------------------------------------------------------------------------------------------------------

/// `f'{v:.4f}'` abrégé (essais) ; None : nombre démesuré ou non fini.
#[pyfunction]
fn flux_num(v: f64) -> Option<String> {
    let mut out = Vec::new();
    put_num(&mut out, v)?;
    text(out)
}

/// acos, sin, cos, atan2(x, 0,5), x ** 2, degrés et radians de `x` : `io/flux_native.py` les compare à ceux de Python.
#[pyfunction]
fn flux_math(x: f64) -> [f64; 7] {
    [x.acos(), x.sin(), x.cos(), x.atan2(0.5), sq(x), x.to_degrees(), x.to_radians()]
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("FLUX_API", FLUX_API)?;
    m.add_class::<FluxKit>()?;
    m.add_class::<Run>()?;
    m.add_class::<PsWords>()?;
    m.add_function(wrap_pyfunction!(pdf_ops, m)?)?;
    m.add_function(wrap_pyfunction!(hpgl_args, m)?)?;
    m.add_function(wrap_pyfunction!(hpgl_track, m)?)?;
    m.add_function(wrap_pyfunction!(flux_num, m)?)?;
    m.add_function(wrap_pyfunction!(flux_math, m)?)?;
    Ok(())
}
