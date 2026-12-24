"""Round rbatmod : la fenêtre du BAT en modules (déplacés, élargis, repliés, masqués, organisation gardée) ; le carnet
de clients cherché et ses favoris ; le PDF écrit ouvert d'office (F10 › BAT : le PDF, son dossier, rien). Données
fabriquées ; aucun programme n'est lancé."""
import dataclasses
import json
import os
import pathlib
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rbatmod.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtCore import QPoint, QRect, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QScreen  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QWidget  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402
from vectordrive.io import clients as CL, proof  # noqa: E402
from vectordrive.ui import reveal as RV  # noqa: E402

KEY = 'bat/modules'


def drawing():
    d = Document()
    d.add(Shape(path=geom.Path([geom.circle((0, 0), 12)])))
    return d


class Win(QWidget):
    """Une fenêtre principale réduite à ses réglages."""

    def __init__(self, path):
        super().__init__()
        self.settings = QSettings(path, QSettings.Format.IniFormat)


class Base(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        self.book = self.dir / 'carnet'
        env = mock.patch.dict(os.environ, {'VECTORDRIVE_CLIENTS': str(self.book)})
        env.start()
        self.addCleanup(env.stop)
        font = app.font()                                # hors écran, sans polices, le texte est bien plus large :
        small = type(font)(font)                         # petit, il laisse la place à plusieurs colonnes
        small.setPointSize(4)
        app.setFont(small)
        self.addCleanup(app.setFont, font)
        self.win = Win(str(self.dir / 'r.ini'))
        self.addCleanup(self.win.deleteLater)

    def dialog(self, w=1920, h=1032, show=True, **kw):
        from vectordrive.ui.batdialog import BatDialog
        with mock.patch.object(QScreen, 'availableGeometry', return_value=QRect(0, 0, w, h)):
            d = BatDialog(self.win, drawing(), proof.ProofInfo(**kw))
            self.assertTrue(hasattr(d, 'board'), 'la fenêtre du BAT n’a pas de modules')             # avant
            if show:
                d.show()
                self.settle()
        self.addCleanup(self.shut, d)
        return d

    @staticmethod
    def shut(d):
        try:
            d.close()
        except RuntimeError:                             # fermée par l'essai : déjà détruite (`ui.fit.release`)
            pass

    def wait(self, done, why='jamais fini'):
        end = time.monotonic() + 8
        while not done():
            self.assertLess(time.monotonic(), end, why)
            app.processEvents()
            time.sleep(0.01)

    @staticmethod
    def settle():
        for _ in range(6):
            app.processEvents()


class Modules(Base):

    def rects(self, d):
        return {k: c.geometry() for k, c in d.board.cards.items() if c.isVisible()}

    def test_every_setting_is_in_a_module_and_the_page_stays_visible(self):
        d = self.dialog(1366, 720)
        for field in (list(d.edits.values()) + list(d.checks.values())
                      + [d.iso_brut, d.iso_pick, d.iso_r, d.iso_each, d.back_r]
                      + [d.content, d.fit, d.page, d.orient, d.mode, d.scale, d.enlarge_below, d.enlarge,
                         d.margin, d.quote_btn, d.fill_mode, d.decimals, d.keep_zeros, d.title_color, d.theme_all,
                         d.logo, d.logo2, d.back_box, d.watermark, d.watermark_text, d.watermark_color,
                         d.watermark_kind, d.watermark_logo, d.watermark_size, d.watermark_angle, d.watermark_gap,
                         d.watermark_strength, d.watermark_layout, d.as_image, d.image_dpi, d.after_pdf,
                         d.client_book, d.client_search]):
            self.assertTrue(any(c.body.isAncestorOf(field) for c in d.board.cards.values()), field)
        self.assertLessEqual(d.height() + 48, 720)
        bar = d.options_scroll.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)                                # les modules défilent…
        bar.setValue(bar.maximum())
        self.settle()
        for w in (d.preview, d.findChild(QDialogButtonBox)):                # … l'aperçu et les boutons, non
            self.assertFalse(d.options_scroll.isAncestorOf(w))
            self.assertEqual(w.visibleRegion().boundingRect(), w.rect())
        d.split.setSizes([d.split.sizes()[0] - 40, d.split.sizes()[1] + 40])
        before = d.preview.pixmap().cacheKey()
        self.settle()
        self.assertEqual(d.preview.pixmap().cacheKey(), before)             # pas repeinte à chaque pas du séparateur…
        self.wait(lambda: d.preview.pixmap().width() == d.preview.width())
        self.assertEqual((d.preview.pixmap().width(), d.preview.pixmap().height()),
                         (d.preview.width(), d.preview.height()))           # la page prend la place

    def test_a_grid_without_overlap(self):
        for w, h in ((1366, 720), (1920, 1032)):
            d = self.dialog(w, h)
            rects = list(self.rects(d).values())
            self.assertGreater(len({r.x() for r in rects}), 1, 'une seule colonne')
            for i, a in enumerate(rects):
                for b in rects[i + 1:]:
                    self.assertFalse(a.intersects(b), (w, a, b))
            for c in d.board.cards.values():                                # rien de coupé
                self.assertGreaterEqual(c.width(), c.least_width(), c.key)
                self.assertGreaterEqual(c.height(), c.height_for(c.width()), c.key)

    def test_moved_with_the_mouse_and_kept(self):
        d = self.dialog()
        first, last = d.board.shown()[0], d.board.shown()[-1]
        moved, goal = d.board.cards[last], d.board.cards[first]
        others = {k: r.x() for k, r in self.rects(d).items() if k != last}
        head = moved.head
        QTest.mousePress(head, Qt.MouseButton.LeftButton, pos=QPoint(60, 10))
        there = head.mapFromGlobal(goal.mapToGlobal(QPoint(80, 5)))
        QTest.mouseMove(head, (QPoint(60, 10) + there) / 2)
        QTest.mouseMove(head, there)
        self.assertTrue(d.board.mark.isVisible())                           # le trait dit où il se posera
        QTest.mouseRelease(head, Qt.MouseButton.LeftButton, pos=there)
        self.settle()
        self.assertFalse(d.board.mark.isVisible())
        self.assertEqual(d.board.shown()[0], last)
        self.assertEqual((moved.x(), moved.y()), (0, 0))
        self.assertGreater(goal.y(), moved.y())
        self.assertEqual({k: r.x() for k, r in self.rects(d).items() if k != last}, others)     # les autres restent
        places = self.rects(d)
        d.reject()
        again = self.dialog()
        self.assertEqual(self.rects(again), places)                         # gardé d'une séance à l'autre

    def test_dropped_below_the_last_one_of_a_column(self):
        d = self.dialog()
        b, key = d.board, d.board.shown()[0]
        n = b.columns(b.width())
        self.assertGreater(n, 1)
        b.drag(b.cards[key], QPoint(b.width() - 20, b.height() + 500))
        b.drop()
        self.settle()
        mine = b.cards[key].geometry()
        column = [c.geometry() for c in b.cards.values() if c.key != key and c.x() == mine.x()]
        self.assertGreater(mine.x(), 0)
        self.assertGreater(mine.y(), max(r.bottom() for r in column))

    def test_the_page_scrolls_under_a_dragged_module(self):
        d = self.dialog(1366, 500)
        bar = d.options_scroll.verticalScrollBar()
        self.assertGreater(bar.maximum(), 100)
        b = d.board
        b.drag(b.cards['client'], QPoint(50, d.options_scroll.viewport().height() + 100))
        self.assertGreater(bar.value(), 90)
        b.drop()

    def test_resized_by_its_edges(self):
        d = self.dialog()
        card = d.board.cards['cartouche']
        w, h = card.width(), card.height()
        corner = QPoint(w - 2, h - 2)
        self.assertEqual(card.edge_at(corner), 'coin')
        self.assertEqual([card.edge_at(QPoint(*p)) for p in ((w - 2, 90), (90, h - 2), (90, 90))],
                         ['droite', 'bas', ''])
        QTest.mousePress(card, Qt.MouseButton.LeftButton, pos=corner)
        QTest.mouseMove(card, corner + QPoint(w, 90))
        QTest.mouseRelease(card, Qt.MouseButton.LeftButton, pos=card.rect().bottomRight())
        self.settle()
        self.assertEqual(d.board.span['cartouche'], 2)
        self.assertGreater(card.width(), w * 1.9)
        self.assertEqual(card.height(), h + 90)
        d.reject()
        again = self.dialog()
        card = again.board.cards['cartouche']
        self.assertEqual((again.board.span['cartouche'], card.height()), (2, h + 90))
        again.board.set_tall('cartouche', 0)
        again.board.set_span('cartouche', 1)
        self.assertEqual((again.board.span, again.board.tall), ({}, {}))

    def test_folded_hidden_and_back_to_the_default(self):
        d = self.dialog()
        start = self.rects(d)
        b = d.board
        QTest.mouseDClick(b.cards['filigrane'].head, Qt.MouseButton.LeftButton, pos=QPoint(60, 10))
        QTest.mouseRelease(b.cards['filigrane'].head, Qt.MouseButton.LeftButton, pos=QPoint(60, 10))
        b.cards['dos'].hide_btn.click()
        self.settle()
        self.assertFalse(d.watermark.isVisible())
        self.assertFalse(b.cards['dos'].isVisible())
        self.assertLess(b.cards['filigrane'].height(), 50)
        button = next(x for x in d.findChildren(type(d.client_stars)) if x.menu() is not None)
        self.assertIn('1', button.text())                                   # « Modules (1 masqué) »
        d.watermark.setChecked(True)
        self.assertTrue(d.result_info().watermark)                          # replié ou masqué : il sert toujours
        d.reject()
        again = self.dialog()
        self.assertEqual((again.board.folded, again.board.hidden), ({'filigrane'}, {'dos'}))
        from PySide6.QtWidgets import QMenu
        m = again.board.fill_menu(QMenu(again))
        titles = [a.text() for a in m.actions() if a.isCheckable()]
        self.assertEqual(len(titles), len(again.board.cards))
        next(a for a in m.actions() if a.text() == again.board.cards['dos'].title).setChecked(True)
        self.settle()
        self.assertTrue(again.board.cards['dos'].isVisible())
        m.actions()[-1].trigger()                                           # « Disposition d'office »
        self.settle()
        self.assertEqual(self.rects(again), start)
        menu = again.board.card_menu('pdf')
        self.assertTrue(any(a.isCheckable() and a.isChecked() for a in menu.actions()))

    def test_unreadable_or_other_version_means_the_default(self):
        ref = self.rects(self.dialog())
        for kept in ('pas du json', '[1, 2]', '{"v": 99, "masques": ["client"]}', '[' * 5000,
                     '{"v": 1, "ordre": 5, "replies": {"a": 1}, "masques": [["x"], "inconnu"], "largeurs": [1], '
                     '"hauteurs": {"pdf": "haut", "devis": 1e999}, "colonnes": {"x": 1, "3": [2]}, "fenetre": [3]}'):
            self.win.settings.setValue(KEY, kept)
            self.assertEqual(self.rects(self.dialog()), ref, kept[:40])

    def test_a_module_added_by_a_later_version_is_shown(self):
        d = self.dialog(show=False)
        state = d.board.state()
        state['ordre'] = ['pdf', 'disparu', 'client']
        self.win.settings.setValue(KEY, json.dumps(state))
        again = self.dialog(show=False)
        self.assertEqual(again.board.shown()[:2], ['pdf', 'client'])
        self.assertEqual(set(again.board.shown()), set(d.board.cards))

    def test_the_window_comes_back_at_its_size_within_the_screen(self):
        d = self.dialog()
        d.resize(1500, 800)
        self.settle()
        size, panes = d.size(), d.split.sizes()
        d.reject()
        again = self.dialog()
        self.assertEqual((again.size(), again.split.sizes()), (size, panes))
        again.reject()
        small = self.dialog(1366, 720)                                      # un écran plus petit : elle y tient
        self.assertLessEqual(small.width(), 1366)
        self.assertLessEqual(small.height() + 48, 720)
        small.reject()
        self.assertEqual(self.dialog().size(), size)                        # … sans changer celle du grand

    def test_the_bat_itself_does_not_change(self):
        info = proof.ProofInfo(client='Maison Exemple', reference='PL-204', company='Société Inventée', margin=12.0,
                               watermark=True, decimals=1)
        want = dataclasses.replace(info)
        got = self.dialog(**dataclasses.asdict(info)).result_info()
        for f in dataclasses.fields(proof.ProofInfo):
            if f.name not in ('after_pdf', 'back'):
                self.assertEqual(getattr(got, f.name), getattr(want, f.name), f.name)

        def page(i):                                     # chaque primitive, ses textes, ses couleurs, ses points
            return [re.sub(r' at 0x[0-9A-Fa-f]+', '', repr(x)) for x in proof.build(drawing(), i)]
        ref = page(want)
        self.assertGreater(len(ref[0]), 2000)
        self.assertTrue(page(got) == ref, 'la page a changé')
        for other in ({'margin': 13.0}, {'client': 'Maison Exempla'}, {'watermark': False}):    # (l'essai voit l'écart)
            self.assertFalse(page(dataclasses.replace(info, **other)) == ref, other)

    def test_a_warning_shows_even_when_its_module_does_not(self):
        back = {'on': True, 'w': 10.0, 'h': 10.0, 'trous': '2h', 'filetage': 'M3', 'pos': 'entraxe', 'x': 500.0}
        d = self.dialog(back=back)
        self.assertTrue(d.back_note.isVisible())
        self.assertFalse(d.alerts.isVisible())                              # montré dans son module : pas deux fois
        text = d.back_note.text()
        for act in (d.board.fold, lambda k: d.board.show_module(k, False)):
            act('dos')
            self.settle()
            self.assertTrue(d.alerts.isVisible())
            self.assertIn(text, d.alerts.text())
            self.assertIn(d.board.cards['dos'].title, d.alerts.text())
            self.assertFalse(d.options_scroll.isAncestorOf(d.alerts))
            d.board.show_module('dos')
            self.settle()
            self.assertFalse(d.alerts.isVisible())
        d.back_box.setChecked(False)
        d.board.show_module('dos', False)
        d.refresh()
        self.assertFalse(d.alerts.isVisible())                              # corrigé : plus rien à dire
        d.board.show_module('devis', False)
        d.checks['quote_page'].setChecked(True)                             # aucun devis : le BAT n'aura pas sa page
        with mock.patch('vectordrive.io.quote_page.quote_ready', lambda *_a: False):
            d.check_quote()
        self.assertIn(d.quote_note.text(), d.alerts.text())
        with mock.patch('vectordrive.io.quote_page.quote_ready', lambda *_a: True):
            d.check_quote()
        self.assertFalse(d.alerts.isVisible())                              # un devis réglé n'est pas une alerte

    def test_tab_follows_the_modules(self):
        d = self.dialog()
        d.activateWindow()

        def walk():
            d.edits['client'].setFocus()
            seen = []
            for _ in range(90):
                w = d.focusWidget()
                key = next((k for k, c in d.board.cards.items() if c.isAncestorOf(w)), None)
                if key is not None and (not seen or seen[-1] != key):
                    seen.append(key)
                d.focusNextPrevChild(True)
            return seen

        def wanted():
            r = [(g.x(), g.y(), k) for k, g in self.rects(d).items()]
            k = [k for _x, _y, k in sorted(r)]
            i = k.index('client')
            return k[i:] + k[:i]
        seen = walk()
        self.assertGreater(len(seen), 8)
        self.assertEqual(seen[:len(wanted())], wanted())
        d.board.move_module('pdf', 'client', 0)
        self.settle()
        self.assertEqual(walk()[:3], wanted()[:3])


