"""Round rpj215 : un .vdz passé par un second lancement depuis le dossier temporaire s'ouvre comme une pièce jointe
(copie, onglet sans fichier, nom reçu gardé) ; l'essai du round 215 le vérifie."""
import os
import pathlib
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rpj215.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
ROOT = pathlib.Path(__file__).resolve().parents[1]


class TestForwardFromTemp(unittest.TestCase):
    def test_round215_expects_received_copy(self):
        src = (ROOT / 'tests' / 'test_round215.py').read_text(encoding='utf-8')
        self.assertNotIn("self.assertEqual(pathlib.Path(w.path).name, 'envoye.vdz')", src)
        self.assertIn("pathlib.Path(w.docs[w.doc_index].received).name, 'envoye.vdz'", src)

    def test_forward_from_temp_opens_copy(self):
        from tests import test_round215
        res = unittest.TextTestRunner(verbosity=0, stream=open(os.devnull, 'w')).run(
            unittest.defaultTestLoader.loadTestsFromName('test_forward_opens_tab', test_round215.TestInstance))
        self.assertTrue(res.wasSuccessful(), [str(e[1])[-400:] for e in res.errors + res.failures])


if __name__ == '__main__':
    unittest.main()
