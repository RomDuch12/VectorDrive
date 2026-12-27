"""Round vprog (27/12) : les programmes par panneau suivent l'orientation de sortie, et un palpage que la pose du
programme rendrait faux bloque l'écriture. Relus ici, mot par mot, sans le code de l'application ; les places attendues
sont calculées à la main (la plaque tournée ou retournée, panneau par panneau), le palpeur joué à côté de la plaque
posée."""
import math
import os
import pathlib
import re
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'vprog.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

from tests import _posts  # noqa: E402

app = QApplication.instance() or QApplication([])

#: la place, sur la machine, du point (x, y) d'une plaque de W × H, zéro en bas à gauche de la plaque posée
POSE = {'normal': lambda x, y, W, H: (x, y),
        'miroir_y': lambda x, y, W, H: (W - x, y),               # retournée autour d'un axe vertical
        'miroir_x': lambda x, y, W, H: (x, H - y),
        'r180': lambda x, y, W, H: (W - x, H - y),
        'r90h': lambda x, y, W, H: (y, W - x),                   # quart de tour à droite : le bas passe à gauche
        'r90a': lambda x, y, W, H: (H - y, x),
        'miroir_r90a': lambda x, y, W, H: (H - y, W - x),
        'miroir_r90h': lambda x, y, W, H: (y, x)}
RETOURNE = {'miroir_y', 'miroir_x', 'miroir_r90a', 'miroir_r90h'}


def ecrit(toolpaths, setup, *, title='', machine=None, stem='programme', box_mm=None, origin=None):
    """Post d'essai : G0 à G3, I J depuis le départ, coordonnées depuis `origin`."""
    from vectordrive.cam.post import PostResult
    ox, oy = origin or (0.0, 0.0)
    lines, last = [], (0.0, 0.0)
    for tp in toolpaths:
        for m in tp.moves:
            g = {'rapid': 'G0', 'arc_cw': 'G2', 'arc_ccw': 'G3'}.get(m.kind, 'G1')
            ij = f' I{m.cx - last[0]:.5f} J{m.cy - last[1]:.5f}' if m.is_arc else ''
            lines.append(f'{g} X{m.x - ox:.5f} Y{m.y - oy:.5f} Z{m.z:.5f}{ij}')
            last = m.x, m.y
    return PostResult('\n'.join(lines + ['M30']) + '\n', [], '.nc')


ecrit.arcs = True


def relu(text: str) -> list:
    """Les traits sous Z 0 : [((x, y), (x, y) du milieu, (x, y), genre)] — un arc par son milieu, dans son sens."""
    out, x, y, z = [], None, None, 0.0
    for line in text.splitlines():
        w = {k: float(v) for k, v in re.findall(r'([GXYZIJ])(-?\d+\.?\d*)', line)}
        if 'X' not in w:
            continue
        a, b = (x, y), (w['X'], w['Y'])
        if x is not None and w['G'] > 0 and w['Z'] < 0 and z < 0:
            if w['G'] == 1:
                if math.dist(a, b) > 1e-6:
                    out.append((a, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), b, 1))
            else:
                c = a[0] + w['I'], a[1] + w['J']
                a0, a1 = (math.atan2(p[1] - c[1], p[0] - c[0]) for p in (a, b))
                turn = (a1 - a0) % (2 * math.pi) or 2 * math.pi
                if w['G'] == 2:
                    turn -= 2 * math.pi
                r, mid = math.dist(a, c), a0 + turn / 2
                out.append((a, (c[0] + r * math.cos(mid), c[1] + r * math.sin(mid)), b, int(w['G'])))
        x, y, z = *b, w['Z']
    return out


