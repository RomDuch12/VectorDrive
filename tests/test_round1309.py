"""Round rdevis3 (réponse du 09/12) : « sous boite noire, la direction doit pouvoir décider de ce qu'elle
masque/affiche fixe le réglage ou laisse le champ à technicien; » — un état par champ du devis, scellé dans la boîte
noire : masqué, affiché figé, laissé au technicien. Données inventées ; les mots de passe d'essai sont tirés au hasard
à chaque lancement (`secrets`), jamais écrits ici."""
import tests  # noqa: F401  (dossiers du poste redirigés)
import atexit
import dataclasses
import json
import os
import pathlib
import secrets
import shutil
import tempfile
import unittest
from unittest import mock

TMP = tempfile.mkdtemp()                                 # effacé à la fin
atexit.register(shutil.rmtree, TMP, True)
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(TMP, 'rdevis3.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', os.path.join(TMP, 'session'))
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pypdf import PdfReader  # noqa: E402

from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402
from vectordrive.io import proof  # noqa: E402
from vectordrive.plugins import REGISTRY, Api, PluginInfo  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : pas d’état par champ dans la boîte noire du devis'
PASS = secrets.token_urlsafe(12)                         # mot de passe d'essai, au hasard
DATA = {'numero': 'D-9', 'date': '09/12/2026', 'client': 'Client essai',
        'lignes': [{'designation': 'Plaque gravée', 'quantite': 2, 'prix_unitaire': 10.0}],
        'delais': [{'cle': 'standard', 'total': 20.0}, {'cle': 'eco', 'total': 18.0},
                   {'cle': 'garanti', 'total': 30.0}]}


def bb():
    from vectordrive.io import blackbox
    if not hasattr(blackbox, 'policy'):
        raise AssertionError(BEFORE)
    return blackbox


def qp():
    from vectordrive.io import quote_page
    return quote_page


class Base(unittest.TestCase):
    """Réglages d'un poste dans un fichier à part, PBKDF2 allégé, mode direction fermé à la fin."""

    def setUp(self):
        B = bb()
        self.B = B
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.share = self.dir / 'partage'
        self.share.mkdir()
        self.s = QSettings(str(self.dir / 'poste.ini'), QSettings.Format.IniFormat)
        p = mock.patch.object(B, 'ITERATIONS', 1000)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(B.lock)
        self.addCleanup(B._CACHE.clear)
        old = (list(REGISTRY.quotes), dict(REGISTRY.blackbox_sections), dict(REGISTRY.blackbox_fields))

        def restore():
            REGISTRY.quotes[:] = old[0]
            for d, o in ((REGISTRY.blackbox_sections, old[1]), (REGISTRY.blackbox_fields, old[2])):
                d.clear()
                d.update(o)
        self.addCleanup(restore)

    def make(self, layout=None, **extra):
        """Une boîte « d'avant le 09/12 » : la page du devis (et d'autres sections), sans aucun état scellé."""
        Q = qp()
        secs = {'devis_page': (layout or Q.QuoteLayout(tva=5.5, conditions='Conditions de la direction',
                                                       footer='Pied de la direction')).to_dict()}
        secs.update(extra)
        return self.B.create(self.share, PASS, secs, self.s)


