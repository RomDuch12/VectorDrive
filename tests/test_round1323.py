"""Round rio3 (campagne du 10/12 : « invest debug improve until 17pm », suite de la nuit du 09/12) — imports, exports,
enregistrement et récupération, avec des fichiers fabriqués ici :
- un enregistrement qui échoue en route (objet refusé par l'écrivain, disque plein) laisse le fichier d'avant intact,
  et l'erreur d'écriture est dite en clair ;
- un .vdz d'une version d'avant (champs absents) s'ouvre ; d'une version d'après (champs, objets, segments inconnus),
  il s'ouvre, prévient et ne se réécrit pas à sa place s'il manque des objets ;
- fichiers abîmés ou piégés : taille décompressée bornée, blocs DXF et `<use>` SVG imbriqués bornés, coordonnées
  invalides retirées, erreurs de bibliothèque dites comme un fichier abîmé ;
- récupération : un fichier de récupération illisible n'est pas supprimé."""
import json
import os
import stat
import tempfile
import types
import unittest
import zipfile
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rio3.ini'))

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Layer, Shape  # noqa: E402
from vectordrive.core.geom import Path  # noqa: E402
from vectordrive.io import native, registry  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : le fichier d’avant était détruit par un enregistrement qui échouait en route'
SVG = ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="100mm" '
       'height="100mm" viewBox="0 0 100 100">')
ITEM = {'id': 'a', 'kind': 'shape', 'path': [{'closed': False, 'segs': [['L', 0, 0, 1, 1]]}]}


def drawing(n=3):
    doc = Document(layers=[Layer(name='Plan 1')])
    for i in range(n):
        doc.layers[0].items.append(Shape(path=Path([geom.rect(i, 0, 10, 5)])))
    return doc


def leaves(path) -> int:
    return sum(1 for _ in registry.open_document(str(path)).iter_leaves())


def vdz(path, d, name='document.json'):
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, d if isinstance(d, (str, bytes)) else json.dumps(d))
    return str(path)


def dxf_text(entities, blocks=''):
    return blocks + '0\nSECTION\n2\nENTITIES\n' + entities + '0\nENDSEC\n0\nEOF\n'


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def p(self, name):
        return os.path.join(self.dir, name)

    def write(self, name, data):
        with open(self.p(name), 'wb') as f:
            f.write(data if isinstance(data, bytes) else data.encode('utf-8'))
        return self.p(name)


