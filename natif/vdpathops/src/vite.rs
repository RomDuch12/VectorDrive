//! Gravure au cône et panneau FAO (`cam/vite_native.py`) : parois gardées d'une question à l'autre, arêtes de Voronoï
//! d'une triangulation, ce que les liaisons basses demandent aux mouvements d'un parcours.
//!
//! Mêmes valeurs que le code Python (shapely, numpy) au bit près :
//! - `ViteWalls.near` : la distance de `usin.rs` (celle de GEOS), l'index des parois construit une seule fois ;
//! - `ViteWalls.clear` : la boucle de `finish._clear`, dans le même ordre de calcul ;
//! - `vite_voronoi` : `advanced._voronoi_edges` après la triangulation, qui reste celle de GEOS ;
//! - `vite_facts` : une lecture des mouvements au lieu de trois.

use pyo3::intern;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyFloat, PyInt, PyList, PyString};

use crate::gil;
use crate::usin::{fill, floats, raw, sane, Grid, Seg};

/// Version des fonctions (lue par `cam/vite_native.py`).
pub const VITE_API: i32 = 1;
/// Au-delà, laissé au code Python.
const LIMIT: f64 = 1e9;

// --- parois ----------------------------------------------------------------------------------------------------------

/// Les parois d'une région, rangées par cases une fois pour toutes.
#[pyclass(frozen)]
struct ViteWalls {
    grid: Grid,
}

#[pymethods]
impl ViteWalls {
    /// La distance de chaque point (n, 2) à la paroi la plus proche, en octets ; None : au code Python.
    fn near<'py>(&self, py: Python<'py>, points: &Bound<'py, PyAny>) -> PyResult<Option<Bound<'py, PyBytes>>> {
        let p = floats(py, points)?;
        if p.len() % 2 != 0 || !sane(&p) {
            return Ok(None);
        }
        let out = gil::run(py, p.len() > 8192, || {
            let mut out = vec![0.0f64; p.len() / 2];
            let n = out.len();
            fill(&mut out, 1, n, |k, v| v[0] = self.grid.near(p[2 * k], p[2 * k + 1]));
            raw(&out)
        });
        Ok(Some(PyBytes::new(py, &out)))
    }

    /// `finish._clear` : le cône passe-t-il de `a` à `b`, contrôlé en `n` + 1 points ? None : au code Python.
    #[allow(clippy::too_many_arguments)]
    fn clear(&self, a: (f64, f64, f64), b: (f64, f64, f64), n: u32, rt: f64, tan_h: f64, tight: f64) -> Option<bool> {
        if n == 0 || ![a.0, a.1, a.2, b.0, b.1, b.2, rt, tan_h, tight].iter().all(|v| v.abs() <= LIMIT) {
            return None;
        }
        for i in 0..=n {
            let t = f64::from(i) / f64::from(n);
            let (x, y, z) = (a.0 + t * (b.0 - a.0), a.1 + t * (b.1 - a.1), a.2 + t * (b.2 - a.2));
            if z < -1e-6 && self.grid.near(x, y) < rt - z * tan_h - tight {
                return Some(false);
            }
        }
        Some(true)
    }
}

/// L'index des côtés (m, 4) ; None : au code Python.
#[pyfunction]
fn vite_walls(py: Python<'_>, segs: &Bound<'_, PyAny>) -> PyResult<Option<ViteWalls>> {
    let s = floats(py, segs)?;
    if s.len() % 4 != 0 || s.is_empty() || !sane(&s) {
        return Ok(None);
    }
    let segs: Vec<Seg> = s.chunks_exact(4).map(|q| [q[0], q[1], q[2], q[3]]).collect();
    Ok(gil::run(py, segs.len() > 20_000, || Grid::new(segs)).map(|grid| ViteWalls { grid }))
}

// --- Voronoï ---------------------------------------------------------------------------------------------------------

