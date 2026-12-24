//! Fichiers de l'application et presse-papiers (`io/fich_native.py`) : les courbes d'un VND et de la copie pour
//! TypeEdit écrites et relues d'un bloc (`io/vnd_write.py`, `io/vnd.py`, `io/te_clip.py`), les tracés d'un .vdz
//! (`io/native.py`).
//!
//! Même résultat que le Python, à l'octet et au bit près : mêmes opérations flottantes, dans le même ordre. Seule la
//! forme ordinaire est traitée : une zone d'une seule courbe, ou une courbe, et ses contours. Tout le reste (coordonnée
//! qui n'est pas un `float`, segment d'une autre classe, nombre non fini, texte hors ASCII, champ inattendu, cas au
//! bord d'un seuil) rend None : l'appelant refait le travail en Python, qui rend ou lève ce qu'il a toujours rendu ou
//! levé.
//!
//! Pas de `unsafe` : les segments sont lus par leurs attributs et créés par les fonctions données par `fich_native.py`.

use crate::gil;
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyFloat, PyList, PyString, PyTuple, PyType};
use std::io::Write;

/// Version de ce module, lue par `io/fich_native.py`.
pub const FICH_API: i32 = 1;
/// Longueur d'un texte (octets) à partir de laquelle le verrou de Python est rendu.
const GIL_MIN: usize = 1 << 20;
const MM_TO_M: f64 = 1.0 / 1000.0;
const M_TO_MM: f64 = 1000.0;
const NODE: u32 = 0x0D;
const CTRL: u32 = 0x0C;
/// Groupes dans des groupes : au-delà, en Python.
const DEPTH: u32 = 64;

type P = (f64, f64);
type Pt = (f64, f64, f64, f64, u32);

#[derive(Clone, Copy)]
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
    fn end(&self) -> P {
        match self {
            Seg::L(_, b) => *b,
            Seg::C(c) => c[3],
            Seg::Q(c, _) => c[2],
        }
    }
}

fn float(o: &Bound<'_, PyAny>) -> Option<f64> {
    o.downcast_exact::<PyFloat>().ok().map(|f| f.value())
}

fn xy(o: &Bound<'_, PyAny>) -> Option<P> {
    let t = o.downcast_exact::<PyTuple>().ok()?;
    if t.len() != 2 {
        return None;
    }
    Some((float(&t.get_item(0).ok()?)?, float(&t.get_item(1).ok()?)?))
}

/// Les classes de segments de `core/geom.py`, et les fonctions qui en créent.
#[pyclass(frozen, module = "vdpathops")]
struct FichKit {
    line: Py<PyType>,
    cubic: Py<PyType>,
    conic: Py<PyType>,
    make: [Py<PyAny>; 3],
}

impl FichKit {
    /// Le segment lu, de coordonnées sous `max` ; None : à faire en Python.
    fn read(&self, o: &Bound<'_, PyAny>, max: f64) -> Option<Seg> {
        let py = o.py();
        let t = o.get_type();
        let pt = |n: &Bound<'_, PyString>| -> Option<P> {
            let p = xy(&o.getattr(n).ok()?)?;
            (p.0.abs() < max && p.1.abs() < max).then_some(p)
        };
        let (a, b) = (intern!(py, "p0"), intern!(py, "p1"));
        if t.is(&self.line) {
            Some(Seg::L(pt(a)?, pt(b)?))
        } else if t.is(&self.cubic) {
            Some(Seg::C([pt(a)?, pt(b)?, pt(intern!(py, "p2"))?, pt(intern!(py, "p3"))?]))
        } else if t.is(&self.conic) {
            let w = float(&o.getattr(intern!(py, "w")).ok()?)?;
            (w.abs() < max).then_some(Seg::Q([pt(a)?, pt(b)?, pt(intern!(py, "p2"))?], w))
        } else {
            None
        }
    }

    fn load(&self, segs: &Bound<'_, PyAny>, max: f64) -> Option<Vec<Seg>> {
        let l = segs.downcast_exact::<PyList>().ok()?;
        let mut out = Vec::with_capacity(l.len());
        for s in l.iter() {
            out.push(self.read(&s, max)?);
        }
        Some(out)
    }

    /// La liste des segments Python ; le départ d'un segment est le point d'arrivée du précédent s'il est le même.
    fn build<'py>(&self, py: Python<'py>, segs: impl Iterator<Item = Seg>) -> PyResult<Bound<'py, PyList>> {
        let out = PyList::empty(py);
        let mut last: Option<(P, Bound<'py, PyAny>)> = None;
        let new = |p: P| -> PyResult<Bound<'py, PyAny>> { Ok(p.into_pyobject(py)?.into_any()) };
        for s in segs {
            let p0 = s.start();
            let a = match last.take() {
                Some((p, o)) if p.0.to_bits() == p0.0.to_bits() && p.1.to_bits() == p0.1.to_bits() => o,
                _ => new(p0)?,
            };
            let z = new(s.end())?;
            let o = match s {
                Seg::L(..) => self.make[0].bind(py).call1((a, z.clone()))?,
                Seg::C(c) => self.make[1].bind(py).call1((a, new(c[1])?, new(c[2])?, z.clone()))?,
                Seg::Q(c, w) => self.make[2].bind(py).call1((a, new(c[1])?, z.clone(), w))?,
            };
            out.append(o)?;
            last = Some((s.end(), z));
        }
        Ok(out)
    }
}

