"""Round rdatsel (demande du 14/12, 19 h 30) : « Taraudages surfaçages et découpes : charger la sélection doit produire
le code simpl comme nd en prenant en compte les formes sélectionnées ». Côté cœur : le surfaçage de plusieurs cercles
ou rectangles disjoints choisis un à un (objets de l'opération) en fait un par forme (passes et cycle de la machine),
comme NeoDrive (« un surfaçage par plaque ») ; avant, une seule zone, leur encombrement — l'espace entre deux plaques
était surfacé aussi. Sans objet choisi (rien, ou une couleur) : une seule zone, comme avant (relecture du 14/12)."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rdatsel.ini'))

from vectordrive.cam import model, strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

BEFORE = 'avant : un seul surfaçage sur l’encombrement des formes choisies'


def run(*contours, pick='items', **kw):
    """Le surfaçage des contours ; `pick` : 'items' (les objets choisis un à un), 'colour' (leur couleur), '' (rien)."""
    d = Document()
    d.plate = None
    shapes = [Shape(path=geom.Path([c]), tool=0) for c in contours]
    for sh in shapes:
        d.add(sh)
    s = model.CamSetup()
    t = model.CamTool(name='F2', diameter=2, number=1, step_down=0.5, stepover=0.4, cut_length=10)
    s.tools = [t]
    chosen = {'items': {'items': [sh.id for sh in shapes]}, 'colour': {'sources': [0]}}.get(pick, {})
    op = model.Operation(kind='surfacage', tool_id=t.id, **chosen, **kw)
    s.operations = [op]
    return S.compute(d, s, op), s


def cut_xs(tp):
    return [m.x for m in tp.moves if m.kind != 'rapid']


class Facing(unittest.TestCase):
    def test_two_plates_each_its_own(self):
        tp, s = run(geom.rect(0, 0, 40, 20), geom.rect(60, 0, 30, 30), depth=0.2)
        self.assertEqual([(c['kind'], c['x'], c['y'], c['width'], c['height']) for c in tp.cycles],
                         [('surfacage_rectangle', 20.0, 10.0, 40.0, 20.0),
                          ('surfacage_rectangle', 75.0, 15.0, 30.0, 30.0)], BEFORE)
        gap = [x for x in cut_xs(tp) if 41.5 < x < 58.5]                # outil Ø2 : jusqu'à 41, dès 59
        self.assertEqual(gap, [], BEFORE + ' (passes entre les deux plaques)')
        self.assertLessEqual(min(cut_xs(tp)), -0.9)
        self.assertGreaterEqual(max(cut_xs(tp)), 90.9)
        zone, _floor = S.faced_zone(tp, s)
        from shapely.geometry import Point
        self.assertFalse(zone.contains(Point(50, 10)))                  # l'entre-deux n'est pas surfacé
        self.assertTrue(zone.contains(Point(20, 10)) and zone.contains(Point(75, 15)))

    def test_a_disc_and_a_plate(self):
        tp, _s = run(geom.circle((10, 10), 8), geom.rect(40, 0, 20, 20), depth=0.2, extension=0.5)
        self.assertEqual([c['kind'] for c in tp.cycles], ['surfacage_cercle', 'surfacage_rectangle'], BEFORE)
        self.assertAlmostEqual(tp.cycles[0]['diameter'], 16.0, places=6)
        self.assertEqual(tp.cycles[0]['extension'], 1.0)

    def test_one_zone_otherwise(self):
        """Des formes qui se chevauchent, ou une forme libre parmi elles : une seule zone, comme avant."""
        tp, _s = run(geom.rect(0, 0, 40, 20), geom.rect(30, 10, 30, 30), depth=0.2)
        self.assertEqual([(c['width'], c['height']) for c in tp.cycles], [(60.0, 40.0)])
        tp, _s = run(geom.rect(0, 0, 40, 20), geom.polygon((80, 10), 10, 5), depth=0.2)
        self.assertEqual(len(tp.cycles), 1)
        self.assertEqual(S.facing_shapes([]), [])

    def test_no_object_chosen_one_zone_as_before(self):
        """Relecture du 14/12 : ni objet choisi (rien, ou une couleur) ⇒ une seule zone, l'encombrement, comme avant —
        toutes machines (pas de cycle par trou ni d'entre-deux laissé brut)."""
        from shapely.geometry import Point
        for pick in ('', 'colour'):
            tp, s = run(geom.rect(0, 0, 40, 20), geom.rect(60, 0, 30, 30), geom.circle((50, 25), 1.65),
                        pick=pick, depth=0.2)
            self.assertEqual([(c['kind'], c['x'], c['y'], c.get('width'), c.get('height')) for c in tp.cycles],
                             [('surfacage_rectangle', 45.0, 15.0, 90.0, 30.0)], pick or 'rien')
            zone, _floor = S.faced_zone(tp, s)
            self.assertTrue(zone.contains(Point(50, 10)), pick or 'rien')   # l'entre-deux surfacé, comme avant

    def test_one_way_passes_each_shape_without_cycle(self):
        from shapely.geometry import Point
        tp, s = run(geom.rect(0, 0, 40, 20), geom.rect(60, 0, 30, 30), depth=0.2, face_direction='avalant')
        self.assertEqual(tp.cycles, [])
        zone, _floor = S.faced_zone(tp, s)
        self.assertFalse(zone.contains(Point(50, 10)), BEFORE)
        self.assertTrue(zone.contains(Point(20, 10)) and zone.contains(Point(75, 15)))


if __name__ == '__main__':
    unittest.main()
