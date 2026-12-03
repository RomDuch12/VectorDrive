"""Round rgamme (rapport de production, « Round D » ; corrigé au round rgamme2) : la gamme de production — un
programme principal et les programmes des lots nommés qu'il appelle, assemblés depuis un dessin FABRIQUÉ (deux bruts
sur le calque « Bruts », trois pièces sur le calque « Pièces », deux gravures en lots « logo » et « évidement »).

Le post-processeur d'essai écrit une ligne par instruction et par parcours ; une étape de la machine d'essai fait une
opération de plugin par forme de son calque. Les décalages d'origine sont suivis sur tous les chemins (Oui ou Non à
chaque pause ; un Non qui saute jusqu'à la question suivante, ou toute la suite). Les menus ne sont jamais ouverts
(`QMenu.exec`)."""
import copy
import itertools
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rgamme.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from vectordrive.cam import model  # noqa: E402
from vectordrive.cam import production as G  # noqa: E402
from vectordrive.cam.post import PostError, PostResult, program_groups  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Layer, Plate, Shape  # noqa: E402

KEY = 'essai_gamme'
STAMP = {'n': 0}
HOOK = {'issues': []}
BOX = (-10, -10, -25, 110, 40, 0)


def fake_post(toolpaths, setup, *, title='', machine=None, stem='programme', box_mm=None, doc=None, origin=None):
    STAMP['n'] += 1
    lines = [f'# ecrit le 03/12 a 10:{STAMP["n"] % 60:02d}', f'# BRUT {box_mm}',
             f'# FICHIER {getattr(setup, "gamme_file", "")}']
    for tp in toolpaths:
        for c in tp.cycles:
            if c.get('kind') != 'instruction':
                continue
            p = dict(c.get('params') or {})
            if c.get('name') == 'externe':
                lines.append(f'EXT {p.get("ref")}')
            else:
                lines.append(f'INS {c.get("name")} {json.dumps(p, sort_keys=True, ensure_ascii=False)}')
        if tp.moves:
            lines.append(f'PATH {tp.name} {len(tp.moves)}')
    return PostResult('\n'.join(lines) + '\n', [], '.prg', 'utf-8')


def _prepare(doc, step, origin):
    layer = next(L for L in doc.layers if L.name.casefold() == step['layer'].casefold())
    rows = [r for r in doc.extra.get('essai_ops', []) if not r['ref'].startswith(step['action'] + '-')]
    refs = []
    for k, it in enumerate(layer.items):
        ref = f'{step["action"]}-{k}'
        rows.append({'ref': ref, 'label': f'{step["action"]} {k}'})
        refs.append(ref)
    doc.extra['essai_ops'] = rows
    return refs, f'{len(refs)} forme(s)'


fake_post.gamme_steps = lambda: {
    'bruts': {'label': 'Surfaçage des bruts', 'layer': 'Bruts', 'prepare': _prepare},
    'pieces': {'label': 'Découpe des pièces', 'layer': 'Pièces', 'prepare': _prepare}}
fake_post.gamme_check = lambda files, main: list(HOOK['issues'])
fake_post.remarks = ('#',)                     # ses lignes de commentaire (la date d'écriture y est)


class Provider:
    label = 'Essai'
    posts = ()
    undo_keys = ('essai_ops',)

    def rows(self, doc):
        return [dict(r) for r in doc.extra.get('essai_ops', [])]


class Declared:
    """Le post-processeur et le fournisseur d'opérations d'essai, le temps d'un essai."""

    def __enter__(self):
        from vectordrive.plugins import REGISTRY
        self.R = REGISTRY
        self.old = REGISTRY.posts.get(KEY), REGISTRY.op_providers.get('essai')
        REGISTRY.posts[KEY] = ('Essai', fake_post)
        REGISTRY.op_providers['essai'] = Provider()
        from vectordrive.cam import external
        external._MATCHES.clear()
        HOOK['issues'] = []
        return self

    def __exit__(self, *a):
        for table, key, old in ((self.R.posts, KEY, self.old[0]), (self.R.op_providers, 'essai', self.old[1])):
            if old is None:
                table.pop(key, None)
            else:
                table[key] = old


def rect(x, y, w, h):
    return Shape(path=geom.Path([geom.rect(x, y, w, h)]))


