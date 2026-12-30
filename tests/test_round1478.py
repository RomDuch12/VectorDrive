"""Round « dfils » (24/12) : une géométrie shapely préparée ne supporte pas deux fils à la fois, même pour la lire
(violation d'accès : l'application se ferme). Un calcul annulé finit en arrière-plan pendant que le suivant, ou
l'interface, se sert des mêmes zones vidées, du même brut et des mêmes mémoires. Et la garde : tout nouvel appel à
`shapely.prepare` ou `prep` oblige à dire pourquoi la géométrie n'est qu'à un fil."""
import contextlib
import ast
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rdfils.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import numpy as np  # noqa: E402
import shapely  # noqa: E402

from vectordrive.cam import mill3d, simulate, strategies as S  # noqa: E402
from vectordrive.cam.model import CamSetup, CamTool, Move, Operation, Toolpath  # noqa: E402
from vectordrive.core import geom, stock2d  # noqa: E402
from vectordrive.core.document import Document, Layer, Plate, Shape  # noqa: E402

ROOT = pathlib.Path(S.__file__).resolve().parents[1]
BEFORE = 'avant : une géométrie préparée partagée entre deux fils (dfils)'


def drawing(side: int = 12, gravures: int = 3):
    """Une poche ronde, et des gravures au fond : leurs liaisons s'abaissent au-dessus de la zone vidée."""
    def square(x, y, w):
        return Shape(path=geom.Path([geom.rect(x, y, w, w)]), tool=0)
    pocket = Shape(path=geom.Path([geom.circle((100, 100), 95)]), tool=0)
    items = [square(45 + 110 / side * i, 45 + 110 / side * j, 1.0) for i in range(side) for j in range(side)]
    doc = Document()
    doc.plate = Plate(200, 200)
    doc.layers = [Layer(name='A', items=[pocket] + items)]
    setup = CamSetup(tools=[CamTool(id='p', name='P', kind='fraise', diameter=6.0, step_down=1.0),
                            CamTool(id='g', name='G', kind='fraise', diameter=0.5)])
    low = {'safe_z': 3.0, 'safe_z_faced': 0.2, 'z_start': -2.0}
    setup.operations = [Operation(name='poche', kind='poche', tool_id='p', depth=2.0, items=[pocket.id])] + [
        Operation(name=f'g{i}', kind='gravure', tool_id='g', depth=0.2, items=[s.id for s in items], **low)
        for i in range(gravures)]
    return doc, setup


def snap(tps) -> list:
    return [([(m.kind, m.x, m.y, m.z) for m in tp.moves], tp.warnings) for tp in tps]


class Watch:
    """`shapely.dwithin` et `covers` surveillés : deux fils dans la même géométrie préparée à la fois ?"""

    def __init__(self):
        self.lock, self.inside, self.both, self.calls = threading.Lock(), {}, 0, 0

    def methods(self):
        """`zone.covers(…)` : depuis Shapely 2.2, ne passe plus par `shapely.covers`."""
        from shapely.geometry.base import BaseGeometry
        if tuple(int(n) for n in shapely.__version__.split('.')[:2]) < (2, 2):
            return contextlib.nullcontext()
        return mock.patch.object(BaseGeometry, 'covers', self.wrap(BaseGeometry.covers))

    def wrap(self, real):
        def call(a, b, *args, **kw):
            if not (isinstance(a, shapely.Geometry) and shapely.is_prepared(a)):
                return real(a, b, *args, **kw)
            with self.lock:
                self.calls += 1
                n = self.inside[id(a)] = self.inside.get(id(a), 0) + 1
                self.both += n > 1
            if n > 1:                                    # ne pas entrer : Python tomberait pour de vrai
                with self.lock:
                    self.inside[id(a)] -= 1
                raise AssertionError(BEFORE)
            try:
                threading.Event().wait(0.0005)           # l'autre fil a le temps d'arriver
                return real(a, b, *args, **kw)
            finally:
                with self.lock:
                    self.inside[id(a)] -= 1
        return call