class SafeSave(Base):
    def test_previous_file_kept_when_the_writer_refuses_an_object(self):
        for ext in ('.vdz',):
            path = self.p('dessin' + ext)
            registry.save_document(drawing(3), path)
            bad = drawing(5)

            class Seg:                                           # un segment d'un type que l'écrivain ne connaît pas
                start = end = (0, 0)
            bad.layers[0].items[3].path.contours[0].segments.append(Seg())
            with self.assertRaises(Exception):
                registry.save_document(bad, path)
            self.assertEqual(leaves(path), 3, BEFORE)
            self.assertEqual(os.listdir(self.dir), ['dessin' + ext])     # rien de provisoire laissé

    def test_previous_file_kept_when_the_disk_is_full(self):
        from vectordrive.io import dxf, pdf, postscript, smb, svg
        for ext, mod, fn in (('.vdz', native, 'write'), ('.svg', svg, 'write'), ('.dxf', dxf, 'write'),
                             ('.pdf', pdf, 'write'), ('.eps', postscript, 'write'), ('.smb', smb, 'write_document')):
            with self.subTest(ext=ext):
                path = self.p('plein' + ext)
                registry.save_document(drawing(3), path)

                def full(doc, where, *a, **k):
                    with open(where, 'wb') as f:                 # l'écrivain ouvre son fichier, écrit un peu…
                        f.write(b'PK\x03\x04 debut')
                    raise OSError(28, 'No space left on device')
                with mock.patch.object(mod, fn, full):
                    with self.assertRaises(OSError) as cm:
                        registry.save_document(drawing(5), path)
                self.assertEqual(leaves(path), 3, BEFORE)
                self.assertIn('disque plein', str(cm.exception))
                self.assertTrue(str(cm.exception).endswith('disque plein'), str(cm.exception))   # sans « -> None »
                self.assertEqual(cm.exception.errno, 28)         # la même erreur, dite en clair
                self.assertFalse([f for f in os.listdir(self.dir) if f.startswith('.~')])
                registry.save_document(drawing(2), path)         # puis un enregistrement qui réussit, par-dessus
                self.assertGreaterEqual(leaves(path), 1)
                self.assertFalse([f for f in os.listdir(self.dir) if f.startswith('.~')])
        with open(self.p('plein.eps'), 'rb') as f:               # écrit à côté sous son vrai nom : le titre aussi
            self.assertIn(b'%%Title: (plein)', f.read())
        path = self.p('plein.vdz')                               # fichier tenu ouvert ailleurs, qu'on ne peut pas
        with mock.patch('os.replace', side_effect=PermissionError(13, 'Permission denied')):     # remplacer : écrit
            registry.save_document(drawing(4), path)             # dedans, comme avant
        self.assertEqual(leaves(path), 4)
        self.assertFalse([f for f in os.listdir(self.dir) if f.startswith('.~')])
        real, calls = os.replace, []

        def once(a, b):                                          # tenu un instant (antivirus) : réessayé, puis remplacé
            calls.append(a)
            if len(calls) == 1:
                raise PermissionError(13, 'Permission denied')
            return real(a, b)
        with mock.patch('os.replace', once), mock.patch('shutil.copyfile') as copy, mock.patch('time.sleep'):
            registry.save_document(drawing(6), path)
        self.assertEqual((leaves(path), len(calls), copy.called), (6, 2, False))

    def test_fallback_copy_that_stops_midway_keeps_the_complete_file(self):
        path = self.p('repli.vdz')
        registry.save_document(drawing(3), path)

        def cut(src, dst, *a, **k):                              # la copie de repli s'arrête en route : cible entamée
            with open(dst, 'wb') as f:
                f.write(b'PK\x03\x04 debut')
            raise OSError(28, 'No space left on device')
        with mock.patch('os.replace', side_effect=PermissionError(13, 'Permission denied')), \
                mock.patch('shutil.copyfile', cut), mock.patch('time.sleep'):
            with self.assertRaises(OSError) as cm:
                registry.save_document(drawing(5), path)
        kept = [f for f in os.listdir(self.dir) if f.startswith('.~vd')]
        self.assertEqual(len(kept), 1)                           # la seule copie complète n'est pas supprimée…
        whole = os.path.join(self.dir, kept[0], 'repli.vdz')
        self.assertEqual(leaves(whole), 5)
        self.assertIn(whole, str(cm.exception))                  # …et l'erreur dit où elle est
        self.assertIn('enregistrement interrompu', str(cm.exception))

    def test_an_error_about_another_file_keeps_its_name(self):
        path = self.p('autre.vdz')

        def writer(doc, where, *a, **k):                         # l'écrivain ne trouve pas un fichier qu'il lit
            raise FileNotFoundError(2, 'No such file or directory', 'police.ttf')
        with mock.patch.object(native, 'write', writer):
            with self.assertRaises(FileNotFoundError) as cm:
                registry.save_document(drawing(1), path)
        self.assertIn('police.ttf', str(cm.exception))
        self.assertNotIn('autre.vdz', str(cm.exception))
        self.assertNotIn('dossier introuvable', str(cm.exception))
        with self.assertRaises(FileNotFoundError) as cm:         # (essai gardé d'avant : le dossier demandé absent)
            registry.save_document(drawing(1), self.p(os.path.join('absent', 'x.vdz')))
        self.assertIn('dossier introuvable', str(cm.exception))

    def test_write_errors_are_said_clearly(self):
        path = self.p('seul.vdz')
        registry.save_document(drawing(3), path)
        os.chmod(path, stat.S_IREAD)
        self.addCleanup(os.chmod, path, stat.S_IWRITE | stat.S_IREAD)
        with self.assertRaises(PermissionError) as cm:           # la classe de l'erreur est gardée
            registry.save_document(drawing(5), path)
        self.assertIn('écriture refusée', str(cm.exception))
        self.assertIn('seul.vdz', str(cm.exception))
        self.assertNotIn('.~vd', str(cm.exception))              # le fichier demandé, pas le provisoire
        self.assertNotIn('None', str(cm.exception))
        self.assertEqual(leaves(path), 3)
        with self.assertRaises(FileNotFoundError) as cm:
            registry.save_document(drawing(1), self.p(os.path.join('absent', 'x.svg')))
        self.assertIn('dossier introuvable', str(cm.exception))
        with self.assertRaises(OSError) as cm:
            registry.save_document(drawing(1), self.p('n' * 300 + '.dxf'))
        self.assertIn('nom de fichier refusé', str(cm.exception))
        self.assertFalse([f for f in os.listdir(self.dir) if f.startswith('.~')])

    def test_extra_values_json_cannot_hold_are_converted_not_dropped(self):
        import numpy as np
        doc = drawing(1)
        doc.extra = {'liste': [1, np.int32(2), {3, 4}], 'reel': np.float32(1.5), ('x', 1): 'clé', 'octets': b'x',
                     'tableau': np.arange(3), 'garde': {'a': (1, 2)}}
        doc.layers[0].items[0].extra = {'pts': [np.float64(1.0), np.int64(7)], 'objet': object()}
        path = self.p('extra.vdz')
        registry.save_document(doc, path)                        # (avant : TypeError, clé en tuple)
        back = registry.open_document(path)
        self.assertEqual(back.extra['liste'], [1, 2, [3, 4]])    # (avant : la liste entière perdue, null)
        self.assertEqual(back.extra['reel'], 1.5)
        self.assertEqual(back.extra['tableau'], [0, 1, 2])
        self.assertEqual(back.extra["('x', 1)"], 'clé')
        self.assertEqual(back.extra['garde'], {'a': [1, 2]})
        self.assertNotIn('octets', back.extra)
        self.assertEqual(back.layers[0].items[0].extra, {'pts': [1.0, 7], 'objet': None})


