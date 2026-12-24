//! Simplification des passes 3D (points alignés à `tol` près retirés) : le noyau de `cam/advanced.py`
//! (`_simplify`), appelé pour chaque ligne des finitions, des ébauches et des reprises 3D (`cam/mill3d.py`). C'était
//! le plus gros poste de la finition 3D d'une pièce STL (round rrust3 : 24,5 s sur 35 s du profil).
//!
//! Origine : VectorDrive, `vectordrive/cam/advanced.py` (MIT OR Apache-2.0), porté ici en Rust tel quel — même
//! parcours (le point gardé en dernier, le point courant, le suivant), mêmes opérations flottantes dans le même
//! ordre. Rien n'est repris des projets « craft ».
//!
//! Ce qui est reproduit de Python, pour l'identité au bit près :
//! - `sum(...)` de trois flottants : départ à l'entier 0 (`0 + x0`), puis somme compensée de Neumaier (CPython
//!   ≥ 3.12), la compensation ajoutée à la fin si elle est non nulle et finie ;
//! - `x ** 2` : la fonction `pow` de la bibliothèque C (pas `x * x` : elles diffèrent d'une unité du dernier bit
//!   sur environ un carré sur 2 000 sous Windows) ; l'exposant passe par `black_box` pour que le compilateur ne
//!   remplace pas l'appel par un produit ;
//! - `math.sqrt` : racine correctement arrondie, comme `f64::sqrt` ; pas de FMA.
//! L'enveloppe Python (`cam/simplify_native.py`) compare les deux chemins sur une sonde au premier appel et garde
//! le code Python au moindre écart (autre version de Python, autre bibliothèque C).
//!
//! Hors du domaine sûr (coordonnée non finie ou au-delà de 1e150 : `**` de Python lèverait OverflowError où `pow`
//! rend l'infini), les fonctions rendent None et le code Python fait le travail.

use pyo3::buffer::PyBuffer;
use pyo3::exceptions::PyMemoryError;
use pyo3::prelude::*;
use pyo3::types::{PyFloat, PyList, PyTuple};

/// Version des fonctions de simplification (lue par `cam/simplify_native.py`).
pub const SIMPLIFY_API: i32 = 2;

/// Au-delà, un carré pourrait déborder : laissé au code Python.
const LIMIT: f64 = 1e150;
/// En dessous, le verrou global de Python est gardé, comme `FREE_GIL_CELLS` de `stamp.rs` : une ligne coûte
/// quelques dizaines de µs, et rendre le verrou à un autre fil Python occupé obligerait ensuite à attendre
/// l'intervalle de bascule (5 ms) pour le reprendre, à chaque ligne (effet de convoi, relecture du round rrust3).
const GIL_MIN: usize = 50_000;

/// Un tableau vide de capacité `n`, ou MemoryError (jamais d'abandon du processus).
pub(crate) fn alloc<T>(n: usize) -> PyResult<Vec<T>> {
    let mut v = Vec::new();
    v.try_reserve_exact(n).map_err(|_| PyMemoryError::new_err("mémoire insuffisante"))?;
    Ok(v)
}

/// `sum(v for v in (x0, x1, x2))` de CPython ≥ 3.12 sur des flottants.
#[inline]
fn pysum3(x0: f64, x1: f64, x2: f64) -> f64 {
    let mut f = 0.0 + x0;
    let mut c = 0.0;
    for x in [x1, x2] {
        let t = f + x;
        if f.abs() >= x.abs() {
            c += (f - t) + x;
        } else {
            c += (x - t) + f;
        }
        f = t;
    }
    if c != 0.0 && c.is_finite() {
        f += c;
    }
    f
}

