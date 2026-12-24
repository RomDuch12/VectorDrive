//! DXF : les entités courantes sans passer par les étiquettes d'ezdxf (`io/dxf_native.py`).
//!
//! Écriture (`dxf_poly`, `dxf_spline`) : le texte d'une LWPOLYLINE ou d'une SPLINE, tel qu'ezdxf l'écrirait.
//!
//! Lecture (`DxfScan`) : LINE, CIRCLE, ARC, LWPOLYLINE, POLYLINE 2D et SPLINE cubique de la section ENTITIES, quand
//! elles n'ont rien que d'ordinaire. Elles sont retirées du texte, chaque suite étant remplacée par un POINT sur un
//! calque de repère : ezdxf lit le reste, et l'ordre du dessin est gardé. Au moindre doute (étiquette inconnue,
//! nombre écrit autrement, écart proche d'un seuil), l'entité reste dans le texte ; un fichier à la structure
//! inhabituelle n'est pas traité du tout (None).
//!
//! Mêmes nombres qu'en Python, au bit près : mêmes opérations dans le même ordre ; lecture des nombres et écriture la
//! plus courte arrondies juste des deux côtés. Les arcs restent calculés par `core/geom.py`.

use crate::gil;
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyFloat, PyList, PyTuple};
use std::collections::{HashMap, HashSet};
use std::fmt::Write;

/// Version de ce module, lue par `io/dxf_native.py`.
pub const DXF_API: i32 = 1;
/// Fichier à partir duquel le verrou de Python est rendu pendant la lecture (octets : quelques ms).
const GIL_MIN: usize = 1 << 20;
/// Segments rendus au plus par appel de `items` : entre deux, les autres fils Python avancent.
const CHUNK: usize = 4096;

type P = (f64, f64);

#[inline]
fn lerp(p: P, q: P, t: f64) -> P {
    (p.0 + (q.0 - p.0) * t, p.1 + (q.1 - p.1) * t)
}

/// `math.hypot(q − p) < tol` ; None : trop près du seuil pour le dire sans `math.hypot`.
#[inline]
fn nearer(p: P, q: P, tol: f64) -> Option<bool> {
    let (dx, dy) = (q.0 - p.0, q.1 - p.1);
    let (d2, t2) = (dx * dx + dy * dy, tol * tol);
    if d2 < t2 * (1.0 - 1e-9) {
        Some(true)
    } else if d2 > t2 * (1.0 + 1e-9) {
        Some(false)
    } else {
        None
    }
}

// --- écriture --------------------------------------------------------------------------------------------------------

/// `v`, dont les chiffres les plus courts sont `short` (`{:e}`), peut-il être juste au milieu de deux écritures aussi
/// courtes ? (Python prend alors la paire, Rust la plus grande ; il faut 16 chiffres ou plus.)
fn midway(v: f64, short: &str) -> bool {
    let (body, exp) = short.split_once('e').unwrap_or((short, "0"));
    let digits = body.bytes().filter(u8::is_ascii_digit).count() as i32;
    if digits < 16 {
        return false;
    }
    let (bits, exp) = (v.to_bits(), exp.parse::<i32>().unwrap_or(0));
    let e = ((bits >> 52) & 0x7ff) as i32;
    let (m, e) = if e == 0 { (bits << 12 >> 12, -1074) } else { ((bits << 12 >> 12) | 1 << 52, e - 1075) };
    let places = -(e + m.trailing_zeros() as i32);       // décimales de la valeur exacte
    places <= 0 || places == digits - exp
}

/// `repr` d'un `float` fini : les chiffres les plus courts, à la manière de Python.
fn put(out: &mut String, v: f64, tmp: &mut String) {
    tmp.clear();
    let _ = write!(tmp, "{:e}", v);
    if midway(v, tmp) {
        let digits = tmp.split('e').next().unwrap_or("").bytes().filter(u8::is_ascii_digit).count();
        let even = format!("{:.*e}", digits - 1, v);     // la valeur exacte arrondie, au pair
        if even.parse() == Ok(v) {
            *tmp = even;
        }
    }
    let (body, exp) = tmp.split_once('e').unwrap_or((tmp.as_str(), "0"));
    let exp: i32 = exp.parse().unwrap_or(0);
    let body = match body.strip_prefix('-') {
        Some(b) => {
            out.push('-');
            b
        }
        None => body,
    };
    if !(-4..16).contains(&exp) {
        out.push_str(body);
        out.push_str(if exp < 0 { "e-" } else { "e+" });
        let _ = write!(out, "{:02}", exp.abs());
        return;
    }
    let mut digits = body.bytes().filter(|b| *b != b'.').map(char::from);
    if exp < 0 {
        out.push_str("0.");
        for _ in 1..-exp {
            out.push('0');
        }
        out.extend(digits);
        return;
    }
    for _ in 0..=exp {
        out.push(digits.next().unwrap_or('0'));
    }
    out.push('.');
    match digits.next() {
        Some(c) => {
            out.push(c);
            out.extend(digits);
        }
        None => out.push('0'),
    }
}

fn xy(o: &Bound<'_, PyAny>) -> Option<P> {
    let t = o.downcast_exact::<PyTuple>().ok()?;
    if t.len() != 2 {
        return None;
    }
    let one = |i: usize| -> Option<f64> {
        let v = t.get_item(i).ok()?;
        let v = v.downcast::<PyFloat>().ok()?.value();
        // (au-delà, un calcul intermédiaire pourrait déborder)
        if v.abs() < 1e300 { Some(v) } else { None }
    };
    Some((one(0)?, one(1)?))
}