/// `math.dist(p, q) > 1e-9` ; None : trop près du seuil pour trancher ici.
fn apart(p: P, q: P) -> Option<bool> {
    let (dx, dy) = (p.0 - q.0, p.1 - q.1);
    let d2 = dx * dx + dy * dy;
    if d2 > 1.000001e-18 {
        Some(true)
    } else if d2 < 0.999999e-18 {
        Some(false)
    } else {
        None
    }
}

/// `vnd_write.contour_points`
fn points(segs: &[Seg], closed: bool, out: &mut Vec<Pt>) -> Option<()> {
    let (first, last) = (segs.first()?, segs.last()?);
    let node = |p: P| (p.0 * MM_TO_M, p.1 * MM_TO_M, 0.0, 1.0, NODE);
    let ctrl = |p: P, w: f64| (p.0 * MM_TO_M * w, p.1 * MM_TO_M * w, 0.0, w, CTRL);
    if !closed {
        out.push(node(first.start()));
    }
    for s in segs {
        match s {
            Seg::L(..) => {}
            Seg::Q(c, w) => out.push(ctrl(c[1], *w)),
            Seg::C(c) => {
                out.push(ctrl(c[1], 1.0));
                out.push(ctrl(c[2], 1.0));
            }
        }
        out.push(node(s.end()));
    }
    if closed && apart(last.end(), first.start())? {
        out.push(node(first.start()));
    }
    Some(())
}

const GL3: [P; 3] =
    [(0.1127016653792583, 0.2777777777777778), (0.5, 0.4444444444444444), (0.8872983346207417, 0.2777777777777778)];
const GL10: [P; 10] = [
    (-0.9739065285171717, 0.0666713443086881), (-0.8650633666889845, 0.1494513491505806),
    (-0.6794095682990244, 0.2190863625159820), (-0.4333953941292472, 0.2692667193099963),
    (-0.1488743389816312, 0.2955242247147529), (0.1488743389816312, 0.2955242247147529),
    (0.4333953941292472, 0.2692667193099963), (0.6794095682990244, 0.2190863625159820),
    (0.8650633666889845, 0.1494513491505806), (0.9739065285171717, 0.0666713443086881)];

/// `vnd_write.fast_signed_area`
fn area(segs: &[Seg]) -> Option<f64> {
    let mut s = 0.0f64;
    for seg in segs {
        match seg {
            Seg::L((x0, y0), (x1, y1)) => s += x0 * y1 - x1 * y0,
            Seg::C([(x0, y0), (x1, y1), (x2, y2), (x3, y3)]) => {
                for (t, w) in GL3 {
                    let u = 1.0 - t;
                    let (b0, b1, b2, b3) = (u * u * u, 3.0 * u * u * t, 3.0 * u * t * t, t * t * t);
                    let x = b0 * x0 + b1 * x1 + b2 * x2 + b3 * x3;
                    let y = b0 * y0 + b1 * y1 + b2 * y2 + b3 * y3;
                    let (d0, d1, d2) = (3.0 * u * u, 6.0 * u * t, 3.0 * t * t);
                    let dx = d0 * (x1 - x0) + d1 * (x2 - x1) + d2 * (x3 - x2);
                    let dy = d0 * (y1 - y0) + d1 * (y2 - y1) + d2 * (y3 - y2);
                    s += w * (x * dy - y * dx);
                }
            }
            Seg::Q([p0, p1, p2], wc) => {
                for (gx, gw) in GL10 {
                    let (t, w) = (0.5 * (1.0 + gx), 0.5 * gw);
                    let u = 1.0 - t;
                    let (a0, a1, a2) = (u * u, 2.0 * u * t * wc, t * t);
                    let den = a0 + a1 + a2;
                    let nx = a0 * p0.0 + a1 * p1.0 + a2 * p2.0;
                    let ny = a0 * p0.1 + a1 * p1.1 + a2 * p2.1;
                    let (x, y) = (nx / den, ny / den);
                    let (da0, da1, da2) = (-2.0 * u, 2.0 * wc * (u - t), 2.0 * t);
                    let dden = da0 + da1 + da2;
                    let dnx = da0 * p0.0 + da1 * p1.0 + da2 * p2.0;
                    let dny = da0 * p0.1 + da1 * p1.1 + da2 * p2.1;
                    let dx = (dnx * den - nx * dden) / (den * den);
                    let dy = (dny * den - ny * dden) / (den * den);
                    s += w * (x * dy - y * dx);
                }
            }
        }
    }
    let ((xe, ye), (xs, ys)) = (segs.last()?.end(), segs.first()?.start());
    s += xe * ys - xs * ye;
    let a = s / 2.0;
    a.is_finite().then_some(a)
}

/// `vnd_write._contour_type` quand le sens est net ; None sinon.
fn kind(segs: &[Seg], closed: bool, bb: &[f64; 4]) -> Option<i32> {
    if !closed {
        return Some(0);
    }
    let a = area(segs)?;
    let (w, h) = (bb[2] - bb[0], bb[3] - bb[1]);
    if a.abs() > 1.000001e-9 * (w * w + h * h) {
        Some(if a >= 0.0 { 1 } else { 2 })
    } else {
        None
    }
}

struct Out(Vec<u8>);

