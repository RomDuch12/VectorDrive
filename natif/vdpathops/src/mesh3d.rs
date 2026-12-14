//! Maillages 3D : lancer de rayon sur des triangles et distances minimales entre un point, des segments et des
//! triangles, pour la mesure de distances en 3D. L'enveloppe Python est `vectordrive/core/mesh_native.py`, qui
//! porte le même calcul en numpy (repli et référence des essais).
//!
//! Code repris de SolidCraft 0.30.0, commit 3c80639 (tangency-labs/solidcraft, © 2026 SolidCraft contributors),
//! sous licence MIT OR Apache-2.0, utilisé ici sous MIT (texte : `licences/solidcraft-LICENSE-MIT.txt`). Fichiers d'origine,
//! tous de la crate `solidcraft-geom` :
//! - `crates/geom/src/bvh.rs` : `Bvh::new` (arbre de boîtes, coupe à la médiane sur l'axe le plus étendu des
//!   centres, 4 éléments par feuille) et `Bvh::visit_pairs` (descente de deux arbres à la fois, la paire la plus
//!   proche d'abord, la borne qui se resserre élague ce qui attend) ;
//! - `crates/geom/src/mesh_distance.rs` : `TriangleSet::closest`, `box_gap`, `closest_on_segments` (Ericson,
//!   « Real-Time Collision Detection », 5.1.9), `segment_through`, `triangle_distance` ;
//! - `crates/geom/src/mesh.rs` : `RayFrame::new`, `RayFrame::hit` (essai rayon-triangle « étanche » : le rayon
//!   ramené sur son axe dominant, un rayon qui passe par une arête ou un sommet commun n'est jamais perdu).
//!
//! Repris tel quel (aux types près) : la construction de l'arbre, la descente des paires, segment contre segment,
//! la traversée d'un triangle par un segment, l'essai rayon-triangle, l'ordre des essais d'une paire de
//! triangles. Adapté : `Vec3` / `Aabb3` remplacés par des tableaux `[f64; 3]` et `[f64; 6]` (aucune crate) ;
//! comparaisons sur les carrés des distances ; boîte de chaque élément essayée avant le calcul exact ; segments
//! contre segments et segments contre triangles ajoutés sur le même arbre ; triangle aplati traité comme son
//! plus long côté ; gros ensembles partagés entre les cœurs (`std::thread::scope`, borne commune atomique) avec
//! un résultat qui ne dépend pas de l'ordre des fils ; rayon : t ≥ 0 accepté (SolidCraft : t > 1e-9) et balayage
//! direct des triangles (l'arbre ne se rembourse pas pour un seul rayon sur un tableau passé à chaque appel).
//! Non repris : `closest_on_triangle` de `crates/geom/src/compare.rs` (Ericson 5.1.5), qui perd sa précision sur
//! les triangles effilés ; réécrit ici (`point_on_tri` : pied de la perpendiculaire, sinon les trois côtés).
//!
//! Échange avec Python : tableaux numpy `float64` contigus lus par le protocole tampon — triangles (m, 3, 3),
//! segments (n, 2, 3), points (3,). Un gros calcul se fait sans le verrou de Python (module `gil`). Entrées :
//! - forme ou type inattendu, point ou rayon non fini, direction nulle : `ValueError` ;
//! - élément (triangle, segment) dont une coordonnée n'est pas finie ou dépasse 1e60 en valeur absolue : ignoré ;
//! - ensemble vide, ou dont tous les éléments sont ignorés : `None` pour le rayon, `ValueError` pour les distances ;
//! - triangle aplati (sommets alignés ou confondus : hauteur sous 1e-8 fois le plus long côté) : jamais touché
//!   par un rayon ; pour les distances, c'est son plus long côté (un segment, ou un point).
//!
//! Précision : celle des flottants (de l'ordre de 1e-15 fois la taille) sur des triangles ordinaires ; elle se
//! perd comme l'inverse du rapport hauteur / longueur d'un triangle effilé (2e-11 fois sa longueur pour un
//! rapport de 1e-6), jusqu'à 1e-8 au seuil où il est tenu pour aplati.

use std::sync::atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering::Relaxed};
use std::sync::Mutex;

use pyo3::buffer::PyBuffer;
use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;

use crate::gil;

/// Version de ces fonctions (lue par `core/mesh_native.py` : un moteur plus ancien n'est pas employé).
pub const MESH3D_API: i32 = 1;