enum Kind {
    Line(P, P),
    Cubic([P; 4]),
}

/// Le segment, s'il est droit ou cubique (`RunCubic` compris) et ses coordonnées des `float` finis ; une conique de
/// poids 1 (Bézier quadratique) est rendue en sa cubique exacte, comme `Conic.to_cubics`.
fn segment(s: &Bound<'_, PyAny>, line: &Bound<'_, PyAny>, cubic: &Bound<'_, PyAny>, conic: &Bound<'_, PyAny>)
           -> PyResult<Option<Kind>> {
    let py = s.py();
    let t = s.get_type();
    if t.is(line) {
        let (a, b) = (s.getattr(intern!(py, "p0"))?, s.getattr(intern!(py, "p1"))?);
        return Ok(xy(&a).zip(xy(&b)).map(|(a, b)| Kind::Line(a, b)));
    }
    if t.is(conic) {
        let w: f64 = s.getattr(intern!(py, "w"))?.extract()?;
        let (a, b, c) = (s.getattr(intern!(py, "p0"))?, s.getattr(intern!(py, "p1"))?, s.getattr(intern!(py, "p2"))?);
        return Ok(match (xy(&a), xy(&b), xy(&c)) {
            (Some(a), Some(b), Some(c)) if (w - 1.0).abs() < 1e-12 => {
                Some(Kind::Cubic([a, lerp(a, b, 2.0 / 3.0), lerp(c, b, 2.0 / 3.0), c]))
            }
            _ => None,
        });
    }
    if !t.is(cubic) && !s.is_instance(cubic)? {
        return Ok(None);
    }
    let mut c = [(0.0, 0.0); 4];
    for (p, k) in c.iter_mut().zip([intern!(py, "p0"), intern!(py, "p1"), intern!(py, "p2"), intern!(py, "p3")]) {
        match xy(&s.getattr(k)?) {
            Some(v) => *p = v,
            None => return Ok(None),
        }
    }
    Ok(Some(Kind::Cubic(c)))
}

/// Une LWPOLYLINE (sa classe propre, après les étiquettes communes) : les points de départ des segments `segs` et leurs
/// courbures `bulges` (None : que des droites) ; None : à faire par ezdxf.
#[pyfunction]
#[pyo3(signature = (segs, closed, bulges))]
fn dxf_poly(segs: &Bound<'_, PyList>, closed: bool, bulges: Option<Vec<f64>>) -> PyResult<Option<String>> {
    let (py, n) = (segs.py(), segs.len());
    if n == 0 || bulges.as_ref().is_some_and(|b| b.len() != n || b.iter().any(|v| !v.is_finite())) {
        return Ok(None);
    }
    let mut pts: Vec<(P, f64)> = Vec::with_capacity(n + 1);
    let mut last = (0.0, 0.0);
    for (i, s) in segs.iter().enumerate() {
        let a = s.getattr(intern!(py, "start"))?;
        match xy(&a) {
            Some(a) => pts.push((a, bulges.as_ref().map_or(0.0, |b| b[i]))),
            None => return Ok(None),
        }
        if i + 1 == n {
            match xy(&s.getattr(intern!(py, "end"))?) {
                Some(b) => last = b,
                None => return Ok(None),
            }
        }
    }
    let back = match nearer(pts[0].0, last, 1e-6) {
        Some(v) => v,
        None => return Ok(None),
    };
    if !(closed && back) {
        pts.push((last, 0.0)); // fermé sans revenir au départ : le dernier trait est celui de la fermeture
    }
    let (mut out, mut tmp) = (String::with_capacity(64 + pts.len() * 60), String::new());
    let _ = write!(out, "100\nAcDbPolyline\n 90\n{}\n 70\n{}\n", pts.len(), closed as u8);
    for ((x, y), b) in pts {
        out.push_str(" 10\n");
        put(&mut out, x, &mut tmp);
        out.push_str("\n 20\n");
        put(&mut out, y, &mut tmp);
        if b != 0.0 {
            out.push_str("\n 42\n");
            put(&mut out, b, &mut tmp);
        }
        out.push('\n');
    }
    Ok(Some(out))
}

/// Une SPLINE cubique, un morceau de Bézier par segment de `segs` (droites, cubiques, quadratiques) ;
/// None : à faire par ezdxf.
#[pyfunction]
fn dxf_spline(segs: &Bound<'_, PyList>, closed: bool, line: &Bound<'_, PyAny>, cubic: &Bound<'_, PyAny>,
              conic: &Bound<'_, PyAny>) -> PyResult<Option<String>> {
    let mut c: Vec<[P; 4]> = Vec::with_capacity(segs.len() + 1);
    let straight = |a: P, b: P| [a, lerp(a, b, 1.0 / 3.0), lerp(a, b, 2.0 / 3.0), b];
    for s in segs.iter() {
        c.push(match segment(&s, line, cubic, conic)? {
            Some(Kind::Line(a, b)) => straight(a, b),
            Some(Kind::Cubic(q)) => q,
            None => return Ok(None),
        });
    }
    if c.is_empty() {
        return Ok(None);
    }
    if closed {
        let (a, b) = (c[c.len() - 1][3], c[0][0]);
        match nearer(a, b, 1e-9) {
            Some(true) => {}
            Some(false) => c.push(straight(a, b)),
            None => return Ok(None),
        }
    }
    let n = c.len();
    let (mut out, mut tmp) = (String::with_capacity(160 + n * 210), String::new());
    let _ = write!(out, "100\nAcDbSpline\n 70\n{}\n 71\n3\n 72\n{}\n 73\n{}\n 74\n0\n",
                   closed as u8, 3 * n + 5, 3 * n + 1);
    for k in 0..=n {
        for _ in 0..if k == 0 || k == n { 4 } else { 3 } {
            let _ = write!(out, " 40\n{k}.0\n");
        }
    }
    let mut point = |p: P| {
        out.push_str(" 10\n");
        put(&mut out, p.0, &mut tmp);
        out.push_str("\n 20\n");
        put(&mut out, p.1, &mut tmp);
        out.push_str("\n 30\n0.0\n");
    };
    point(c[0][0]);
    for q in &c {
        q[1..].iter().for_each(|p| point(*p));
    }
    Ok(Some(out))
}

