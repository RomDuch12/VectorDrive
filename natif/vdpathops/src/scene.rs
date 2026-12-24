//! Parcours du dessin pour les gestes du plan de travail (`core/scene_native.py`) : ce qui est montré et comment
//! (`ui/canvas.Canvas._rows`), les objets près d'un point ou dans un rectangle, l'encombrement et les longueurs déjà
//! connus d'une sélection, la copie de structure des pas de Défaire (`core/document.struct_copy`), les objets qui
//! portent une donnée (`brut`, `link`).
//!
//! Rien n'est gardé d'un appel à l'autre : chaque appel relit le dessin tel qu'il est, il n'y a donc rien à invalider.
//! Tout ce qui sort de l'ordinaire (classe d'objet inconnue, champ absent ou d'un autre type, groupes trop profonds)
//! rend None : l'appelant fait alors le même parcours en Python.

use pyo3::intern;
use pyo3::prelude::*;
use pyo3::types::{PyBool, PyDict, PyFloat, PyInt, PyList, PyString, PyTuple, PyType};
use std::collections::{HashMap, HashSet};

/// Version de ce module, lue par `core/scene_native.py`.
pub const SCENE_API: i32 = 1;
/// Groupes dans des groupes, au plus ; au-delà, Python (qui sait refuser une boucle).
const DEPTH: usize = 150;

/// Pourquoi un parcours s'arrête : dessin hors de l'ordinaire (None pour l'appelant), ou erreur d'une fonction Python
/// appelée (rendue telle quelle).
enum Stop {
    Odd,
    Err(PyErr),
}

impl From<PyErr> for Stop {
    fn from(_: PyErr) -> Self {
        Stop::Odd
    }
}

type R<T> = Result<T, Stop>;

fn done<T>(r: R<T>) -> PyResult<Option<T>> {
    match r {
        Ok(v) => Ok(Some(v)),
        Err(Stop::Odd) => Ok(None),
        Err(Stop::Err(e)) => Err(e),
    }
}

#[derive(Clone, Copy, PartialEq)]
enum Kind {
    Shape,
    Text,
    Image,
    Group,
}

type Any<'py> = Bound<'py, PyAny>;

fn dict_of<'py>(o: &Any<'py>) -> R<Bound<'py, PyDict>> {
    o.getattr(intern!(o.py(), "__dict__"))?.downcast_into_exact::<PyDict>().map_err(|_| Stop::Odd)
}

fn field<'py>(d: &Bound<'py, PyDict>, name: &Bound<'py, PyString>) -> R<Any<'py>> {
    d.get_item(name)?.ok_or(Stop::Odd)
}

fn list<'py>(o: Any<'py>) -> R<Bound<'py, PyList>> {
    o.downcast_into_exact::<PyList>().map_err(|_| Stop::Odd)
}

fn dict<'py>(o: Any<'py>) -> R<Bound<'py, PyDict>> {
    o.downcast_into_exact::<PyDict>().map_err(|_| Stop::Odd)
}

fn yes(o: &Any<'_>) -> R<bool> {
    match o.downcast_exact::<PyBool>() {
        Ok(b) => Ok(b.is_true()),
        Err(_) => Ok(o.is_truthy()?),
    }
}

fn int(o: &Any<'_>) -> R<i64> {
    let i = o.downcast_exact::<PyInt>().map_err(|_| Stop::Odd)?;
    Ok(i.extract::<i64>()?)
}

/// Une coordonnée : nombre à virgule (numpy compris) ou entier, comparé sans rien perdre.
fn float(o: &Any<'_>) -> R<f64> {
    if let Ok(f) = o.downcast::<PyFloat>() {
        return Ok(f.value());
    }
    let i = int(o)?;
    if i.unsigned_abs() > 1 << 53 {
        return Err(Stop::Odd);
    }
    Ok(i as f64)
}

fn addr(o: &Any<'_>) -> usize {
    o.as_ptr() as usize
}

/// Aspect d'un objet montré : tout ce dont dépendent son crayon et son remplissage.
#[derive(Clone, Copy, PartialEq)]
struct Look {
    color: usize,
    selected: bool,
    /// 0 : aucun remplissage, 1 : hachures (volume 3D), 2 : plein
    fill: u8,
    hole: bool,
    tool: i64,
}

