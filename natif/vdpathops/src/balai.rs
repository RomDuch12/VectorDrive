//! Le noyau rapide des tuiles de `linkprev` (cartes `float32`, fraise droite ou cône) : « ce morceau enlève-t-il plus de
//! `lim` ? » (`hits`) et « la carte suit l'outil » (`cut`). Mêmes réponses et mêmes cartes, au bit près, que
//! `stamp::run`, une cellule à la fois : les cellules sont triées par paquets de huit en simple précision, avec une marge
//! bien plus large que l'erreur commise ; seules celles que ce tri laisse dans le doute sont calculées comme là-bas.
//!
//! Deux écritures du tri : AVX2 quand le processeur l'a (décidé à l'exécution), une boucle ordinaire sinon. Le résultat
//! n'en dépend pas : le tri ne fait qu'écarter des cellules, avec la même marge.

use crate::stamp::{exact, StampTool};

/// Cellules d'un paquet.
const N: usize = 8;

/// Une tuile : première cellule, pas d'une ligne à l'autre (cellules), les colonnes se suivent.
#[derive(Clone, Copy)]
pub(crate) struct Tile {
    pub p: *mut f32,
    pub rs: isize,
    pub x0: f64,
    pub y0: f64,
}

/// Un segment et son outil, prêts pour le tri.
pub(crate) struct Quick<'a> {
    tool: &'a StampTool,
    a: [f64; 3],
    v: [f64; 3],
    l2: f64,
    along: bool,
    /// place prise sur un segment vertical (0 : le départ, 1 : l'arrivée)
    t0: f64,
    res: f64,
    /// profil : cote = max(0, d − p1) / p2 (fraise droite : p1 infini)
    p1: f64,
    p2: f64,
    /// en simple : segment (vx, vy, vz), 1/l², ajout à t, cote du départ, p1, 1/p2, rayons (au plus, au moins)
    vx: f32,
    vy: f32,
    vz: f32,
    inv: f32,
    add: f32,
    az: f32,
    p1s: f32,
    ip2: f32,
    near: f32,
    sure: f32,
    ramp: [f32; N],
    /// erreur au plus de la cote triée (mm)
    margin: f64,
    /// écart au plus entre la cote faite avec `sqrt(d²)` et celle faite avec `hypot`, comme numpy (mm)
    eps: f64,
}

/// Les colonnes d'une ligne que l'outil peut toucher (`stamp::band`), ou None.
type Band<'a> = &'a dyn Fn(f64) -> Option<(i64, i64)>;

impl<'a> Quick<'a> {
    /// None : au calcul une à une (autre outil, valeur hors de l'ordinaire, marge plus large que `most`).
    pub fn new(a: [f64; 3], b: [f64; 3], r: f64, res: f64, tool: &'a StampTool, t0: f64, most: f64) -> Option<Quick<'a>> {
        let (p1, p2) = tool.wedge()?;
        let v = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
        let l2 = v[0] * v[0] + v[1] * v[1];
        let along = l2 > 1e-18;
        let l = l2.sqrt();
        let far = r + l + 4.0 * res;                     // de `a` à une cellule de la fenêtre, au plus
        let steep = if along { v[2].abs() / l } else { 0.0 };
        // l'erreur : 2⁻²⁴ ≈ 6e-8 par opération, une quinzaine d'opérations au plus sur des longueurs d'au plus `far` ;
        // 4e-6 en couvre quatre fois le compte
        let margin = 4e-6 * (far * (1.0 + 1.0 / p2 + steep) + a[2].abs() + b[2].abs());
        // d à 4 × 2⁻⁵³ près, puis une division et une somme : 1e-15 × (d / p2 + |cote|), pris dix fois
        let eps = 1e-14 * (far * (1.0 + 1.0 / p2) + a[2].abs() + b[2].abs());
        let sane = far < 1e4 && a.iter().chain(&v).all(|c| c.abs() < 1e6) && res > 1e-6 && tool.rlim < 1e4;
        if !sane || !(margin <= most) {
            return None;
        }
        let md = 4e-6 * far.max(tool.rlim);
        let mut ramp = [0.0f32; N];
        for (k, c) in ramp.iter_mut().enumerate() {
            *c = (k as f64 * res) as f32;
        }
        Some(Quick {
            tool, a, v, l2, along, t0, res, p1, p2,
            vx: v[0] as f32,
            vy: v[1] as f32,
            vz: v[2] as f32,
            inv: if along { (1.0 / l2) as f32 } else { 0.0 },
            add: if along { 0.0 } else { t0 as f32 },
            az: a[2] as f32,
            p1s: p1 as f32,
            ip2: (1.0 / p2) as f32,
            near: (tool.rlim + md) as f32,
            sure: (tool.rlim - md) as f32,
            ramp,
            margin,
            eps,
        })
    }

    /// La cote de l'outil au-dessus de la cellule (i, y).
    fn at(&self, x0: f64, i: i64, y: f64) -> f64 {
        exact(self.a, self.v, self.l2, self.along, self.t0, x0 + (i as f64) * self.res, y, self.tool)
    }
}

/// Le tri d'un paquet ; `p` : ses cellules, `x` la première, comptée de `a`, `dy` la ligne.
trait Lanes {
    /// (Cellules qui dépassent peut-être `lo`, cellules qui dépassent sûrement `hi`), un bit chacune.
    unsafe fn ask(q: &Quick, p: *const f32, x: f32, dy: f32, lo: f32, hi: f32) -> (u32, u32);