/// Au-delà de cette valeur absolue, une coordonnée est tenue pour non finie (les produits de quatre longueurs
/// des tests d'Ericson ne débordent jamais).
const LIMIT: f64 = 1e60;
/// Éléments par feuille de l'arbre (SolidCraft : `LEAF`).
const LEAF: usize = 4;
/// Marge de l'élagage : une paire à la distance du meilleur n'est jamais écartée par un arrondi.
const SLACK: f64 = 1.0 + 1e-12;
/// Triangle aplati : carré de l'aire double ≤ DEG × (carré du plus long côté)², soit une hauteur sous 1e-8 fois
/// le plus long côté. En deçà, la normale calculée n'a plus de sens ; le triangle ne s'écarte de son plus long
/// côté que de cette hauteur.
const DEG: f64 = 1e-16;
/// Longueur au carré tenue pour nulle (SolidCraft : `TINY`).
const TINY: f64 = 1e-300;
/// Éléments à partir desquels deux ensembles sont partagés entre les cœurs.
const PARALLEL_ITEMS: usize = 8192;
/// Triangles en dessous desquels le rayon garde le verrou de Python (module `gil` : ≈ 33 ns par triangle).
const GIL_MIN_RAY: usize = 65_536;
/// De même pour la distance d'un point aux triangles (≈ 80 ns par triangle).
const GIL_MIN_POINT: usize = 32_768;
/// Éléments des deux ensembles en dessous desquels une distance garde le verrou (1 000 + 1 000 ≈ 0,4 ms,
/// 10 000 + 10 000 ≈ 10 ms).
const GIL_MIN_SETS: usize = 8_192;

type V = [f64; 3];
/// Boîte : mini x y z puis maxi x y z.
type Bx = [f64; 6];

#[inline(always)]
fn sub(a: V, b: V) -> V {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}

