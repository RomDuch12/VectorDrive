"""Round rsc3d (demande du 14/12 : « Utilise solidcraft pour improve 3d ») : l'import et l'export 3D de VectorDrive
contrôlés contre des pièces de référence faites par SolidCraft (`tests/sc3d/` : plaque à congés et 4 trous, boîtier
en coque avec bossage taraudé, arbre étagé avec sphère et trou de goupille, 3 corps dont un cylindre d'axe (1,1,1)) et
leurs mesures exactes (`refs.json` : volumes, aires, boîtes, cylindres du noyau de SolidCraft).

Avant : les triangles d'un STEP étaient tournés au hasard de la triangulation (la moitié des faces regardaient vers
l'intérieur de la matière : volume signé faux, faces → calques 2D du mauvais côté, dépouilles retournées), une face
citée retournée par sa coque (ORIENTED_FACE, ORIENTED_CLOSED_SHELL à .F.) gardait son sens, et un STEP enregistré par
VectorDrive était « redressé » à la relecture (un arbre couché le long de X revenait debout)."""
import json
import os
import pathlib
import re
import shutil
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rsc3d.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import numpy as np  # noqa: E402

from vectordrive.core import face2d  # noqa: E402
from vectordrive.core.analysis3d import draft_angles  # noqa: E402
from vectordrive.io import model3d  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent / 'sc3d'
REFS = json.loads((HERE / 'refs.json').read_text(encoding='utf-8'))
STEPS = ('plaque', 'boitier', 'arbre', 'multi')
VOL_REL = 0.01          # maillage à la tolérance de corde du lecteur (pas de 10° au plus) : mesuré 0,53 % au plus
AREA_REL = 0.001        # mesuré 0,014 % au plus
BOX_MM = 0.05           # tolérance de corde du lecteur (0,05 mm au plus) : mesuré 0,036 mm (arbre, r 10)


def signed_volume(T) -> float:
    T = np.asarray(T, dtype=np.float64).reshape(-1, 3, 3)
    return float(np.einsum('ij,ij->i', T[:, 0], np.cross(T[:, 1], T[:, 2])).sum() / 6.0)


def area(T) -> float:
    T = np.asarray(T, dtype=np.float64).reshape(-1, 3, 3)
    return float(0.5 * np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1).sum())


def bodies(m) -> dict:
    """{nom : triangles} des corps du modèle."""
    b = m.body_ids()
    return {m.body_name(k): np.asarray(m.triangles, dtype=np.float64)[b == k] for k in range(m.body_count())}


def same_way_edges(T, min_area: float = 1e-4) -> int:
    """Arêtes parcourues deux fois dans le même sens (deux triangles voisins tournés l'un contre l'autre), triangles
    d'aire non nulle seulement (une écharde plate n'a pas de sens)."""
    T = np.asarray(T, dtype=np.float64).reshape(-1, 3, 3)
    T = T[0.5 * np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1) > min_area]
    key = np.round(T.reshape(-1, 3) * 1e4).astype(np.int64)
    _u, inv = np.unique(key, axis=0, return_inverse=True)
    idx = inv.reshape(-1, 3)
    e = np.concatenate([idx[:, [0, 1]], idx[:, [1, 2]], idx[:, [2, 0]]])
    _d, cnt = np.unique(e, axis=0, return_counts=True)
    return int((cnt > 1).sum())


def reversed_faces(text, faces) -> str:
    """Les faces `faces` (« #n ») déclarées dans l'autre sens, de façon conforme (ISO 10303-42) : same_sense ET sens de
    chacune de leurs bornes inversés — la même face, vue de l'autre côté."""
    flip = {'.T.': '.F.', '.F.': '.T.'}
    for f in faces:
        n = f.lstrip('#')
        m = re.search(rf"^#{n}=ADVANCED_FACE\('[^']*',\(([^)]*)\),#\d+,(\.[TF]\.)\);$", text, re.M)
        assert m is not None, f
        text = text[:m.start(2)] + flip[m.group(2)] + text[m.end(2):]
        for b in re.findall(r'#(\d+)', m.group(1)):
            mb = re.search(rf"^#{b}=FACE_(?:OUTER_)?BOUND\('[^']*',#\d+,(\.[TF]\.)\);$", text, re.M)
            assert mb is not None, b
            text = text[:mb.start(1)] + flip[mb.group(1)] + text[mb.end(1):]
    return text


