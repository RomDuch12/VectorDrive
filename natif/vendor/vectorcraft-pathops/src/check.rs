//! VectorDrive : contrôle d'une région rendue par le balayage, et second essai tourné.
//!
//! Le balayage de linesweeper 0.5 se trompe parfois sur des contours qui se croisent (30/12 : 4 dessins au hasard sur
//! 1 000, jusqu'à 12 mm² en trop ou en moins sur 170). Des droites de sondage, prises dans les deux sens, donnent la
//! région attendue (parité ou enroulement des contours donnés) et la région rendue ; un écart loin de tout bord est une
//! faute. Le même calcul, tourné de quelques degrés, passe alors presque toujours.

use kurbo::{Affine, BezPath, PathEl, Point};
use vectorcraft_geom::FillRule;

use crate::boolean::inside;

/// Droites de sondage dans chaque sens.
const LINES: usize = 96;
/// Un écart plus près que cela d'un bord donné n'est pas une faute (mm) : `DEFAULT_PRECISION` retire des lamelles.
const NEAR: f64 = 0.02;
/// Angles des nouveaux essais (radians), sans rapport entre eux.
pub(crate) const TURNS: [f64; 3] = [0.236_1, 1.017_3, 2.391_7];

struct Edge {
    a: Point,
    b: Point,
}

/// Les côtés d'un tracé aplati, chaque contour refermé.
fn edges(paths: &[&BezPath], tol: f64) -> Vec<Edge> {
    let mut out = Vec::new();
    for p in paths {
        let (mut at, mut start) = (Point::ZERO, Point::ZERO);
        let shut = |out: &mut Vec<Edge>, at: Point, start: Point| {
            if at != start {
                out.push(Edge { a: at, b: start });
            }
        };
        kurbo::flatten(p.iter(), tol, |el| match el {
            PathEl::MoveTo(q) => {
                shut(&mut out, at, start);
                (at, start) = (q, q);
            }
            PathEl::LineTo(q) => {
                out.push(Edge { a: at, b: q });
                at = q;
            }
            PathEl::ClosePath => {
                shut(&mut out, at, start);
                at = start;
            }
            _ => {}
        });
        shut(&mut out, at, start);
    }
    out
}

/// Pour chaque droite, les passages d'un jeu de côtés : (abscisse, sens). `flip` : droites verticales.
fn crossings(set: &[Edge], from: f64, step: f64, flip: bool, tag: usize, rows: &mut [Vec<(f64, usize, i32)>]) {
    for e in set {
        let (a, b) = if flip { ((e.a.y, e.a.x), (e.b.y, e.b.x)) } else { ((e.a.x, e.a.y), (e.b.x, e.b.y)) };
        let (lo, hi, way) = if a.1 < b.1 { (a, b, 1) } else { (b, a, -1) };
        if hi.1 <= lo.1 {
            continue;
        }
        let first = ((lo.1 - from) / step).ceil().max(0.0) as usize;
        for (k, row) in rows.iter_mut().enumerate().skip(first) {
            let y = from + step * k as f64;
            if y >= hi.1 {
                break;
            }
            row.push((lo.0 + (hi.0 - lo.0) * ((y - lo.1) / (hi.1 - lo.1)), tag, way));
        }
    }
}

fn far(p: Point, sets: &[Vec<Edge>], near: f64) -> bool {
    sets.iter().flatten().all(|e| {
        let (v, w) = (e.b - e.a, p - e.a);
        let len = v.hypot2();
        let t = if len > 0.0 { (w.dot(v) / len).clamp(0.0, 1.0) } else { 0.0 };
        (w - v * t).hypot2() > near * near
    })
}

/// `out` (contours simples) est-il la région où `pred(dans chaque entrée)` est vrai ?
pub(crate) fn holds(inputs: &[(&BezPath, FillRule)], pred: impl Fn(&[bool]) -> bool, out: &[&BezPath]) -> bool {
    let mut frame: Option<kurbo::Rect> = None;
    for p in inputs.iter().map(|i| i.0).chain(out.iter().copied()) {
        if !p.elements().is_empty() {
            let r = p.control_box();
            frame = Some(frame.map_or(r, |f| f.union(r)));
        }
    }
    let Some(frame) = frame else { return true };
    let size = frame.width().max(frame.height());
    let reach = size.max(frame.x0.abs()).max(frame.x1.abs()).max(frame.y0.abs()).max(frame.y1.abs());
    if !size.is_finite() || size < 4.0 * NEAR {
        return true;
    }
    let near = NEAR.max(1e-6 * reach);
    let tol = near / 10.0;
    let sets: Vec<Vec<Edge>> = inputs.iter().map(|i| edges(&[i.0], tol)).collect();
    let made = edges(out, tol);
    let mut mask = vec![false; inputs.len()];
    let mut wind = vec![0i32; inputs.len() + 1];
    for flip in [false, true] {
        let (lo, high) = if flip { (frame.x0, frame.x1) } else { (frame.y0, frame.y1) };
        let step = (high - lo) / LINES as f64;
        if step <= 0.0 {
            continue;
        }
        let from = lo + step * 0.481_3;                  // (à côté du milieu et des bords ronds d'un dessin)
        let mut rows: Vec<Vec<(f64, usize, i32)>> = vec![Vec::new(); LINES];
        for (tag, s) in sets.iter().enumerate() {
            crossings(s, from, step, flip, tag, &mut rows);
        }
        crossings(&made, from, step, flip, inputs.len(), &mut rows);
        for (k, row) in rows.iter_mut().enumerate() {
            row.sort_unstable_by(|p, q| p.0.total_cmp(&q.0));
            wind.fill(0);
            for i in 0..row.len() {
                let (x, tag, way) = row[i];
                wind[tag] += way;
                let Some(next) = row.get(i + 1) else { break };
                if next.0 - x <= 2.0 * near {
                    continue;
                }
                for (m, (w, (_, r))) in mask.iter_mut().zip(wind.iter().zip(inputs)) {
                    *m = inside(*r, *w);
                }
                if pred(&mask) != (wind[inputs.len()] % 2 != 0) {
                    let (u, y) = (0.5 * (x + next.0), from + step * k as f64);
                    if far(if flip { Point::new(y, u) } else { Point::new(u, y) }, &sets, near) {
                        return false;
                    }
                }
            }
        }
    }
    true
}

/// La rotation `angle` autour du milieu du cadre des entrées, et son retour.
pub(crate) fn turn(paths: &[&BezPath], angle: f64) -> (Affine, Affine) {
    let mut c = Point::ZERO;
    if let Some(p) = paths.iter().find(|p| !p.elements().is_empty()) {
        c = p.control_box().center();
    }
    (Affine::rotate_about(angle, c), Affine::rotate_about(-angle, c))
}
