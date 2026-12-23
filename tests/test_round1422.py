"""Round rpoches2 (demande du 19/12 : « l'ébauche aux valeurs de coupe, la finition plus vite ») : une opération qui
laisse une surépaisseur puis l'enlève par sa passe de finition ébauche à l'avance d'ébauche, quel que soit le cadre
actif ; l'avance de chaque passe est dite dans le formulaire. Formes fabriquées."""
import os
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np                                                   # noqa: E402
from PySide6.QtCore import QLocale                                   # noqa: E402
from PySide6.QtWidgets import QApplication                           # noqa: E402

from vectordrive.cam import model as M, setupsheet, strategies as S, timing   # noqa: E402
from vectordrive.core import geom                                    # noqa: E402
from vectordrive.core.document import Document, Layer, Shape        # noqa: E402
from vectordrive.ui import cam_panel as CP, zpass                    # noqa: E402


def cone(**kw):
    return M.CamTool(**{**dict(id='c', name='Cône', kind='conique', tip=0.6, angle=30.0, diameter=4.0, feed=1500.0,
                               finish_feed=1900.0, plunge=200.0), **kw})


def mill(**kw):
    return M.CamTool(**{**dict(id='f', name='Fraise', kind='fraise', diameter=2.0, feed=1500.0, finish_feed=1900.0,
                               plunge=200.0, step_down=0.5), **kw})


def job(kind, tool, **kw):
    doc = Document()
    doc.layers = [Layer(name='A', items=[Shape(path=geom.Path([geom.rect(0, 0, 20, 12)]))])]
    op = M.Operation(**{**dict(kind=kind, tool_id=tool.id, name=kind, depth=1.0, feed_frame='finition', feed=1600.0,
                               finish_feed=2000.0), **kw})
    return doc, M.CamSetup(tools=[tool], operations=[op]), op


WITH = (('vcarve', cone, dict(stock=0.1, vcarve_finish=True)),
        ('prismatique', cone, dict(stock=0.1, vcarve_finish=True)),
        ('contour', mill, dict(stock=0.2, finish=True)),
        ('contour', mill, dict(stock=0.2, finish=True, trochoidal=True, troch_width=3.0, troch_step=0.3)),
        ('poche', mill, dict(stock=0.2, finish=True)),
        ('poche', mill, dict(stock=0.2, finish=True, pocket_mode='balayage')))