/// `repr` de chaque nombre fini (essais).
#[pyfunction]
fn dxf_repr(values: Vec<f64>) -> Vec<String> {
    let mut tmp = String::new();
    values.iter().map(|v| {
        let mut s = String::new();
        put(&mut s, *v, &mut tmp);
        s
    }).collect()
}

// --- lecture : le texte ----------------------------------------------------------------------------------------------

struct Tag<'a> {
    code: i32,
    /// la ligne de valeur, sans sa fin de ligne
    value: &'a [u8],
}

struct Reader<'a> {
    data: &'a [u8],
    pos: usize,
}

impl<'a> Reader<'a> {
    /// La ligne suivante ; Err : un retour chariot isolé (Python y couperait la ligne).
    fn line(&mut self) -> Result<Option<&'a [u8]>, ()> {
        let rest = &self.data[self.pos..];
        if rest.is_empty() {
            return Ok(None);
        }
        let n = rest.iter().position(|b| *b == b'\n');
        self.pos += n.map_or(rest.len(), |n| n + 1);
        let l = &rest[..n.unwrap_or(rest.len())];
        let l = if n.is_some() { l.strip_suffix(b"\r").unwrap_or(l) } else { l };
        if l.contains(&b'\r') { Err(()) } else { Ok(Some(l)) }
    }

    fn tag(&mut self) -> Result<Option<Tag<'a>>, ()> {
        let Some(c) = self.line()? else { return Ok(None) };
        let c = c.trim_ascii();
        if c.is_empty() || c.len() > 4 || !c.iter().all(u8::is_ascii_digit) {
            return Err(());
        }
        let code = c.iter().fold(0, |n, d| n * 10 + (d - b'0') as i32);
        match self.line()? {
            Some(value) => Ok(Some(Tag { code, value })),
            None => Err(()),
        }
    }
}

fn number(v: &[u8]) -> Option<f64> {
    let v = v.trim_ascii();
    if v.is_empty() || v.len() > 60 || !v.iter().all(|b| b.is_ascii_digit() || b"+-.eE".contains(b)) {
        return None;
    }
    let x: f64 = std::str::from_utf8(v).ok()?.parse().ok()?;
    if x.abs() < 1e150 { Some(x) } else { None }
}

fn integer(v: &[u8]) -> Option<i64> {
    let v = v.trim_ascii();
    let d = v.strip_prefix(b"-").unwrap_or(v);
    if d.is_empty() || d.len() > 12 || !d.iter().all(u8::is_ascii_digit) {
        return None;
    }
    std::str::from_utf8(v).ok()?.parse().ok()
}

// --- lecture : les entités -------------------------------------------------------------------------------------------

#[derive(Clone, Copy)]
enum Seg {
    L(P, P),
    C([P; 4]),
    /// départ, arrivée, courbure : `geom.bulge_segment`
    B(P, P, f64),
}

enum Shape {
    /// ses segments (rangés dans `Found.segs`), fermé ; aucun segment : rien au dessin
    Path(usize, usize, bool),
    Circle(P, f64),
    /// centre, rayon, angles de départ et d'arrivée (degrés)
    Arc(P, f64, f64, f64),
}

#[derive(Default)]
struct Common<'a> {
    handle: Option<&'a [u8]>,
    owner: Option<&'a [u8]>,
    layer: Option<&'a [u8]>,
    aci: Option<i64>,
    rgb: Option<i64>,
}

impl<'a> Common<'a> {
    /// Une étiquette de la classe de base (`5`, `330`).
    fn base(&mut self, t: &Tag<'a>) -> Option<()> {
        let to = match t.code {
            5 => &mut self.handle,
            330 => &mut self.owner,
            _ => return None,
        };
        if t.code == 5 {
            let hex = t.value.iter().all(u8::is_ascii_hexdigit) && t.value.iter().any(|b| *b != b'0');
            if t.value.len() > 16 || !hex {
                return None;
            }
        }
        if to.replace(t.value).is_some() { None } else { Some(()) }
    }

    /// Une étiquette commune à toutes les entités (calque, couleur, trait…).
    fn entity(&mut self, t: &Tag<'a>) -> Option<()> {
        match t.code {
            8 if self.layer.is_none() && !t.value.contains(&b'\\') => self.layer = Some(t.value),
            62 if self.aci.is_none() => self.aci = Some(integer(t.value)?),
            420 if self.rgb.is_none() => self.rgb = Some(integer(t.value)?),
            60 | 370 | 440 => {
                integer(t.value)?;
            }
            48 => {
                number(t.value)?;
            }
            6 | 410 => {}
            _ => return None,
        }
        Some(())
    }
}

