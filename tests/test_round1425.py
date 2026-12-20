"""Round « rtarifs » (réponse du 20/12 : « 2 choix, garde bouton par défaut ») : les tarifs changés depuis un BAT sont
gardés pour les prochains devis par le bouton seulement (d'office), ou tout seuls à la validation du BAT (F10 › BAT).

Valeurs inventées ; aucune fenêtre n'est attendue."""
import copy
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import tests  # noqa: F401 — réglages, données et clés des essais, jamais ceux du poste

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rtarifs.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QDialog, QFileDialog  # noqa: E402

from tests import test_round1417 as T  # noqa: E402

from vectordrive import portable  # noqa: E402
from vectordrive.io import quote_page as QP  # noqa: E402
from vectordrive.ui.options import BY_KEY, SPEC, OptionsDialog, value  # noqa: E402

OPTION = 'bat/garde_tarifs'
KEY = 'devis/essai'
KEPT, NEXT = 'Tarifs gardés : ', ' (pour les prochains devis)'
LOST = 'Tarifs changés dans ce BAT, pas gardés pour les prochains devis : '


class Rates(T.Base):
    """Deux dessins, des tarifs inventés, et le choix de F10."""

    ALONE = True

    def setUp(self):
        super().setUp()
        s = self.w.settings
        for k in (OPTION, KEY, QP.TEMPLATES_KEY, QP.LAYOUT_KEY):
            self.addCleanup(s.remove, k)
        if self.ALONE:
            s.setValue(OPTION, 'validation')
        from vectordrive.ui.quote_keep import KeepQuote
        p = mock.patch.object(KeepQuote, 'exec', side_effect=AssertionError('une fenêtre'))
        p.start()
        self.addCleanup(p.stop)

    def post(self, **v):
        self.w.settings.setValue(KEY, json.dumps(v))
        self.w.settings.sync()

    def poste(self):
        return json.loads(portable.base_settings().value(KEY))              # jamais la vue d'un BAT

    def bat(self, tab, item, **changed):
        """Le BAT de `item`, d'où `changed` a été réglé."""
        bat = self.open(tab, item)
        self.change(bat, **changed)
        return bat

    def change(self, bat, **changed):
        with bat.quote_held(windows=True):
            s = self.w.settings
            s.setValue(KEY, json.dumps(dict(json.loads(s.value(KEY)), **copy.deepcopy(changed))))
        bat.check_quote()

    def written(self, bat, name='x.pdf'):
        """`bat` validé ; rend ce que dit la barre d'état."""
        self.w.statusBar().clearMessage()
        with mock.patch.object(QFileDialog, 'getSaveFileName',
                               return_value=(str(self.dir / name) if name else '', '')):
            bat.accept()
        return self.w.statusBar().currentMessage()


class ByTheButton(Rates):
    """D'office : rien n'est gardé sans le bouton, et c'est dit en tête de la barre d'état."""

    ALONE = False

    def test_default(self):
        self.assertEqual(value(self.w.settings, OPTION), 'bouton')
        self.post(prep=40.0, taux=60.0)
        bat = self.bat(self.a, self.a1, prep=41.0)
        self.assertFalse(bat.keep_btn.isHidden())
        self.assertIn('ne valent que pour lui', bat.keep_btn.toolTip())
        said = self.written(bat)
        self.assertEqual(self.poste(), {'prep': 40.0, 'taux': 60.0})
        self.assertTrue(said.startswith(f'{LOST}{KEY} › prep · BAT écrit') and 'x.pdf' in said,
                        'en tête : après le chemin du PDF, il était coupé : ' + said)