class Feeds(unittest.TestCase):

    def test_ebauche_a_son_avance_finition_a_la_sienne(self):
        """Avant : cadre Finition actif, la première passe en pleine matière partait à l'avance de finition."""
        for kind, tool, kw in WITH:
            with self.subTest(kind, **kw):
                tool = tool()
                doc, setup, op = job(kind, tool, **kw)
                tp = S.compute(doc, setup, op)
                cut = [m for m in tp.moves if m.kind not in ('rapid', 'plunge')]
                self.assertEqual({M.move_feed(m, op, tool) for m in cut if not m.fin}, {1600.0})
                self.assertEqual({M.move_feed(m, op, tool) for m in cut if m.fin}, {2000.0})
                self.assertEqual(M.pass_feeds(op, tool), (1600.0, 2000.0))

    def test_pas_de_passe_de_finition_dans_ces_parcours(self):
        """Relecture : la case cochée, mais un parcours qui rend avant sa passe de finition — l'avance du cadre actif,
        comme avant, pas celle d'ébauche."""
        C = dict(stock=0.2, finish=True, finish_feed=800.0)
        for kind, kw in (('contour', dict(side='sur')), ('contour', dict(leave_uncut=1.0)),
                         ('contour', dict(common_line=True)),
                         ('poche', dict(pocket_mode='balayage', sweep_texture=True))):
            with self.subTest(kind, **kw):
                tool = mill()
                doc, setup, op = job(kind, tool, **C, **kw)
                tp = S.compute(doc, setup, op)
                self.assertTrue(tp.moves)
                self.assertFalse([m for m in tp.moves if m.fin])
                self.assertEqual(M.pass_feeds(op, tool, [tp]), (800.0, None))
                self.assertIn(zpass.feeds_text(op, tool),                     # en texture : les réglages n'en savent rien
                              ('', 'Avance : toutes les passes à 800 mm/min (cadre Finition actif)'))
        _doc, _setup, op = job('contour', mill(), common_line=True, lead_in=1.0, **C)     # entrée tangente : elle y est
        self.assertTrue(M.has_finish_pass(op))

    def test_poche_en_texture_avec_finition(self):
        """Seconde relecture : en texture, « seulement le reste » finit vraiment par sa passe : ses deux avances."""
        big, tool = mill(id='g', diameter=6.0), mill()
        doc, setup, op = job('poche', tool, stock=0.2, finish=True, rest_previous=True, pocket_mode='balayage',
                             sweep_texture=True)
        setup.tools.append(big)
        setup.operations.insert(0, M.Operation(kind='poche', tool_id='g', name='avant', depth=1.0))
        tp = S.compute_all(doc, setup)[1]
        self.assertEqual({m.fin for m in tp.moves if m.kind == 'feed'}, {False, True})
        self.assertEqual(M.pass_feeds(op, tool, [tp]), (1600.0, 2000.0))
        seen = M.cut_setup(setup, [tp]).operations[1]
        self.assertEqual({(m.fin, M.move_feed(m, seen, tool)) for m in tp.moves if m.kind == 'feed'},
                         {(False, 1600.0), (True, 2000.0)})

    def test_laser(self):
        laser = M.CamTool(id='l', name='L', kind='laser', feed=800.0, finish_feed=1000.0)
        _doc, _setup, op = job('contour', laser, stock=0.2, finish=True)
        self.assertEqual(M.pass_feeds(op, laser), (2000.0, None))

    def test_relief_limite_au_passage_de_l_outil(self):
        """Son tour de finition est marqué ; les mouvements, eux, sont les mêmes que sans la marque."""
        tool = mill()
        doc, setup, op = job('poche', tool, stock=0.2, finish=True, finish_skip_frame=True, relief_band=True)
        doc.layers[0].items = [Shape(path=geom.Path([geom.rect(0, 0, 30, 30), geom.rect(8, 8, 14, 14)]))]
        tp = S.compute(doc, setup, op)
        fins = [m.fin for m in tp.moves if m.kind == 'feed']
        self.assertEqual(set(fins), {False, True})
        for frame in ('finition', 'ebauche'):             # son tour change donc d'avance en cadre Ébauche aussi
            op.feed_frame = frame
            self.assertEqual({(m.fin, M.move_feed(m, op, tool)) for m in tp.moves if m.kind == 'feed'},
                             {(False, 1600.0), (True, 2000.0)})
        op.feed_frame = 'finition'
        real = S.mill_chains

        def unmarked(*a, fin_from=None, **k):
            return real(*a, **k)
        with mock.patch.object(S, 'mill_chains', unmarked):
            self.assertEqual(S.compute(doc, setup, op).moves, tp.moves)

    def test_deux_avances_seulement_avec_deux_sortes_de_passes(self):
        """Propriété, sur toutes les stratégies : le temps, la fiche et le programme ne prennent deux avances que si le
        parcours calculé a des passes des deux sortes ; sans mouvement marqué, l'avance d'avant ce round."""
        shapes = ([geom.rect(0, 0, 20, 12)], [geom.rect(0, 0, 30, 30), geom.rect(8, 8, 14, 14)],
                  [geom.rect(0, 0, 2.2, 10)], [geom.rect(0, 0, 0.5, 10)])
        variants = [dict(), dict(side='sur'), dict(side='interieur'), dict(leave_uncut=1.0), dict(common_line=True),
                    dict(common_line=True, lead_in=1.0), dict(chain_cut=True), dict(tabs=2),
                    dict(pocket_mode='balayage'), dict(pocket_mode='balayage', sweep_texture=True),
                    dict(finish_skip_frame=True, relief_band=True), dict(finish_skip_frame=True, vcarve_max_steps=2),
                    dict(vcarve_mode='axe'), dict(vcarve_edges_only=True), dict(prism_hollow=True)]
        both = none = 0
        for kind in M.OP_KINDS:
            tool = cone() if kind in ('vcarve', 'prismatique', 'chanfrein_bord') else mill()
            for cs in shapes:
                for kw in variants if kind in M.FINISH_PASS else [{}]:
                    doc, setup, op = job(kind, tool, stock=0.15, finish=True, vcarve_finish=True, finish_feed=800.0,
                                         **kw)
                    doc.layers[0].items = [Shape(path=geom.Path(list(cs)))]
                    try:
                        tp = S.compute(doc, setup, op)
                    except Exception:                       # une stratégie à qui il manque un modèle, une plaque…
                        continue
                    cut = [m for m in tp.moves if m.kind not in ('rapid', 'plunge')]
                    if not cut:
                        continue
                    kinds = {bool(m.fin) for m in cut}
                    with self.subTest(kind, **kw):
                        _rough, fin = M.pass_feeds(op, tool, [tp])
                        self.assertEqual(fin is not None, len(kinds) == 2 and kind in M.FINISH_PASS)
                        seen = M.cut_setup(setup, [tp]).operations[0]
                        got = {M.move_feed(m, seen, tool) for m in cut if not isinstance(m.fin, M.Rate)}
                        if kinds == {False}:
                            none += 1
                            self.assertEqual(got, {M.frame_feed(op, tool)})
                        elif kind in M.FINISH_PASS:
                            both += len(kinds) == 2
                            self.assertEqual(got, {800.0 if f else 1600.0 for f in kinds})
        self.assertGreater(both, 20)
        self.assertGreater(none, 20)

    def test_finition_demandee_mais_absente_du_parcours(self):
        """Un parcours entier sans un seul mouvement de finition (aucune place) : partout l'avance d'avant."""
        from vectordrive.cam import post
        from vectordrive.plugins import REGISTRY
        tool = cone()
        doc, setup, op = job('vcarve', tool, stock=0.1, vcarve_finish=True, finish_feed=800.0)
        tp = S.compute(doc, setup, op)
        for m in tp.moves:
            m.fin = False
        tp.finishes = False
        self.assertEqual(M.pass_feeds(op, tool, [tp]), (800.0, None))
        slow = timing.path_seconds(tp, setup)
        self.assertNotIn('; finition', setupsheet.build(doc, setup, [tp]))
        got = []

        def write(tps, st, **_k):
            got.append([M.move_feed(m, st.operations[0], tool) for m in tps[0].moves if m.kind == 'feed'])
            return post.PostResult('x', [], '.nc')
        with mock.patch.dict(REGISTRY.posts, {'essai_avances': ('Essai', write)}):
            post.run('essai_avances', [tp], setup)
        self.assertEqual(set(got[0]), {800.0})
        self.assertTrue(op.vcarve_finish)                                     # le dessin n'est pas touché
        op.vcarve_finish = False
        self.assertAlmostEqual(slow, timing.path_seconds(tp, setup), places=9)

    def test_les_mouvements_ne_suivent_pas_l_avance(self):
        """La limite des liaisons au fond (`stay_down_length`) garde l'avance du cadre actif."""
        tool = mill(diameter=0.8)
        _doc, _setup, op = job('poche', tool, stock=0.05, finish=True, finish_feed=1900.0)
        got = S.stay_down_length(op, tool, 0.5, -0.5)
        op.finish = False
        self.assertEqual(S.op_levels(op, tool)[0], -0.5)
        self.assertAlmostEqual(got, S.stay_down_length(op, tool, 0.5, -0.5))
        self.assertAlmostEqual(got, 1.0 * 1900.0 / 200.0)

    def test_attention_si_l_ebauche_va_plus_vite(self):
        from vectordrive.cam import preflight as PF
        tool = cone()
        doc, setup, op = job('vcarve', tool, stock=0.1, vcarve_finish=True, finish_feed=800.0)
        M.store(doc, setup)
        tp = S.compute(doc, setup, op)

        def said():
            return [n for n in PF.inspect(doc, setup, [tp], all_paths=[tp]).notes if 'plus vite' in n[1]]
        self.assertEqual(said(), [(PF.ATTENTION, '« vcarve » : passes d’ébauche à 1600 mm/min, plus vite que la finition '
                                                 '(800) : vérifier')])
        for kw in (dict(finish_feed=2000.0), dict(feed_frame='ebauche'), dict(vcarve_finish=False)):
            with self.subTest(**kw), mock.patch.multiple(op, **kw):
                self.assertEqual(said(), [])
        op.name = 'Cône 0.6 n. 2'                                             # le nom tel quel, les nombres à la virgule
        op.feed = 1600.5
        self.assertEqual(PF.rough_faster(setup, [tp]), [
            '« Cône 0.6 n. 2 » : passes d’ébauche à 1600,5 mm/min, plus vite que la finition (800) : vérifier'])

    def feeds_by_place(self, tp, op, tool):
        """[(a, b, avance)] des traits de coupe d'un parcours, arcs aplatis comme les panneaux le font."""
        out, prev = [], None
        for m in tp.moves:
            end = (m.x, m.y, m.z)
            if prev is not None and m.kind not in ('rapid', 'plunge'):
                pts = M.arc_points(prev, m, 0.01) if m.is_arc else [end]
                out += [(a, b, M.move_feed(m, op, tool)) for a, b in zip([prev, *pts], pts)]
            prev = end
        return out

    def same_feeds(self, whole, piece, how):
        """Chaque trait du morceau, en son milieu : sur un trait du parcours entier à la même avance."""
        A, B = (np.array([w[k] for w in whole]) for k in (0, 1))
        F = np.array([w[2] for w in whole])
        D = B - A
        L = np.maximum((D * D).sum(axis=1), 1e-18)
        self.assertTrue(piece, how)
        for a, b, f in piece[::1 + len(piece) // 150]:
            q = (np.array(a) + np.array(b)) / 2
            t = np.clip(((q - A) * D).sum(axis=1) / L, 0.0, 1.0)
            here = F[np.linalg.norm(A + D * t[:, None] - q, axis=1) < 1e-6]
            self.assertTrue(len(here), how)
            self.assertIn(f, here.tolist(), how)

    def test_un_morceau_va_a_l_avance_du_parcours_entier(self):
        """Propriété, seconde relecture : reprise d'usinage, panneaux, plaque décalée ou tournée, trajet inversé,
        déplacé, mis en arcs, session rouverte, et les uns après les autres : chaque trait garde l'avance qu'il a dans
        le programme entier — surtout un morceau qui s'arrête avant la finition."""
        from vectordrive.cam import arcfit, edit, panels, post, reassemble, restart
        from vectordrive.ui import session
        before = 0
        for fin in (2000.0, 800.0):
            for kind, tool, kw in tuple(w for w in WITH if 'trochoidal' not in w[2]) + (
                    ('poche', mill, dict(stock=0.2, finish=True, finish_skip_frame=True, relief_band=True)),
                    ('contour', mill, dict(stock=0.2, finish=True, side='sur'))):
                tool = tool()
                doc, setup, op = job(kind, tool, finish_feed=fin, **kw)
                outer = [geom.rect(0, 0, 30, 24)] + ([geom.rect(9, 8, 11, 8)] if kw.get('relief_band') else [])
                doc.layers[0].items = [Shape(path=geom.Path(outer))]
                setup.arc_fit = 0.01
                tp = S.compute_all(doc, setup)[0]
                seen = M.cut_setup(setup, [tp]).operations[0]
                whole = self.feeds_by_place(tp, seen, tool)
                total = {f: sum(1 for w in whole if w[2] == f) for f in {w[2] for w in whole}}

                def check(piece, how, place=True):
                    nonlocal before
                    how = f'{kind} {kw} {fin:g} : {how}'
                    cut = [m for m in piece.moves if m.kind not in ('rapid', 'plunge')]
                    if not cut:
                        return
                    before += piece.finishes and not any(m.fin for m in cut)
                    self.assertEqual(piece.finishes, tp.finishes, how)
                    mine = M.cut_setup(setup, [piece]).operations[0]
                    self.assertAlmostEqual(timing.path_seconds(piece, setup), self.seconds(piece, setup, mine), 6)
                    if place:
                        self.same_feeds(whole, self.feeds_by_place(piece, mine, tool), how)
                    else:                                                     # ailleurs, mais entier : le même compte
                        got = self.feeds_by_place(piece, mine, tool)
                        self.assertEqual({f: sum(1 for w in got if w[2] == f) for f in {w[2] for w in got}}, total, how)

                def again(t):
                    return session.paths_from_bytes(session.paths_bytes([t]))[0]
                grid = panels.plan(panels.path_bounds([tp]), 10, 8)
                check(again(tp), 'session')
                for rank, part in panels.split([tp], grid).items():
                    for t in part:
                        check(t, f'panneau {rank}')
                        check(again(t), f'panneau {rank}, session')
                check(post.shifted([tp], (3.0, 2.0))[0], 'décalé', False)
                check(post.oriented([tp], 'r90h', (0, 0, 30, 24))[0][0], 'tourné', False)
                op.setup_face = 'F'                                           # une autre prise, ramenée sur la pièce
                with mock.patch.object(reassemble, 'transform', lambda *_a: (np.eye(3), np.zeros(3))):
                    check(reassemble.reassemble(doc, [tp], [op])[0], 'autre prise')
                op.setup_face = ''
                check(edit.reversed_toolpath(tp), 'inversé')
                check(edit.translated_toolpath(tp, 5.0, 0.0, 0.0), 'déplacé', False)
                rows = restart.rows(tp.moves)
                last = next((i for i, m in enumerate(tp.moves) if m.fin), len(tp.moves))
                early = [i for i in rows if i < last - 1] or rows
                for a, b in ((early[0], early[-1]), (early[len(early) // 2], early[-1]), (rows[len(rows) // 2], rows[-1])):
                    if (a, b) == (rows[0], rows[-1]):                         # tout le parcours : pas une reprise
                        continue
                    restart.choose(op, tp.moves, a, b)
                    cut = S.compute_all(doc, setup)[0]
                    self.assertIsNotNone(cut.uncut)
                    check(cut, f'reprise {a} à {b}')
                    check(again(cut), f'reprise {a} à {b}, session')          # son parcours complet n'y est pas
                    check(arcfit.fit_toolpaths([cut], 1e-7)[0], f'reprise {a} à {b}, arcs')
                    for part in panels.split([cut], grid).values():
                        for t in part:
                            check(t, f'reprise {a} à {b}, panneau')
                restart.forget(op)
        self.assertGreater(before, 50)                                        # des morceaux d'avant la finition

    def seconds(self, tp, setup, op):
        """Le temps du parcours, son opération donnée telle quelle."""
        st = M.CamSetup(tools=setup.tools, operations=[op])
        with mock.patch.object(timing, 'cut_op', lambda o, _paths: o):
            return timing.path_seconds(tp, st)

    def test_parcours_sans_la_marque(self):
        """Une session d'avant : d'après ses mouvements, puis le parcours complet d'une reprise ; sinon, l'avance
        d'ébauche, jamais celle de finition en pleine matière."""
        import copy
        tool = cone()
        doc, setup, op = job('vcarve', tool, stock=0.1, vcarve_finish=True)
        tp = S.compute(doc, setup, op)
        self.assertIs(tp.finishes, True)
        tp.finishes = None
        self.assertEqual(M.pass_feeds(op, tool, [tp]), (1600.0, 2000.0))
        piece = copy.copy(tp)
        piece.moves = [m for m in tp.moves if not m.fin]
        self.assertIsNone(M.has_fin(piece))
        self.assertIs(M.cut_op(op, [piece]), op)
        self.assertEqual(M.pass_feeds(op, tool, [piece]), (1600.0, None))
        piece.uncut = (tp.moves, [], None)
        self.assertIs(M.cut_op(op, [piece]), op)
        piece.uncut = (piece.moves, [], None)                                 # entier, et sans finition
        self.assertEqual(M.pass_feeds(op, tool, [piece]), (2000.0, None))

    def test_reprise_avant_la_finition(self):
        """La fiche et l'avis d'une reprise arrêtée avant la finition : l'avance d'ébauche, et l'avis gardé."""
        from vectordrive.cam import preflight as PF, restart
        tool = mill()
        doc, setup, op = job('contour', tool, stock=0.2, finish=True, finish_feed=800.0, step_down=0.25)
        tp = S.compute_all(doc, setup)[0]
        first = next(i for i, m in enumerate(tp.moves) if m.fin)
        rows = [i for i in restart.rows(tp.moves) if i < first - 1]
        restart.choose(op, tp.moves, rows[0], rows[-1])
        cut = S.compute_all(doc, setup)[0]
        self.assertFalse(any(m.fin for m in cut.moves))
        self.assertEqual(M.pass_feeds(op, tool, [cut]), (1600.0, None))
        self.assertNotIn('; finition', setupsheet.build(doc, setup, [cut]))
        self.assertEqual(len(PF.rough_faster(setup, [cut])), 1)

    def test_sans_passe_de_finition_rien_ne_change(self):
        """Sans surépaisseur, ou sans la case : le cadre actif vaut pour toutes les passes, comme avant ; de même une
        case gardée d'un autre type de parcours."""
        for kind, tool, kw in (('vcarve', cone(), dict(stock=0.1)), ('vcarve', cone(), dict(vcarve_finish=True)),
                               ('contour', mill(), dict(stock=0.2)), ('contour', mill(), dict(finish=True)),
                               ('relief', cone(), dict(stock=0.2, finish=True)),
                               ('vcarve', cone(), dict(stock=0.1, finish=True)),
                               ('contour', mill(), dict(stock=-0.2, finish=True))):
            with self.subTest(kind, **kw):
                _doc, _setup, op = job(kind, tool, **kw)
                self.assertEqual(M.pass_feeds(op, tool), (2000.0, None))
                op.feed_frame = 'ebauche'
                self.assertEqual(M.pass_feeds(op, tool), (1600.0, None))

    def test_finition_de_l_outil(self):
        """Avance de finition laissée à l'outil : la passe de finition la garde dans le cadre Finition ; dans le cadre
        Ébauche, celle de l'opération l'emporte, comme avant."""
        tool = cone()
        _doc, _setup, op = job('vcarve', tool, stock=0.1, vcarve_finish=True, finish_feed=0.0)
        fin = M.Move('feed', 1, 0, 0, fin=True)
        self.assertEqual((M.pass_feeds(op, tool), M.move_feed(fin, op, tool)), ((1600.0, 1900.0), 1900.0))
        op.feed_frame = 'ebauche'
        self.assertEqual((M.pass_feeds(op, tool), M.move_feed(fin, op, tool)), ((1600.0, 1600.0), 1600.0))
        op.feed = 0.0                                                         # tout à l'outil
        self.assertEqual(M.pass_feeds(op, tool), (1500.0, 1900.0))
        op.feed_frame = 'finition'
        self.assertEqual(M.pass_feeds(op, tool), (1500.0, 1900.0))
        tool.feed = 0.0                                                       # aucune avance d'ébauche : rien d'inventé
        self.assertEqual(M.pass_feeds(op, tool), (1900.0, 1900.0))

    def test_le_temps_est_le_meme_dans_les_deux_cadres(self):
        doc, setup, op = job('vcarve', cone(), stock=0.1, vcarve_finish=True)
        tp = S.compute(doc, setup, op)
        fast = timing.path_seconds(tp, setup)
        op.feed_frame = 'ebauche'
        self.assertAlmostEqual(fast, timing.path_seconds(tp, setup), places=6)

    def test_fiche_de_reglage(self):
        doc, setup, op = job('vcarve', cone(), stock=0.1, vcarve_finish=True)
        html = setupsheet.build(doc, setup, [S.compute(doc, setup, op)])
        self.assertRegex(html, r'1\D?600\D* mm/min ; finition 2\D?000')
        op.vcarve_finish = False
        self.assertNotIn('; finition', setupsheet.build(doc, setup, []))

    def test_cycle_de_la_machine(self):
        """Un rectangle détouré peut partir en cycle, qui n'a qu'une avance : la fiche le dit, sans l'affirmer ; pas
        pour une forme qui n'a pas de cycle, ni pour une gravure."""
        doc, setup, op = job('contour', mill(), stock=0.2, finish=True)
        tp = S.compute(doc, setup, op)
        self.assertTrue(tp.cycles)
        self.assertIn('; finition 2000 mm/min (si la machine le fait par son cycle : une seule avance, 1600 mm/min)',
                      setupsheet.build(doc, setup, [tp]))
        doc.layers[0].items[0].path = geom.Path([geom.polyline([(0, 0), (20, 0), (5, 12)], closed=True)])
        tp = S.compute(doc, setup, op)
        self.assertFalse(tp.cycles)
        text = setupsheet.build(doc, setup, [tp])
        self.assertIn('; finition 2000', text)
        self.assertNotIn('cycle', text)
        self.assertFalse(M.may_cycle(M.Operation(kind='vcarve')))

    def test_passe_en_z_de_la_gravure(self):
        """« Passe en Z », que la gravure ne lit pas : ni dans la fiche, ni dans la liste des modèles, ni dans le
        résumé donné à l'assistant ; la sienne, oui."""
        from types import SimpleNamespace
        from vectordrive.agent.tools import ToolSet
        from vectordrive.ui.template_picker import row_of
        tool = cone(step_down=0.15)
        for own, sheet, row in ((0.0, 'en une fois', None), (0.25, '0,25 mm', 0.25)):
            with self.subTest(own):
                doc, setup, op = job('vcarve', tool, step_down=0.35, vcarve_step=own)
                html = setupsheet.build(doc, setup, [])
                self.assertIn(f'<td>{sheet}</td>', html)
                self.assertNotIn('0,35', html)
                self.assertNotIn('0,15', html)
                self.assertEqual(row_of('m', '', {'operations': [op.to_dict()], 'tools': [tool.to_dict()]})['step_down'],
                                 row)
                cam = SimpleNamespace(setup=lambda s=setup: s, toolpaths=[], op_label=lambda o: o.name)
                got = ToolSet._cam_summary(None, cam, op)
                self.assertEqual((got.get('vcarve_step'), 'step_down' in got), (own, False))
        doc, setup, op = job('contour', mill(), step_down=0.35)
        self.assertIn('<td>0,35 mm</td>', setupsheet.build(doc, setup, []))


class Form(unittest.TestCase):
    """L'avance dite dans le formulaire est celle du calcul."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def form(self, kind, tool, **kw):
        _doc, _setup, op = job(kind, tool, **kw)
        d = CP.FieldsDialog(None, 'Essai', op, doc=Document(), tools=[tool], preset=kind)
        d.show()
        self.app.processEvents()
        self.addCleanup(d.deleteLater)
        self.addCleanup(d.close)
        return d

    def test_gravure(self):
        tool = cone()
        d = self.form('vcarve', tool, stock=0.1, vcarve_finish=True)
        box = d.pass_box.feeds
        self.assertEqual(box.text(), 'Avance : passes d’ébauche à 1600 mm/min, passe de finition à 2000 mm/min')
        self.assertTrue(box.isVisibleTo(d.pass_box))
        self.assertEqual(d.feed_note.text(), box.text())
        d.widgets['vcarve_finish'].setChecked(False)                          # plus de passe de finition
        self.assertEqual(box.text(), 'Avance : toutes les passes à 2000 mm/min (cadre Finition actif)')
        d.set_feed_frame('ebauche')
        self.assertEqual(box.text(), 'Avance : toutes les passes à 1600 mm/min')
        d.widgets['feed'].setValue(512.5)
        self.assertEqual(box.text(), f'Avance : toutes les passes à 512{QLocale().decimalPoint()}5 mm/min')
        d.apply()
        self.assertEqual(M.pass_feeds(d.obj, tool), (512.5, None))

    def test_autres_parcours(self):
        d = self.form('contour', mill(), stock=0.2, finish=True)
        self.assertEqual(d.feed_note.text(),
                         'Avance : passes d’ébauche à 1600 mm/min, passe de finition à 2000 mm/min (rectangle ou rond '
                         'fait par le cycle de la machine : une seule avance, 1600 mm/min)')
        self.assertTrue(d.feed_note.isVisibleTo(d.feed_box))
        d.widgets['side'].setCurrentIndex(d.widgets['side'].findData('sur'))  # sur le trait : pas de finition
        self.assertEqual(d.feed_note.text(), 'Avance : toutes les passes à 2000 mm/min (cadre Finition actif)')
        for kind in ('percage', 'laser_decoupe'):                             # une seule avance, ou aucune : rien
            with self.subTest(kind):
                d = self.form(kind, mill())
                self.assertFalse(d.feed_note.isVisibleTo(d.feed_box))

    def test_egales(self):
        _doc, _setup, op = job('vcarve', cone(), stock=0.1, vcarve_finish=True, finish_feed=1600.0)
        self.assertEqual(zpass.feeds_text(op, cone()), 'Avance : toutes les passes à 1600 mm/min')


if __name__ == '__main__':
    unittest.main()