/// Le point qui commence à l'étiquette `i` (x, y, puis z s'il y en a) : ((x, y, z), étiquettes lues).
fn point(tags: &[Tag], i: usize) -> Option<((f64, f64, f64), usize)> {
    let c = tags[i].code;
    let y = tags.get(i + 1).filter(|t| t.code == c + 10)?;
    let (x, y) = (number(tags[i].value)?, number(y.value)?);
    match tags.get(i + 2).filter(|t| t.code == c + 20) {
        Some(z) => Some(((x, y, number(z.value)?), 3)),
        None => Some(((x, y, 0.0), 2)),
    }
}

/// Points et courbures → segments, comme `io/dxf._entity_contours`.
fn polyline(pts: &[(P, f64)], closed: bool, segs: &mut Vec<Seg>) -> Option<Shape> {
    let (n, lo) = (pts.len(), segs.len());
    if n >= 2 {
        for i in 0..if closed { n } else { n - 1 } {
            let ((a, bulge), (b, _)) = (pts[i], pts[(i + 1) % n]);
            if a != b && !nearer(a, b, 1e-12)? {
                segs.push(if bulge.abs() < 1e-12 { Seg::L(a, b) } else { Seg::B(a, b, bulge) });
            }
        }
    }
    Some(Shape::Path(lo, segs.len(), closed))
}

/// LINE, CIRCLE, ARC : les étiquettes de toutes leurs classes ensemble.
fn simple<'a>(kind: &[u8], tags: &[Tag<'a>], com: &mut Common<'a>, segs: &mut Vec<Seg>) -> Option<Shape> {
    let (mut sub, mut i) = (false, 0);
    let (mut p, mut q, mut r, mut a0, mut a1) = (None, None, None, None, None);
    while i < tags.len() {
        let t = &tags[i];
        i += 1;
        let num = |to: &mut Option<f64>| -> Option<()> {
            if to.replace(number(t.value)?).is_some() { None } else { Some(()) }
        };
        match t.code {
            5 | 330 if !sub => com.base(t)?,
            100 => {
                let ok: &[&[u8]] = &[b"AcDbEntity", b"AcDbLine", b"AcDbCircle", b"AcDbArc"];
                if !ok.contains(&t.value) {
                    return None;
                }
                sub = true;
            }
            10 | 11 | 210 => {
                let (v, n) = point(tags, i - 1)?;
                i += n - 1;
                if t.code == 210 {
                    if v != (0.0, 0.0, 1.0) {
                        return None;
                    }
                } else if (if t.code == 10 { &mut p } else { &mut q }).replace((v.0, v.1)).is_some() {
                    return None;
                }
            }
            39 => {
                number(t.value)?;
            }
            40 => num(&mut r)?,
            50 => num(&mut a0)?,
            51 => num(&mut a1)?,
            _ => com.entity(t)?,
        }
    }
    match (kind, p, q, r, a0, a1) {
        (b"LINE", Some(p), Some(q), None, None, None) => {
            segs.push(Seg::L(p, q));
            Some(Shape::Path(segs.len() - 1, segs.len(), false))
        }
        (b"CIRCLE", Some(p), None, Some(r), None, None) => Some(Shape::Circle(p, r)),
        (b"ARC", Some(p), None, Some(r), Some(a0), Some(a1)) => Some(Shape::Arc(p, r, a0, a1)),
        _ => None,
    }
}

/// Les étiquettes propres à une LWPOLYLINE ou à une SPLINE : après `100 AcDbEntity`, puis `100 name`.
fn own<'a, 'b>(tags: &'b [Tag<'a>], com: &mut Common<'a>, name: &[u8]) -> Option<&'b [Tag<'a>]> {
    let a = tags.iter().position(|t| t.code == 100)?;
    let b = a + 1 + tags[a + 1..].iter().position(|t| t.code == 100)?;
    if tags[a].value != b"AcDbEntity" || tags[b].value != name {
        return None;
    }
    tags[..a].iter().try_for_each(|t| com.base(t))?;
    tags[a + 1..b].iter().try_for_each(|t| com.entity(t))?;
    Some(&tags[b + 1..])
}

fn lwpolyline<'a>(tags: &[Tag<'a>], com: &mut Common<'a>, segs: &mut Vec<Seg>) -> Option<Shape> {
    let tags = own(tags, com, b"AcDbPolyline")?;
    let (mut pts, mut flags, mut i): (Vec<(P, f64)>, _, _) = (Vec::with_capacity(tags.len() / 2), None, 0);
    while i < tags.len() {
        let t = &tags[i];
        i += 1;
        match t.code {
            10 | 210 => {
                let (v, n) = point(tags, i - 1)?;
                i += n - 1;
                if t.code == 10 && n == 2 {
                    pts.push(((v.0, v.1), 0.0));
                } else if t.code == 10 || v != (0.0, 0.0, 1.0) {
                    return None;
                }
            }
            42 => pts.last_mut()?.1 = number(t.value)?,
            38 | 39 | 40 | 41 | 43 => {
                number(t.value)?;
            }
            90 | 91 => {
                integer(t.value)?;
            }
            70 if flags.is_none() => flags = Some(integer(t.value)?),
            _ => return None,
        }
    }
    polyline(&pts, flags.unwrap_or(0) & 1 != 0, segs)
}