/// Couleur d'un objet : son outil, sa couleur donnée, celle de TypeEdit ; `Document.item_color` ne lit rien d'autre.
type Tint = (i64, Option<String>, Option<(String, i64)>);

/// Les classes du dessin (`core/document.py`, `core/geom.py`).
#[pyclass(frozen, module = "vdpathops")]
pub struct Scene {
    shape: Py<PyType>,
    text: Py<PyType>,
    image: Py<PyType>,
    group: Py<PyType>,
    path: Py<PyType>,
    contour: Py<PyType>,
}

impl Scene {
    fn kind(&self, it: &Any<'_>) -> R<Kind> {
        let t = it.get_type().as_ptr();
        for (c, k) in [(&self.shape, Kind::Shape), (&self.text, Kind::Text),
            (&self.group, Kind::Group), (&self.image, Kind::Image)] {
            if c.as_ptr() == t {
                return Ok(k);
            }
        }
        Err(Stop::Odd)
    }

    /// Chaque objet terminal, dans l'ordre du dessin ; `every` : les groupes aussi (avant leurs enfants).
    fn walk<'py>(
        &self,
        items: &Bound<'py, PyList>,
        visible_only: bool,
        every: bool,
        depth: usize,
        f: &mut dyn FnMut(&Any<'py>, Kind, &Bound<'py, PyDict>) -> R<()>,
    ) -> R<()> {
        if depth > DEPTH {
            return Err(Stop::Odd);
        }
        let py = items.py();
        for it in items.iter() {
            let k = self.kind(&it)?;
            let d = dict_of(&it)?;
            if visible_only && !yes(&field(&d, intern!(py, "visible"))?)? {
                continue;
            }
            if k == Kind::Group {
                if every {
                    f(&it, k, &d)?;
                }
                self.walk(&list(field(&d, intern!(py, "children"))?)?, visible_only, every, depth + 1, f)?;
            } else {
                f(&it, k, &d)?;
            }
        }
        Ok(())
    }

    /// `item_path` d'un objet terminal ; None : une image. Un texte pas encore tracé : à Python de le tracer.
    fn path_of<'py>(&self, k: Kind, d: &Bound<'py, PyDict>) -> R<Option<Any<'py>>> {
        let py = d.py();
        let p = match k {
            Kind::Shape => field(d, intern!(py, "path"))?,
            Kind::Text => field(d, intern!(py, "outline"))?,
            _ => return Ok(None),
        };
        if p.get_type().as_ptr() != self.path.as_ptr() {
            return Err(Stop::Odd);
        }
        Ok(Some(p))
    }

    /// `bool(path)` : un de ses contours a un segment.
    fn filled(&self, path: &Any<'_>) -> R<bool> {
        let py = path.py();
        for c in list(path.getattr(intern!(py, "contours"))?)?.iter() {
            if c.get_type().as_ptr() != self.contour.as_ptr() {
                return Err(Stop::Odd);
            }
            if !list(c.getattr(intern!(py, "segments"))?)?.is_empty() {
                return Ok(true);
            }
        }
        Ok(false)
    }

    /// Mesure gardée avec le tracé (`geom._memo`), si elle vaut encore ; None sinon.
    fn memo<'py>(&self, pd: &Bound<'py, PyDict>, name: &Bound<'py, PyString>) -> R<Option<Any<'py>>> {
        let py = pd.py();
        let Some(memo) = pd.get_item(intern!(py, "_memo"))? else { return Ok(None) };
        let Some(hit) = dict(memo)?.get_item(name)? else { return Ok(None) };
        let hit = hit.downcast_into_exact::<PyTuple>().map_err(|_| Stop::Odd)?;
        let key = hit.get_item(0)?.downcast_into_exact::<PyTuple>().map_err(|_| Stop::Odd)?;
        let contours = list(field(pd, intern!(py, "contours"))?)?;
        if key.len() != 2
            || key.get_item(0)?.extract::<usize>()? != contours.as_ptr() as usize
            || key.get_item(1)?.extract::<usize>()? != contours.len() {
            return Ok(None);
        }
        Ok(Some(hit.get_item(1)?))
    }

    /// `it.bbox()` ; None : objet sans encombrement.
    fn bbox<'py>(&self, it: &Any<'py>) -> R<Option<(Bound<'py, PyTuple>, [f64; 4])>> {
        let py = it.py();
        let mut got = None;
        if it.get_type().as_ptr() == self.shape.as_ptr() {
            let p = field(&dict_of(it)?, intern!(py, "path"))?;
            if p.get_type().as_ptr() == self.path.as_ptr() {
                got = self.memo(&dict_of(&p)?, intern!(py, "bbox"))?;
            }
        }
        let b = match got {
            Some(b) => b,
            None => it.call_method0(intern!(py, "bbox")).map_err(Stop::Err)?,
        };
        if b.is_none() {
            return Ok(None);
        }
        let b = b.downcast_into_exact::<PyTuple>().map_err(|_| Stop::Odd)?;
        if b.len() != 4 {
            return Err(Stop::Odd);
        }
        let mut out = [0.0; 4];
        for (k, v) in out.iter_mut().enumerate() {
            *v = float(&b.get_item(k)?)?;
        }
        Ok(Some((b, out)))
    }

    fn copy<'py>(
        &self,
        items: &Bound<'py, PyList>,
        make: &Any<'py>,
        plain: &Bound<'py, PyDict>,
        slow: &Any<'py>,
        depth: usize,
    ) -> R<Bound<'py, PyList>> {
        if depth > DEPTH {
            return Err(Stop::Odd);
        }
        let py = items.py();
        let out = PyList::empty(py);
        for it in items.iter() {
            let cls = it.get_type();
            let ok = match self.kind(&it) {
                Ok(_) => match plain.get_item(&cls)? {
                    Some(v) => yes(&v)?,
                    None => false,
                },
                Err(_) => false,
            };
            if !ok {
                out.append(slow.call1((&it,)).map_err(Stop::Err)?)?;
                continue;
            }
            let d = dict_of(&it)?;
            let c = make.call1((&cls,))?;
            let n = dict_of(&c)?;
            n.update(d.as_mapping())?;
            n.set_item(intern!(py, "extra"), dict(field(&d, intern!(py, "extra"))?)?.copy()?)?;
            if cls.as_ptr() == self.group.as_ptr() {
                let kids = list(field(&d, intern!(py, "children"))?)?;
                n.set_item(intern!(py, "children"), self.copy(&kids, make, plain, slow, depth + 1)?)?;
            }
            out.append(c)?;
        }
        Ok(out)
    }

    /// Les tracés des objets terminaux (`document._own_paths`).
    fn paths<'py>(&self, lists: &[Bound<'py, PyList>], f: &mut dyn FnMut(Any<'py>) -> R<()>) -> R<()> {
        for items in lists {
            self.walk(items, false, false, 0, &mut |_, _, d| {
                let py = d.py();
                for name in [intern!(py, "path"), intern!(py, "outline")] {
                    if let Some(p) = d.get_item(name)? {
                        if !p.is_none() {
                            return f(p);
                        }
                    }
                }
                Ok(())
            })?;
        }
        Ok(())
    }
}

