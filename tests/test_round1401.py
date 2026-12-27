"""Round rgc : le ramasse-miettes pendant le calcul des parcours. Les collectes complètes (vieille génération) sont
espacées le temps d'un calcul (`core/memory.computing`, posé sur `strategies.compute`, `compute_linked`,
`compute_all`) ; les jeunes générations restent collectées ; les seuils d'avant reviennent au dernier calcul fini,
après un succès, une annulation ou une erreur, dans un fil ou plusieurs ; mêmes parcours qu'avant."""
import gc
import hashlib
import os
import tempfile
import threading
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rgc.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', os.path.join(tempfile.mkdtemp(), 'session'))
os.environ.setdefault('VECTORDRIVE_NO_TYPEEDIT', '1')

from vectordrive.cam import model as M  # noqa: E402
from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.core import geom, memory, progress  # noqa: E402
from vectordrive.core.document import Document, Layer, Plate, Shape  # noqa: E402

DEFAULT = (2000, 10, 10)                                 # seuils d'office de Python 3.13, posés pour chaque essai


def drawing():
    """Un cadre, une lettre en équerre, un triangle : poche puis cône lié."""
    paths = [geom.polyline(p, closed=True) for p in (
        [(0, 0), (40, 0), (40, 30), (0, 30)],
        [(5, 5), (20, 5), (20, 9), (9, 9), (9, 24), (5, 24)],
        [(24, 5), (36, 5), (30, 25)])]
    doc = Document()
    layer = Layer(name='Plan 1', items=[Shape(path=geom.Path([p])) for p in paths])
    doc.layers[:] = [layer]
    doc.active = layer.id
    doc.plate = Plate(width=200, height=100)
    return doc


def linked_setup():
    f2 = M.CamTool(name='f2', kind='fraise', diameter=2.0, step_down=0.3)
    k = M.CamTool(name='k', kind='conique', diameter=6.0, tip=0.2, angle=30.0, step_down=0.5)
    setup = M.CamSetup(tools=[f2, k])
    p = M.Operation(kind='poche', name='P', tool_id=f2.id, depth=0.4, stock=0.15)
    v = M.Operation(kind='vcarve', name='V', tool_id=k.id, depth=0.4, resolution=0.05, vcarve_edges_only=True)
    v.link_previous, v.vcarve_step = True, 0.2
    setup.operations = [p, v]
    return setup


def print_of(tps) -> str:
    """Empreinte des mouvements à pleine précision (repr des flottants), avertissements compris."""
    h = hashlib.sha256()
    for x in tps:
        for m in x.moves:
            h.update(f'{m.kind} {m.x!r} {m.y!r} {m.z!r} {m.cx!r} {m.cy!r} {m.fin}\n'.encode())
        h.update('\n'.join(x.warnings).encode())
    return h.hexdigest()


def held(t) -> bool:
    """Seuils d'un calcul en cours : les deux jeunes inchangés, la vieille génération relevée."""
    return tuple(t[:2]) == DEFAULT[:2] and t[2] >= memory.HELD


class GcCase(unittest.TestCase):
    def setUp(self):
        if memory.anywhere():                            # comptées comme Python les fait, sans le veilleur (vfil)
            self.addCleanup(memory.only_here)
        self.before = gc.get_threshold()
        gc.set_threshold(*DEFAULT)
        self.addCleanup(gc.set_threshold, *self.before)
        S._TP_CACHE.clear()                              # jamais un parcours d'un autre essai (parcours factices)
        self.addCleanup(S._TP_CACHE.clear)

    def tearDown(self):
        state = getattr(memory, '_HELD', None)
        if state is not None and state[0]:                # un essai raté ne laisse rien aux suivants
            state[:] = [0, None]
        self.assertTrue(memory.collecting())


