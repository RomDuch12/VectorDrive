//! Opérations de tracés pour VectorDrive : booléens et offset qui conservent
//! les courbes, par `vectorcraft-pathops` (ArtCraft, MIT OR Apache-2.0).
//!
//! Échange avec Python : un tracé est une liste d'opérations `(code, valeurs)`
//! — 0 moveTo (x, y), 1 lineTo (x, y), 2 quadTo (x1, y1, x, y),
//! 3 curveTo (x1, y1, x2, y2, x, y), 4 closePath.
//!
//! Aussi : l'empreinte de l'outil dans la carte des hauteurs de la simulation (module `stamp`).
//! Et le lissage en arcs des programmes machine (module `arcfit`), les distances de points à des segments du
//! contrôle du programme relu (module `segdist`).
//! Et la simplification des passes 3D, points alignés retirés (module `simplify`), les courbes de niveau des
//! ébauches 3D (module `isoline`).
//! Le verrou de Python n'est rendu que pour un calcul assez long (module `gil` : effet de convoi) ; les tracés
//! ci-dessous le rendent toujours (appel abandonné par délai depuis `core/pathops.py`).

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use vectorcraft_geom::kurbo::{BezPath, Cap, CubicBez, Join, ParamCurve, PathEl, Point, QuadBez};
use vectorcraft_geom::{FillRule, PathData};
use vectorcraft_pathops as po;

mod arcfit;
mod segdist;
mod stamp;
mod balai;
mod fao;
mod mesh3d;
mod isoline;
mod simplify;
mod gil;
mod geom;
mod vif;
mod reste;
mod decal;
mod police;
mod post;
mod texte;
mod vol;
mod usin;
mod vite;
mod fich;
mod troch;
mod flux;
mod dxf;
mod scene;
mod vrap;

type Op = (u8, Vec<f64>);

fn pt(v: &[f64], i: usize) -> PyResult<Point> {
    match (v.get(i), v.get(i + 1)) {
        (Some(x), Some(y)) if x.is_finite() && y.is_finite() => Ok(Point::new(*x, *y)),
        _ => Err(PyValueError::new_err("coordonnée manquante ou non finie")),
    }
}

/// Un contour fermé fait d'une seule courbe (une goutte, un pétale) : le moteur n'y voit qu'un point et l'oubliait
/// (aire nulle, forme perdue par un décalage ou un booléen). Coupée en deux au milieu, la même courbe est gardée.
fn split_loop(bp: &mut BezPath) {
    let [.., PathEl::MoveTo(a), last] = *bp.elements() else { return };
    let whole = match last {
        PathEl::CurveTo(b, c, d) => CubicBez::new(a, b, c, d),
        PathEl::QuadTo(b, c) => QuadBez::new(a, b, c).raise(),
        _ => return,
    };
    // (le moteur confond des bouts plus proches ; une courbe réduite à un point reste un point)
    if a.distance(whole.p3) < 1e-7 && a.distance(whole.p1).max(a.distance(whole.p2)) > 1e-6 {
        let (p, q) = whole.subdivide();
        bp.pop();
        bp.curve_to(p.p1, p.p2, p.p3);
        bp.curve_to(q.p1, q.p2, q.p3);
    }
}

fn to_bez(ops: &[Op]) -> PyResult<BezPath> {
    let mut bp = BezPath::new();
    for (code, v) in ops {
        if *code == 4 {
            split_loop(&mut bp);
        }
        match code {
            0 => bp.move_to(pt(v, 0)?),
            1 => bp.line_to(pt(v, 0)?),
            2 => bp.quad_to(pt(v, 0)?, pt(v, 2)?),
            3 => bp.curve_to(pt(v, 0)?, pt(v, 2)?, pt(v, 4)?),
            4 => bp.close_path(),
            _ => return Err(PyValueError::new_err("opération de tracé inconnue")),
        }
    }
    Ok(bp)
}

fn from_bez(bp: &BezPath) -> Vec<Op> {
    bp.elements()
        .iter()
        .map(|el| match *el {
            PathEl::MoveTo(p) => (0, vec![p.x, p.y]),
            PathEl::LineTo(p) => (1, vec![p.x, p.y]),
            PathEl::QuadTo(a, p) => (2, vec![a.x, a.y, p.x, p.y]),
            PathEl::CurveTo(a, b, p) => (3, vec![a.x, a.y, b.x, b.y, p.x, p.y]),
            PathEl::ClosePath => (4, vec![]),
        })
        .collect()
}

fn rule(evenodd: bool) -> FillRule {
    if evenodd { FillRule::EvenOdd } else { FillRule::NonZero }
}

fn join(name: &str) -> PyResult<Join> {
    match name {
        "round" => Ok(Join::Round),
        "miter" => Ok(Join::Miter),
        "bevel" => Ok(Join::Bevel),
        _ => Err(PyValueError::new_err("jonction inconnue (round, miter, bevel)")),
    }
}