/// POLYLINE 2D sans lissage, ses sommets et sa fin.
fn old_polyline<'a>(parts: &[Vec<Tag<'a>>], com: &mut Common<'a>, segs: &mut Vec<Seg>) -> Option<Shape> {
    let mut pts: Vec<(P, f64)> = Vec::with_capacity(parts.len());
    let mut flags = 0;
    for (k, tags) in parts.iter().enumerate() {
        let (first, end) = (k == 0, k + 1 == parts.len());
        let mut own = Common::default();
        let c = if first { &mut *com } else { &mut own };
        let (mut sub, mut at, mut bulge, mut fl, mut i) = (false, None, None, None, 0);
        while i < tags.len() {
            let t = &tags[i];
            i += 1;
            match t.code {
                5 | 330 if !sub => c.base(t)?,
                100 => {
                    let ok: &[&[u8]] = &[b"AcDbEntity", b"AcDb2dPolyline", b"AcDbVertex", b"AcDb2dVertex"];
                    if !ok.contains(&t.value) {
                        return None;
                    }
                    sub = true;
                }
                10 | 210 if !end => {
                    let (v, n) = point(tags, i - 1)?;
                    i += n - 1;
                    if t.code == 10 {
                        if at.replace((v.0, v.1)).is_some() {
                            return None;
                        }
                    } else if v != (0.0, 0.0, 1.0) {
                        return None;
                    }
                }
                42 if !first && !end && bulge.is_none() => bulge = Some(number(t.value)?),
                39 | 40 | 41 if !end => {
                    number(t.value)?;
                }
                66 if first && integer(t.value)? == 1 => {}
                70 if !end && fl.is_none() => fl = Some(integer(t.value)?),
                _ => c.entity(t)?,
            }
        }
        if first {
            flags = fl.unwrap_or(0);
            if flags & !(1 | 128) != 0 {
                return None;
            }
        } else if !end {
            if fl.unwrap_or(0) != 0 {
                return None;
            }
            pts.push((at?, bulge.unwrap_or(0.0)));
        }
    }
    polyline(&pts, flags & 1 != 0, segs)
}

/// `Vec3.isclose` de deux points de même altitude.
fn close(a: P, b: P, rel: f64, abs: f64) -> bool {
    let one = |a: f64, b: f64| {
        let d = (b - a).abs();
        d <= (rel * b).abs() || d <= (rel * a).abs() || d <= abs
    };
    one(a.0, b.0) && one(a.1, b.1)
}

/// `round(k, digits)` de Python (le décimal exact arrondi, au pair).
fn rounded(k: f64, digits: usize) -> Option<f64> {
    if k == k.trunc() && k.abs() < 1e15 { Some(k) } else { format!("{k:.digits$}").parse().ok() }
}

