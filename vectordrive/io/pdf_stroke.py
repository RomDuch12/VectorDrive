"""Contours fermés des traits d'un PDF ou d'un AI (17/12).

Un tracé peint d'un trait d'épaisseur réelle (opérateurs w, J, j, M, d et les états graphiques « gs ») donne, au
choix (F10 › Fichiers › Importer, réglage `import/traits`) :
- « filaire » (d'office, comme avant) : le tracé seul ; la plume n'est même pas lue (lecture identique à avant) ;
- « les_deux » : le tracé, et les contours fermés de son trait dans un calque à part « … · contours des traits » ;
- « contours » : les contours fermés du trait à la place du tracé (un tracé aussi rempli garde sa surface).

Les contours sont calculés comme « Vectoriser le contour » de VectorCraft : le même moteur (vectorcraft-pathops,
`outline_stroke`, porté dans le module natif), en points comme lui, sur le trait tel que la page le montre :
épaisseur dans le repère du tracé (une matrice non uniforme donne un trait d'épaisseur variable), bouts (plat, rond,
carré), jointures (angle, arrondi, biseau) et limite d'angle, tirets et leur décalage, points (tiret ou tracé de
longueur nulle à bout rond ou carré) ; coupés par le détourage du moment, puis par les aplats blancs posés dessus
(`pdf._knock_out`), comme le tracé rempli qu'ils deviennent. Chaque tracé donne ses propres contours (ce que fait
VectorCraft : deux traits qui se touchent restent deux formes) ; un tracé qui se recoupe est réuni. Sans le module
natif, ou s'il échoue : le même calcul par shapely (courbes aplaties, limite d'angle coupée à sa longueur au lieu d'un
biseau).
"""
from __future__ import annotations

import math

from ..core.document import Layer, Shape
from ..core.geom import Affine, Contour, Line, Path, circle, polyline
from . import import_choice

PT_MM = 25.4 / 72
#: réglage `import/traits`, posé au démarrage et à la fermeture des options (ui/mainwin/settings.py ; « demander » : le
#: filaire ici) ; une lecture qui porte son propre choix (`import_choice.reading`) passe devant
MODE = 'filaire'
MODES = ('filaire', 'les_deux', 'contours')
#: modes qui lisent la plume et calculent les contours
ACTIVE = ('les_deux', 'contours')
#: extra posé par la lecture (io/pdf.py) sur une forme dont le trait est peint :
#: (tracé, plume, matrice, outil, détourage en mm ou None)
KEY = 'pdf_trait'
#: extra des contours ajoutés, jusqu'au rangement des calques (`finish`)
MARK = 'pdf_contour_trait'
#: opérateurs de la plume
PEN_OPS = frozenset(('w', 'J', 'j', 'M', 'd', 'gs'))
#: plume du PDF par défaut : épaisseur, bout (J), jointure (j), limite d'angle (M), tirets, décalage des tirets
PEN = (1.0, 0, 0, 10.0, (), 0.0)
CAPS = ('butt', 'round', 'square')                       # J 0, 1, 2
JOINS = ('miter', 'round', 'bevel')                      # j 0, 1, 2
#: aplatissement des tracés à tirets, en points (1,8 µm)
DASH_TOL = 5e-3
#: fils de calcul des contours (le moteur natif relâche le verrou de Python)
WORKERS = 4
#: au-delà, les tirets d'un tracé sont abandonnés (trait plein) : un motif minuscule sur un long tracé
MAX_DASHES = 20000


def current(mode: str | None = None) -> str:
    """Le mode de cette lecture : `mode`, sinon le choix fait pour elle, sinon le réglage."""
    return import_choice.traits(MODE) if mode is None else mode


def active(mode: str | None = None) -> bool:
    return current(mode) in ACTIVE


def _obj(v):
    """Objet pointé (référence pypdf) ou l'objet lui-même."""
    return v.get_object() if hasattr(v, 'get_object') else v


def _numbers(v) -> tuple | None:
    try:
        out = tuple(float(_obj(x)) for x in _obj(v))
    except (TypeError, ValueError):
        return None
    return out if all(math.isfinite(x) for x in out) else None


def _set(pen: list, i: int, v, kind=float) -> None:
    try:
        x = kind(float(_obj(v)))
    except (TypeError, ValueError, OverflowError):
        return
    if math.isfinite(x):
        pen[i] = abs(x) if i == 0 else x