class Versions(Base):
    def test_older_file_with_missing_fields_opens(self):
        d = {'format': 'VectorDrive', 'tools': [{'index': 0}, {'color': '#ff0000'}], 'extra': None, 'layers': [
            {'items': [{'kind': 'shape', 'path': [{'segs': [['L', 0, 0, 1, 1]]}]}, {'kind': 'shape', 'extra': None},
                       {'kind': 'group', 'children': None}, {'kind': 'text'}]},
            {'name': 'vide', 'items': None}]}
        doc = registry.open_document(vdz(self.p('avant.vdz'), d))
        self.assertEqual(len(doc.layers), 2)
        self.assertEqual(len(doc.layers[0].items), 4)
        self.assertTrue(all(it.id for it in doc.layers[0].items))
        self.assertEqual([t.index for t in doc.tools], [0, 1])
        self.assertEqual(doc.extra, {})
        self.assertEqual(doc.report, [])                         # rien d'inconnu : aucune remarque
        registry.save_document(doc, self.p('avant.vdz'))         # et se réenregistre à sa place
        self.assertEqual(len(registry.open_document(self.p('avant.vdz')).layers[0].items), 4)
        self.assertEqual(native.from_dict({'format': 'VectorDrive', 'layers': None}).layers, [])
        for item in ({'id': 'b', 'kind': 'cote3d'}, dict(ITEM, path=[{'segs': [['S', 0, 0, 1, 1]]}])):
            with self.assertRaises(ValueError):                  # un objet ou un segment d'un genre inconnu (version
                registry.open_document(vdz(self.p('apres.vdz'), {    # plus récente) : refusé, comme avant
                    'format': 'VectorDrive', 'layers': [{'items': [ITEM, item]}]}))


