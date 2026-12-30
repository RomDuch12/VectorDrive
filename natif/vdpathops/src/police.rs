//! Crénage d'une police (`core/fonts.py` : `kerning`), lu dans les octets de sa table GPOS : seules les paires demandées
//! sont cherchées. Le code Python décode toute la table en objets : jusqu'à une seconde au premier texte d'une police.
//!
//! Mêmes règles que lui : les tables de paires de la fonction « kern », dans l'ordre des recherches, extensions
//! comprises ; la première qui connaît la paire (format 1) ou la lettre de gauche (format 2) répond ; seule l'avance de
//! la lettre de gauche compte. Une table qui déborde ou d'un format inconnu : une erreur, l'appelant reprend le Python.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

/// Version de ce module, lue par `core/fonts.py`.
pub const POLICE_API: i32 = 1;

/// La table s'arrête avant ce qu'elle annonce, ou n'est pas d'un format connu.
struct Odd;
type Got<T> = Result<T, Odd>;

impl From<Odd> for PyErr {
    fn from(_: Odd) -> PyErr {
        PyValueError::new_err("table GPOS inhabituelle")
    }
}

fn u16_at(d: &[u8], at: usize) -> Got<usize> {
    let b = at.checked_add(2).and_then(|end| d.get(at..end)).ok_or(Odd)?;
    Ok(usize::from(u16::from_be_bytes([b[0], b[1]])))
}

fn u32_at(d: &[u8], at: usize) -> Got<usize> {
    Ok(u16_at(d, at)? << 16 | u16_at(d, at + 2)?)
}

/// Les tables de paires de la fonction « kern », dans l'ordre : leurs places dans la table.
fn subtables(d: &[u8]) -> Got<Vec<usize>> {
    if u16_at(d, 0)? != 1 {
        return Err(Odd);
    }
    let (features, lookups) = (u16_at(d, 6)?, u16_at(d, 8)?);
    if features == 0 || lookups == 0 {
        return Ok(Vec::new());
    }
    let mut wanted = Vec::new();
    for k in 0..u16_at(d, features)? {
        let rec = features + 2 + 6 * k;
        if d.get(rec..rec + 4).ok_or(Odd)? != b"kern" {
            continue;
        }
        let feature = features + u16_at(d, rec + 4)?;
        for i in 0..u16_at(d, feature + 2)? {
            wanted.push(u16_at(d, feature + 4 + 2 * i)?);
        }
    }
    wanted.sort_unstable();
    wanted.dedup();
    let count = u16_at(d, lookups)?;
    let mut out = Vec::new();
    for i in wanted {
        if i >= count {
            return Err(Odd);
        }
        let lookup = lookups + u16_at(d, lookups + 2 + 2 * i)?;
        let kind = u16_at(d, lookup)?;
        for k in 0..u16_at(d, lookup + 4)? {
            let (mut kind, mut sub) = (kind, lookup + u16_at(d, lookup + 6 + 2 * k)?);
            if kind == 9 {
                if u16_at(d, sub)? != 1 {
                    return Err(Odd);
                }
                kind = u16_at(d, sub + 2)?;
                sub += u32_at(d, sub + 4)?;
            }
            if kind == 2 {
                if !matches!(u16_at(d, sub)?, 1 | 2) {
                    return Err(Odd);
                }
                out.push(sub);
            }
        }
    }
    Ok(out)
}

/// Le rang du glyphe dans une table de couverture (le dernier, s'il y est deux fois : comme un dictionnaire).
fn covered(d: &[u8], at: usize, glyph: usize) -> Got<Option<usize>> {
    let (kind, n) = (u16_at(d, at)?, u16_at(d, at + 2)?);
    let mut found = None;
    match kind {
        1 => {
            for k in 0..n {
                if u16_at(d, at + 4 + 2 * k)? == glyph {
                    found = Some(k);
                }
            }
        }
        2 => {
            let mut before = 0;
            for k in 0..n {
                let rec = at + 4 + 6 * k;
                let (a, b) = (u16_at(d, rec)?, u16_at(d, rec + 2)?);
                if u16_at(d, rec + 4)? != before || b < a {
                    return Err(Odd);
                }
                if (a..=b).contains(&glyph) {
                    found = Some(before + glyph - a);
                }
                before += b - a + 1;
            }
        }
        _ => return Err(Odd),
    }
    Ok(found)
}