def drawing():
    """Le dessin fabriqué : une plaque, deux bruts, trois pièces, deux gravures ; deux outils, deux opérations."""
    doc = Document(layers=[Layer(name='Gravures'), Layer(name='Bruts'), Layer(name='Pièces')])
    doc.plate = Plate(x=-10, y=-10, width=120, height=50, thickness=25)
    for x in (0, 60):
        doc.add(rect(x, 0, 50, 30), doc.layers[1])
    for x in (5, 30, 65):
        doc.add(rect(x, 5, 20, 20), doc.layers[2])
    logo, evid = rect(10, 10, 5, 5), rect(70, 10, 5, 5)
    doc.add(logo, doc.layers[0])
    doc.add(evid, doc.layers[0])
    t1 = model.CamTool(name='Cône 30', kind='conique', diameter=3, tip=0.2, angle=30, number=46, ref='REF46')
    t2 = model.CamTool(name='Cyl 6', kind='fraise', diameter=6, number=298, ref='REF298')
    a = model.Operation(name='Gravure logo', kind='gravure', tool_id=t1.id, items=[logo.id])
    b = model.Operation(name='Évidement', kind='poche', tool_id=t2.id, items=[evid.id])
    s = model.CamSetup(tools=[t1, t2], operations=[a, b], post=KEY)
    return doc, s, a, b


def paths_for(*ops):
    M = model.Move
    return [model.Toolpath(op_id=o.id, tool_id=o.tool_id, name=o.name,
                           moves=[M('rapid', 0, 0, 2), M('plunge', 0, 0, -0.1), M('feed', 5, 0, -0.1),
                                  M('rapid', 5, 0, 2)]) for o in ops]


def full_gamme(doc, s, a, b):
    g = G.empty()
    G.add_lot(g, 'logo')
    G.add_lot(g, 'évidement')
    G.set_lot(g, [a.id], 'logo')
    G.set_lot(g, [b.id], 'évidement')
    g['steps'] = [G.new_step('machine', action='bruts', layer='Bruts', z=0.04),
                  G.new_step('lot', lot='logo', z=-0.06),
                  G.new_step('pause', message='Vérifier la gravure'),
                  G.new_step('lot', lot='évidement', z=-0.06),
                  G.new_step('machine', action='pieces', layer='Pièces', z=0.04)]
    for st in g['steps']:
        if st['kind'] == 'machine':
            G.prepare(doc, s, st, KEY)
    return g


def ins(text):
    """Les instructions d'un programme d'essai : [(nom, réglages)]."""
    out = []
    for line in text.splitlines():
        if line.startswith('INS '):
            name, raw = line[4:].split(' ', 1)
            out.append((name, json.loads(raw)))
    return out


def every_path(text, skip_rest):
    """Les cumuls des décalages du programme d'essai, pour chaque suite de réponses aux questions : un Non saute
    jusqu'à la question suivante, ou toute la suite (`skip_rest`) — ce que ferait la machine."""
    found = ins(text)
    n = sum(1 for name, _p in found if name == 'question')
    out = set()
    for answers in itertools.product((True, False), repeat=n):
        total, q, on = 0.0, 0, True
        for name, p in found:
            if name == 'question':
                if not on and skip_rest:
                    break
                on = answers[q]
                q += 1
                if not on and skip_rest:
                    break
                continue
            if on and name == 'decalage_origine':
                total += p['z']
        out.add(round(total, 6))
    return out