#[inline(always)]
fn add(a: V, b: V) -> V {
    [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
}

#[inline(always)]
fn mul(a: V, s: f64) -> V {
    [a[0] * s, a[1] * s, a[2] * s]
}

#[inline(always)]
fn dot(a: V, b: V) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

#[inline(always)]
fn cross(a: V, b: V) -> V {
    [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
}

#[inline(always)]
fn len2(a: V) -> f64 {
    dot(a, a)
}

#[inline(always)]
fn clamp01(x: f64) -> f64 {
    if x < 0.0 {
        0.0
    } else if x > 1.0 {
        1.0
    } else {
        x
    }
}

/// Coordonnées toutes finies et dans la limite (NaN : faux).
fn usable(v: &[f64]) -> bool {
    v.iter().all(|x| x.abs() <= LIMIT)
}

fn v3(v: &[f64], k: usize) -> V {
    match v.get(k..k + 3) {
        Some(s) => [s[0], s[1], s[2]],
        None => [0.0; 3],
    }
}

// --- éléments -----------------------------------------------------------------------------------------------------

/// Un triangle, sa normale `n` = ab × ac et son carré `nn` ; aplati (`deg`), il vaut son plus long côté `s0`–`s1`.
#[derive(Clone, Copy)]
struct Tri {
    a: V,
    b: V,
    c: V,
    n: V,
    nn: f64,
    deg: bool,
    s0: V,
    s1: V,
}

fn tri_of(v: &[f64]) -> Tri {
    let (a, b, c) = (v3(v, 0), v3(v, 3), v3(v, 6));
    let (lab, lbc, lca) = (len2(sub(b, a)), len2(sub(c, b)), len2(sub(a, c)));
    let (s0, s1, l) = if lab >= lbc && lab >= lca {
        (a, b, lab)
    } else if lbc >= lca {
        (b, c, lbc)
    } else {
        (c, a, lca)
    };
    let n = cross(sub(b, a), sub(c, a));
    let nn = len2(n);
    Tri { a, b, c, n, nn, deg: nn <= DEG * l * l, s0, s1 }
}

fn tri_box(t: &Tri) -> Bx {
    let mut b = [0.0; 6];
    for k in 0..3 {
        b[k] = t.a[k].min(t.b[k]).min(t.c[k]);
        b[k + 3] = t.a[k].max(t.b[k]).max(t.c[k]);
    }
    b
}

#[derive(Clone, Copy)]
struct Seg {
    p: V,
    q: V,
}

fn seg_box(s: &Seg) -> Bx {
    let mut b = [0.0; 6];
    for k in 0..3 {
        b[k] = s.p[k].min(s.q[k]);
        b[k + 3] = s.p[k].max(s.q[k]);
    }
    b
}

// --- tests géométriques (SolidCraft : mesh_distance.rs) -------------------------------------------------------------

/// Le point du segment a–b le plus proche de p.
fn closest_on_segment(p: V, a: V, b: V) -> V {
    let ab = sub(b, a);
    let l = len2(ab);
    if !(l > TINY) {
        return a;
    }
    add(a, mul(ab, clamp01(dot(sub(p, a), ab) / l)))
}

/// Le point x du plan du triangle est-il dans le triangle (bords compris) ? Le test de SolidCraft
/// `segment_through` : x du bon côté des trois côtés.
#[inline(always)]
fn inside(x: V, t: &Tri) -> bool {
    dot(cross(sub(t.b, t.a), sub(x, t.a)), t.n) >= 0.0
        && dot(cross(sub(t.c, t.b), sub(x, t.b)), t.n) >= 0.0
        && dot(cross(sub(t.a, t.c), sub(x, t.c)), t.n) >= 0.0
}

/// Le point du triangle le plus proche de p : le pied de la perpendiculaire s'il tombe dans le triangle, sinon le
/// plus proche des trois côtés (aplati : de son plus long côté). SolidCraft (`closest_on_triangle`, Ericson
/// 5.1.5) passe par des coordonnées barycentriques, qui se dégradent vite sur un triangle effilé : distance fausse
/// de 2e-6 fois la longueur pour une hauteur de 1e-6 fois la longueur, de 1e-3 pour 1e-7 (mesuré contre un calcul
/// exact). Ici l'erreur reste proportionnelle à 1e-16 / (hauteur / longueur) : 2e-11 et 2e-10 dans ces deux cas.
fn point_on_tri(p: V, t: &Tri) -> V {
    if t.deg {
        return closest_on_segment(p, t.s0, t.s1);
    }
    let f = sub(p, mul(t.n, dot(t.n, sub(p, t.a)) / t.nn));
    if inside(f, t) {
        return f;
    }
    let mut q = closest_on_segment(p, t.a, t.b);
    let mut d = len2(sub(p, q));
    for (u, v) in [(t.b, t.c), (t.c, t.a)] {
        let q2 = closest_on_segment(p, u, v);
        let d2 = len2(sub(p, q2));
        if d2 < d {
            q = q2;
            d = d2;
        }
    }
    q
}

/// Les points les plus proches des segments p0–p1 et q0–q1 (SolidCraft `closest_on_segments`, Ericson 5.1.9).
fn closest_on_segments(p0: V, p1: V, q0: V, q1: V) -> (V, V) {
    let (d1, d2, r) = (sub(p1, p0), sub(q1, q0), sub(p0, q0));
    let (a, e, f) = (len2(d1), len2(d2), dot(d2, r));
    let (s, t) = if a <= TINY && e <= TINY {
        (0.0, 0.0)
    } else if a <= TINY {
        (0.0, clamp01(f / e))
    } else {
        let c = dot(d1, r);
        if e <= TINY {
            (clamp01(-c / a), 0.0)
        } else {
            let b = dot(d1, d2);
            let den = a * e - b * b;
            let mut s = if den > TINY * (a * e).max(1.0) { clamp01((b * f - c * e) / den) } else { 0.0 };
            let mut t = (b * s + f) / e;
            if t < 0.0 {
                t = 0.0;
                s = clamp01(-c / a);
            } else if t > 1.0 {
                t = 1.0;
                s = clamp01((b - c) / a);
            }
            (s, t)
        }
    };
    (add(p0, mul(d1, s)), add(q0, mul(d2, t)))
}

/// Où le segment p–q traverse le triangle (pas s'il est dans son plan ; SolidCraft `segment_through`).
fn segment_through(p: V, q: V, t: &Tri) -> Option<V> {
    if t.deg {
        return None;
    }
    let (dp, dq) = (dot(t.n, sub(p, t.a)), dot(t.n, sub(q, t.a)));
    if (dp > 0.0 && dq > 0.0) || (dp < 0.0 && dq < 0.0) || dp == dq {
        return None;
    }
    let x = add(p, mul(sub(q, p), dp / (dp - dq)));
    if inside(x, t) { Some(x) } else { None }
}

/// La paire de points la plus proche vue jusqu'ici (carré de la distance).
struct Keep {
    d2: f64,
    a: V,
    b: V,
}

impl Keep {
    fn new(a: V, b: V) -> Keep {
        Keep { d2: f64::INFINITY, a, b }
    }

    #[inline(always)]
    fn take(&mut self, a: V, b: V) {
        let d2 = len2(sub(a, b));
        if d2 < self.d2 {
            *self = Keep { d2, a, b };
        }
    }

    fn out(self) -> (f64, V, V) {
        (self.d2, self.a, self.b)
    }
}

fn seg_seg(s: &Seg, t: &Seg) -> (f64, V, V) {
    let (a, b) = closest_on_segments(s.p, s.q, t.p, t.q);
    (len2(sub(a, b)), a, b)
}

/// Segment contre triangle : 0 au point où il le traverse ; sinon ses bouts contre le triangle, puis lui-même
/// contre les trois côtés.
fn seg_tri(s: &Seg, t: &Tri) -> (f64, V, V) {
    if let Some(x) = segment_through(s.p, s.q, t) {
        return (0.0, x, x);
    }
    let mut k = Keep::new(s.p, t.a);
    k.take(s.p, point_on_tri(s.p, t));
    k.take(s.q, point_on_tri(s.q, t));
    for (u, v) in [(t.a, t.b), (t.b, t.c), (t.c, t.a)] {
        let (a, b) = closest_on_segments(s.p, s.q, u, v);
        k.take(a, b);
    }
    k.out()
}

/// Triangle contre triangle (SolidCraft `triangle_distance`) : 0 au point où un côté de l'un traverse l'autre ;
/// sinon les sommets de chacun contre l'autre, puis les neuf paires de côtés.
fn tri_tri(s: &Tri, t: &Tri) -> (f64, V, V) {
    let es = [(s.a, s.b), (s.b, s.c), (s.c, s.a)];
    let et = [(t.a, t.b), (t.b, t.c), (t.c, t.a)];
    for (p, q) in es {
        if let Some(x) = segment_through(p, q, t) {
            return (0.0, x, x);
        }
    }
    for (p, q) in et {
        if let Some(x) = segment_through(p, q, s) {
            return (0.0, x, x);
        }
    }
    let mut k = Keep::new(s.a, t.a);
    for p in [s.a, s.b, s.c] {
        k.take(p, point_on_tri(p, t));
    }
    for q in [t.a, t.b, t.c] {
        k.take(point_on_tri(q, s), q);
    }
    for (p0, p1) in es {
        for (q0, q1) in et {
            let (a, b) = closest_on_segments(p0, p1, q0, q1);
            k.take(a, b);
        }
    }
    k.out()
}

// --- rayon (SolidCraft : mesh.rs, `RayFrame`) -------------------------------------------------------------------------

/// Le rayon dans le repère de l'essai étanche : son axe dominant devient z ; x et y suivent dans l'ordre,
/// échangés quand le rayon va vers −z (repère direct).
struct RayFrame {
    o: V,
    k: [usize; 3],
    s: [f64; 3],
}

impl RayFrame {
    /// `None` pour une direction nulle ou non finie.
    fn new(o: V, dir: V) -> Option<RayFrame> {
        let a = [dir[0].abs(), dir[1].abs(), dir[2].abs()];
        let kz = if a[0] >= a[1] && a[0] >= a[2] {
            0
        } else if a[1] >= a[2] {
            1
        } else {
            2
        };
        let dz = dir[kz];
        if !(dz.is_finite() && dz != 0.0) {
            return None;
        }
        let (mut kx, mut ky) = ((kz + 1) % 3, (kz + 2) % 3);
        if dz < 0.0 {
            std::mem::swap(&mut kx, &mut ky);
        }
        Some(RayFrame { o, k: [kx, ky, kz], s: [dir[kx] / dz, dir[ky] / dz, 1.0 / dz] })
    }

    #[inline(always)]
    fn frame(&self, p: V) -> (f64, f64, f64) {
        let q = sub(p, self.o);
        let z = q[self.k[2]];
        (q[self.k[0]] - self.s[0] * z, q[self.k[1]] - self.s[1] * z, self.s[2] * z)
    }

    /// Le paramètre t du point touché (o + t·d), t ≥ 0 ; `None` : manqué, derrière, ou triangle aplati.
    #[inline(always)]
    fn hit(&self, pa: V, pb: V, pc: V) -> Option<f64> {
        let ((ax, ay, az), (bx, by, bz), (cx, cy, cz)) = (self.frame(pa), self.frame(pb), self.frame(pc));
        let u = cx * by - cy * bx;
        let v = ax * cy - ay * cx;
        let w = bx * ay - by * ax;
        if (u < 0.0 || v < 0.0 || w < 0.0) && (u > 0.0 || v > 0.0 || w > 0.0) {
            return None;
        }
        let det = u + v + w;
        if det == 0.0 {
            return None;
        }
        let t = (u * az + v * bz + w * cz) / det;
        if t.is_finite() && t >= 0.0 { Some(t) } else { None }
    }
}

/// Le premier triangle touché : (t, indice dans le tableau reçu) ; à t égal, le plus petit indice.
fn ray_scan(tris: &[f64], o: V, d: V) -> Option<(f64, usize)> {
    let frame = RayFrame::new(o, d)?;
    let mut best: Option<(f64, usize)> = None;
    for (i, v) in tris.chunks_exact(9).enumerate() {
        if !usable(v) {
            continue;
        }
        if let Some(t) = frame.hit(v3(v, 0), v3(v, 3), v3(v, 6)) {
            if best.map_or(true, |(bt, _)| t < bt) && !tri_of(v).deg {
                best = Some((t, i));
            }
        }
    }
    best
}

// --- arbre de boîtes (SolidCraft : bvh.rs) ----------------------------------------------------------------------------

const EMPTY: Bx = [f64::INFINITY, f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY];

fn union(a: &Bx, b: &Bx) -> Bx {
    [a[0].min(b[0]), a[1].min(b[1]), a[2].min(b[2]), a[3].max(b[3]), a[4].max(b[4]), a[5].max(b[5])]
}

fn centre(b: &Bx) -> V {
    [0.5 * (b[0] + b[3]), 0.5 * (b[1] + b[4]), 0.5 * (b[2] + b[5])]
}

/// Carré de l'écart entre deux boîtes (0 si elles se touchent ; SolidCraft `box_gap`).
#[inline(always)]
fn gap2(a: &Bx, b: &Bx) -> f64 {
    let mut g = 0.0;
    for k in 0..3 {
        let d = (b[k] - a[k + 3]).max(a[k] - b[k + 3]).max(0.0);
        g += d * d;
    }
    g
}

fn diag2(b: &Bx) -> f64 {
    len2([b[3] - b[0], b[4] - b[1], b[5] - b[2]])
}

#[derive(Clone, Copy)]
struct Node {
    bx: Bx,
    /// Feuille : le premier de ses `count` éléments dans `order`. Sinon ses enfants sont `first` et `first + 1`.
    first: u32,
    count: u32,
}

struct Bvh {
    nodes: Vec<Node>,
    order: Vec<u32>,
}

impl Bvh {
    /// L'arbre des boîtes (toutes finies, au moins une) : coupe à la médiane sur l'axe le plus étendu des centres.
    fn new(boxes: &[Bx]) -> Bvh {
        let mut order: Vec<u32> = (0..boxes.len() as u32).collect();
        let blank = Node { bx: EMPTY, first: 0, count: 0 };
        let mut nodes = vec![blank];
        let mut todo = vec![(0usize, 0usize, order.len())];
        while let Some((n, start, end)) = todo.pop() {
            let span = &mut order[start..end];
            let mut bounds = EMPTY;
            let mut centres = EMPTY;
            for &i in span.iter() {
                let b = &boxes[i as usize];
                bounds = union(&bounds, b);
                let c = centre(b);
                centres = union(&centres, &[c[0], c[1], c[2], c[0], c[1], c[2]]);
            }
            let size = [centres[3] - centres[0], centres[4] - centres[1], centres[5] - centres[2]];
            let axis = if size[0] >= size[1] && size[0] >= size[2] {
                0
            } else if size[1] >= size[2] {
                1
            } else {
                2
            };
            if span.len() <= LEAF || !(size[axis] > 0.0) {
                nodes[n] = Node { bx: bounds, first: start as u32, count: span.len() as u32 };
                continue;
            }
            let key = |i: &u32| {
                let b = &boxes[*i as usize];
                0.5 * (b[axis] + b[axis + 3])
            };
            let mid = span.len() / 2;
            span.select_nth_unstable_by(mid, |a, b| key(a).total_cmp(&key(b)));
            let left = nodes.len();
            nodes.push(blank);
            nodes.push(blank);
            nodes[n] = Node { bx: bounds, first: left as u32, count: 0 };
            todo.push((left, start, start + mid));
            todo.push((left + 1, start + mid, end));
        }
        Bvh { nodes, order }
    }

    fn items(&self, n: &Node) -> &[u32] {
        &self.order[n.first as usize..(n.first + n.count) as usize]
    }
}

// --- plus proche paire de deux ensembles (SolidCraft : `TriangleSet::closest`, `Bvh::visit_pairs`) -------------------

#[derive(Clone, Copy)]
struct Best {
    d2: f64,
    i: u32,
    j: u32,
    a: V,
    b: V,
}

impl Best {
    fn none() -> Best {
        Best { d2: f64::INFINITY, i: u32::MAX, j: u32::MAX, a: [0.0; 3], b: [0.0; 3] }
    }

    /// Meilleur : plus près, ou aussi près avec une paire d'indices plus petite (résultat sans égard à l'ordre
    /// de visite).
    fn beaten_by(&self, d2: f64, i: u32, j: u32) -> bool {
        d2 < self.d2 || (d2 == self.d2 && (i, j) < (self.i, self.j))
    }
}

/// La borne commune (bits d'un flottant ≥ 0 : même ordre que les entiers) et l'arrêt dès qu'une distance nulle
/// est trouvée.
struct Shared {
    bound: AtomicU64,
    done: AtomicBool,
}

struct Sets<'a, F> {
    ta: &'a Bvh,
    tb: &'a Bvh,
    ba: &'a [Bx],
    bb: &'a [Bx],
    pair: &'a F,
}

/// Descente des deux arbres depuis la paire de nœuds `start` : la paire d'enfants la plus proche d'abord ; une
/// paire de boîtes plus loin que la meilleure distance connue est laissée.
fn search<F: Fn(u32, u32) -> (f64, V, V)>(s: &Sets<F>, start: (u32, u32), sh: &Shared, best: &mut Best) {
    let far = |g: f64| g > f64::from_bits(sh.bound.load(Relaxed)) * SLACK;
    let mut stack = vec![start];
    while let Some((i, j)) = stack.pop() {
        if sh.done.load(Relaxed) {
            return;
        }
        let (a, b) = (&s.ta.nodes[i as usize], &s.tb.nodes[j as usize]);
        if far(gap2(&a.bx, &b.bx)) {
            continue;
        }
        if a.count > 0 && b.count > 0 {
            for &x in s.ta.items(a) {
                for &y in s.tb.items(b) {
                    if far(gap2(&s.ba[x as usize], &s.bb[y as usize])) {
                        continue;
                    }
                    let (d2, pa, pb) = (s.pair)(x, y);
                    if best.beaten_by(d2, x, y) {
                        *best = Best { d2, i: x, j: y, a: pa, b: pb };
                        sh.bound.fetch_min(d2.to_bits(), Relaxed);
                        if d2 == 0.0 {
                            sh.done.store(true, Relaxed);
                            return;
                        }
                    }
                }
            }
            continue;
        }
        // on coupe le nœud qui n'est pas une feuille, ou le plus grand
        let split_a = a.count == 0 && (b.count > 0 || diag2(&a.bx) >= diag2(&b.bx));
        let (p, q) = if split_a { ((a.first, j), (a.first + 1, j)) } else { ((i, b.first), (i, b.first + 1)) };
        let key = |(x, y): (u32, u32)| {
            let (bx, by) = (&s.ta.nodes[x as usize].bx, &s.tb.nodes[y as usize].bx);
            (gap2(bx, by), len2(sub(centre(bx), centre(by))))
        };
        // la paire la plus proche est dépilée la première
        if key(p) <= key(q) {
            stack.push(q);
            stack.push(p);
        } else {
            stack.push(p);
            stack.push(q);
        }
    }
}

/// Fils de calcul au plus (cœurs de la machine, au plus 16).
fn workers() -> usize {
    std::thread::available_parallelism().map(|n| n.get()).unwrap_or(1).clamp(1, 16)
}

/// `job` sur `nw` fils, le fil appelant compris ; si le système refuse un fil, ceux qui tournent font tout.
fn on_threads<J: Fn() + Sync>(nw: usize, job: J) {
    let job = &job;
    std::thread::scope(|sc| {
        for _ in 1..nw {
            if std::thread::Builder::new().spawn_scoped(sc, job).is_err() {
                break;
            }
        }
        job();
    });
}

/// La paire la plus proche des éléments de deux ensembles (boîtes `ba`, `bb` ; `pair` : carré de la distance et
/// points d'une paire). Distance non nulle : de toutes les paires à cette distance, celle d'indices les plus
/// petits, quel que soit le nombre de fils. Distance nulle : la première trouvée.
fn closest_pair<F: Fn(u32, u32) -> (f64, V, V) + Sync>(ba: &[Bx], bb: &[Bx], pair: &F) -> Best {
    let (ta, tb) = (Bvh::new(ba), Bvh::new(bb));
    let s = Sets { ta: &ta, tb: &tb, ba, bb, pair };
    let sh = Shared { bound: AtomicU64::new(f64::INFINITY.to_bits()), done: AtomicBool::new(false) };
    let nw = workers();
    if nw <= 1 || ba.len() + bb.len() < PARALLEL_ITEMS || ba.len().min(bb.len()) < 64 {
        let mut best = Best::none();
        search(&s, (0, 0), &sh, &mut best);
        return best;
    }
    // sous-arbres du premier ensemble, chacun contre tout le second : un morceau par fil, les plus proches d'abord
    let mut front = vec![0u32];
    while front.len() < 4 * nw {
        let mut next = Vec::with_capacity(2 * front.len());
        for &n in &front {
            let node = &ta.nodes[n as usize];
            if node.count == 0 {
                next.push(node.first);
                next.push(node.first + 1);
            } else {
                next.push(n);
            }
        }
        if next.len() == front.len() {
            break;
        }
        front = next;
    }
    let root = tb.nodes[0].bx;
    front.sort_by(|x, y| gap2(&ta.nodes[*x as usize].bx, &root).total_cmp(&gap2(&ta.nodes[*y as usize].bx, &root)));
    let turn = AtomicUsize::new(0);
    let total = Mutex::new(Best::none());
    on_threads(nw, || {
        let mut best = Best::none();
        loop {
            let k = turn.fetch_add(1, Relaxed);
            let Some(&n) = front.get(k) else { break };
            search(&s, (n, 0), &sh, &mut best);
        }
        let mut t = total.lock().unwrap_or_else(|e| e.into_inner());
        if t.beaten_by(best.d2, best.i, best.j) {
            *t = best;
        }
    });
    let t = total.lock().unwrap_or_else(|e| e.into_inner());
    *t
}

// --- échange avec Python ----------------------------------------------------------------------------------------------

/// Un tableau numpy float64 contigu : (3,) si `rows` est faux, sinon (n, …`tail`).
fn read(obj: &Bound<'_, PyAny>, name: &str, tail: &[usize], rows: bool) -> PyResult<Vec<f64>> {
    let wanted = || {
        let t: Vec<String> = tail.iter().map(|n| n.to_string()).collect();
        let shape = if rows { format!("(n, {})", t.join(", ")) } else { format!("({},)", t.join(", ")) };
        PyValueError::new_err(format!("{name} : tableau numpy float64 contigu de forme {shape} attendu"))
    };
    let b = PyBuffer::<f64>::get(obj).map_err(|_| wanted())?;
    // `PyBuffer::<f64>::get` ne regarde pas l'ordre des octets : un tableau de l'autre boutisme (`>f8` sur un
    // poste petit-boutiste) serait lu à l'envers sans erreur
    let foreign = if cfg!(target_endian = "little") { [b'>', b'!'] } else { [b'<', b'<'] };
    if b.format().to_bytes().first().is_some_and(|c| foreign.contains(c)) {
        return Err(wanted());
    }
    let sh = b.shape();
    let lead = usize::from(rows);
    if sh.len() != tail.len() + lead || sh[lead..] != *tail || !b.is_c_contiguous() {
        return Err(wanted());
    }
    if b.item_count() == 0 {
        return Ok(Vec::new());
    }
    if b.item_count() / tail.iter().product::<usize>().max(1) > (u32::MAX / 2) as usize {
        return Err(PyValueError::new_err(format!("{name} : trop d'éléments")));
    }
    b.to_vec(obj.py())
}

fn point(obj: &Bound<'_, PyAny>, name: &str) -> PyResult<V> {
    let v = read(obj, name, &[3], false)?;
    if v.len() != 3 || !usable(&v) {
        return Err(PyValueError::new_err(format!("{name} : trois coordonnées finies attendues")));
    }
    Ok(v3(&v, 0))
}

fn tris_of(v: &[f64]) -> Vec<Tri> {
    v.chunks_exact(9).filter(|c| usable(c)).map(tri_of).collect()
}

fn segs_of(v: &[f64]) -> Vec<Seg> {
    v.chunks_exact(6).filter(|c| usable(c)).map(|c| Seg { p: v3(c, 0), q: v3(c, 3) }).collect()
}

/// Le calcul, sans le verrou de Python si `big` ; une panique (jamais attendue) devient une erreur Python ordinaire.
fn free<T: Send>(py: Python<'_>, big: bool, f: impl FnOnce() -> T + Send) -> PyResult<T> {
    gil::run(py, big, || std::panic::catch_unwind(std::panic::AssertUnwindSafe(f)))
        .map_err(|_| PyRuntimeError::new_err("mesh3d : erreur interne du calcul"))
}

type Dist = (f64, (f64, f64, f64), (f64, f64, f64));

fn dist_out(name: &str, best: Best) -> PyResult<Dist> {
    if !best.d2.is_finite() {
        return Err(PyValueError::new_err(format!("{name} : aucun élément valide")));
    }
    let (a, b) = (best.a, best.b);
    Ok((best.d2.sqrt(), (a[0], a[1], a[2]), (b[0], b[1], b[2])))
}

/// ray_tris(tris, o, d) -> (t, i) ou None
///
/// Premier triangle de `tris` (m, 3, 3) touché par la demi-droite o + t·d (t ≥ 0, d non normé : t se compte en
/// longueurs de d) ; i est l'indice du triangle dans `tris`. À t égal, le plus petit indice. Les deux faces d'un
/// triangle arrêtent le rayon. Un rayon qui passe par une arête ou un sommet communs à des triangles voisins en
/// touche toujours un (pas de fuite entre deux triangles) ; sur le bord libre d'un triangle, l'arrondi décide.
/// None : rien de touché (ou aucun triangle). Triangle aplati ou contenant le rayon dans son plan : pas touché.
/// Triangle à coordonnée non finie : ignoré. ValueError : formes, o ou d non finis, d nul.
#[pyfunction]
fn ray_tris(
    py: Python<'_>,
    tris: &Bound<'_, PyAny>,
    o: &Bound<'_, PyAny>,
    d: &Bound<'_, PyAny>,
) -> PyResult<Option<(f64, usize)>> {
    let t = read(tris, "tris", &[3, 3], true)?;
    let (o, d) = (point(o, "o")?, point(d, "d")?);
    if d == [0.0; 3] {
        return Err(PyValueError::new_err("d : direction nulle"));
    }
    free(py, t.len() / 9 >= GIL_MIN_RAY, move || ray_scan(&t, o, d))
}

/// dist_point_tris(p, tris) -> (d, q)
///
/// Distance du point p (3,) aux triangles `tris` (m, 3, 3) et le point q le plus proche (sur un triangle). À
/// distance égale, le triangle de plus petit indice. Triangle aplati : son plus long côté. Triangle à coordonnée
/// non finie : ignoré. ValueError : formes, p non fini, aucun triangle valide.
#[pyfunction]
fn dist_point_tris(py: Python<'_>, p: &Bound<'_, PyAny>, tris: &Bound<'_, PyAny>) -> PyResult<(f64, (f64, f64, f64))> {
    let p = point(p, "p")?;
    let t = read(tris, "tris", &[3, 3], true)?;
    let best = free(py, t.len() / 9 >= GIL_MIN_POINT, move || {
        let mut best: Option<(f64, V)> = None;
        for c in t.chunks_exact(9).filter(|c| usable(c)) {
            let q = point_on_tri(p, &tri_of(c));
            let d2 = len2(sub(p, q));
            if best.map_or(true, |(b, _)| d2 < b) {
                best = Some((d2, q));
            }
        }
        best
    })?;
    match best {
        Some((d2, q)) => Ok((d2.sqrt(), (q[0], q[1], q[2]))),
        None => Err(PyValueError::new_err("tris : aucun élément valide")),
    }
}

/// dist_segs_segs(a, b) -> (d, pa, pb)
///
/// Distance minimale entre les segments `a` (n, 2, 3) et les segments `b` (k, 2, 3), avec le point pa sur `a` et
/// le point pb sur `b` (0 s'ils se coupent). Segment de longueur nulle : un point. Segment à coordonnée non
/// finie : ignoré. ValueError : formes, un ensemble sans segment valide.
#[pyfunction]
fn dist_segs_segs(py: Python<'_>, a: &Bound<'_, PyAny>, b: &Bound<'_, PyAny>) -> PyResult<Dist> {
    let (a, b) = (read(a, "a", &[2, 3], true)?, read(b, "b", &[2, 3], true)?);
    let best = free(py, a.len() / 6 + b.len() / 6 >= GIL_MIN_SETS, move || {
        let (sa, sb) = (segs_of(&a), segs_of(&b));
        if sa.is_empty() || sb.is_empty() {
            return Best::none();
        }
        let (ba, bb): (Vec<Bx>, Vec<Bx>) = (sa.iter().map(seg_box).collect(), sb.iter().map(seg_box).collect());
        closest_pair(&ba, &bb, &|i, j| seg_seg(&sa[i as usize], &sb[j as usize]))
    })?;
    dist_out("a, b", best)
}

/// dist_segs_tris(segs, tris) -> (d, pa, pb)
///
/// Distance minimale entre les segments `segs` (n, 2, 3) et les triangles `tris` (m, 3, 3), avec le point pa sur
/// un segment et le point pb sur un triangle (0 si un segment traverse ou touche un triangle). Triangle aplati :
/// son plus long côté. Élément à coordonnée non finie : ignoré. ValueError : formes, un ensemble sans élément
/// valide.
#[pyfunction]
fn dist_segs_tris(py: Python<'_>, segs: &Bound<'_, PyAny>, tris: &Bound<'_, PyAny>) -> PyResult<Dist> {
    let (a, b) = (read(segs, "segs", &[2, 3], true)?, read(tris, "tris", &[3, 3], true)?);
    let best = free(py, a.len() / 6 + b.len() / 9 >= GIL_MIN_SETS, move || {
        let (sa, tb) = (segs_of(&a), tris_of(&b));
        if sa.is_empty() || tb.is_empty() {
            return Best::none();
        }
        let (ba, bb): (Vec<Bx>, Vec<Bx>) = (sa.iter().map(seg_box).collect(), tb.iter().map(tri_box).collect());
        closest_pair(&ba, &bb, &|i, j| seg_tri(&sa[i as usize], &tb[j as usize]))
    })?;
    dist_out("segs, tris", best)
}

/// dist_tris_tris(a, b) -> (d, pa, pb)
///
/// Distance minimale entre les triangles `a` (m, 3, 3) et les triangles `b` (k, 3, 3), avec le point pa sur `a`
/// et le point pb sur `b` ; 0 s'ils se coupent ou se touchent (pa = pb, un point commun). Triangle aplati : son
/// plus long côté. Triangle à coordonnée non finie : ignoré. ValueError : formes, un ensemble sans triangle
/// valide. Arbre de boîtes sur chaque ensemble ; gros ensembles partagés entre les cœurs.
#[pyfunction]
fn dist_tris_tris(py: Python<'_>, a: &Bound<'_, PyAny>, b: &Bound<'_, PyAny>) -> PyResult<Dist> {
    let (a, b) = (read(a, "a", &[3, 3], true)?, read(b, "b", &[3, 3], true)?);
    let best = free(py, a.len() / 9 + b.len() / 9 >= GIL_MIN_SETS, move || {
        let (ta, tb) = (tris_of(&a), tris_of(&b));
        if ta.is_empty() || tb.is_empty() {
            return Best::none();
        }
        let (ba, bb): (Vec<Bx>, Vec<Bx>) = (ta.iter().map(tri_box).collect(), tb.iter().map(tri_box).collect());
        closest_pair(&ba, &bb, &|i, j| tri_tri(&ta[i as usize], &tb[j as usize]))
    })?;
    dist_out("a, b", best)
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("MESH3D_API", MESH3D_API)?;
    m.add_function(wrap_pyfunction!(ray_tris, m)?)?;
    m.add_function(wrap_pyfunction!(dist_point_tris, m)?)?;
    m.add_function(wrap_pyfunction!(dist_segs_segs, m)?)?;
    m.add_function(wrap_pyfunction!(dist_segs_tris, m)?)?;
    m.add_function(wrap_pyfunction!(dist_tris_tris, m)?)?;
    Ok(())
}
