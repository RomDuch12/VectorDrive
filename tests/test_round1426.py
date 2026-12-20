"""Round « rimpver » (demande du 19/12, « popup import si plusieurs choix possible » ; réponse du 20/12 : « oui via
new bouton dans fenêtre import ») : `open_versions`, les versions d'un AI ou d'un PDF choisies sur demande.
Fichiers FABRIQUÉS ; la fenêtre n'est pas ouverte en vrai (son `exec` est remplacé, comme dans test_round1414)."""
import hashlib
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rimpver.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401
from tests import test_round1414 as R  # noqa: E402
from vectordrive.io import companion, pdf_stroke, registry  # noqa: E402
from vectordrive.io import import_choice as IC  # noqa: E402
from vectordrive.ui.file_browser import FileBrowser  # noqa: E402
from vectordrive.ui.import_choice_dialog import ImportChoiceDialog  # noqa: E402


class Fenetre(R.Window):
    def setUp(self):
        super().setUp()
        self.seen = []                                   # ce que la fenêtre montrait

    def answering(self, **k):
        fake = super().answering(**k)
        inner = fake.new

        def look(dlg):
            self.seen.append((dlg.w_alone is not None, dlg.w_never.isHidden(), dlg.w_pages is not None))
            return inner(dlg)
        return mock.patch.object(ImportChoiceDialog, 'exec', look)


class Versions(Fenetre):
    def test_demandees_meme_si_f10_ne_demande_plus(self):
        path = self.file(R.STROKED)
        for mode in (IC.ASK, 'filaire', 'contours', 'les_deux'):
            self.asked.clear()
            self.w.settings.setValue('import/traits', mode)
            with self.answering(strokes=True):
                self.assertTrue(self.w.open_versions(path))
            self.assertEqual((len(self.asked), len(self.layers())), (1, 2), mode)
            self.assertEqual(self.w.settings.value('import/traits'), mode)       # le réglage n'est pas touché
        self.assertEqual(set(self.seen), {(False, True, False)})                 # « Ne plus demander » : pas proposé

    def test_une_seule_version_est_dite(self):
        """Rien à choisir : la fenêtre le dit, avec l'aperçu ; Ouvrir ouvre, Annuler non."""
        path, n = self.file(R.FILLED), len(self.w.docs)
        with self.answering(ok=False):
            self.assertFalse(self.w.open_versions(path))
        self.assertEqual((self.seen, len(self.w.docs)), ([(True, True, False)], n))
        with self.answering():
            self.assertTrue(self.w.open_versions(path))
        self.assertEqual((len(self.asked), len(self.layers())), (2, 1))

    def test_vieil_ai_postscript(self):
        """Un .ai d'avant la version 9 : lu sans relevé ; dit comme tel, jamais « ni trait épais »."""
        p = self.dir / 'vieux.ai'
        p.write_bytes(b'%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 100 100\n%%EndComments\n9 setlinewidth\n'
                      b'0 0 moveto 50 50 lineto stroke\n%%EOF\n')
        said = []

        def run(dlg):
            said.append((dlg.w_alone.text(), [len(pg.items) for pg in dlg.preview.probe.pages]))
            return 1
        with mock.patch.object(ImportChoiceDialog, 'exec', run):
            self.assertTrue(self.w.open_versions(str(p)))
            self.assertTrue(self.w.open_versions(self.file(b'', name='blanche.pdf')))
        self.assertIn('ne vient qu’en filaire', said[0][0])
        self.assertEqual(said[0][1], [1])
        self.assertIn('Une seule version', said[1][0])   # une page blanche : lue, elle

    def test_rien_de_note_l_apercu_montre_le_dessin(self):
        _pr, doc = self.probe(self.file(R.FILLED))
        dlg = ImportChoiceDialog(None, 'vieux.ai', IC.Probe(), doc, once=True)
        self.addCleanup(dlg.deleteLater)
        self.assertIsNotNone(dlg.w_alone)
        self.assertEqual([len(p.items) for p in dlg.preview.probe.pages], [1])
        self.assertEqual(dlg.choice(), IC.Choice())
        self.assertTrue(dlg.b_ok.isEnabled())

    def test_plusieurs_pages(self):
        with self.answering():
            self.assertTrue(self.w.open_versions(self.file(R.FILLED, R.FILLED, name='deux.pdf')))
        self.assertEqual(self.seen, [(False, True, True)])
        self.assertEqual([n for n, _k in self.layers()], ['Page 1', 'Page 2'])

    def test_un_autre_format_s_ouvre_sans_fenetre(self):
        p = self.dir / 'a.svg'
        p.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10mm" height="10mm" viewBox="0 0 10 10">'
                     '<rect width="5" height="5" stroke="black"/></svg>', encoding='utf-8')
        with self.answering():
            self.assertTrue(self.w.open_versions(str(p)))
        self.assertEqual(self.asked, [])

    def test_illisible(self):
        p = self.dir / 'faux.pdf'
        p.write_bytes(b'rien')
        with self.answering(), mock.patch.object(QMessageBox, 'critical') as said:
            self.assertFalse(self.w.open_versions(str(p)))
        self.assertEqual((self.asked, said.call_count), ([], 1))

    def test_les_autres_ouvertures_inchangees(self):
        """Double clic, assistant, scripts : jamais de fenêtre ; ouvert par l'utilisateur : le réglage décide."""
        one, many = self.file(R.FILLED), self.file(R.STROKED, name='traits.ai')
        with self.answering():
            self.assertTrue(self.w.open_path(many))
            self.assertTrue(self.w.open_chosen(one))
            self.assertEqual(self.asked, [])
            self.w.settings.setValue('import/traits', 'filaire')
            self.assertTrue(self.w.open_chosen(many))
            self.assertEqual(self.asked, [])
            self.w.settings.setValue('import/traits', IC.ASK)
            self.assertTrue(self.w.open_chosen(many))
        self.assertEqual((len(self.asked), self.seen), (1, [(False, False, False)]))
        self.assertEqual(pathlib.Path(many).suffix, '.ai')