class Panneaux(unittest.TestCase):
    """Une plaque de 80 × 30, deux panneaux de 40 : un « L » et un rond dans le premier, un trait dans le second."""
    KEY = 'essai_vprog'

    def setUp(self):
        from vectordrive.cam import model
        from vectordrive.core import geom
        from vectordrive.core.document import Plate, Shape
        from vectordrive.ui.main_window import MainWindow
        cm = _posts.registered(self.KEY, ecrit)
        cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        self.w = MainWindow()
        self.addCleanup(self.close)
        self.p = self.w.cam_panel
        doc = self.w.canvas.doc
        doc.plate = Plate(width=80.0, height=30.0)
        self.shapes = [Shape(path=geom.Path([geom.polyline([(5, 4), (5, 24), (14, 24)])]), tool=0),
                       Shape(path=geom.Path([geom.polyline([(52, 7), (75, 7)])]), tool=0),
                       Shape(path=geom.Path([geom.circle((20, 12), 4)]), tool=0)]
        for sh in self.shapes:
            doc.add(sh)
        s = self.p.setup()
        self.tool = model.CamTool(name='Pointe', diameter=0.2, number=1, step_down=5.0, spindle=9000)
        s.tools, s.post, s.arc_fit = [self.tool], self.KEY, 0.01
        s.operations = [model.Operation(name='Trait', kind='gravure', tool_id=self.tool.id, depth=0.5,
                                        items=[sh.id for sh in self.shapes])]
        self.p._fill_posts()
        self.p.save(s)

    def close(self):
        box = getattr(self.p, 'done_box', None)
        if box is not None:
            box.close()
        self.w.settings.remove('dossier/programmes')
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def ecrire(self, how: str, origin: str = 'bottom_left', width: float = 40, fit: bool = True) -> tuple:
        """(les traits de chaque panneau, le rapport) dans l'orientation `how`."""
        from vectordrive.cam import panels as PN
        s = self.p.setup()
        s.output_orient = how
        self.p.save(s)
        self.p.compute()
        folder = self.dir / f'{how}_{origin}_{width}'
        folder.mkdir()
        self.dit = []
        with mock.patch('vectordrive.ui.reveal.done_message',
                        side_effect=lambda _p, _t, text, _f: self.dit.append(text)):
            got = self.p.write_panels(self.KEY, self.p.current_paths(),
                                      PN.plan((0, 0, 80, 30), width, 30, fit_last=fit),
                                      {'overlap': 0.0, 'origin': origin}, str(folder / 'j.nc'), (0, 0, 80, 30))
        self.assertEqual([f.name for f in got], ['j_P01.nc', 'j_P02.nc', 'j_panneaux.txt'])
        return [relu(f.read_text('ascii')) for f in got[:2]], got[2].read_text('ascii')

    def test_each_panel_turned_like_a_plate(self):
        """Le « L » a trois coins, le rond quatre points cardinaux, le trait du second panneau deux bouts : chacun à sa
        place sur le panneau posé dans l'orientation, comme le programme de la plaque entière."""
        for how, pose in POSE.items():
            with self.subTest(how=how):
                (one, two), _r = self.ecrire(how)
                ends = [q for a, _m, b, _g in one for q in (a, b)]
                for x, y in ((5, 4), (5, 24), (14, 24)):
                    want = pose(x, y, 40, 30)
                    self.assertLess(min(math.dist(want, q) for q in ends), 0.02, (how, x, y, want))
                c = pose(20, 12, 40, 30)
                round_ = [t for t in one if t[3] > 1]
                self.assertTrue(round_)
                for a, mid, b, _g in round_:             # par ses bouts et ses milieux : jamais du mauvais côté
                    for q in (a, mid, b):
                        self.assertAlmostEqual(math.dist(q, c), 4, delta=0.03)
                self.assertAlmostEqual(sum(math.dist(a, b) for a, _m, b, g in one if g == 1), 29, delta=0.05)
                self.assertEqual(len(two), 1)
                got = sorted((two[0][0], two[0][2]))
                want = sorted((pose(12, 7, 40, 30), pose(35, 7, 40, 30)))       # x − 40 : son propre coin
                for q, k in zip(got, want):
                    self.assertLess(math.dist(q, k), 0.02, (how, got, want))

    def test_the_plate_moves_where_the_report_says(self):
        """Le même point de la plaque, posée au zéro du panneau 1 puis poussée du déplacement écrit dans le rapport : au
        zéro du panneau 2."""
        for how, pose in POSE.items():
            for origin, (u, v) in (('bottom_left', (0, 0)), ('top_left', (0, 1)), ('center', (.5, .5))):
                with self.subTest(how=how, origin=origin):
                    (_one, two), text = self.ecrire(how, origin)
                    text = text.replace(',', '.')
                    zeros = [tuple(float(t) for t in q) for q in
                             re.findall(r'Zero du programme : point X (\S+) / Y (\S+) du dessin', text)]
                    (move,) = [tuple(float(t) for t in q) for q in
                               re.findall(r'Deplacement de la plaque depuis le panneau 1 : X (\S+) / Y (\S+) mm', text)]
                    W, H = pose(0, 0, 40, 30), pose(40, 30, 40, 30)
                    size = max(W[0], H[0]), max(W[1], H[1])          # la plaque posée
                    for k, z in enumerate(zeros):    # le point du dessin est bien ce coin du panneau posé
                        self.assertLess(math.dist(pose(z[0] - 40 * k, z[1], 40, 30), (u * size[0], v * size[1])), 1e-6)
                    end = two[0][0]                  # un bout du trait du second panneau, sur la machine
                    first = [pose(x, 7, 40, 30) for x in (52, 75)]   # ses deux bouts, plaque au zéro du premier
                    there = [(q[0] - u * size[0] + move[0], q[1] - v * size[1] + move[1]) for q in first]
                    self.assertLess(min(math.dist(end, q) for q in there), 0.02, (how, origin, end, there))

    def test_said(self):
        _paths, text = self.ecrire('miroir_y')
        self.assertIn('Orientation de sortie : miroir', text)
        self.assertIn('panneau par panneau', self.dit[0])
        self.assertTrue(all(len(line) < 140 for line in text.splitlines()))
        _paths, text = self.ecrire('normal')
        self.assertNotIn('Orientation', text)
        self.assertNotIn('Orientation', self.dit[0])

    def test_a_thread_keeps_its_hand(self):
        """Un filet à droite dans une plaque retournée reste à droite : l'outil y monte dans le sens trigonométrique."""
        from vectordrive.cam import model
        s = self.p.setup()
        t = model.CamTool(name='Filet', kind='filetage', diameter=2.4, number=2, step_down=5.0, spindle=9000)
        s.tools.append(t)
        s.operations = [model.Operation(name='M4', kind='taraudage', tool_id=t.id, depth=3.0, thread='M4',
                                        items=[self.shapes[2].id])]
        self.p.save(s)
        from vectordrive.cam import panels as PN
        turns = {}
        for how in ('normal', 'miroir_y'):
            s = self.p.setup()
            s.output_orient = how
            self.p.save(s)
            self.p.compute()
            with mock.patch('vectordrive.ui.reveal.done_message', return_value=None):
                got = self.p.write_panels(self.KEY, self.p.current_paths(), PN.plan((0, 0, 80, 30), 40, 30),
                                          {'overlap': 0.0, 'origin': 'bottom_left'}, str(self.dir / f'{how}.nc'),
                                          (0, 0, 80, 30))
            pts = [tuple(float(v) for v in q) for q in
                   re.findall(r'G[0-3] X(\S+) Y(\S+) Z(\S+)', got[0].read_text('ascii'))]
            cx = 20
            total = climb = 0.0
            for (x0, y0, z0), (x1, y1, z1) in zip(pts, pts[1:]):
                if min(z0, z1) < 0 and abs(z1 - z0) > 1e-6 and math.dist((x0, y0), (x1, y1)) > 1e-6:
                    a = math.atan2(y1 - 12, x1 - cx) - math.atan2(y0 - 12, x0 - cx)
                    total += (a + math.pi) % (2 * math.pi) - math.pi
                    climb += z1 - z0
            self.assertNotEqual(climb, 0)
            turns[how] = total / climb
        self.assertGreater(turns['normal'] * turns['miroir_y'], 0, turns)

    def test_what_leaves_the_plate_is_said(self):
        """Panneaux sur « La plaque », un trait qui en dépasse : son bout n'est dans aucun programme. C'est dit."""
        from vectordrive.core import geom
        from vectordrive.core.document import Shape
        note = 'dépasse de la zone couverte par les panneaux'
        self.ecrire('normal')
        self.assertNotIn(note, self.dit[-1])
        over = Shape(path=geom.Path([geom.polyline([(60, 20), (90, 20)])]), tool=0)
        self.w.canvas.doc.add(over)
        s = self.p.setup()
        s.operations[0].items.append(over.id)
        self.p.save(s)
        got, _report = self.ecrire('r180')
        self.assertLess(max(x for t in got for a, b, c, _k in t for x, _y in (a, b, c)), 40.01)     # 60 à 80 seulement
        self.assertIn(note, self.dit[-1])
        got, _report = self.ecrire('normal', width=50, fit=False)            # le dernier entier, de 50 à 100 : écrit
        self.assertAlmostEqual(max(x for a, b, c, _k in got[1] for x, _y in (a, b, c)), 40, places=2)
        self.assertNotIn(note, self.dit[-1])

    def test_probes_are_told_before_writing(self):
        """La fenêtre d'écriture : le palpage du coin de la plaque bloque les programmes des panneaux (au deuxième, le
        zéro irait au coin du premier), et rien d'autre."""
        import types
        from vectordrive.cam import model
        from vectordrive.cam import panels as PN
        from vectordrive.ui import write_window as WW
        cm = _posts.registered('essai_vprog_dit', palpe)
        cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        s = self.p.setup()
        s.operations.insert(0, model.Operation(name='Coin', kind='instruction', instruction='palpage_coin'))
        s.post = 'essai_vprog_dit'
        self.p.save(s)
        self.p.compute()
        win = types.SimpleNamespace(work=lambda _t, fn: fn(), step=lambda _s: None)
        for width, wanted in ((40, 1), (80, 0)):
            plan = PN.plan((0, 0, 80, 30), width, 30)
            job = WW.Panels(self.p, s.post, self.p.current_paths(), plan, {'overlap': 0.0, 'origin': 'bottom_left'},
                            (0, 0, 80, 30), 'essai').prepare(win)
            said = [n for n in (job.data.report.notes if job.data.report else [('', x) for x in job.data.texts])
                    if 'palpage réglé pour la plaque entière' in n[1]]
            self.assertEqual(len(said), wanted, said)
            self.assertTrue(all(lv in ('', 'bloquant') for lv, _t in said))


