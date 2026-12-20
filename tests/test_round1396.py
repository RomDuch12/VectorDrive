"""Round rtaucoeur (suite du plugin libre vd_tau, 17/12) : les trois écarts du cœur avec TauDrive, en réglages
d'opération laser, d'office comme avant — passages marqués et descendus (`laser_step`, `pass_files`), contour d'abord
(`contour_first`), première ligne du remplissage sur le bord (`hatch_edge`). Dessins fabriqués ici."""
import math
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rtaucoeur.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.cam import model, strategies as S  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

app = QApplication.instance() or QApplication([])
NEW = ('laser_step', 'pass_files', 'contour_first', 'hatch_edge')


def carre(cote=5.0):
    d = Document()
    d.plate = None
    d.add(Shape(path=geom.Path([geom.rect(-cote / 2, -cote / 2, cote, cote)])))
    return d


def calcul(d=None, **reg):
    s = model.CamSetup()
    t = model.CamTool(name='Laser', kind='laser', diameter=0.03, power=50.0, frequency=80.0, feed=1000.0)
    s.tools = [t]
    o = model.Operation(tool_id=t.id, **{k: v for k, v in reg.items() if k not in NEW})
    for k in NEW:                                       # avant le round : AttributeError attendu par l'essai
        if k in reg:
            if not hasattr(o, k):
                raise AttributeError(k)
            setattr(o, k, reg[k])
    s.operations = [o]
    return S.compute(d or carre(), s, o)


def traces(tp):
    """[(points, z)] des suites d'avances du parcours."""
    out, cur = [], None
    for m in tp.moves:
        if m.kind == 'rapid':
            cur = None
            continue
        if cur is None:
            cur = ([], m.z)
            out.append(cur)
        cur[0].append((m.x, m.y))
    return out


def passages(tp):
    """Les mouvements du parcours, coupés aux marques de passage."""
    starts = [i for i, m in enumerate(tp.moves) if getattr(m, 'passe', None) is not None]
    return [tp.moves[a:b] for a, b in zip(starts, starts[1:] + [len(tp.moves)])], \
        [tp.moves[i].passe for i in starts]


class Defaults(unittest.TestCase):
    def test_new_settings_default_to_the_old_behaviour(self):
        o = model.Operation()
        self.assertEqual([getattr(o, k) for k in NEW], [0.0, False, False, False])
        old = model.Operation.from_dict({'kind': 'laser_gravure', 'laser_passes': 3})   # dessin d'avant
        self.assertEqual([getattr(old, k) for k in NEW], [0.0, False, False, False])
        again = model.Operation.from_dict(model.Operation(laser_step=0.004673, contour_first=True).to_dict())
        self.assertEqual((again.laser_step, again.contour_first), (0.004673, True))
        for kind, extra in (('laser', {}), ('laser_gravure', {'resolution': 0.5, 'finish': True})):
            tp = calcul(kind=kind, laser_passes=3, **extra)
            self.assertFalse(any(getattr(m, 'passe', None) is not None for m in tp.moves), kind)
            self.assertTrue(all(abs(z) < 1e-12 for _p, z in traces(tp)), kind)