    /// Le paquet descendu à l'outil dans `out`, en double précision, et les cellules à finir une à une (sa première
    /// cellule : colonne `i`, ligne `y`). La cote rangée est en simple : quand la cote approchée (`sqrt`) et la cote
    /// exacte (`hypot`) ne peuvent s'arrondir qu'au même nombre, c'est lui.
    unsafe fn settle(q: &Quick, p: *const f32, out: *mut f32, x0: f64, i: i64, y: f64) -> u32;
}

/// Une cellule à la fois.
struct Plain;

impl Lanes for Plain {
    #[inline(always)]
    unsafe fn ask(q: &Quick, p: *const f32, x: f32, dy: f32, lo: f32, hi: f32) -> (u32, u32) {
        let (mut may, mut hit) = (0u32, 0u32);
        for k in 0..N {
            let x = x + q.ramp[k];
            let t = clip01((x * q.vx + dy * q.vy) * q.inv + q.add);
            let (px, py) = (x - t * q.vx, dy - t * q.vy);
            let d = (px * px + py * py).sqrt();
            let e = *p.add(k) - (q.az + t * q.vz + (d - q.p1s).max(0.0) * q.ip2);
            may |= u32::from(e > lo && d < q.near) << k;
            hit |= u32::from(e > hi && d < q.sure) << k;
        }
        (may, hit)
    }