#[pymethods]
impl Scene {
    #[new]
    fn new(
        shape: Py<PyType>,
        text: Py<PyType>,
        image: Py<PyType>,
        group: Py<PyType>,
        path: Py<PyType>,
        contour: Py<PyType>,
    ) -> Self {
        Scene { shape, text, image, group, path, contour }
    }

    /// Ce que montre le plan de travail, en suites d'objets de même aspect (`Canvas._rows_py` dit lesquelles) :
    /// ([((couleur, choisi, remplissage, trou, outil), [entrées]) ou (None, objet)], nombre d'objets choisis).
    #[allow(clippy::too_many_arguments)]
    fn rows<'py>(
        &self,
        py: Python<'py>,
        layers: Vec<Bound<'py, PyList>>,
        selection: Bound<'py, PyList>,
        cache: Bound<'py, PyDict>,
        seen: Any<'py>,
        entry: Any<'py>,
        color: Any<'py>,
        fill: u8,
        stops: Bound<'py, PyDict>,
    ) -> PyResult<Option<(Bound<'py, PyList>, usize)>> {
        done((|| {
            let mut chosen = HashSet::new();
            self.walk(&selection, false, false, 0, &mut |it, _, _| {
                chosen.insert(addr(it));
                Ok(())
            })?;
            let mut colors: Vec<Any<'py>> = Vec::new();
            let mut by_tool: HashMap<i64, usize> = HashMap::new();
            let mut by_code: HashMap<String, usize> = HashMap::new();
            let mut by_tint: HashMap<Tint, usize> = HashMap::new();
            let mut now: Option<(Look, Bound<'py, PyList>)> = None;
            let out = PyList::empty(py);
            let close = |now: &mut Option<(Look, Bound<'py, PyList>)>, colors: &[Any<'py>]| -> R<()> {
                if let Some((k, es)) = now.take() {
                    out.append(((&colors[k.color], k.selected, k.fill, k.hole, k.tool), es))?;
                }
                Ok(())
            };
            for items in &layers {
                self.walk(items, true, false, 0, &mut |it, k, d| {
                    if k == Kind::Image || (!stops.is_empty() && stops.contains(addr(it))?) {
                        close(&mut now, &colors)?;
                        out.append((py.None(), it))?;
                        if k == Kind::Image {
                            return Ok(());
                        }
                    }
                    let src = field(d, if k == Kind::Shape { intern!(py, "path") } else { intern!(py, "outline") })?;
                    let mut e = None;
                    if !src.is_none() {
                        if src.get_type().as_ptr() != self.path.as_ptr() {
                            return Err(Stop::Odd);
                        }
                        if !self.filled(&src)? {
                            return Ok(());
                        }
                        if let Some(got) = cache.get_item(addr(&src))? {
                            let t = got.downcast_into_exact::<PyTuple>().map_err(|_| Stop::Odd)?;
                            if t.get_item(0)?.is(&src) {
                                e = Some(t);
                            }
                        }
                    }
                    let e = match e {
                        Some(e) => e,
                        None => {
                            let got = entry.call1((it,)).map_err(Stop::Err)?;
                            if got.is_none() {
                                return Ok(());
                            }
                            got.downcast_into_exact::<PyTuple>().map_err(|_| Stop::Odd)?
                        }
                    };
                    if !e.get_item(2)?.call_method1(intern!(py, "intersects"), (&seen,)).map_err(Stop::Err)?.is_truthy()? {
                        return Ok(());
                    }
                    let tool = int(&field(d, intern!(py, "tool"))?)?;
                    let extra = dict(field(d, intern!(py, "extra"))?)?;
                    let mut look = Look { color: 0, selected: chosen.contains(&addr(it)), fill: 0, hole: false, tool };
                    let (mut own, mut te, mut solid) = (None, None, false);
                    if !extra.is_empty() {
                        look.hole = extra.contains(intern!(py, "trou"))?;
                        solid = extra.contains(intern!(py, "solide"))?;
                        own = extra.get_item(intern!(py, "couleur"))?.filter(|v| !v.is_none());
                        te = extra.get_item(intern!(py, "te_color"))?.filter(|v| !v.is_none());
                    }
                    look.fill = if solid {
                        1
                    } else if fill == 1 || (fill == 0 && k == Kind::Shape && yes(&field(d, intern!(py, "filled"))?)?) {
                        2
                    } else {
                        0
                    };
                    let mut ask = |colors: &mut Vec<Any<'py>>| -> R<usize> {
                        let c = color.call1((it,)).map_err(Stop::Err)?;
                        // la même couleur par un autre chemin : la même suite
                        let code = c.downcast_exact::<PyString>().map_err(|_| Stop::Odd)?.to_str()?.to_owned();
                        Ok(*by_code.entry(code).or_insert_with(|| {
                            colors.push(c);
                            colors.len() - 1
                        }))
                    };
                    look.color = if own.is_none() && te.is_none() {
                        match by_tool.get(&tool) {
                            Some(c) => *c,
                            None => {
                                let c = ask(&mut colors)?;
                                by_tool.insert(tool, c);
                                c
                            }
                        }
                    } else {
                        // valeurs d'un autre type que celles que l'application y met : en Python
                        let own = match own {
                            Some(o) => Some(o.downcast_exact::<PyString>().map_err(|_| Stop::Odd)?.to_str()?.to_owned()),
                            None => None,
                        };
                        let te = match te {
                            Some(t) => {
                                if t.len()? != 2
                                    || !(t.is_exact_instance_of::<PyTuple>() || t.is_exact_instance_of::<PyList>()) {
                                    return Err(Stop::Odd);
                                }
                                let c = t.get_item(0)?;
                                let c = c.downcast_exact::<PyString>().map_err(|_| Stop::Odd)?.to_str()?.to_owned();
                                Some((c, int(&t.get_item(1)?)?))
                            }
                            None => None,
                        };
                        let tint = (tool, own, te);
                        match by_tint.get(&tint) {
                            Some(c) => *c,
                            None => {
                                let c = ask(&mut colors)?;
                                by_tint.insert(tint, c);
                                c
                            }
                        }
                    };
                    match &now {
                        Some((k, es)) if *k == look => es.append(e)?,
                        _ => {
                            close(&mut now, &colors)?;
                            now = Some((look, PyList::new(py, [e])?));
                        }
                    }
                    Ok(())
                })?;
            }
            close(&mut now, &colors)?;
            Ok((out, chosen.len()))
        })())
    }

    /// Les objets de `items` dont l'encombrement passe à moins de `tol` du rectangle.
    #[allow(clippy::too_many_arguments)]
    fn near<'py>(
        &self,
        py: Python<'py>,
        items: Bound<'py, PyList>,
        x0: f64,
        y0: f64,
        x1: f64,
        y1: f64,
        tol: f64,
    ) -> PyResult<Option<Bound<'py, PyList>>> {
        done((|| {
            let out = PyList::empty(py);
            for it in items.iter() {
                if let Some((_, b)) = self.bbox(&it)? {
                    if b[0] - tol <= x1 && x0 <= b[2] + tol && b[1] - tol <= y1 && y0 <= b[3] + tol {
                        out.append(it)?;
                    }
                }
            }
            Ok(out)
        })())
    }

    /// `bbox_union(it.bbox() for it in items)`, les nombres mêmes des encombrements ; liste vide : aucun.
    fn union<'py>(&self, items: Bound<'py, PyList>) -> PyResult<Option<Vec<Any<'py>>>> {
        done((|| {
            let mut u: Option<([f64; 4], [Bound<'py, PyTuple>; 4])> = None;
            for it in items.iter() {
                let Some((t, b)) = self.bbox(&it)? else { continue };
                match &mut u {
                    None => u = Some((b, [t.clone(), t.clone(), t.clone(), t])),
                    Some((v, from)) => {
                        // `min` et `max` de Python : à égalité, le premier
                        for k in 0..4 {
                            if if k < 2 { b[k] < v[k] } else { b[k] > v[k] } {
                                v[k] = b[k];
                                from[k] = t.clone();
                            }
                        }
                    }
                }
            }
            match u {
                None => Ok(Vec::new()),
                Some((_, from)) => Ok(from.iter().enumerate().map(|(k, t)| t.get_item(k)).collect::<PyResult<_>>()?),
            }
        })())
    }

    /// Les tracés non vides de `items`, le nombre de segments de ceux dont la mesure `name` n'est pas gardée, et toutes
    /// ces mesures, ou None s'il en manque une.
    #[allow(clippy::type_complexity)]
    fn facts<'py>(
        &self,
        py: Python<'py>,
        items: Bound<'py, PyList>,
        name: Bound<'py, PyString>,
    ) -> PyResult<Option<(Bound<'py, PyList>, usize, Option<Bound<'py, PyList>>)>> {
        done((|| {
            let (paths, values) = (PyList::empty(py), PyList::empty(py));
            let (mut todo, mut all) = (0, true);
            self.walk(&items, false, false, 0, &mut |_, k, d| {
                let Some(p) = self.path_of(k, d)? else { return Ok(()) };
                if !self.filled(&p)? {
                    return Ok(());
                }
                let pd = dict_of(&p)?;
                match self.memo(&pd, &name)? {
                    Some(v) => values.append(v)?,
                    None => {
                        all = false;
                        let kept = match pd.get_item(intern!(py, "_memo"))? {
                            Some(m) => dict(m)?.contains(&name)?,
                            None => false,
                        };
                        if !kept {
                            for c in list(field(&pd, intern!(py, "contours"))?)?.iter() {
                                todo += c.getattr(intern!(py, "segments"))?.len()?;
                            }
                        }
                    }
                }
                Ok(paths.append(p)?)
            })?;
            Ok((paths, todo, all.then_some(values)))
        })())
    }

    /// Les objets (groupes compris, à tous les niveaux) dont `extra` porte `key`.
    fn with_extra<'py>(
        &self,
        py: Python<'py>,
        items: Bound<'py, PyList>,
        key: Bound<'py, PyString>,
        visible_only: bool,
    ) -> PyResult<Option<Bound<'py, PyList>>> {
        done((|| {
            let out = PyList::empty(py);
            self.walk(&items, visible_only, true, 0, &mut |it, _, d| {
                let extra = dict(field(d, intern!(py, "extra"))?)?;
                if !extra.is_empty() && extra.contains(&key)? {
                    out.append(it)?;
                }
                Ok(())
            })?;
            Ok(out)
        })())
    }

    /// (nombre d'objets terminaux, les images parmi eux).
    fn leaves<'py>(
        &self,
        py: Python<'py>,
        lists: Vec<Bound<'py, PyList>>,
        visible_only: bool,
    ) -> PyResult<Option<(usize, Bound<'py, PyList>)>> {
        done((|| {
            let (mut n, out) = (0, PyList::empty(py));
            for items in &lists {
                self.walk(items, visible_only, false, 0, &mut |it, k, _| {
                    n += 1;
                    if k == Kind::Image {
                        out.append(it)?;
                    }
                    Ok(())
                })?;
            }
            Ok((n, out))
        })())
    }

    /// `[struct_copy(it) for it in items]` ; `make` : `object.__new__`, `plain` : {classe : copie ordinaire ?},
    /// `slow` : `struct_copy`, pour les autres objets.
    fn copies<'py>(
        &self,
        items: Bound<'py, PyList>,
        make: Any<'py>,
        plain: Bound<'py, PyDict>,
        slow: Any<'py>,
    ) -> PyResult<Option<Bound<'py, PyList>>> {
        done(self.copy(&items, &make, &plain, &slow, 0))
    }

    /// Les tracés qui disent d'où ils viennent (`_from`), déjà vérifiés (`checked`) ou non.
    fn origins<'py>(
        &self,
        py: Python<'py>,
        lists: Vec<Bound<'py, PyList>>,
        checked: bool,
    ) -> PyResult<Option<Bound<'py, PyList>>> {
        done((|| {
            let out = PyList::empty(py);
            self.paths(&lists, &mut |p| {
                if p.get_type().as_ptr() == self.path.as_ptr() {
                    if let Some(how) = dict_of(&p)?.get_item(intern!(py, "_from"))? {
                        if !how.is_none() && yes(&how.get_item(2)?)? == checked {
                            out.append(p)?;
                        }
                    }
                }
                Ok(())
            })?;
            Ok(out)
        })())
    }

    /// Ceux de `paths` qu'aucun objet de ces listes n'emploie.
    fn unused<'py>(
        &self,
        lists: Vec<Bound<'py, PyList>>,
        paths: Bound<'py, PyList>,
    ) -> PyResult<Option<Vec<Any<'py>>>> {
        done((|| {
            let mut left: HashSet<usize> = paths.iter().map(|p| addr(&p)).collect();
            self.paths(&lists, &mut |p| {
                left.remove(&addr(&p));
                Ok(())
            })?;
            Ok(paths.iter().filter(|p| left.contains(&addr(p))).collect())
        })())
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("SCENE_API", SCENE_API)?;
    m.add_class::<Scene>()
}
