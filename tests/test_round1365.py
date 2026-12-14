"""Round « rsimpl » (demande du 14/12 au soir) : la fenêtre Programme — le SimPL du Datron — détachable par un
bouton-icône, retouchable à la main, copier / coller au clavier sans jamais toucher au dessin, mots du SimPL colorés,
« Actualiser » en bouton-icône, « Enregistrer » gros et vert ; l'image PNG d'un programme remplacé écrasée avec lui.
La retouche est liée à l'état qui l'a produite (post, parcours, réglages) : périmée, c'est montré et demandé ; jamais
écrite pour une autre machine ; contrôlée par le post avant d'être écrite ; gardée par dessin."""
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rsimpl.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox  # noqa: E402

from tests import _posts  # noqa: E402

app = QApplication.instance() or QApplication([])
PNG = b'\x89PNG\r\n\x1a\n' + bytes(range(64))
BEFORE = 'avant : la fenêtre Programme sans retouche liée à son état, sans bouton-icône, image toujours demandée'
#: le nom de l'image jointe (None : celui du programme) ; le programme refusé à l'écriture (comme un SimPL faux)
OPTS = {'image': None, 'refuse': False}


def simpl_post(toolpaths, setup, *, title: str = '', machine=None, stem: str = 'programme', box_mm=None, doc=None,
               origin=None, preview=False, attach=False):
    """Post d'essai façon SimPL : un module, une séquence par parcours ; l'image jointe à l'écriture et nommée dans
    l'en-tête ; l'aperçu (`preview`) marque ce qu'il ne calcule pas, comme les gravures du Datron."""
    from vectordrive.cam.post import PostResult
    if OPTS['refuse'] and not preview:
        return PostResult('', ['programme non écrit : faute'], '.simpl', 'utf-8')
    image = OPTS['image'] or stem + '.png'
    lines = ['module CamGeneratedModule'] + ([f'@image: {image}', '@'] if attach else []) + ['  sequence Main']
    for tp in toolpaths:
        lines.append(f'    # {tp.name}')
        lines.append('    Rapid Z=5' if preview else '    Rapid Z=5   # calculé')
    lines += ['  endsequence', 'endmodule']
    res = PostResult('\n'.join(lines) + '\n', [], '.simpl', 'utf-8')
    if attach:
        res.attachments = [(image, PNG)]
    return res


simpl_post.check_text = lambda text: [] if 'endmodule' in text else ['module sans endmodule']
simpl_post.doc_keys = ('essai_ops',)


def iso_post(toolpaths, setup, *, title: str = '', machine=None, stem: str = 'programme', box_mm=None):
    from vectordrive.cam.post import PostResult
    return PostResult('%\nG0 X0 Y0\nM30\n', [], '.nc', 'utf-8')


