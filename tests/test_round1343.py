"""Round rsolid (demande du 12/12 soir : « solidcraft … compatibity/similarity ») : 3MF et OBJ lus et écrits comme
SolidCraft, conceptions SolidCraft (.sc) ouvertes, touches de la vue 3D de SolidCraft."""
import hashlib
import json
import os
import pathlib
import struct
import tempfile
import unittest
import zipfile

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rsolid.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ['VECTORDRIVE_NO_SOLIDCRAFT'] = '1'           # jamais le vrai SolidCraft (installé sur le poste)

import subprocess  # noqa: E402
from unittest import mock  # noqa: E402

import numpy as np  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
ROOT = pathlib.Path(__file__).resolve().parents[1]
BEFORE = 'avant : ni 3MF, ni OBJ, ni conception SolidCraft, ni F6 / Maj + flèches / Ctrl + flèches dans la vue 3D'
CORE = 'http://schemas.microsoft.com/3dmanufacturing/core/2015/02'
PROD = 'http://schemas.microsoft.com/3dmanufacturing/production/2015/06'


def MX():
    from vectordrive.io import mesh_exchange
    return mesh_exchange


def SC():
    from vectordrive.io import solidcraft
    return solidcraft


def tmpdir() -> pathlib.Path:
    return pathlib.Path(tempfile.mkdtemp())


def cube(size=10.0, at=(0.0, 0.0, 0.0)):
    """Cube fermé (12 triangles tournés vers l'extérieur), sommets et triangles indexés."""
    s = size
    V = np.array([[0, 0, 0], [s, 0, 0], [s, s, 0], [0, s, 0], [0, 0, s], [s, 0, s], [s, s, s], [0, s, s]], float)
    V += np.array(at, float)
    F = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5],
                  [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]])
    return V, F


def package(parts: dict) -> bytes:
    """Paquet zip fabriqué : {nom : texte ou octets}."""
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for n, data in parts.items():
            z.writestr(n, data.encode('utf-8') if isinstance(data, str) else data)
    return buf.getvalue()


def obj_xml(oid, name, V, F, extra=''):
    vs = ''.join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in V.tolist())
    ts = ''.join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in F.tolist())
    return f'<object id="{oid}" type="model" name="{name}"{extra}><mesh><vertices>{vs}</vertices>' \
           f'<triangles>{ts}</triangles></mesh></object>'


def solidcraft_like_3mf() -> bytes:
    """Un 3MF tel que l'écrit SolidCraft (`model_xml_parts` : matériaux de base, objets à partir de 2) et tel que
    l'écrivent les trancheurs (composants, transformations, partie `p:path`, unité)."""
    V, F = cube(10)
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/'
            '2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    model = (f'<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xmlns="{CORE}" xmlns:p="{PROD}">'
             '<metadata name="Application">SolidCraft</metadata><resources>'
             '<basematerials id="1"><base name="Rouge" displaycolor="#FF0000"/><base name="Bleu" '
             'displaycolor="#0000FFFF"/></basematerials>'
             + obj_xml(2, 'Rouge', V, F, ' pid="1" pindex="0"')
             + obj_xml(3, 'Bleu', V, F, ' pid="1" pindex="1"')
             + '<object id="4" type="model" name="Assemblage"><components>'
               '<component objectid="2" transform="1 0 0 0 1 0 0 0 1 100 0 0"/>'
               '<component objectid="7" p:path="/3D/Objects/piece.model"/></components></object>'
               '</resources><build><item objectid="3" transform="-1 0 0 0 1 0 0 0 1 0 0 0"/>'
               '<item objectid="4"/></build></model>')
    W, G = cube(1)
    other = (f'<?xml version="1.0" encoding="UTF-8"?><model unit="inch" xmlns="{CORE}"><resources>'
             + obj_xml(7, 'Pouce', W, G) + '</resources><build/></model>')
    return package({'[Content_Types].xml': '<Types/>', '_rels/.rels': rels, '3D/3dmodel.model': model,
                    '3D/Objects/piece.model': other})


def volume(T) -> float:
    T = np.asarray(T, float)
    return float(np.einsum('ij,ij->i', T[:, 0], np.cross(T[:, 1], T[:, 2])).sum() / 6.0)


def scmesh(V, F) -> bytes:
    P = np.asarray(V, '<f8').ravel()
    I = np.asarray(F, '<u4').ravel()
    return b'SCMESH01' + struct.pack('<QQ', len(P), len(I)) + P.tobytes() + I.tobytes()


def blob_name(data: bytes, ext: str) -> str:
    return f'blobs/{hashlib.sha256(data).hexdigest()}.{ext}'


def plate_doc(w=30.0, h=20.0):
    from vectordrive.core.document import Document, Layer, Shape
    from vectordrive.core.geom import Contour, Line, Path
    pts = [(0, 0), (w, 0), (w, h), (0, h)]
    c = Contour([Line(pts[i], pts[(i + 1) % 4]) for i in range(4)], True)
    return Document(layers=[Layer(name='Calque 1', items=[Shape(path=Path([c]))])])