/// `advanced._voronoi_edges` après la triangulation : `tris`, les quatre points (x, y) de l'anneau de chaque triangle.
/// Rend les bouts `a` et `b` des arêtes finies, chacun (k, 2) en octets ; None : au code Python.
#[pyfunction]
fn vite_voronoi<'py>(py: Python<'py>, tris: &Bound<'py, PyAny>)
    -> PyResult<Option<(Bound<'py, PyBytes>, Bound<'py, PyBytes>)>> {
    let v = floats(py, tris)?;
    if v.len() % 8 != 0 || v.is_empty() || v.len() / 8 > (u32::MAX / 4) as usize || !sane(&v) {
        return Ok(None);
    }
    let (a, b) = gil::run(py, v.len() > 40_000, || {
        let n = v.len() / 8;
        // le rang de chaque sommet dans l'ordre x puis y ; 0 et −0 sont le même
        let at = |k: usize| -> (f64, f64) { (v[k / 3 * 8 + k % 3 * 2] + 0.0, v[k / 3 * 8 + k % 3 * 2 + 1] + 0.0) };
        let mut order: Vec<u32> = (0..3 * n as u32).collect();
        order.sort_unstable_by(|&i, &j| {
            let (p, q) = (at(i as usize), at(j as usize));
            p.0.total_cmp(&q.0).then(p.1.total_cmp(&q.1))
        });
        let mut site = vec![0u32; 3 * n];
        let mut rank = 0u32;
        for w in 0..order.len() {
            if w > 0 && at(order[w] as usize) != at(order[w - 1] as usize) {
                rank += 1;
            }
            site[order[w] as usize] = rank;
        }
        // les centres des cercles, depuis le premier sommet
        let ctr: Vec<(f64, f64)> = v.chunks_exact(8).map(|t| {
            let (bx, by, cx, cy) = (t[2] - t[0], t[3] - t[1], t[4] - t[0], t[5] - t[1]);
            let d = 2.0 * (bx * cy - by * cx);
            let (bb, cc) = (bx * bx + by * by, cx * cx + cy * cy);
            (t[0] + (cy * bb - by * cc) / d, t[1] + (bx * cc - cx * bb) / d)
        }).collect();
        // chaque côté et son triangle ; partagé par deux triangles : une arête
        let mut sides: Vec<(u32, u32, u32)> = Vec::with_capacity(3 * n);
        for t in 0..n {
            for k in 0..3 {
                let (i, j) = (site[3 * t + k], site[3 * t + (k + 1) % 3]);
                sides.push((i.min(j), i.max(j), (3 * t + k) as u32));
            }
        }
        sides.sort_unstable();
        let (mut a, mut b) = (Vec::new(), Vec::new());
        for w in sides.windows(2) {
            if w[0].0 == w[1].0 && w[0].1 == w[1].1 {
                let (p, q) = (ctr[w[0].2 as usize / 3], ctr[w[1].2 as usize / 3]);
                if p.0.is_finite() && p.1.is_finite() && q.0.is_finite() && q.1.is_finite() {
                    a.extend([p.0, p.1]);
                    b.extend([q.0, q.1]);
                }
            }
        }
        (raw(&a), raw(&b))
    });
    Ok(Some((PyBytes::new(py, &a), PyBytes::new(py, &b))))
}

// --- ce que les liaisons basses demandent à un parcours --------------------------------------------------------------

/// Un nombre de Python (réel ou entier), rien d'autre.
fn number(o: &Bound<'_, PyAny>) -> Option<f64> {
    if o.is_exact_instance_of::<PyFloat>() || o.is_exact_instance_of::<PyInt>() {
        o.extract::<f64>().ok()
    } else {
        None
    }
}

/// Une lecture des mouvements : (la somme de x + 2 y + 3 z, la plus haute cote d'un mouvement qui coupe ou −∞, les
/// suites de rapides qui avancent, sauf la dernière : (n, 5) x y du départ, x y de l'arrivée, sa plus haute cote).
/// None : au code Python.
#[pyfunction]
fn vite_facts<'py>(py: Python<'py>, moves: &Bound<'py, PyList>, cls: &Bound<'py, PyAny>)
    -> PyResult<Option<(f64, f64, Bound<'py, PyBytes>)>> {
    let names = [intern!(py, "x"), intern!(py, "y"), intern!(py, "z")];
    let kind = intern!(py, "kind");
    let rapid = intern!(py, "rapid");
    let (mut sum, mut top) = (0.0f64, f64::NEG_INFINITY);
    let mut links: Vec<f64> = Vec::new();
    let mut last = [0.0f64; 3];                          // le mouvement d'avant
    let mut run: Option<([f64; 3], f64)> = None;         // une suite de rapides : son départ, sa plus haute cote
    let link = |start: [f64; 3], end: [f64; 3], high: f64, links: &mut Vec<f64>| {
        if (end[0] - start[0]).abs() > 1e-9 || (end[1] - start[1]).abs() > 1e-9 {
            links.extend([start[0], start[1], end[0], end[1], high]);
        }
    };
    for (i, m) in moves.iter().enumerate() {
        if i % 50_000 == 49_999 {
            py.allow_threads(|| {});
        }
        if !m.get_type().is(cls) {
            return Ok(None);
        }
        let mut p = [0.0f64; 3];
        for (to, name) in p.iter_mut().zip(names) {
            match number(&m.getattr(name)?) {
                Some(x) if x.abs() <= LIMIT => *to = x,
                _ => return Ok(None),
            }
        }
        sum += p[0] + 2.0 * p[1] + 3.0 * p[2];
        let k = m.getattr(kind)?;
        let is_rapid = k.is(rapid) || match k.downcast::<PyString>() {
            Ok(s) => s.to_str()? == "rapid",
            Err(_) => return Ok(None),
        };
        if is_rapid {
            if i > 0 {
                match &mut run {
                    Some((_, high)) => *high = if p[2] > *high { p[2] } else { *high },
                    None => run = Some((last, p[2])),
                }
            }
        } else {
            top = if p[2] > top { p[2] } else { top };
            if let Some((start, high)) = run.take() {
                link(start, last, high, &mut links);
            }
        }
        last = p;
    }
    Ok(Some((sum, top, PyBytes::new(py, &raw(&links)))))
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("VITE_API", VITE_API)?;
    m.add_class::<ViteWalls>()?;
    m.add_function(wrap_pyfunction!(vite_walls, m)?)?;
    m.add_function(wrap_pyfunction!(vite_voronoi, m)?)?;
    m.add_function(wrap_pyfunction!(vite_facts, m)?)?;
    Ok(())
}