/// SPLINE cubique non rationnelle à bouts serrés, à plat (z = 0).
fn spline<'a>(tags: &[Tag<'a>], com: &mut Common<'a>, segs: &mut Vec<Seg>) -> Option<Shape> {
    let tags = own(tags, com, b"AcDbSpline")?;
    let mut cp: Vec<P> = Vec::with_capacity(tags.len() / 3);
    let mut knots: Vec<f64> = Vec::with_capacity(tags.len() / 3);
    let (mut degree, mut tol, mut i) = (None, None, 0);
    while i < tags.len() {
        let t = &tags[i];
        i += 1;
        match t.code {
            10 | 11 | 12 | 13 | 210 => {
                let (v, n) = point(tags, i - 1)?;
                i += n - 1;
                if t.code == 10 {
                    if v.2 != 0.0 {
                        return None;
                    }
                    cp.push((v.0, v.1));
                }
            }
            40 => knots.push(number(t.value)?),
            42 if tol.is_none() => tol = Some(number(t.value)?),
            43 | 44 => {
                number(t.value)?;
            }
            70 | 72 | 73 | 74 => {
                integer(t.value)?;
            }
            71 if degree.is_none() => degree = Some(integer(t.value)?),
            _ => return None,
        }
    }
    let count = cp.len();
    if degree.unwrap_or(3) != 3 || count < 4 || knots.len() != count + 4 {
        return None;
    }
    // `round_knots` : chiffres gardés d'après la tolérance des nœuds
    let digits = match tol {
        None => 10,
        Some(t) if t > 0.0 && t.is_normal() => -(t.log10().trunc() as i64),
        Some(_) => return None,
    };
    if tol.is_some_and(|t| (t.log10() - t.log10().round()).abs() < 1e-9
                       && ![1e-6, 1e-7, 1e-8, 1e-9, 1e-10].contains(&t)) {
        return None;                                     // tout près d'une puissance de dix : au `log10` de Python
    }
    if digits > 0 {
        for k in knots.iter_mut() {
            *k = rounded(*k, digits.min(400) as usize)?;
        }
    }
    if knots[0] != 0.0 {
        let (min, max) = (knots[0], knots[knots.len() - 1] - knots[0]);
        knots.iter_mut().for_each(|k| *k = (*k - min) / max);
    }
    let (m, u) = (count + 3, &knots);
    if u.iter().any(|k| !k.is_finite()) || u.windows(2).any(|w| w[0] > w[1]) || u[0] != 0.0 || u[3] != u[0]
        || u[count] != u[m] || !(u[4] > 0.0) || u[m] < 1e-6 {
        return None;                                     // bouts non serrés, nœuds en désordre
    }
    // le départ, calculé par les fonctions de base au paramètre 0 (`Evaluator.point`) : à un arrondi du premier point
    let mut n = [1.0, 0.0, 0.0, 0.0];
    for j in 1..4 {
        let mut saved = 0.0;
        for r in 0..j {
            let right = u[3 + r + 1] - 0.0;
            let t = n[r] / (right + 0.0);
            n[r] = saved + right * t;
            saved = 0.0 * t;
        }
        n[j] = saved;
    }
    let mut start = (0.0, 0.0);
    for (p, f) in cp.iter().zip(n) {
        start.0 += p.0 * f;
        start.1 += p.1 * f;
    }
    if !start.0.is_finite() || !start.1.is_finite() {
        return None;
    }
    // morceaux de Bézier (`BSpline.bezier_decomposition`)
    let isclose = |a: f64, b: f64| a == b || (b - a).abs() <= (1e-9 * b).abs() || (b - a).abs() <= (1e-9 * a).abs();
    let mut curves: Vec<[P; 4]> = Vec::with_capacity(count / 3 + 1);
    let mut q = [cp[0], cp[1], cp[2], cp[3]];
    let (mut a, mut b) = (3, 4);
    while b < m {
        let mut next = [(0.0, 0.0); 4];
        let first = b;
        while b < m && isclose(u[b + 1], u[b]) {
            b += 1;
        }
        let mult = b - first + 1;
        if b < m && mult > 3 {
            return None;
        }
        if mult < 3 {
            let numer = u[b] - u[a];
            let mut alphas = [0.0; 4];
            for j in (mult + 1..=3).rev() {
                let d = u.get(a + j)? - u[a];
                if d == 0.0 {
                    return None;
                }
                alphas[j - mult - 1] = numer / d;
            }
            let r = 3 - mult;
            for j in 1..=r {
                let s = mult + j;
                for k in (s..=3).rev() {
                    let al = alphas[k - s];
                    q[k] = (q[k].0 * al + q[k - 1].0 * (1.0 - al), q[k].1 * al + q[k - 1].1 * (1.0 - al));
                }
                if b < m {
                    next[r - j] = q[3];
                }
            }
        }
        curves.push(q);
        if b < m {
            for i in 3 - mult..4 {
                next[i] = *cp.get((b + i).checked_sub(3)?)?;
            }
            a = b;
            b += 1;
            q = next;
        }
    }
    // le tracé d'ezdxf (`add_bezier4p`), puis `io/dxf._from_ezpath`
    if close(start, curves.last()?[3], 1e-9, 1e-12) {
        curves.reverse();
        curves.iter_mut().for_each(|c| c.reverse());
    }
    let (lo, mut cur) = (segs.len(), start);
    for c in curves {
        if c.iter().any(|p| !p.0.is_finite() || !p.1.is_finite()) {
            return None;
        }
        let mut to = |cur: &mut P, p: P| -> Option<()> {
            if *cur != p && !nearer(*cur, p, 1e-12)? {
                segs.push(Seg::L(*cur, p));
            }
            *cur = p;
            Some(())
        };
        if !close(c[0], cur, 1e-9, 1e-12) {
            to(&mut cur, c[0])?;
        }
        if close(c[0], c[1], 1e-15, 0.0) && close(c[3], c[2], 1e-15, 0.0) {
            to(&mut cur, c[3])?;
        } else {
            segs.push(Seg::C([cur, c[1], c[2], c[3]]));
            cur = c[3];
        }
    }
    let begin = match segs.get(lo) {
        Some(Seg::L(a, _) | Seg::B(a, ..)) => *a,
        Some(Seg::C(c)) => c[0],
        None => return Some(Shape::Path(lo, lo, false)),
    };
    let done = match segs.last()? {
        Seg::L(_, b) | Seg::B(_, b, _) => *b,
        Seg::C(c) => c[3],
    };
    let closed = close(start, cur, 1e-9, 1e-12) || nearer(begin, done, 1e-9)?;
    Some(Shape::Path(lo, segs.len(), closed))
}

// --- lecture : le fichier --------------------------------------------------------------------------------------------

type Style = (Vec<u8>, Option<i64>, Option<i64>);

#[derive(Default)]
struct Found {
    rest: Vec<u8>,
    segs: Vec<Seg>,
    /// (style, forme) de chaque entité retirée, dans l'ordre du fichier
    items: Vec<(u32, Shape)>,
    /// première entité de chaque suite d'entités qui se suivent dans le fichier
    runs: Vec<usize>,
    styles: Vec<Style>,
    owners: Vec<Vec<u8>>,
}

struct Scan<'a> {
    f: Found,
    open: bool,
    mark: &'a str,
    styles: HashMap<(&'a [u8], Option<i64>, Option<i64>), u32>,
    owners: HashSet<&'a [u8]>,
    /// pointeurs des entités retirées, et de tout ce qui reste
    taken: Vec<&'a [u8]>,
    kept: HashSet<&'a [u8]>,
}

impl<'a> Scan<'a> {
    /// Une entité retirée.
    fn take(&mut self, com: Common<'a>, shape: Shape) {
        if !self.open {
            self.open = true;
            self.f.runs.push(self.f.items.len());
        }
        let key = (com.layer.unwrap_or(b"0"), com.aci, com.rgb);
        let k = *self.styles.entry(key).or_insert_with(|| {
            self.f.styles.push((key.0.to_vec(), key.1, key.2));
            self.f.styles.len() as u32 - 1
        });
        if let Some(o) = com.owner {
            self.owners.insert(o);
        }
        self.taken.extend(com.handle);
        self.f.items.push((k, shape));
    }

    /// Fin d'une suite : son repère, à sa place dans le texte.
    fn flush(&mut self) {
        if self.open {
            self.open = false;
            let k = self.f.runs.len() - 1;
            let s = format!("  0\nPOINT\n  8\n{}{k}\n 10\n0.0\n 20\n0.0\n 30\n0.0\n", self.mark);
            self.f.rest.extend_from_slice(s.as_bytes());
        }
    }