def in_two_threads(fn) -> list:
    """`fn()` dans deux fils en même temps ; les erreurs des deux."""
    errors, gate = [], threading.Barrier(2)

    def go():
        gate.wait()
        try:
            fn()
        except BaseException as e:                       # noqa: BLE001 — l'erreur est ce qu'on regarde
            errors.append(repr(e))
    ts = [threading.Thread(target=go) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return errors


#: le vrai enchaînement : tous les parcours, Annuler, tous les parcours. Dans un processus à part : il tombait.
CHAIN = '''
import importlib, sys, threading, time
sys.path.insert(0, sys.argv[1])
T = importlib.import_module('tests.' + sys.argv[2])
from PySide6.QtWidgets import QApplication
app = QApplication([])
from vectordrive.cam import strategies as S
from vectordrive.ui import progress as P
doc, setup = T.drawing(45, 4)
want = T.snap(P.run(None, 'Calcul', S.compute_all, doc, setup))
end, n, bad, alive = time.time() + 12, 0, 0, 0
while time.time() < end:
    n += 1
    if n % 5 == 0:
        S.faced_clear()
    P.AUTO_CANCEL_AFTER_MS = 60 + 37 * (n % 11)
    try:
        P.run(None, 'Calcul', S.compute_all, doc, setup)
    except P.Cancelled:
        pass
    P.AUTO_CANCEL_AFTER_MS = None
    alive += any(t.name.startswith('vd-calcul') for t in threading.enumerate())
    bad += T.snap(P.run(None, 'Calcul', S.compute_all, doc, setup)) != want
for t in threading.enumerate():
    if t.name.startswith('vd-calcul'):
        t.join()
print('FINI', n, alive, bad, flush=True)
'''


class FacedZones(unittest.TestCase):
    def setUp(self):
        S.faced_clear()
        S.clear_toolpath_cache()
        self.addCleanup(S.faced_clear)
        self.addCleanup(S.clear_toolpath_cache)

    def test_two_threads_never_in_the_same_prepared_zone(self):
        doc, setup = drawing()
        first = S.compute_all(doc, setup)
        want = snap(first)
        self.assertTrue(any('dégagement bas' in w for tp in first for w in tp.warnings))
        S.faced_clear()                                  # (sinon les liaisons déjà abaissées ne demandent plus rien)
        w = Watch()
        got = []
        with mock.patch.object(shapely, 'dwithin', w.wrap(shapely.dwithin)), \
                mock.patch.object(shapely, 'covers', w.wrap(shapely.covers)), \
                w.methods():
            errors = in_two_threads(lambda: got.append(snap(S.compute_all(doc, setup))))
        self.assertEqual(errors, [])
        self.assertEqual(w.both, 0, BEFORE)
        self.assertGreater(w.calls, 100)                 # le détecteur a bien vu passer les questions
        self.assertEqual(got, [want, want])

    def test_cancelled_then_asked_again_does_not_crash(self):
        with tempfile.TemporaryDirectory() as d:
            script = os.path.join(d, 'chaine.py')
            pathlib.Path(script).write_text(CHAIN, encoding='utf-8')
            env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONPATH=str(ROOT.parent))
            r = subprocess.run([sys.executable, script, str(ROOT.parent), pathlib.Path(__file__).stem],
                               cwd=str(ROOT.parent), env=env, capture_output=True, timeout=120)
        out = r.stdout.decode('utf-8', 'replace')
        self.assertIn('FINI', out, BEFORE + '\n' + r.stderr.decode('utf-8', 'replace')[-1500:])
        self.assertEqual(int(out.split()[-1]), 0)        # les parcours : toujours les mêmes


class Stock(unittest.TestCase):
    def test_the_kept_outline_is_never_prepared(self):
        a = np.linspace(0, 2 * np.pi, 400, endpoint=False)
        poly = shapely.Polygon(np.column_stack([np.cos(a), np.sin(a)]) * (30 + 3 * np.sin(9 * a))[:, None])
        area = stock2d.StockArea(*poly.bounds, 1.0, -5.0, poly=poly, key='x')
        xs = np.linspace(-35, 35, 141)
        mask = area.inside(xs[None, :], xs[:, None])
        self.assertFalse(shapely.is_prepared(poly), BEFORE)
        gx, gy = np.broadcast_arrays(xs[None, :], xs[:, None])
        self.assertTrue((mask == shapely.intersects_xy(poly, gx, gy)).all())
        self.assertTrue(mask.any() and not mask.all())
        self.assertIs(area.inside(xs[None, :], xs[:, None]), mask)       # le masque reste gardé