class AvecTravail(Fenetre):
    """Un AI déjà travaillé : son compagnon .vdz, à côté de lui, garde un objet de moins et un guide."""

    def worked(self, changed=False, name='logo.ai'):
        path = self.file(R.STROKED, name=name)
        doc = registry.open_document(path)
        doc.extra['guides'] = [['v', 12.0]]
        doc.layers[0].items = doc.layers[0].items[:1]
        self.vdz, _why = companion.sync(doc, path)
        if changed:                                      # un nouvel envoi sous le même nom
            pathlib.Path(path).write_bytes(R.pdf(R.STROKED, R.FILLED))
        self.sha = self.kept()
        return path

    def kept(self):
        return hashlib.sha256(self.vdz.read_bytes()).hexdigest() if self.vdz.exists() else None

    def pressing(self, *texts):
        """Les questions, montrées sans boucle modale : un vrai clic sur le bouton de ce nom, l'un après l'autre."""
        left, self.boxes = list(texts), []

        def run(box):
            self.boxes.append((box.text(), box.defaultButton().text()))
            box.show()
            app.processEvents()
            QTest.mouseClick(next(b for b in box.buttons() if b.text() == left[0]), Qt.MouseButton.LeftButton)
            left.pop(0)
            return box.result()
        return mock.patch.object(QMessageBox, 'exec', run)