    #[inline(always)]
    unsafe fn settle(q: &Quick, p: *const f32, out: *mut f32, x0: f64, i: i64, y: f64) -> u32 {
        let ([ax, ay, az], [vx, vy, vz]) = (q.a, q.v);
        let mut doubt = 0u32;
        for k in 0..N {
            let h = *p.add(k);
            let x = x0 + ((i + k as i64) as f64) * q.res;
            let t = if q.along { clip01d(((x - ax) * vx + (y - ay) * vy) / q.l2) } else { q.t0 };
            let (px, py) = (x - (ax + t * vx), y - (ay + t * vy));
            let d2 = px * px + py * py;
            let v = az + t * vz + (d2.sqrt() - q.p1).max(0.0) / q.p2;
            let (lo, hi) = ((v - q.eps) as f32, (v + q.eps) as f32);
            *out.add(k) = if d2 <= q.tool.hi2 && lo < h { lo } else { h };
            doubt |= u32::from(d2 <= q.tool.hi2 && (lo != hi || d2 >= q.tool.lo2)) << k;
        }
        doubt
    }
}

#[inline(always)]
fn clip01(t: f32) -> f32 {
    let t = if t > 0.0 { t } else { 0.0 };
    if t < 1.0 { t } else { 1.0 }
}

#[inline(always)]
fn clip01d(t: f64) -> f64 {
    let t = if t > 0.0 { t } else { 0.0 };
    if t < 1.0 { t } else { 1.0 }
}

/// Le processeur a-t-il AVX2 ? (VECTORDRIVE_TAMPON_SANS_AVX : non, pour les essais)
fn avx() -> bool {
    #[cfg(target_arch = "x86_64")]
    {
        static HERE: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
        *HERE.get_or_init(|| {
            std::arch::is_x86_feature_detected!("avx2") && std::env::var_os("VECTORDRIVE_TAMPON_SANS_AVX").is_none()
        })
    }
    #[cfg(not(target_arch = "x86_64"))]
    false
}

/// Une ligne d'une tuile, par paquets : `f(première colonne, cellules utiles, paquet, sa place depuis a)` ; vrai : arrêt.
/// Les cellules qui manquent au dernier paquet sont à −∞ (rien à y enlever).
#[inline(always)]
unsafe fn along(q: &Quick, g: &Tile, j: i64, (c0, c1): (i64, i64),
                mut f: impl FnMut(i64, usize, *const f32, f32) -> bool) -> bool {
    let row = g.p.offset(j as isize * g.rs);
    let mut i = c0;
    while i <= c1 {
        let n = ((c1 - i + 1) as usize).min(N);
        let x = ((g.x0 + (i as f64) * q.res) - q.a[0]) as f32;
        let p = row.offset(i as isize) as *const f32;
        let mut short = [f32::NEG_INFINITY; N];
        let p = if n < N {
            for (k, c) in short.iter_mut().enumerate().take(n) {
                *c = *p.add(k);
            }
            short.as_ptr()
        } else {
            p
        };
        if f(i, n, p, x) {
            return true;
        }
        i += N as i64;
    }
    false
}

#[inline(always)]
unsafe fn hits_by<L: Lanes>(q: &Quick, g: &Tile, w: [i64; 4], lim: f64, band: Band) -> bool {
    let [_, _, j0, j1] = w;
    let (lo, hi) = ((lim - q.margin) as f32, (lim + q.margin) as f32);
    // depuis la ligne de l'arrivée, de part et d'autre : la matière est presque toujours devant l'outil
    let mid = (((q.a[1] + q.v[1] - g.y0) / q.res) as i64).clamp(j0, j1);
    for k in 0..=(j1 - j0) {
        for j in if k == 0 { [mid, -1] } else { [mid + k, mid - k] } {
            if j < j0 || j > j1 {
                continue;
            }
            let y = g.y0 + (j as f64) * q.res;
            let Some(cols) = band(y) else { continue };
            let dy = (y - q.a[1]) as f32;
            if along(q, g, j, cols, |i, _, p, x| {
                let (may, hit) = L::ask(q, p, x, dy, lo, hi);
                hit != 0 || (may != 0 && each(may).any(|k| f64::from(*p.add(k)) - q.at(g.x0, i + k as i64, y) > lim))
            }) {
                return true;
            }
        }
    }
    false
}

#[inline(always)]
unsafe fn spread_by<L: Lanes>(q: &Quick, g: &Tile, w: [i64; 4], lim: f64, band: Band) -> Option<[i64; 4]> {
    let lo = (lim - q.margin) as f32;
    let mut out: Option<[i64; 4]> = None;
    for j in w[2]..=w[3] {
        let y = g.y0 + (j as f64) * q.res;
        let Some(cols) = band(y) else { continue };
        let dy = (y - q.a[1]) as f32;
        along(q, g, j, cols, |i, n, p, x| {
            if L::ask(q, p, x, dy, lo, lo).0 != 0 {      // au paquet près
                let (a, b) = (i, i + n as i64 - 1);
                out = Some(out.map_or([a, b, j, j], |o| [o[0].min(a), o[1].max(b), o[2], j]));
            }
            false
        });
    }
    out
}

#[inline(always)]
unsafe fn cut_by<L: Lanes>(q: &Quick, g: &Tile, w: [i64; 4], band: Band) {
    let lo = -q.margin as f32;
    for j in w[2]..=w[3] {
        let y = g.y0 + (j as f64) * q.res;
        let Some(cols) = band(y) else { continue };
        let dy = (y - q.a[1]) as f32;
        let row = g.p.offset(j as isize * g.rs);
        along(q, g, j, cols, |i, n, p, x| {
            if L::ask(q, p, x, dy, lo, lo).0 == 0 {
                return false;
            }
            let mut new = [0.0f32; N];
            let doubt = L::settle(q, p, new.as_mut_ptr(), g.x0, i, y);
            for k in each(doubt) {
                let (h, v) = (*p.add(k), q.at(g.x0, i + k as i64, y));
                new[k] = if f64::from(h) <= v { h } else { v as f32 };
            }
            std::ptr::copy_nonoverlapping(new.as_ptr(), row.offset(i as isize), n);
            false
        });
    }
}

/// Le segment enlève-t-il plus de `lim` quelque part dans la fenêtre `w` (i0, i1, j0, j1) de la tuile ?
///
/// # Safety
/// `w` est dans la tuile.
pub(crate) unsafe fn hits(q: &Quick, g: &Tile, w: [i64; 4], lim: f64, band: Band) -> bool {
    #[cfg(target_arch = "x86_64")]
    if avx() {
        return fast::hits(q, g, w, lim, band);
    }
    hits_by::<Plain>(q, g, w, lim, band)
}

/// Un rectangle de la fenêtre `w` hors duquel le segment n'enlève nulle part plus de `lim` ; None : nulle part.
///
/// # Safety
/// `w` est dans la tuile.
pub(crate) unsafe fn spread(q: &Quick, g: &Tile, w: [i64; 4], lim: f64, band: Band) -> Option<[i64; 4]> {
    #[cfg(target_arch = "x86_64")]
    if avx() {
        return fast::spread(q, g, w, lim, band);
    }
    spread_by::<Plain>(q, g, w, lim, band)
}

/// La fenêtre `w` de la tuile descendue à l'outil.
///
/// # Safety
/// `w` est dans la tuile.
pub(crate) unsafe fn cut(q: &Quick, g: &Tile, w: [i64; 4], band: Band) {
    #[cfg(target_arch = "x86_64")]
    if avx() {
        return fast::cut(q, g, w, band);
    }
    cut_by::<Plain>(q, g, w, band)
}

/// Les rangs des bits levés.
#[inline(always)]
fn each(mut bits: u32) -> impl Iterator<Item = usize> {
    std::iter::from_fn(move || {
        (bits != 0).then(|| {
            let k = bits.trailing_zeros() as usize;
            bits &= bits - 1;
            k
        })
    })
}

/// Le même tri en AVX2, huit (ou quatre) cellules à la fois. Ses méthodes sont fondues dans les fonctions du bas, les
/// seules compilées pour ce processeur : ne les appeler que par elles.
#[cfg(target_arch = "x86_64")]
mod fast {
    use std::arch::x86_64::*;