# --- la politique dans la boîte -----------------------------------------------------------------------------------
class Policy(Base):

    def test_page_fields_cover_the_whole_layout(self):
        Q = qp()
        covered = [a for _lab, attrs in Q.PAGE_FIELDS.values() for a in attrs]
        self.assertEqual(sorted(covered), sorted(f.name for f in dataclasses.fields(Q.QuoteLayout)))
        self.assertEqual(len(covered), len(set(covered)))                   # chaque réglage dans un seul champ

    def test_no_box_everything_free_and_unchanged(self):
        B, Q = self.B, qp()
        self.assertIsNone(B.policy('devis_page', self.s))
        self.assertEqual(B.state('devis_page', 'tva', self.s), B.FREE)
        Q.save_layout(Q.QuoteLayout(tva=7.0), self.s)
        self.s.setValue(Q.CHOICES_KEY, json.dumps({'tva': 1.0}))             # sans effet hors boîte noire
        self.assertEqual(Q.saved_layout(self.s).tva, 7.0)
        self.assertEqual(Q.free_fields(self.s), [])

    def test_migration_old_box_fields_become_hidden(self):
        """Une boîte de 1308 (sans état) : chaque champ figé devient « masqué » ; un champ déclaré par un plugin
        prend l'état d'office de sa déclaration."""
        B = self.B
        api = Api(REGISTRY, PluginInfo('essaipol', name='Essai'))
        api.add_blackbox_section('essai', 'Essai', lambda s: {})
        api.add_blackbox_fields('essai', [('taux', 'Taux'), ('qte', 'Quantité', B.FREE), ('x', 'X', 'bizarre'),
                                          ('taux', 'Doublon', B.SHOWN)])
        self.make(essai={'taux': 1.0})
        B.lock()
        pol = B.policy('devis_page', self.s)
        self.assertEqual(set(pol), set(qp().PAGE_FIELDS))
        self.assertEqual(set(pol.values()), {B.HIDDEN})
        self.assertEqual(B.policy('essai', self.s), {'taux': B.HIDDEN, 'qte': B.FREE, 'x': B.HIDDEN})
        self.assertEqual(B.state('essai', 'inconnu', self.s), B.HIDDEN)
        self.assertNotIn(B.POLICY_SECTION, B.collect(self.s))               # jamais reprise des réglages du poste

    def test_set_policy_needs_direction_and_is_sealed(self):
        B = self.B
        path = self.make()
        B.lock()
        with self.assertRaises(B.BlackBoxError):
            B.set_policy({'devis_page': {'tva': B.FREE}}, self.s)
        B.unlock(PASS, self.s)
        with self.assertRaises(ValueError):
            B.set_policy({'devis_page': {'tva': 'n’importe'}}, self.s)
        self.assertEqual(B.set_policy({'devis_page': {'tva': B.FREE, 'footer': B.SHOWN}}, self.s), '')
        self.assertEqual(B.set_policy({'devis_page': {'footer': B.FREE}}, self.s), '')   # les autres gardés
        B.lock()
        pol = B.policy('devis_page', self.s)
        self.assertEqual((pol['tva'], pol['footer'], pol['remise']), (B.FREE, B.FREE, B.HIDDEN))
        self.assertEqual(B.section('devis_page', self.s)['tva'], 5.5)       # les valeurs scellées : inchangées
        d = json.loads(path.read_text(encoding='utf-8'))                     # le fichier altéré : refusé, comme avant
        d['revision'] = 99
        path.write_text(json.dumps(d), encoding='utf-8')
        B._CACHE.clear()
        with self.assertRaises(B.BlackBoxError):
            B.policy('devis_page', self.s)
        self.assertEqual(B.label_of(B.POLICY_SECTION), 'Champs des techniciens')

    def test_seal_on_altered_file_names_the_forgotten_states(self):
        B, Q = self.B, qp()
        path = self.make()
        B.set_policy({'devis_page': {'tva': B.FREE}}, self.s)
        d = json.loads(path.read_text(encoding='utf-8'))                     # altéré pendant le mode direction
        d['revision'] = 77
        path.write_text(json.dumps(d), encoding='utf-8')
        B._CACHE.clear()
        msg = B.program({'devis_page': Q.QuoteLayout().to_dict()}, self.s)
        self.assertIn('autres réglages scellés sont oubliés', msg)
        self.assertIn('Champs des techniciens', msg)                         # la politique oubliée : dite
        B.lock()
        self.assertEqual(B.policy('devis_page', self.s)['tva'], B.HIDDEN)   # repli sûr : les états d'office