class ComputeEntries(GcCase):
    def test_compute_holds_then_restores(self):
        seen = []

        def fake(doc, setup, op, here=(0.0, 0.0)):
            seen.append(gc.get_threshold())
            return M.Toolpath(op_id=op.id, tool_id=op.tool_id, name=op.name)
        setup = linked_setup()
        with mock.patch.object(S, '_compute', fake):
            S.compute(drawing(), setup, setup.operations[0])
        self.assertTrue(held(seen[0]), seen)
        self.assertEqual(gc.get_threshold(), DEFAULT)

    def test_linked_step_and_all_hold(self):
        """`compute_linked` (l'étape liée : `linkprev.remaining_only`) et `compute_all` (liaisons basses comprises)
        relèvent le seuil d'eux-mêmes, pas seulement par `compute`."""
        seen = {}

        def plain(doc, setup, op, here=(0.0, 0.0)):
            seen.setdefault('compute', gc.get_threshold())
            tp = M.Toolpath(op_id=op.id, tool_id=op.tool_id, name=op.name)
            tp.moves = [M.Move('rapid', 0.0, 0.0, 5.0), M.Move('feed', 1.0, 0.0, -0.2)]
            return tp

        def remaining(tp, previous, setup, op):
            seen['remaining_only'] = gc.get_threshold()
            return tp

        def faced(setup, out):
            seen['apply_faced_all'] = gc.get_threshold()
        setup = linked_setup()
        from vectordrive.cam import linkprev
        with mock.patch.object(S, 'compute', plain), mock.patch.object(linkprev, 'remaining_only', remaining), \
                mock.patch.object(S, 'apply_faced_all', faced):
            S.compute_linked(drawing(), setup, setup.operations[1], [])
            self.assertTrue(held(seen.pop('remaining_only')), seen)
            self.assertEqual(gc.get_threshold(), DEFAULT)
            seen.clear()
            S.compute_all(drawing(), setup)
        self.assertEqual(set(seen), {'compute', 'remaining_only', 'apply_faced_all'})
        self.assertTrue(all(held(t) for t in seen.values()), seen)
        self.assertEqual(gc.get_threshold(), DEFAULT)

    def test_restored_after_cancel_and_error(self):
        setup = linked_setup()
        for exc in (progress.Cancelled(), ValueError('géométrie impossible')):
            def boom(*a, **k):
                self.assertTrue(held(gc.get_threshold()))
                raise exc
            with self.subTest(exc=type(exc).__name__), mock.patch.object(S, '_compute', boom):
                with self.assertRaises(type(exc)):
                    S.compute_all(drawing(), setup)
                self.assertEqual(gc.get_threshold(), DEFAULT)
                self.assertEqual(memory._HELD[0], 0)

    def test_cancel_in_a_worker_thread(self):
        """Calcul en fond (`ui.progress.run`) annulé : le fil sort par `Cancelled`, les seuils reviennent."""
        go, inside = threading.Event(), threading.Event()
        caught = []

        def slow(*a, **k):
            inside.set()
            go.wait(5)
            raise progress.Cancelled()

        def work():
            try:
                S.compute_all(drawing(), linked_setup())
            except progress.Cancelled as e:
                caught.append(e)
        with mock.patch.object(S, '_compute', slow):
            th = threading.Thread(target=work)
            th.start()
            self.assertTrue(inside.wait(5))
            self.assertTrue(held(gc.get_threshold()))     # réglage du processus : vu aussi du fil de l'interface
            go.set()
            th.join(10)
        self.assertEqual(len(caught), 1)
        self.assertEqual(gc.get_threshold(), DEFAULT)

    def test_same_moves_as_before(self):
        """Même calcul sans le réglage (fonctions d'origine, collectes complètes très fréquentes) et avec : mêmes
        mouvements au bit près, mêmes avertissements."""
        doc = drawing()
        after = S.compute_all(doc, linked_setup())
        raw = {n: getattr(S, n).__wrapped__ for n in ('compute', 'compute_linked', 'compute_all')}
        S._TP_CACHE.clear()
        gc.set_threshold(50, 2, 2)
        try:
            with mock.patch.object(S, 'compute', raw['compute']), \
                    mock.patch.object(S, 'compute_linked', raw['compute_linked']):
                before = raw['compute_all'](drawing(), linked_setup())
        finally:
            gc.set_threshold(*DEFAULT)
        self.assertGreater(sum(len(t.moves) for t in after), 100)
        self.assertEqual(print_of(after), print_of(before))