def cited_reversed(text) -> str:
    """Toutes les faces de toutes les coques fermées déclarées dans l'autre sens (`reversed_faces`) et citées par une
    ORIENTED_FACE(.F.) : la même pièce, écrite autrement."""
    text = text.replace('\r\n', '\n')
    top = max(int(n) for n in re.findall(r'^#(\d+)=', text, re.M)) + 1
    added, faces = [], []

    def shell(m):
        nonlocal top
        refs = []
        for r in re.findall(r'#\d+', m.group(2)):
            faces.append(r)
            added.append(f"#{top}=ORIENTED_FACE('',*,{r},.F.);")
            refs.append(f'#{top}')
            top += 1
        return m.group(1) + ','.join(refs) + m.group(3)
    text = re.sub(r"(CLOSED_SHELL\('[^']*',\()([^)]*)(\))", shell, text)
    text = reversed_faces(text, faces)
    i = text.rfind('ENDSEC;')
    return text[:i] + '\n'.join(added) + '\n' + text[i:]


def load_text(test, text, name='piece.step'):
    tmp = tempfile.mkdtemp()
    test.addCleanup(shutil.rmtree, tmp, True)
    p = pathlib.Path(tmp) / name
    p.write_text(text, encoding='latin-1')
    return model3d.load(str(p))


class Corpus(unittest.TestCase):
    """Chaque STEP du corpus lu par VectorDrive contre les mesures de SolidCraft."""

    @classmethod
    def setUpClass(cls):
        cls.models = {k: model3d.load(str(HERE / f'{k}.step')) for k in STEPS}

    def test_corps_noms_volumes_aires_boites(self):
        for k in STEPS:
            m, ref = self.models[k], REFS[k]['bodies']
            got = bodies(m)
            self.assertEqual(sorted(got), sorted(ref), k)                 # un corps par solide, nommé comme lui
            self.assertEqual(m.up_axis, 'Z', k)
            for name, T in got.items():
                r = ref[name]
                v = signed_volume(T)
                self.assertGreater(v, 0, f'{k}/{name} : normales vers l’intérieur')
                self.assertLess(abs(v - r['volume']) / r['volume'], VOL_REL, f'{k}/{name} : {v} / {r["volume"]}')
                if 'area' in r:
                    a = area(T)
                    self.assertLess(abs(a - r['area']) / r['area'], AREA_REL, f'{k}/{name} : {a} / {r["area"]}')
                P = T.reshape(-1, 3)
                d = np.abs(np.r_[P.min(axis=0), P.max(axis=0)] - np.r_[r['bbox'][0], r['bbox'][1]]).max()
                self.assertLess(d, BOX_MM, f'{k}/{name} : boîte à {d:.4f} mm')

    def test_triangles_voisins_dans_le_meme_sens(self):
        for k in STEPS:
            self.assertEqual(same_way_edges(self.models[k].triangles), 0, k)       # avant : 96, 30, 735

    def test_cylindres_reconnus(self):
        m, ref = self.models['plaque'], REFS['plaque']['bodies']['Plaque']
        cyl = [f for f in m.face_kinds if f.get('genre') == 'cylindre']
        self.assertEqual(len(cyl), ref['face_types']['cylinder'])
        self.assertEqual(sum(f.get('genre') == 'plan' for f in m.face_kinds), ref['face_types']['plane'])
        left = list(ref['cylindres'])
        for f in cyl:
            self.assertAlmostEqual(abs(float(np.asarray(f['axe'])[2])), 1.0, places=9)
            c = np.asarray(f['centre'], dtype=float)[:2]
            hit = next((r for r in left if abs(r['r'] - f['rayon']) < 1e-6
                        and np.linalg.norm(c - np.asarray(r['centre_xy'])) < 1e-6), None)
            self.assertIsNotNone(hit, f)
            left.remove(hit)
            self.assertEqual(f['creux'], hit['r'] < 4, hit)              # trous r 3,3 creux, congés r 5 non
        self.assertEqual(left, [])
        biais = [f for f in self.models['multi'].face_kinds if f.get('genre') == 'cylindre' and f['rayon'] < 4]
        self.assertEqual(len(biais), 1)
        self.assertAlmostEqual(biais[0]['rayon'], 3.0, places=9)
        np.testing.assert_allclose(np.abs(biais[0]['axe']), [3 ** -0.5] * 3, atol=1e-9)

    def test_faces_vers_l_exterieur(self):
        """Faces → calques 2D : chaque face plane vue de son côté extérieur (avant : 6 faces du boîtier retournées,
        calque en miroir) ; dépouille de la face du dessus de la plaque : 90° sur tous ses triangles."""
        for k in STEPS:
            m = self.models[k]
            for f in face2d.analyse(m, list(range(m.face_count()))):
                kind = m.face_kinds[f['face']]
                if kind.get('genre') == 'plan' and f['n'] is not None:
                    self.assertGreater(float(np.dot(f['n'], kind['normale'])), 0.999, (k, f['face']))
        m = self.models['plaque']
        top = [i for i, f in enumerate(m.face_kinds) if f.get('genre') == 'plan' and f['normale'][2] > 0.99]
        self.assertEqual(len(top), 1)
        T = np.asarray(m.triangles)[np.asarray(m.face_of) == top[0]]
        np.testing.assert_allclose(draft_angles(T), 90.0, atol=1e-6)
        flats, _info = face2d.extract(m, top)
        self.assertEqual([face2d.layer_name(fl) for fl in flats], ['Face dessus · Z 10'])