    fn keep(&mut self, raw: &[u8], tags: &[Tag<'a>]) {
        self.flush();
        self.f.rest.extend_from_slice(raw);
        self.kept.extend(tags.iter().filter(|t| t.code == 5 || t.code == 105).map(|t| t.value));
    }
}

/// Les étiquettes jusqu'à la prochaine `0`, laissée à lire.
fn body<'a>(r: &mut Reader<'a>) -> Result<Vec<Tag<'a>>, ()> {
    let mut out = Vec::new();
    loop {
        let back = r.pos;
        match r.tag()? {
            Some(t) if t.code != 0 => out.push(t),
            Some(_) => {
                r.pos = back;
                return Ok(out);
            }
            None => return Ok(out),
        }
    }
}

fn scan(data: &[u8], r12: bool, mark: &str) -> Result<Option<Found>, ()> {
    let mut r = Reader { data, pos: 0 };
    let mut s = Scan { f: Found::default(), open: false, mark, styles: HashMap::new(), owners: HashSet::new(),
                       taken: Vec::new(), kept: HashSet::new() };
    let (mut inside, mut header, mut seen) = (false, false, false);
    // jusqu'à la section ENTITIES, et après elle : recopié
    loop {
        let from = r.pos;
        let Some(t) = r.tag()? else { return Err(()) };  // (pas d'EOF : ezdxf le dit)
        let kind = if t.code == 0 { t.value.trim_ascii() } else { b"" };
        if t.code == 0 {
            match kind {
                b"EOF" if t.value == b"EOF" && !inside => {
                    s.f.rest.extend_from_slice(&data[from..]);
                    break;
                }
                b"EOF" => return Err(()),
                b"SECTION" if inside => return Err(()),
                b"SECTION" => inside = true,
                b"ENDSEC" if !inside => return Err(()),
                b"ENDSEC" => (inside, header) = (false, false),
                _ => {}
            }
        } else if !header && (t.code == 5 || t.code == 105) {
            s.kept.insert(t.value);
        }
        if t.code == 0 && kind == b"SECTION" {
            let name = r.tag()?.filter(|n| n.code == 2).ok_or(())?;
            s.f.rest.extend_from_slice(&data[from..r.pos]);
            header = name.value == b"HEADER";
            if name.value.trim_ascii() == b"ENTITIES" {
                if seen || name.value != b"ENTITIES" {
                    return Err(());
                }
                seen = true;
                let more = r.pos;
                body(&mut r)?;
                s.f.rest.extend_from_slice(&data[more..r.pos]);
                entities(&mut r, &mut s, r12)?;
            }
        } else {
            s.f.rest.extend_from_slice(&data[from..r.pos]);
        }
    }
    if s.f.items.is_empty() || s.taken.iter().any(|h| s.kept.contains(h)) {
        return Ok(None);                                 // rien à gagner, ou deux objets de même pointeur
    }
    s.f.owners = s.owners.iter().map(|o| o.to_vec()).collect();
    Ok(Some(s.f))
}

/// La section ENTITIES, jusqu'à son ENDSEC laissé à lire.
fn entities<'a>(r: &mut Reader<'a>, s: &mut Scan<'a>, r12: bool) -> Result<(), ()> {
    let mut linked = false;                              // dans un INSERT à attributs ou une POLYLINE laissés à ezdxf
    loop {
        let from = r.pos;
        let head = r.tag()?.filter(|t| t.code == 0).ok_or(())?;
        let kind = head.value.trim_ascii();
        if matches!(kind, b"ENDSEC" | b"SECTION" | b"EOF") {
            r.pos = from;
            s.flush();
            return Ok(());
        }
        let tags = body(r)?;
        let (mark, mut com) = (s.f.segs.len(), Common::default());
        let got = match kind {
            _ if linked => None,
            b"LINE" | b"CIRCLE" | b"ARC" => simple(kind, &tags, &mut com, &mut s.f.segs),
            b"LWPOLYLINE" if !r12 => lwpolyline(&tags, &mut com, &mut s.f.segs),
            b"SPLINE" if !r12 => spline(&tags, &mut com, &mut s.f.segs),
            b"POLYLINE" => {
                let (back, mut parts) = (r.pos, vec![tags]);
                let mut end = false;
                while !end {
                    let Some(t) = r.tag()? else { break };
                    end = match (t.code, t.value.trim_ascii()) {
                        (0, b"VERTEX") => false,
                        (0, b"SEQEND") => true,
                        _ => break,
                    };
                    parts.push(body(r)?);
                }
                let got = if end { old_polyline(&parts, &mut com, &mut s.f.segs) } else { None };
                if got.is_none() {
                    r.pos = back;
                    s.f.segs.truncate(mark);
                    s.keep(&r.data[from..back], &parts[0]);
                    linked = true;
                    continue;
                }
                s.taken.extend(parts[1..].iter().flatten().filter(|t| t.code == 5).map(|t| t.value));
                s.take(com, got.ok_or(())?);
                continue;
            }
            _ => None,
        };
        match got {
            Some(shape) => s.take(com, shape),
            None => {
                s.f.segs.truncate(mark);
                s.keep(&r.data[from..r.pos], &tags);
                if linked {
                    linked = kind != b"SEQEND";
                } else if kind == b"INSERT" {
                    linked = tags.iter().any(|t| t.code == 66 && integer(t.value) != Some(0));
                }
            }
        }
    }
}

/// Un DXF dont les entités courantes sont lues à part.
#[pyclass(frozen, module = "vdpathops")]
struct DxfScan {
    f: Found,
}