class Computing(GcCase):
    def test_nested_keeps_until_last(self):
        frozen = gc.get_freeze_count()
        with memory.computing():
            self.assertTrue(held(gc.get_threshold()))
            with memory.computing():
                self.assertTrue(held(gc.get_threshold()))
            self.assertTrue(held(gc.get_threshold()))     # l'intérieur fini, l'extérieur encore en cours
            self.assertTrue(memory.collecting())
            self.assertEqual(gc.get_freeze_count(), frozen)
        self.assertEqual(gc.get_threshold(), DEFAULT)
        self.assertEqual(memory._HELD, [0, None])

    def test_threads_last_out_restores(self):
        """Deux calculs dans deux fils, sortis dans un ordre puis dans l'autre : le dernier sorti rend les seuils."""
        for first_out in (0, 1):
            with self.subTest(first_out=first_out):
                ins = [threading.Event(), threading.Event()]
                outs = [threading.Event(), threading.Event()]
                done = [threading.Event(), threading.Event()]

                def run(i):
                    with memory.computing():
                        ins[i].set()
                        outs[i].wait(5)
                    done[i].set()
                ths = [threading.Thread(target=run, args=(i,)) for i in (0, 1)]
                for th in ths:
                    th.start()
                self.assertTrue(all(e.wait(5) for e in ins))
                outs[first_out].set()
                self.assertTrue(done[first_out].wait(5))
                self.assertTrue(held(gc.get_threshold()))   # l'autre calcule encore
                outs[1 - first_out].set()
                for th in ths:
                    th.join(5)
                self.assertEqual(gc.get_threshold(), DEFAULT)
                self.assertEqual(memory._HELD, [0, None])

    def test_someone_elses_change_kept(self):
        with memory.computing():
            gc.set_threshold(1234, 5, 6)
        self.assertEqual(gc.get_threshold(), (1234, 5, 6))

    def test_already_high_untouched(self):
        gc.set_threshold(2000, 10, memory.HELD * 3)
        with memory.computing():
            self.assertEqual(gc.get_threshold(), (2000, 10, memory.HELD * 3))
        self.assertEqual(gc.get_threshold(), (2000, 10, memory.HELD * 3))

    def test_young_collected_full_spaced(self):
        """Pendant un calcul, les jeunes générations sont collectées comme avant ; les collectes complètes, qui
        parcouraient tous les objets neufs du calcul, n'ont plus lieu à chaque quart d'objets de plus."""
        def count(make):
            seen = {0: 0, 1: 0, 2: 0}

            def cb(phase, info):
                if phase == 'stop':
                    seen[info['generation']] += 1
            gc.collect()
            gc.freeze()                                     # peu importe ce que les essais d'avant gardent en vie
            gc.collect()
            gc.callbacks.append(cb)
            try:
                make()
            finally:
                gc.callbacks.remove(cb)
                gc.unfreeze()
            return seen

        def grow():
            keep = [[None] for _ in range(400_000)]         # des objets suivis qui vivent jusqu'à la fin
            return len(keep)

        def grow_held():
            with memory.computing():
                grow()
        free = count(grow)
        hold = count(grow_held)
        self.assertGreater(free[2], 0, free)
        self.assertEqual(hold[2], 0, hold)
        self.assertGreater(hold[0], 100, hold)              # jeunes collectes : toujours là


if __name__ == '__main__':
    unittest.main()