impl Out {
    fn u32(&mut self, v: u32) {
        self.0.extend_from_slice(&v.to_le_bytes());
    }
    fn f64(&mut self, v: f64) {
        self.0.extend_from_slice(&v.to_le_bytes());
    }
    fn string(&mut self, s: &[u8]) {
        self.u32(s.len() as u32);
        self.0.extend_from_slice(s);
    }
    /// En-tête `CObDao` d'un objet neuf (`vnd_write._obdao_fields`, `w_obdao`), et la version de sa liste.
    fn dao(&mut self, bbox: &[f64; 6], guid: &[u8], name: Option<&[u8]>) -> Option<()> {
        for v in bbox {
            self.f64(*v);
        }
        for v in [0x0100_1000, 9, 1, 0, 1, 1, 2] {
            self.u32(v);
        }
        // uuid.uuid4().bytes_le, des 16 octets tirés au sort
        let mut g: [u8; 16] = guid.try_into().ok()?;
        g[6] = (g[6] & 0x0f) | 0x40;
        g[8] = (g[8] & 0x3f) | 0x80;
        g[0..4].reverse();
        g[4..6].reverse();
        g[6..8].reverse();
        self.0.extend_from_slice(&g);
        self.u32(1);
        self.string(b"OBJETINFOS_CLASSNAME");
        self.string(b"CObDao");
        self.0.extend_from_slice(&u64::from(name.is_some()).to_le_bytes());
        if let Some(n) = name {
            self.string(b"NAME");
            self.string(n);
        }
        self.u32(0);
        Some(())
    }
}

fn metres(b: &[f64; 4]) -> [f64; 6] {
    [b[0] * MM_TO_M, b[1] * MM_TO_M, 0.0, b[2] * MM_TO_M, b[3] * MM_TO_M, 0.0]
}

#[pymethods]
impl FichKit {
    #[new]
    fn new(line: Py<PyType>, cubic: Py<PyType>, conic: Py<PyType>, make: [Py<PyAny>; 3]) -> FichKit {
        FichKit { line, cubic, conic, make }
    }

    /// `vnd_write._contour_ok` des contours ; None : à faire en Python.
    fn ok(&self, contours: Vec<Bound<'_, PyAny>>) -> Option<bool> {
        for segs in contours {
            for s in segs.downcast_exact::<PyList>().ok()?.iter() {
                if let Seg::Q(_, w) = self.read(&s, 1e9)? {
                    if w <= 0.0 {
                        return Some(false);
                    }
                }
            }
        }
        Some(true)
    }

