"""Round « rdeb22 » (demande du 22/12 : « invest debug ») : un nom de calque que le DXF n'admet pas, un dessin de la
session dont le fichier a changé avant la réouverture, un bouton IA qui poursuit une discussion avec Claude."""
import json
import os
import pathlib
import tempfile
import unittest
from types import SimpleNamespace as NS

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rdeb22.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ['VECTORDRIVE_KEYS_MEMORY'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Layer, Shape  # noqa: E402
from vectordrive.io import dxf  # noqa: E402


def layer(name, x=0.0):
    return Layer(name=name, items=[Shape(path=geom.Path([geom.rect(x, 0, 10, 5)]), tool=0)])


class DxfNames(unittest.TestCase):
    def names(self, *names):
        p = os.path.join(tempfile.mkdtemp(), 'a.dxf')
        dxf.write(Document(layers=[layer(n, 20 * i) for i, n in enumerate(names)]), p)
        return [L.name for L in dxf.read(p).layers]

    def test_refused_signs(self):
        """« Fraise 1/4" » : le DXF s'écrit (avant : « Invalid value… », aucun fichier)."""
        self.assertEqual(self.names('Fraise 1/4"'), ['Fraise 1_4_'])
        for c in '<>/\\":;?*|=`\n':
            self.assertEqual(self.names(f'a{c}b'), ['a_b'], repr(c))

    def test_never_merged(self):
        self.assertEqual(sorted(self.names('a/b', 'a_b', 'A:B')), ['A_B 3', 'a_b', 'a_b 2'])

    def test_good_names_untouched(self):
        good = ['Gravure 0,2 mm', 'Détourage (Ø2)', 'T3 Fraise #2']
        self.assertEqual(self.names(*good), good)


class Window(unittest.TestCase):
    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.addCleanup(self.close, self.w)

    @staticmethod
    def close(w):
        w.modified = False
        for t in w.docs:
            t.modified = False
        w.close()
        w.deleteLater()
        app.processEvents()

    def reopened(self, change):
        """Un dessin enregistré, modifié, gardé dans la session ; `change(fichier)` ; la session rouverte ailleurs."""
        from vectordrive.io import native
        from vectordrive.ui import session as S
        from vectordrive.ui.main_window import MainWindow
        p = str(pathlib.Path(tempfile.mkdtemp()) / 'plaque.vdz')
        native.write(Document(layers=[layer('0')]), p)
        self.assertTrue(self.w.open_path(p))
        self.w.canvas.doc.add(Shape(path=geom.Path([geom.rect(50, 0, 5, 5)]), tool=0))
        self.w.modified = True
        folder = pathlib.Path(tempfile.mkdtemp())
        S.write(S.snapshot(self.w), folder)
        change(p)
        w2 = MainWindow()
        self.addCleanup(self.close, w2)
        self.assertEqual(S.restore(w2, folder), 1)
        self.assertTrue(w2.path and os.path.samefile(w2.path, p))
        self.assertTrue(w2.modified)
        return w2, p

    def test_file_changed_before_reopening(self):
        """Le fichier réenregistré par un autre poste avant la réouverture : Ctrl+S le demandera (avant : écrasé sans
        rien dire)."""
        from vectordrive.io import native

        def other(p):
            native.write(Document(layers=[layer('autre poste'), layer('b', 30)]), p)
            st = os.stat(p)
            os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
        w2, p = self.reopened(other)
        self.assertIs(w2.changed_on_disk(p), True)

    def test_file_unchanged(self):
        w2, p = self.reopened(lambda _p: None)
        self.assertIs(w2.changed_on_disk(p), False)

    def test_button_keeps_the_instructions(self):
        """Un bouton IA à ses propres tours, même discussion, la mémoire changée entre-temps : Claude garde les
        consignes de ses premiers raisonnements (avant : refaites, raisonnements refusés)."""
        from vectordrive.agent import ai_buttons as AB
        from vectordrive.agent import tools as AT
        asked = []

        class Stream:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def __iter__(self):
                return iter(())

            def get_final_message(self):
                n = len(asked)
                return NS(content=[NS(type='thinking', thinking='', signature=f's{n}'), NS(type='text', text='Fait.')],
                          stop_reason='end_turn')

        def stream(**kw):
            asked.append({'system': kw['system'], 'tools': json.dumps(kw['tools']), 'n': len(kw['messages'])})
            return Stream()
        p = self.w.show_assistant_panel()
        self.addCleanup(p.shutdown)
        st = self.w.settings
        for k in ('assistant/fournisseur', 'assistant/modele_anthropic', 'assistant/boutons'):
            self.addCleanup(st.remove, k)
        self.addCleanup(AT.write_memory, AT.memory_text())
        s = Shape(path=geom.Path([geom.rect(0, 0, 20, 10)]), tool=0)
        self.w.canvas.doc.add(s)
        self.w.canvas.select([s])
        p.provider.setCurrentIndex(p.provider.findData('anthropic'))
        p.model.setEditText('claude-opus-5-5')
        p.client_for = lambda _p: NS(messages=NS(stream=stream))
        p.conv = None
        self.assertTrue(p.send('bonjour'))
        self.assertTrue(p.wait(20))
        AT.write_memory('Laiton 1,5 mm : outil 3002.')
        b = AB.AIButton(label='Essai', task='Range la sélection', new_chat=False, turns=12)
        p._ai_buttons_changed([b])
        self.assertTrue(p.run_button(b.id))
        self.assertTrue(p.wait(20))
        self.assertEqual([a['n'] for a in asked], [1, 3])
        self.assertEqual(asked[0]['tools'], asked[1]['tools'])
        self.assertEqual(asked[0]['system'], asked[1]['system'])
        p.conv = None                                    # une discussion neuve : la mémoire d'aujourd'hui
        self.assertTrue(p.send('bonjour'))
        self.assertTrue(p.wait(20))
        self.assertIn('outil 3002', asked[2]['system'])


if __name__ == '__main__':
    unittest.main()