class Travaille(AvecTravail):
    def test_envoi_change_la_fenetre_vient(self):
        """Le fichier a changé depuis : il fait foi. La fenêtre vient, le choix est suivi quel que soit F10, et le
        réglage FAO et les guides du compagnon sont repris comme avant."""
        self.addCleanup(setattr, pdf_stroke, 'MODE', pdf_stroke.MODE)
        for mode in (IC.ASK, 'filaire', 'contours', 'les_deux'):
            path = self.worked(changed=True, name=f'{mode}.ai')
            self.w.settings.setValue('import/traits', mode)
            pdf_stroke.MODE = 'filaire' if mode == IC.ASK else mode
            self.asked.clear()
            with self.answering(strokes=True), self.pressing():
                self.assertTrue(self.w.open_versions(path))
            self.assertEqual((len(self.asked), self.boxes), (1, []), mode)
            self.assertEqual([n for n, _k in self.layers()], ['Page 1', 'Page 1 · contours des traits', 'Page 2'], mode)
            self.assertEqual(self.w.canvas.doc.extra['guides'], [['v', 12.0]])
            self.assertEqual(self.kept(), self.sha)

    def test_inchange_trois_reponses(self):
        path = self.worked()
        with self.answering(strokes=True):
            with self.pressing('Annuler'):
                self.assertFalse(self.w.open_versions(path))
            self.assertIn('logo.ai.vdz', self.boxes[0][0])
            self.assertEqual(self.boxes[0][1], 'Rouvrir le travail')         # d'office
            with self.pressing('Rouvrir le travail'):
                self.assertTrue(self.w.open_versions(path))
            self.assertEqual((self.asked, self.layers()), ([], [('Page 1', 1)]))
            tabs, home = len(self.w.docs), self.w.doc_index
            with self.pressing('Relire l’original'):
                self.assertTrue(self.w.open_versions(path))
        self.assertEqual((len(self.asked), self.layers()),
                         (1, [('Page 1', 2), ('Page 1 · contours des traits', 2)]))
        self.assertEqual(len(self.w.docs), tabs + 1)     # l'onglet du travail reste, tel quel
        self.assertEqual(len(self.w.docs[home].doc.layers[0].items), 1)
        self.assertNotIn('compagnon', self.w.canvas.doc.extra)
        self.assertIsNone(self.w.path)
        self.assertEqual(self.kept(), self.sha)

    def test_les_autres_ouvertures_rendent_le_travail_sans_question(self):
        path = self.worked()
        with self.answering(), self.pressing():
            self.assertTrue(self.w.open_path(path))
            self.assertEqual(self.layers(), [('Page 1', 1)])
            self.assertTrue(self.w.open_chosen(path))
            self.assertEqual(self.layers(), [('Page 1', 1)])
        self.assertEqual((self.asked, self.boxes), ([], []))

    def test_ctrl_s_n_ecrase_jamais_le_travail_sans_question(self):
        path = self.worked()
        with self.answering(), self.pressing('Relire l’original'):
            self.assertTrue(self.w.open_versions(path))
        ai = pathlib.Path(path).read_bytes()
        with mock.patch.object(QFileDialog, 'getSaveFileName', return_value=(path, '')) as where:
            with self.pressing('Annuler'):
                self.w.save()
            self.assertEqual((where.call_count, len(self.boxes), self.boxes[0][1]), (1, 1, 'Annuler'))
            self.assertIn('logo.ai.vdz', self.boxes[0][0])
            self.assertEqual((self.kept(), pathlib.Path(path).read_bytes()), (self.sha, ai))
            with self.pressing():                        # ailleurs : rien à demander, le travail reste
                self.assertTrue(self.w._write(str(self.dir / 'ailleurs.ai')))
                self.assertTrue(self.w._write(str(self.dir / 'copie.vdz')))
            self.assertEqual(self.kept(), self.sha)
            with self.pressing('Remplacer'):             # (et demandé encore après ces copies)
                self.w.save()
            self.assertNotEqual(self.kept(), self.sha)
            self.assertEqual(self.w.path, path)
            with self.pressing():                        # remplacé une fois : plus demandé
                self.w.save()
        self.assertEqual(self.boxes, [])

    def test_importer_le_travail_ou_l_original(self):
        path = self.worked()
        for answer, n, asked in (('Importer le travail', 1, 0), ('Relire l’original', 2, 1)):
            self.w.canvas.set_document(type(self.w.canvas.doc)())
            self.asked.clear()
            with self.answering(), self.pressing(answer):
                self.assertTrue(self.w._import_file(path, ask=IC.ALWAYS))
            self.assertEqual((len(self.asked), self.boxes[0][1]), (asked, 'Importer le travail'))
            self.assertEqual(len(list(self.w.canvas.doc.iter_leaves())), n)
            self.assertEqual(self.kept(), self.sha)