class Model(unittest.TestCase):

    def test_lots_are_exclusive_and_renamed_everywhere(self):
        g = G.empty()
        self.assertEqual(G.add_lot(g, 'logo'), 'logo')
        self.assertEqual(G.add_lot(g, 'logo'), 'logo 2')            # nom rendu unique
        G.set_lot(g, ['a', 'b'], 'logo')
        G.set_lot(g, ['b'], 'logo 2')                                 # une opération : un seul lot
        self.assertEqual((G.lot_of(g, 'a'), G.lot_of(g, 'b')), ('logo', 'logo 2'))
        g['steps'] = [G.new_step('lot', lot='logo 2')]
        self.assertFalse(G.rename_lot(g, 'logo 2', 'LOGO'))           # pris (à la casse près)
        self.assertTrue(G.rename_lot(g, 'logo 2', 'évidement'))
        self.assertEqual(g['steps'][0]['lot'], 'évidement')           # l'étape suit
        self.assertTrue(G.remove_lot(g, 'évidement'))
        self.assertEqual((g['steps'], G.lot_of(g, 'b')), ([], ''))

    def test_damaged_data_is_cleaned(self):
        g = G.normalized({'main': ' ', 'lots': [{'name': 'x', 'ops': ['a', 5]}, {'name': 'X'}, 'n'],
                          'steps': [{'kind': 'lot', 'lot': 'x', 'z': 'abc'}, {'kind': '?'}, None,
                                    {'kind': 'pause'}], 'written': {'a.prg': 'ab', 'b': 3}})
        self.assertEqual(g['main'], 'Main')
        self.assertEqual(g['lots'], [{'name': 'x', 'ops': ['a']}])
        self.assertEqual([s['kind'] for s in g['steps']], ['lot', 'pause'])
        self.assertEqual(g['steps'][0]['z'], 0.0)
        self.assertEqual(g['written'], {'a.prg': 'ab'})
        self.assertTrue(g['steps'][1]['warmup'] and g['steps'][1]['preload'] and g['steps'][1]['park'])
        self.assertEqual(G.normalized('rien'), G.empty())

    def test_levels_come_back_to_zero_before_each_pause_and_at_the_end(self):
        g = G.normalized({'steps': [{'kind': 'operations', 'z': 0.04}, {'kind': 'lot', 'z': -0.06},
                                    {'kind': 'pause'}, {'kind': 'lot', 'z': -0.06}, {'kind': 'operations', 'z': 0.08},
                                    {'kind': 'pause'}, {'kind': 'lot', 'z': -0.1}]})
        lv = G.levels(g)
        self.assertEqual([dz for _i, _z, dz in lv], [0.04, -0.1, 0.06, -0.06, 0.14, -0.08, -0.1, 0.1])
        self.assertEqual([i for i, _z, _dz in lv], [0, 1, 2, 3, 4, 5, 6, None])
        self.assertEqual(G.outcomes(g), {0.0})                       # Oui / Non à chaque pause
        self.assertEqual(G.outcomes(g, skip_rest=True), {0.0})       # un Non qui saute toute la suite
        self.assertEqual(G.levels(G.empty()), [(None, 0.0, 0.0)])
        self.assertEqual(G.outcomes(G.empty()), {0.0})

    def test_same_program_ignores_the_header_date_only(self):
        a = '# ecrit le 03/12 a 10:01\nPATH x 4\n'
        self.assertTrue(G.same_program(a, a.replace('10:01', '11:59').replace('\n', '\r\n'), ('#',)))
        self.assertFalse(G.same_program(a, a.replace('PATH x 4', 'PATH x 5')))
        self.assertFalse(G.same_program(a, a + 'M30\n'))

    def test_names_are_ascii_and_collisions_are_seen(self):
        self.assertEqual(G.safe_name('évidement'), 'evidement')
        self.assertEqual(G.safe_name('Lot 1'), 'Lot_1')
        self.assertEqual(G.safe_name('***'), 'Programme')
        self.assertEqual(G.name_key('Évidement'), G.name_key('evidement'))
        self.assertEqual(G.name_key('Lot 1'), G.name_key('Lot_1'))
        self.assertNotEqual(G.name_key('Lot 1'), G.name_key('Lot 2'))
        self.assertEqual(G.safe_name('sans nom'), 'sans_nom')                  # un vrai nom, pas « Programme »
        for a, b in (('Programme', '★'), ('Логотип', '★'), ('Programme', 'Логотип'), ('a-b', 'ab')):
            self.assertTrue(set(G.name_keys(a)) & set(G.name_keys(b)), (a, b))  # même fichier ou même module
        self.assertFalse(set(G.name_keys('Programme')) & set(G.name_keys('sans nom')))

    def test_comment_lines_are_the_posts_own(self):
        a = '#100=1 (variable)\nG0 X0\n'
        self.assertFalse(G.same_program(a, a.replace('#100=1', '#100=2')))     # Fanuc : une variable, pas un
        self.assertTrue(G.same_program(a, a.replace('#100=1', '#100=2'), ('#',)))   # commentaire
        self.assertTrue(G.same_program('(LE 03/12)\nG0\n', '(LE 04/12)\nG0\n'))
        self.assertEqual(G.remarks_of('poste_inconnu'), G.REMARKS)
        with Declared():
            self.assertEqual(G.remarks_of(KEY), ('#',))

    def test_group_by_lot(self):
        doc, s, a, b = drawing()
        g = G.empty()
        G.add_lot(g, 'logo')
        G.set_lot(g, [a.id], 'logo')
        tps = paths_for(a, b)
        got = program_groups(tps, 'lot', lot_of=G.lot_groups(s, g))
        self.assertEqual([(suf, [tp.op_id for tp in part]) for suf, part in got], [('logo', [a.id]), ('', [b.id])])
        self.assertEqual(len(program_groups(tps, 'lot')), 1)                    # sans gamme : un fichier
        self.assertEqual(program_groups(tps, 'lot', lot_of=lambda tp: '')[0][0], '')
        got = program_groups(tps, 'lot', lot_of=lambda tp: 'a/b' if tp.op_id == a.id else 'a_b')
        self.assertEqual([suf for suf, _p in got], ['a_b', 'a_b_2'])          # jamais le même fichier