class Memories(unittest.TestCase):
    """Les mémoires de la FAO lues, rangées et vidées par deux fils."""

    def setUp(self):
        old = sys.getswitchinterval()
        self.addCleanup(sys.setswitchinterval, old)
        sys.setswitchinterval(1e-6)                      # les fils se coupent la parole sans arrêt

    def test_toolpaths(self):
        self.addCleanup(S.clear_toolpath_cache)
        S.clear_toolpath_cache()
        tp = Toolpath(op_id='x', tool_id='t', name='t', moves=[Move('rapid', 0, 0, 1)])

        def work():
            for i in range(3000):
                S._keep_tp(i % 9, tp, 5)
                S._tp_kept((i * 7) % 9)
        self.assertEqual(in_two_threads(work), [])
        self.assertLessEqual(len(S._TP_CACHE), 5)
        S.clear_toolpath_cache()
        for k in 'abc':
            S._keep_tp(k, tp, 2)
        self.assertEqual(list(S._TP_CACHE), ['b', 'c'])                  # le plus ancien est parti
        self.assertIs(S._tp_kept('b'), tp)
        S._keep_tp('d', tp, 2)
        self.assertEqual(list(S._TP_CACHE), ['b', 'd'])                  # repris : redevenu récent
        with mock.patch.object(S, 'TP_CACHE_MOVES', 1):
            S._keep_tp('e', tp, 2)
        self.assertEqual(list(S._TP_CACHE), ['e'])

    def test_simulations(self):
        simulate.clear_cache()
        self.addCleanup(simulate.clear_cache)
        setup = CamSetup(tools=[CamTool(id='g', name='G', kind='fraise', diameter=1.0)])
        tps = [Toolpath(op_id='x', tool_id='g', name='g', moves=[Move('rapid', 0, 0, 1), Move('plunge', 0, 0, -1),
                                                                 Move('cut', 5, 0, -1)])]
        size = simulate.simulate(tps, setup, res=0.5).H.nbytes
        self.assertEqual(simulate.cache_used(), size)
        simulate.clear_cache()
        self.assertEqual(simulate.cache_used(), 0)

        def work():
            for i in range(150):
                simulate.simulate(tps, setup, res=0.5 + 0.01 * (i % 5))
                simulate.trim_cache()
                simulate.cache_used()
        with mock.patch.object(simulate, 'SIM_CACHE_BYTES', 3 * size):
            self.assertEqual(in_two_threads(work), [])
            self.assertLessEqual(simulate.cache_used(), 3 * size)

    def test_models(self):
        memo = {}

        def work():
            for i in range(5000):
                mill3d._keep(memo, i % 11, i, 3)
        self.assertEqual(in_two_threads(work), [])
        self.assertEqual(len(memo), 3)