class Passes(unittest.TestCase):
    """Point 1 : un passage = un programme, descendu de `laser_step` (TauDrive : −k × descente)."""

    def test_line_passes_are_marked_and_go_down(self):
        tp = calcul(kind='laser', laser_passes=3, laser_step=0.004673, pass_files=True)
        parts, ks = passages(tp)
        self.assertEqual(ks, [0, 1, 2])
        self.assertEqual(parts[0][0].kind, 'rapid')             # la marque est sur un rapide (oscillation : gardé)
        for k, part in enumerate(parts):
            zs = {m.z for m in part if m.kind != 'rapid'}
            self.assertEqual(zs, {-0.004673 * k if k else 0.0}, k)
        self.assertEqual([len(traces(_T(p))) for p in parts], [1, 1, 1])

    def test_descent_alone_marks_the_passes_and_one_pass_is_not_marked(self):
        tp = calcul(kind='laser', laser_passes=2, laser_step=0.01)
        self.assertEqual(passages(tp)[1], [0, 1])
        tp = calcul(kind='laser', laser_passes=1, laser_step=0.01, pass_files=True)
        self.assertEqual(passages(tp)[1], [])
        tp = calcul(kind='laser', laser_passes=4, pass_files=True)                       # sans descente : Z 0
        parts, ks = passages(tp)
        self.assertEqual(ks, [0, 1, 2, 3])
        self.assertTrue(all(abs(m.z) < 1e-12 for p in parts for m in p if m.kind != 'rapid'))

    def test_engraving_passes_are_marked_and_kept_by_the_wobble(self):
        tp = calcul(kind='laser_gravure', resolution=0.5, finish=True, laser_passes=3, laser_step=0.015,
                    pass_files=True, wobble='circle', wobble_amplitude=0.05, wobble_pitch=0.05)
        parts, ks = passages(tp)
        self.assertEqual(ks, [0, 1, 2])
        for k, part in enumerate(parts):
            self.assertEqual({round(m.z, 9) for m in part if m.kind != 'rapid'}, {round(-0.015 * k, 9)}, k)

    def test_the_session_keeps_the_marks(self):
        from vectordrive.ui import session
        tp = calcul(kind='laser', laser_passes=3, laser_step=0.005, pass_files=True)
        flat = calcul(kind='laser', laser_passes=3)
        back = session.paths_from_bytes(session.paths_bytes([tp, flat]))
        self.assertEqual(passages(back[0])[1], [0, 1, 2])
        self.assertEqual([i for i, m in enumerate(back[0].moves) if getattr(m, 'passe', None) is not None],
                         [i for i, m in enumerate(tp.moves) if getattr(m, 'passe', None) is not None])
        self.assertEqual(passages(back[1])[1], [])
        import gzip
        import json
        import struct
        raw = gzip.decompress(session.paths_bytes([flat]))
        (n,) = struct.unpack_from('<I', raw, 4)
        self.assertNotIn('passes', json.loads(raw[8:8 + n])[0])     # parcours d'avant : rien de plus d'enregistré


class Kept(unittest.TestCase):
    """Relecture : les marques suivent le parcours refait (origine, plaque tournée ou en miroir, décalage, inversion),
    et la descente n'est pas prise pour un dépassement de la profondeur."""

    def zs(self, tp):
        parts, ks = passages(tp)
        return ks, [sorted({round(m.z, 9) for m in p if m.kind != 'rapid' and m.z <= 1e-6}) for p in parts]

    def test_marks_follow_the_remade_paths(self):
        from vectordrive.cam import edit, linkprev, post
        tp = calcul(kind='laser_gravure', resolution=0.5, finish=True, laser_passes=3, laser_step=0.01,
                    pass_files=True, contour_first=True)
        want = ([0, 1, 2], [[0.0], [-0.01], [-0.02]])
        self.assertEqual(self.zs(tp), want)
        self.assertEqual(self.zs(post.shifted([tp], (3.0, -2.0))[0]), want)
        box = (-2.5, -2.5, -1.0, 2.5, 2.5, 0.0)
        for how in ('r180', 'miroir_y'):
            got = post.oriented([tp], how, (box[0], box[1], box[3], box[4]), None, box)[0][0]
            self.assertEqual(self.zs(got), want, how)
        self.assertEqual(self.zs(edit.translated_toolpath(tp, 1.0, 2.0)), want)
        self.assertEqual(self.zs(linkprev._shifted(tp, 0.0)), want)
        back = edit.reversed_toolpath(tp)                          # inversé : les passages à rebours, chacun à son Z
        self.assertEqual(self.zs(back), ([2, 1, 0], [[-0.02], [-0.01], [0.0]]))
        self.assertEqual(sum(len(traces(_T(p))) for p in passages(back)[0]), len(traces(tp)))

    def test_descent_is_not_below_the_planned_depth(self):
        from vectordrive.cam import post
        s = model.CamSetup()
        t = model.CamTool(name='Laser', kind='laser', diameter=0.03, power=50.0, frequency=80.0, feed=1000.0)
        s.tools = [t]
        o = model.Operation(tool_id=t.id, kind='laser', laser_passes=10, depth=0.001)
        o.laser_step, o.pass_files = 0.05, True
        s.operations = [o]
        tp = S.compute(carre(), s, o)
        self.assertAlmostEqual(min(m.z for m in tp.moves), -0.45)
        self.assertFalse([w for w in post.check([tp], s) if 'profondeur' in w])
        tp.moves[-2].z = -0.6                                         # un vrai dépassement : toujours dit
        self.assertTrue([w for w in post.check([tp], s) if 'profondeur' in w])


class _T:
    def __init__(self, moves):
        self.moves = moves


