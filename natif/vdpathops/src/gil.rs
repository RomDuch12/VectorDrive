//! Verrou global de Python (GIL) : relâché seulement pour un calcul assez long.
//!
//! Rendre le verrou pendant un calcul court coûte cher dès qu'un autre fil Python travaille (index de formes,
//! sauvegarde, assistant…) : cet autre fil le prend, et le fil appelant doit ensuite attendre l'intervalle de
//! bascule de Python pour le reprendre — 5 ms demandées, environ 15,6 ms sous Windows (pas de l'horloge). Un appel
//! de quelques µs devenait ainsi 100 à 3000 fois plus lent (« effet de convoi », mesures dans les notes du round
//! rrust4). Chaque fonction estime donc son travail avant de calculer et ne relâche le verrou qu'au-delà d'un seuil
//! (de l'ordre de 2 à 5 ms de calcul) : en dessous, le calcul est plus court que la bascule elle-même, et les
//! autres fils n'attendent pas plus longtemps qu'une bascule ordinaire.

use pyo3::marker::Ungil;
use pyo3::prelude::*;

/// Version de cette règle (lue par les essais : un moteur plus ancien relâche le verrou à chaque appel).
pub const CONVOY_API: i32 = 1;

/// `f` sans le verrou de Python si `free`, sinon avec (calcul court).
#[inline]
pub(crate) fn run<T: Ungil, F: Ungil + FnOnce() -> T>(py: Python<'_>, free: bool, f: F) -> T {
    if free {
        py.allow_threads(f)
    } else {
        f()
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("CONVOY_API", CONVOY_API)?;
    Ok(())
}