class Base(unittest.TestCase):

    def setUp(self):
        from vectordrive.cam import model
        from vectordrive.core import geom
        from vectordrive.core.document import Shape
        from vectordrive.ui.main_window import MainWindow
        OPTS.update(image=None, refuse=False)
        for key, fn in (('essai_simpl', simpl_post), ('essai_iso', iso_post)):
            cm = _posts.registered(key, fn)
            cm.__enter__()
            self.addCleanup(cm.__exit__, None, None, None)
        self.w = MainWindow()
        self.w.resize(1400, 900)
        self.w.show()
        app.processEvents()
        self.addCleanup(self.close)
        self.p, self.prog = self.w.cam_panel, self.w.program_panel
        doc = self.w.canvas.doc
        self.sh = Shape(path=geom.Path([geom.rect(0, 0, 20, 14)]), tool=0)
        doc.add(self.sh)
        s = self.p.setup()
        tool = model.CamTool(name='Cyl 2', diameter=2.0, number=1, cut_length=7, step_down=1.0, spindle=20000)
        s.tools = [tool]
        s.post = 'essai_simpl'
        s.operations = [model.Operation(name='Plaque', kind='gravure', tool_id=tool.id, items=[self.sh.id],
                                        depth=0.2)]
        self.p._fill_posts()
        self.p.save(s)
        self.p.compute()
        self.w.show_program()
        app.processEvents()
        self.prog.refresh()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def close(self):
        from vectordrive.ui.columns import PROGRAM_FLOAT_KEY
        self.w.settings.remove(PROGRAM_FLOAT_KEY)
        box = getattr(self.p, 'done_box', None)
        if box is not None:
            box.close()
        for t in (getattr(self.prog, 'rapid_timer', None), self.prog.timer):
            if t is not None:
                t.stop()                                                 # rien après la fermeture
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def text(self):
        return self.prog.text.toPlainText()

    def retouch(self, line='    Dwell 1'):
        self.prog.set_editing(True)
        self.prog.text.appendPlainText(line)
        return self.text()

    def save(self, name='piece.simpl', answer='annuler', panel=True):
        """Enregistrer (la fenêtre Programme, sinon « Post-traiter » du panneau FAO) vers `name` dans le dossier
        d'essai : (fichier, questions « oui/non » posées, questions de retouche posées, message de fin)."""
        out = pathlib.Path(self.tmp.name) / name
        asked, dialogs = [], []
        with mock.patch.object(QFileDialog, 'getSaveFileName', return_value=(str(out), '')), \
                mock.patch.object(QMessageBox, 'question', side_effect=lambda *a, **k: asked.append(a[2])
                                  or QMessageBox.StandardButton.No), \
                mock.patch.object(QMessageBox, 'information'), mock.patch.object(QMessageBox, 'warning'), \
                mock.patch.object(self.p, 'preflight', return_value=True), \
                mock.patch.object(self.p, '_retouch_dialog', side_effect=lambda t, c: dialogs.append((t, c))
                                  or answer), \
                mock.patch('vectordrive.ui.reveal.done_message', return_value=None) as done:
            if panel:
                self.prog.save()
            else:
                self.p.post_process()
        msg = done.call_args.args[2] if done.call_args else ''
        return out, asked, dialogs, msg


class Buttons(Base):

    def test_save_is_big_green_with_its_icon(self):
        b = self.prog.buttons['save']
        self.assertIn('#2b8a3e', b.styleSheet(), BEFORE)
        self.assertFalse(b.icon().isNull())
        self.assertGreaterEqual(b.sizeHint().height(), 32)
        self.assertGreater(b.sizeHint().height(), self.prog.buttons['copy'].sizeHint().height())

    def test_refresh_is_an_icon_button(self):
        for key in ('update', 'update_here', 'edit', 'window'):
            self.assertIn(key, self.prog.buttons, BEFORE)
            self.assertFalse(self.prog.buttons[key].icon().isNull(), key)
        img = self.prog.buttons['update_here'].icon().pixmap(32, 32).toImage()
        blue = sum(1 for x in range(32) for y in range(32) if img.pixelColor(x, y).name() == '#1c7ed6'
                   and img.pixelColor(x, y).alpha() > 200)
        self.assertGreater(blue, 20)                                     # ses flèches bleues
        with mock.patch.object(self.prog, 'refresh', return_value='') as r:
            self.prog.buttons['update_here'].click()
        r.assert_called_once_with(recompute=True)

    def test_simpl_words_are_colored(self):
        h = self.prog.highlighter
        self.assertIn('Rapid', self.text())
        line = '    Rapid Z=5'
        self.assertEqual(h.role_at(line, line.index('Rapid')), 'simpl', BEFORE)
        self.assertEqual(h.role_at('  sequence Main', 2), 'simpl')
        self.assertEqual(h.role_at('# Rapid', 3), 'comment')             # le commentaire l'emporte
        h.set_kind('.nc')
        self.assertEqual(h.role_at(line, line.index('Rapid')), '')       # pas dans un programme ISO
        h.set_kind('.simpl')