#[pymethods]
impl DxfScan {
    /// None : à lire tout entier par ezdxf. `mark` : début du nom des calques de repère, absent du fichier.
    #[staticmethod]
    fn of(py: Python<'_>, data: &Bound<'_, PyBytes>, r12: bool, mark: &str) -> Option<DxfScan> {
        let data = data.as_bytes();
        gil::run(py, data.len() >= GIL_MIN, || scan(data, r12, mark).ok().flatten()).map(|f| DxfScan { f })
    }

    /// Le texte sans ces entités, chaque suite remplacée par un POINT sur le calque `mark` + son rang.
    fn rest<'py>(&self, py: Python<'py>) -> Bound<'py, PyBytes> {
        PyBytes::new(py, &self.f.rest)
    }

    /// (calque, couleur indexée, couleur vraie) des entités retirées
    fn styles<'py>(&self, py: Python<'py>) -> Vec<(Bound<'py, PyBytes>, Option<i64>, Option<i64>)> {
        self.f.styles.iter().map(|(l, a, c)| (PyBytes::new(py, l), *a, *c)).collect()
    }

    /// Leurs propriétaires (pointeur de la présentation)
    fn owners<'py>(&self, py: Python<'py>) -> Vec<Bound<'py, PyBytes>> {
        self.f.owners.iter().map(|o| PyBytes::new(py, o)).collect()
    }

    /// (première, après la dernière) entité de chaque suite
    fn runs(&self) -> Vec<(usize, usize)> {
        let r = &self.f.runs;
        r.iter().enumerate().map(|(i, a)| (*a, r.get(i + 1).copied().unwrap_or(self.f.items.len()))).collect()
    }

    /// Les entités `lo` à `hi`, ou les premières d'entre elles : [(style, contour ou None)].
    fn items<'py>(&self, kit: &Bound<'py, DxfKit>, lo: usize, hi: usize) -> PyResult<Bound<'py, PyList>> {
        let (py, kit, out) = (kit.py(), kit.get(), PyList::empty(kit.py()));
        let mut n = 0;
        for (style, shape) in self.f.items.get(lo..hi.min(self.f.items.len())).unwrap_or_default() {
            let contour = match shape {
                Shape::Path(a, b, closed) => {
                    let segs = self.f.segs.get(*a..*b).unwrap_or_default();
                    n += segs.len();
                    if segs.is_empty() {
                        None
                    } else {
                        let list = PyList::empty(py);
                        for s in segs {
                            kit.push(py, &list, s)?;
                        }
                        Some(kit.contour.bind(py).call1((list, *closed))?)
                    }
                }
                Shape::Circle(c, r) => Some(kit.circle.bind(py).call1((*c, *r))?),
                Shape::Arc(c, r, a0, a1) => Some(kit.arc.bind(py).call1((*c, *r, *a0, *a1))?),
            };
            out.append((*style, contour))?;
            n += 1;
            if n >= CHUNK {
                break;
            }
        }
        Ok(out)
    }
}

/// Ce que Python prête : classes de `core/geom.py`, création rapide de leurs segments, calcul des arcs.
#[pyclass(frozen, module = "vdpathops")]
struct DxfKit {
    new: Py<PyAny>,
    line: Py<PyAny>,
    cubic: Py<PyAny>,
    /// poses des champs : p0, p1 de `Line`, puis p0 à p3 de `Cubic`
    sets: Vec<Py<PyAny>>,
    contour: Py<PyAny>,
    bulge: Py<PyAny>,
    circle: Py<PyAny>,
    arc: Py<PyAny>,
}

impl DxfKit {
    #[inline]
    fn push(&self, py: Python<'_>, list: &Bound<'_, PyList>, s: &Seg) -> PyResult<()> {
        let make = |cls: &Py<PyAny>, sets: &[Py<PyAny>], pts: &[P]| -> PyResult<()> {
            let o = self.new.bind(py).call1((cls,))?;
            for (f, p) in sets.iter().zip(pts) {
                f.bind(py).call1((&o, *p))?;
            }
            list.append(o)
        };
        match s {
            Seg::L(a, b) => make(&self.line, &self.sets[..2], &[*a, *b]),
            Seg::C(c) => make(&self.cubic, &self.sets[2..], c),
            Seg::B(a, b, v) => {
                for o in self.bulge.bind(py).call1((*a, *b, *v))?.try_iter()? {
                    list.append(o?)?;
                }
                Ok(())
            }
        }
    }
}

#[pymethods]
impl DxfKit {
    #[new]
    #[allow(clippy::too_many_arguments)]
    fn new(new: Py<PyAny>, line: Py<PyAny>, cubic: Py<PyAny>, sets: Vec<Py<PyAny>>, contour: Py<PyAny>,
           bulge: Py<PyAny>, circle: Py<PyAny>, arc: Py<PyAny>) -> PyResult<DxfKit> {
        if sets.len() != 6 {
            return Err(pyo3::exceptions::PyValueError::new_err("six champs attendus"));
        }
        Ok(DxfKit { new, line, cubic, sets, contour, bulge, circle, arc })
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("DXF_API", DXF_API)?;
    m.add_class::<DxfScan>()?;
    m.add_class::<DxfKit>()?;
    m.add_function(wrap_pyfunction!(dxf_poly, m)?)?;
    m.add_function(wrap_pyfunction!(dxf_spline, m)?)?;
    m.add_function(wrap_pyfunction!(dxf_repr, m)?)?;
    Ok(())
}