class FacesRetournees(unittest.TestCase):
    """Le cube de multi.step, une face (puis toute sa coque) citée retournée et déclarée dans l'autre sens : même
    pièce, même volume."""

    @classmethod
    def setUpClass(cls):
        cls.text = (HERE / 'multi.step').read_text(encoding='latin-1').replace('\r\n', '\n')
        cls.faces = re.search(r"#203=CLOSED_SHELL\('',\(([^)]*)\)\);", cls.text).group(1).split(',')

    @staticmethod
    def shell(faces) -> str:
        return "#203=CLOSED_SHELL('',(" + ','.join(faces) + '));'

    @staticmethod
    def added(text, line) -> str:
        assert text.count('ENDSEC;\nEND-ISO') == 1
        return text.replace('ENDSEC;\nEND-ISO', f'{line}\nENDSEC;\nEND-ISO')

    def cube(self, text) -> float:
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        p = pathlib.Path(tmp) / 'cube.step'
        p.write_text(text, encoding='latin-1')
        return signed_volume(bodies(model3d.load(str(p)))['Cube'])

    def test_oriented_face(self):
        self.assertEqual(len(self.faces), 6)
        vols = []
        for f in self.faces:
            t = reversed_faces(self.text, [f])
            self.assertNotEqual(t, self.text)
            t = t.replace(self.shell(self.faces), self.shell(['#9999' if g == f else g for g in self.faces]))
            t = self.added(t, f"#9999=ORIENTED_FACE('',*,{f},.F.);")
            vols.append(self.cube(t))
        np.testing.assert_allclose(vols, 8000.0, atol=1e-6)               # avant : 2 666,7 pour les faces à 20 mm

    def test_oriented_closed_shell(self):
        t = reversed_faces(self.text, self.faces)
        t = t.replace("#204=MANIFOLD_SOLID_BREP('Cube',#203);", "#204=MANIFOLD_SOLID_BREP('Cube',#9998);")
        t = self.added(t, "#9998=ORIENTED_CLOSED_SHELL('',*,#203,.F.);")
        self.assertAlmostEqual(self.cube(t), 8000.0, places=6)            # avant : -8 000

    def void_text(self, inverse: bool) -> str:
        """Le cube de 20 creusé d'un vide cubique de 10 au milieu (BREP_WITH_VOIDS) : la coque du cube copiée à
        l'échelle 1/2 autour de (10, 10, 10), citée retournée (ORIENTED_CLOSED_SHELL .F.) ; `inverse` : ses faces
        écrites déjà tournées vers le vide, et citées retournées quand même (comme certains logiciels l'écrivent)."""
        lines = {int(m.group(1)): m.group(0) for m in re.finditer(r'^#(\d+)=.*;$', self.text, re.M)}
        todo, seen = [203], set()
        while todo:
            n = todo.pop()
            if n in seen:
                continue
            seen.add(n)
            todo += [int(x) for x in re.findall(r'#(\d+)', lines[n].split('=', 1)[1])]
        off = 100000

        def moved(line):
            line = re.sub(r'#(\d+)', lambda m: f'#{int(m.group(1)) + off}' if int(m.group(1)) in seen
                          else m.group(0), line)
            pt = re.match(r"(#\d+=CARTESIAN_POINT\('[^']*',\()([^)]*)(\)\);)$", line)
            if pt:
                xyz = [5.0 + 0.5 * float(v) for v in pt.group(2).split(',')]
                line = pt.group(1) + ','.join(repr(v) for v in xyz) + pt.group(3)
            return line
        copy = '\n'.join(moved(lines[n]) for n in sorted(seen))
        if inverse:
            copy = reversed_faces(copy, [f'#{int(f[1:]) + off}' for f in self.faces])
        t = self.added(self.text, copy + f"\n#9997=ORIENTED_CLOSED_SHELL('',*,#{203 + off},.F.);")
        t = t.replace("#204=MANIFOLD_SOLID_BREP('Cube',#203);", "#204=BREP_WITH_VOIDS('Cube',#203,(#9997));")
        self.assertIn('BREP_WITH_VOIDS', t)
        return t

    def test_brep_with_voids(self):
        """Vide d'un BREP_WITH_VOIDS : 8 000 − 1 000 mm³, ses faces regardent le vide, qu'il soit écrit comme la norme
        le veut (faces de la coque vers l'extérieur du petit cube, coque citée retournée) ou déjà retourné."""
        self.assertAlmostEqual(self.cube(self.void_text(False)), 7000.0, places=6)    # avant : 9 000
        self.assertAlmostEqual(self.cube(self.void_text(True)), 7000.0, places=6)     # drapeau seul : 9 000

    def test_unites(self):
        """Centimètres déclarés : tout × 10, volume × 1 000."""
        t = self.text.replace('SI_UNIT(.MILLI.,.METRE.)', 'SI_UNIT(.CENTI.,.METRE.)')
        self.assertIn('.CENTI.', t)
        self.assertAlmostEqual(self.cube(t), 8_000_000.0, delta=1e-3)