def design(step_text=None, *, mesh=True, preview=None, extra_features=(), content=None, inline=False):
    """Conception SolidCraft fabriquée (conteneur), comme `write_container` : STEP et maillages en blobs."""
    parts = {}
    features = [{'id': 1, 'name': 'Sketch1', 'type': 'sketch'},
                {'id': 2, 'name': 'Extrude1', 'type': 'extrude'}] + list(extra_features)
    if mesh:
        V, F = cube(10, (50, 0, 0))
        m = {'name': 'Support', 'positions': [], 'triangles': [], 'color': [0.0, 0.5, 1.0]}
        if inline:
            m.update(positions=V.ravel().tolist(), triangles=F.ravel().tolist())
        else:
            b = scmesh(V, F)
            parts[blob_name(b, 'mesh')] = b
            m['mesh_blob'] = blob_name(b, 'mesh')
        features.append({'id': 3, 'name': 'support', 'type': 'mesh_import', 'file': 'support.stl',
                         'body_names': ['Support'], 'meshes': [m]})
    if step_text is not None:
        b = step_text.encode('utf-8')
        parts[blob_name(b, 'step')] = b
        features.append({'id': 4, 'name': 'plaque', 'type': 'import', 'file': 'plaque.step', 'step': '',
                         'step_blob': blob_name(b, 'step')})
    doc = json.dumps({'format': 'solidcraft/30', 'name': 'Essai', 'units': 'mm', 'params': [],
                      'features': features}).encode('utf-8')
    box = {'format': 'solidcraft-container/1'}
    if content:
        box['content'] = content
    parts['document.json'] = doc
    parts['container.json'] = json.dumps(box)
    if preview is not None:
        data = b''.join(scmesh(V, F) for _n, V, F in preview)
        meshes, off = [], 0
        for n, V, F in preview:
            ln = len(scmesh(V, F))
            meshes.append({'name': n, 'color': [1.0, 0.0, 0.0], 'offset': off, 'length': ln})
            off += ln
        man = {'format': 'solidcraft-preview/1', 'build': '0.30.0', 'document': hashlib.sha256(doc).hexdigest(),
               'payload': hashlib.sha256(data).hexdigest(), 'meshes': meshes}
        parts['cache/preview.json'] = json.dumps(man)
        parts['cache/preview.bin'] = data
    return package(parts)