def pen_op(pen: list, op: str, operands, resources) -> None:
    """Opérateur de plume (w J j M d gs) : la plume suit ; un opérande ou un état graphique abîmé est ignoré sans
    erreur ni remarque (la lecture reste celle d'avant)."""
    try:
        if op == 'gs':
            res = _obj(resources)
            ext = _obj(res.get('/ExtGState')) if hasattr(res, 'get') else None
            gs = _obj(ext.get(operands[0])) if hasattr(ext, 'get') and operands else None
            if hasattr(gs, 'get'):
                pen_from_gstate(pen, gs)
        elif op == 'd':
            dash = _numbers(operands[0]) if len(operands) == 2 else None
            if dash is not None:
                pen[4] = dash
                _set(pen, 5, operands[1])
        elif operands:
            _set(pen, {'w': 0, 'J': 1, 'j': 2, 'M': 3}[op], operands[0], int if op in ('J', 'j') else float)
    except Exception:                                    # noqa: BLE001 — jamais d'échec de lecture pour la plume
        pass


def pen_from_gstate(pen: list, gs) -> None:
    """État graphique nommé (« /GS0 gs ») : ce qu'il dit de la plume ; chaque entrée abîmée est ignorée."""
    for key, i, kind in (('/LW', 0, float), ('/LC', 1, int), ('/LJ', 2, int), ('/ML', 3, float)):
        if key in gs:
            _set(pen, i, gs.get(key), kind)
    d = _obj(gs.get('/D')) if '/D' in gs else None
    if isinstance(d, (list, tuple)) and len(d) == 2:
        dash = _numbers(d[0])
        if dash is not None:
            pen[4] = dash
            _set(pen, 5, d[1])


def _dashes(path: Path, pattern: tuple, phase: float) -> Path | None:
    """Les tirets du tracé (contours ouverts de segments droits ; un tiret de longueur nulle : deux points
    confondus), le motif commençant à chaque sous-tracé ; None : trop de tirets (trait plein)."""
    pattern = [abs(v) for v in pattern]
    if len(pattern) % 2:
        pattern = pattern * 2
    total = sum(pattern)
    out: list = []
    for c in path.contours:
        pts = c.flatten(DASH_TOL)
        if len(pts) < 2:
            continue
        k, left = 0, pattern[0]
        skip = phase % total if total > 0 else 0.0
        while skip > 0:                                  # le décalage avance dans le motif
            if skip < left:
                left -= skip
                break
            skip -= left
            k = (k + 1) % len(pattern)
            left = pattern[k]
        cur = [pts[0]] if k % 2 == 0 else None
        for p, q in zip(pts, pts[1:]):
            seg = math.hypot(q[0] - p[0], q[1] - p[1])
            t0 = 0.0
            while seg - t0 > left:
                t0 += left
                x = (p[0] + (q[0] - p[0]) * t0 / seg, p[1] + (q[1] - p[1]) * t0 / seg)
                if cur is not None:
                    cur.append(x)
                    out.append(cur)
                    cur = None
                else:
                    cur = [x]
                if len(out) > MAX_DASHES:
                    return None
                k = (k + 1) % len(pattern)
                left = pattern[k]
            left -= seg - t0
            if cur is not None:
                cur.append(q)
        if cur is not None and len(cur) > 1:
            out.append(cur)
    return Path([polyline(pts) if any(math.hypot(q[0] - pts[0][0], q[1] - pts[0][1]) > 1e-9 for q in pts)
                 else Contour([Line(pts[0], pts[0])]) for pts in out if len(pts) > 1])   # longueur nulle : un point


def _is_dot(c) -> bool:
    """Sous-tracé de longueur nulle : tous ses points (de contrôle compris) confondus."""
    x, y = c.start
    for s in c.segments:
        for name in ('p0', 'p1', 'p2', 'p3'):
            q = getattr(s, name, None)
            if q is not None and abs(q[0] - x) + abs(q[1] - y) > 1e-9:
                return False
    return bool(c.segments)


def _dot(p, width: float, cap: str):
    """Le point d'un sous-tracé de longueur nulle : disque (bout rond), carré (bout carré), rien (bout plat)."""
    h = width / 2
    if cap == 'round':
        return circle(p, h)
    if cap == 'square':
        x, y = p
        return polyline([(x - h, y - h), (x + h, y - h), (x + h, y + h), (x - h, y + h)], closed=True)
    return None


def _shapely_stroke(path: Path, width: float, cap: str, join: str, miter: float) -> Path:
    """Repli sans module natif : chaque sous-tracé épaissi par shapely, puis réunis."""
    from shapely.geometry import LineString
    from shapely.ops import unary_union
    from ..core.pathops import _from_shapely
    caps = {'butt': 'flat', 'round': 'round', 'square': 'square'}
    joins = {'miter': 'mitre', 'round': 'round', 'bevel': 'bevel'}
    parts = []
    for c in path.contours:
        pts = c.flatten(DASH_TOL * 10)
        if len(pts) > 1:
            parts.append(LineString(pts).buffer(width / 2, quad_segs=32, cap_style=caps[cap],
                                                join_style=joins[join], mitre_limit=max(miter, 1.0)))
    return _from_shapely(unary_union(parts)) if parts else Path()