    /// Une courbe neuve (`vnd_write._courbe`), sans son étiquette. `bbox` : sa boîte (mm) ; `guids` : 16 octets tirés
    /// au sort pour elle puis pour chacun de ses contours ; `contours` : [(segments, fermé, boîte en mm, propriétés
    /// écrites)] ; `tags` : étiquettes des contours et des propriétés.
    #[allow(clippy::too_many_arguments, clippy::type_complexity)]
    #[pyo3(signature = (bbox, guids, name, trailer, contours, tags))]
    fn courbe<'py>(&self, py: Python<'py>, bbox: [f64; 4], guids: &[u8], name: Option<&[u8]>, trailer: &[u8],
                   contours: Vec<(Bound<'py, PyAny>, bool, [f64; 4], Bound<'py, PyBytes>)>, tags: (u16, u16))
                   -> Option<Bound<'py, PyBytes>> {
        let mut o = Out(Vec::with_capacity(600 + 600 * contours.len()));
        let mut ids = guids.chunks_exact(16);
        o.dao(&metres(&bbox), ids.next()?, name)?;
        o.u32(3);
        o.u32(contours.len() as u32);
        let mut pts = Vec::new();
        for (segs, closed, bb, ext) in &contours {
            let segs = self.load(segs, 1e9)?;
            pts.clear();
            points(&segs, *closed, &mut pts)?;
            o.0.extend_from_slice(&tags.0.to_le_bytes());
            o.dao(&metres(bb), ids.next()?, None)?;
            o.0.extend_from_slice(&kind(&segs, *closed, bb)?.to_le_bytes());
            o.u32(u32::try_from(pts.len()).ok()?);
            o.0.reserve(36 * pts.len());
            for p in &pts {
                for v in [p.0, p.1, p.2, p.3] {
                    o.f64(v);
                }
                o.u32(p.4);
            }
            o.0.extend_from_slice(&tags.1.to_le_bytes());
            o.0.extend_from_slice(ext.as_bytes());
        }
        o.0.extend_from_slice(trailer);
        Some(PyBytes::new(py, &o.0))
    }

    /// Le début d'une zone neuve qui n'a qu'un objet, sans son étiquette. `bbox` : en mètres, avec z.
    fn zone<'py>(&self, py: Python<'py>, bbox: [f64; 6], guid: &[u8]) -> Option<Bound<'py, PyBytes>> {
        let mut o = Out(Vec::with_capacity(160));
        o.dao(&bbox, guid, None)?;
        o.u32(3);
        o.u32(1);
        Some(PyBytes::new(py, &o.0))
    }

    /// Une courbe relue : (guid, nom ou None, fin, [(fermé, segments, propriétés écrites)]) ; None : à faire en Python
    /// (contour sans tracé, coordonnée non finie…). `at` : juste après son étiquette.
    #[allow(clippy::type_complexity)]
    fn read_courbe<'py>(&self, py: Python<'py>, data: &'py [u8], at: usize, idx: (u16, u16))
                        -> PyResult<Option<(String, Option<Bound<'py, PyString>>, Bound<'py, PyBytes>,
                                            Vec<(bool, Bound<'py, PyList>, Bound<'py, PyBytes>)>)>> {
        let mut r = Rd { b: data, p: at };
        let mut contours = Vec::new();
        let Some((dao, _)) = r.courbe(idx, &mut |c| contours.push(c)) else { return Ok(None) };
        if contours.iter().any(|c| !c.finite) {
            return Ok(None);
        }
        let mut out = Vec::with_capacity(contours.len());
        for c in &contours {
            let Some(segs) = segments(&c.points(), c.kind != 0) else { return Ok(None) };
            if segs.is_empty() {
                return Ok(None);
            }
            out.push((c.kind != 0, self.build(py, segs.into_iter())?, PyBytes::new(py, c.ext)));
        }
        let hex = dao.guid.iter().map(|b| format!("{b:02x}")).collect::<String>();
        let name = dao.name.and_then(|n| std::str::from_utf8(n).ok()).map(|n| PyString::new(py, n));
        Ok(Some((hex, name, PyBytes::new(py, &data[r.p - 24..r.p]), out)))
    }

    /// `vnd_write._same_points` pour chaque contour : la courbe relue en `at` et celle de `contours` [(segments,
    /// fermé)] sont-elles la même ? Vrai : oui, toutes ; faux ou None : à voir en Python.
    fn same(&self, data: &[u8], at: usize, idx: (u16, u16), contours: Vec<(Bound<'_, PyAny>, bool)>) -> Option<bool> {
        let mut r = Rd { b: data, p: at };
        let mut old = Vec::new();
        r.courbe(idx, &mut |c| old.push(c))?;
        if old.len() != contours.len() || old.iter().any(|c| !c.finite) {
            return None;
        }
        let (mut new, mut back) = (Vec::new(), Vec::new());
        for (c, (segs, closed)) in old.iter().zip(&contours) {
            new.clear();
            points(&self.load(segs, 1e60)?, *closed, &mut new)?;
            let was = c.points();
            if close(&was, &new) {
                continue;
            }
            back.clear();
            points(&segments(&was, c.kind != 0)?, c.kind != 0, &mut back)?;
            if !close(&back, &new) {
                return Some(false);
            }
        }
        Some(true)
    }

    /// Le JSON d'un tracé (`native._path_out`, puis `json.dumps`) ; None : à faire en Python.
    fn json(&self, py: Python<'_>, contours: Vec<(Bound<'_, PyAny>, Bound<'_, PyAny>)>) -> Option<String> {
        let mut all = Vec::with_capacity(contours.len());
        let mut n = 0;
        for (segs, closed) in &contours {
            let closed = closed.downcast_exact::<pyo3::types::PyBool>().ok()?.is_true();
            let l = self.load(segs, f64::INFINITY)?;
            n += l.len();
            all.push((l, closed));
        }
        gil::run(py, n > 1 << 13, || {
            let mut o = String::with_capacity(120 * n + 40 * all.len() + 2);
            o.push('[');
            for (k, (segs, closed)) in all.iter().enumerate() {
                o.push_str(if k > 0 { ",{\"closed\":" } else { "{\"closed\":" });
                o.push_str(if *closed { "true,\"segs\":[" } else { "false,\"segs\":[" });
                for (i, s) in segs.iter().enumerate() {
                    if i > 0 {
                        o.push(',');
                    }
                    match s {
                        Seg::L(a, b) => put(&mut o, 'L', &[*a, *b])?,
                        Seg::C(c) => put(&mut o, 'C', c)?,
                        Seg::Q(c, w) => {
                            put(&mut o, 'Q', c)?;
                            o.push(',');
                            repr(&mut o, *w)?;
                        }
                    }
                    o.push(']');
                }
                o.push_str("]}");
            }
            o.push(']');
            Some(o)
        })
    }

    /// Le tracé `k` de `paths` : [(fermé, segments)].
    fn path<'py>(&self, py: Python<'py>, paths: &VdzPaths, k: usize)
                -> PyResult<Option<Vec<(bool, Bound<'py, PyList>)>>> {
        let Some(p) = paths.paths.get(k) else { return Ok(None) };
        let mut out = Vec::with_capacity(p.len());
        for (closed, segs) in p {
            out.push((*closed, self.build(py, segs.iter().copied())?));
        }
        Ok(Some(out))
    }
}

/// `v` est à égale distance de deux nombres de 15 à 17 chiffres, les plus courts qui le redonnent : Python écrit celui
/// dont le dernier chiffre est pair, Rust toujours le plus grand. Rend l'écriture à exposant de Python quand elle
/// diffère.
fn halfway(v: f64) -> Option<String> {
    // la valeur exacte, impair · 2^-e, a alors 18 chiffres au plus : 5^e < 10^18
    let b = v.to_bits();
    let e = 1075 - ((b >> 52) & 0x7ff) as i64 - (b & ((1 << 52) - 1)).trailing_zeros().min(52) as i64;
    if e > 25 {
        return None;
    }
    let short = format!("{v:e}");
    let (m, x) = short.split_once('e')?;
    let n = m.bytes().filter(u8::is_ascii_digit).count();
    if n < 15 {
        return None;
    }
    let full = format!("{v:.40e}");
    let (f, _) = full.split_once('e')?;
    let cut = f.len() - 41 + n;                      // après le signe, le premier chiffre, le point et n - 1 chiffres
    let (down, rest) = (f.get(..cut)?, f.get(cut..)?);
    if !rest.starts_with('5') || rest[1..].bytes().any(|c| c != b'0') {
        return None;
    }
    if matches!(down.as_bytes().last()?, b'1' | b'3' | b'5' | b'7' | b'9') {
        return None;
    }
    let s = format!("{down}e{x}");
    (s.parse::<f64>() == Ok(v)).then_some(s)
}

