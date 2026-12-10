"""Round « rialog » (demande du 07/12) : « AI-assist : Sauvegarder la conversation horodatée et mtadata (modèle etc)
avec affichage résumé des demandes user et cout associé dans le vdz ».
Les conversations de l'assistant gardées dans le .vdz (messages horodatés, modèle, version, jetons, coût), jamais de clé
ni de chemin du profil ; relues à l'ouverture et poursuivies ; le résumé des demandes ; un ancien .vdz ; le réglage
coupé ; l'effacement. Aucun appel réseau : un fournisseur simulé ; aucune clé du poste (des clés simulées)."""
import json
import os
import pathlib
import re
import tempfile
import unittest
import zipfile
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rialog.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402

BEFORE = 'avant : aucune conversation gardée dans le dessin (agent/transcript.py absent)'
KEY = 'sk-essai-0123456789abcdefXYZ'                   # une clé simulée : jamais dans le fichier
ISO = re.compile(r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$')


def transcript():
    try:
        from vectordrive.agent import transcript as TL
    except ImportError:
        raise AssertionError(BEFORE) from None
    return TL


def call(name, k, usage):
    return {'choices': [{'message': {'role': 'assistant', 'content': '', 'tool_calls': [
        {'id': k, 'type': 'function', 'function': {'name': name, 'arguments': '{}'}}]},
        'finish_reason': 'tool_calls'}], 'usage': usage}


def reply(text, usage):
    return {'choices': [{'message': {'role': 'assistant', 'content': text}, 'finish_reason': 'stop'}],
            'usage': usage}


def usage(i, o):
    return {'prompt_tokens': i, 'completion_tokens': o}


class Keys:
    """Des clés simulées (jamais le gestionnaire d'identifiants du poste)."""

    def load(self, p):
        return KEY if p == 'mistral' else ''

    def stored(self, p):
        return p == 'mistral'

    def save(self, p, k):
        pass

    def forget(self, p):
        pass


def profile_variants() -> list:
    """Les écritures possibles du dossier de l'utilisateur et de %LOCALAPPDATA% (JSON compris), en minuscules."""
    out = []
    for p in (str(pathlib.Path.home()), os.environ.get('LOCALAPPDATA', '')):
        p = p.rstrip('\\/')
        if len(p) > 3:
            out += [p.lower(), p.replace('\\', '/').lower(), p.replace('\\', '\\\\').lower()]
    return out


# --- le module seul -------------------------------------------------------------------------------------------
class Module(unittest.TestCase):

    def test_scrub(self):
        """Clés (connues ou de forme courante), jetons et chemins du profil retirés ; le reste intact."""
        TL = transcript()
        home = str(pathlib.Path.home())
        text = (f'clé {KEY} ; autre sk-ant-abcdefghijklmnop12 ; Bearer abcdefghijklmnopqrstuv ; '
                f'{home}\\Documents\\a.vdz ; {home.replace(chr(92), "/")}/b.vdz ; plaque 120 × 40 mm')
        out = TL.scrub(text, secrets=[KEY])
        self.assertNotIn(KEY, out)
        self.assertNotIn('sk-ant-abcdefghijklmnop12', out)
        self.assertNotIn('abcdefghijklmnopqrstuv', out)
        for v in profile_variants()[:2]:
            self.assertNotIn(v, out.lower())
        self.assertIn('%USERPROFILE%', out)
        self.assertIn('plaque 120 × 40 mm', out)
        url = TL.scrub('refusé par https://moi:motdepasse@serveur.example/v1/chat?key=abc123def456 (HTTP 500)')
        self.assertNotIn('motdepasse', url)
        self.assertNotIn('abc123def456', url)
        self.assertIn('[adresse retirée] (HTTP 500)', url)
        self.assertEqual(TL.scrub('Basic bien, basique'), 'Basic bien, basique')    # un mot ordinaire reste
        self.assertNotIn('QWxhZGRpbjpvcGVuIHNlc2FtZQ', TL.scrub('Basic QWxhZGRpbjpvcGVuIHNlc2FtZQ=='))
        self.assertEqual(TL.scrub(home + 'X\\a', paths=[(home, '%USERPROFILE%')]), home + 'X\\a')   # autre dossier

    def made(self):
        TL = transcript()
        from vectordrive.agent import credits as CR
        a = TL.new_record('mistral', 'mistral-large-latest', '9.9.9')
        TL.add_message(a, 'user', 'Dessine une plaque\nde 120 mm')
        ex = TL.start_exchange(a, 'Dessine une plaque\nde 120 mm', 'mistral', 'mistral-large-latest', '9.9.9')
        TL.add_usage(ex, 'mistral', 'mistral-large-latest', {'in': 1000, 'out': 500}, CR.PRICES, '$', 'office')
        TL.finish(a, ex)
        b = TL.new_record('anthropic', 'claude-haiku-5-5', '9.9.9')
        ex2 = TL.start_exchange(b, 'x' * 200, 'anthropic', 'claude-haiku-5-5', '9.9.9')
        TL.add_usage(ex2, 'anthropic', 'claude-haiku-5-5', {'in': 10000, 'out': 2000}, CR.PRICES, '$', 'office')
        TL.finish(b, ex2)
        store = TL.put(TL.put(None, TL.frozen(a)), TL.frozen(b))
        return TL, CR, store, a, b

    def test_summary_of_made_up_exchanges(self):
        """Le résumé : chaque demande (date, première ligne, modèle, coût), le total et le total par modèle ; les
        crédits d'avant comptés dans le total du document."""
        TL, CR, store, a, b = self.made()
        self.assertIs(TL.active(store)['id'], b['id'])
        rows = TL.requests(store)
        self.assertEqual([r['demande'] for r in rows][0], 'Dessine une plaque')
        self.assertEqual(len(rows[1]['demande']), TL.SHORT)
        self.assertAlmostEqual(rows[0]['cout'], 0.005)
        self.assertAlmostEqual(rows[1]['cout'], 0.002)
        t = TL.totals(store)
        self.assertAlmostEqual(t['total'], 0.007)
        self.assertEqual(t['par_modele']['mistral:mistral-large-latest']['demandes'], 1)
        text = TL.summary_text(store, None, '$', ',')
        for part in ('Dessine une plaque', 'mistral-large-latest', '0,0050 $', 'claude-haiku-5-5', '0,0020 $',
                     '0,0070 $'):
            self.assertIn(part, text)
        credits = CR.add(None, 'mistral', 'mistral-large-latest', {'in': 1000, 'out': 500}, CR.PRICES)
        credits = CR.add(credits, 'anthropic', 'claude-haiku-5-5', {'in': 10000, 'out': 2000}, CR.PRICES)
        credits = CR.add(credits, 'mistral', 'mistral-large-latest', {'in': 1_000_000}, CR.PRICES)   # d'avant
        t = TL.totals(store, credits)
        self.assertAlmostEqual(t['total'], 2.007)
        self.assertAlmostEqual(t['hors'], 2.0)
        md = TL.summary_text(store, credits, '$', ',', md=True)
        self.assertTrue(md.startswith('# '))
        self.assertIn('2,01 $', md)

    def test_bounds(self):
        """Un message trop long tronqué (et dit), une ligne d'outil bornée, les plus anciens messages retirés au-delà
        de la borne, au plus tant de conversations par dessin."""
        TL = transcript()
        r = TL.new_record('mistral', 'm', '1')
        m = TL.add_message(r, 'assistant', 'a' * (TL.MAX_TEXT + 500))
        self.assertEqual(m['tronque'], 500)
        self.assertIn('500', m['texte'])
        self.assertLess(len(m['texte']), TL.MAX_TEXT + 100)
        t = TL.add_message(r, 'tool', 'list_objects — ' + 'z' * 2000, tool='list_objects')
        self.assertLess(len(t['texte']), TL.MAX_TOOL + 100)
        for _i in range(TL.MAX_CONVERSATION_CHARS // TL.MAX_TEXT + 10):
            TL.add_message(r, 'user', 'u' * TL.MAX_TEXT)
        self.assertGreater(r['retires'], 0)
        self.assertLessEqual(sum(len(x['texte']) for x in r['messages']), TL.MAX_CONVERSATION_CHARS)
        store = None
        for _i in range(TL.MAX_CONVERSATIONS + 3):
            store = TL.put(store, TL.new_record('mistral', 'm', '1'))
        self.assertEqual(len(TL.conversations(store)), TL.MAX_CONVERSATIONS)
        self.assertEqual(store['retirees'], 3)

    def test_old_data(self):
        """Rien, une donnée abîmée ou les seuls crédits : lus sans erreur, les crédits font le total."""
        TL = transcript()
        from vectordrive.agent import credits as CR
        for bad in (None, {}, [], 'x', {'conversations': 'x'}, {'conversations': [1, {'id': 3}]}):
            self.assertEqual(TL.conversations(bad), [])
            self.assertIsNone(TL.active(bad))
        # une conversation abîmée (écrite à la main, autre format) : assainie, jamais d'exception plus loin
        hurt = {'conversations': [{'id': 'c', 'messages': [1, {'role': 5, 'texte': 7}], 'echanges': [1, {
            'debut': 3, 'jetons': {'entree': 'beaucoup', 'sortie': None, 'cache': [], 'ecrit': -4}, 'tours': 'x',
            'cout': 'cher', 'modele': 9}], 'retires': 'x', 'reglages': 'x'}], 'retirees': 'x'}
        c = TL.active(hurt)
        self.assertEqual(c['messages'], [{'t': '', 'role': 'note', 'texte': ''}])
        self.assertEqual(c['echanges'][0]['jetons'], {'entree': 0, 'sortie': 0, 'cache': 0, 'ecrit': 0})
        self.assertIsNone(c['echanges'][0]['cout'])
        self.assertEqual(TL.requests(hurt)[0]['tours'], 0)
        self.assertIn('Demandes', TL.summary_text(hurt, {'cout': 'x', 'par_modele': 'x'}, '$', ','))
        self.assertEqual(TL.log_of(c), [])
        rec = TL.frozen(c)
        TL.add_message(rec, 'user', 'suite')
        ex = TL.start_exchange(rec, 'suite', 'mistral', 'm', '1')
        TL.add_usage(ex, 'mistral', 'm', {'in': 3}, {}, '$', 'office')
        self.assertEqual(len(TL.conversations(TL.put(hurt, rec))[0]['echanges']), 2)
        # des dates hors de 1970-3000 (astimezone lève OSError sous Windows) ou illisibles : vidées, jamais d'erreur
        dates = ('0001-01-01T00:00:00', '9999-12-31T23:59:59+00:00', '1969-12-31T23:00:00', 'hier', 12)
        odd = {'conversations': [{'id': 'd', 'debut': d, 'maj': d, 'messages': [{'role': 'user', 't': d}],
                                  'echanges': [{'debut': d, 'fin': d}]} for d in dates]}
        for c in TL.conversations(odd):
            self.assertEqual((c['debut'], c['maj'], c['messages'][0]['t'], c['echanges'][0]['debut']),
                             ('', '', '', ''))
        for d in dates:
            self.assertEqual(TL.when_text(d), '')
        self.assertEqual(len(TL.requests(odd)), len(dates))
        self.assertIn('Demandes', TL.summary_text(odd, None, '$', ','))
        ok = '2026-12-07T14:03:12+01:00'
        self.assertEqual(TL.conversations({'conversations': [{'id': 'e', 'debut': ok}]})[0]['debut'], ok)

    def test_prices_source(self):
        """La source du tarif, comme `credits.prices` prend les prix : réglages lisibles (même d'une autre forme :
        alors sans prix, sans « relevé »), sinon les prix d'office."""
        TL = transcript()
        from vectordrive.agent import credits as CR

        class St:
            def __init__(self, v):
                self.v = v

            def value(self, _k, default=None):
                return self.v
        self.assertEqual(TL.price_source(St('')), 'office')
        self.assertEqual(TL.price_source(St('pas du json')), 'office')
        self.assertEqual(TL.price_source(St('[]')), 'reglages')
        self.assertEqual(CR.prices(St('[]')), {})
        ex = TL.start_exchange(TL.new_record('mistral', 'm', '1'), 'x', 'mistral', 'm', '1')
        TL.add_usage(ex, 'mistral', 'm', {'in': 5}, {}, '$', 'office')
        self.assertNotIn('releve', ex['tarif'])
        self.assertIsNone(ex['cout'])
        self.assertEqual(TL.scrub('(voir https://a.example/x?key=1). Fin'), '(voir [adresse retirée]). Fin')
        credits = CR.add(None, 'mistral', 'mistral-small-latest', {'in': 1_000_000}, CR.PRICES)
        t = TL.totals(None, credits)
        self.assertAlmostEqual(t['total'], 0.2)
        self.assertAlmostEqual(t['hors'], 0.2)
        self.assertIn('0,20 $', TL.summary_text(None, credits, '$', ','))


# --- dans la fenêtre ----------------------------------------------------------------------------------------
class Panel(unittest.TestCase):

    def setUp(self):
        transcript()
        self.base = pathlib.Path(tempfile.mkdtemp())
        env = mock.patch.dict(os.environ, {'VECTORDRIVE_ASSISTANT_DIR': str(self.base / 'assistant'),
                                           'VECTORDRIVE_MEMORY': str(self.base / 'memoire.md')})
        env.start()
        self.addCleanup(env.stop)
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        if not self.w.docs:
            self.w.new_document()
        self.addCleanup(self.forget)
        self.addCleanup(self.clean)
        doc = self.w.canvas.doc
        doc.add(Shape(path=geom.Path([geom.rect(0, 0, 20, 10)]), tool=0))
        self.p = self.w.show_assistant_panel()
        self.p.keys = Keys()
        self.p.provider.setCurrentIndex(self.p.provider.findData('mistral'))
        self.p.mode.setCurrentIndex(self.p.mode.findData('avance'))
        self.p.model.setEditText('mistral-large-latest')
        self.bodies, self.queue = [], []

    def clean(self):
        self.p.wait(10)
        self.p.shutdown()
        self.w.modified = False
        for t in self.w.docs:
            t.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def forget(self):
        try:
            st = self.w.settings
            for k in ('assistant/mode', 'assistant/fournisseur', 'assistant/modele_mistral',
                      'assistant/conversations_document'):
                st.remove(k)
        except RuntimeError:
            pass

    def send(self, body):
        """Le fournisseur simulé (le même pour toute la discussion) : les réponses mises en file par `ask`."""
        self.bodies.append(json.loads(json.dumps(body)))
        return self.queue.pop(0) if self.queue else reply('Fini.', usage(10, 1))

    def ask(self, text, replies):
        self.queue = list(replies)
        self.p.client_for = lambda _p: self.send
        self.assertTrue(self.p.send(text))
        self.assertTrue(self.p.wait(20))

    def two_requests(self):
        home = str(pathlib.Path.home())
        self.ask(f'Dessine un carré\nma clé {KEY} et {home}\\Documents\\x.vdz',
                 [call('list_objects', 'k1', usage(1000, 100)),
                  reply(f'Fait. Copie : {home}\\Documents\\copie.vdz ; Bearer abcdefghijklmnopqrstuv',
                        usage(2000, 400))])
        self.ask('Agrandis-le de 10 %', [reply('Agrandi.', usage(500, 50))])

    def saved(self, path):
        from vectordrive.io import native
        native.write(self.w.canvas.doc, path)
        with zipfile.ZipFile(path) as z:
            raw = z.read('document.json').decode('utf-8')
        return raw, json.loads(raw)['extra']

    def test_round_trip_in_the_vdz(self):
        """Dans le .vdz : messages horodatés (ISO 8601 et fuseau), rôles, outils résumés ; fournisseur, modèle, version,
        réglages ; jetons et coût de chaque demande, devise et source du tarif — jamais la clé, un jeton ni un chemin
        du profil. Relu par le lecteur du .vdz (celui des versions d'avant : la clé y est gardée sans être lue)."""
        TL = transcript()
        import vectordrive
        from vectordrive.agent import credits as CR
        from vectordrive.io import native
        self.two_requests()
        path = str(self.base / 'conv.vdz')
        raw, extra = self.saved(path)
        self.assertNotIn(KEY, raw)
        self.assertNotIn('abcdefghijklmnopqrstuv', raw)
        for v in profile_variants():
            self.assertNotIn(v, raw.lower())
        convs = TL.conversations(extra[TL.KEY])
        self.assertEqual(len(convs), 1)
        c = convs[0]
        self.assertEqual((c['fournisseur'], c['modele'], c['version']),
                         ('mistral', 'mistral-large-latest', vectordrive.__version__))
        self.assertEqual(c['reglages']['tours_max'], self.p._option('assistant/tours_max'))
        self.assertNotIn('url', json.dumps(c['reglages']))
        roles = [m['role'] for m in c['messages']]
        self.assertEqual(roles[:4], ['user', 'tool', 'assistant', 'user'])
        self.assertTrue(all(ISO.match(m['t']) for m in c['messages']), [m['t'] for m in c['messages']])
        self.assertEqual(c['messages'][0]['texte'].splitlines()[0], 'Dessine un carré')
        self.assertEqual(c['messages'][1]['outil'], 'list_objects')
        e1, e2 = c['echanges']
        self.assertTrue(ISO.match(e1['debut']) and ISO.match(e1['fin']))
        self.assertEqual(e1['demande'], 'Dessine un carré')
        self.assertEqual(e1['jetons'], {'entree': 3000, 'sortie': 500, 'cache': 0, 'ecrit': 0})
        self.assertEqual(e1['tours'], 2)
        self.assertAlmostEqual(e1['cout'], (3000 * 2.0 + 500 * 6.0) / 1e6)
        self.assertEqual(e1['devise'], '$')
        self.assertEqual(e1['tarif']['source'], 'office')
        self.assertEqual(e1['tarif']['releve'], TL.PRICES_DATE)
        self.assertAlmostEqual(e2['cout'], (500 * 2.0 + 50 * 6.0) / 1e6)
        again = native.read(path)
        self.assertEqual(again.extra[TL.KEY], extra[TL.KEY])
        self.assertAlmostEqual(again.extra[CR.KEY]['cout'], e1['cout'] + e2['cout'])

    def test_reopened_and_continued(self):
        """Rouvert, le .vdz remontre sa conversation la plus récente dans l'onglet Assistant de son dessin ; la
        demande suivante la poursuit (le modèle reçoit le résumé de ce qui a été dit) et s'y ajoute."""
        TL = transcript()
        from vectordrive.io import native
        self.two_requests()
        self.p.new_chat()
        self.ask('Ajoute un cercle', [reply('Cercle ajouté.', usage(100, 10))])
        path = str(self.base / 'rouvert.vdz')
        _raw, extra = self.saved(path)
        first, last = TL.conversations(extra[TL.KEY])
        self.assertEqual(len(first['echanges']), 2)
        self.assertEqual(len(last['echanges']), 1)
        self.w._open_in_tab(native.read(path), path)
        shown = self.p.view.toPlainText()
        self.assertIn('Ajoute un cercle', shown)
        self.assertIn('Cercle ajouté.', shown)
        self.assertNotIn('Dessine un carré', shown)
        self.assertIn('reprise du document', shown)
        self.bodies.clear()
        self.ask('Et un deuxième', [reply('Deux cercles.', usage(100, 10))])
        sent = self.bodies[0]['messages'][-1]['content']
        self.assertIn('earlier_conversation', sent)
        self.assertIn('Unverified history', sent)                 # relue d'un fichier : dite non vérifiée
        self.assertIn('Ajoute un cercle', sent)
        convs = TL.conversations(self.w.canvas.doc.extra[TL.KEY])
        self.assertEqual(len(convs), 2)
        self.assertEqual(convs[-1]['id'], last['id'])
        self.assertEqual([e['demande'] for e in convs[-1]['echanges']], ['Ajoute un cercle', 'Et un deuxième'])
        self.assertTrue(self.w.modified)
        self.assertTrue(self.p.show_saved(first['id']))      # l'autre conversation, choisie dans le résumé
        self.assertIn('Dessine un carré', self.p.view.toPlainText())

    def test_summary_in_the_panel(self):
        """« Résumé des demandes » : chaque demande (première ligne, modèle, coût), le total du document et par modèle
        ; copié en texte, exporté en .md."""
        transcript()
        self.two_requests()
        self.p.btn_summary.setChecked(True)
        self.assertTrue(self.p.summary_box.isVisibleTo(self.p))
        text = self.p.summary_view.toPlainText()
        for part in ('Dessine un carré', 'Agrandis-le de 10 %', 'mistral-large-latest', '0,0090 $', '0,0013 $',
                     'Total du document : 0,01 $', 'Par modèle', 'mistral:mistral-large-latest'):
            self.assertIn(part, text)
        self.assertNotIn(KEY, text)
        self.assertEqual(self.p.copy_summary().strip(), QApplication.clipboard().text().strip())
        md = self.p.export_summary(str(self.base / 'resume'))
        body = pathlib.Path(md).read_text(encoding='utf-8')
        self.assertTrue(md.endswith('.md'))
        self.assertTrue(body.startswith('# '))
        self.assertIn('Agrandis-le de 10 %', body)
        self.assertEqual(self.p.saved_list.count(), 1)

    def test_old_vdz_with_credits_only(self):
        """Un .vdz d'avant, sans conversation (seulement ses crédits) : ouvert sans erreur, rien de remontré, ses
        crédits dans le total du résumé."""
        transcript()
        from vectordrive.agent import credits as CR
        from vectordrive.io import native
        old = Document()
        old.extra[CR.KEY] = CR.add(None, 'mistral', 'mistral-small-latest', {'in': 1_000_000}, CR.PRICES)
        path = str(self.base / 'ancien.vdz')
        native.write(old, path)
        self.w._open_in_tab(native.read(path), path)
        self.assertEqual(self.p.view.toPlainText().strip(), '')
        text = self.p.summary_text()
        self.assertIn('Total du document : 0,20 $', text)
        self.assertIn('dépenses d’avant', text)

    def test_provider_error_with_an_address(self):
        """Une erreur du fournisseur qui cite une adresse à secret (utilisateur:mot de passe, ?key=) : la note gardée
        dit « [adresse retirée] », rien de l'adresse dans le fichier."""
        TL = transcript()

        def fails(body):
            raise RuntimeError('refusé par https://moi:motdepasse@serveur.example/v1?key=abc123def456')
        self.p.client_for = lambda _p: fails
        self.assertTrue(self.p.send('Dessine un carré'))
        self.assertTrue(self.p.wait(20))
        raw, extra = self.saved(str(self.base / 'erreur.vdz'))
        for secret in ('motdepasse', 'abc123def456', 'serveur.example'):
            self.assertNotIn(secret, raw)
        c = TL.active(extra[TL.KEY])
        self.assertEqual(c['messages'][-1]['role'], 'note')
        self.assertIn('[adresse retirée]', c['messages'][-1]['texte'])
        self.assertTrue(self.p.btn_send.isEnabled())

    def test_damaged_conversation_never_blocks(self):
        """Un .vdz aux conversations abîmées : ouvert, remontré, poursuivi sans erreur ; le panneau n'est jamais
        bloqué, même si l'enregistrement tombe en panne."""
        TL = transcript()
        from vectordrive.io import native
        old = Document()
        old.add(Shape(path=geom.Path([geom.rect(0, 0, 5, 5)]), tool=0))
        old.extra[TL.KEY] = {'conversations': [{'id': 'c', 'messages': [1, {'role': 'user', 'texte': 'Bonjour',
                                                                             't': '0001-01-01T00:00:00'}],
                                                'debut': '9999-12-31T23:59:59+00:00',
                                                'echanges': [1, {'jetons': 'x', 'cout': 'cher',
                                                                 'debut': '0001-01-01T00:00:00'}]}]}
        path = str(self.base / 'abime.vdz')
        native.write(old, path)
        self.w._open_in_tab(native.read(path), path)
        self.assertIn('Bonjour', self.p.view.toPlainText())
        self.assertFalse(self.p.saved_list.signalsBlocked())
        self.assertEqual(self.p.saved_list.count(), 1)
        self.assertIn('Demandes', self.p.copy_summary())
        self.ask('Suite', [reply('Oui.', usage(10, 1))])
        c = TL.active(self.w.canvas.doc.extra[TL.KEY])
        self.assertEqual(c['id'], 'c')
        self.assertEqual(c['echanges'][-1]['demande'], 'Suite')
        with mock.patch.object(TL, 'add_message', side_effect=ValueError('panne')):
            self.ask('Encore', [reply('Oui.', usage(10, 1))])
        self.assertTrue(self.p.btn_send.isEnabled())
        self.assertIn('Oui.', self.p.view.toPlainText())

    def test_option_off_writes_nothing(self):
        """Réglage « Enregistrer les conversations dans le document » décoché : rien n'est écrit (les crédits, si)."""
        TL = transcript()
        from vectordrive.agent import credits as CR
        from vectordrive.ui.options import BY_KEY, value
        self.assertIn(TL.OPTION, BY_KEY)
        self.assertTrue(value(self.w.settings, TL.OPTION))
        self.w.settings.setValue(TL.OPTION, False)
        self.ask('Dessine un carré', [reply('Fait.', usage(100, 10))])
        self.assertNotIn(TL.KEY, self.w.canvas.doc.extra)
        self.assertIn(CR.KEY, self.w.canvas.doc.extra)

    def test_clear(self):
        """« Effacer la conversation du document » (panneau et F10 › Assistant) : ses conversations retirées, ses
        crédits gardés ; la demande suivante commence une nouvelle conversation."""
        TL = transcript()
        from vectordrive.agent import credits as CR
        self.two_requests()
        self.assertIn(TL.KEY, self.w.canvas.doc.extra)
        self.w.modified = False
        self.assertTrue(self.p.clear_saved())
        self.assertNotIn(TL.KEY, self.w.canvas.doc.extra)
        self.assertIn(CR.KEY, self.w.canvas.doc.extra)
        self.assertTrue(self.w.modified)
        self.assertFalse(self.p.clear_saved())
        self.ask('Encore', [reply('Oui.', usage(10, 1))])
        convs = TL.conversations(self.w.canvas.doc.extra[TL.KEY])
        self.assertEqual(len(convs), 1)
        self.assertEqual([e['demande'] for e in convs[0]['echanges']], ['Encore'])
        self.p.clear_hook = lambda: False                 # la question, répondue « non » : rien d'effacé
        self.assertFalse(self.p.clear_saved(ask=True))
        self.assertIn(TL.KEY, self.w.canvas.doc.extra)
        dlg = self.w.options_dialog(exec_dialog=False, page='Assistant')
        try:
            self.assertEqual(dlg.assistant_clear_conversations.text(), 'Effacer la conversation du document')
            dlg.confirm_clear = lambda: False
            dlg.assistant_clear_conversations.click()
            self.assertIn(TL.KEY, self.w.canvas.doc.extra)
            dlg.confirm_clear = lambda: True
            dlg.assistant_clear_conversations.click()
            self.assertNotIn(TL.KEY, self.w.canvas.doc.extra)
        finally:
            dlg.reject()
            dlg.deleteLater()

    def test_never_copied(self):
        """Ni dans un modèle de dessin, ni dans un export de la sélection, ni dans l'onglet dupliqué."""
        TL = transcript()
        import inspect
        from vectordrive.io import doc_templates
        from vectordrive.ui import export_dialog
        self.assertIn(TL.KEY, export_dialog._NOT_EXPORTED)
        self.assertIn(repr(TL.KEY), inspect.getsource(doc_templates.save))
        self.w.canvas.doc.extra[TL.KEY] = TL.put(None, TL.new_record('mistral', 'm', '1'))
        n = len(self.w.docs)
        self.w.duplicate_tab()
        self.assertEqual(len(self.w.docs), n + 1)
        self.assertNotIn(TL.KEY, self.w.canvas.doc.extra)


if __name__ == '__main__':
    unittest.main()