/// Indices des points gardés (premier et dernier compris) dans `out`, de capacité ≥ `n` (aucune allocation ici) ;
/// `n` ≥ 3.
fn kept(p: &[[f64; 3]], tol: f64, out: &mut Vec<usize>) {
    let two = std::hint::black_box(2.0_f64);
    let n = p.len();
    out.push(0usize);
    let mut a = p[0];
    for k in 1..n - 1 {
        let (b, c) = (p[k], p[k + 1]);
        let ac = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
        let ab = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
        let l2 = pysum3(ac[0] * ac[0], ac[1] * ac[1], ac[2] * ac[2]);
        if l2 <= 0.0 {
            continue;
        }
        let t = pysum3(ab[0] * ac[0], ab[1] * ac[1], ab[2] * ac[2]) / l2;
        let d = [ab[0] - t * ac[0], ab[1] - t * ac[1], ab[2] - t * ac[2]];
        let dev = pysum3(d[0].powf(two), d[1].powf(two), d[2].powf(two)).sqrt();
        if dev > tol {
            out.push(k);
            a = b;
        }
    }
    out.push(n - 1);
}

/// Les rangs qui manquent à `out` pour qu'aucun point ne soit à plus de `tol` du trajet : `simplify_native.within`,
/// mêmes opérations dans le même ordre (le premier tri additionne ses écarts sur une courbe douce).
fn within(p: &[[f64; 3]], tol: f64, out: &mut Vec<usize>) -> PyResult<()> {
    if out.len() == p.len() || !p.iter().flatten().all(|v| v.abs() < 1e60) {
        return Ok(());
    }
    let lim = tol + 1e-9;
    let mut todo: Vec<(usize, usize)> = alloc(out.len())?;
    todo.extend(out.windows(2).map(|w| (w[0], w[1])).filter(|(a, b)| b - a > 1));
    let before = out.len();
    while let Some((a, b)) = todo.pop() {
        let (o, e) = (p[a], p[b]);
        let d = [e[0] - o[0], e[1] - o[1], e[2] - o[2]];
        let l2 = d[0] * d[0] + d[1] * d[1] + d[2] * d[2];
        let (mut far, mut at) = (-1.0, a);
        for (k, q) in p.iter().enumerate().take(b).skip(a + 1) {
            let mut v = [q[0] - o[0], q[1] - o[1], q[2] - o[2]];
            if l2 > 0.0 {
                let t = ((v[0] * d[0] + v[1] * d[1] + v[2] * d[2]) / l2).clamp(0.0, 1.0);
                v = [v[0] - t * d[0], v[1] - t * d[1], v[2] - t * d[2]];
            }
            let e2 = v[0] * v[0] + v[1] * v[1] + v[2] * v[2];
            if e2 > far {
                (far, at) = (e2, k);
            }
        }
        if far > lim * lim {
            out.push(at); // au plus un par point : la capacité `n` suffit
            for s in [(a, at), (at, b)] {
                if s.1 - s.0 > 1 {
                    todo.push(s);
                }
            }
        }
    }
    if out.len() > before {
        out.sort_unstable();
    }
    Ok(())
}

fn kept_gil(py: Python<'_>, p: &[[f64; 3]], tol: f64) -> PyResult<Vec<usize>> {
    let mut out = alloc(p.len())?;
    if p.len() >= GIL_MIN {
        py.allow_threads(|| {
            kept(p, tol, &mut out);
            within(p, tol, &mut out)
        })?;
    } else {
        kept(p, tol, &mut out);
        within(p, tol, &mut out)?;
    }
    Ok(out)
}

#[inline]
fn usable(v: f64) -> bool {
    v.abs() <= LIMIT
}