class Book(Base):

    def names(self, *a, **k):
        self.assertTrue(hasattr(CL, 'search'), 'pas de recherche dans le carnet')                    # avant
        return [c['nom'] for c in CL.search(CL.load(self.book), *a, **k)]

    def fill(self):
        for n in ('Maison Exemple', 'Éditions du Lac', 'Reliure Fictive', 'Œuvre Témoin'):
            CL.add(self.book, n)
        CL.add(self.book, 'Reliure Fictive', references=['PL-204', 'ZX 9'], adresse='3 rue du Lac\nVille-Essai')

    def test_tolerant_search(self):
        self.fill()
        self.assertEqual(self.names(), ['Éditions du Lac', 'Maison Exemple', 'Œuvre Témoin', 'Reliure Fictive'])
        for asked, want in (('editions', 'Éditions du Lac'), ('LAC edi', 'Éditions du Lac'), ('œuv', 'Œuvre Témoin'),
                            ('oeuvre tem', 'Œuvre Témoin'), ('exem', 'Maison Exemple'), ('pl-204', 'Reliure Fictive'),
                            ('PL204', 'Reliure Fictive'), ('essai fict', 'Reliure Fictive'),
                            ('liure', 'Reliure Fictive')):
            self.assertEqual(self.names(asked), [want], asked)
        self.assertEqual(self.names('lac'), ['Éditions du Lac', 'Reliure Fictive'])     # par le nom d'abord
        self.assertEqual(self.names('lac introuvable'), [])
        self.assertEqual(self.names(' - '), ['Reliure Fictive'])            # un signe : ceux qui le contiennent
        self.assertEqual(self.names('&'), [])                               # … jamais tout le monde
        CL.set_favorite(self.book, 'Reliure Fictive', True)
        self.assertEqual(self.names('lac')[0], 'Éditions du Lac')           # le nom avant un favori par son adresse
        for n in ('J.P. Essai', 'Søren Straße & Cie', 'Ελλάς'):
            CL.add(self.book, n)
        for asked, want in (('jp', 'J.P. Essai'), ('soren', 'Søren Straße & Cie'), ('STRASSE', 'Søren Straße & Cie'),
                            ('&', 'Søren Straße & Cie'), ('ελλ', 'Ελλάς')):
            self.assertEqual(self.names(asked), [want], asked)

    def test_favorites_first_and_kept_in_the_book(self):
        self.fill()
        self.assertTrue(hasattr(CL, 'set_favorite'), 'pas de favoris')                              # avant
        self.assertTrue(CL.set_favorite(self.book, 'reliure fictive', True))
        self.assertEqual(self.names()[0], 'Reliure Fictive')
        self.assertEqual(self.names('', True), ['Reliure Fictive'])
        kept = CL.find(self.book, 'Reliure Fictive')
        self.assertEqual((kept['references'], kept['favori']), (['PL-204', 'ZX 9'], True))
        CL.add(self.book, 'Reliure Fictive', dos={'on': True})              # gardé à nouveau : il reste favori
        self.assertTrue(CL.find(self.book, 'Reliure Fictive')['favori'])
        self.assertTrue(CL.set_favorite(self.book, 'Reliure Fictive', False))
        self.assertNotIn('favori', CL.find(self.book, 'Reliure Fictive'))   # l'entrée redevient celle d'avant
        self.assertFalse(CL.set_favorite(self.book, 'Inconnu', True))

    def test_what_other_versions_wrote_stays(self):
        self.book.mkdir()
        f = self.book / CL.FILE
        f.write_text(json.dumps({'version': 1, 'clients': [{'nom': 'B', 'cle_inconnue': [1]}, {'logo': 'x'},
                                                           {'nom': 'A'}]}), encoding='utf-8')
        CL.set_favorite(self.book, 'A', True)
        got = json.loads(f.read_text(encoding='utf-8'))['clients']
        self.assertEqual(got, [{'nom': 'B', 'cle_inconnue': [1]}, {'logo': 'x'}, {'nom': 'A', 'favori': True}])

    def test_an_unreadable_book_is_never_rewritten(self):
        self.book.mkdir()
        f = self.book / CL.FILE
        f.write_text('{"clients": [coupé', encoding='utf-8')
        for act in (lambda: CL.set_favorite(self.book, 'A', True), lambda: CL.add(self.book, 'A')):
            with self.assertRaises(OSError):                                # avant : réécrit avec ce seul client
                act()
            self.assertEqual(f.read_text(encoding='utf-8'), '{"clients": [coupé')
        d = self.dialog(show=False)
        self.assertIn('illisible', d.client_book.item(0).text())            # avant : « carnet vide »
        d.edits['client'].setText('Client Neuf')
        self.assertFalse(d.star_client('A', True))
        self.assertEqual(d.save_client(), '')
        self.assertFalse(d.client_note.isHidden())                          # dit, sans fenêtre d'erreur
        self.assertIn('illisible', d.client_note.text())
        self.assertEqual(f.read_text(encoding='utf-8'), '{"clients": [coupé')

    def test_a_silent_share_is_not_an_empty_book(self):
        from vectordrive.core import netguard
        self.fill()
        with mock.patch.object(netguard, 'is_remote', lambda _p: True), \
                mock.patch.object(netguard, 'is_down', lambda _p: True):
            d = self.dialog(show=False)
            self.assertIn('ne répond pas', d.client_book.item(0).text())
            d.edits['client'].setText('Client Neuf')
            self.assertEqual(d.save_client(), '')                           # rien d'écrit à l'aveugle
        self.assertEqual(len(CL.load(self.book)), 4)
        self.assertEqual(d.save_client(), 'Client Neuf')                    # il répond de nouveau
        self.assertEqual(len(CL.load(self.book)), 5)

    def many(self, n=50):
        self.book.mkdir(exist_ok=True)
        (self.book / CL.FILE).write_text(json.dumps({'version': 1, 'autre': 7, 'clients': [
            {'nom': f'Client {i}', 'cle': i} for i in range(n)]}), encoding='utf-8')

    def test_no_write_loses_a_client_when_a_read_fails(self):
        real = pathlib.Path.read_bytes
        real_text = pathlib.Path.read_text
        other = self.dir / 'autre'
        CL.add(other, 'Venu Ailleurs', references=['R1'])
        for act in (lambda: CL.add(self.book, 'Neuf'), lambda: CL.remove(self.book, 'Client 3'),
                    lambda: CL.merge(other, self.book), lambda: CL.set_favorite(self.book, 'Client 5', True)):
            for bad in range(1, 9):                                         # la lecture n° `bad`, puis les suivantes
                self.many()
                count = [0]

                def failing(f, fn, *a, **k):
                    if f == self.book / CL.FILE:
                        count[0] += 1
                        if count[0] >= bad:
                            raise PermissionError(13, 'refusé')
                    return fn(f, *a, **k)
                with mock.patch.object(pathlib.Path, 'read_bytes', lambda f: failing(f, real)), \
                        mock.patch.object(pathlib.Path, 'read_text',
                                          lambda f, *a, **k: failing(f, real_text, *a, **k)), \
                        mock.patch('time.sleep'):
                    try:
                        act()
                    except OSError:
                        pass
                names = {c['nom'] for c in CL.load(self.book)}
                self.assertGreaterEqual(len(names | {'Client 3'}), 50, bad)
                self.assertTrue({f'Client {i}' for i in range(50)} - {'Client 3'} <= names)
        self.assertEqual({f.name for f in self.book.iterdir()}, {CL.FILE, CL.COPY})         # ni provisoire ni verrou
        with self.assertRaises(OSError):                                    # le filet : un client qui manquerait
            CL.change(self.book, lambda clients: clients.clear() or True)
        self.assertGreaterEqual(len(CL.load(self.book)), 49)

    def test_a_slow_star_never_erases_what_was_kept_meanwhile(self):
        from vectordrive.core import netguard
        self.many(5)
        d = self.dialog()
        real, slow = CL._save, threading.Event()

        def late(*a):
            if threading.current_thread() is not threading.main_thread():
                slow.wait(5)
            return real(*a)
        with mock.patch.object(netguard, 'is_remote', lambda _p: True), mock.patch.object(CL, '_save', late), \
                mock.patch.object(CL, 'WAIT', 0.1):
            self.assertFalse(d.star_client('Client 1', True))               # pas encore écrite…
            self.assertIn('en cours', d.client_note.text())                 # … et c'est ce qui est dit
            d.edits['client'].setText('Client Neuf')
            d.save_client()
            slow.set()
            self.wait(lambda: not d.client_note.isVisible())
            self.wait(lambda: d.client_book.row_of('Client Neuf') > 0)      # écrit à la suite de l'étoile
        got = {c['nom']: c for c in CL.load(self.book)}
        self.assertEqual(set(got), {f'Client {i}' for i in range(5)} | {'Client Neuf'})      # avant : Neuf effacé
        self.assertTrue(got['Client 1']['favori'])
        self.assertTrue(d.client_book.is_star(d.client_book.row_of('Client 1')))
        self.assertGreater(d.client_book.row_of('Client Neuf'), 0)

    def test_another_computer_writing_at_the_same_time(self):
        self.many(3)
        f, real, turns = self.book / CL.FILE, CL._read, []

        def other(where):                                                   # entre la relecture et le remplacement,
            got = real(where)                                               # l'autre poste garde un client
            if len(turns) < 3:
                turns.append(1)
                data = json.loads(f.read_text(encoding='utf-8'))
                data['clients'].append({'nom': f'Autre poste {len(turns)}'})
                f.write_text(json.dumps(data), encoding='utf-8')
            return got
        with mock.patch.object(CL, '_read', other):
            CL.add(self.book, 'Ici')
        data = json.loads(f.read_text(encoding='utf-8'))
        self.assertEqual([c['nom'] for c in data['clients']], [f'Client {i}' for i in range(3)]
                         + [f'Autre poste {i}' for i in (1, 2, 3)] + ['Ici'])
        self.assertEqual(data['autre'], 7)
        jobs = [threading.Thread(target=CL.add, args=(self.book, f'Fil {i}')) for i in range(12)]
        for j in jobs:
            j.start()
        for j in jobs:
            j.join()
        self.assertEqual(len(CL.load(self.book)), 19)

    def put(self, clients):
        self.book.mkdir(exist_ok=True)
        (self.book / CL.FILE).write_text(json.dumps({'version': 1, 'clients': clients}), encoding='utf-8')

    def test_a_logo_changes_only_with_the_book(self):
        pic = self.dir / 'l.png'
        pic.write_bytes(b'ancien')
        CL.add(self.book, 'A', str(pic))
        mine = self.book / 'logos' / 'A.png'
        pic.write_bytes(b'nouveau')
        with mock.patch.object(CL, '_save', side_effect=OSError('disque plein')), self.assertRaises(OSError):
            CL.add(self.book, 'A', str(pic))
        self.assertEqual(mine.read_bytes(), b'ancien')                      # refusé : avant, déjà remplacé
        with mock.patch.object(CL, '_save', side_effect=OSError('disque plein')), self.assertRaises(OSError):
            CL.add(self.book, 'B', str(pic))
        self.assertEqual([f.name for f in (self.book / 'logos').iterdir()], ['A.png'])       # rien laissé là
        CL.add(self.book, 'A', str(pic))
        self.assertEqual(mine.read_bytes(), b'nouveau')                     # même nom : un BAT d'avant le retrouve
        real, held = CL._drop_logos, []

        def drop(*a):
            held.append((self.book / 'clients.json.verrou').exists())
            return real(*a)
        with mock.patch.object(CL, '_drop_logos', drop):
            CL.remove(self.book, 'A')
        self.assertEqual((held, mine.exists()), ([True], False))            # effacé encore sous le verrou
        (self.book / 'logos' / 'C.png').write_bytes(b'a un autre')
        self.assertEqual(CL.add(self.book, 'C', str(pic))['logo'], 'logos/C_2.png')     # jamais sur celui d'un autre

    def test_a_backup_of_the_last_good_book(self):
        self.many(6)
        CL.add(self.book, 'Neuf')
        copy = self.book / CL.COPY
        self.assertEqual(CL._count(copy), 7)
        CL.remove(self.book, 'Client 0')                                    # un de moins : suivi
        self.assertEqual(CL._count(copy), 6)
        self.put([{'nom': 'Seul'}])                                         # vidé par un autre programme…
        CL.add(self.book, 'Encore')
        self.assertEqual(CL._count(copy), 6)                                # … la copie reste
        for bad in (b'', b'{"clients": [coup'):
            (self.book / CL.FILE).write_bytes(bad)
            self.assertEqual(CL.rescue(self.book), 6)
            d = self.dialog()
            self.assertTrue(d.client_rescue.isVisible())
            self.assertIn('6', d.client_rescue.text())
            d.restore_book(lambda q: False)
            self.assertEqual((self.book / CL.FILE).read_bytes(), bad)
            d.restore_book(lambda q: True)
            self.assertFalse(d.client_rescue.isVisible())
            self.assertEqual((len(self.listed(d)), len(CL.load(self.book)), CL.rescue(self.book)), (6, 6, 0))
        kept = [f for f in self.book.iterdir() if 'abime' in f.name]
        self.assertEqual([f.read_bytes() for f in kept], [bad])             # l'abîmé gardé (le vide, non)
        self.assertEqual(CL.restore(self.book), 0)                          # lisible : jamais remplacé

    def test_bom_read_only_and_leftovers(self):
        self.book.mkdir()
        f = self.book / CL.FILE
        f.write_bytes(b'\xef\xbb\xbf{"clients": [{"nom": "A"}]}')
        CL.add(self.book, 'B')
        self.assertEqual(len(CL.load(self.book)), 2)
        old, new, other = (self.book / n for n in ('clients.json.12-0123abcd.tmp', 'clients.json.13-0123abcd.tmp',
                                                   'clients.json.tmp'))
        for p in (old, new, other):
            p.write_bytes(b'{')
        day = time.time() - 90000
        for p in (old, other):
            os.utime(p, (day, day))
        CL._SWEPT.clear()
        CL.add(self.book, 'C')
        self.assertEqual([p.exists() for p in (old, new, other)], [False, True, True])       # les nôtres, vieux
        os.chmod(f, stat.S_IREAD)
        try:
            with self.assertRaises(OSError) as got:
                CL.add(self.book, 'D')
        finally:
            os.chmod(f, stat.S_IWRITE | stat.S_IREAD)
        self.assertIn('lecture seule', str(got.exception))
        self.assertEqual(len(CL.load(self.book)), 3)

    def test_a_merge_brings_the_favorites_and_the_references_stay_few(self):
        there = self.dir / 'autre'
        CL.add(self.book, 'A', adresse='ici')
        CL.add(there, 'a', adresse='ailleurs')
        CL.set_favorite(there, 'A', True)
        got = CL.merge(there, self.book)
        self.assertEqual((got.added, got.kept, got.failed), ([], 1, []))
        self.assertEqual(CL.load(self.book), [{'nom': 'A', 'adresse': 'ici', 'favori': True}])
        for i in range(30):
            CL.add(self.book, 'A', references=[f'R{i}'])
        refs = CL.find(self.book, 'A')['references']
        self.assertEqual((refs[:2], len(refs)), (['R29', 'R28'], CL.REFS_MAX))
        self.assertLess(CL.REFS_MAX, 11)

    def test_remove_names_the_client_shown_and_asks(self):
        self.fill()
        d = self.dialog()
        d.edits['client'].setText('reliure fictive')                        # tapé : c'est lui que la liste montre
        self.assertEqual(d.client_book.currentData(), 'Reliure Fictive')
        asked = []
        d.ask_remove_client(lambda q: asked.append(q))                      # non
        self.assertEqual(len(CL.load(self.book)), 4)
        self.assertIn('« Reliure Fictive »', asked[0])
        d.edits['client'].setText('Un Inconnu')
        self.assertFalse(d.client_del.isEnabled())                          # plus montré : rien à retirer
        d.edits['client'].setText('Maison Exemple')
        d.ask_remove_client(lambda q: True)
        self.assertEqual(self.names(), ['Éditions du Lac', 'Œuvre Témoin', 'Reliure Fictive'])

    def listed(self, d):
        b = d.client_book
        return [b.itemData(k) for k in range(1, b.count())]

    def test_the_search_bar_of_the_window(self):
        self.fill()
        d = self.dialog()
        self.assertEqual(len(self.listed(d)), 4)
        QTest.keyClicks(d.client_search, 'pl 2')
        self.assertEqual(len(self.listed(d)), 4)                            # pas à chaque touche…
        self.wait(lambda: self.listed(d) == ['Reliure Fictive'])            # … un instant après la dernière
        QTest.keyClicks(d.client_search, '0')
        QTest.keyClick(d.client_search, Qt.Key.Key_Return)                  # le premier trouvé est choisi…
        self.assertEqual(d.edits['client'].text(), 'Reliure Fictive')
        self.assertTrue(d.isVisible())                                      # … sans valider la fenêtre
        QTest.keyClick(d.client_search, Qt.Key.Key_Escape)
        self.assertTrue(d.isVisible())
        self.assertEqual((d.client_search.text(), len(self.listed(d))), ('', 4))
        self.assertEqual(d.client_book.currentData(), 'Reliure Fictive')    # il reste choisi
        d.client_search.setText('introuvable')
        d.client_search.flush()
        self.assertEqual(self.listed(d), [])
        self.assertFalse(d.client_del.isEnabled())                          # rien de montré : rien à retirer
        self.assertFalse(d.client_book.item(0).isHidden())
        d.edits['client'].setText('Client Neuf')
        d.edits['reference'].setText('AB-77')
        d.save_client()                                                     # gardé : montré, la recherche effacée
        self.assertEqual((d.client_search.text(), d.client_book.currentData()), ('', 'Client Neuf'))
        self.assertEqual(self.names('ab77'), ['Client Neuf'])               # retrouvé par sa référence

    def test_the_star_and_the_favorites_filter(self):
        self.fill()
        d = self.dialog()
        b = d.client_book
        row = b.visualItemRect(b.item(b.findData('Reliure Fictive')))
        QTest.mouseClick(b.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(row.left() + 9, row.center().y()))
        self.assertEqual(d.edits['client'].text(), '')                      # l'étoile ne choisit pas le client
        self.assertEqual(self.listed(d)[0], 'Reliure Fictive')              # … elle le met en tête
        self.assertTrue(b.is_star(b.findData('Reliure Fictive')))
        self.assertTrue(CL.find(self.book, 'Reliure Fictive')['favori'])
        d.client_stars.setChecked(True)
        self.assertEqual(self.listed(d), ['Reliure Fictive'])
        row = b.visualItemRect(b.item(1))
        QTest.mouseClick(b.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(row.left() + 60, row.center().y()))
        self.assertEqual(d.edits['client'].text(), 'Reliure Fictive')       # son nom, si
        again = self.dialog()
        self.assertEqual(self.listed(again)[0], 'Reliure Fictive')