class Damaged(Base):
    def test_decompressed_size_is_bounded(self):
        from vectordrive.io import mesh3d
        path = vdz(self.p('piege.vdz'), b' ' * 5000 + json.dumps({'format': 'VectorDrive'}).encode())
        with mock.patch.object(native, 'MEMBER_MAX', 1000):
            with self.assertRaises(ValueError) as cm:
                registry.open_document(path)
        self.assertIn('une fois décompressé', str(cm.exception))
        self.assertEqual(registry.open_document(path).layers, [])            # sous la limite : lu
        path = vdz(self.p('piege.3dxml'), b' ' * 5000, 'Manifest.xml')
        with mock.patch.object(mesh3d, 'MEMBER_MAX', 1000):
            with self.assertRaises(ValueError) as cm:
                registry.open_document(path)
        self.assertIn('une fois décompressé', str(cm.exception))

    def test_library_errors_read_as_a_damaged_file(self):
        cases = (('a.vdz', lambda p: vdz(p, '{"format": "VectorDrive", ')),
                 ('b.vdz', lambda p: vdz(p, '{"format": "VectorDrive", "a": "é"}'.encode('latin-1'))),
                 ('c.stl', lambda p: self.write('c.stl', 'solid x\nfacet normal 0 0 1\nouter loop\nvertex 0 0\n'
                                                'vertex nan 1e999 0\nendloop\nendfacet\nendsolid\n')))
        for name, make in cases:
            with self.subTest(name=name):
                with self.assertRaises(registry.UnreadableFile) as cm:       # (avant : le message brut, en anglais)
                    registry.open_document(make(self.p(name)))
                self.assertIn('endommagé ou illisible', str(cm.exception))
                self.assertIn(name, str(cm.exception))
        with self.assertRaises(ValueError) as cm:                # ce qu'un lecteur dit lui-même reste tel quel
            registry.open_document(vdz(self.p('d.vdz'), {'format': 'Autre'}))
        self.assertNotIsInstance(cm.exception, registry.UnreadableFile)

    def test_nested_dxf_blocks_are_bounded(self):
        from vectordrive.io import dxf
        blocks = '0\nSECTION\n2\nBLOCKS\n'
        for i in range(30):                                      # chaque bloc insère quatre fois le suivant : 4^17
            blocks += f'0\nBLOCK\n8\n0\n2\nB{i}\n70\n0\n10\n0\n20\n0\n30\n0\n3\nB{i}\n'
            blocks += (f'0\nINSERT\n8\n0\n2\nB{i + 1}\n10\n0\n20\n0\n' * 4 if i < 29 else
                       '0\nLINE\n8\n0\n10\n0\n20\n0\n11\n1\n21\n1\n') + '0\nENDBLK\n8\n0\n'
        blocks += '0\nENDSEC\n'
        path = self.write('blocs.dxf', dxf_text('0\nINSERT\n8\n0\n2\nB0\n10\n0\n20\n0\n'
                                                '0\nLINE\n8\n0\n10\n0\n20\n0\n11\n5\n21\n5\n', blocks))
        with mock.patch.object(dxf, 'INSERT_MAX', 300):          # (avant : la lecture ne finissait pas)
            doc = registry.open_document(path)
        self.assertIn('plus de 300 blocs', doc.report[0])
        self.assertEqual(sum(1 for _ in doc.iter_leaves()), 1)   # ce qui suit les blocs est lu
        small = self.write('petit.dxf', dxf_text(
            '0\nINSERT\n8\n0\n2\nB28\n10\n0\n20\n0\n', blocks))  # 4 insertions d'un bloc d'une ligne : tout est lu
        doc = registry.open_document(small)
        self.assertEqual(sum(1 for _ in doc.iter_leaves()), 4)
        self.assertFalse([r for r in doc.report if 'blocs' in r])
        flat = self.write('plat.dxf', dxf_text(''.join(          # 60 blocs posés à plat, borne à 50 : tout est lu
            f'0\nINSERT\n8\n0\n2\nB29\n10\n{i}\n20\n0\n' for i in range(60)), blocks))
        with mock.patch.object(dxf, 'INSERT_MAX', 50):
            doc = registry.open_document(flat)
        self.assertEqual(sum(1 for _ in doc.iter_leaves()), 60)
        self.assertFalse([r for r in doc.report if 'blocs' in r])

    def test_nested_svg_uses_are_bounded(self):
        from vectordrive.io import svg
        uses = ''.join(f'<g id="g{i}">' + f'<use xlink:href="#g{i + 1}"/>' * 4 + '</g>' for i in range(30))
        path = self.write('use.svg', SVG + '<defs>' + uses + '<path id="g30" d="M0 0 L1 1"/></defs>'
                          '<use xlink:href="#g0"/><path d="M0 0 L5 5"/></svg>')
        with mock.patch.object(svg, 'USE_MAX', 300):             # (avant : sans fin, 2 Go de mémoire en une minute)
            doc = registry.open_document(path)
        self.assertIn('copie(s) <use> non lue(s)', doc.report[0])
        n = sum(1 for _ in doc.iter_leaves())                    # au plus une copie du tracé par `<use>` suivi,
        self.assertTrue(1 <= n <= 301, n)                        # plus le tracé qui suit les copies
        own = self.write('soi.svg', SVG + '<g id="a"><use xlink:href="#a"/><path d="M0 0 L1 1"/></g>'
                         '<path id="p" d="M0 0 L2 2"/><use xlink:href="#p" x="5"/></svg>')
        doc = registry.open_document(own)                        # (avant : RecursionError, fichier refusé)
        self.assertEqual(sum(1 for _ in doc.iter_leaves()), 4)   # le tracé du groupe, sa copie, p et sa copie
        self.assertIn('1 copie(s) <use> non lue(s)', doc.report[0])
        flat = self.write('plat.svg', SVG + '<path id="p" d="M0 0 L2 2"/>' + ''.join(
            f'<use xlink:href="#p" x="{i + 1}"/>' for i in range(60)) + '</svg>')
        with mock.patch.object(svg, 'USE_MAX', 50):              # 60 copies à plat, borne à 50 : tout est lu
            doc = registry.open_document(flat)
        self.assertEqual(sum(1 for _ in doc.iter_leaves()), 61)
        self.assertFalse([r for r in doc.report if 'copie' in r])