/// `advanced._simplify(pts, tol)` : une liste de triplets de flottants (tuple exact, `float` exact) ; rend la
/// liste des triplets gardés (les mêmes objets), ou None : pas traité (au code Python).
#[pyfunction]
fn simplify3d<'py>(py: Python<'py>, pts: &Bound<'py, PyAny>, tol: f64) -> PyResult<Option<Bound<'py, PyList>>> {
    let Ok(list) = pts.downcast_exact::<PyList>() else {
        return Ok(None);
    };
    let n = list.len();
    if n <= 2 {
        return Ok(None); // le code Python rend la liste elle-même
    }
    let mut items = alloc(n)?;
    let mut xyz = alloc(n)?;
    for it in list.iter() {
        let Ok(t) = it.downcast_exact::<PyTuple>() else {
            return Ok(None);
        };
        if t.len() != 3 {
            return Ok(None);
        }
        let mut q = [0.0_f64; 3];
        for (k, slot) in q.iter_mut().enumerate() {
            let v = t.get_item(k)?;
            let Ok(f) = v.downcast_exact::<PyFloat>() else {
                return Ok(None);
            };
            let x = f.value();
            if !usable(x) {
                return Ok(None);
            }
            *slot = x;
        }
        xyz.push(q);
        items.push(it);
    }
    let idx = kept_gil(py, &xyz, tol)?;
    Ok(Some(PyList::new(py, idx.into_iter().map(|i| items[i].clone()))?))
}

/// Une ligne numpy 1-D float64 dans l'ordre des octets du poste, ou None.
fn row(obj: &Bound<'_, PyAny>) -> PyResult<Option<Vec<f64>>> {
    let Ok(b) = PyBuffer::<f64>::get(obj) else {
        return Ok(None);
    };
    let foreign = if cfg!(target_endian = "little") { [b'>', b'!'] } else { [b'<', b'<'] };
    if b.dimensions() != 1 || b.format().to_bytes().first().is_some_and(|c| foreign.contains(c)) {
        return Ok(None);
    }
    Ok(Some(b.to_vec(obj.py())?))
}

/// `_simplify([(float(xs[i]), y, float(zs[i])) for i in range(start, stop, step)], tol)` sans bâtir les triplets
/// retirés : `step` vaut 1 ou -1 ; rend la liste des triplets gardés, ou None : pas traité (au code Python).
#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn simplify3d_row<'py>(
    py: Python<'py>,
    xs: &Bound<'py, PyAny>,
    y: f64,
    zs: &Bound<'py, PyAny>,
    start: i64,
    stop: i64,
    step: i64,
    tol: f64,
) -> PyResult<Option<Bound<'py, PyList>>> {
    let (Some(x), Some(z)) = (row(xs)?, row(zs)?) else {
        return Ok(None);
    };
    if !(step == 1 || step == -1) || !usable(y) {
        return Ok(None);
    }
    let len = x.len().min(z.len()) as i64;
    let ok = if step == 1 {
        start >= 0 && stop <= len && start < stop
    } else {
        stop >= -1 && start < len && start > stop
    };
    if !ok {
        return Ok(None);
    }
    let count = (stop - start).unsigned_abs() as usize;
    let mut p = alloc(count)?;
    let mut i = start;
    while i != stop {
        let k = i as usize;
        if !usable(x[k]) || !usable(z[k]) {
            return Ok(None);
        }
        p.push([x[k], y, z[k]]);
        i += step;
    }
    let keep: Vec<usize> = if p.len() <= 2 { (0..p.len()).collect() } else { kept_gil(py, &p, tol)? };
    let out = PyList::empty(py);
    for k in keep {
        let q = p[k];
        out.append(PyTuple::new(py, [q[0], q[1], q[2]])?)?;
    }
    Ok(Some(out))
}

/// Sonde : pour chaque triplet (a, b, c), rend (`sum` de Python sur a, b, c ; `a ** 2`) calculés ici, pour que
/// l'enveloppe les compare à Python au bit près.
#[pyfunction]
fn simplify3d_probe(vals: Vec<(f64, f64, f64)>) -> Vec<(f64, f64)> {
    let two = std::hint::black_box(2.0_f64);
    vals.into_iter().map(|(a, b, c)| (pysum3(a, b, c), a.powf(two))).collect()
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("SIMPLIFY_API", SIMPLIFY_API)?;
    m.add_function(wrap_pyfunction!(simplify3d, m)?)?;
    m.add_function(wrap_pyfunction!(simplify3d_row, m)?)?;
    m.add_function(wrap_pyfunction!(simplify3d_probe, m)?)?;
    Ok(())
}