/// `repr(v)` de Python.
fn repr(o: &mut String, v: f64) -> Option<()> {
    use std::fmt::Write;
    let a = v.abs();
    if let Some(s) = if a > 0.0 { halfway(v) } else { None } {
        let (m, e) = s.split_once('e')?;
        let e: i32 = e.parse().ok()?;
        if (-4..16).contains(&e) {
            // les mêmes chiffres, à leur place
            let (sign, m) = m.strip_prefix('-').map_or(("", m), |r| ("-", r));
            let d: String = m.chars().filter(char::is_ascii_digit).collect();
            let d = d.trim_end_matches('0');
            o.push_str(sign);
            if e < 0 {
                o.push_str("0.");
                o.extend(std::iter::repeat_n('0', (-e - 1) as usize));
                o.push_str(d);
            } else {
                let k = e as usize + 1;
                let (i, f) = d.split_at(k.min(d.len()));
                o.push_str(i);
                o.extend(std::iter::repeat_n('0', k - i.len()));
                o.push('.');
                o.push_str(if f.is_empty() { "0" } else { f });
            }
            return Some(());
        }
        return write!(o, "{m}e{}{:02}", if e < 0 { '-' } else { '+' }, e.abs()).ok();
    }
    if a == 0.0 || (1e-4..1e16).contains(&a) {
        return write!(o, "{v:?}").ok();
    }
    let s = format!("{v:e}");
    let (m, e) = s.split_once('e')?;
    let e: i32 = e.parse().ok()?;
    write!(o, "{m}e{}{:02}", if e < 0 { '-' } else { '+' }, e.abs()).ok()
}

fn put(o: &mut String, k: char, pts: &[P]) -> Option<()> {
    o.push_str("[\"");
    o.push(k);
    o.push('"');
    for p in pts {
        for v in [p.0, p.1] {
            o.push(',');
            repr(o, v)?;
        }
    }
    Some(())
}

/// `vnd_write._close` de deux listes de points.
fn close(a: &[Pt], b: &[Pt]) -> bool {
    let ok = |x: f64, y: f64| (x - y).abs() <= 1e-12;
    a.len() == b.len()
        && a.iter().zip(b).all(|(p, q)| ok(p.0, q.0) && ok(p.1, q.1) && ok(p.2, q.2) && ok(p.3, q.3) && p.4 == q.4)
}

/// `vnd.contour_segments` ; None : coordonnée calculée non finie.
fn segments(pts: &[Pt], closed: bool) -> Option<Vec<Seg>> {
    let n = pts.len();
    if n < 2 {
        return Some(Vec::new());
    }
    let mut seq: Vec<Pt> = Vec::with_capacity(n + 1);
    if closed {
        let Some(last) = pts.iter().rposition(|p| p.4 & 1 == 1) else { return Some(Vec::new()) };
        seq.extend_from_slice(&pts[last..]);
        seq.extend_from_slice(&pts[..last]);
        seq.push(seq[0]);
    } else {
        seq.extend_from_slice(pts);
    }
    let plain = |w: f64| w > 1e-15 || w < -1e-15;
    let mut at = Vec::with_capacity(seq.len());
    for (x, y, _z, w, _f) in &seq {
        let p = if plain(*w) { (x / w * M_TO_MM, y / w * M_TO_MM) } else { (x * M_TO_MM, y * M_TO_MM) };
        if !(p.0.is_finite() && p.1.is_finite()) {
            return None;
        }
        at.push(p);
    }
    let mut out = Vec::with_capacity(seq.len());
    let (mut start, mut c0, mut nc) = (at[0], 0, 0);
    for j in 1..seq.len() {
        if seq[j].4 & 1 == 0 {
            if nc == 0 {
                c0 = j;
            }
            nc += 1;
            continue;
        }
        let end = at[j];
        match nc {
            0 => {
                let (dx, dy) = (end.0 - start.0, end.1 - start.1);
                if dx * dx + dy * dy > 1e-18 {
                    out.push(Seg::L(start, end));
                }
            }
            1 => {
                let w = seq[c0].3;
                out.push(Seg::Q([start, at[c0], end], if plain(w) { w } else { 1.0 }));
            }
            2 => out.push(Seg::C([start, at[c0], at[c0 + 1], end])),
            _ => {
                let mut prev = start;
                for p in &at[c0..c0 + nc] {
                    out.push(Seg::L(prev, *p));
                    prev = *p;
                }
                out.push(Seg::L(prev, end));
            }
        }
        start = end;
        nc = 0;
    }
    Some(out)
}

// --- relecture de l'archive MFC : la forme ordinaire seulement -------------------------------------------------------

struct Dao<'a> {
    guid: &'a [u8],
    name: Option<&'a [u8]>,
    version: u32,
}

struct Contour<'a> {
    kind: i32,
    raw: &'a [u8],
    finite: bool,
    ext: &'a [u8],
}

fn f64_at(b: &[u8], p: usize) -> f64 {
    b.get(p..p + 8).and_then(|s| s.try_into().ok()).map_or(f64::NAN, f64::from_le_bytes)
}

impl Contour<'_> {
    fn points(&self) -> Vec<Pt> {
        self.raw.chunks_exact(36)
            .map(|c| (f64_at(c, 0), f64_at(c, 8), f64_at(c, 16), f64_at(c, 24),
                      c[32..36].try_into().map_or(0, u32::from_le_bytes)))
            .collect()
    }
}