class Recovery(Base):
    def run_recovery(self, answer, opens):
        from vectordrive.ui.main_window import MainWindow
        fake = types.SimpleNamespace(_recovery_dir=lambda: __import__('pathlib').Path(self.dir), _pid=1,
                                     open_path=lambda p: opens, path='x', modified=False, _title=lambda: None,
                                     _once_safe=lambda drop, mark='': drop())       # (abri effacé tout de suite)
        with mock.patch.object(QMessageBox, 'question', return_value=answer):
            MainWindow.check_recovery(fake)

    def test_unreadable_recovery_file_is_kept(self):
        self.write('4242.vdz', b'pas un zip')
        self.write('4242.json', json.dumps({'source': 'dessin.vdz', 'heure': '2026-12-09T22:00:00'}))
        self.run_recovery(QMessageBox.StandardButton.Yes, False)             # « Récupérer », ouverture impossible
        self.assertEqual(os.listdir(self.dir), ['4242.vdz.ignore'])          # (avant : supprimé)
        os.remove(self.p('4242.vdz.ignore'))
        registry.save_document(drawing(2), self.p('4242.vdz'))               # lisible et ouvert : retiré, comme avant
        self.run_recovery(QMessageBox.StandardButton.Yes, True)
        self.assertEqual(os.listdir(self.dir), [])

    def test_refusing_twice_with_the_same_number_does_not_raise(self):
        self.write('4242.vdz.ignore', b'refuse une autre fois')
        registry.save_document(drawing(2), self.p('4242.vdz'))
        self.run_recovery(QMessageBox.StandardButton.No, True)               # (avant : FileExistsError)
        self.assertEqual(os.listdir(self.dir), ['4242.vdz.ignore'])
        self.assertEqual(leaves_of_ignore(self.p('4242.vdz.ignore')), 2)     # le dernier refusé est gardé


def leaves_of_ignore(path) -> int:
    return sum(1 for _ in native.read(path).iter_leaves())


if __name__ == '__main__':
    unittest.main()
