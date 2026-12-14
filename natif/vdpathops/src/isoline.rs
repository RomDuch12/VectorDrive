//! Courbes de niveau d'une carte (carrés marchants) : le noyau de `cam/mill3d.py` (`iso_segments`), appelé à chaque
//! palier des ébauches 3D (zone usinable et région de chaque niveau). Deuxième poste de l'ébauche 3D d'une pièce STL
//! après la simplification des passes (round rrust3).
//!
//! Origine : VectorDrive, `vectordrive/cam/mill3d.py` (MIT OR Apache-2.0), porté ici en Rust tel quel — même carte
//! bordée de « dehors », mêmes cas (coins dedans : bas-gauche 1, bas-droite 2, haut-droite 4, haut-gauche 8), mêmes
//! points interpolés sur les bords, même ordre des segments que le code numpy (par cas dans l'ordre de `_CASES`, puis
//! les cols 5 et 10 selon le centre, cases dans l'ordre des lignes). Rien n'est repris des projets « craft ».
//!
//! Identité au bit près : les calculs de numpy sont élément par élément (soustraction, division, produit, somme de
//! quatre valeurs de gauche à droite puis division par 4) ; les mêmes opérations IEEE sont faites ici, sans FMA.
//! L'enveloppe Python (`cam/isoline_native.py`) compare les deux chemins sur une sonde au premier appel et garde le
//! code numpy au moindre écart.

use pyo3::buffer::PyBuffer;
use pyo3::exceptions::PyMemoryError;
use pyo3::prelude::*;
use pyo3::types::PyByteArray;

use crate::simplify::alloc;

/// Version des fonctions de courbes de niveau (lue par `cam/isoline_native.py`).
pub const ISOLINE_API: i32 = 1;

/// Cartes plus grandes (cases) : laissées au code numpy.
const MAX_CELLS: usize = 200_000_000;
/// En dessous, le verrou global de Python est gardé (comme `FREE_GIL_CELLS` de `stamp.rs` : pas d'effet de convoi
/// avec un autre fil Python occupé pour les petites cartes).
const GIL_MIN: usize = 50_000;

/// Allocation ratée pendant le calcul sans le verrou : MemoryError une fois le verrou repris.
struct NoMemory;

fn reserve<T>(v: &mut Vec<T>, n: usize) -> Result<(), NoMemory> {
    v.try_reserve_exact(n).map_err(|_| NoMemory)
}

/// Ordre des cas simples et leurs couples de bords (`_CASES` de `cam/mill3d.py`).
const CASES: [(u8, &[(u8, u8)]); 12] = [
    (1, &[(3, 0)]),
    (2, &[(0, 1)]),
    (3, &[(3, 1)]),
    (4, &[(1, 2)]),
    (6, &[(0, 2)]),
    (7, &[(3, 2)]),
    (8, &[(2, 3)]),
    (9, &[(0, 2)]),
    (11, &[(1, 2)]),
    (12, &[(3, 1)]),
    (13, &[(0, 1)]),
    (14, &[(3, 0)]),
];
/// Cols : (cas, couples si le centre est dedans, couples sinon) (`_SADDLE`).
const SADDLES: [(u8, &[(u8, u8)], &[(u8, u8)]); 2] =
    [(5, &[(0, 1), (2, 3)], &[(3, 0), (1, 2)]), (10, &[(3, 0), (1, 2)], &[(0, 1), (2, 3)])];

struct Map {
    p: Vec<f64>, // carte bordée (ny + 2) × (nx + 2)
    w: usize,    // nx + 2
    x0: f64,
    y0: f64,
    res: f64,
}

impl Map {
    /// Les coins (a, b, c, d) de la case (j, i) : bas-gauche, bas-droite, haut-droite, haut-gauche.
    #[inline]
    fn corners(&self, j: usize, i: usize) -> (f64, f64, f64, f64) {
        let r0 = j * self.w;
        let r1 = r0 + self.w;
        (self.p[r0 + i], self.p[r0 + i + 1], self.p[r1 + i + 1], self.p[r1 + i])
    }

    /// Point du bord `e` de la case (j, i), comme les tableaux `edges` du code numpy.
    #[inline]
    fn edge(&self, j: usize, i: usize, e: u8) -> (f64, f64) {
        let (a, b, c, d) = self.corners(j, i);
        let res = self.res;
        let xa = self.x0 + ((i as i64 - 1) as f64) * res;
        let xb = self.x0 + (i as f64) * res;
        let ya = self.y0 + ((j as i64 - 1) as f64) * res;
        let yb = self.y0 + (j as f64) * res;
        match e {
            0 => (xa + res * (a / (a - b)), ya),
            1 => (xb, ya + res * (b / (b - c))),
            2 => (xa + res * (d / (d - c)), yb),
            _ => (xa, ya + res * (a / (a - d))),
        }
    }
}

