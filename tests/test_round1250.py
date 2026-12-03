"""Round rsurz (demande du 02/12) : « Tous programmes machines : réglage des 2 Z sécurité (au dessus brut jamais usiné >
au dessus déjà usiné); » et « Toute remontée verticale peut se faire en rapide; ».

Cœur : les deux Z de sécurité et l'approche nommés pour ce qu'ils sont (F10, formulaire d'opération, bulles) ; toute
remontée verticale qui sort jusqu'à l'approche en rapide ; les traversées d'un parcours au Z haut au-dessus du brut
jamais usiné, au Z bas au-dessus d'une poche d'avant, jamais à l'approche ; un réglage FAO d'avant lu tel quel. Le post
SimPL du plugin (qui forçait les traversées à 0,5 mm) a ses propres essais (`tests/test_datron_surz.py` du plugin)."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vd_test.ini'))

from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from vectordrive.cam import strategies as S  # noqa: E402
from vectordrive.cam.model import CamSetup, CamTool, Move, Operation  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Layer, Plate, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])


def square(x, y, w=5.0):
    return Shape(path=geom.Path([geom.rect(x, y, w, w)]))


def laterals(tp):
    """(Z, X de départ, X d'arrivée) des rapides en XY."""
    out, prev = [], None
    for m in tp.moves:
        if prev is not None and m.kind == 'rapid' and (abs(m.x - prev.x) > 1e-9 or abs(m.y - prev.y) > 1e-9):
            out.append((round(min(m.z, prev.z), 6), prev.x, m.x))
        prev = m
    return out


class Labels(unittest.TestCase):
    def test_f10(self):
        from vectordrive.ui.options import BY_KEY
        high, low, appr = BY_KEY['fao/z_degagement'], BY_KEY['fao/z_surface'], BY_KEY['fao/z_approche']
        self.assertIn('Z de sécurité haut', high.label)
        self.assertIn('brut jamais usiné', high.label)
        self.assertIn('Z de sécurité bas', low.label)
        self.assertIn('déjà usinées', low.label)
        self.assertIn('descente verticale', appr.label)
        self.assertIn('Jamais pour les traversées', appr.tip)
        self.assertTrue(high.tip and low.tip)
        self.assertEqual((high.default, low.default, appr.default), (2.0, 0.2, 0.5))     # valeurs d'office inchangées

    def test_operation_form(self):
        from vectordrive.ui import cam_panel as CP
        self.assertTrue(CP.LABELS['safe_z'].startswith('Z de sécurité haut'))
        self.assertTrue(CP.LABELS['safe_z_faced'].startswith('Z de sécurité bas'))
        self.assertTrue(CP.LABELS['clear_z'].startswith('Approche'))
        d = CP.FieldsDialog(None, 'essai', Operation(kind='gravure'))
        self.addCleanup(d.deleteLater)
        for name in ('safe_z', 'safe_z_faced', 'clear_z'):
            self.assertIn(name, d.widgets)
            self.assertEqual(d.widgets[name].toolTip(), CP.HEIGHT_TIPS[name])
        texts = {lab.text() for lab in d.findChildren(QLabel)}
        self.assertTrue(any(t.startswith('Z de sécurité haut') for t in texts))
        self.assertTrue(any(t.startswith('Z de sécurité bas') for t in texts))

    def test_old_setup_read_unchanged(self):
        """Un réglage FAO d'avant (VDZ enregistré avant ce round) : ses hauteurs lues telles quelles, montrées sous les
        deux Z de sécurité, et suivies par le parcours."""
        from vectordrive.ui import cam_panel as CP
        old = {'tools': [{'id': 'g', 'name': 'G', 'kind': 'fraise', 'diameter': 2.0}],
               'operations': [{'id': 'o', 'name': 'g', 'kind': 'gravure', 'tool_id': 'g', 'depth': 0.2,
                               'safe_z': 3.5, 'safe_z_faced': 0.4, 'clear_z': 0.7}]}
        s = CamSetup.from_dict(old)
        op = s.operations[0]
        self.assertEqual((op.safe_z, op.safe_z_faced, op.clear_z), (3.5, 0.4, 0.7))
        self.assertEqual(CamSetup.from_dict(s.to_dict()).operations[0].safe_z, 3.5)     # réenregistré : pareil
        bare = CamSetup.from_dict({'operations': [{'id': 'p', 'kind': 'gravure'}]}).operations[0]
        self.assertEqual((bare.safe_z, bare.safe_z_faced, bare.clear_z), (2.0, 0.2, 0.5))
        d = CP.FieldsDialog(None, 'essai', op)
        self.addCleanup(d.deleteLater)
        self.assertEqual(d.widgets['safe_z'].value(), 3.5)
        self.assertEqual(d.widgets['safe_z'].toolTip(), CP.HEIGHT_TIPS['safe_z'])
        doc = Document()
        doc.plate = Plate(100, 100)
        a, b = square(10, 10), square(40, 40)
        doc.layers = [Layer(name='A', items=[a, b])]
        op.items = [a.id, b.id]
        tp, = S.compute_all(doc, s)
        self.assertEqual({z for z, _x0, _x1 in laterals(tp)}, {3.5})
        self.assertIn(0.7, [m.z for m in tp.moves if m.kind == 'rapid'])          # l'approche, à la verticale


class Retracts(unittest.TestCase):
    def mv(self, *specs):
        return [Move(k, x, y, z) for k, x, y, z in specs]

    def test_rise_to_approach_in_rapid(self):
        m = self.mv(('rapid', 0, 0, 2), ('plunge', 0, 0, -1), ('feed', 0, 0, 0.5))
        self.assertEqual(S.rapid_retracts(m, 2.0, 0.5), 1)
        self.assertEqual(m[-1].kind, 'rapid')

    def test_rise_in_material_stays(self):
        m = self.mv(('rapid', 0, 0, 2), ('plunge', 0, 0, -1), ('feed', 0, 0, -0.5), ('feed', 5, 0, -0.5))
        self.assertEqual(S.rapid_retracts(m, 2.0, 0.5), 0)                      # liaison au fond : inchangée
        self.assertEqual(m[2].kind, 'feed')

    def test_old_call_unchanged(self):
        m = self.mv(('rapid', 0, 0, 2), ('plunge', 0, 0, -1), ('feed', 0, 0, 0.5))
        self.assertEqual(S.rapid_retracts(m, 2.0), 0)                           # sans approche : comme avant

    def test_compute_passes_the_approach(self):
        """`compute` donne l'approche de l'opération : une remontée en avance jusqu'à elle passe en rapide."""
        from unittest import mock
        doc = Document()
        doc.layers = [Layer(name='A', items=[square(10, 10)])]
        setup = CamSetup(tools=[CamTool(id='f', name='F', kind='fraise', diameter=2.0)])
        op = Operation(name='g', kind='gravure', tool_id='f', depth=0.2, clear_z=0.8)
        seen = []
        real = S.rapid_retracts

        def spy(moves, safe, clear=None):
            seen.append((safe, clear))
            return real(moves, safe, clear)
        with mock.patch.object(S, 'rapid_retracts', spy):
            S.compute(doc, setup, op)
        self.assertEqual(seen, [(2.0, 0.8)])


class Traverses(unittest.TestCase):
    """Les deux Z de sécurité dans les parcours (le cœur les tient depuis le round 754 ; essais de garde) : au-dessus du
    brut jamais usiné, le Z haut ; au-dessus d'une poche d'avant, le Z bas ; jamais l'approche."""

    def setUp(self):
        self.pocket_item = square(0, 0, 60)
        self.a, self.b, self.c = square(10, 10), square(40, 40), square(85, 85)
        doc = Document()
        doc.plate = Plate(100, 100)
        doc.layers = [Layer(name='A', items=[self.pocket_item, self.a, self.b, self.c])]
        self.doc = doc
        self.setup = CamSetup(tools=[CamTool(id='p', name='P', kind='fraise', diameter=6.0),
                                     CamTool(id='g', name='G', kind='fraise', diameter=1.0)])
        self.pocket = Operation(name='poche', kind='poche', tool_id='p', depth=0.5, items=[self.pocket_item.id])

    def engrave(self, items, **k):
        return Operation(name='g', kind='gravure', tool_id='g', depth=0.2, items=[i.id for i in items], **k)

    def test_unmachined_high(self):
        self.setup.operations = [self.engrave([self.a, self.b, self.c], safe_z=3.0, clear_z=0.5)]
        tp, = S.compute_all(self.doc, self.setup)
        self.assertEqual({z for z, _x0, _x1 in laterals(tp)}, {3.0})            # jamais 0,5 (l'approche)

    def test_over_previous_pocket_low(self):
        self.setup.operations = [self.pocket, self.engrave([self.a, self.b, self.c], safe_z=3.0, safe_z_faced=0.2)]
        _p, tp = S.compute_all(self.doc, self.setup)
        lat = laterals(tp)
        self.assertIn(0.2, [z for z, _x0, _x1 in lat])                         # a → b : au-dessus de la poche
        for z, x0, x1 in lat:
            if max(x0, x1) > 60:
                self.assertEqual(z, 3.0)                                       # vers c : brut jamais usiné
            self.assertIn(z, (0.2, 3.0))
        self.assertTrue(any('déjà usinée' in w for w in tp.warnings))

    def test_every_rise_to_approach_rapid(self):
        self.setup.operations = [self.pocket, self.engrave([self.a, self.b, self.c])]
        for tp in S.compute_all(self.doc, self.setup):
            prev = None
            for m in tp.moves:
                if prev is not None and m.kind != 'rapid' and not m.is_arc and (m.x, m.y) == (prev.x, prev.y) \
                        and m.z > prev.z and m.z >= 0.5 - 1e-9:
                    self.fail(f'remontée en {m.kind} : {prev} → {m}')
                prev = m


if __name__ == '__main__':
    unittest.main()