    use super::{Band, Lanes, Quick, Tile};

    struct Avx2;

    impl Lanes for Avx2 {
        #[inline(always)]
        unsafe fn ask(q: &Quick, p: *const f32, x: f32, dy: f32, lo: f32, hi: f32) -> (u32, u32) {
            let one = |c: f32| _mm256_set1_ps(c);
            let zero = _mm256_setzero_ps();
            let x = _mm256_add_ps(one(x), _mm256_loadu_ps(q.ramp.as_ptr()));
            let t = _mm256_mul_ps(_mm256_add_ps(_mm256_mul_ps(x, one(q.vx)), one(dy * q.vy)), one(q.inv));
            let t = _mm256_min_ps(_mm256_max_ps(_mm256_add_ps(t, one(q.add)), zero), one(1.0));
            let px = _mm256_sub_ps(x, _mm256_mul_ps(t, one(q.vx)));
            let py = _mm256_sub_ps(one(dy), _mm256_mul_ps(t, one(q.vy)));
            let d = _mm256_sqrt_ps(_mm256_add_ps(_mm256_mul_ps(px, px), _mm256_mul_ps(py, py)));
            let up = _mm256_mul_ps(_mm256_max_ps(_mm256_sub_ps(d, one(q.p1s)), zero), one(q.ip2));
            let v = _mm256_add_ps(_mm256_add_ps(one(q.az), _mm256_mul_ps(t, one(q.vz))), up);
            let e = _mm256_sub_ps(_mm256_loadu_ps(p), v);
            let may = _mm256_and_ps(_mm256_cmp_ps::<_CMP_GT_OQ>(e, one(lo)), _mm256_cmp_ps::<_CMP_LT_OQ>(d, one(q.near)));
            let hit = _mm256_and_ps(_mm256_cmp_ps::<_CMP_GT_OQ>(e, one(hi)), _mm256_cmp_ps::<_CMP_LT_OQ>(d, one(q.sure)));
            (_mm256_movemask_ps(may) as u32, _mm256_movemask_ps(hit) as u32)
        }