#: pièces faites par SolidCraft pour ce round (session sans fenêtre), volumes et aires de son noyau : cône à pointe
#: r 10 h 20, calotte (sphère r 10 coupée à z = 4 : hauteur 6), tore 10 × 3 ; transition carré 20 → cercle r 6 sur
#: 20 mm (loft : 4 faces B-spline)
FORMES = {'formes': {'Cone': (2094.3951, 0.01), 'Calotte': (904.7787, 0.025), 'Tore': (1776.5288, 0.02)},
          'transition': {'Transition': (4854.43914, 0.005)}}
TRANSITION_AREA = 1708.04391


class Formes(unittest.TestCase):
    """Faces qui font le tour de leur axe (pointe de cône, calotte de sphère, tore) et B-splines."""

    @classmethod
    def setUpClass(cls):
        cls.text = {k: (HERE / f'{k}.step').read_text(encoding='latin-1').replace('\r\n', '\n') for k in FORMES}
        cls.models = {k: model3d.load(str(HERE / f'{k}.step')) for k in FORMES}

    def check(self, k, m, what):
        got = bodies(m)
        self.assertEqual(sorted(got), sorted(FORMES[k]), (k, what))
        for name, (ref, tol) in FORMES[k].items():
            v = signed_volume(got[name])
            self.assertLess(abs(v - ref) / ref, tol, (k, what, name, v, ref))

    def test_volumes(self):
        for k, m in self.models.items():
            self.check(k, m, 'lu')
            self.assertEqual(same_way_edges(m.triangles), 0, k)
        self.assertLess(abs(area(self.models['transition'].triangles) - TRANSITION_AREA) / TRANSITION_AREA, 1e-3)

    def test_faces_citees_retournees_conformes(self):
        """Chaque face déclarée dans l'autre sens, bornes comprises, et citée retournée : la même pièce — même nombre
        de faces maillées, mêmes triangles (avant la relecture : la face conique de la pointe n'était plus maillée)."""
        for k, m in self.models.items():
            t = cited_reversed(self.text[k])
            self.assertIn('ORIENTED_FACE', t)
            r = load_text(self, t)
            self.assertEqual((r.faces, len(r.triangles)), (m.faces, len(m.triangles)), k)
            a, b = area(r.triangles), area(m.triangles)                # bornes parcourues à l'envers : découpe en
            self.assertLess(abs(a - b) / b, 1e-4, (k, a, b))               # triangles un peu autre (mesuré 7e-6)
            self.assertLess(abs(signed_volume(r.triangles) - signed_volume(m.triangles)) / abs(signed_volume(
                m.triangles)), 1e-4, k)
            self.check(k, r, 'citée retournée')

    def test_placement_miroir(self):
        """Pièce posée par une symétrie (lien d'assemblage indirect) : toujours tournée vers l'extérieur, B-spline
        comprise (avant la relecture : flancs B-spline de la transition retournés)."""
        from unittest import mock
        from vectordrive.io.neostep import step3d
        orig = step3d.instances
        M = (np.diag([1.0, 1.0, -1.0]), np.zeros(3))

        def mirrored(mod):
            out = orig(mod)
            for i in out:
                i.T = step3d.composer(M, i.T)
            return out
        for k, m in self.models.items():
            with mock.patch.object(step3d, 'instances', mirrored):
                r = model3d.load(str(HERE / f'{k}.step'))
            self.check(k, r, 'miroir')
            P = np.asarray(r.triangles).reshape(-1, 3)
            Q = np.asarray(m.triangles).reshape(-1, 3)
            self.assertAlmostEqual(float(P[:, 2].max()), -float(Q[:, 2].min()), places=5)   # bien symétrisée

    def test_borne_exterieure_d_une_face_sans_surface(self):
        from vectordrive.io.neostep import step3d
        big = np.array([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]], dtype=float)
        hole = np.array([[4, 4, 0], [4, 6, 0], [6, 6, 0], [6, 4, 0]], dtype=float)
        np.testing.assert_array_equal(step3d._boucle_exterieure([(hole, False), (big, True)]), big)
        np.testing.assert_array_equal(step3d._boucle_exterieure([(hole, False), (big, False)]), big)
        self.assertIsNone(step3d._boucle_exterieure([(big[:2], True)]))