#: un poste : son horloge décalée de argv[3] s ; il garde argv[4] clients, ou inscrit autant de demandes au journal.
#: « ancien » : le verrou du journal de la version 1.235.0, recopié
POST = r"""
import os, sys, time
from vectordrive.io import clients as CL, mail_log as ML
kind, where, skew, n, me = sys.argv[1], sys.argv[2], float(sys.argv[3]), int(sys.argv[4]), sys.argv[5]
real = time.time
class Clock:
    def __getattr__(self, k): return getattr(time, k)
    def time(self): return real() + skew
if skew:
    ML.time = Clock()
def old_lock(path, wait, clock=time.monotonic, sleep=time.sleep):
    lock, end = path + '.verrou', clock() + wait
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except (FileExistsError, PermissionError):
            try:
                if time.time() - os.path.getmtime(lock) > 30:
                    os.remove(lock)
                    continue
            except OSError:
                pass
            if clock() >= end:
                return None
            sleep(0.05)
            continue
        os.write(fd, b'ANCIEN 12\n')
        os.close(fd)
        return lock
CL.LOCK_WAIT = 60                   # poste d'essais charge : 3 s ne suffisent pas toujours
for i in range(n):
    if kind == 'carnet':
        CL.add(where, f'{me}-{i}')
    elif kind == 'journal':
        assert ML.append(where, {'id': f'{me}-{i}'}, wait=30)
    else:
        lock = old_lock(where, 30)
        with open(where, 'r+b' if os.path.exists(where) else 'wb') as f:
            end = f.seek(0, 2)
            time.sleep(0.002)
            f.seek(end)
            f.write(b'{"id": "%s-%d"}\n' % (me.encode(), i))
        os.remove(lock)
"""