ecrits: list = []                                        # les palpages reçus par le post d'essai, réglages complets


def palpe(toolpaths, setup, *, title='', machine=None, stem='programme', box_mm=None):
    """Post d'essai qui écrit les palpages."""
    from vectordrive.cam import instructions as INS
    from vectordrive.cam.post import PostResult
    ecrits[:] = [INS.params_of(c['name'], c['params']) for tp in toolpaths for c in tp.cycles]
    return PostResult('M30\n', [], '.nc')


palpe.instructions = ('palpage_z', 'palpage_coin', 'palpage_arete', 'palpage_rectangle', 'palpage_symetrie',
                      'mesure_orientation')
COTE = {'Avant gauche': (-1, -1), 'Avant droit': (1, -1), 'Arrière gauche': (-1, 1), 'Arrière droit': (1, 1),
        'X+ (arête à droite)': (1, 0), 'X− (arête à gauche)': (-1, 0),
        'Y+ (arête derrière)': (0, 1), 'Y− (arête devant)': (0, -1)}


class Palpages(unittest.TestCase):
    """Une plaque de 80 × 30, zéro en bas à gauche, posée dans les huit orientations. Ou l'écriture est bloquée, ou le
    palpeur part à côté de la plaque posée, touche ce qu'il cherche, et le zéro reste au zéro du programme."""
    KEY = 'essai_vprog_palpe'

    def setUp(self):
        cm = _posts.registered(self.KEY, palpe)
        cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)

    def ecrire(self, name, params, how, rect=(0, 0, 80, 30), zero=(0.0, 0.0)):
        """(réglages écrits, bloqué) : comme l'écriture d'un programme, orientation puis post."""
        from vectordrive.cam import model, post
        tp = model.Toolpath('i', '', [], name='Palpe', cycles=[{'kind': 'instruction', 'name': name, 'params': params}])
        tps, origin, _box = post.oriented([tp], how, rect, zero, (0, 0, -5, 80, 30, 0), model.CamSetup())
        res = post.run(self.KEY, tps, model.CamSetup(), origin=origin)
        return ecrits[0], any(str(w).startswith('BLOQUANT') and 'Palpe' in str(w) for w in res.warnings)

    @staticmethod
    def pose(how):
        """Largeur et hauteur de la plaque posée."""
        a, b = POSE[how](0, 0, 80, 30), POSE[how](80, 30, 80, 30)
        return max(a[0], b[0]), max(a[1], b[1])

    def test_corner(self):
        free = set()
        for how in POSE:
            W, H = self.pose(how)
            for corner in ('Avant gauche', 'Avant droit', 'Arrière gauche', 'Arrière droit'):
                sx, sy = COTE[corner]
                x, y = 80 * (sx > 0), 30 * (sy > 0)
                with self.subTest(how=how, corner=corner):
                    p, blocked = self.ecrire('palpage_coin', {'corner': corner, 'x': x, 'y': y, 'distance': 8.0,
                                                              'origin_x_shift': -x, 'origin_y_shift': -y}, how)
                    if blocked:
                        self.assertNotEqual(how, 'normal')
                        continue
                    free.add((how, corner))
                    sx, sy = COTE[p['corner']]
                    # X : palpé depuis le dehors, à 8 mm du coin le long de Y ; Y : de même ; Z : sur la plaque
                    self.assertFalse(0 < p['x'] + 3 * sx < W, p)
                    self.assertFalse(0 < p['y'] + 3 * sy < H, p)
                    self.assertTrue(0 < p['x'] - 8 * sx < W and 0 < p['y'] - 8 * sy < H, p)
                    self.assertLess(math.dist((p['x'] + p['origin_x_shift'], p['y'] + p['origin_y_shift']), (0, 0)),
                                    1e-6, 'le zéro n’est plus celui du programme')
        self.assertTrue({('normal', c) for c in list(COTE)[:4]} <= free)
        # le coin du zéro : toujours écrit ; les autres : dans les poses qui gardent la largeur et la hauteur
        self.assertTrue({(how, 'Avant gauche') for how in POSE} <= free)
        self.assertTrue({(how, 'Arrière droit') for how in ('miroir_y', 'miroir_x', 'r180')} <= free)

    def test_edge(self):
        free = set()
        for how in POSE:
            W, H = self.pose(how)
            for side in list(COTE)[4:]:
                sx, sy = COTE[side]
                x, y = 40 + 30 * sx, 15 + 5 * sy         # sur la plaque, à 10 mm de l'arête
                shift = {'origin_x_shift': -80.0 * (sx > 0), 'origin_y_shift': -30.0 * (sy > 0)}
                with self.subTest(how=how, side=side):
                    p, blocked = self.ecrire('palpage_arete', {'direction': side, 'x': x, 'y': y, **shift}, how)
                    if blocked:
                        self.assertNotEqual(how, 'normal')
                        continue
                    free.add((how, side))
                    sx, sy = COTE[p['direction']]
                    edge = (W if sx > 0 else 0) if sx else (H if sy > 0 else 0)
                    self.assertAlmostEqual((p['x'] if sx else p['y']) + 10 * (sx + sy), edge, msg=str(p))
                    self.assertAlmostEqual(edge + (p['origin_x_shift'] if sx else p['origin_y_shift']), 0, msg=str(p))
        self.assertTrue({('normal', c) for c in list(COTE)[4:]} <= free)
        self.assertTrue({(how, side) for how in POSE for side in ('X− (arête à gauche)', 'Y− (arête devant)')} <= free)

    def test_inside_the_plate(self):
        """Le coin d'une poche, qui tourne avec la plaque : bloqué dès que la pose le change ; et une valeur mesurée qui
        ne devient pas l'origine, d'un côté inchangé : écrite."""
        for how in POSE:
            _p, blocked = self.ecrire('palpage_coin', {'corner': 'Avant gauche', 'view': 'Intérieur', 'x': 20.0,
                                                       'y': 10.0}, how)
            self.assertEqual(blocked, how != 'normal', how)
        p, blocked = self.ecrire('palpage_arete', {'direction': 'X− (arête à gauche)', 'x': 33.0, 'y': 8.0,
                                                   'result': 'Aucun (valeur seule)'}, 'miroir_x')
        self.assertFalse(blocked)
        self.assertEqual((p['x'], p['y']), (33.0, 22.0))

    def test_already_set_for_the_posed_plate(self):
        """Réglé d'avance pour la plaque posée (le côté palpé y est le bon, le zéro aussi) : écrit tel quel."""
        for how, pose in POSE.items():
            W, H = self.pose(how)
            back = {'r90h': 'r90a', 'r90a': 'r90h'}.get(how, how)            # la pose à l'envers
            for corner in list(COTE)[:4]:
                sx, sy = COTE[corner]
                at = (W * (sx > 0), H * (sy > 0))
                x, y = POSE[back](*at, W, H)             # le point du dessin qui y arrive
                self.assertLess(math.dist(pose(x, y, 80, 30), at), 1e-9)
                shift = {'origin_x_shift': -at[0], 'origin_y_shift': -at[1]}
                size = {'width_x': W, 'width_y': H}
                for name, params in (('palpage_coin', {'corner': corner, 'distance': 8.0}),
                                     ('palpage_rectangle', {'origin': corner, **size})):
                    with self.subTest(how=how, corner=corner, name=name):
                        p, blocked = self.ecrire(name, {**params, 'x': x, 'y': y, **shift}, how)
                        self.assertFalse(blocked)
                        self.assertLess(math.dist((p['x'], p['y']), at), 1e-6)
                        self.assertEqual(p.get('corner', p.get('origin')), corner)
            if how != 'normal':                          # le même, zéro ailleurs : bloqué
                x, y = POSE[back](W, H, W, H)
                _p, blocked = self.ecrire('palpage_coin', {'corner': 'Arrière droit', 'x': x, 'y': y,
                                                           'origin_x_shift': 5.0 - W, 'origin_y_shift': -H}, how)
                self.assertTrue(blocked)

    def test_rounded_to_the_thousandth(self):
        """Le centre d'une plaque de 75,681 × 33,911, pris au millième par « Prendre sur la sélection » : pas bloqué."""
        from vectordrive.cam import instructions as INS
        rect = (5.758, 5.101, 5.758 + 75.681, 5.101 + 33.911)
        zero = ((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2)
        params = INS.from_selection('palpage_rectangle', {'origin': 'Centre'}, rect)
        for how in POSE:
            with self.subTest(how=how):
                p, blocked = self.ecrire('palpage_rectangle', params, how, rect, zero)
                self.assertFalse(blocked)
                self.assertLess(math.hypot(p['x'], p['y']), 0.002)           # au zéro du programme

    def test_rectangle_of_the_plate(self):
        free = set()
        for how in POSE:
            W, H = self.pose(how)
            for zero in ((0.0, 0.0), (40.0, 15.0)):
                for corner in ('Centre', 'Avant gauche', 'Arrière droit'):
                    with self.subTest(how=how, zero=zero, corner=corner):
                        sx, sy = COTE.get(corner, (0, 0))
                        x, y = 40.0 + 40 * sx, 15.0 + 15 * sy
                        p, blocked = self.ecrire('palpage_rectangle', {
                            'origin': corner, 'x': x, 'y': y, 'width_x': 80.0, 'width_y': 30.0,
                            'origin_x_shift': zero[0] - x, 'origin_y_shift': zero[1] - y}, how, zero=zero)
                        if blocked:
                            self.assertNotEqual(how, 'normal')
                            continue
                        free.add((how, zero, corner))
                        self.assertEqual((p['width_x'], p['width_y']), (W, H))
                        sx, sy = COTE.get(p['origin'], (0, 0))
                        u, v = zero if zero == (0.0, 0.0) else (W / 2, H / 2)     # le zéro du programme, sur la plaque
                        self.assertLess(math.dist((p['x'] + u, p['y'] + v), (W * (1 + sx) / 2, H * (1 + sy) / 2)),
                                        1e-6, p)
                        self.assertLess(math.dist((p['x'] + p['origin_x_shift'], p['y'] + p['origin_y_shift']), (0, 0)),
                                        1e-6, p)
        self.assertTrue({(how, (40.0, 15.0), 'Centre') for how in POSE} <= free)
        self.assertTrue({(how, (0.0, 0.0), 'Avant gauche') for how in POSE} <= free)

    def test_two_marks(self):
        """Mesure d'orientation : les repères tournés avec la plaque, et l'axe où ils s'alignent aussi ; sinon l'angle
        trouvé serait de 90°, et tout le programme tournerait d'autant."""
        for how, pose in POSE.items():
            with self.subTest(how=how):
                p, blocked = self.ecrire('mesure_orientation', {'x1': 5.0, 'y1': 6.0, 'x2': 75.0, 'y2': 6.0}, how)
                self.assertFalse(blocked)
                self.assertLess(math.dist((p['x1'], p['y1']), pose(5, 6, 80, 30)), 1e-6)
                along_x = abs(p['x2'] - p['x1']) > abs(p['y2'] - p['y1'])
                self.assertEqual(p['axis'][0], 'X' if along_x else 'Y')
                if not along_x:                          # l'axe déjà réglé pour la plaque posée : gardé
                    p, _b = self.ecrire('mesure_orientation', {'x1': 5.0, 'y1': 6.0, 'x2': 75.0, 'y2': 6.0,
                                                               'axis': 'Y (+ Z)'}, how)
                    self.assertEqual(p['axis'][0], 'Y')

    def test_surface_probe_follows(self):
        for how, pose in POSE.items():
            p, blocked = self.ecrire('palpage_z', {'x': 12.0, 'y': 7.0}, how)
            self.assertFalse(blocked)
            self.assertLess(math.dist((p['x'], p['y']), pose(12, 7, 80, 30)), 1e-6)

    def test_panels(self):
        """En panneaux : le coin de la plaque n'est au zéro que du premier ; l'arête de devant l'est pour tous."""
        from vectordrive.cam import panels as PN
        from vectordrive.cam.model import Toolpath

        def said(name, params, how='normal'):
            tp = Toolpath('i', '', [], name='Palpe', cycles=[{'kind': 'instruction', 'name': name, 'params': params}])
            return PN.probe_warnings(PN.plan((0, 0, 80, 30), 40, 30), [tp], how, zero=(0.0, 0.0))
        self.assertEqual(len(said('palpage_coin', {})), 1)
        self.assertTrue(said('palpage_coin', {})[0].startswith('BLOQUANT'))
        self.assertEqual(said('palpage_arete', {'direction': 'Y− (arête devant)', 'x': 20.0, 'y': 10.0}), [])
        self.assertEqual(len(said('palpage_arete', {'direction': 'X− (arête à gauche)', 'x': 10.0, 'y': 15.0})), 1)
        self.assertEqual(said('palpage_z', {'x': 20.0, 'y': 10.0}), [])
        front = {'direction': 'Y− (arête devant)', 'x': 20.0, 'y': 10.0}
        self.assertEqual(len(said('palpage_arete', front, 'r180')), 1)
        # zéro du dessin au centre de la plaque, qui est aussi le coin du panneau 2 : l'arête de gauche reste bloquée
        tp = Toolpath('i', '', [], name='Palpe', cycles=[{
            'kind': 'instruction', 'name': 'palpage_arete',
            'params': {'direction': 'X− (arête à gauche)', 'x': 10.0, 'y': 15.0}}])
        self.assertEqual(len(PN.probe_warnings(PN.plan((0, 0, 80, 30), 40, 30), [tp], 'normal', zero=(40.0, 15.0))), 1)


if __name__ == '__main__':
    unittest.main()