struct Rd<'a> {
    b: &'a [u8],
    p: usize,
}

impl<'a> Rd<'a> {
    fn raw(&mut self, n: usize) -> Option<&'a [u8]> {
        let s = self.b.get(self.p..self.p.checked_add(n)?)?;
        self.p += n;
        Some(s)
    }
    fn u16(&mut self) -> Option<u16> {
        Some(u16::from_le_bytes(self.raw(2)?.try_into().ok()?))
    }
    fn u32(&mut self) -> Option<u32> {
        Some(u32::from_le_bytes(self.raw(4)?.try_into().ok()?))
    }
    fn is(&mut self, v: u32) -> Option<()> {
        (self.u32()? == v).then_some(())
    }
    /// Une chaîne ASCII, relue et réécrite telle quelle : `std_string` (longueur sur 32 bits) ou `CString` courte.
    fn string(&mut self, wide: bool) -> Option<&'a [u8]> {
        let n = if wide { self.raw(1)?[0] as usize } else { self.u32()? as usize };
        if n >= 0xFF {
            return None;
        }
        let s = self.raw(n)?;
        s.is_ascii().then_some(s)
    }
    /// En-tête `CObDao` : versions 9 (TypeEdit 13) et 10 (TypeEdit 14 et 15).
    fn dao(&mut self) -> Option<Dao<'a>> {
        self.raw(48)?;
        if self.u32()? & !1 != 0x0100_1000 {
            return None;
        }
        let version = self.u32()?;
        if version != 9 && version != 10 {
            return None;
        }
        self.raw(16)?;
        let wide = version == 10;
        self.is(if wide { 3 } else { 2 })?;
        let guid = self.raw(16)?;
        let mut names: [&[u8]; 8] = [&[]; 8];
        let n = self.u32()? as usize;
        for k in 0..n {
            let key = self.string(wide)?;
            if k >= 8 || names[..k].contains(&key) {
                return None;
            }
            names[k] = key;
            self.string(wide)?;
        }
        let (n, high) = (self.u32()? as usize, self.u32()?);
        if high != 0 {
            return None;
        }
        let mut name = None;
        for k in 0..n {
            let key = self.string(wide)?;
            if k >= 8 || names[..k].contains(&key) {
                return None;
            }
            names[k] = key;
            let v = self.string(wide)?;
            if key == b"NAME" {
                name = Some(v);
            }
        }
        self.is(0)?;
        Some(Dao { guid, name, version })
    }

    /// `CPropertyExtend`, version 5, sans zone.
    fn ext(&mut self) -> Option<&'a [u8]> {
        let p = self.p;
        self.is(5)?;
        self.raw(8 + 4 + 4 + 4 + 16)?;
        let n = self.u32()? as usize;
        if n > 1 << 16 {
            return None;
        }
        self.raw(4 * n + 4 + 4 + 8)?;
        let n = self.u32()? as usize;
        if n > 1 << 16 {
            return None;
        }
        self.raw(8 * n + 32)?;
        for _ in 0..2 {
            let n = self.u32()? as usize;
            if n > 1 << 16 || !self.raw(n)?.is_ascii() {
                return None;
            }
            self.is(0)?;
        }
        self.b.get(p..self.p)
    }

    /// Une courbe, après son étiquette ; `idx` : indices des classes `CContour` et `CPropertyExtend`. Rend son en-tête
    /// et la version commune à tous ses objets.
    fn courbe(&mut self, idx: (u16, u16), each: &mut dyn FnMut(Contour<'a>)) -> Option<(Dao<'a>, usize)> {
        let dao = self.dao()?;
        self.u32()?;
        let n = self.u32()? as usize;
        for _ in 0..n {
            if self.u16()? != 0x8000 | idx.0 || self.dao()?.version != dao.version {
                return None;
            }
            let kind = self.u32()? as i32;
            let np = self.u32()? as usize;
            if np > 10_000_000 {
                return None;
            }
            let raw = self.raw(36 * np)?;
            let finite = raw.chunks_exact(36).all(|c| (0..4).all(|k| f64_at(c, 8 * k).is_finite()));
            if self.u16()? != 0x8000 | idx.1 {
                return None;
            }
            each(Contour { kind, raw, finite, ext: self.ext()? });
        }
        self.raw(24)?;
        Some((dao, n))
    }
}

/// Une zone d'une seule courbe (`courbe` : l'indice de la classe `CCourbe`) ou une courbe (`courbe` None), lue sans
/// rien garder : (fin, étiquette de la courbe, nombre de contours, tout est fini, version, nom de la zone) ; None :
/// forme inattendue.
#[pyfunction]
#[pyo3(signature = (data, at, courbe, idx))]
#[allow(clippy::type_complexity)]
fn fich_scan(data: &[u8], at: usize, courbe: Option<u16>, idx: (u16, u16))
             -> Option<(usize, usize, usize, bool, u32, Option<&str>)> {
    let mut r = Rd { b: data, p: at };
    let (mut version, mut name) = (None, None);
    let mut tag = at;
    if let Some(c) = courbe {
        let zone = r.dao()?;
        version = Some(zone.version);
        name = zone.name.and_then(|n| std::str::from_utf8(n).ok());
        r.u32()?;
        r.is(1)?;
        tag = r.p;
        if r.u16()? != 0x8000 | c {
            return None;
        }
    }
    let mut finite = true;
    let (dao, n) = r.courbe(idx, &mut |c| finite &= c.finite)?;
    if version.is_some_and(|v| v != dao.version) {
        return None;
    }
    Some((r.p, tag, n, finite, dao.version, name))
}

