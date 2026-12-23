"""Round rdate (demande du 22/12) : « la date-auto (qui est dans VDlibre_Texte bouton configurable via click droit
dessus) » — le bouton « Date auto », ses réglages retenus, sa taille refaite à chaque date ; une plaque préparée lundi et
gravée mercredi : la date de mercredi dans le programme écrit, et la fenêtre d'écriture le dit."""
import datetime
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rdate.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication, QToolButton  # noqa: E402

from tests import _posts  # noqa: E402
from vectordrive.core import text as TX  # noqa: E402
from vectordrive.core import variables as V  # noqa: E402
from vectordrive.core.document import Document, Text  # noqa: E402

app = QApplication.instance() or QApplication([])
MONDAY = datetime.datetime(2026, 1, 11, 9, 0)            # 11/01/26 : la date la plus étroite
WEDNESDAY = datetime.datetime(2026, 12, 28, 15, 30)      # 28/12/26 : bien plus large
FONT = 'VD Géo'


def stamp():
    try:
        from vectordrive.ui import datestamp
    except ImportError:
        raise AssertionError('avant : pas de bouton Date auto') from None
    return datestamp


class Clock:
    """L'heure du programme : `with Clock(MONDAY):`."""

    def __init__(self, when):
        class Fixed(datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                return when
        self.patch = mock.patch.object(V.datetime, 'datetime', Fixed)

    def __enter__(self):
        self.patch.start()

    def __exit__(self, *_):
        self.patch.stop()


def size_of(t):
    b = t.bbox()
    return b[2] - b[0], b[3] - b[1]


class Stamp(unittest.TestCase):
    def values(self, **kw):
        return {**stamp().DEFAULTS, 'font': FONT, **kw}

    def test_formats(self):
        DS = stamp()
        got = [DS.sample(f, WEDNESDAY) for _n, f in DS.FORMATS]
        self.assertEqual(got, ['261228', '28/12/26', '28/12/2026', '2026-12-28', '28.12.26', '12/2026', '2026',
                               '28/12/26 15:30'])
        self.assertFalse(DS.valid_format('dd|MM') or DS.valid_format('  ') or DS.valid_format('dd\nMM'))

    def test_height(self):
        t = stamp().build(self.values(size=4.0), 'Arial', (10.0, 20.0), 3, MONDAY)
        self.assertEqual((t.text, t.extra['template'], t.size, t.tool), ('260111', '|Date yyMMdd|', 4.0, 3))
        b = t.bbox()
        self.assertAlmostEqual((b[0] + b[2]) / 2, 10.0, 6)
        self.assertAlmostEqual((b[1] + b[3]) / 2, 20.0, 6)
        self.assertNotIn('fit', t.extra)

    def test_width_kept_at_every_date(self):
        d = Document()
        t = stamp().build(self.values(format='dd/MM/yy', fit='width', width=25.0), 'Arial', now=MONDAY)
        d.add(t)
        before = t.size
        self.assertAlmostEqual(size_of(t)[0], 25.0, 5)
        self.assertEqual(V.refresh_dates(d, WEDNESDAY), [t])
        self.assertEqual(t.text, '28/12/26')
        self.assertAlmostEqual(size_of(t)[0], 25.0, 5)
        self.assertNotAlmostEqual(t.size, before, 2)
        self.assertEqual((t.spacing, t.width_ratio), (0.0, 1.0))                 # proportions gardées

    def test_box(self):
        for w, h in ((30.0, 3.0), (10.0, 20.0)):
            t = stamp().build(self.values(fit='box', width=w, size=h), 'Arial', now=WEDNESDAY)
            gw, gh = size_of(t)
            self.assertLessEqual(gw, w + 1e-5)
            self.assertLessEqual(gh, h + 1e-5)
            self.assertTrue(abs(gw - w) < 1e-5 or abs(gh - h) < 1e-5)

    def test_height_changed_by_hand_wins(self):
        t = stamp().build(self.values(fit='width'), 'Arial', now=MONDAY)
        t.size = 2.0
        t.outline = TX.outline_for(t)
        self.assertEqual(t.size, 2.0)
        self.assertNotIn('fit', t.extra)

    def test_saved_file_keeps_it(self):
        from vectordrive.io import native
        d = Document()
        d.add(stamp().build(self.values(fit='width', width=25.0), 'Arial', now=MONDAY))
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / 'date.vdz'
            native.write(d, str(p))
            back = native.read(str(p))
        t = next(back.iter_leaves())
        self.assertEqual(V.refresh_dates(back, WEDNESDAY), [t])
        self.assertEqual(t.text, '261228')
        self.assertAlmostEqual(size_of(t)[0], 25.0, 5)

    def test_unreadable_font_never_half_done(self):
        """Police illisible : avant, le texte prenait la date neuve et gardait le dessin de l'ancienne."""
        d = Document()
        t = Text(text='11/01/26', font=FONT, size=5.0, extra={'template': '|Date dd/MM/yy|'})
        t.outline = TX.outline_for(t)
        d.add(t)
        with mock.patch.object(TX, 'outline_for', side_effect=OSError('partage muet')):
            self.assertEqual(V.refresh_dates(d, WEDNESDAY), [])
            self.assertEqual(t.text, '11/01/26')
            self.assertEqual(V.unreadable_dates(d, WEDNESDAY), [t])


class Window(unittest.TestCase):
    KEY = 'essai_rdate'

    @staticmethod
    def post(toolpaths, setup, *, stem='programme', **_kw):
        from vectordrive.cam.post import PostResult
        text = '\n'.join(f'{m.kind} X{m.x:.4f} Y{m.y:.4f} Z{m.z:.4f}' for tp in toolpaths for m in tp.moves) + '\n'
        return PostResult(text, [], '.nc', 'cp1252', [(stem + '.nc', text)])

    def setUp(self):
        from vectordrive.ui.main_window import MainWindow
        cm = _posts.registered(self.KEY, self.post)
        cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        self.w = MainWindow()
        self.addCleanup(self.close)

    def close(self):
        for k in ('texte/date_auto', 'fao/dates'):
            self.w.settings.remove(k)
        self.w.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def button(self):
        self.assertIn('date_auto', self.w.A, 'avant : pas de bouton Date auto')
        act = self.w.A['date_auto']
        got = [b for b in self.w.ribbon.findChildren(QToolButton) if b.defaultAction() is act]
        self.assertTrue(got)
        return got[0]

    def test_button_places_the_date(self):
        self.button()
        self.w.date_settings({'font': FONT, 'format': 'dd/MM/yyyy'})
        with Clock(MONDAY):
            self.w.A['date_auto'].trigger()
            self.w.A['date_auto'].trigger()
        a, b = [t for t in self.w.canvas.doc.iter_leaves()]
        self.assertEqual((a.text, a.font, a.extra['template']), ('11/01/2026', FONT, '|Date dd/MM/yyyy|'))
        self.assertLess(b.bbox()[3], a.bbox()[1])                                # la seconde dessous, pas dessus
        self.assertEqual(self.w.canvas.selection, [b])
        self.w.undo()
        self.assertEqual(len(list(self.w.canvas.doc.iter_leaves())), 1)

    def test_right_click_settings_first(self):
        b = self.button()
        args = self.w._button_menu_args(b)
        self.assertIsNotNone(args['settings'])
        m = self.w._ribbon_button_menu(b, None, exec_menu=False, **args)
        texts = [a.text() for a in m.actions() if a.text()]
        self.assertIn('Date auto', texts[0])
        self.assertGreater(len(texts), 2)                                        # favoris, taille… toujours là
        m.deleteLater()

    def test_dialog_and_memory(self):
        DS = stamp()
        dlg = self.w.date_settings(exec_dialog=False)
        self.addCleanup(dlg.deleteLater)
        self.assertEqual(dlg.values(), DS.DEFAULTS)
        dlg.format.setCurrentIndex(dlg.format.count() - 1)
        dlg.free.setText('dd|')
        self.assertFalse(dlg.ok.isEnabled())
        dlg.free.setText('MMMM yyyy')
        dlg.same_font.setChecked(False)
        dlg.font_box.setEditText(FONT)
        dlg.fit.setCurrentIndex(dlg.fit.findData('width'))
        dlg.width_mm.setValue(42.0)
        self.assertTrue(dlg.ok.isEnabled() and dlg.width_mm.isEnabled())
        self.assertFalse(dlg.size.isEnabled())
        self.assertIn('42.00', dlg.note.text())
        want = {'format': 'MMMM yyyy', 'font': FONT, 'fit': 'width', 'size': 5.0, 'width': 42.0}
        self.assertEqual(dlg.values(), want)
        DS.save(self.w.settings, dlg.values())
        self.assertEqual(DS.load(self.w.settings), want)
        for bad in ('pas du json', '[1]', json.dumps({'format': '|', 'fit': 'x', 'size': -1})):
            self.w.settings.setValue(DS.KEY, bad)
            self.assertEqual(DS.load(self.w.settings), DS.DEFAULTS)

    def plate(self):
        """Une plaque datée préparée lundi, ses parcours calculés."""
        from vectordrive.cam import model
        from vectordrive.core.document import Plate
        p, doc = self.w.cam_panel, self.w.canvas.doc
        doc.plate = Plate(width=120.0, height=80.0)
        t = Text(text='', font=FONT, size=5.0, extra={'template': '|Date dd/MM/yy|'})
        t.text = V.render(t.extra['template'], {}, MONDAY)
        t.outline = TX.outline_for(t)
        doc.add(t)
        s = p.setup()
        tool = model.CamTool(name='Pointe', diameter=0.5, number=1, cut_length=7, step_down=1.0, spindle=20000)
        s.tools, s.post = [tool], self.KEY
        s.operations = [model.Operation(name='Date', kind='gravure', tool_id=tool.id, items=[t.id], depth=0.2)]
        p._fill_posts()
        p.save(s)
        with Clock(MONDAY):
            p.compute()
        return p, t

    def program(self, p, when):
        from vectordrive.ui import progress, write_window as WW
        x = WW.WriteWindow(p, WW.Program(p))
        progress.HOSTS.append(x)
        try:
            with Clock(when):
                x.prepare()
                notes = list(x.job.notes)
                text = x.job.payload.probe.files[0][1]
                x.prepare()                                                      # « Recalculer » : toujours dit
                self.assertEqual(notes, x.job.notes)
            return text, notes
        finally:
            progress.HOSTS.remove(x)
            x.deleteLater()

    def test_prepared_monday_written_wednesday(self):
        p, t = self.plate()
        monday, notes = self.program(p, MONDAY)
        self.assertEqual(notes, ['Date écrite : 11/01/26 (1 texte(s))'])
        wednesday, notes = self.program(p, WEDNESDAY)
        self.assertEqual(self.w.canvas.doc.layers[0].items[0].text, '28/12/26')
        self.assertNotEqual(monday, wednesday)
        self.assertEqual(notes[1:], ['Date écrite : 28/12/26 (1 texte(s))'])
        self.assertIn('« 11/01/26 » → « 28/12/26 »', notes[0])

    def test_dates_turned_off_is_said(self):
        p, t = self.plate()
        monday, _n = self.program(p, MONDAY)
        self.w.settings.setValue('fao/dates', False)
        wednesday, notes = self.program(p, WEDNESDAY)
        self.assertEqual(monday, wednesday)
        self.assertEqual(notes[1:], ['Date écrite : 11/01/26 (1 texte(s))'])
        self.assertIn('« 11/01/26 »', notes[0])


if __name__ == '__main__':
    unittest.main()