class ContourFirst(unittest.TestCase):
    """Point 2 : le contour en tête de chaque passage, tel que dessiné."""

    def test_contour_before_the_fill_at_each_pass(self):
        reg = dict(kind='laser_gravure', resolution=0.5, finish=True, laser_passes=2, pass_files=True)
        after = calcul(**reg)
        parts, _ks = passages(after)
        for p in parts:
            t = traces(_T(p))
            self.assertGreater(len(t[-1][0]), 4)                    # d'office : le contour à la fin
            self.assertEqual(len(t[0][0]), 2)
        first = calcul(contour_first=True, **reg)
        parts, _ks = passages(first)
        rings = [traces(_T(p))[0][0] for p in parts]
        for ring in rings:
            self.assertEqual(len(ring), 5)
            self.assertEqual(ring[0], ring[-1])
            self.assertEqual(ring[:2], [(-2.5, -2.5), (2.5, -2.5)])  # le sens et le départ du dessin
        self.assertEqual(rings[0], rings[1])                       # le même à chaque passage
        self.assertEqual(sorted(len(t[0]) for t in traces(first)), sorted(len(t[0]) for t in traces(after)))

    def test_no_contour_stays_without_contour(self):
        tp = calcul(kind='laser_gravure', resolution=0.5, finish=False, contour_first=True)
        self.assertTrue(all(len(p) == 2 for p, _z in traces(tp)))


class EdgeRows(unittest.TestCase):
    """Point 3 : la première ligne sur le bord, puis tous les pas (TauDrive, `geometry.hatch`)."""

    @staticmethod
    def rows_of(tp):
        return sorted({round(p[0][1], 9) for p, _z in traces(tp) if len(p) == 2 and abs(p[0][1] - p[1][1]) < 1e-12})

    def test_first_row_on_the_edge(self):
        pitch = 0.045                                               # 5 / 0,045 = 111,1 : une ligne de plus au bord
        mid = self.rows_of(calcul(kind='laser_gravure', resolution=pitch, finish=False))
        edge = self.rows_of(calcul(kind='laser_gravure', resolution=pitch, finish=False, hatch_edge=True))
        want = []                                                   # y = bas + k × pas, bas ≤ y < haut
        for k in range(int(5.0 / pitch) + 2):
            y = -2.5 + k * pitch
            if y > 2.5:
                break
            if -2.5 <= y < 2.5:
                want.append(round(y, 9))
        self.assertEqual(edge, want)
        self.assertEqual((edge[0], len(edge)), (-2.5, 112))
        self.assertAlmostEqual(mid[0], -2.5 + pitch / 2)            # d'office : au milieu du pas, comme avant
        self.assertEqual(len(mid), 111)

    def test_rotated_and_inset_rows_keep_their_pitch(self):
        tp = calcul(kind='laser_gravure', resolution=0.2, finish=False, hatch_edge=True, hatch_angle=30.0,
                    hatch_inset=0.1)
        segs = [p for p, _z in traces(tp)]
        self.assertTrue(segs)
        a = math.radians(30.0)
        offs = sorted({round(-x * math.sin(a) + y * math.cos(a), 6) for p in segs for x, y in p[:1]})
        self.assertTrue(all(abs(b - a_ - 0.2) < 1e-6 for a_, b in zip(offs, offs[1:])))


class Form(unittest.TestCase):
    def test_fields_shown_and_descent_not_rounded(self):
        from vectordrive.ui import cam_panel
        s = model.CamSetup()
        t = model.CamTool(name='Laser', kind='laser', diameter=0.03, power=50.0, frequency=80.0, feed=1000.0)
        s.tools = [t]
        op = model.Operation(tool_id=t.id, kind='laser_gravure', laser_passes=3)
        op.laser_step = 0.004673
        d = cam_panel.FieldsDialog(None, 'Opération', op, Document(), s.tools)
        self.addCleanup(d.deleteLater)
        for n in NEW:
            self.assertFalse(d.rows[n][1].isHidden(), n)
        self.assertEqual(d.widgets['laser_step'].decimals(), 6)
        d.widgets['contour_first'].setChecked(True)
        d.apply()
        self.assertEqual((op.laser_step, op.contour_first, op.hatch_edge), (0.004673, True, False))
        d.widgets['kind'].setCurrentIndex(d.widgets['kind'].findData('laser'))
        self.assertFalse(d.rows['laser_step'][1].isHidden())
        self.assertTrue(d.rows['contour_first'][1].isHidden())
        self.assertTrue(d.rows['hatch_edge'][1].isHidden())
        d.widgets['kind'].setCurrentIndex(d.widgets['kind'].findData('contour'))
        self.assertTrue(all(d.rows[n][1].isHidden() for n in NEW))


if __name__ == '__main__':
    unittest.main()