/// Opération booléenne : "union", "intersect", "difference" (a − b), "xor".
/// Le calcul se fait sans le verrou global de Python : un appel qui ne
/// finirait pas peut être abandonné côté Python (délai, repli).
#[pyfunction]
#[pyo3(signature = (a, b, op, evenodd=true, precision=None))]
fn boolean(py: Python<'_>, a: Vec<Op>, b: Vec<Op>, op: &str, evenodd: bool, precision: Option<f64>) -> PyResult<Vec<Op>> {
    let pa = PathData::from_bezpath(&to_bez(&a)?);
    let pb = PathData::from_bezpath(&to_bez(&b)?);
    let bop = match op {
        "union" => po::BoolOp::Union,
        "intersect" => po::BoolOp::Intersect,
        "difference" => po::BoolOp::Difference,
        "xor" => po::BoolOp::Xor,
        _ => return Err(PyValueError::new_err("opération inconnue (union, intersect, difference, xor)")),
    };
    let rl = rule(evenodd);
    let prec = precision.unwrap_or(po::DEFAULT_PRECISION);
    py.allow_threads(move || {
        po::try_boolean(&pa, rl, &pb, rl, bop, prec).map(|r| from_bez(&r.to_bezpath())).map_err(|e| e.to_string())
    })
    .map_err(PyValueError::new_err)
}

/// Décalage d'un tracé (delta > 0 : vers l'extérieur des contours fermés).
#[pyfunction]
#[pyo3(signature = (a, delta, join_name="round", miter_limit=4.0))]
fn offset(py: Python<'_>, a: Vec<Op>, delta: f64, join_name: &str, miter_limit: f64) -> PyResult<Vec<Op>> {
    let pa = PathData::from_bezpath(&to_bez(&a)?);
    let j = join(join_name)?;
    Ok(py.allow_threads(move || from_bez(&po::offset_path(&pa, delta, j, miter_limit).to_bezpath())))
}

/// Contour d'un trait d'épaisseur `width` (tracé ouvert ou fermé).
#[pyfunction]
#[pyo3(signature = (a, width, join_name="round", cap="round", miter_limit=4.0))]
fn outline_stroke(py: Python<'_>, a: Vec<Op>, width: f64, join_name: &str, cap: &str, miter_limit: f64) -> PyResult<Vec<Op>> {
    let pa = PathData::from_bezpath(&to_bez(&a)?);
    let c = match cap {
        "round" => Cap::Round,
        "square" => Cap::Square,
        "butt" => Cap::Butt,
        _ => return Err(PyValueError::new_err("bout inconnu (round, square, butt)")),
    };
    let j = join(join_name)?;
    Ok(py.allow_threads(move || from_bez(&po::outline_stroke(&pa, width, c, j, miter_limit).to_bezpath())))
}

/// Supprime les auto-intersections et les recouvrements (région remplie).
#[pyfunction]
#[pyo3(signature = (a, evenodd=true))]
fn normalize(py: Python<'_>, a: Vec<Op>, evenodd: bool) -> PyResult<Vec<Op>> {
    let pa = PathData::from_bezpath(&to_bez(&a)?);
    let rl = rule(evenodd);
    py.allow_threads(move || po::try_normalize(&pa, rl).map(|r| from_bez(&r.to_bezpath())).map_err(|e| e.to_string()))
        .map_err(PyValueError::new_err)
}

/// Aire de la région remplie.
#[pyfunction]
#[pyo3(signature = (a, evenodd=true))]
fn area(py: Python<'_>, a: Vec<Op>, evenodd: bool) -> PyResult<f64> {
    let pa = PathData::from_bezpath(&to_bez(&a)?);
    let rl = rule(evenodd);
    Ok(py.allow_threads(move || po::area(&pa, rl)))
}

#[pymodule]
fn vdpathops(m: &Bound<'_, PyModule>) -> PyResult<()> {
    // Les paniques (bornes de sûreté de linesweeper) deviennent des
    // exceptions Python rattrapées par VectorDrive : pas de message sur la
    // sortie d'erreur.
    std::panic::set_hook(Box::new(|_| {}));
    m.add_function(wrap_pyfunction!(boolean, m)?)?;
    m.add_function(wrap_pyfunction!(offset, m)?)?;
    m.add_function(wrap_pyfunction!(outline_stroke, m)?)?;
    m.add_function(wrap_pyfunction!(normalize, m)?)?;
    m.add_function(wrap_pyfunction!(area, m)?)?;
    arcfit::register(m)?;
    segdist::register(m)?;
    stamp::register(m)?;
    fao::register(m)?;
    mesh3d::register(m)?;
    isoline::register(m)?;
    simplify::register(m)?;
    gil::register(m)?;
    geom::register(m)?;
    vif::register(m)?;
    reste::register(m)?;
    decal::register(m)?;
    post::register(m)?;
    texte::register(m)?;
    vol::register(m)?;
    usin::register(m)?;
    vite::register(m)?;
    fich::register(m)?;
    troch::register(m)?;
    flux::register(m)?;
    dxf::register(m)?;
    scene::register(m)?;
    vrap::register(m)?;
    police::register(m)?;
    Ok(())
}