class Assembly(unittest.TestCase):

    def setUp(self):
        self.ctx = Declared().__enter__()
        self.addCleanup(self.ctx.__exit__)
        self.doc, self.s, self.a, self.b = drawing()
        self.g = full_gamme(self.doc, self.s, self.a, self.b)
        self.dir = tempfile.mkdtemp()
        self.tps = paths_for(self.a, self.b)

    def plan(self, box=BOX):
        return G.generate(self.doc, self.s, self.g, KEY, self.tps, self.dir, title='essai', box_mm=box)

    def test_main_and_lots_in_order(self):
        plan = self.plan()
        self.assertEqual(plan.blocking(), [])
        self.assertEqual([f.name for f in plan.files], ['logo.prg', 'evidement.prg', 'Main.prg'])   # en ASCII
        main = plan.files[-1].text
        steps = [ln.split(' ', 2)[:2] for ln in main.splitlines() if ln.startswith(('EXT', 'INS'))]
        self.assertEqual([s[1] if s[0] == 'INS' else 'EXT ' + s[1].split('-')[0] for s in steps],
                         ['decalage_origine', 'EXT bruts', 'EXT bruts', 'decalage_origine', 'appel_programme',
                          'decalage_origine', 'question', 'prechauffage', 'decalage_origine', 'appel_programme',
                          'decalage_origine', 'EXT pieces', 'EXT pieces', 'EXT pieces', 'decalage_origine'])
        found = ins(main)
        shifts = [p['z'] for n, p in found if n == 'decalage_origine']
        self.assertEqual(shifts, [0.04, -0.1, 0.06, -0.06, 0.1, -0.04])        # retour à 0 avant la pause
        self.assertFalse([p for n, p in found if n == 'decalage_origine' and 'toujours' in p])
        calls = [p for n, p in found if n == 'appel_programme']
        self.assertEqual([pathlib.Path(c['path']).name for c in calls], ['logo.prg', 'evidement.prg'])
        self.assertTrue(all(pathlib.Path(c['path']).parent == pathlib.Path(self.dir) for c in calls))
        q = next(p for n, p in found if n == 'question')
        self.assertEqual((q['message'], q['preload_ref'], q['preload_number'], q['preload_tool']),
                         ('Vérifier la gravure', 'REF298', 298, self.b.tool_id))
        logo, evid = plan.files[0].text, plan.files[1].text
        self.assertIn('PATH Gravure logo 4', logo)
        self.assertNotIn('Évidement', logo)
        self.assertIn('PATH Évidement 4', evid)
        self.assertTrue(all(f'# BRUT {BOX}' in f.text for f in plan.files))     # même brut
        self.assertEqual([f.text.splitlines()[2] for f in plan.files],
                         ['# FICHIER lot', '# FICHIER lot', '# FICHIER main'])

    def test_every_answer_comes_back_to_zero_with_two_pauses(self):
        self.g['steps'][3]['z'] = -0.1                                           # l'évidement plus bas
        self.g['steps'][4:4] = [G.new_step('pause', message='Vérifier l\'évidement')]
        self.g['steps'].append(G.new_step('lot', lot='logo', z=0.02))           # le logo repassé plus haut
        plan = self.plan()
        self.assertEqual(plan.blocking(), [], plan.issues)
        main = plan.files[-1].text
        self.assertEqual(sum(1 for n, _p in ins(main) if n == 'question'), 2)
        self.assertEqual(every_path(main, skip_rest=False), {0.0})               # Non : jusqu'à la question suivante
        self.assertEqual(every_path(main, skip_rest=True), {0.0})                # Non : toute la suite sautée
        self.assertEqual(G.outcomes(self.g) | G.outcomes(self.g, skip_rest=True), {0.0})

    def test_changing_a_lot_rewrites_only_its_program(self):
        written, same = G.write(self.plan(), self.g)
        self.assertEqual(written, ['logo.prg', 'evidement.prg', 'Main.prg'])    # les lots avant le principal
        self.assertEqual(self.g['last_folder'], self.dir)
        written, same = G.write(self.plan(), self.g)                             # rien n'a changé (la date, si)
        self.assertEqual((written, sorted(same)), ([], ['Main.prg', 'evidement.prg', 'logo.prg']))
        M = model.Move
        self.tps[1].moves.append(M('feed', 9, 9, -0.1))                         # l'évidement change
        asked = []
        written, same = G.write(self.plan(), self.g, confirm=lambda names: asked.append(names) or False)
        self.assertEqual((written, asked), (['evidement.prg'], []))              # le sien : pas de question
        self.assertIn('PATH Évidement 5', (pathlib.Path(self.dir) / 'evidement.prg').read_text(encoding='utf-8'))
        written, _same = G.write(self.plan(), self.g, force=True)
        self.assertEqual(len(written), 3)
        self.assertFalse([n for n in os.listdir(self.dir) if n.endswith('.tmp')])   # écrits à côté, puis remplacés

    def test_a_foreign_file_is_replaced_only_if_the_operator_agrees(self):
        (pathlib.Path(self.dir) / 'Main.prg').write_text('% programme de quelqu\'un d\'autre\n', encoding='utf-8')
        asked = []
        self.assertIsNone(G.write(self.plan(), self.g, confirm=lambda names: asked.append(names) or False))
        self.assertEqual(asked, [['Main.prg']])
        self.assertEqual(sorted(os.listdir(self.dir)), ['Main.prg'])            # rien n'est écrit
        self.assertIn('quelqu', (pathlib.Path(self.dir) / 'Main.prg').read_text(encoding='utf-8'))
        written, _same = G.write(self.plan(), self.g, confirm=lambda names: True)
        self.assertEqual(len(written), 3)
        p = pathlib.Path(self.dir) / 'logo.prg'                                  # retouché à la main depuis
        p.write_text(p.read_text(encoding='utf-8') + 'M30\n', encoding='utf-8')
        self.assertEqual(G.pending(self.plan(), self.g)[2], ['logo.prg'])

    def test_new_folder_rewrites_everything(self):
        G.write(self.plan(), self.g)
        self.dir = tempfile.mkdtemp()
        plan = self.plan()
        self.assertTrue(any(lv == 'info' and 'dossier a changé' in t for lv, t in plan.issues))
        written, _same = G.write(plan, self.g)
        self.assertEqual(len(written), 3)

    def test_blocking_problems_write_nothing(self):
        G.set_lot(self.g, [self.b.id], '')                                       # lot « évidement » vide
        plan = self.plan()
        self.assertTrue(any('aucune opération' in t for t in plan.blocking()))
        self.assertEqual(plan.files, [])
        self.assertTrue(any('dans aucune étape' in t for _lv, t in plan.issues))
        G.set_lot(self.g, [self.b.id], 'évidement')
        self.tps = paths_for(self.a)                                             # évidement pas calculé
        self.assertTrue(any('sans parcours' in t for t in self.plan().blocking()))
        self.tps = paths_for(self.a, self.b)
        self.assertTrue(any('Pas de plaque' in t for t in self.plan(box=None).blocking()))   # pas de brut commun
        HOOK['issues'] = [('bloquant', 'cumul des décalages non nul')]          # contrôle du plugin
        plan = self.plan()
        self.assertEqual(plan.blocking(), ['cumul des décalages non nul'])
        self.assertEqual(len(plan.files), 3)                                     # les textes, pour le dire
        g2 = G.empty()
        self.assertTrue(any('Gamme vide' in t for t in G.generate(self.doc, self.s, g2, KEY, self.tps,
                                                                  self.dir, box_mm=BOX).blocking()))
        self.assertTrue(any('Dossier' in t for t in G.generate(self.doc, self.s, self.g, KEY, self.tps,
                                                               '', box_mm=BOX).blocking()))

    def test_same_called_program_twice_is_refused(self):
        G.rename_lot(self.g, 'logo', 'Évidement!')                               # même programme que « évidement »
        plan = self.plan()
        self.assertTrue(any('même programme appelé' in t for t in plan.blocking()))
        self.assertEqual(plan.files, [])

    def test_names_without_letters_are_refused(self):
        G.rename_lot(self.g, 'logo', 'Programme')
        G.rename_lot(self.g, 'évidement', '★')                                   # tous deux : Programme.prg
        self.assertTrue(any('même programme appelé' in t for t in self.plan().blocking()))
        G.rename_lot(self.g, '★', 'sans nom')                                    # sans_nom.prg : accepté
        plan = self.plan()
        self.assertEqual(plan.blocking(), [], plan.issues)
        self.assertEqual([f.name for f in plan.files], ['Programme.prg', 'sans_nom.prg', 'Main.prg'])
        calls = [p for n, p in ins(plan.files[-1].text) if n == 'appel_programme']
        self.assertEqual([c['name'] for c in calls], ['Programme', 'sans_nom'])   # le nom de son fichier

    def test_file_names_given_by_the_post(self):
        def run(key, paths, s, *, stem='', **kw):
            res = fake_post(paths, s, stem=stem, box_mm=kw.get('box_mm'))
            res.files = [(('FunctionKey4' if s.gamme_file == 'main' else stem) + '.prg', res.text)]
            return res
        plan = G.generate(self.doc, self.s, self.g, KEY, self.tps, self.dir, box_mm=BOX, run=run)
        self.assertEqual(plan.blocking(), [], plan.issues)
        self.assertEqual([f.name for f in plan.files], ['logo.prg', 'evidement.prg', 'FunctionKey4.prg'])
        self.assertTrue(any(lv == 'info' and 'FunctionKey4.prg' in t for lv, t in plan.issues))

        def same(key, paths, s, *, stem='', **kw):                               # un post qui nomme tout pareil
            res = fake_post(paths, s, stem=stem, box_mm=kw.get('box_mm'))
            res.files = [('PROG.prg', res.text)]
            return res
        plan = G.generate(self.doc, self.s, self.g, KEY, self.tps, self.dir, box_mm=BOX, run=same)
        self.assertTrue(any('même nom : PROG.prg' in t for t in plan.blocking()))

    def test_operation_in_two_steps_is_refused(self):
        self.g['steps'].insert(1, G.new_step('operations', ops=[self.a.id], z=0.04))   # aussi dans le lot « logo »
        plan = self.plan()
        self.assertTrue(any('plusieurs étapes' in t and 'Gravure logo' in t for t in plan.blocking()))
        self.assertEqual(plan.files, [])

    def test_user_shift_or_question_is_said(self):
        shift = model.Operation(name='Décalage à la main', kind='instruction', instruction='decalage_origine',
                                params={'z': 0.1})
        self.s.operations.append(shift)
        self.g['steps'].insert(1, G.new_step('operations', ops=[shift.id], z=0.04))
        plan = self.plan()
        self.assertTrue(any(lv == 'attention' and 'hors des niveaux' in t and 'Décalage à la main' in t
                            for lv, t in plan.issues))

    def test_disabled_and_forgotten_operations_are_said(self):
        probe = model.Operation(name='Palpage du coin', kind='instruction', instruction='message',
                                params={'message': 'x'})
        self.s.operations.append(probe)                                          # une instruction dans aucune étape
        plan = self.plan()
        self.assertTrue(any('dans aucune étape' in t and 'Palpage du coin' in t for _lv, t in plan.issues))
        self.assertNotIn('Palpage', plan.files[-1].text)
        self.g['steps'].insert(0, G.new_step('operations', ops=[probe.id], z=0.04))
        probe.enabled = False                                                    # désactivée dans une étape
        plan = self.plan()
        self.assertTrue(any(lv == 'attention' and 'désactivée, pas écrite' in t for lv, t in plan.issues))
        self.assertTrue(any('aucune opération active' in t for t in plan.blocking()))
        probe.enabled = True
        self.b.enabled = False                                                   # l'évidement, désactivé dans son lot
        plan = self.plan()
        self.assertTrue(any('Évidement' in t and 'désactivée' in t for _lv, t in plan.issues))
        self.assertTrue(any('aucune opération active' in t for t in plan.blocking()))

    def test_disabled_operations_are_never_preloaded(self):
        c = model.Operation(name='Ébauche', kind='poche', tool_id=self.s.tools[0].id, enabled=False)
        self.s.operations.append(c)
        G.set_lot(self.g, [c.id, self.b.id], 'évidement')
        self.s.operations.remove(c)
        self.s.operations.insert(0, c)                                           # désactivée, en tête du lot
        self.assertEqual(G.next_tool(self.s, self.g, 2).number, 298)

    def test_machine_step_follows_its_layer(self):
        self.assertEqual(len(self.g['steps'][0]['refs']), 2)
        self.doc.add(rect(0, 50, 10, 10), self.doc.layers[1])                    # un brut de plus
        self.assertEqual(G.prepare(self.doc, self.s, self.g['steps'][0], KEY), (True, '3 forme(s)'))
        self.assertEqual(len(G.step_ops(self.s, self.g['steps'][0])), 3)
        rows = copy.deepcopy(self.doc.extra['essai_ops'])
        self.g['steps'][0]['layer'] = 'Brutz'                                    # faute de frappe
        ok, msg = G.prepare(self.doc, self.s, self.g['steps'][0], KEY)
        self.assertFalse(ok)
        self.assertIn('introuvable', msg)
        self.assertEqual((len(self.g['steps'][0]['refs']), self.doc.extra['essai_ops']), (3, rows))   # rien n'est
        self.assertTrue(any('introuvable' in t for t in self.plan().blocking()))                      # retiré
        self.assertFalse(G.prepare(self.doc, self.s, G.new_step('machine', action='?'), KEY)[0])

    def test_kept_in_the_vdz(self):
        from vectordrive.io import native
        G.store(self.doc, self.g)
        f = os.path.join(self.dir, 'gamme.vdz')
        native.write(self.doc, f)
        back = G.load(native.read(f))
        self.assertEqual(back, G.normalized(self.g))
        self.assertEqual([s['kind'] for s in back['steps']], ['machine', 'lot', 'pause', 'lot', 'machine'])
        G.store(self.doc, G.empty())
        self.assertNotIn(G.KEY, self.doc.extra)