/// Pixels noircis par une ligne brisée (`vnd_write.ink_pixels_by_leaf`) : `out[py·W + px]` mis à 1.
#[pyfunction]
fn fich_ink<'py>(py: Python<'py>, lines: Vec<Vec<P>>, s: f64, ox: f64, oy: f64, w: usize, h: usize)
                 -> Option<Bound<'py, PyBytes>> {
    if w > 4096 || h > 4096 {
        return None;
    }
    let mut out = vec![0u8; w * h];
    for l in &lines {
        for q in l.windows(2) {
            let ((ax, ay), (bx, by)) = (q[0], q[1]);
            if !(ax + ay + bx + by).is_finite() {
                continue;
            }
            let (dx, dy) = ((bx - ax).abs(), (by - ay).abs());
            let n = (if dy > dx { dy } else { dx }) * s;
            if !(n < 1e7) {
                return None;
            }
            let n = n as u32 + 1;
            for k in 0..=n {
                let t = f64::from(k) / f64::from(n);
                let px = ox + (ax + (bx - ax) * t) * s;
                let py = oy + (ay + (by - ay) * t) * s;
                // int() de Python coupe vers zéro : ]-1 ; 0[ donne le pixel 0
                if px > -1.0 && px < w as f64 && py > -1.0 && py < h as f64 {
                    out[py as usize * w + px as usize] = 1;
                }
            }
        }
    }
    Some(PyBytes::new(py, &out))
}

// --- .vdz : les tracés sortis du JSON --------------------------------------------------------------------------------

type Traced = Vec<(bool, Vec<Seg>)>;

/// Les tracés d'un document, dans l'ordre où `fich_vdz_split` les a sortis du JSON.
#[pyclass(frozen, module = "vdpathops")]
struct VdzPaths {
    paths: Vec<Traced>,
}

#[pymethods]
impl VdzPaths {
    fn __len__(&self) -> usize {
        self.paths.len()
    }
}

struct Js<'a> {
    b: &'a [u8],
    p: usize,
    /// déjà recopié jusque-là
    done: usize,
    out: Vec<u8>,
    paths: Vec<Traced>,
}

#[derive(Clone, Copy, PartialEq)]
enum At {
    Doc,
    Layer,
    Item,
}