class Keys(Base):

    def override(self, key, mod=Qt.KeyboardModifier.ControlModifier) -> bool:
        ev = QKeyEvent(QEvent.Type.ShortcutOverride, key, mod)
        ev.ignore()                                                      # comme Qt avant de le proposer
        QApplication.sendEvent(self.prog.text, ev)
        return ev.isAccepted()

    def click(self, key, mod=Qt.KeyboardModifier.ControlModifier):
        t = self.prog.text
        t.window().activateWindow()
        t.setFocus()
        app.processEvents()
        QTest.keyClick(t, key, mod)
        app.processEvents()

    def test_ctrl_c_goes_to_the_text_not_to_the_drawing(self):
        self.assertTrue(self.text())
        self.assertTrue(self.prog.text.isReadOnly())
        self.assertIn('Ctrl+C', [s.toString() for s in self.w.A['copy'].shortcuts()])   # le même raccourci
        C = Qt.KeyboardModifier.ControlModifier
        for key, mod in ((Qt.Key.Key_C, C), (Qt.Key.Key_A, C), (Qt.Key.Key_V, C), (Qt.Key.Key_X, C),
                         (Qt.Key.Key_Z, C), (Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier)):
            self.assertTrue(self.override(key, mod), (key, BEFORE))      # en lecture seule aussi : au texte
        self.prog.text.selectAll()
        QApplication.clipboard().setText('autre chose')
        QApplication.sendEvent(self.prog.text, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_C, C))
        self.assertEqual(QApplication.clipboard().text().replace(' ', '\n').strip(), self.text().strip())

    def check_drawing_untouched(self):
        C, N = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.NoModifier
        text = self.text()
        for key, mod in ((Qt.Key.Key_V, C), (Qt.Key.Key_X, C), (Qt.Key.Key_Delete, N), (Qt.Key.Key_Z, C),
                         (Qt.Key.Key_V, C | Qt.KeyboardModifier.ShiftModifier), (Qt.Key.Key_Backspace, N)):
            self.w.canvas.select([self.sh])
            self.w._clipboard = [self.sh.clone()]
            n0 = sum(len(L.items) for L in self.w.canvas.doc.layers)
            QApplication.clipboard().setText('presse-papiers')
            calls = []
            hs = {a: (lambda _=False, a=a: calls.append(a)) for a in ('paste', 'cut', 'delete', 'undo', 'paste_at')}
            for a, h in hs.items():
                self.w.A[a].triggered.connect(h)
            try:
                self.click(key, mod)
            finally:
                for a, h in hs.items():
                    self.w.A[a].triggered.disconnect(h)
            n1 = sum(len(L.items) for L in self.w.canvas.doc.layers)
            self.assertEqual(calls, [], (key, mod))                      # aucune commande du dessin
            self.assertEqual(n1, n0, (key, mod))                         # ni forme ajoutée, ni ôtée
            self.assertEqual(QApplication.clipboard().text(), 'presse-papiers')
            self.assertEqual(self.text(), text)                          # lecture seule : sans effet

    def test_read_only_editing_keys_never_touch_the_drawing(self):
        self.check_drawing_untouched()

    def test_detached_too(self):
        self.assertTrue(self.prog.detach())
        app.processEvents()
        self.check_drawing_untouched()

    def test_paste_and_cut_while_retouching(self):
        self.prog.set_editing(True)
        c = self.prog.text.textCursor()
        c.movePosition(c.MoveOperation.End)
        self.prog.text.setTextCursor(c)
        QApplication.clipboard().setText('    Dwell 1\n')
        n0 = sum(len(L.items) for L in self.w.canvas.doc.layers)
        self.click(Qt.Key.Key_V)
        self.assertTrue(self.text().endswith('Dwell 1\n'))
        self.assertEqual(self.prog.retouched, {0: self.text()})
        self.assertEqual(sum(len(L.items) for L in self.w.canvas.doc.layers), n0)