class AllerRetour(unittest.TestCase):
    """STEP de SolidCraft → volumes du dessin (« Convertir en volumes ») → enregistré par VectorDrive (STEP, STL,
    3D XML, 3MF, OBJ) → relu : mêmes corps, mêmes volumes, même place."""

    def setUp(self):
        from vectordrive.core import solids as SO
        if not SO.available():
            self.skipTest('volumes 3D (manifold3d) absents')
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def doc_of(self, name):
        from vectordrive.core import solids as SO
        from vectordrive.core import watertight as WT
        from vectordrive.core.document import Document, Layer
        m = model3d.load(str(HERE / f'{name}.step'))
        shapes = [SO.make_shape(WT.to_solid(T, n), 0) for n, T in bodies(m).items()]
        return Document(layers=[Layer(name='C', items=shapes)]), m

    def write(self, doc, ext) -> pathlib.Path:
        from vectordrive.io import mesh_exchange, write3d
        p = self.tmp / f'piece.{ext}'
        {'step': write3d.write_step, 'stl': write3d.write_stl, '3dxml': write3d.write_3dxml,
         '3mf': mesh_exchange.write, 'obj': mesh_exchange.write}[ext](doc, str(p))
        return p

    def test_formats(self):
        for name in ('arbre', 'multi'):
            doc, src = self.doc_of(name)
            box = np.asarray(src.bounds())
            for ext in ('step', 'stl', '3dxml', '3mf', 'obj'):
                back = model3d.load(str(self.write(doc, ext)))
                self.assertEqual(back.up_axis, 'Z', (name, ext))            # avant : l'arbre STEP redressé (X → Z)
                self.assertLess(np.abs(np.asarray(back.bounds()) - box).max(), 1e-3, (name, ext))
                got = bodies(back)
                self.assertEqual(len(got), len(REFS[name]['bodies']), (name, ext))
                vols = sorted(signed_volume(T) for T in got.values())
                refs = sorted(r['volume'] for r in REFS[name]['bodies'].values())
                for v, r in zip(vols, refs):
                    self.assertGreater(v, 0, (name, ext))                   # avant : STEP relu retourné
                    self.assertLess(abs(v - r) / r, VOL_REL, (name, ext, v, r))
                if ext in ('step', '3mf', 'obj'):                           # STL, 3D XML : pas de noms de corps
                    self.assertEqual(sorted(got), sorted(REFS[name]['bodies']), (name, ext))

    def test_vue_de_dessus_pas_redressee(self):
        from vectordrive.io.neostep import stepread
        doc, _src = self.doc_of('arbre')
        _layers, rapport = stepread.lire(str(self.write(doc, 'step')))
        self.assertFalse([n for n in rapport.notes if 'redressée' in n], rapport.notes)
        from vectordrive.io.neostep import step3d
        self.assertTrue(step3d.repere_z_declare(self.write(doc, 'step').read_text(encoding='latin-1')))
        self.assertFalse(step3d.repere_z_declare((HERE / 'arbre.step').read_text(encoding='latin-1')))
        self.assertFalse(step3d.repere_z_declare("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('x'),'2;1');\n"
                                                 "FILE_NAME('Z vers le haut','',(''),(''),'','','');\nENDSEC;\n"))


if __name__ == '__main__':
    unittest.main()
