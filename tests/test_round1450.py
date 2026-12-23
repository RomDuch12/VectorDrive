"""Round ddate2 : une série porte la date du jour de gravure (numéros et noms figés), la fenêtre d'écriture dit la date
écrite, et le format d'un plugin peut ajouter ses opérations au dessin où son fichier est importé."""
import datetime
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive import plugins  # noqa: E402
from vectordrive.cam import model  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core import multicopy as MC  # noqa: E402
from vectordrive.core import variables as V  # noqa: E402
from vectordrive.core.document import Document, Plate, Shape, Text  # noqa: E402
from vectordrive.ui.main_window import MainWindow  # noqa: E402

LUNDI = datetime.datetime(2026, 10, 12, 9, 0)
MERCREDI = datetime.datetime(2026, 10, 14, 15, 30)


def dessin(modele='N° |Num| du |Date dd/MM/yy|', lignes=('A12', 'B07', 'C03')):
    d = Document()
    d.plate = Plate(width=300, height=200)
    t = Text(text=modele, font='Arial', size=4.0)
    d.add(t)
    table = V.VarTable()
    table.add_variable('Num', list(lignes))
    V.store(d, table)
    V.apply_row(d, 0, now=LUNDI)
    return d, t


class Fige(unittest.TestCase):
    def produit(self, modele, lignes):
        d, t = dessin(modele, lignes)
        groups, _lay = V.produce([t], V.table_of(d), now=LUNDI)
        for g in groups:
            d.add(g)
        return d, [g.children[0] for g in groups]

    def test_numeros_figes_date_vivante(self):
        d, copies = self.produit('N° |Num| du |Date dd/MM/yy|', ['A12', 'B07'])
        self.assertEqual([c.text for c in copies], ['N° A12 du 12/10/26', 'N° B07 du 12/10/26'])
        avant = copies[1].outline
        V.refresh_dates(d, MERCREDI)
        self.assertEqual([c.text for c in copies], ['N° A12 du 14/10/26', 'N° B07 du 14/10/26'])
        self.assertIsNot(copies[1].outline, avant)                                # le contour suit le texte
        V.apply_row(d, 1, now=MERCREDI)                                           # un autre état affiché
        self.assertEqual([c.text for c in copies], ['N° A12 du 14/10/26', 'N° B07 du 14/10/26'])

    def test_sans_date_simple_texte(self):
        _d, copies = self.produit('N° |Num|', ['A12'])
        self.assertNotIn('template', copies[0].extra)

    def test_valeur_avec_une_barre(self):
        """« A|B » mêlerait ses barres aux marques qui restent : le texte est figé, jamais faussé."""
        d, copies = self.produit('|Num| |Date dd/MM/yy| |Heure HH:mm|', ['A|B', 'C'])
        V.refresh_dates(d, MERCREDI)
        self.assertEqual([c.text for c in copies], ['A|B 12/10/26 09:00', 'C 14/10/26 15:30'])

    def test_dates_ecrites(self):
        def lu(modele, texte):
            t = Text(text=texte, font='Arial', size=4.0)
            t.extra['template'] = modele
            return V.written_clocks(t)
        self.assertEqual(lu('|n||Date yyMMdd|', '0012261014'), ['261014'])
        self.assertEqual(lu('Lot (|Num|) |Date dddd d MMMM yyyy|, |Heure|', 'Lot (7) mercredi 14 octobre 2026, 15:30'),
                         ['mercredi 14 octobre 2026', '15:30'])
        self.assertEqual(lu('|Num|', 'A12'), [])
        self.assertEqual(lu('Le |Date|', 'retouché'), [])
        for fmt in ('d/M/y', 'ddd dd MMM yy', 'h:m:s tt', 'hh.mm.ss t', 'H'):
            texte = V.format_datetime(fmt, MERCREDI)
            self.assertEqual(lu(f'|Date {fmt}|', texte), [texte], fmt)