class Window(unittest.TestCase):
    """La fenêtre de la gamme, dans le panneau FAO d'une fenêtre de VectorDrive."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.ctx = Declared().__enter__()
        self.addCleanup(self.ctx.__exit__)
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.addCleanup(self.close)
        doc, s, a, b = drawing()
        cur = self.w.canvas.doc
        cur.layers[:] = doc.layers
        cur.plate = doc.plate
        cur.extra.clear()
        self.p = self.w.cam_panel
        model.store(cur, s)
        self.p.refresh()
        self.a, self.b = a, b
        self.w.settings.setValue('fao/verifier', False)
        self.addCleanup(lambda: self.w.settings.remove('fao/verifier'))

    def close(self):
        self.w.modified = False
        self.w.close()

    def check_lot_op(self, d, op):
        from PySide6.QtCore import Qt
        it = next(d.lot_ops.item(i) for i in range(d.lot_ops.count())
                  if d.lot_ops.item(i).data(Qt.ItemDataRole.UserRole) == op.id)
        it.setCheckState(Qt.CheckState.Checked)
        self.app.processEvents()                                                 # la liste remplie après le signal

    def build(self, d, out):
        d.folder.setText(out)
        d._folder_changed()
        self.assertEqual(d.new_lot('logo'), 'logo')
        self.check_lot_op(d, self.a)
        d.new_lot('évidement')
        self.check_lot_op(d, self.b)
        self.assertEqual([x['ops'] for x in G.load(self.w.canvas.doc)['lots']], [[self.a.id], [self.b.id]])
        kinds = [d.add_kind.itemData(i) for i in range(d.add_kind.count())]
        self.assertIn(('machine', 'bruts'), kinds)                              # les étapes de la machine
        d.add_kind.setCurrentIndex(kinds.index(('machine', 'bruts')))
        d.add_step()
        d.fields['z'].setValue(0.04)
        d.add_step('lot')
        self.assertEqual(d.current_step()['lot'], 'logo')
        d.fields['z'].setValue(-0.06)
        self.assertEqual(d.current_step()['z'], -0.06)                           # le niveau d'avant proposé, puis le sien
        d.add_step('pause')
        d.fields['message'].setText('Vérifier la gravure')
        d.fields['message'].editingFinished.emit()
        d.add_step('lot')
        self.assertEqual(d.current_step()['lot'], 'évidement')                   # le lot pas encore appelé
        d.add_step('machine', 'pieces')
        self.assertEqual(d.current_step()['layer'], 'Pièces')
        d.fields['z'].setValue(0.04)

    def test_build_and_write_from_the_window(self):
        d = self.p.production_dialog(exec_dialog=False)
        out = tempfile.mkdtemp()
        self.build(d, out)
        self.assertEqual(d.steps.count(), 5)
        self.assertIn('Pause : « Vérifier la gravure »', d.steps.item(2).text())
        kept = G.load(self.w.canvas.doc)
        self.assertEqual([s['kind'] for s in kept['steps']], ['machine', 'lot', 'pause', 'lot', 'machine'])
        self.assertTrue(self.w.modified)
        with mock.patch.object(self.p, 'current_paths', return_value=paths_for(self.a, self.b)), \
                mock.patch.object(self.p, 'preflight', return_value=True) as pf:
            plan = d.run(write=True)
        self.assertEqual(plan.blocking(), [], d.report.toPlainText())
        self.assertEqual(sorted(n for n, _t in pf.call_args.kwargs['files']),
                         ['Main.prg', 'evidement.prg', 'logo.prg'])             # vérification : tous, le principal aussi
        self.assertEqual(sorted(os.listdir(out)), ['Main.prg', 'evidement.prg', 'logo.prg'])
        self.assertIn('Écrits :', d.report.toPlainText())
        refs = G.load(self.w.canvas.doc)['steps'][0]['refs']
        self.assertEqual(len(refs), 2)                                           # préparée à l'écriture
        with mock.patch.object(self.p, 'current_paths', return_value=paths_for(self.a, self.b)), \
                mock.patch.object(self.p, 'preflight', return_value=False):
            d.run(write=True)
        self.assertIn('abandonnée', d.report.toPlainText())                      # refusée à la vérification
        with mock.patch.object(self.p, 'current_paths', return_value=paths_for(self.a, self.b)), \
                mock.patch.object(self.p, 'preflight', return_value=True):
            d.run(write=True)
        self.assertIn('Inchangés, pas réécrits', d.report.toPlainText())
        d.steps.setCurrentRow(2)
        self.assertTrue(d.move_step(-1))                                         # la pause avant le logo
        self.assertEqual([s['kind'] for s in G.load(self.w.canvas.doc)['steps']][:3], ['machine', 'pause', 'lot'])
        self.assertTrue(d.remove_step())
        self.assertEqual(len(G.load(self.w.canvas.doc)['steps']), 4)

    def test_check_leaves_the_drawing_as_it_was(self):
        d = self.p.production_dialog(exec_dialog=False)
        self.build(d, tempfile.mkdtemp())
        doc = self.w.canvas.doc
        with mock.patch.object(self.p, 'current_paths', return_value=paths_for(self.a, self.b)), \
                mock.patch.object(self.p, 'preflight', return_value=True):
            d.run(write=True)
        self.w.modified = False
        undo, before = len(self.w._undo), copy.deepcopy(doc.extra)
        with mock.patch.object(self.p, 'current_paths', return_value=paths_for(self.a, self.b)):
            plan = d.run(write=False)                                            # rien n'a changé
        self.assertEqual(plan.blocking(), [], d.report.toPlainText())
        self.assertEqual((self.w.modified, len(self.w._undo), doc.extra), (False, undo, before))
        doc.add(rect(0, 40, 10, 10), doc.layers[1])                              # un brut de plus
        self.w.modified = False
        before = copy.deepcopy(doc.extra)
        with mock.patch.object(self.p, 'current_paths', return_value=paths_for(self.a, self.b)):
            d.run(write=False)                                                   # vu, mais pas gardé
        self.assertIn('3 forme(s)', d.report.toPlainText())
        self.assertEqual((self.w.modified, len(self.w._undo), doc.extra), (False, undo, before))
        with mock.patch.object(self.p, 'current_paths', return_value=paths_for(self.a, self.b)), \
                mock.patch.object(self.p, 'preflight', return_value=False):
            d.run(write=True)                                                    # « Écrire » refusé : rien d'écrit,
        self.assertIn('abandonnée', d.report.toPlainText())                      # la préparation pas gardée
        self.assertEqual((self.w.modified, len(self.w._undo), doc.extra), (False, undo, before))
        with mock.patch.object(self.p, 'current_paths', return_value=paths_for(self.a, self.b)), \
                mock.patch.object(self.p, 'preflight', return_value=True):
            d.run(write=True)                                                    # écrit : gardé, un pas d'annulation
        self.assertEqual(len(G.load(doc)['steps'][0]['refs']), 3)
        self.assertEqual((self.w.modified, len(self.w._undo)), (True, undo + 1))

    def test_main_alone_is_verified_and_post_errors_are_caught(self):
        d = self.p.production_dialog(exec_dialog=False)
        out = tempfile.mkdtemp()
        d.folder.setText(out)
        d._folder_changed()
        st = d.add_step('operations')
        st['ops'] = [self.a.id, self.b.id]                                       # une gamme sans lot
        d.commit()
        with mock.patch.object(self.p, 'current_paths', return_value=paths_for(self.a, self.b)), \
                mock.patch.object(self.p, 'preflight', return_value=True) as pf, \
                mock.patch('vectordrive.cam.postcheck.verify', return_value=['relu']) as pc:
            plan = d.run(write=True)
        self.assertEqual(plan.blocking(), [], d.report.toPlainText())
        self.assertEqual([n for n, _t in pf.call_args.kwargs['files']], ['Main.prg'])
        self.assertEqual(len(pf.call_args.args[0]), 2)                           # ses parcours vérifiés
        self.assertEqual(pc.call_count, 1)
        self.assertIn('Main.prg : relu', d.report.toPlainText())
        self.assertTrue(self.p.preflight([], [], exec_dialog=False, files=[('Main.prg', plan.files[0].text)]))
        with mock.patch.object(G, 'generate', side_effect=PostError('arc impossible')):
            self.assertIsNone(d.run(write=False))
        self.assertIn('arc impossible', d.report.toPlainText())
        with mock.patch.object(G, 'generate', side_effect=KeyError('x')):
            self.assertIsNone(d.run(write=True))
        self.assertIn('Erreur du post-processeur', d.report.toPlainText())

    def test_overwrite_asks_first(self):
        d = self.p.production_dialog(exec_dialog=False)
        out = tempfile.mkdtemp()
        self.build(d, out)
        (pathlib.Path(out) / 'logo.prg').write_text('% autre\n', encoding='utf-8')
        with mock.patch.object(self.p, 'current_paths', return_value=paths_for(self.a, self.b)), \
                mock.patch.object(self.p, 'preflight', return_value=True), \
                mock.patch.object(d, 'ask_overwrite', return_value=False) as ask:
            d.run(write=True)
        self.assertEqual(ask.call_args.args[0], ['logo.prg'])
        self.assertIn('fichiers existants sont gardés', d.report.toPlainText())
        self.assertEqual(os.listdir(out), ['logo.prg'])

    def test_previous_window_is_freed(self):
        from PySide6.QtCore import QCoreApplication, QEvent
        import shiboken6
        first = self.p.production_dialog(exec_dialog=False)
        second = self.p.production_dialog(exec_dialog=False)
        self.assertIs(self.p.production_box, second)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertFalse(shiboken6.isValid(first))
        self.assertTrue(shiboken6.isValid(second))

    def test_one_undo_step_for_the_window(self):
        d = self.p.production_dialog(exec_dialog=False)
        d.new_lot('logo')
        d.add_step('lot')
        d.add_step('pause')
        self.assertEqual(len(G.load(self.w.canvas.doc)['steps']), 2)
        self.w.undo()
        self.assertNotIn(G.KEY, self.w.canvas.doc.extra)

    def test_menu_entry_and_group_choice(self):
        self.assertIn('lot', self.p.GROUP_LABELS)
        self.assertTrue(self.p.group_dialog('lot'))
        self.assertEqual(self.p.setup().program_group, 'lot')
        d = self.p.production_dialog(exec_dialog=False)
        self.assertEqual(d.steps.count(), 0)
        with mock.patch.object(self.p, 'current_paths', return_value=[]):
            plan = d.run(write=False)
        self.assertTrue(any('Gamme vide' in t for t in plan.blocking()))
        self.assertIn('Rien n\'est écrit', d.report.toPlainText())


if __name__ == '__main__':
    unittest.main()