/// Groupe de la case (j, i) : 1..15 = cas ; 16, 17 = col 5 dedans / dehors ; 18, 19 = col 10 dedans / dehors ;
/// None : pas de courbe (cas 0 et 15).
#[inline]
fn group_of(map: &Map, j: usize, i: usize) -> Option<usize> {
    let (a, b, c, d) = map.corners(j, i);
    let k = (a <= 0.0) as u8 + 2 * (b <= 0.0) as u8 + 4 * (c <= 0.0) as u8 + 8 * (d <= 0.0) as u8;
    if k == 0 || k == 15 {
        return None;
    }
    Some(if k == 5 || k == 10 {
        let centre = (a + b + c + d) / 4.0;
        let base = if k == 5 { 16 } else { 18 };
        if centre <= 0.0 { base } else { base + 1 }
    } else {
        k as usize
    })
}

/// Segments à plat [px, py, qx, qy]… dans l'ordre du code numpy ; la carte bordée est déjà remplie.
fn segments(map: &Map, ny: usize, nx: usize) -> Result<Vec<f64>, NoMemory> {
    let (hj, wi) = (ny + 1, nx + 1);
    let mut count = [0usize; 20];
    for j in 0..hj {
        for i in 0..wi {
            if let Some(g) = group_of(map, j, i) {
                count[g] += 1;
            }
        }
    }
    let mut groups: Vec<Vec<(u32, u32)>> = Vec::new();
    reserve(&mut groups, 20)?;
    for &n in &count {
        let mut v = Vec::new();
        reserve(&mut v, n)?;
        groups.push(v);
    }
    for j in 0..hj {
        for i in 0..wi {
            if let Some(g) = group_of(map, j, i) {
                groups[g].push((j as u32, i as u32));
            }
        }
    }
    let pairs_of = |g: usize| if g >= 16 { 2 } else if CASES.iter().any(|(k, _)| *k as usize == g) { 1 } else { 0 };
    let total: usize = (0..20).map(|g| count[g] * pairs_of(g) * 4).sum();
    let mut out = Vec::new();
    reserve(&mut out, total)?;
    let mut add = |cells: &[(u32, u32)], pairs: &[(u8, u8)]| {
        for &(e1, e2) in pairs {
            for &(j, i) in cells {
                let (px, py) = map.edge(j as usize, i as usize, e1);
                let (qx, qy) = map.edge(j as usize, i as usize, e2);
                out.extend_from_slice(&[px, py, qx, qy]);
            }
        }
    };
    for (k, pairs) in CASES {
        add(&groups[k as usize], pairs);
    }
    for (s, (k, inside, outside)) in SADDLES.iter().enumerate() {
        let base = 16 + 2 * s;
        debug_assert!(*k == 5 || *k == 10);
        add(&groups[base], inside);
        add(&groups[base + 1], outside);
    }
    Ok(out)
}

/// `mill3d.iso_segments(F, g)` : F tableau numpy float64 (ny, nx) ; rend les segments (m, 2, 2) en octets float64
/// (bytearray), ou None : pas traité (au code numpy).
#[pyfunction]
fn isoline_segments<'py>(
    py: Python<'py>,
    f: &Bound<'py, PyAny>,
    x0: f64,
    y0: f64,
    res: f64,
) -> PyResult<Option<Bound<'py, PyByteArray>>> {
    let Ok(b) = PyBuffer::<f64>::get(f) else {
        return Ok(None);
    };
    let foreign = if cfg!(target_endian = "little") { [b'>', b'!'] } else { [b'<', b'<'] };
    if b.dimensions() != 2 || b.format().to_bytes().first().is_some_and(|c| foreign.contains(c)) {
        return Ok(None);
    }
    let (ny, nx) = (b.shape()[0], b.shape()[1]);
    if ny == 0 || nx == 0 || (ny + 1).saturating_mul(nx + 1) > MAX_CELLS {
        return Ok(None);
    }
    // carte bordée remplie directement depuis le tampon (une seule copie de la carte), verrou tenu
    let w = nx + 2;
    let mut p: Vec<f64> = alloc((ny + 2) * w)?;
    p.resize((ny + 2) * w, 1.0);
    let put = |p: &mut Vec<f64>, j: usize, i: usize, v: f64| {
        let v = if v.is_finite() { v } else { 1.0 };
        p[(j + 1) * w + i + 1] = if v == 0.0 { -1e-12 } else { v };
    };
    if let Some(s) = b.as_slice(py) {
        for j in 0..ny {
            for i in 0..nx {
                put(&mut p, j, i, s[j * nx + i].get());
            }
        }
    } else {
        let v: Vec<f64> = b.to_vec(py)?; // tableau à pas (rare) : copie contiguë d'abord
        for j in 0..ny {
            for i in 0..nx {
                put(&mut p, j, i, v[j * nx + i]);
            }
        }
    }
    drop(b);
    let map = Map { p, w, x0, y0, res };
    let segs = if ny * nx >= GIL_MIN {
        py.allow_threads(|| segments(&map, ny, nx))
    } else {
        segments(&map, ny, nx)
    }
    .map_err(|_| PyMemoryError::new_err("mémoire insuffisante"))?;
    let raw = PyByteArray::new_with(py, segs.len() * 8, |buf| {
        for (dst, v) in buf.chunks_exact_mut(8).zip(&segs) {
            dst.copy_from_slice(&v.to_ne_bytes());
        }
        Ok(())
    })?;
    Ok(Some(raw))
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("ISOLINE_API", ISOLINE_API)?;
    m.add_function(wrap_pyfunction!(isoline_segments, m)?)?;
    Ok(())
}