class Retouch(Base):

    def test_retouch_starts_on_the_full_program_and_freezes_it(self):
        self.assertIn('Rapid Z=5\n', self.text())                        # l'aperçu
        with mock.patch.object(self.p, 'program_preview', wraps=self.p.program_preview) as pp:
            self.assertTrue(self.prog.set_editing(True), BEFORE)
        self.assertTrue(pp.call_args.kwargs.get('full'))
        self.assertIn('# calculé', self.text())                          # le programme tel qu'il sera écrit
        self.prog.text.appendPlainText('# à la main')
        edited = self.text()
        self.assertIn('retouché', self.prog.status.text())
        self.prog.refresh()                                              # en direct, dessin : rien réécrit
        self.prog._live_refresh()
        self.assertEqual(self.text(), edited)
        self.assertTrue(self.prog.stale_bar.isHidden())                  # à jour
        self.prog.set_editing(False)                                     # lecture seule : la retouche reste
        self.assertEqual(self.text(), edited)
        with mock.patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No):
            self.assertIsNone(self.prog.actualise())                     # Non : la retouche gardée
        self.assertEqual(self.text(), edited)
        self.prog.actualise(confirm=False)                               # oubliée, réécrit
        self.assertEqual(self.prog.retouched, {})
        self.assertNotIn('# à la main', self.text())

    def test_unchanged_text_is_not_a_retouch(self):
        self.prog.set_editing(True)
        before = self.text()
        self.prog.text.appendPlainText('x')
        self.assertTrue(self.prog.retouched)
        self.prog.text.setPlainText(before)
        self.assertEqual(self.prog.retouched, {})                        # revenu au texte du post

    def test_fresh_retouch_written_as_is_with_the_written_image_name(self):
        edited = self.retouch()
        self.assertIn('@image: VectorDrive.png', edited)                 # l'aperçu : le nom du dessin
        out = pathlib.Path(self.tmp.name) / 'piece.simpl'
        out.write_text('ancien', encoding='utf-8')
        (out.parent / 'piece.png').write_bytes(b'ancienne image')
        out, asked, dialogs, msg = self.save()
        self.assertEqual((asked, dialogs), ([], []), 'à jour, image du programme remplacé : aucune question')
        written = out.read_text(encoding='utf-8')
        self.assertEqual(written, edited.replace('VectorDrive.png', 'piece.png'))   # tel quel, image juste
        self.assertEqual((out.parent / 'piece.png').read_bytes(), PNG)
        self.assertIn('Retouché', msg)

    def test_stale_retouch_shown_and_asked(self):
        edited = self.retouch()
        s = self.p.setup()
        s.operations[0].depth = 0.5                                      # les parcours changent
        self.p.save(s)
        self.p.compute()
        app.processEvents()
        self.prog.notify()
        self.assertFalse(self.prog.stale_bar.isHidden(), BEFORE)         # « retouche périmée » montré
        self.assertIn('périmée', self.prog.stale_bar.text())
        self.assertEqual(self.text(), edited)
        out, asked, dialogs, _msg = self.save(answer='annuler')
        self.assertEqual(dialogs[0][1], ('ecrire', 'reprendre', 'annuler'))
        self.assertFalse(out.exists())                                   # Annuler : rien d'écrit
        out, asked, dialogs, msg = self.save(answer='ecrire')
        self.assertEqual(out.read_text(encoding='utf-8'), edited.replace('VectorDrive.png', 'piece.png'))
        out.unlink()
        (out.parent / 'piece.png').unlink()
        out, asked, dialogs, msg = self.save(answer='reprendre')
        self.assertNotIn('Dwell 1', out.read_text(encoding='utf-8'))     # le programme calculé
        self.assertEqual(self.prog.retouched, {})
        self.assertNotIn('Retouché', msg)

    def test_another_machine_never_gets_the_retouch(self):
        edited = self.retouch()
        i = self.prog.machine.findData('essai_iso')
        with mock.patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No):
            self.prog.machine.setCurrentIndex(i)                         # Non : la machine de la retouche reste
        self.assertEqual(self.prog.machine.currentData(), 'essai_simpl')
        self.assertEqual(self.p.setup().post, 'essai_simpl')
        self.assertEqual(self.text(), edited)
        s = self.p.setup()                                               # changée ailleurs (panneau FAO)
        s.post = 'essai_iso'
        self.p.save(s)
        self.prog.notify()
        self.assertIn('essai_iso', self.prog.stale_bar.text())
        out, asked, dialogs, _msg = self.save('piece.nc', answer='ecrire')   # « écrire » n'est pas proposé
        self.assertEqual(dialogs[0][1], ('reprendre', 'annuler'))
        self.assertFalse(out.exists())
        out, asked, dialogs, _msg = self.save('piece.nc', answer='reprendre')
        self.assertEqual(out.read_text(encoding='utf-8'), '%\nG0 X0 Y0\nM30\n')
        self.assertEqual(self.prog.retouched, {})

    def test_machine_change_in_the_window_drops_the_retouch_when_accepted(self):
        self.retouch()
        with mock.patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            self.prog.machine.setCurrentIndex(self.prog.machine.findData('essai_iso'))
        self.assertEqual(self.p.setup().post, 'essai_iso')
        self.assertEqual(self.prog.retouched, {})
        self.assertIn('G0 X0 Y0', self.text())

    def test_fao_post_process_never_ignores_the_retouch(self):
        edited = self.retouch()
        out, asked, dialogs, msg = self.save(panel=False)
        self.assertEqual(out.read_text(encoding='utf-8'), edited.replace('VectorDrive.png', 'piece.png'))
        self.assertIn('Retouché', msg)

    def test_faults_found_by_the_post_are_asked(self):
        self.prog.set_editing(True)
        self.prog.text.setPlainText(self.text().replace('endmodule', ''))
        out, asked, dialogs, _msg = self.save(answer='annuler')
        self.assertIn('module sans endmodule', dialogs[0][0])
        self.assertEqual(dialogs[0][1], ('ecrire', 'annuler'))
        self.assertFalse(out.exists())
        out, asked, dialogs, msg = self.save(answer='ecrire')
        self.assertNotIn('endmodule', out.read_text(encoding='utf-8'))
        self.assertIn('Retouché', msg)

    def test_each_drawing_keeps_its_retouch(self):
        from vectordrive.core.document import Document
        edited = self.retouch()
        mine = self.w.canvas.doc
        self.w.canvas.doc = Document()                                   # un autre onglet
        try:
            self.prog.refresh()
            self.assertEqual(self.prog.retouched, {})
            self.assertNotIn('Dwell 1', self.text())
            self.assertIsNone(self.prog.retouch_state())
        finally:
            self.w.canvas.doc = mine
        self.prog.refresh()                                              # de retour : sa retouche
        self.assertEqual(self.text(), edited)
        self.assertTrue(self.prog.retouched)

    def test_a_refused_program_gives_no_empty_retouch(self):
        OPTS['refuse'] = True
        self.assertFalse(self.prog.set_editing(True))
        self.assertTrue(self.prog.text.isReadOnly())
        self.assertIn('Rapid', self.text())                              # l'aperçu reste montré
        self.assertIn('Pas de retouche', self.prog.status.text())
        self.assertEqual(self.prog.retouched, {})