#: (fichier, fonction) → pourquoi la géométrie préparée n'est jamais à deux fils. Un appel neuf : dire ici d'où vient la
#: géométrie. Neuve à chaque appel, elle est sûre ; gardée d'un calcul à l'autre, il lui faut une copie
#: (`from_wkb(to_wkb(g))`) ou un verrou, car un calcul annulé finit en arrière-plan.
NEW = 'faite pour cet appel'
KNOWN = {
    ('core/pathops.py', 'bands'): (1, NEW),
    ('cam/advanced.py', '_vcarve'): (1, NEW),
    ('cam/advanced.py', '_shut_rings'): (1, NEW),
    ('cam/advanced.py', '_medial_axis'): (1, 'une partie par fil (`finish._axis_chains`)'),
    ('cam/advanced.py', '_medial_axes'): (1, 'les formes d’un même appel, dans le fil qui les demande'),
    ('cam/advanced.py', 'narrow_axis'): (1, NEW),
    ('cam/advanced.py', '_emboss_inside'): (1, NEW),
    ('cam/finish.py', '_axis_chains'): (1, NEW),
    ('cam/finish.py', '_Bare.__init__'): (1, NEW),
    ('cam/gamme.py', 'cone_step'): (1, NEW),
    ('cam/mill3d.py', 'zlevel_rough'): (1, NEW),
    ('cam/skeleton.py', '_try_arcs'): (1, NEW),
    ('cam/strategies.py', 'within_test'): (1, 'celle qu’on lui donne : ses appelants sont ici aussi'),
    ('cam/strategies.py', 'along_shapes'): (1, NEW),
    ('cam/strategies.py', 'relief_pocket'): (1, NEW),
    ('cam/strategies.py', 'relief_touching'): (2, NEW),
    ('cam/strategies.py', 'inner_loops'): (2, NEW),
    ('cam/strategies.py', 'band_walls'): (1, NEW),
    ('cam/strategies.py', '_zones_under'): (1, 'zones gardées avec les parcours : `_ZONE_LOCK`'),
    ('cam/strategies.py', 'apply_faced'): (1, 'zone rentrée gardée (`_FACED`) : `_ZONE_LOCK`'),
    ('cam/strategies.py', '_vinyl'): (1, NEW),
    ('cam/strategies.py', '_with_corner_loops'): (1, NEW),
    ('cam/strategies.py', 'lost_parts'): (1, NEW),
    ('cam/strategies.py', 'mill_rings'): (1, NEW),
    ('cam/strategies.py', 'ramp_floor'): (1, NEW),
    ('cam/strategies.py', '_lead_sides'): (1, 'mémoire du seul calcul en cours (`_SIDES`)'),
    ('cam/strategies.py', 'with_leads'): (1, NEW),
    ('cam/strategies.py', 'split_shut'): (2, NEW),
    ('cam/strategies.py', '_pocket_rest.finish_walls'): (1, NEW),
    ('cam/strategies.py', '_pocket_rest'): (3, NEW),
    ('cam/strategies.py', '_pocket_body'): (1, NEW),
    ('cam/strategies.py', '_sweep_pocket'): (1, NEW),
    ('cam/trochoidal.py', 'medial'): (1, NEW),
    ('cam/wire_edm.py', 'find_pieces'): (1, NEW),
    ('cam/wire_edm.py', 'find_pieces.recut'): (1, NEW),
    ('cam/wire_edm.py', '_by_part'): (1, NEW),
    ('io/neostep/step3d.py', '_trianguler'): (1, NEW),
    ('core/eraser.py', 'Cutters.near'): (1, 'un coup de gomme, un seul fil'),
    ('core/galbe.py', '_inside'): (1, NEW),
    ('core/intersect.py', '_Flat.poly'): (1, 'une recherche, un seul fil'),
    ('core/stepdraw.py', 'nesting'): (1, NEW),
    ('core/vol_native.py', 'inside'): (1, 'la région de `galbe._inside`, son seul appelant : faite pour cet appel'),
    ('core/stock2d.py', 'StockArea.inside'): (1, 'brut gardé par la fenêtre de simulation : une copie'),
    ('core/sweep.py', '_inside.part'): (1, 'une copie par fil'),
    ('io/dxf.py', '_drop_fills.line'): (1, NEW),
    ('io/iges.py', '_mesh_face'): (1, NEW),
    ('ui/canvas.py', 'Canvas.erase'): (1, 'un coup de gomme, un seul fil'),
    ('ui/pocket_cover.py', '_measure'): (1, NEW),
}


def prepared_sites() -> dict:
    """{(fichier, fonction): nombre d'appels à `shapely.prepare`, `prep` ou `within_test`} de tout le programme."""
    out: dict = {}
    for p in sorted(ROOT.rglob('*.py')):
        text = p.read_text(encoding='utf-8')
        if 'within_test' not in text and ('prep' not in text or 'shapely' not in text):
            continue
        tree = ast.parse(text)
        names = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
                 and (n.module or '').split('.')[0] == 'shapely' for a in n.names if a.name in ('prep', 'prepare')}
        names.add('within_test')                         # elle prépare la géométrie qu'on lui donne

        def visit(node, where):
            for c in ast.iter_child_nodes(node):
                if isinstance(c, ast.Call):
                    f = c.func
                    if isinstance(f, ast.Name) and f.id in names or isinstance(f, ast.Attribute) and (
                            f.attr == 'within_test'
                            or f.attr == 'prepare' and getattr(f.value, 'id', '') == 'shapely'
                            or f.attr == 'prep' and getattr(f.value, 'id', '') in ('prepared', 'shapely')):
                        key = (p.relative_to(ROOT).as_posix(), where)
                        out[key] = out.get(key, 0) + 1
                inner = where
                if isinstance(c, (ast.FunctionDef, ast.ClassDef)):
                    inner = f'{where}.{c.name}' if where else c.name
                visit(c, inner)
        visit(tree, '')
    return out


class Guard(unittest.TestCase):
    def test_every_prepared_geometry_is_accounted_for(self):
        found = prepared_sites()
        self.assertGreater(len(found), 20)
        new = {k: n for k, n in found.items() if n > KNOWN.get(k, (0, ''))[0]}
        self.assertEqual(new, {}, 'géométrie préparée à un nouvel endroit : est-elle gardée d’un calcul à l’autre ? '
                                  'Alors une copie ou un verrou ; sinon, l’ajouter à KNOWN avec sa raison')


if __name__ == '__main__':
    unittest.main()