class AtValidation(Rates):

    def test_kept_when_the_pdf_is_written(self):
        """Écrit : les tarifs changés dans ce BAT, eux seuls, vont sur le poste ; une ligne le dit."""
        self.post(prep=40.0, taux=60.0, delais={'court': 25, 'long': -10})
        bat = self.bat(self.a, self.a1, prep=41.0, delais={'court': 30, 'long': -10})
        self.assertEqual(self.poste()['prep'], 40.0, 'rien tant que le BAT n’est pas validé')
        self.assertFalse(bat.keep_btn.isHidden(), 'le bouton sert encore')
        self.assertIn('à sa validation', bat.keep_btn.toolTip())
        self.go(self.b)                                                     # refait ailleurs entre-temps
        self.post(prep=40.0, taux=75.0, delais={'court': 25, 'long': -5})
        said = self.written(bat)
        self.assertEqual(self.poste(), {'prep': 41.0, 'taux': 75.0, 'delais': {'court': 30, 'long': -5}})
        self.assertIn('x.pdf', said)
        self.assertTrue(said.startswith(KEPT + f'{KEY} › prep, {KEY} › delais › court{NEXT} · BAT écrit'), said)
        self.assertNotIn(LOST, said)
        said = self.written(self.open(self.a, self.a1), 'y.pdf')            # rien de changé : rien de dit
        self.assertNotIn('Tarifs', said)

    def test_never_without_a_proof(self):
        """Annulé, parti avec son onglet, enregistrement abandonné ou raté : rien n'est gardé, et c'est dit."""
        w = self.w
        self.post(prep=40.0)
        for how in ('reject', 'tab', 'no_name', 'failed', 'no_print'):
            bat = self.bat(self.a, self.a1, prep=41.0)
            if how == 'no_print':
                with mock.patch.object(type(w), 'print_dialog', return_value=False) as ask:
                    bat.print_btn.click()
                ask.assert_called_once()
                said = w.statusBar().currentMessage()
            elif how == 'failed':
                with mock.patch.object(type(w), 'write_proof', return_value=None):
                    said = self.written(bat)
            elif how == 'no_name':
                said = self.written(bat, '')
            else:
                bat.reject() if how == 'reject' else w._bat_drop(self.a)
                said = w.statusBar().currentMessage()
            self.assertIsNone(self.a.bat, how)
            self.assertEqual(self.poste(), {'prep': 40.0}, how)
            self.assertTrue(LOST in said and KEPT not in said, (how, said))
            w.statusBar().clearMessage()
        self.written(self.bat(self.a, self.a1, prep=42.0))                  # … et le suivant, écrit, l'est
        self.assertEqual(self.poste(), {'prep': 42.0})

    def test_kept_when_printed(self):
        """« Imprimer… » dans la fenêtre du BAT, et Fichier › Imprimer › Page BAT."""
        w = self.w
        self.post(prep=40.0)
        with mock.patch.object(type(w), 'print_dialog', return_value=True):
            self.bat(self.a, self.a1, prep=41.0).print_btn.click()
        self.assertEqual(self.poste(), {'prep': 41.0})
        self.go(self.a)
        w.canvas.select([self.a1])
        w.print_dialog(what='bat')
        self.change(self.a.bat, prep=42.0)
        with mock.patch.object(type(w), 'print_dialog', return_value=True):
            self.a.bat.accept()
        self.assertEqual(self.poste(), {'prep': 42.0})
        self.assertIn(KEPT, w.statusBar().currentMessage())

    def test_kept_before_the_mail_comes_back(self):
        """Joint à une réponse par mail : gardés dès le BAT écrit ; un autre BAT demandé de là part des bons tarifs."""
        from vectordrive.ui import mailcraft_dialog as MD
        w, seen = self.w, []
        self.post(prep=40.0)
        self.go(self.a)
        w.canvas.select([self.a1])

        def reply(dlg):
            seen.append(self.poste()['prep'])
            if len(seen) == 1:
                dlg._write_bat()
                return dlg.result()
            return QDialog.DialogCode.Accepted
        with mock.patch.object(MD.ReplyDialog, 'exec', reply), mock.patch.object(MD, 'write_reply'), \
                mock.patch.object(w, '_last_dir', return_value=str(self.dir)):
            w.mail_reply()
            self.change(self.a.bat, prep=41.0)
            self.a.bat.accept()
        self.assertEqual(seen, [40.0, 41.0])

    def test_two_proofs(self):
        """Deux BAT, chacun ses tarifs : le dernier validé ne remet pas ceux qu'il n'a pas changés."""
        self.post(prep=40.0, taux=60.0, marge=10.0)
        a = self.bat(self.a, self.a1, prep=41.0, marge=11.0)
        b = self.bat(self.b, self.b1, taux=65.0, marge=12.0)
        self.written(b)
        self.assertEqual(self.poste(), {'prep': 40.0, 'taux': 65.0, 'marge': 12.0})
        said = self.written(a)
        self.assertEqual(self.poste(), {'prep': 41.0, 'taux': 65.0, 'marge': 12.0}, 'marge : déjà changée sur le poste')
        self.assertTrue(said.startswith(f'{KEPT}{KEY} › prep{NEXT} · {LOST}{KEY} › marge · BAT écrit'), said)

    def test_changed_on_purpose_on_the_poste(self):
        """Relecture, 3 : un tarif changé exprès ailleurs y reste, et c'est dit ; le bouton, lui, écrit, en montrant ce
        qu'il remplace."""
        from vectordrive.ui.quote_keep import KeepQuote
        self.post(taux=60.0, prep=40.0)
        bat = self.bat(self.a, self.a1, taux=55.0)
        self.post(taux=70.0, prep=40.0)
        said = self.written(bat)
        self.assertEqual(self.poste()['taux'], 70.0)
        self.assertTrue(said.startswith(f'{LOST}{KEY} › taux · BAT écrit'), said)
        self.post(taux=60.0, prep=40.0)
        bat = self.bat(self.a, self.a1, taux=55.0)
        self.post(taux=70.0, prep=40.0)

        def see(rows, why):
            dlg = KeepQuote(bat, rows, why)
            self.addCleanup(dlg.deleteLater)
            self.assertEqual([dlg.table.item(0, i).text() for i in range(1, 4)], ['60', '55', 'remplace 70'])
            return dlg.chosen()
        self.assertTrue(bat.keep_quote(see))
        self.assertEqual(self.poste()['taux'], 55.0)

    TOOLS = [{'name': 'fin', 'prix': 10.0, 'avance': 600}, {'name': 'gros', 'prix': 5.0, 'avance': 900},
             {'name': 'usé', 'prix': 1.0, 'avance': 100}]

    def test_tool_gone_on_one_side(self):
        """Relecture, 5 : supprimé ou renommé d'un côté, modifié de l'autre : le poste reste, dit, rien ne revient."""
        def edit(**kw):
            t = copy.deepcopy(self.TOOLS)
            t[0].update(kw)
            return t
        gone, named, dearer = self.TOOLS[1:], edit(name='neuf'), edit(prix=12.0)
        for here, there in ((dearer, gone), (gone, dearer), (dearer, named), (named, dearer), (dearer, edit(prix=13.0)),
                            (named, edit(name='autre'))):
            self.post(outils=self.TOOLS)
            bat = self.bat(self.a, self.a1, outils=here)
            self.post(outils=there)
            said = self.written(bat)
            self.assertEqual(self.poste(), {'outils': there})
            self.assertTrue(said.startswith(f'{LOST}{KEY} › outils · '), said)

    def test_two_proofs_and_the_same_list(self):
        """Une liste (outils, suppléments) est un seul réglage : changée dans deux BAT, ligne par ligne."""
        tools = copy.deepcopy(self.TOOLS)
        self.post(outils=tools, prep=40.0)
        mine, other = copy.deepcopy(tools), copy.deepcopy(tools)
        mine[0]['prix'] = 12.0
        mine.append({'name': 'neuf', 'prix': 3.0, 'avance': 50})
        other[0]['avance'] = 700
        other[1]['prix'] = 6.0
        del other[2]
        a = self.bat(self.a, self.a1, outils=mine)
        b = self.bat(self.b, self.b1, outils=other, prep=44.0)
        self.written(b)
        self.assertEqual(self.poste(), {'outils': other, 'prep': 44.0})
        said = self.written(a)
        self.assertEqual(self.poste(), {'prep': 44.0, 'outils': [
            {'name': 'fin', 'prix': 12.0, 'avance': 700}, {'name': 'gros', 'prix': 6.0, 'avance': 900},
            {'name': 'neuf', 'prix': 3.0, 'avance': 50}]})
        self.assertTrue(KEPT in said and LOST not in said, said)

    def test_what_cannot_be_told_apart_is_not_kept(self):
        """Un modèle ou un barème changé ici et ailleurs : celui du poste reste, et c'est dit ; le reste est gardé."""
        self.post(bareme=[[10, 5.0], [2, 20.0]], prep=40.0)
        s = self.w.settings
        a = self.bat(self.a, self.a1, bareme=[[10, 5.0], [2, 22.0]], prep=41.0)
        with a.quote_held(windows=True):
            QP.save_template('T', QP.QuoteLayout(title='ici'), self.w.settings)
            QP.save_template('U', QP.QuoteLayout(title='ici'), self.w.settings)
        QP.save_template('T', QP.QuoteLayout(title='ailleurs'), s)
        self.post(bareme=[[10, 6.0], [2, 20.0]], prep=40.0)
        said = self.written(a)
        self.assertEqual(self.poste(), {'bareme': [[10, 6.0], [2, 20.0]], 'prep': 41.0})
        self.assertEqual({k: v['title'] for k, v in QP.templates(s).items()}, {'T': 'ailleurs', 'U': 'ici'})
        kept, lost = said.split(LOST)
        self.assertTrue('prep' in kept and '« U »' in kept and 'bareme' in lost and '« T »' in lost, said)

    def test_alert_stays_first(self):
        """Relecture, 1 : les tarifs passent devant « BAT écrit : chemin », jamais devant une alerte ; 4 : page du devis
        refusée, rien n'est gardé tout seul."""
        s, got = self.w.settings, {}
        for mode in ('bouton', 'validation'):
            s.setValue(OPTION, mode)
            for got, first, kept in (
                    ({'erreur': 'prix changés'}, 'BAT écrit sans la page du devis : prix changés · ', False),
                    ({'devis': True, 'rappels': ['date passée']}, 'BAT écrit, à vérifier : date passée · ', True)):
                kept = kept and mode == 'validation'
                self.post(prep=40.0)
                bat = self.bat(self.a, self.a1, prep=41.0)
                bat.checks['quote_page'].setChecked(True)
                self.addCleanup(s.remove, 'bat/quote_page')
                with mock.patch('vectordrive.io.proof.write', return_value=got):
                    said = self.written(bat)
                self.assertTrue(said.startswith(first + (KEPT if kept else LOST)), (mode, said))
                self.assertEqual(self.poste()['prep'], 41.0 if kept else 40.0, (mode, said))

    def test_printed_without_the_quote_page(self):
        """4, à l'impression : page refusée, rien n'est gardé."""
        from PySide6.QtPrintSupport import QPrinter
        from vectordrive.ui import printing
        self.post(prep=40.0)
        bat = self.bat(self.a, self.a1, prep=41.0)
        bat.checks['quote_page'].setChecked(True)
        self.addCleanup(self.w.settings.remove, 'bat/quote_page')
        pr = QPrinter(QPrinter.PrinterMode.ScreenResolution)
        pr.setOutputFileName(str(self.dir / 'p.pdf'))
        real = type(self.w).print_dialog

        def refused(_doc, _info, _items, why):
            why.append('boîte noire altérée')
        with mock.patch.object(type(self.w), 'print_dialog',
                               lambda w, **kw: real(w, **dict(kw, printer=pr, exec_dialog=False))), \
                mock.patch('vectordrive.io.proof.quote_page_of', refused), mock.patch.object(printing, 'print_proof'):
            bat.print_btn.click()
        said = self.w.statusBar().currentMessage()
        self.assertTrue(said.startswith('BAT imprimé sans la page du devis : boîte noire altérée · ' + LOST), said)
        self.assertEqual(self.poste(), {'prep': 40.0})

    def test_settings_that_cannot_be_written(self):
        """Relecture, 7 : fichier des réglages en lecture seule : rien d'annoncé, et rien qui traîne en mémoire."""
        self.post(prep=40.0)
        s = portable.base_settings()
        file = pathlib.Path(s.fileName())
        bat = self.bat(self.a, self.a1, prep=41.0)
        s.sync()
        os.chmod(file, 0o444)
        self.addCleanup(os.chmod, file, 0o666)
        whys = []

        def ask(rows, why):
            whys.append(why)
            return rows if len(whys) == 1 else None
        self.assertFalse(bat.keep_quote(ask))
        self.assertIn('ne s’écrivent pas', whys[1])
        said = self.written(bat)
        self.assertEqual(self.poste(), {'prep': 40.0})
        self.assertTrue('ne s’écrivent pas' in said and LOST in said and KEPT not in said, said)
        os.chmod(file, 0o666)
        self.assertIn(KEPT, self.written(self.bat(self.a, self.a1, prep=41.0)))
        self.assertEqual(self.poste(), {'prep': 41.0})

    def test_rest_of_a_list_is_not_rounded(self):
        """Relecture, 6 : une majoration changée ; celles que la fenêtre a seulement arrondies restent exactes."""
        s = self.w.settings
        page = QP.QuoteLayout().to_dict()
        page['delays'] = [dict(d, majoration=12.345) for d in page['delays']]
        s.setValue(QP.LAYOUT_KEY, json.dumps(page))
        bat = self.open(self.a, self.a1)
        rough = [dict(d, majoration=12.35) for d in page['delays']]
        with bat.quote_held(windows=True):
            with bat.quote.opening():
                self.w.settings.setValue(QP.LAYOUT_KEY, json.dumps(dict(page, delays=rough)))
            self.w.settings.setValue(QP.LAYOUT_KEY, json.dumps(dict(page, delays=[dict(rough[0], majoration=20.0),
                                                                                  *rough[1:]])))
        self.written(bat)
        self.assertEqual([d['majoration'] for d in json.loads(s.value(QP.LAYOUT_KEY))['delays']],
                         [20.0, 12.345, 12.345])

    def test_rounding_of_a_window_is_not_kept(self):
        self.post(prep=40.005, taux=60.0)
        bat = self.open(self.a, self.a1)
        with bat.quote_held(windows=True), bat.quote.opening():
            self.w.settings.setValue(KEY, json.dumps({'prep': 40.01, 'taux': 60.0, 'coef': 8}))
        self.change(bat, taux=61.0)
        self.written(bat)
        self.assertEqual(self.poste(), {'prep': 40.005, 'taux': 61.0})

    def test_the_button_still_serves(self):
        """Gardés tout de suite ; ou écartés : décochés dans la liste, ils ne le sont pas à la validation non plus."""
        self.post(prep=40.0, taux=60.0, marge=10.0)
        bat = self.bat(self.a, self.a1, prep=41.0, taux=61.0)
        self.assertTrue(bat.keep_quote(lambda rows, _why: [c for c in rows if c.path == ('prep',)]))
        self.assertEqual(self.poste(), {'prep': 41.0, 'taux': 60.0, 'marge': 10.0})
        self.change(bat, marge=11.0)
        said = self.written(bat)
        self.assertEqual(self.poste(), {'prep': 41.0, 'taux': 60.0, 'marge': 11.0})
        self.assertTrue(said.startswith(f'{KEPT}{KEY} › marge{NEXT} · {LOST}{KEY} › taux · BAT'), said)
        bat = self.bat(self.a, self.a1, taux=61.0)
        bat.keep_quote(lambda rows, _why: None)                             # liste refermée : rien de décidé
        self.written(bat)
        self.assertEqual(self.poste()['taux'], 61.0)

    def test_discount_of_one_client(self):
        """Relecture, 2 : le seul tarif changé, décoché : OK reste actif, et il n'est pas gardé à la validation."""
        from PySide6.QtCore import Qt
        from vectordrive.ui.quote_keep import KeepQuote
        self.post(remise=0.0)
        bat = self.bat(self.a, self.a1, remise=10.0)
        seen = []

        def run(dlg):
            ok = dlg.buttons.button(dlg.buttons.StandardButton.Ok)
            at = dlg.table.item(0, 0)
            seen.append(at.checkState() == Qt.CheckState.Checked)
            at.setCheckState(Qt.CheckState.Unchecked)
            seen.append((ok.isEnabled(), ok.text()))
            return QDialog.DialogCode.Accepted
        with mock.patch.object(KeepQuote, 'exec', run):
            self.assertTrue(bat.keep_quote())
            self.assertTrue(bat.keep_quote())                               # rouverte : toujours décoché
        self.assertEqual(seen, [True, (True, 'Ne rien garder'), False, (True, 'Ne rien garder')])
        said = self.written(bat)
        self.assertEqual(self.poste(), {'remise': 0.0})
        self.assertTrue(said.startswith(f'{LOST}{KEY} › remise · '), said)
        self.w.settings.setValue(OPTION, 'bouton')                          # d'office : rien à écarter
        bat = self.bat(self.a, self.a1, remise=10.0)
        dlg = KeepQuote(bat, bat.quote.changes())
        self.addCleanup(dlg.deleteLater)
        dlg.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
        ok = dlg.buttons.button(dlg.buttons.StandardButton.Ok)
        self.assertEqual((ok.isEnabled(), ok.text()), (False, 'Garder'))

    def test_poste_unreadable_or_changing(self):
        """Illisible : rien n'est écrit, et c'est dit ; changé au même moment : relu, et il reste."""
        from vectordrive.io.quote_hold import QuoteHold
        s = self.w.settings
        self.post(prep=40.0, taux=60.0)
        bat = self.bat(self.a, self.a1, prep=41.0)
        s.setValue(KEY, '{"prep": 40')
        said = self.written(bat)
        self.assertEqual(s.value(KEY), '{"prep": 40')
        self.assertTrue(said.startswith(LOST) and KEPT not in said, said)
        self.post(prep=40.0, taux=60.0)
        bat, real, calls = self.bat(self.a, self.a1, prep=41.0, marge=5.0), QuoteHold.keep, []

        def keep(hold, rows, settings=None):
            calls.append(len(rows))
            if len(calls) == 1:
                portable.base_settings().setValue(KEY, json.dumps({'prep': 43.0, 'taux': 70.0}))    # un autre poste
            return real(hold, rows, settings)
        with mock.patch.object(QuoteHold, 'keep', keep):
            self.written(bat)
        self.assertEqual((calls, self.poste()), ([2, 1], {'prep': 43.0, 'taux': 70.0, 'marge': 5.0}))

    def test_display_settings_are_not_rates(self):
        """Mise en page et page 2, retenues dès qu'elles changent : pas annoncées comme des tarifs."""
        QP.save_layout(QP.QuoteLayout(title='Avant'), self.w.settings)
        bat = self.open(self.a, self.a1)
        bat.checks['quote_page'].setChecked(True)
        self.addCleanup(self.w.settings.remove, 'bat/quote_page')
        with bat.quote_held(windows=True):
            QP.save_layout(QP.QuoteLayout(title='Neuf', tva=5.5), self.w.settings)
        said = self.written(bat)
        self.assertEqual((QP.saved_layout(self.w.settings).title, QP.saved_layout(self.w.settings).tva), ('Neuf', 5.5))
        self.assertTrue(said.startswith('BAT écrit sans la page'), said)     # (aucun devis : une alerte)
        self.assertTrue(said.endswith(f' · {KEPT}Page du devis : TVA (tva){NEXT}'), said)