class Image(Base):

    def test_png_follows_only_its_own_overwritten_program(self):
        d = pathlib.Path(self.tmp.name)
        (d / 'neuf.png').write_bytes(b'autre image')                     # programme neuf, image déjà là : demandé
        out, asked, _dialogs, _msg = self.save('neuf.simpl')
        self.assertTrue(asked and 'neuf.png' in asked[0], BEFORE)
        self.assertEqual((d / 'neuf.png').read_bytes(), b'autre image')
        OPTS['image'] = 'FunctionKey1.png'                               # image d'un autre nom : demandé aussi
        (d / 'p.simpl').write_text('ancien', encoding='utf-8')
        (d / 'FunctionKey1.png').write_bytes(b'touche')
        out, asked, _dialogs, _msg = self.save('p.simpl')
        self.assertTrue(asked and 'FunctionKey1.png' in asked[0])
        self.assertEqual((d / 'FunctionKey1.png').read_bytes(), b'touche')
        OPTS['image'] = None                                             # le programme remplacé : son image suit
        (d / 'p.png').write_bytes(b'ancienne')
        out, asked, _dialogs, _msg = self.save('p.simpl')
        self.assertEqual(asked, [])
        self.assertEqual((d / 'p.png').read_bytes(), PNG)


class Window(Base):

    def test_detach_and_back(self):
        holder = self.prog._text_holder() if hasattr(self.prog, '_text_holder') else None
        self.assertIsNotNone(holder, BEFORE)
        self.assertFalse(holder.isFloating())
        self.assertTrue(self.prog.detach())
        app.processEvents()
        self.assertTrue(holder.isFloating())
        self.assertFalse(holder.isHidden())
        self.assertGreaterEqual(holder.width(), 600)
        self.assertIn('colonne', self.prog.buttons['window'].toolTip())
        self.assertFalse(self.prog.detach())
        app.processEvents()
        self.assertFalse(holder.isFloating())
        self.assertFalse(holder.isHidden())


if __name__ == '__main__':
    unittest.main()