# --- la page du devis : fenêtre, PDF, BAT ---------------------------------------------------------------------------
class Page(Base):

    def setUp(self):
        super().setUp()
        Q = qp()
        Q.save_layout(Q.QuoteLayout(tva=20.0, conditions='Conditions du poste', footer='Pied du poste'), self.s)
        self.make()
        self.B.set_policy({'devis_page': {'tva': self.B.HIDDEN, 'conditions': self.B.SHOWN,
                                          'footer': self.B.FREE}}, self.s)
        self.B.lock()

    def dialog(self):
        from vectordrive.ui.quote_page_dialog import open_quote_page
        dlg = open_quote_page(None, json.loads(json.dumps(DATA)), self.s, exec_dialog=False)
        self.addCleanup(dlg.deleteLater)
        return dlg

    def row(self, dlg, w):
        """(ligne montrée, réglable) du réglage `w`."""
        for i in range(dlg.tabs.count()):
            f = dlg.tabs.widget(i).layout()
            r = f.getWidgetPosition(w)[0]
            if r >= 0:
                return f.isRowVisible(r), w.isEnabled()
        raise AssertionError(w)

    def tab_shown(self, dlg, title):
        return [dlg.tabs.isTabVisible(i) for i in range(dlg.tabs.count()) if dlg.tabs.tabText(i) == title][0]

    def test_three_states_in_the_window(self):
        Q = qp()
        dlg = self.dialog()
        self.assertEqual(self.row(dlg, dlg.tva), (False, False))            # masqué
        self.assertEqual(self.row(dlg, dlg.conditions), (True, False))      # affiché, figé
        self.assertEqual(self.row(dlg, dlg.footer), (True, True))           # laissé au technicien
        self.assertEqual(dlg.conditions.toPlainText(), 'Conditions de la direction')
        self.assertEqual(dlg.footer.toPlainText(), 'Pied de la direction')  # d'office : la valeur scellée
        self.assertTrue(self.tab_shown(dlg, 'Textes'))
        self.assertFalse(self.tab_shown(dlg, 'Totaux'))                     # tout y est masqué
        self.assertFalse(self.tab_shown(dlg, 'Style'))
        self.assertIn('restent sur ce poste', dlg.lock_note.text())
        dlg.footer.setPlainText('Pied du technicien')
        dlg.refresh()
        self.assertEqual(Q.choices(self.s), {'footer': 'Pied du technicien'})   # seul le champ libre, sur le poste
        self.assertEqual(self.B.section('devis_page', self.s)['footer'], 'Pied de la direction')   # jamais la boîte
        L = Q.saved_layout(self.s)
        self.assertEqual((L.footer, L.conditions, L.tva), ('Pied du technicien', 'Conditions de la direction', 5.5))
        self.assertEqual(Q.settings_layout(self.s).tva, 20.0)               # les réglages d'avant : intacts
        again = self.dialog()                                                # repris à la réouverture
        self.assertEqual(again.footer.toPlainText(), 'Pied du technicien')
        again.footer.setPlainText('Pied de la direction')                    # revenu à la valeur scellée : il la suit
        again.refresh()
        self.assertEqual(Q.choices(self.s), {})

    def test_hidden_or_shown_values_cannot_be_forced_from_the_station(self):
        Q = qp()
        self.s.setValue(Q.CHOICES_KEY, json.dumps({'tva': 1.0, 'conditions': 'Forcé', 'footer': 'Libre'}))
        L = Q.saved_layout(self.s)
        self.assertEqual((L.tva, L.conditions, L.footer), (5.5, 'Conditions de la direction', 'Libre'))

    def test_three_states_in_the_pdf_and_the_bat(self):
        Q = qp()
        self.s.setValue(Q.CHOICES_KEY, json.dumps({'footer': 'Pied du technicien', 'tva': 1.0}))
        dlg = self.dialog()
        out = self.dir / 'devis.pdf'
        self.assertEqual(dlg.write_pdf(str(out)), str(out))
        self.assertEqual(len(PdfReader(str(out)).get_fields()), 3)
        texts = ' | '.join(dlg.page_now().texts)
        self.assertIn('Pied du technicien', texts)                           # libre : celle du technicien
        self.assertIn('Conditions de la direction', texts)                   # figé : celle de la boîte
        self.assertIn('5,5', texts)                                          # masqué : celle de la boîte
        self.assertNotIn('Pied de la direction', texts)
        REGISTRY.quotes[:] = [lambda doc, e, i: json.loads(json.dumps(DATA))]
        d = Document()
        d.plate = None
        d.add(Shape(path=geom.Path([geom.rect(0, 0, 20, 20)])))
        info = proof.ProofInfo(title_block=False, legend=False, orientation='portrait', quote_page=True)
        with mock.patch('vectordrive.portable.settings', return_value=self.s):
            page = Q.bat_page(d, info)
            got = proof.write(d, self.dir / 'bat.pdf', info)
        bat = ' | '.join(page.texts)
        self.assertIn('Pied du technicien', bat)
        self.assertIn('Conditions de la direction', bat)
        self.assertNotIn('Pied du poste', bat)
        self.assertEqual(got, {'pages': 2, 'devis': True})

    def test_direction_sees_and_seals_the_box_values_only(self):
        B, Q = self.B, qp()
        self.s.setValue(Q.CHOICES_KEY, json.dumps({'footer': 'Pied du technicien'}))
        B.unlock(PASS, self.s)
        dlg = self.dialog()
        self.assertEqual(self.row(dlg, dlg.tva), (True, True))              # la direction voit et règle tout
        self.assertEqual(dlg.footer.toPlainText(), 'Pied de la direction')  # la valeur scellée, pas celle du poste
        dlg.conditions.setPlainText('Conditions neuves')
        dlg.accept()                                                         # scellé en fermant
        B.lock()
        sealed = B.section('devis_page', self.s)
        self.assertEqual((sealed['conditions'], sealed['footer']), ('Conditions neuves', 'Pied de la direction'))
        self.assertEqual(Q.saved_layout(self.s).footer, 'Pied du technicien')