class Posts(Base):
    """Plusieurs postes, leurs horloges, leurs verrous."""

    def setUp(self):
        super().setUp()
        from vectordrive.io import mail_log
        self.ML = mail_log
        self.assertTrue(hasattr(mail_log, 'Held'), 'verrou jugé sur la date du serveur')             # avant
        self.book.mkdir()
        self.lock = self.book / 'clients.json.verrou'

    def run_posts(self, *posts):
        root = pathlib.Path(CL.__file__).resolve().parents[2]
        ps = [subprocess.Popen([sys.executable, '-c', POST, *map(str, p), f'p{k}'], cwd=root, stderr=subprocess.PIPE)
              for k, p in enumerate(posts)]
        for p in ps:
            err = p.communicate(timeout=90)[1]
            self.assertEqual(p.returncode, 0, err.decode('utf-8', 'replace')[-600:])
        self.assertEqual([f.name for f in self.book.iterdir() if 'verrou' in f.name or f.suffix == '.tmp'], [])

    def test_computers_whose_clocks_differ(self):
        self.run_posts(*[('carnet', self.book, skew, 25) for skew in (120, 0, -3600)])
        self.assertEqual({c['nom'] for c in CL.load(self.book)}, {f'p{k}-{i}' for k in range(3) for i in range(25)})

    def test_a_computer_still_in_1_235_0(self):
        path = self.book / 'journal.jsonl'
        self.run_posts(('journal', path, 0, 40), ('ancien', path, 0, 40), ('journal', path, 120, 40))
        self.assertEqual({e['id'] for e in self.ML.read(path)}, {f'p{k}-{i}' for k in range(3) for i in range(40)})
        self.assertEqual(len(path.read_bytes().splitlines()), 120)

    def test_the_date_of_a_lock_says_nothing(self):
        for age in (120, 86400, -3600):                                     # daté d'hier, ou d'une heure plus tard
            self.lock.write_text('autre poste')
            os.utime(self.lock, (time.time() - age,) * 2)
            self.assertIsNone(self.ML._lock(str(self.book / CL.FILE), 0.1))
            self.assertTrue(self.lock.exists(), age)
            with mock.patch.object(self.ML, 'STALE', 0.5):                  # resté le même : poste arrêté, repris
                CL.add(self.book, f'A{age}')
            self.assertFalse(self.lock.exists())
        self.assertEqual(len(CL.load(self.book)), 3)

    def test_a_lock_that_changes_is_alive(self):
        now = [0.0]
        for k in range(8):                                                  # pris et rendu sans cesse par d'autres
            self.lock.write_text(f'poste {k}')
            os.utime(self.lock, (1e9 + k, 1e9 + k))
            for _ in range(3):
                now[0] += 9
                self.assertFalse(self.ML._stuck(str(self.lock), lambda: now[0]))
        self.assertFalse(self.ML._stuck(str(self.lock), lambda: now[0] + 20))
        self.assertTrue(self.ML._stuck(str(self.lock), lambda: now[0] + 40))
        self.lock.write_text('un autre, à l’instant')                       # repris par un autre poste entre-temps
        self.ML._WATCH[str(self.lock)] = [None, b'poste 7', 0]
        self.ML._take_over(str(self.lock))
        self.assertEqual(self.lock.read_text(), 'un autre, à l’instant')    # remis : il est vivant
        self.assertEqual([f.name for f in self.book.iterdir()], [self.lock.name])

    def test_only_its_own_lock_is_released(self):
        got = self.ML._lock(str(self.book / CL.FILE), 0)
        self.lock.write_text('un autre')                                    # poste endormi : un autre l'a repris
        self.ML._release(got)
        self.assertEqual(self.lock.read_text(), 'un autre')
        self.lock.unlink()
        real, turns = CL._read, []

        def stolen(where):                                                  # perdu juste avant le remplacement
            if not turns:
                turns.append(1)
                self.lock.unlink()
            return real(where)
        with mock.patch.object(CL, '_read', stolen):
            CL.add(self.book, 'A')
        self.assertEqual(([c['nom'] for c in CL.load(self.book)], self.lock.exists()), (['A'], False))