/// La classe du glyphe (0 : aucune).
fn class_of(d: &[u8], at: usize, glyph: usize) -> Got<usize> {
    let mut found = 0;
    match u16_at(d, at)? {
        1 => {
            let (first, n) = (u16_at(d, at + 2)?, u16_at(d, at + 4)?);
            if glyph >= first && glyph - first < n {
                found = u16_at(d, at + 6 + 2 * (glyph - first))?;
            }
        }
        2 => {
            for k in 0..u16_at(d, at + 2)? {
                let rec = at + 4 + 6 * k;
                let class = u16_at(d, rec + 4)?;
                if (u16_at(d, rec)?..=u16_at(d, rec + 2)?).contains(&glyph) && class != 0 {
                    found = class;
                }
            }
        }
        _ => return Err(Odd),
    }
    Ok(found)
}

/// L'avance d'une valeur de format `format` placée en `at` (0 si elle n'en a pas).
fn advance(d: &[u8], at: usize, format: usize) -> Got<i32> {
    if format & 4 == 0 {
        return Ok(0);
    }
    let v = u16_at(d, at + 2 * (format & 3).count_ones() as usize)?;
    Ok(i32::from(v as u16 as i16))
}

/// Ce qu'une table de paires dit de (gauche, droite) ; None : à la suivante.
fn in_subtable(d: &[u8], at: usize, left: usize, right: usize) -> Got<Option<i32>> {
    let coverage = u16_at(d, at + 2)?;
    if coverage == 0 {
        return Ok(None);
    }
    let Some(rank) = covered(d, at + coverage, left)? else { return Ok(None) };
    let (f1, f2) = (u16_at(d, at + 4)?, u16_at(d, at + 6)?);
    let size = 2 * ((f1 & 0xff).count_ones() + (f2 & 0xff).count_ones()) as usize;
    if u16_at(d, at)? == 1 {
        if rank >= u16_at(d, at + 8)? || f1 == 0 {
            return Ok(None);
        }
        let set = at + u16_at(d, at + 10 + 2 * rank)?;
        let mut found = None;
        for k in 0..u16_at(d, set)? {
            let rec = set + 2 + k * (2 + size);
            if u16_at(d, rec)? == right {
                found = Some(advance(d, rec + 2, f1)?);
            }
        }
        return Ok(found);
    }
    let class = |field: usize, glyph: usize| -> Got<usize> {
        match u16_at(d, at + field)? {
            0 => Ok(0),
            off => class_of(d, at + off, glyph),
        }
    };
    let (c1, c2) = (class(8, left)?, class(10, right)?);
    let (n1, n2) = (u16_at(d, at + 12)?, u16_at(d, at + 14)?);
    if c1 >= n1 || c2 >= n2 {
        return Ok(Some(0));
    }
    Ok(Some(advance(d, at + 16 + (c1 * n2 + c2) * size, f1)?))
}

/// Les tables de paires de la fonction « kern » d'une table GPOS.
#[pyfunction]
fn gpos_kern(table: &[u8]) -> PyResult<Vec<usize>> {
    Ok(subtables(table)?)
}

/// Le crénage de (gauche, droite), numéros de glyphes, en unités de la police.
#[pyfunction]
fn gpos_pair(table: &[u8], subs: Vec<usize>, left: usize, right: usize) -> PyResult<f64> {
    for at in subs {
        if let Some(v) = in_subtable(table, at, left, right)? {
            return Ok(f64::from(v));
        }
    }
    Ok(0.0)
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("POLICE_API", POLICE_API)?;
    m.add_function(wrap_pyfunction!(gpos_kern, m)?)?;
    m.add_function(wrap_pyfunction!(gpos_pair, m)?)?;
    Ok(())
}
