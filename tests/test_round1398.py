"""Round « rfc17 » (contrôle final du 17/12) : parcours sans « shown » au défaire (rcoulfao), icônes F10 trop proches
(rf10c), `doc.extra` écrit par la fenêtre pendant un enregistrement, F10 ouvert par F10 plus maximisé (rf10c)."""
import json
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfc17.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])


def run(name):
    suite = unittest.defaultTestLoader.loadTestsFromName(name)
    result = unittest.TestResult()
    suite.run(result)
    return result


class Noisy2(dict):
    """Un `doc.extra` où une clé arrive pendant qu'on le parcourt (la fenêtre y écrit pendant l'enregistrement)."""

    def items(self):
        it = iter(super().items())
        first = next(it, None)
        if first is not None:
            yield first
        self['guides'] = []                              # écrit au milieu du parcours
        yield from it


class FinalCheck(unittest.TestCase):

    def ok(self, name, why):
        r = run(name)
        self.assertEqual(r.testsRun, 1, name)
        self.assertTrue(r.wasSuccessful(), why + '\n' + ''.join(t for _c, t in r.failures + r.errors))

    def test_undo_with_a_path_without_its_eye(self):
        self.ok('tests.test_round1202.InPlace.test_enter_renames_through_the_usual_path',
                'avant : AttributeError « shown » au défaire (brut remis → parcours retracés)')

    def test_density_and_origin_icons_differ(self):
        import vectordrive.ui.option_icons  # noqa: F401  (les icônes de F10 dans la table, comme fenêtre ouverte)
        self.ok('tests.test_round1197.Lookalikes.test_on_the_fly_variants_left_by_an_earlier_test_are_ignored',
                'avant : opt_aeree ~ opt_compacte, opt_origine_centre ~ opt_origine_coin')

    def test_extra_written_during_the_save(self):
        from vectordrive.core.document import Document
        from vectordrive.io import companion, native
        doc = Document()
        doc.extra = Noisy2({'notes': 'a', 'fao': {}, 'origine': [1.0, 2.0]})
        d = native.to_dict(doc)                          # avant : dictionary changed size during iteration
        self.assertEqual(d['extra'].get('notes'), 'a')
        own = companion._own_extra(Noisy2({'notes': 'a', 'b': 2}))
        self.assertEqual(own, {'notes': 'a', 'b': 2})

    def test_f10_by_its_key_stays_maximized(self):
        from vectordrive.ui import fit
        from vectordrive.ui import options as O
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        w.show()
        app.processEvents()
        self.addCleanup(w.close)
        w.settings.remove(O.OptionsDialog.KEY_WINDOW)
        seen = []

        def close():
            m = app.activeModalWidget()
            if m is not None:
                seen.append(bool(m.windowState() & Qt.WindowState.WindowMaximized))
                m.reject()
        t = QTimer()
        t.timeout.connect(close)
        t.start(40)
        try:
            w.options_dialog()                           # F10 : exec(), fermé aussitôt
        finally:
            t.stop()
        self.assertEqual(seen, [True], 'avant : élargie à sa première apparition, elle sortait de l’état maximisé')
        kept = json.loads(w.settings.value(O.OptionsDialog.KEY_WINDOW))
        self.assertEqual(kept['etat'], 'max')            # gardée maximisée : rouverte maximisée
        again = w.options_dialog(exec_dialog=False)
        self.assertTrue(again.windowState() & Qt.WindowState.WindowMaximized)
        again.show()
        for _ in range(3):
            app.processEvents()
        self.assertEqual(fit.widen(again), 0)            # maximisée : jamais redimensionnée
        self.assertTrue(again.isMaximized())
        again.setWindowState(Qt.WindowState.WindowNoState)   # restaurée par l'utilisateur : gardée telle
        app.processEvents()
        again.reject()
        app.processEvents()
        self.assertEqual(json.loads(w.settings.value(O.OptionsDialog.KEY_WINDOW))['etat'], 'normale')
        w.settings.remove(O.OptionsDialog.KEY_WINDOW)
        w.modified = False


if __name__ == '__main__':
    unittest.main()