class Window(Base):

    def test_policy_window_lists_fields_and_seals(self):
        B = self.B
        api = Api(REGISTRY, PluginInfo('essaipol', name='Essai'))
        api.add_blackbox_section('essai', 'Devis d’essai', lambda s: {'taux': 3.0})
        api.add_blackbox_fields('essai', [('taux', 'Taux'), ('qte', 'Quantité', B.FREE)])
        self.make(essai={'taux': 3.0})
        from vectordrive.ui.blackbox_dialog import open_blackbox
        box = open_blackbox(None, self.s, exec_dialog=False)
        self.addCleanup(box.deleteLater)
        self.assertTrue(box.policy_btn.isVisibleTo(box))                     # mode direction
        dlg = box.open_policy(exec_dialog=False)
        self.addCleanup(dlg.deleteLater)
        self.assertIn(('devis_page', 'tva'), dlg.combos)
        self.assertEqual(dlg.combos[('essai', 'qte')].currentData(), B.FREE)
        self.assertEqual(dlg.combos[('essai', 'taux')].currentData(), B.HIDDEN)
        heads = [dlg.table.item(r, 0).text() for r in range(dlg.table.rowCount()) if dlg.table.item(r, 0)]
        self.assertIn('Devis d’essai', heads)
        dlg.set_state('essai', 'taux', B.SHOWN)
        dlg.set_state('devis_page', 'tva', B.FREE)
        dlg.accept()
        B.lock()
        self.assertEqual(B.policy('essai', self.s), {'taux': B.SHOWN, 'qte': B.FREE})
        self.assertEqual(B.state('devis_page', 'tva', self.s), B.FREE)
        box.refresh()
        self.assertFalse(box.policy_btn.isVisibleTo(box))                    # hors mode direction : pas de bouton
        refused = box.open_policy(exec_dialog=False)
        self.addCleanup(refused.deleteLater)
        self.assertFalse(refused.apply())                                    # et rien ne se scelle
        self.assertIn('direction', refused.message.text())

    def test_policy_window_shows_the_note_before_closing(self):
        path = self.make()
        from vectordrive.ui.blackbox_dialog import open_blackbox
        box = open_blackbox(None, self.s, exec_dialog=False)
        self.addCleanup(box.deleteLater)
        said = []
        dlg = box.open_policy(exec_dialog=False, inform=said.append)        # jamais de vraie boîte de message
        self.addCleanup(dlg.deleteLater)
        d = json.loads(path.read_text(encoding='utf-8'))                     # altéré pendant le mode direction
        d['revision'] = 55
        path.write_text(json.dumps(d), encoding='utf-8')
        self.B._CACHE.clear()
        dlg.accept()
        self.assertEqual(dlg.result(), dlg.DialogCode.Accepted)
        self.assertEqual(len(said), 1)                                       # l'avis montré avant de fermer
        self.assertIn('autres réglages scellés sont oubliés', said[0])
        said.clear()
        again = box.open_policy(exec_dialog=False, inform=said.append)
        self.addCleanup(again.deleteLater)
        again.accept()                                                       # sans avis : rien de montré
        self.assertEqual(said, [])


if __name__ == '__main__':
    unittest.main()