impl Js<'_> {
    fn space(&mut self) {
        while matches!(self.b.get(self.p), Some(b' ' | b'\t' | b'\n' | b'\r')) {
            self.p += 1;
        }
    }
    fn next(&mut self) -> Option<u8> {
        self.space();
        self.b.get(self.p).copied()
    }
    fn eat(&mut self, c: u8) -> bool {
        let ok = self.next() == Some(c);
        self.p += usize::from(ok);
        ok
    }
    fn must(&mut self, c: u8) -> Option<()> {
        self.eat(c).then_some(())
    }
    /// Une chaîne, guillemets compris.
    fn text(&mut self) -> Option<&[u8]> {
        self.must(b'"')?;
        let a = self.p - 1;
        loop {
            match self.b.get(self.p)? {
                b'"' => break,
                b'\\' => self.p += 2,
                _ => self.p += 1,
            }
        }
        self.p += 1;
        self.b.get(a..self.p)
    }
    /// Une valeur quelconque, passée sans la lire (Python dira si elle est mal formée).
    fn skip(&mut self) -> Option<()> {
        let mut depth = 0usize;
        loop {
            match self.next()? {
                b'"' => {
                    self.text()?;
                }
                b'{' | b'[' => {
                    depth += 1;
                    self.p += 1;
                    continue;
                }
                b'}' | b']' => {
                    depth = depth.checked_sub(1)?;
                    self.p += 1;
                }
                b',' | b':' => {
                    if depth == 0 {
                        return None;
                    }
                    self.p += 1;
                    continue;
                }
                _ => {
                    while !matches!(self.b.get(self.p),
                                    None | Some(b',' | b':' | b'}' | b']' | b' ' | b'\t' | b'\n' | b'\r')) {
                        self.p += 1;
                    }
                }
            }
            if depth == 0 {
                return Some(());
            }
        }
    }

    fn list(&mut self, at: At, depth: u32) -> Option<()> {
        self.must(b'[')?;
        if self.eat(b']') {
            return Some(());
        }
        loop {
            self.object(at, depth)?;
            if !self.eat(b',') {
                return self.must(b']');
            }
        }
    }

    fn object(&mut self, at: At, depth: u32) -> Option<()> {
        if depth > DEPTH {
            return None;
        }
        self.must(b'{')?;
        if self.eat(b'}') {
            return Some(());
        }
        loop {
            self.space();
            let key = self.text()?;
            if key.contains(&b'\\') {
                return None;
            }
            let (list, path) = match (at, key) {
                (At::Doc, b"\"layers\"") => (Some(At::Layer), false),
                (At::Layer, b"\"items\"") | (At::Item, b"\"children\"") => (Some(At::Item), false),
                (At::Item, b"\"path\"" | b"\"outline\"") => (None, true),
                _ => (None, false),
            };
            self.must(b':')?;
            let c = self.next()?;
            if path && c != b'n' {
                // un numéro prend la place du tracé : tout autre chose qu'une liste ou null y serait pris pour lui
                if c != b'[' {
                    return None;
                }
                let a = self.p;
                match self.path() {
                    Some(t) => {
                        self.out.extend_from_slice(&self.b[self.done..a]);
                        write!(self.out, "{}", self.paths.len()).ok()?;
                        self.done = self.p;
                        self.paths.push(t);
                    }
                    None => {
                        self.p = a;
                        self.skip()?;
                    }
                }
            } else if let (Some(l), b'[') = (list, c) {
                self.list(l, depth + 1)?;
            } else {
                self.skip()?;
            }
            if !self.eat(b',') {
                return self.must(b'}');
            }
        }
    }

    /// Un nombre à virgule ou à exposant, tel que `json` l'écrit ; un entier (resté entier en Python) : None.
    fn number(&mut self) -> Option<f64> {
        self.space();
        let a = self.p;
        let digits = |p: &mut usize| {
            let q = *p;
            while self.b.get(*p).is_some_and(u8::is_ascii_digit) {
                *p += 1;
            }
            *p - q
        };
        let mut p = a + usize::from(self.b.get(a) == Some(&b'-'));
        let zero = self.b.get(p) == Some(&b'0');
        let n = digits(&mut p);
        if n == 0 || (zero && n > 1) {
            return None;
        }
        let mut real = false;
        if self.b.get(p) == Some(&b'.') {
            p += 1;
            real = true;
            if digits(&mut p) == 0 {
                return None;
            }
        }
        if matches!(self.b.get(p), Some(b'e' | b'E')) {
            p += 1;
            real = true;
            p += usize::from(matches!(self.b.get(p), Some(b'+' | b'-')));
            if digits(&mut p) == 0 {
                return None;
            }
        }
        if !real {
            return None;
        }
        let v: f64 = std::str::from_utf8(self.b.get(a..p)?).ok()?.parse().ok()?;
        self.p = p;
        v.is_finite().then_some(v)
    }

    fn segment(&mut self) -> Option<Seg> {
        self.must(b'[')?;
        let k = match self.text()? {
            b"\"L\"" => 0,
            b"\"C\"" => 1,
            b"\"Q\"" => 2,
            _ => return None,
        };
        let mut v = [0.0; 8];
        let n = [4, 8, 7][k];
        for x in &mut v[..n] {
            self.must(b',')?;
            *x = self.number()?;
        }
        self.must(b']')?;
        Some(match k {
            0 => Seg::L((v[0], v[1]), (v[2], v[3])),
            1 => Seg::C([(v[0], v[1]), (v[2], v[3]), (v[4], v[5]), (v[6], v[7])]),
            _ => Seg::Q([(v[0], v[1]), (v[2], v[3]), (v[4], v[5])], v[6]),
        })
    }

    /// Un tracé écrit par `native._path_out`, à cette forme exactement.
    fn path(&mut self) -> Option<Traced> {
        self.must(b'[')?;
        let mut out = Vec::new();
        if self.eat(b']') {
            return Some(out);
        }
        loop {
            self.must(b'{')?;
            if self.text()? != b"\"closed\"" {
                return None;
            }
            self.must(b':')?;
            self.space();
            let rest = self.b.get(self.p..)?;
            let closed = rest.starts_with(b"true");
            if !closed && !rest.starts_with(b"false") {
                return None;
            }
            self.p += if closed { 4 } else { 5 };
            self.must(b',')?;
            if self.text()? != b"\"segs\"" {
                return None;
            }
            self.must(b':')?;
            self.must(b'[')?;
            let mut segs = Vec::new();
            if !self.eat(b']') {
                loop {
                    segs.push(self.segment()?);
                    if !self.eat(b',') {
                        self.must(b']')?;
                        break;
                    }
                }
            }
            self.must(b'}')?;
            out.push((closed, segs));
            if !self.eat(b',') {
                self.must(b']')?;
                return Some(out);
            }
        }
    }
}

/// Le JSON d'un .vdz sans ses tracés (le numéro de chacun à sa place), et ces tracés. None : à lire en Python.
#[pyfunction]
fn fich_vdz_split<'py>(py: Python<'py>, data: &[u8]) -> Option<(Bound<'py, PyBytes>, VdzPaths)> {
    let js = gil::run(py, data.len() > GIL_MIN, || {
        let mut js = Js { b: data, p: 0, done: 0, out: Vec::new(), paths: Vec::new() };
        js.object(At::Doc, 0)?;
        js.out.extend_from_slice(data.get(js.done..)?);
        Some((js.out, js.paths))
    })?;
    Some((PyBytes::new(py, &js.0), VdzPaths { paths: js.1 }))
}

/// `repr` d'un nombre, comparé à celui de Python par `io/fich_native.py` avant de se servir du reste.
#[pyfunction]
fn fich_repr(v: Vec<f64>) -> Option<Vec<String>> {
    v.into_iter()
        .map(|x| {
            let mut o = String::new();
            repr(&mut o, x)?;
            Some(o)
        })
        .collect()
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("FICH_API", FICH_API)?;
    m.add_class::<FichKit>()?;
    m.add_class::<VdzPaths>()?;
    m.add_function(wrap_pyfunction!(fich_scan, m)?)?;
    m.add_function(wrap_pyfunction!(fich_ink, m)?)?;
    m.add_function(wrap_pyfunction!(fich_vdz_split, m)?)?;
    m.add_function(wrap_pyfunction!(fich_repr, m)?)?;
    Ok(())
}