        #[inline(always)]
        unsafe fn settle(q: &Quick, p: *const f32, out: *mut f32, x0: f64, i: i64, y: f64) -> u32 {
            let mut doubt = 0u32;
            let one = |c: f64| _mm256_set1_pd(c);
            let (zero, [ax, ay, az], [vx, vy, vz]) = (_mm256_setzero_pd(), q.a, q.v);
            for half in 0..2 {
                let at = _mm256_add_pd(one((i + 4 * half as i64) as f64), _mm256_setr_pd(0.0, 1.0, 2.0, 3.0));
                let x = _mm256_add_pd(one(x0), _mm256_mul_pd(at, one(q.res)));
                let t = if q.along {
                    let up = _mm256_add_pd(_mm256_mul_pd(_mm256_sub_pd(x, one(ax)), one(vx)), one((y - ay) * vy));
                    _mm256_min_pd(_mm256_max_pd(_mm256_div_pd(up, one(q.l2)), zero), one(1.0))
                } else {
                    one(q.t0)
                };
                let px = _mm256_sub_pd(x, _mm256_add_pd(one(ax), _mm256_mul_pd(t, one(vx))));
                let py = _mm256_sub_pd(one(y), _mm256_add_pd(one(ay), _mm256_mul_pd(t, one(vy))));
                let d2 = _mm256_add_pd(_mm256_mul_pd(px, px), _mm256_mul_pd(py, py));
                let up = _mm256_div_pd(_mm256_max_pd(_mm256_sub_pd(_mm256_sqrt_pd(d2), one(q.p1)), zero), one(q.p2));
                let v = _mm256_add_pd(_mm256_add_pd(one(az), _mm256_mul_pd(t, one(vz))), up);
                let inside = _mm256_cmp_pd::<_CMP_LE_OQ>(d2, one(q.tool.hi2));
                let v = _mm256_blendv_pd(one(f64::INFINITY), v, inside);     // hors de l'outil : rien ne descend
                let lo = _mm256_cvtpd_ps(_mm256_sub_pd(v, one(q.eps)));
                let hi = _mm256_cvtpd_ps(_mm256_add_pd(v, one(q.eps)));
                let edge = _mm256_cmp_pd::<_CMP_GE_OQ>(d2, one(q.tool.lo2));
                _mm_storeu_ps(out.add(4 * half), _mm_min_ps(lo, _mm_loadu_ps(p.add(4 * half))));
                let round = _mm_movemask_ps(_mm_cmpneq_ps(lo, hi)) as u32;
                doubt |= (_mm256_movemask_pd(inside) as u32 & (_mm256_movemask_pd(edge) as u32 | round)) << (4 * half);
            }
            doubt
        }
    }

    #[target_feature(enable = "avx2")]
    pub unsafe fn hits(q: &Quick, g: &Tile, w: [i64; 4], lim: f64, band: Band) -> bool {
        super::hits_by::<Avx2>(q, g, w, lim, band)
    }

    #[target_feature(enable = "avx2")]
    pub unsafe fn spread(q: &Quick, g: &Tile, w: [i64; 4], lim: f64, band: Band) -> Option<[i64; 4]> {
        super::spread_by::<Avx2>(q, g, w, lim, band)
    }

    #[target_feature(enable = "avx2")]
    pub unsafe fn cut(q: &Quick, g: &Tile, w: [i64; 4], band: Band) {
        super::cut_by::<Avx2>(q, g, w, band)
    }
}