class Renvoye(AvecTravail):
    """Le client renvoie son fichier à côté de l'ancien .vdz : ni lui ni l'ancien travail ne partent sans question."""

    def back(self):
        """Ce que l'on ne doit pas perdre : l'empreinte du .vdz, les octets du fichier."""
        return self.kept(), pathlib.Path(self.path).read_bytes()

    def refuses(self, do=None, times=1):
        """Ctrl+S (ou `do`) : « Enregistrer sous », puis la question, Annuler d'office ; rien n'a bougé."""
        before = self.back()
        with mock.patch.object(QFileDialog, 'getSaveFileName', return_value=(self.path, '')) as where, \
                self.pressing(*['Annuler'] * times):
            got = (do or self.w.save)()
        self.assertEqual((where.call_count, [b for _t, b in self.boxes]), (times, ['Annuler'] * times))
        self.assertIn(self.vdz.name, self.boxes[0][0])
        self.assertEqual(self.back(), before)
        return got

    def edit(self):
        self.w.push_undo()
        self.w.canvas.doc.layers[0].items.pop()
        self.w.modified = True

    def test_toutes_les_ouvertures(self):
        self.path = self.worked(changed=True)
        for do in (self.w.open_path, self.w.open_chosen, self.w.open_versions,
                   lambda p: self.w.open_path(str(self.vdz))):           # le .vdz lui-même mène au fichier
            with self.answering():
                self.assertTrue(do(self.path))
            self.assertIsNone(self.w.path)
            self.assertEqual(self.w.canvas.doc.extra['guides'], [['v', 12.0]])           # repris, comme avant
            self.edit()
            self.refuses()
        self.assertEqual(self.refuses(lambda: self.w._ask_save(self.w.docs[self.w.doc_index], 'save')), 'cancel')
        with mock.patch.object(QFileDialog, 'getSaveFileName', return_value=(self.path, '')), \
                self.pressing('Remplacer'):
            self.w.save()
        self.assertNotEqual(self.kept(), self.sha)
        self.assertEqual(self.w.path, self.path)
        self.edit()
        with self.pressing():                            # son travail maintenant : Ctrl+S comme d'habitude
            self.w.save()
            with mock.patch.object(QFileDialog, 'getSaveFileName', return_value=(self.path, '')):
                self.w.save_as()
        self.assertFalse(self.w.modified)

    def test_pdf_svg_et_dxf(self):
        from vectordrive.core.document import Document, Layer
        from vectordrive.core import geom
        from vectordrive.core.document import Shape

        def rect(*a):
            return Shape(path=geom.Path([geom.rect(*a)]), tool=0)
        for ext in ('pdf', 'svg', 'dxf'):
            self.path = str(self.dir / f'plan.{ext}')
            doc = Document(layers=[Layer(items=[rect(0, 0, 10, 10)])])
            doc.extra['guides'] = [['v', 12.0]]
            registry.save_document(doc, self.path)
            self.vdz, _why = companion.sync(doc, self.path)
            self.assertTrue(self.w.open_path(self.path))
            self.assertEqual(self.w.path, self.path, ext)                # inchangé : Ctrl+S, comme avant
            doc.layers[0].items.append(rect(20, 0, 5, 5))
            registry.save_document(doc, self.path)
            self.assertTrue(self.w.open_path(self.path))
            self.assertIsNone(self.w.path, ext)
            self.assertEqual(self.w.canvas.doc.extra['guides'], [['v', 12.0]])
            self.edit()
            self.refuses()

    def resent(self):
        """Un dessin ouvert sur son travail, retouché."""
        self.path = self.worked()
        self.assertTrue(self.w.open_path(self.path))
        self.assertEqual(self.w.path, self.path)
        self.w.push_undo()
        self.w.canvas.doc.layers[0].items *= 2
        self.w.modified = True

    def sent_again(self):
        pathlib.Path(self.path).write_bytes(R.pdf(R.STROKED, R.FILLED))

    def test_renvoye_pendant_que_son_travail_est_ouvert(self):
        self.resent()
        self.sent_again()
        before = self.back()
        with mock.patch.object(QFileDialog, 'getSaveFileName', return_value=(self.path, '')), \
                self.pressing('Enregistrer sous…', 'Annuler'):           # changé sur le disque, puis travail gardé
            self.w.save()
        self.assertEqual([b for _t, b in self.boxes], ['Enregistrer sous…', 'Annuler'])
        self.assertEqual(self.back(), before)

    def test_session_et_onglet_ferme_rouverts(self):
        from vectordrive.ui import closed_store, session
        for changed in (False, True):
            self.resent()
            folder = self.dir / f'session_{changed}'
            session.save(self.w, folder)
            tab = self.w.docs[self.w.doc_index]
            kept = closed_store.keep(tab, tab.name(), where=self.dir / f'fermes_{changed}')
            if changed:
                self.sent_again()
            for reopen in (lambda: session.restore(self.w, folder), lambda: self.w.reopen_tab(kept)):
                self.assertTrue(reopen())
                self.assertEqual((self.w.modified, len(self.w.canvas.doc.layers[0].items)), (True, 2))
                if changed:
                    self.assertIsNone(self.w.path)
                    self.refuses()
                else:
                    self.assertEqual(self.w.path, self.path)

    def damage(self, member):
        """Des octets changés au milieu de `member` dans le .vdz : zlib.error à la lecture."""
        import zipfile
        import zlib
        with zipfile.ZipFile(self.vdz) as z:
            info = z.getinfo(member)
        data = bytearray(self.vdz.read_bytes())
        start = info.header_offset + 30 + len(member)
        data[start:start + 4] = b'\xff' * 4
        self.vdz.write_bytes(bytes(data))
        self.sha = self.kept()
        with zipfile.ZipFile(self.vdz) as z, self.assertRaises(zlib.error):
            z.read(member)

    def test_compagnon_abime(self):
        from vectordrive.ui import closed_store, session
        for member in (companion.LINK, 'document.json'):
            self.resent()
            name = member.split('.')[0]
            session.save(self.w, self.dir / f's_{name}')
            tab = self.w.docs[self.w.doc_index]
            store = self.dir / f'f_{name}'
            kept = closed_store.keep(tab, tab.name(), where=store)
            self.damage(member)
            for reopen in (lambda n=name: session.restore(self.w, self.dir / f's_{n}'),
                           lambda k=kept: self.w.reopen_tab(k)):
                self.assertTrue(reopen(), member)
                self.assertEqual((self.w.modified, len(self.w.canvas.doc.layers[0].items), self.w.path),
                                 (True, 2, self.path), member)           # rendu, comme avant
            with self.answering():                       # le fichier s'ouvre aussi, sans le travail illisible
                self.assertTrue(self.w.open_path(self.path))
            self.assertIsNone(self.w.path)
            self.edit()
            self.refuses()
            with mock.patch.object(QFileDialog, 'getSaveFileName', return_value=(self.path, '')), \
                    self.pressing('Remplacer'):
                self.w.save()
            self.assertEqual((self.w.path, self.w.modified), (self.path, False), member)

    def test_onglet_garde_pas_efface_pour_une_autre_erreur(self):
        from vectordrive.ui import closed_store
        self.resent()
        tab = self.w.docs[self.w.doc_index]
        kept = closed_store.keep(tab, tab.name(), where=self.dir / 'fermes')
        f = kept.where / kept.file
        for place, ex in (('vectordrive.io.companion.replaced', RuntimeError('autre')),
                          ('vectordrive.ui.closed_store.load', OSError(22, 'disque')),
                          ('vectordrive.io.registry.warm', MemoryError())):
            with mock.patch(place, side_effect=ex):
                self.assertFalse(self.w.reopen_tab(kept))
            self.assertTrue(f.exists(), place)
            self.assertIn('toujours gardé', self.w.statusBar().currentMessage())
        good = f.read_bytes()
        f.write_bytes(good[:len(good) // 2])             # vraiment illisible : retiré, comme avant
        self.assertFalse(self.w.reopen_tab(kept))
        self.assertFalse(f.exists())

    def test_recuperation(self):
        self.resent()
        self.w._pid = 1
        d = self.dir / 'recuperation'
        d.mkdir()
        with mock.patch.object(type(self.w), '_recovery_dir', lambda w: d), \
                mock.patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            keep, self.w.session_dir = self.w.session_dir, None
            try:
                self.w._autosave(wait=True)
            finally:
                self.w.session_dir = keep
            self.assertTrue((d / '1.vdz').exists())
            del self.w._pid
            self.sent_again()
            self.w.check_recovery()
        self.assertEqual((self.w.path, self.w.modified), (None, True))
        self.refuses()

    def test_l_assistant_n_ecrit_pas_dessus(self):
        from vectordrive.agent import tools
        self.path = self.worked(changed=True, name='logo.pdf')
        self.assertTrue(self.w.open_path(self.path))
        before = self.back()
        with mock.patch.object(tools, 'copies_dir', lambda settings=None: self.dir):     # même lâché dans ce dossier
            for over in (False, True):
                with self.assertRaises(tools.ToolError):
                    tools.ToolSet(self.w, extended=True).save_copy(
                        {'name': 'logo', 'format': 'pdf', 'overwrite': over})
        self.assertEqual(self.back(), before)

    def test_rien_de_cette_origine_dans_les_fichiers_ecrits(self):
        """Original relu ou fichier renvoyé, copié ailleurs : aucun .vdz de plus, aucun chemin du poste dedans."""
        import zipfile
        names = ['a.dxf', 'a.svg', 'b.vnd', 'c.vdz', 'd.ai']

        def written(folder):
            out = self.dir / folder
            out.mkdir()
            for n in names:
                self.assertTrue(self.w._write(str(out / n)))
            for p in out.iterdir():
                data = p.read_bytes()
                if p.suffix == '.vdz':
                    with zipfile.ZipFile(p) as z:
                        data = b''.join(z.read(n) for n in z.namelist())
                self.assertNotIn(self.dir.name.encode(), data, p.name)
            return sorted(p.name for p in out.iterdir())
        with self.answering():
            self.assertTrue(self.w.open_versions(self.file(R.STROKED, name='sans_travail.ai')))
        plain = written('temoin')                        # le même dessin, sans compagnon
        self.path = self.worked()
        with self.answering(), self.pressing('Relire l’original'):
            self.assertTrue(self.w.open_versions(self.path))
        self.assertNotIn('original_relu', self.w.canvas.doc.extra)
        self.assertEqual(written('relu'), plain)
        self.sent_again()
        self.assertTrue(self.w.open_path(self.path))
        written('renvoye')                               # (ses guides et sa FAO, repris, valent leur .vdz)


class Navigateur(Fenetre):
    """Le bouton dans la fenêtre Ouvrir de VectorDrive (navigateur à vignettes)."""

    def browse(self, name, entry):
        """Choisit `name`, vrai clic sur le bouton (son menu montré sans boucle), puis la ligne `entry`."""
        def run(dlg):
            dlg.show()
            with mock.patch.object(FileBrowser, '_selected_files', lambda d: [str(self.dir / name)]):
                dlg._selection_changed()
                self.assertTrue(dlg.b_versions.isEnabled())
                menu = dlg.b_versions.menu()
                a = next(x for x in menu.actions() if x.text() == entry)
                menu.popup(dlg.mapToGlobal(dlg.rect().center()))
                app.processEvents()
                QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(a).center())
            return dlg.result()
        with mock.patch.object(FileBrowser, 'exec', run):
            self.w.file_browser(folder=str(self.dir), remember=False)

    def test_actif_pour_un_seul_ai_ou_pdf(self):
        self.file(R.STROKED)
        dlg = self.w.file_browser(exec_dialog=False, folder=str(self.dir))
        self.addCleanup(dlg.deleteLater)
        for names, on in (((), False), (('logo.ai',), True), (('a.PDF',), True), (('a.svg',), False),
                          (('logo.ai', 'a.pdf'), False)):
            with mock.patch.object(FileBrowser, '_selected_files', lambda d, n=names: list(n)):
                dlg._selection_changed()
            self.assertEqual(dlg.b_versions.isEnabled(), on, names)
            self.assertEqual('un seul fichier AI ou PDF' in dlg.b_versions.toolTip(), not on, names)

    def test_ouvrir_et_inserer_sans_toucher_f10(self):
        self.file(R.STROKED)
        self.w.settings.setValue('import/traits', 'filaire')
        with self.answering(strokes=True):
            self.browse('logo.ai', 'Ouvrir dans un onglet')
            self.assertEqual((self.asked, len(self.layers())), (['Ouvrir : quelles versions ?'], 2))
            self.w.canvas.set_document(type(self.w.canvas.doc)())
            tabs = len(self.w.docs)
            self.browse('logo.ai', 'Insérer dans le dessin')
        self.assertEqual((self.asked[1:], len(self.layers()), len(self.w.docs)),
                         (['Importer : quelles versions ?'], 2, tabs))
        self.assertEqual(self.w.settings.value('import/traits'), 'filaire')


if __name__ == '__main__':
    unittest.main()