class ThreeMF(unittest.TestCase):

    def test_reads_solidcraft_and_slicer_packages(self):
        got = MX().read_3mf(solidcraft_like_3mf())
        names = [b.name for b in got.bodies]
        self.assertEqual(names, ['Bleu', 'Assemblage'], BEFORE)
        bleu, asm = got.bodies
        self.assertEqual(bleu.color, (0.0, 0.0, 1.0))                     # alpha du matériau ignoré
        self.assertGreater(volume(bleu.triangles), 999.0)                 # miroir : triangles retournés, dehors gardé
        self.assertAlmostEqual(float(bleu.triangles[:, :, 0].min()), -10.0)
        self.assertEqual(len(asm.triangles), 24)                          # composant du modèle + partie p:path
        self.assertAlmostEqual(float(asm.triangles[:, :, 0].max()), 110.0)
        self.assertAlmostEqual(float(asm.triangles[:, :, 2].max()), 25.4)    # la partie est en pouces
        self.assertAlmostEqual(volume(asm.triangles), 1000.0 + 25.4 ** 3, places=3)
        self.assertEqual(asm.color, (1.0, 0.0, 0.0))

    def test_write_then_read_back(self):
        V, F = cube(10)
        d = tmpdir()
        bodies = [('Plaque é&<', V[F], (0.2, 0.4, 0.6)), ('Bouton', (V + 20)[F], None)]
        MX().write_3mf(d / 'a.3mf', bodies)
        with zipfile.ZipFile(d / 'a.3mf') as z:
            self.assertEqual(sorted(z.namelist()), ['3D/3dmodel.model', '[Content_Types].xml', '_rels/.rels'])
            model = z.read('3D/3dmodel.model').decode('utf-8')
        self.assertIn('unit="millimeter"', model)
        self.assertIn(f'xmlns="{CORE}"', model)
        self.assertEqual(model.count('<vertex '), 16)                       # sommets partagés (8 par cube)
        got = MX().read_3mf((d / 'a.3mf').read_bytes())
        self.assertEqual([b.name for b in got.bodies], ['Plaque é&<', 'Bouton'])
        self.assertTrue(np.allclose(np.sort(got.bodies[0].triangles.reshape(-1)), np.sort(V[F].reshape(-1))))
        self.assertAlmostEqual(volume(got.bodies[1].triangles), 1000.0)
        self.assertEqual(tuple(round(c, 2) for c in got.bodies[0].color), (0.2, 0.4, 0.6))
        self.assertFalse((d / 'a.3mf.tmp').exists())

    def test_face_tags_give_the_brep_faces(self):
        V, F = cube(10)
        ft = 'https://github.com/bherbruck/solidcraft/formats/3mf-face-tags/2026/10'
        tags = [0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5]                       # six faces planes, deux triangles chacune
        vs = ''.join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in V.tolist())
        ts = ''.join(f'<triangle v1="{a}" v2="{b}" v3="{c}" ft:face="{t}"/>' for (a, b, c), t in zip(F.tolist(), tags))
        model = (f'<model unit="millimeter" xmlns="{CORE}" xmlns:ft="{ft}"><resources>'
                 f'<object id="2" type="model" name="Body1" ft:faces="7"><mesh><vertices>{vs}</vertices>'
                 f'<triangles>{ts}</triangles></mesh></object>'
                 + obj_xml(3, 'Body2', V + 20, F) + '</resources><build><item objectid="2"/><item objectid="3"/>'
                 '</build></model>')
        data = package({'3D/3dmodel.model': model})
        got = MX().read_3mf(data)
        self.assertEqual(got.bodies[0].faces.tolist(), tags, BEFORE)
        self.assertIsNone(got.bodies[1].faces)
        d = tmpdir()
        (d / 't.3mf').write_bytes(data)
        m = MX().load_model(d / 't.3mf')
        fo = m.face_ids()
        self.assertEqual(fo[:12].tolist(), tags)                          # les faces de SolidCraft, pas recalculées
        self.assertEqual(len(set(fo[12:].tolist())), 6)                   # l'autre corps : faces calculées, à la suite
        self.assertGreaterEqual(int(fo[12:].min()), 6)

    def test_hostile_packages_are_refused_cleanly(self):
        V, F = cube(1)
        rels = {'_rels/.rels': '<Relationships/>'}
        loop = (f'<model xmlns="{CORE}"><resources><object id="1"><components><component objectid="2"/></components>'
                '</object><object id="2"><components><component objectid="1"/></components></object></resources>'
                '<build><item objectid="1"/></build></model>')
        bad_index = f'<model xmlns="{CORE}"><resources>' + obj_xml(1, 'x', V, F + 50) + \
            '</resources><build><item objectid="1"/></build></model>'
        cases = [b'', b'PK\x03\x04garbage', package({'a.txt': 'x'}),
                 package({**rels, '3D/3dmodel.model': loop}), package({**rels, '3D/3dmodel.model': bad_index}),
                 package({**rels, '3D/3dmodel.model': '<!DOCTYPE x [<!ENTITY a "b">]><model/>'}),
                 package({**rels, '3D/3dmodel.model': f'<model unit="parsec" xmlns="{CORE}"/>'}),
                 package({**rels, '3D/3dmodel.model': '<model><resources><vertex x="1"/></resources></model>'})]
        for data in cases:
            with self.assertRaises(MX().MeshFileError):
                MX().read_3mf(data)

    def test_budgets_shared_by_all_parts(self):
        """Octets décompressés et sommets + triangles comptés pour tout le paquet (SolidCraft : threemf.rs, `read`) :
        un plafond dépassé refuse tout le fichier, une partie à la fois ne suffit pas à passer."""
        V, F = cube(10)
        parts = {f'3D/p{i}.model': f'<model xmlns="{CORE}"><resources>' + obj_xml(1, f'P{i}', V, F)
                 + '</resources><build/></model>' for i in range(3)}
        comps = ''.join(f'<component objectid="1" p:path="/3D/p{i}.model"/>' for i in range(3))
        root = (f'<model xmlns="{CORE}" xmlns:p="{PROD}"><resources><object id="9" name="Tout"><components>{comps}'
                '</components></object></resources><build><item objectid="9"/></build></model>')
        data = package({**parts, '3D/3dmodel.model': root})
        self.assertEqual(len(MX().read_3mf(data).bodies[0].triangles), 36)
        each = max(len(t.encode()) for t in parts.values())
        with mock.patch.object(MX(), 'MAX_MODEL_BYTES', len(root) + 2 * each + 10):     # chaque partie passe seule
            with self.assertRaises(MX().MeshFileError) as cm:
                MX().read_3mf(data)
            self.assertIn('décompressées', str(cm.exception), BEFORE)
        with mock.patch.object(MX(), 'MAX_ELEMENTS', 50):                  # 20 par partie : la 3e dépasse
            with self.assertRaises(MX().MeshFileError) as cm:
                MX().read_3mf(data)
            self.assertIn('lecture arrêtée', str(cm.exception))

    def test_bomb_is_refused_fast_with_bounded_memory(self):
        """Une partie qui se décompresse en plus que le budget : refusée sur sa taille, sans être décompressée."""
        import io
        import time
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
            with z.open('3D/3dmodel.model', 'w', force_zip64=True) as f:
                f.write(f'<model xmlns="{CORE}"><resources><object id="1"><mesh><vertices>'.encode())
                chunk = b'<vertex x="0" y="0" z="0"/>' * 40000
                for _ in range(MX().MAX_MODEL_BYTES // len(chunk) + 1):
                    f.write(chunk)
        data = buf.getvalue()
        self.assertLess(len(data), 4 << 20)
        t = time.monotonic()
        with self.assertRaises(MX().MeshFileError) as cm:
            MX().read_3mf(data)
        self.assertLess(time.monotonic() - t, 1.0, BEFORE)
        self.assertIn('décompressées', str(cm.exception))
        # sous le budget d'octets mais au-delà des sommets permis : la lecture s'arrête au plafond, arbre XML vidé
        small = package({'3D/3dmodel.model': f'<model xmlns="{CORE}"><resources><object id="1"><mesh><vertices>'
                         + '<vertex x="0" y="0" z="0"/>' * 3000 + '</vertices></mesh></object></resources></model>'})
        with mock.patch.object(MX(), 'MAX_ELEMENTS', 1000):
            with self.assertRaises(MX().MeshFileError) as cm:
                MX().read_3mf(small)
            self.assertIn('lecture arrêtée', str(cm.exception))

    def test_numbers_out_of_range_and_late_dtd(self):
        V, F = cube(1)
        ok = obj_xml(1, 'Bon', V, F)
        # sommet infini : refusé ; une transformation qui fait déborder : refusée
        inf = f'<model xmlns="{CORE}"><resources>' + ok.replace('x="1.0"', 'x="1e400"', 1) + \
            '</resources><build><item objectid="1"/></build></model>'
        with self.assertRaises(MX().MeshFileError) as cm:
            MX().read_3mf(package({'3D/3dmodel.model': inf}))
        self.assertIn('non fini', str(cm.exception), BEFORE)
        big = f'<model xmlns="{CORE}"><resources>' + ok.replace('x="1.0"', 'x="1e300"', 1) + \
            '</resources><build><item objectid="1" transform="1e11 0 0 0 1 0 0 0 1 0 0 0"/></build></model>'
        with self.assertRaises(MX().MeshFileError):
            MX().read_3mf(package({'3D/3dmodel.model': big}))
        # un indice démesuré dans une autre partie : cet élément-là laissé de côté, le reste lu
        huge = f'<model xmlns="{CORE}"><resources>' + obj_xml(1, 'Loin', V, F).replace(
            'v1="0"', 'v1="99999999999999999999999"', 1) + '</resources><build/></model>'
        root = (f'<model xmlns="{CORE}" xmlns:p="{PROD}"><resources>{ok}<object id="2"><components>'
                '<component objectid="1" p:path="/3D/huge.model"/></components></object></resources>'
                '<build><item objectid="1"/><item objectid="2"/></build></model>')
        data = package({'3D/3dmodel.model': root, '3D/huge.model': huge})
        got = MX().read_3mf(data)
        self.assertEqual([b.name for b in got.bodies], ['Bon'])
        self.assertEqual(len(got.warnings), 1)
        self.assertIn('élément 2', got.warnings[0])
        d = tmpdir()
        (d / 'h.3mf').write_bytes(data)
        from vectordrive.io import registry
        doc = registry.open_document(str(d / 'h.3mf'))
        self.assertIn('élément 2 laissé de côté', doc.report[0])          # en tête : la barre d'état le montre
        # tous les éléments cassés : le fichier entier refusé, avec la raison
        only = root.replace('<item objectid="1"/>', '')
        with self.assertRaises(MX().MeshFileError) as cm:
            MX().read_3mf(package({'3D/3dmodel.model': only, '3D/huge.model': huge}))
        self.assertIn('aucun élément lisible', str(cm.exception))
        self.assertNotIn('laissé de côté', str(cm.exception))
        # une DTD après 4 Kio de commentaire : refusée quand même
        late = '<?xml version="1.0"?>' + '<!--' + 'x' * 5000 + '-->' + '<!DOCTYPE m [<!ENTITY a "b">]><model/>'
        with self.assertRaises(MX().MeshFileError) as cm:
            MX().read_3mf(package({'3D/3dmodel.model': late}))
        self.assertIn('DTD', str(cm.exception))

    def test_face_numbers_are_renumbered(self):
        ft = 'https://github.com/bherbruck/solidcraft/formats/3mf-face-tags/2026/10'
        m = (f'<model unit="millimeter" xmlns="{CORE}" xmlns:ft="{ft}"><resources><object id="1" ft:faces="1">'
             '<mesh><vertices><vertex x="0" y="0" z="0"/><vertex x="1" y="0" z="0"/><vertex x="0" y="1" z="0"/>'
             '<vertex x="0" y="0" z="1"/></vertices><triangles><triangle v1="0" v2="2" v3="1" ft:face="2000000000"/>'
             '<triangle v1="0" v2="1" v3="3" ft:face="7"/></triangles></mesh></object></resources>'
             '<build><item objectid="1"/></build></model>')
        d = tmpdir()
        (d / 'f.3mf').write_bytes(package({'3D/3dmodel.model': m}))
        got = MX().read_file(d / 'f.3mf')
        self.assertEqual(got.bodies[0].faces.tolist(), [1, 0], BEFORE)     # 7 → 0, 2000000000 → 1
        mod = MX().load_model(d / 'f.3mf')
        self.assertEqual(mod.face_count(), 2)                              # pas deux milliards de faces


class OBJ(unittest.TestCase):

    def test_mtllib_only_next_to_the_obj(self):
        d = tmpdir()
        (d / 'sub').mkdir()
        (d / 'c.mtl').write_text('newmtl rouge\nKd 1 0 0\n', encoding='utf-8')
        (d / 'sub' / 'm.obj').write_text('mtllib ../c.mtl \\\\serveur\\partage\\c.mtl ' + str(d / 'c.mtl')
                                         + '\nusemtl rouge\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n', encoding='utf-8')
        opened = []
        real = pathlib.Path.read_bytes

        def spy(p):
            opened.append(str(p))
            return real(p)
        with mock.patch.object(pathlib.Path, 'read_bytes', spy):
            got = MX().read_file(d / 'sub' / 'm.obj')
        self.assertIsNone(got.bodies[0].color, BEFORE)                     # ni « .. », ni UNC, ni chemin absolu
        self.assertEqual([p for p in opened if p.endswith('.mtl')], [])
        (d / 'sub' / 'c.mtl').write_text('newmtl rouge\nKd 0 0 1\n', encoding='utf-8')
        got = MX().read_file(d / 'sub' / 'm.obj')                          # le même nom, dans le dossier du .obj
        self.assertEqual(got.bodies[0].color, (0.0, 0.0, 1.0))

    def test_objects_polygons_negative_indices_and_colors(self):
        d = tmpdir()
        (d / 'c.mtl').write_text('newmtl rouge\nKd 1 0 0\nnewmtl vert\nKd 0 1 0\n', encoding='utf-8')
        src = ('# cube\nmtllib c.mtl\no Cube\nv 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nv 0 0 1\nv 1 0 1\nv 1 1 1\nv 0 1 1\n'
               'usemtl rouge\nf 1 4 3 2\nf 5 6 7 8\nf 1 2 6 5\nf 2/1 3/2 7/3 6/4\nf 3//1 4//1 8//1 7//1\n'
               'usemtl vert\nf -4 -8 -5 -1\ng ignoré\no Tri\nv 5 5 5\nv 6 5 5\nv 5 6 5\nf -3 -2 -1\nf 1 2 x\n'
               'v nan 0 0\n')
        (d / 'c.obj').write_text(src, encoding='utf-8')
        got = MX().read_file(d / 'c.obj')
        self.assertEqual([b.name for b in got.bodies], ['Cube', 'Tri'], BEFORE)
        cube_, tri = got.bodies
        self.assertEqual(len(cube_.triangles), 12)
        self.assertAlmostEqual(abs(volume(cube_.triangles)), 1.0)
        self.assertEqual(len(tri.triangles), 1)
        self.assertEqual(cube_.color, (1.0, 0.0, 0.0))
        self.assertEqual(tuple(cube_.colors[-1]), (0.0, 1.0, 0.0))        # dernière face : usemtl vert
        self.assertEqual(len(got.warnings), 1)                            # « f 1 2 x » et le sommet nan comptés

    def test_write_then_read_back_and_hostile(self):
        V, F = cube(10)
        d = tmpdir()
        MX().write_obj(d / 'p.obj', [('Plaque\nA', V[F], None), ('B', (V + 5)[F], None)])
        text = (d / 'p.obj').read_text(encoding='utf-8')
        self.assertIn('o Plaque A\n', text)
        got = MX().read_file(d / 'p.obj')
        self.assertEqual([b.name for b in got.bodies], ['Plaque A', 'B'])
        self.assertAlmostEqual(volume(got.bodies[1].triangles), 1000.0)
        for src in ('', 'f 1 2 3', 'v 1 2\nf 1 1 1', 'o\ng\nf', '\x00\xff v 1 1 1', 'v 0 0 0\nv 1 0 0\nv 0 1 0\n'
                    'f 1 2 99999999999999999999'):
            with self.assertRaises(MX().MeshFileError):
                MX().read_obj(src.encode('utf-8', 'surrogatepass'), 'x')


class Registry(unittest.TestCase):

    def test_open_3mf_and_obj_as_parts_in_3d(self):
        from vectordrive.io import model3d, registry
        d = tmpdir()
        V, F = cube(10)
        MX().write_3mf(d / 'p.3mf', [('Corps A', V[F], (1.0, 0.0, 0.0)), ('Corps B', (V + [30, 0, 0])[F], None)])
        for name in ('p.3mf', 'p.obj'):
            if name.endswith('.obj'):
                MX().write_obj(d / name, [('Corps A', V[F], None), ('Corps B', (V + [30, 0, 0])[F], None)])
            self.assertIsNotNone(registry.by_extension(d / name), BEFORE)
            doc = registry.open_document(str(d / name))
            self.assertTrue(any(L.name == 'Silhouette' for L in doc.layers))
            self.assertEqual(model3d.source_of(doc), str(d / name))          # la vue 3D a la pièce entière
            m = model3d.load(str(d / name))
            self.assertEqual(len(m.triangles), 24)
            self.assertEqual(m.body_count(), 2)
            self.assertEqual([m.body_name(0), m.body_name(1)], ['Corps A', 'Corps B'])
        self.assertTrue(np.allclose(model3d.load(str(d / 'p.3mf')).colors[0], (1.0, 0.0, 0.0)))

    def test_save_as_3mf_and_obj(self):
        from vectordrive.io import registry
        from vectordrive.ui import export_dialog
        d = tmpdir()
        for name in ('plaque.3mf', 'plaque.obj'):
            self.assertIsNotNone(registry.writer_for(d / name), BEFORE)
            doc = plate_doc()
            registry.save_document(doc, str(d / name))
            got = MX().read_file(d / name)
            self.assertEqual([b.name for b in got.bodies], ['Dessin'])
            T = got.bodies[0].triangles
            self.assertAlmostEqual(volume(T), 30 * 20 * 3.0, places=3)        # volume signé > 0 : normales dehors
            self.assertEqual((float(T[:, :, 2].min()), float(T[:, :, 2].max())), (-3.0, 0.0))   # comme le STL
            ok, msg = export_dialog.verify_export(str(d / name))
            self.assertTrue(ok, msg)
        from vectordrive.core.document import Document, Layer
        for name in ('vide.3mf', 'vide.obj'):                              # rien en volume : pas de fichier invalide
            with self.assertRaises(ValueError) as cm:
                registry.save_document(Document(layers=[Layer(name='C', items=[])]), str(d / name))
            self.assertIn('volume', str(cm.exception))                    # le mot de write3d.bodies
            self.assertFalse((d / name).exists())
        with self.assertRaises(MX().MeshFileError) as cm:                  # un corps sans triangle
            MX().write_3mf(d / 'v.3mf', [('', np.zeros((0, 3, 3)), None)])
        self.assertIn('aucun volume', str(cm.exception))
        self.assertFalse((d / 'v.3mf').exists())
        MX().write_3mf(d / 'n.3mf', [('', cube(1)[0][cube(1)[1]], None)])
        self.assertEqual(MX().read_file(d / 'n.3mf').bodies[0].name, 'Corps 1')
        labels = registry.filter_string(write=True)
        self.assertIn('3MF, OBJ (le dessin en volume) (*.3mf *.obj)', labels)

    def test_browser_lists_the_new_parts(self):
        from vectordrive.ui import file_browser as FB
        table = dict(FB.filters())
        for e in ('.3mf', '.obj', '.sc', '.solidcraft'):
            self.assertIn(e, table['Pièces 3D (STEP, IGES, STL, 3D XML, CATIA)'], BEFORE)
            self.assertIn(e, FB.BROWSER_EXT)


class SolidCraftDesign(unittest.TestCase):

    def step_text(self):
        from vectordrive.io import write3d
        return write3d.step_text(plate_doc(), 'plaque')

    def test_container_imports_shown_parametric_features_counted(self):
        from vectordrive.io import model3d, registry
        d = tmpdir()
        (d / 'essai.sc').write_bytes(design(self.step_text()))
        got = SC().read_path(d / 'essai.sc')
        self.assertTrue(got.container)
        self.assertEqual(got.shown(), 'imports')
        self.assertEqual([n for n, _t, _c in got.meshes], ['Support'])
        self.assertEqual(len(got.steps), 1)
        self.assertEqual([k for _n, k in got.skipped], ['sketch', 'extrude'])
        doc = registry.open_document(str(d / 'essai.sc'))
        self.assertEqual(doc.source_format, 'solidcraft')
        self.assertTrue(any('non reconstruite' in r for r in doc.report))
        self.assertEqual(model3d.source_of(doc), str(d / 'essai.sc'))
        m = model3d.load(str(d / 'essai.sc'))
        x0, y0, z0, x1, y1, z1 = m.bounds()
        self.assertAlmostEqual(x0, 0.0, places=3)                          # la plaque du STEP…
        self.assertAlmostEqual(x1, 60.0, places=3)                         # … et le support maillé, à sa place
        self.assertEqual(m.body_count(), 2)
        self.assertIn('Support', [m.body_name(k) for k in range(2)])
        self.assertTrue(np.allclose(m.colors[m.body_ids() == [m.body_name(k) for k in range(2)].index('Support')][0],
                                    (0.0, 0.5, 1.0)))

    def test_saved_preview_wins_and_stale_one_is_ignored(self):
        V, F = cube(5, (0, 0, 100))
        data = design(None, preview=[('Corps1', V, F)])
        got = SC().read_design(data)
        self.assertEqual(got.shown(), 'apercu', BEFORE)
        self.assertEqual(len(got.preview[0][1]), 12)
        d = tmpdir()
        (d / 'apercu.solidcraft').write_bytes(data)
        m = SC().load_model(d / 'apercu.solidcraft')
        self.assertEqual(len(m.triangles), 12)                             # l'aperçu, pas les imports
        self.assertAlmostEqual(m.bounds()[5], 105.0)
        with zipfile.ZipFile(__import__('io').BytesIO(data)) as z:
            parts = {n: z.read(n) for n in z.namelist()}
        parts['document.json'] = parts['document.json'].replace(b'Essai', b'Autre')
        stale = SC().read_design(package(parts))
        self.assertEqual(stale.shown(), 'imports')

    def test_json_design_and_refusals(self):
        V, F = cube(2)
        plain = json.dumps({'format': 'solvecraft/5', 'name': 'Ancien', 'features': [
            {'id': 1, 'name': 'm', 'type': 'mesh_import', 'file': 'a.stl',
             'meshes': [{'name': 'Bloc', 'positions': V.ravel().tolist(), 'triangles': F.ravel().tolist()}]},
            {'id': 2, 'name': 'Coupé', 'type': 'extrude', 'suppressed': True}]}).encode('utf-8')
        got = SC().read_design(plain)
        self.assertEqual([n for n, _t, _c in got.meshes], ['Bloc'], BEFORE)
        self.assertEqual(got.skipped, [])
        refused = [design(None, content='drawing'), b'{"format": "solidcraft-drawing/2", "features": []}',
                   b'{"format": "autre/1", "features": []}', b'{"name": "x"}', b'not json']
        for data in refused:
            with self.assertRaises(SC().DesignError):
                SC().read_design(data)
        good = design(None)
        with zipfile.ZipFile(__import__('io').BytesIO(good)) as z:
            parts = {n: z.read(n) for n in z.namelist()}
        blob = next(n for n in parts if n.startswith('blobs/'))
        broken = dict(parts)
        broken[blob] = parts[blob][:-4] + b'\x00\x00\x00\x00'
        evil = dict(parts)
        evil['../evil.txt'] = b'x'
        for data in (package(broken), package(evil)):
            with self.assertRaises(SC().DesignError):
                SC().read_design(data)
        with self.assertRaises(SC().DesignError):
            SC().decode_mesh(b'SCMESH01' + struct.pack('<QQ', 3, 3) + np.zeros(3).tobytes() + struct.pack('<3I', 0, 0, 9))
        d = tmpdir()
        (d / 'vide.sc').write_bytes(design(None, mesh=False))
        with self.assertRaises(SC().DesignError) as cm:
            SC().load_model(d / 'vide.sc')
        self.assertIn('STEP', str(cm.exception))


class Settings:
    def __init__(self, **kv):
        self.kv = kv

    def value(self, k, default=None):
        return self.kv.get(k, default)


class SolidCraftInstalled(unittest.TestCase):
    """SolidCraft sur le poste : la pièce entière demandée à solidcraft-cli (un faux programme ici)."""

    def setUp(self):
        # magasin de session et caches à neuf pour chaque essai (le module peut être chargé deux fois dans le même
        # processus : rien ne doit rester du passage d'avant)
        self.saved = (dict(SC()._cache), list(SC()._cache_dir))
        SC()._cache.clear()
        SC()._cache_dir[:] = [tempfile.mkdtemp(prefix='rsolid_sc_')]
        self.calls = []
        self.killed = []

    def tearDown(self):
        import shutil
        shutil.rmtree(SC()._cache_dir[0], ignore_errors=True)
        SC()._cache.clear()
        SC()._cache.update(self.saved[0])
        SC()._cache_dir[:] = self.saved[1]

    def fake_cli(self, write='step', code=0, err=b'', hang=False, on_wait=None):
        """Faux solidcraft-cli (Popen) : écrit le STEP entier, un bout (`write='part'`) ou rien ; `hang` : ne finit
        jamais (jusqu'à kill) ; `on_wait` : appelé à chaque attente de 0,25 s."""
        from vectordrive.io import write3d
        text = write3d.step_text(plate_doc(40, 25), 'piece')
        test = self

        class Proc:
            def __init__(self, cmd, **kw):
                test.calls.append(list(cmd))
                test.assertIs(kw.get('stdin'), subprocess.DEVNULL)
                test.assertNotIn('shell', kw)
                self.cmd, self.returncode, self.dead = cmd, None, False
                out = pathlib.Path(cmd[cmd.index('--out') + 1])
                test.assertFalse(out.exists())                            # effacé avant
                if write == 'step':
                    out.write_text(text, encoding='utf-8')
                elif write == 'part':
                    out.write_text(text[:200], encoding='utf-8')          # STEP entamé

            def communicate(self, timeout=None):
                if self.dead:
                    return b'', b''
                if hang:
                    if on_wait:
                        on_wait()
                    raise subprocess.TimeoutExpired(self.cmd, timeout)
                self.returncode = code
                return b'', err

            def kill(self):
                test.killed.append(True)
                self.dead, self.returncode = True, -9
        return Proc

    def test_find_and_command(self):
        d = tmpdir()
        exe = d / 'solidcraft-cli.exe'
        exe.write_bytes(b'')
        s = Settings(**{'import/solidcraft': f'"{exe}"'})
        self.assertEqual(SC().find(s), '', BEFORE)                        # les essais l'interdisent
        with mock.patch.dict(os.environ, {'VECTORDRIVE_NO_SOLIDCRAFT': ''}):
            self.assertEqual(SC().find(s), str(exe))
            bat = d / 'solidcraft-cli.bat'
            bat.write_bytes(b'')
            with mock.patch.object(SC().shutil, 'which', return_value=None), \
                    mock.patch.object(SC(), '_usual_places', return_value=[]):
                self.assertEqual(SC().find(Settings(**{'import/solidcraft': str(bat)})), '')   # un .exe seulement
        init = (ROOT / 'tests' / '__init__.py').read_text(encoding='utf-8')
        self.assertIn("os.environ['VECTORDRIVE_NO_SOLIDCRAFT'] = '1'", init)  # posée pour tous les essais
        self.assertEqual(SC().command('cli', 'a.sc', 'b.step'), ['cli', 'run', '--in', 'a.sc', '--out', 'b.step',
                                                                  '--quiet'])
        from vectordrive.ui import options
        self.assertEqual(options.BY_KEY['import/solidcraft'].kind, 'file')          # F10 › Fichiers
        self.assertEqual(SC().SETTING, 'import/solidcraft')

    def test_whole_part_from_solidcraft_then_cached(self):
        from vectordrive.io import model3d, registry
        d = tmpdir()
        p = d / 'boitier.sc'
        p.write_bytes(design(None, mesh=False))                          # rien que des fonctions paramétriques
        with mock.patch.object(SC(), 'find', return_value='C:/faux/solidcraft-cli.exe'), \
                mock.patch.object(SC(), 'POPEN', self.fake_cli()):
            doc = registry.open_document(str(p))
            m = model3d.load(str(p))
            m2 = model3d.load(str(p))
            self.assertEqual(len(self.calls), 1, BEFORE)                  # converti une fois pour la session
            self.assertEqual(self.calls[0][1:4], ['run', '--in', str(p.resolve())])
            self.assertIn('reconstruite', doc.report[0])
            self.assertEqual(doc.source_format, 'solidcraft')
            self.assertTrue(any(it for L in doc.layers for it in L.items))   # vue de dessus du STEP
            x0, y0, _z0, x1, y1, _z1 = m.bounds()
            self.assertAlmostEqual(x1 - x0, 40.0, places=3)
            self.assertAlmostEqual(y1 - y0, 25.0, places=3)
            self.assertTrue(m.face_kinds)                                 # un vrai STEP : faces décrites
            self.assertEqual(len(m2.triangles), len(m.triangles))
            p.write_bytes(design(None, mesh=False) + b'')                  # même contenu, réécrit : date changée
            os.utime(p, ns=(p.stat().st_atime_ns, p.stat().st_mtime_ns + 5_000_000_000))
            model3d.load(str(p))
            self.assertEqual(len(self.calls), 2)

    def test_failed_rebuild_falls_back_and_is_not_rerun(self):
        from vectordrive.io import registry
        d = tmpdir()
        p = d / 'casse.sc'
        p.write_bytes(design(None))                                       # un support maillé importé
        with mock.patch.object(SC(), 'find', return_value='C:/faux/solidcraft-cli.exe'), \
                mock.patch.object(SC(), 'POPEN', self.fake_cli(write='part', code=3,
                                                               err=b'Extrude1: profile is open')):
            doc = registry.open_document(str(p))
            self.assertTrue(any('code 3' in r and 'Extrude1' in r for r in doc.report), doc.report)
            m = SC().load_model(p)
            self.assertEqual([m.body_name(0)], ['Support'])               # ce que la conception garde, pas le STEP entamé
            self.assertEqual(len(self.calls), 1, BEFORE)                  # l'échec n'est pas relancé
            self.assertFalse(any(SC()._store().glob('*.step')))            # le STEP entamé effacé

    def test_timeout_is_kept_and_cancel_stops_the_program(self):
        from vectordrive.core import progress
        d = tmpdir()
        p = d / 'lent.sc'
        p.write_bytes(design(None))
        with mock.patch.object(SC(), 'find', return_value='C:/faux/solidcraft-cli.exe'), \
                mock.patch.object(SC(), 'POPEN', self.fake_cli(write='part', hang=True)):
            with self.assertRaises(SC().DesignError) as cm:
                SC().convert(p, timeout=0.0)
            self.assertIn('ne répond pas', str(cm.exception), BEFORE)
            self.assertEqual(len(self.killed), 1)                         # arrêté
            with self.assertRaises(SC().DesignError):
                SC().convert(p, timeout=0.0)
            self.assertEqual(len(self.calls), 1)                          # délai gardé : pas relancé
            m = SC().load_model(p)                                        # ce que la conception garde
            self.assertEqual(m.body_name(0), 'Support')
        SC()._cache.clear()
        task = progress.Task('essai')
        token = progress.attach(task)
        try:
            with mock.patch.object(SC(), 'find', return_value='C:/faux/solidcraft-cli.exe'), \
                    mock.patch.object(SC(), 'POPEN', self.fake_cli(write='part', hang=True, on_wait=task.cancel)):
                with self.assertRaises(progress.Cancelled):
                    SC().convert(p)
        finally:
            progress.detach(token)
        self.assertEqual(len(self.killed), 2)                             # Annuler arrête SolidCraft
        self.assertEqual(SC()._cache, {})                                 # une annulation n'est pas gardée
        self.assertFalse(any(SC()._store().glob('*.step')))

    def test_not_indexed_nor_thumbnailed(self):
        from vectordrive.core import shape_index
        from vectordrive.ui import symbols
        self.assertTrue(symbols.external_reader('a.sc'), BEFORE)
        self.assertFalse(shape_index.readable('.sc'))
        self.assertTrue(shape_index.readable('.dxf'))
        d = tmpdir()
        V, F = cube(10)
        MX().write_3mf(d / 'petit.3mf', [('A', V[F], None)])
        self.assertFalse(symbols.too_big_mesh(d / 'petit.3mf'))           # petit : vignette
        self.assertFalse(symbols.external_reader(d / 'petit.3mf'))
        self.assertNotIn('trop gros', symbols.describe_file(d / 'petit.3mf'))
        with mock.patch.object(MX(), 'THUMB_BYTES', 100):                 # gros fichier : ni vignette ni fiche
            self.assertTrue(symbols.too_big_mesh(d / 'petit.3mf'))
            self.assertIsNone(symbols.preview_image(d / 'petit.3mf', 64))
            text = symbols.describe_file(d / 'petit.3mf')
            self.assertIn('trop gros pour un aperçu', text)
            self.assertNotIn('autre logiciel', text)
        # petit zip, gros contenu annoncé : pas de vignette non plus (sans rien décompresser)
        import io
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('3D/3dmodel.model', b' ' * (MX().THUMB_UNPACKED + 1))
        (d / 'zip.3mf').write_bytes(buf.getvalue())
        self.assertLess((d / 'zip.3mf').stat().st_size, MX().THUMB_BYTES)
        self.assertTrue(symbols.too_big_mesh(d / 'zip.3mf'))
        self.assertFalse(symbols.too_big_mesh(d / 'rien.obj'))            # absent : la lecture le dira


class Keys(unittest.TestCase):

    def test_pure_key_actions(self):
        from vectordrive.core import keys3d as K
        self.assertEqual(K.key_action('F6'), ('fit',), BEFORE)
        self.assertEqual(K.key_action('left'), ('rotate', 15.0, -0.0))
        self.assertEqual(K.key_action('up'), ('rotate', -0.0, 15.0))
        self.assertEqual(K.key_action('right', shift=True), ('rotate', -90.0, -0.0))
        self.assertEqual(K.key_action('left', ctrl=True, height=300), ('pan', -30.0, 0.0))
        self.assertIsNone(K.key_action('left', alt=True))
        self.assertIsNone(K.key_action('left', ctrl=True, shift=True))
        self.assertIsNone(K.key_action('x'))

    def test_view_keys(self):
        from vectordrive.ui import view3d as V
        v = V.View3D()
        v.resize(400, 300)
        key = lambda k, m=Qt.KeyboardModifier.NoModifier: v.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, k, m))  # noqa: E731
        v.set_view('iso')
        y0, p0 = v.yaw, v.pitch
        key(Qt.Key.Key_Up)
        self.assertAlmostEqual(v.pitch, p0 + 15.0, msg=BEFORE)              # 15° comme en largeur (avant : 10°)
        key(Qt.Key.Key_Left)
        self.assertAlmostEqual(v.yaw, (y0 + 15.0) % 360)
        key(Qt.Key.Key_Left, Qt.KeyboardModifier.ShiftModifier)
        self.assertAlmostEqual(v.yaw, (y0 + 105.0) % 360)
        pan0 = (v.pan.x(), v.pan.y(), v.pan.z())
        key(Qt.Key.Key_Right, Qt.KeyboardModifier.ControlModifier)
        self.assertNotEqual(pan0, (v.pan.x(), v.pan.y(), v.pan.z()))
        self.assertAlmostEqual(v.yaw, (y0 + 105.0) % 360)                  # Ctrl déplace, ne tourne pas
        v.zoom = 3.0
        key(Qt.Key.Key_F6)
        self.assertEqual((v.zoom, v.pan.x(), v.pan.y(), v.pan.z()), (1.0, 0.0, 0.0, 0.0))
        # Alt et Ctrl + Maj : la rotation d'avant (aucun geste retiré)
        v.set_view('iso')
        y0, p0 = v.yaw, v.pitch
        key(Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
        self.assertAlmostEqual(v.pitch, p0 + 10.0)
        key(Qt.Key.Key_Left, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        self.assertAlmostEqual(v.yaw, (y0 + 15.0) % 360)
        key(Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        self.assertAlmostEqual(v.pitch, p0)
        v.deleteLater()

    def test_fixed_keys_list_the_view_keys(self):
        from vectordrive.ui import shortcuts
        rows = [(w, k) for w, k, _e in shortcuts.FIXED_KEYS if w == 'Vue 3D']
        self.assertIn(('Vue 3D', 'Maj + flèches'), rows, BEFORE)
        self.assertIn(('Vue 3D', 'F6, F, Début'), rows)
        self.assertEqual(shortcuts.fixed_keys_in('F6'), 'F6, F, Début')     # une commande sur F6 : signalée


class Notices(unittest.TestCase):

    def test_ported_code_is_cited(self):
        text = (ROOT / 'THIRD_PARTY_NOTICES.md').read_text(encoding='utf-8')
        for rel, src in (('vectordrive/io/mesh_exchange.py', 'crates/io/src/threemf.rs'),
                         ('vectordrive/io/solidcraft.py', 'crates/io/src/design.rs'),
                         ('vectordrive/core/keys3d.py', 'crates/ui-egui/src/navigation.rs')):
            self.assertIn(rel, text, BEFORE)
            head = (ROOT / rel).read_text(encoding='utf-8')[:3000]
            self.assertIn(src, head)
            self.assertIn('solidcraft-LICENSE-MIT.txt', head)
        self.assertTrue((ROOT / 'licences' / 'solidcraft-LICENSE-MIT.txt').is_file())


if __name__ == '__main__':
    unittest.main()