class AfterPdf(Base):

    def setUp(self):
        super().setUp()
        self.assertTrue(hasattr(RV, 'after_pdf'), 'un PDF écrit n’est pas ouvert')                   # avant
        self.pdf = self.dir / 'essai.pdf'
        self.pdf.write_bytes(b'%PDF-1.4\n')
        self.seen = []
        for name in ('launch', 'reveal'):
            m = mock.patch.object(RV, name, side_effect=lambda p, n=name: self.seen.append((n, str(p))) or True)
            m.start()
            self.addCleanup(m.stop)

    def test_the_three_states_of_f10(self):
        st, p = self.win.settings, str(self.pdf)
        self.assertEqual(RV.after_pdf(p, st), 'ouvrir')                     # d'office
        self.assertEqual(RV.after_pdf(p), 'ouvrir')                         # sans réglages sous la main (plugin)
        st.setValue(RV.AFTER_PDF, 'dossier')
        self.assertEqual(RV.after_pdf(p, st), 'dossier')
        st.setValue(RV.AFTER_PDF, 'rien')
        self.assertEqual(RV.after_pdf(p, st), '')
        self.assertEqual(self.seen, [('launch', p), ('launch', p), ('reveal', p)])
        self.assertEqual(RV.after_pdf(p, st, 'ouvrir'), 'ouvrir')           # le choix de l'appelant prime
        from vectordrive.ui.options import BY_KEY, default_of
        o = BY_KEY[RV.AFTER_PDF]
        self.assertEqual(([v for v, _t in o.choices], default_of(o)), (list(RV.AFTER_MODES), 'ouvrir'))

    def test_a_failure_never_comes_out(self):
        for bad in (mock.Mock(side_effect=OSError('refusé')), mock.Mock(side_effect=RuntimeError), lambda _p: False):
            with mock.patch.object(RV, 'launch', bad), mock.patch.object(RV, 'reveal', bad):
                self.assertEqual((RV.after_pdf(self.pdf), RV.after_pdf(self.pdf, mode='dossier')),
                                 ('echec', 'echec'))
        self.assertEqual(RV.after_pdf(self.dir / 'absent.pdf'), 'echec')
        self.assertEqual((RV.after_pdf(self.pdf, mode='rien'), self.seen), ('', []))

    def test_a_silent_share_is_not_waited_for(self):
        from vectordrive.core import netguard
        apart = []
        with mock.patch.object(netguard, 'is_remote', lambda _p: True), \
                mock.patch.object(netguard, 'is_down', lambda _p: True), \
                mock.patch.object(RV, 'launch_apart', lambda p: apart.append(str(p)) or True):
            self.assertEqual(RV.after_pdf(self.pdf), 'ouvrir')
            self.assertEqual(RV.after_pdf(self.pdf, mode='dossier'), 'dossier')
        self.assertEqual((apart, self.seen), ([str(self.pdf)], [('reveal', str(self.pdf))]))     # jamais `launch` ici

    def test_the_folder_box_ticked_before_is_kept(self):
        from vectordrive.ui import batdialog as BD
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.close)
        w.modified = False
        st, shown = w.settings, []
        for k in (RV.AFTER_PDF, 'bat/open_folder'):
            self.addCleanup(st.remove, k)

        def bat():
            with mock.patch.object(BD.BatDialog, 'exec', lambda d: shown.append(d.after_pdf.currentData()) or 1):
                return w._proof_info()
        for ticked, f10, want in ((True, None, 'dossier'), ('true', None, 'dossier'), (False, None, 'ouvrir'),
                                  (True, 'rien', 'rien'), (None, None, 'ouvrir')):
            st.remove(RV.AFTER_PDF)
            st.remove('bat/open_folder')
            if ticked is not None:
                st.setValue('bat/open_folder', ticked)
            if f10:
                st.setValue(RV.AFTER_PDF, f10)
            self.assertEqual(bat().after_pdf, want, (ticked, f10))
            self.assertEqual((shown[-1], st.value(RV.AFTER_PDF)), (want, want))
        st.setValue('bat/open_folder', True)
        st.remove(RV.AFTER_PDF)
        bat()
        st.remove(RV.AFTER_PDF)                                             # remis d'office dans F10 : il le reste
        self.assertEqual(bat().after_pdf, 'ouvrir')
        with mock.patch.object(RV, 'launch', lambda _p: False):             # pas ouvert : dit
            w.canvas.doc.add(Shape(path=geom.Path([geom.circle((0, 0), 12)])))
            self.assertTrue(w.write_proof(str(self.dir / 'bat.pdf'), proof.ProofInfo()))
        self.assertIn('pas ouvert', w.statusBar().currentMessage())

    def test_the_window_shows_and_gives_the_choice(self):
        d = self.dialog(show=False, after_pdf='rien')
        self.assertEqual(d.after_pdf.currentData(), 'rien')
        d.after_pdf.setCurrentIndex(d.after_pdf.findData('dossier'))
        self.assertEqual(d.result_info().after_pdf, 'dossier')
        self.assertNotIn('after_pdf', proof.preset_of(d.result_info()))     # un préréglage ne le change pas
        d.load_layout({'open_folder': True, 'page': 'A3'})                  # … même gardé par une version d'avant
        self.assertEqual((d.page.currentData(), d.after_pdf.currentData()), ('A3', 'dossier'))

    def test_the_page_of_the_quote(self):
        from vectordrive.ui.quote_page_dialog import open_quote_page
        dlg = open_quote_page(None, None, self.win.settings, exec_dialog=False)
        self.addCleanup(dlg.close)
        out = str(self.dir / 'devis.pdf')
        self.assertEqual(dlg.write_pdf(out), out)
        self.assertEqual(self.seen, [('launch', out)])
        os.chmod(out, 0o444)                                                # pris par le lecteur de PDF
        self.addCleanup(os.chmod, out, 0o666)
        kept, asked = pathlib.Path(out).read_bytes(), []
        self.assertEqual(dlg.write_pdf(out, ask=lambda q, alt: asked.append(alt.name)), '')               # non
        second = str(self.dir / 'devis (2).pdf')
        self.assertEqual(dlg.write_pdf(out, ask=lambda q, alt: asked.append(alt.name) or True), second)
        self.assertEqual((asked, self.seen[1:]), (['devis (2).pdf'] * 2, [('launch', second)]))
        self.assertEqual(pathlib.Path(out).read_bytes(), kept)
        with mock.patch.object(RV, 'launch', lambda _p: False):
            dlg.write_pdf(str(self.dir / 'autre.pdf'))
        self.assertIn('pas ouvert', dlg.note.text())

    def test_the_bat_of_the_main_window(self):
        from vectordrive.ui.mainwin.export import ExportMixin
        from vectordrive.ui import mailcraft_dialog as MD
        win = types.SimpleNamespace(_remember_dir=lambda *_a: None, settings=self.win.settings, path=None,
                                    canvas=types.SimpleNamespace(doc=drawing(), selection=[]),
                                    statusBar=lambda: types.SimpleNamespace(showMessage=lambda *_a: None),
                                    _last_dir=lambda _k: str(self.dir), _proof_info=lambda: proof.ProofInfo())
        win.write_proof = lambda *a, **k: ExportMixin.write_proof(win, *a, **k)
        out = str(self.dir / 'bat.pdf')
        with mock.patch('vectordrive.ui.progress.run', side_effect=lambda _w, _t, fn, *a, **k: fn(*a, **k)):
            for info, want in ((proof.ProofInfo(), [('launch', out)]), (proof.ProofInfo(after_pdf='rien'), []),
                               (proof.ProofInfo(after_pdf='dossier'), [('reveal', out)]),
                               (proof.ProofInfo(open_folder=True), [('reveal', out)])):
                self.seen.clear()
                self.assertEqual(win.write_proof(out, info), out)
                self.assertEqual(self.seen, want, info.after_pdf)
            self.seen.clear()
            self.assertTrue(os.path.isfile(MD.make_bat(win)))               # joint à un mail : rien ne passe devant
            self.assertEqual(self.seen, [])


if __name__ == '__main__':
    unittest.main()