def _prepare(raw: Path, pen: tuple, ctm: Affine):
    """(tracé dans le repère de calcul, épaisseur, bout, jointure, limite, retour en mm, points), ou None : rien à
    tracer. Le repère de calcul est celui du tracé ramené à l'échelle du point (précision du moteur : celle de
    VectorCraft) ; une matrice non uniforme y reste donc appliquée au trait lui-même. `points` : les contours des
    sous-tracés de longueur nulle (disques, carrés), que le moteur ne trace pas."""
    width, cap, join, miter, dash, phase = pen
    try:
        k = ctm.scale_factor / PT_MM                     # points par unité du tracé
        if not (width > 0 and k > 1e-12 and math.isfinite(k)):
            return None
        to_work = Affine.scaling(k) @ ctm.inverse()
        back = ctm @ Affine.scaling(1 / k)
    except (ZeroDivisionError, ValueError, OverflowError):
        return None
    work = raw.transformed(to_work)
    if dash and sum(abs(v) for v in dash) > 1e-9 and all(math.isfinite(v) for v in dash):
        dashed = _dashes(work, tuple(v * k for v in dash), phase * k)
        if dashed is not None:
            work = dashed
    cap_name = CAPS[cap] if 0 <= cap < 3 else 'butt'
    lines, dots = [], []
    for c in work.contours:
        if not c.segments:
            continue
        if _is_dot(c):
            d = _dot(c.start, width * k, cap_name)
            if d is not None:
                dots.append(d)
        else:
            lines.append(c)
    if not work.contours:
        return None
    return (Path(lines), width * k, cap_name, JOINS[join] if 0 <= join < 3 else 'miter', max(float(miter), 1.0),
            back, dots)


def _native_stroke(native, job):
    """Dans un fil de calcul : le moteur relâche le verrou de Python pendant le calcul."""
    from ..core.pathops import to_ops
    work, width, cap, join, miter = job[:5]
    return native.outline_stroke(to_ops(work), width, join, cap, miter)


def _run_native(native, jobs: list, todo: list, delay: float) -> dict:
    """{indice: opérations rendues par le moteur} pour les tâches `todo`, en fils de fond (daemon : un calcul bloqué
    ne retient ni l'import ni la fermeture de l'application) ; une tâche en défaut (erreur ou panique du moteur) ou
    encore en cours après le délai manque au résultat (repli shapely)."""
    import queue
    import threading
    from concurrent.futures import Future, TimeoutError as Late
    futures = {i: Future() for i in todo}
    waiting: queue.SimpleQueue = queue.SimpleQueue()
    for i in todo:
        waiting.put(i)

    def work():
        while True:
            try:
                i = waiting.get_nowait()
            except queue.Empty:
                return
            fut = futures[i]
            if not fut.set_running_or_notify_cancel():
                continue
            try:
                fut.set_result(_native_stroke(native, jobs[i]))
            except BaseException as ex:                  # noqa: BLE001 — panique du moteur comprise (pyo3)
                fut.set_exception(ex)
    for _ in range(min(WORKERS, len(todo))):
        threading.Thread(target=work, daemon=True, name='traits').start()
    out, late = {}, False
    for i in todo:
        fut = futures[i]
        try:
            out[i] = fut.result(timeout=0 if late else delay)
        except Late:
            late = True                                  # moteur bloqué : ce qui n'est pas fini passe à shapely
            fut.cancel()
        except BaseException:                            # noqa: BLE001 — moteur en défaut sur ce trait : shapely
            pass
    if late:
        for fut in futures.values():
            fut.cancel()
    return out


def _clip(path: Path, clip: Path | None) -> Path:
    """Les contours coupés par le détourage du moment (vide : tout est masqué)."""
    if clip is None or not path.contours:
        return path
    from ..core import pathops
    from .pdf import EPS_MM, _axis_rect
    sb, cb = path.bbox(), clip.bbox()
    if not sb or not cb:
        return path
    if sb[2] < cb[0] - EPS_MM or sb[0] > cb[2] + EPS_MM or sb[3] < cb[1] - EPS_MM or sb[1] > cb[3] + EPS_MM:
        return Path()
    inside = sb[0] >= cb[0] - EPS_MM and sb[1] >= cb[1] - EPS_MM and sb[2] <= cb[2] + EPS_MM \
        and sb[3] <= cb[3] + EPS_MM
    if inside and _axis_rect(clip):
        return path
    try:
        return pathops.boolean(path, clip, 'intersect')
    except Exception:                                    # noqa: BLE001 — moteur en défaut : contours entiers
        return path