class Fenetre(unittest.TestCase):
    def setUp(self):
        self.w = MainWindow()
        self.addCleanup(self.ferme)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name)

    def ferme(self):
        self.w.modified = False
        self.w.close()

    def pose(self, *a):
        d, t = dessin(*a)
        self.w.canvas.set_document(d)
        self.w.cam_panel.refresh()
        return d, t

    def textes(self, d):
        return [t.text for t in d.iter_leaves(visible_only=True) if isinstance(t, Text)]

    def test_etats_puis_programme(self):
        """Produits lundi, écrits mercredi : la fenêtre d'écriture dit la nouvelle date, et la date écrite."""
        from vectordrive.ui import write_window as WW
        d, _t = self.pose()
        with mock.patch.object(V.datetime, 'datetime', wraps=datetime.datetime) as dt:
            dt.now.return_value = LUNDI
            self.w.produce_states(exec_dialog=False)
        self.assertEqual(self.textes(d), [f'N° {n} du 12/10/26' for n in ('A12', 'B07', 'C03')])
        cam = self.w.cam_panel
        s = cam.setup()
        s.tools = [model.CamTool(name='Pointe', kind='conique', diameter=3.0, angle=30.0)]
        s.operations = [model.Operation(name='Gravure', kind='gravure', tool_id=s.tools[0].id)]
        cam.save(s)
        with mock.patch.object(V.datetime, 'datetime', wraps=datetime.datetime) as dt:
            dt.now.return_value = MERCREDI
            cam.compute()
            notes = WW.Program(cam).dates_notes()
        self.assertEqual(self.textes(d), [f'N° {n} du 14/10/26' for n in ('A12', 'B07', 'C03')])
        self.assertIn('« N° A12 du 12/10/26 » → « N° A12 du 14/10/26 »', notes[0])
        self.assertEqual(notes[-1], 'Date écrite : 14/10/26 (3 texte(s))')

    def test_rien_de_date(self):
        self.pose('N° |Num|')
        self.assertEqual(self.w.cam_panel.dates_written(), '')

    def test_multicopie(self):
        d, t = self.pose()
        self.w.canvas.select([t])
        self.assertEqual(self.w.fill_plate(MC.MultiSpec()).count, 3)
        V.refresh_dates(d, MERCREDI)
        self.assertEqual(sorted(self.textes(d)), [f'N° {n} du 14/10/26' for n in ('A12', 'B07', 'C03')])

    def test_exemplaire_recopie(self):
        """Un exemplaire produit n'est plus lié au tableau : sa multicopie n'est pas bornée au nombre de lignes."""
        self.pose()
        groups = self.w.produce_states(exec_dialog=False, first=1, last=1)
        self.w.canvas.select(groups)
        self.assertGreater(self.w.fill_plate(MC.MultiSpec()).count, 3)

    # --- `add_format(adopt=…)` ------------------------------------------------------------------------------
    def importe(self, adopt):
        def lit(_path):
            doc = Document()
            doc.layers[0].items.append(Shape(path=geom.Path([geom.rect(0, 0, 5, 5)])))
            model.store(doc, model.CamSetup(operations=[model.Operation(name='Du fichier')]))
            return doc
        formats = list(plugins.REGISTRY.formats)
        self.addCleanup(lambda: plugins.REGISTRY.formats.__setitem__(slice(None), formats))
        plugins.Api(plugins.REGISTRY, plugins.PluginInfo('essai', 'Essai')).add_format(
            'essai', 'Essai', ('essaidd',), lit, adopt=adopt)
        p = self.tmp / 'a.essaidd'
        p.write_text('x', encoding='utf-8')
        self.assertEqual(len(self.w._import_file(str(p))), 1)
        return self.w.statusBar().currentMessage()

    def test_operations_adoptees(self):
        def adopt(doc, lu):
            s = model.setup_of(doc)
            s.operations += model.setup_of(lu).operations
            model.store(doc, s)
            return 'opérations prises'
        dit = self.importe(adopt)
        self.assertIn('opérations prises', dit)
        self.assertNotIn('ne sont pas importés', dit)
        self.assertEqual([o.name for o in self.w.cam_panel.setup().operations], ['Du fichier'])
        self.w.undo()
        self.assertNotIn('fao', self.w.canvas.doc.extra)
        self.w.redo()
        self.assertEqual([o.name for o in self.w.cam_panel.setup().operations], ['Du fichier'])

    def test_plugin_en_defaut(self):
        def adopt(doc, _lu):
            doc.extra['fao'] = {'operations': ['à moitié']}
            raise RuntimeError('panne')
        dit = self.importe(adopt)
        self.assertTrue(dit.startswith('Formes seules'), dit)
        self.assertIn('panne', dit)
        self.assertNotIn('fao', self.w.canvas.doc.extra)

    def test_sans_adopt_comme_avant(self):
        self.assertIn('ne sont pas importés', self.importe(None))


if __name__ == '__main__':
    unittest.main()