class Window(unittest.TestCase):

    def test_option_in_f10(self):
        """F10 › BAT, carte « Devis » : deux choix, le bouton d'office ; relu et écrit."""
        from vectordrive.ui.option_cards import cards_of
        s = portable.settings()
        self.addCleanup(s.remove, OPTION)
        opt = BY_KEY[OPTION]
        self.assertEqual((opt.default, [label for _k, label in opt.choices]),
                         ('bouton', ['Seulement avec le bouton « Garder pour les prochains devis »',
                                     'Tout seuls, à la validation du BAT']))
        cards = cards_of('BAT', [o.key for o in dict(SPEC)['BAT']])
        self.assertEqual([c[0] for c in cards if OPTION in c[2]], ['Devis'])
        d = OptionsDialog(s, page='BAT')
        self.addCleanup(d.deleteLater)
        c = d.widgets[OPTION]
        self.assertEqual(c.currentData(), 'bouton')
        c.setCurrentIndex(c.findData('validation'))
        d.accept()
        self.assertEqual(value(s, OPTION), 'validation')


class Lists(unittest.TestCase):

    def test_lists_told_apart(self):
        """Au hasard : une fiche que je n'ai pas touchée est celle du poste, un champ que j'ai changé est le mien ; le
        même champ changé des deux côtés, une fiche partie d'un côté et changée de l'autre : pas démêlable."""
        import random
        from vectordrive.io.quote_hold import _both
        rnd, seen = random.Random(4), [0, 0]

        def edit(rows, mark):
            rows = copy.deepcopy(rows)
            for r in rows:
                if rnd.random() < 0.3:
                    r[rnd.choice('pqz')] = rnd.randint(1, 99)
            if rnd.random() < 0.2 and rows:
                del rows[rnd.randrange(len(rows))]
            if rnd.random() < 0.3:
                rows.append({'name': rnd.choice([mark, 'commun']), 'p': rnd.randint(1, 99)})
            return rows

        def dic(rows):
            return {r['name']: r for r in rows}

        def clash(b, m, n):
            if b is None or m is None or n is None:
                return m != b and n != b and m != n
            return any(m.get(f) != b.get(f) and n.get(f) != b.get(f) and m.get(f) != n.get(f) for f in {*b, *m, *n})
        for _ in range(1500):
            base = [{'name': f'o{i}', 'p': i, 'q': 0} for i in range(rnd.randint(0, 4))]
            mine, now = edit(base, 'ici'), edit(base, 'la')
            b, m, n = map(dic, (base, mine, now))
            got = _both(base, mine, base, now)
            twice = any(k not in m and k not in n for k in b) and set(m) - set(b) and set(n) - set(b)
            if twice or any(clash(b.get(k), m.get(k), n.get(k)) for k in {*b, *m, *n}):
                self.assertIsNone(got, (base, mine, now))
                seen[0] += 1
                continue
            seen[1] += 1
            got = dic(got)
            for name in {*b, *m, *n}:
                if m.get(name) == b.get(name):
                    self.assertEqual(got.get(name), n.get(name))
                elif name not in m:
                    self.assertNotIn(name, got)
                else:
                    for f in {*m[name], *n.get(name, {})}:
                        mark = m[name].get(f) != b.get(name, {}).get(f)
                        self.assertEqual(got[name].get(f), (m if mark or name not in n else n)[name].get(f), (name, f))
            self.assertEqual(_both(base, mine, base, base), mine)
        self.assertGreater(min(seen), 200)
        one, two = [{'name': 'a'}], [{'name': 'a'}, {'name': 'a'}]
        for bad in (two, [{'p': 1}], [1, 2], {'a': 1}, None):
            self.assertIsNone(_both(one, bad, one, one), bad)
        ab = [{'name': 'a'}, {'name': 'b'}]
        self.assertIsNone(_both(ab, ab[::-1], ab, one))


class Documented(unittest.TestCase):

    def test_plugins_are_told(self):
        text = (pathlib.Path(tests.__file__).parents[1] / 'docs' / 'plugins_api.md').read_text(encoding='utf-8')
        self.assertIn('bat_validated()', text)


if __name__ == '__main__':
    unittest.main()