def outlines(infos: list) -> list:
    """Contours fermés (en mm) des traits [(tracé en mm, plume, matrice[, outil, détourage]), …] : None pour un
    trait sans contour possible (épaisseur ou matrice nulle, calcul impossible) ; un tracé vide s'il n'y a rien à
    voir (détourage qui masque tout, points à bout plat). Moteur de VectorCraft en plusieurs fils ; résultat vide,
    erreur ou délai dépassé : shapely."""
    from ..core import pathops
    jobs = []
    for info in infos:
        try:
            jobs.append(_prepare(*info[:3]))
        except Exception:                                # noqa: BLE001 — tracé illisible : pas de contour
            jobs.append(None)
    native = getattr(pathops, '_native', None)
    todo = [i for i, j in enumerate(jobs) if j is not None and j[0].contours]
    done = _run_native(native, jobs, todo, pathops.NATIVE_TIMEOUT) if native is not None and todo else {}
    out = []
    for i, (info, job) in enumerate(zip(infos, jobs)):
        if job is None:
            out.append(None)
            continue
        work, width, cap, join, miter, back, dots = job
        path = Path()
        if work.contours:
            try:
                path = pathops.from_ops(done[i]) if i in done else Path()
            except Exception:                            # noqa: BLE001 — sortie illisible : shapely
                path = Path()
            if not path.contours:
                path = _shapely_stroke(work, width, cap, join, miter)
        if dots:
            path = Path(path.contours + dots)
        if not path.contours:                            # rien calculé : échec ; que des points à bout plat : rien
            out.append(None if work.contours else Path())
            continue
        path = path.transformed(back)
        out.append(_clip(path, info[4] if len(info) > 4 else None))
    return out


def outline(raw: Path, pen: tuple, ctm: Affine) -> Path:
    """Contours fermés du trait de `raw` (en mm) peint avec la plume `pen` sous la matrice `ctm` (repère du tracé →
    mm) ; vide si le trait est nul ou la matrice dégénérée."""
    return outlines([(raw, pen, ctm)])[0] or Path()


def expand(items: list, mode: str | None = None) -> tuple[int, int]:
    """Une page lue, avant son rangement en calques et les aplats blancs : retire les extras posés par `io/pdf.py` et
    ajoute (ou met à la place) les contours fermés des traits, juste après leur tracé, dans son calque du fichier.
    Rend (contours faits, traits sans contour)."""
    idx = [i for i, it in enumerate(items) if isinstance(it, Shape) and KEY in it.extra]
    if not idx:
        return 0, 0
    infos = [items[i].extra.pop(KEY) for i in idx]
    mode = current(mode)
    if mode not in ACTIVE:
        probe = import_choice.current_probe()
        for i, (raw, pen, ctm, *_rest) in zip(idx, infos) if probe is not None else ():
            probe.stroke(items[i], raw, pen, ctm)        # ce que le fichier offre, pour la fenêtre (19/12)
        return 0, 0
    made = failed = 0
    found = dict(zip(idx, zip(infos, outlines(infos))))
    new = []
    for i, it in enumerate(items):
        if i not in found:
            new.append(it)
            continue
        info, path = found[i]
        if path is None:
            failed += 1
            new.append(it)
            continue
        if not path.contours:                            # tout masqué par le détourage : rien à graver
            new.append(it)
            continue
        made += 1
        sh = Shape(path=path, filled=True, tool=info[3])
        sh.extra[MARK] = True
        if 'pdf_calque' in it.extra:
            sh.extra['pdf_calque'] = it.extra['pdf_calque']
        if mode != 'contours' or it.filled or 'pdf_blanc' in it.extra:
            new.append(it)                               # surface peinte ou aplat blanc : gardés
        new.append(sh)
    items[:] = new
    return made, failed


def finish(doc, made: int, failed: int, mode: str | None = None) -> None:
    """Après le rangement des pages : en « les_deux », les contours passent dans un calque « … · contours des traits »
    juste après le leur (même visibilité, même verrou) ; remarques."""
    from ..i18n import tr
    split = current(mode) == 'les_deux'
    layers = []
    for L in doc.layers:
        layers.append(L)
        marked = [it for it in L.items if isinstance(it, Shape) and it.extra.pop(MARK, None)]
        if marked and split:
            keep = set(map(id, marked))
            L.items = [it for it in L.items if id(it) not in keep]
            layers.append(Layer(name=tr('{0} · contours des traits').format(L.name), items=marked,
                                visible=L.visible, locked=L.locked))
    doc.layers[:] = layers
    if made:                                             # d'office (filaire) : rien de dit, rien ne change
        doc.report.append(tr('{0} trait(s) repris en contours fermés').format(made))
    if failed:
        doc.report.append(tr('{0} trait(s) sans contour (matrice aplatie ou calcul impossible) : laissés en filaire')
                          .format(failed))
