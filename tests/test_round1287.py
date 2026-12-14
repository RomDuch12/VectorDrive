"""Round « rassist » (demande du 05/12) : « Assistant IA : se bloque régulièrement car trop d'éléments (dépenses pour
aucun résultat) trouver un moyen de lui structurer la demande qui lui est faite ainsi que son contexte ».
La demande cadrée (intention, objet, résumé du dessin, limites), les outils selon la demande, les résultats d'outils
raccourcis, la discussion résumée, le budget, le délai, le contexte du modèle local, la grosse demande annoncée.
Aucun appel réel : des clients simulés ; aucune clé du poste."""
import itertools
import json
import os
import pathlib
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rassist.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ['VECTORDRIVE_KEYS_MEMORY'] = '1'

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

import tests  # noqa: E402,F401
from vectordrive.agent import chat  # noqa: E402
from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Shape  # noqa: E402

BEFORE = 'avant : ni demande cadrée, ni garde-fous (budget, délai, résultats raccourcis, discussion résumée)'
BIG = json.dumps({'objects': [{'id': f'o{i}', 'type': 'shape', 'bbox': [i, i, i + 1, i + 1]} for i in range(3000)],
                  'total': 3000})


def framing():
    try:
        from vectordrive.agent import framing as FR
    except ImportError:
        raise AssertionError(BEFORE) from None
    return FR


class Tools:
    """`add` rend un id ; `big` une longue liste d'objets (JSON) ; tout appel noté."""

    def __init__(self, names=('add', 'big')):
        self.names, self.calls = names, []

    def specs(self):
        sch = {'type': 'object', 'properties': {'w': {'type': 'number'}}, 'required': []}
        return [{'name': n, 'description': f'tool {n}', 'inputSchema': sch} for n in self.names]

    def call(self, name, args):
        self.calls.append(name)
        return [{'type': 'text', 'text': BIG if name == 'big' else '{"id": "o1"}'}]


def call(name, k, usage=None):
    r = {'choices': [{'message': {'role': 'assistant', 'content': '', 'tool_calls': [
        {'id': k, 'type': 'function', 'function': {'name': name, 'arguments': '{}'}}]}, 'finish_reason': 'tool_calls'}]}
    if usage:
        r['usage'] = usage
    return r


def reply(text, usage=None):
    r = {'choices': [{'message': {'role': 'assistant', 'content': text}, 'finish_reason': 'stop'}]}
    if usage:
        r['usage'] = usage
    return r


class Mistral:
    """Un serveur « chat completions » simulé : les réponses données, puis (sans fin) des appels de `tool`."""

    def __init__(self, answers=(), tool='add', usage=None):
        self.answers, self.tool, self.usage, self.bodies = list(answers), tool, usage, []

    def __call__(self, body):
        self.bodies.append(json.loads(json.dumps(body)))
        if self.answers:
            return self.answers.pop(0)
        return call(self.tool, f'k{len(self.bodies)}', self.usage)


def mistral(fake, tools=None, **kw):
    return chat.Conversation('mistral', '', 'cle-d-essai', tools or Tools(), client=fake, **kw)


# --- Claude simulé ----------------------------------------------------------------------------------------------
class Stream:
    def __init__(self, msg):
        self.msg = msg

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        return iter(())

    def get_final_message(self):
        return self.msg


class TooLong(Exception):
    status_code = 400


class Claude:
    def __init__(self, turns):
        self.turns, self.requests = list(turns), []
        self.messages = self

    def stream(self, **kw):
        self.requests.append({**kw, 'messages': list(kw['messages'])})
        t = self.turns.pop(0)
        if isinstance(t, Exception):
            raise t
        content, stop = t
        return Stream(NS(content=content, stop_reason=stop))


def text_block(t):
    return NS(type='text', text=t)


def use_block(i, name):
    return NS(type='tool_use', id=i, name=name, input={})


class Framing(unittest.TestCase):

    def test_analyse_and_tools_left_out(self):
        """L'intention, l'objet, les cotes : reconnus sans appel au modèle ; les groupes d'outils sans rapport
        laissés ; une demande sans intention reconnue garde tout ce que les réglages permettent."""
        FR = framing()
        a = FR.analyse('Prépare la FAO de la sélection : gravure 0,2 mm', selection=2)
        self.assertIn('cam', a['intents'])
        self.assertEqual(a['target'], 'selection')
        self.assertIn('0,2 mm', a['constraints'])
        cut = FR.tools_without(a, ('memory',))
        self.assertNotIn('cam', cut)
        self.assertTrue({'memory', 'step', 'folders', 'scripts'} <= set(cut))
        self.assertNotIn('copies', cut)                 # la FAO garde les copies : le programme écrit (ragentpost)
        b = FR.analyse('Agrandis le logo de 10 %')
        self.assertEqual(b['intents'], ['edit'])
        self.assertIn('cam', FR.tools_without(b))
        self.assertIn('copies', FR.tools_without(b))    # hors FAO : les copies restent retirées (ragentpost)
        self.assertEqual(FR.tools_without(FR.analyse('bonjour'), ('scripts',)), ('scripts',))
        self.assertTrue(FR.analyse('Combien de cercles ?')['question'])

    def test_compose_keeps_the_words(self):
        FR = framing()
        a = FR.analyse('Dessine un rectangle de 40 × 20 mm')
        t = FR.compose('Dessine un rectangle de 40 × 20 mm', a, 'objects: 0', 'This request: at most 5 model turns.')
        for part in ('<request>', 'intent: draw new shapes', '40 × 20 mm', '<drawing>\nobjects: 0',
                     '<limits>', '<user>\nDessine un rectangle de 40 × 20 mm\n</user>'):
            self.assertIn(part, t)
        self.assertEqual(FR.user_words(t), 'Dessine un rectangle de 40 × 20 mm')

    def test_shrink_result_keeps_json(self):
        """Un long résultat : JSON gardé, sa liste raccourcie, ce qui manque dit ; les points d'un contour plutôt que
        la liste des contours ; un texte coupé, la fin dite."""
        FR = framing()
        out = FR.shrink_result(BIG, 5000)
        self.assertLess(len(out), 5600)
        got = json.loads(out)
        self.assertLess(len(got['objects']), 3000)
        self.assertEqual(got['total'], 3000)
        self.assertIn('of 3000 items kept', got['_shortened'])
        shape = json.dumps({'id': 's', 'contours': [{'closed': True, 'points': [[i, i] for i in range(5000)]}]})
        got = json.loads(FR.shrink_result(shape, 3000))
        self.assertEqual(len(got['contours']), 1)
        self.assertLess(len(got['contours'][0]['points']), 5000)
        cut = FR.shrink_result('x' * 50000, 1000)
        self.assertLess(len(cut), 1300)
        self.assertIn('1000 of 50000 characters', cut)
        self.assertEqual(FR.shrink_result('court', 1000), 'court')

    def test_estimate_counts_pictures_apart(self):
        FR = framing()
        pic = {'type': 'image', 'data': 'A' * 400000}
        self.assertEqual(FR.estimate([pic]), FR.estimate([{'type': 'image'}]) + FR.IMAGE_TOKENS)
        self.assertAlmostEqual(FR.estimate('a' * 3500), 1000, delta=5)


class Guards(unittest.TestCase):

    def test_tool_results_shortened_by_default(self):
        """Un résultat d'outil de 100 000 caractères ne part plus tel quel : raccourci (réglage d'office), en
        JSON, le modèle le sait."""
        fake = Mistral([call('big', 'k1'), reply('Fait.')])
        c = mistral(fake)
        self.assertEqual(c.send('liste'), 'Fait.')
        sent = fake.bodies[1]['messages'][-1]['content']
        self.assertGreater(len(BIG), 100000)
        self.assertLess(len(sent), 11000, BEFORE)
        self.assertIn('_shortened', json.loads(sent))

    def test_budget_stops_cleanly_and_says_what_was_done(self):
        """Le budget de la demande atteint : arrêt avant le tour suivant (pas 40 tours payés), la note dite, les
        outils faits retenus ; « continue » reprend la même discussion."""
        fake = Mistral(usage={'prompt_tokens': 12000, 'completion_tokens': 100})
        c = mistral(fake)
        c.budget = 20000
        out = c.send('fais tout')
        self.assertEqual(len(fake.bodies), 2, BEFORE)
        self.assertEqual(c.notes, ['budget'])
        self.assertIn('budget', out)
        self.assertEqual(c.done, [('add', False), ('add', False)])
        self.assertIn('budget', chat.STOPS)
        fake.answers = [reply('Repris.')]
        self.assertEqual(c.send('continue'), 'Repris.')
        roles = [m['role'] for m in fake.bodies[-1]['messages']]
        self.assertEqual(roles, ['system', 'user', 'assistant', 'tool', 'assistant', 'tool', 'assistant', 'user'])

    def test_budget_counts_estimates_without_usage(self):
        """Un fournisseur qui ne rend pas ses jetons : la demande est estimée, le budget tient quand même."""
        fake = Mistral(tool='big')
        c = mistral(fake)
        c.budget = 8000
        c.send('liste')
        self.assertEqual(c.notes, ['budget'], BEFORE)
        self.assertLess(len(fake.bodies), 6)

    def test_deadline(self):
        fake = Mistral()
        c = mistral(fake, deadline=120)
        framing()
        with mock.patch.object(chat, 'monotonic', side_effect=itertools.count(0, 50)):
            c.send('long')
        self.assertEqual(c.notes, ['time'])
        self.assertEqual(len(fake.bodies), 2)

    def test_turn_limit_reports_the_tools(self):
        fake = Mistral()
        c = mistral(fake, max_steps=3)
        c.send('boucle')
        self.assertEqual(c.notes, ['steps'])
        self.assertEqual(len(c.done), 3, BEFORE)

    def test_history_compacted_before_the_next_request(self):
        """Une discussion trop longue : remplacée par son résumé (demandes, outils, réponses), donné avec la demande
        suivante — le tour suivant ne renvoie plus tout."""
        fake = Mistral([call('big', 'k1'), reply('Il y a 3000 objets.')])
        c = mistral(fake)
        c.send('Combien d’objets en premier ?')
        c.history_tokens = 1000
        fake.answers = [reply('Bien.')]
        self.assertEqual(c.send('Et maintenant ?'), 'Bien.')
        body = fake.bodies[-1]
        self.assertEqual([m['role'] for m in body['messages']], ['system', 'user'], BEFORE)
        user = body['messages'][1]['content']
        self.assertTrue(user.startswith('<earlier_conversation>'))
        for part in ('Combien d’objets en premier ?', 'big', 'Il y a 3000 objets.'):
            self.assertIn(part, user)
        self.assertTrue(user.endswith('Et maintenant ?'))
        self.assertEqual(c.notes, ['compact'])

    def test_too_long_for_the_model_is_compacted_and_retried(self):
        """Claude refuse la discussion, trop longue : résumée puis refaite une fois (avant : la demande restait
        collée, chaque demande suivante échouait encore)."""
        fake = Claude([([use_block('a', 'add')], 'tool_use'), ([text_block('Un.')], 'end_turn'),
                       TooLong('prompt is too long: 1200000 tokens > 1000000 maximum'),
                       ([text_block('Deux.')], 'end_turn')])
        c = chat.Conversation('anthropic', '', 'cle', Tools(), client=fake)
        self.assertEqual(c.send('premier'), 'Un.')
        self.assertEqual(c.send('second'), 'Deux.', BEFORE)
        self.assertEqual(c.notes, ['compact'])
        last = fake.requests[-1]['messages']
        self.assertEqual(len(last), 1)
        self.assertIn('premier', last[0]['content'])
        self.assertNotIn('- user: second', last[0]['content'], 'la demande refaite n’est pas dans le résumé')
        self.assertTrue(last[0]['content'].endswith('second'))

    def test_overflow_only_for_a_conversation_too_long(self):
        """Seule une discussion trop longue pour le modèle est résumée puis refaite ; un `max_tokens` refusé (il
        dit aussi « maximum ») remonte tel quel."""
        framing()
        self.assertTrue(chat.overflow(TooLong('prompt is too long: 1200000 tokens > 1000000 maximum')))
        self.assertFalse(chat.overflow(TooLong('max_tokens: 200000 > 128000, which is the maximum allowed')))
        self.assertFalse(chat.overflow(Exception('prompt is too long')))

    def test_limit_keeps_what_was_said(self):
        """Arrêtée par le budget : le texte déjà dit par le modèle reste au journal (le résumé le reprendra)."""
        first = call('add', 'k1', {'prompt_tokens': 30000, 'completion_tokens': 10})
        first['choices'][0]['message']['content'] = 'Je commence par le cadre.'
        fake = Mistral([first])
        c = mistral(fake)
        c.budget = 20000
        out = c.send('fais le cadre')
        self.assertEqual(c.notes, ['budget'], BEFORE)
        self.assertTrue(out.startswith('Je commence par le cadre.'))
        self.assertEqual(c.log[-1], ('assistant', 'Je commence par le cadre.'))

    def test_too_long_mid_request_keeps_the_tools_done(self):
        """Refusée trop longue au milieu d'une demande : la demande et ses outils gardés hors du résumé, le modèle
        sait ce qui est déjà fait (jamais deux fois)."""
        fake = Claude([([text_block('Un.')], 'end_turn'), ([use_block('a', 'add')], 'tool_use'),
                       TooLong('prompt is too long: 1200000 tokens > 1000000 maximum'),
                       ([text_block('Fini.')], 'end_turn')])
        tools = Tools()
        c = chat.Conversation('anthropic', '', 'cle', tools, client=fake)
        c.send('premier')
        self.assertEqual(c.send('second'), 'Fini.', BEFORE)
        self.assertEqual(tools.calls, ['add'])
        last = fake.requests[-1]['messages']
        self.assertEqual(len(last), 1)
        head, rest = last[0]['content'].split('</earlier_conversation>')
        self.assertIn('premier', head)
        self.assertNotIn('second', head)
        self.assertTrue(rest.strip().startswith('second'))
        self.assertIn('Already done for this request', rest)
        self.assertIn('add', rest.split('Already done')[1])
        self.assertEqual(c.log[0][0], 'summary')
        self.assertIn(('user', 'second'), c.log)
        self.assertIn(('tool', 'add', False), c.log)

    def test_retool_claude_compacts_others_keep(self):
        """D'autres outils pour la suite : Claude résume d'abord (jamais d'outils changés au milieu d'une
        discussion : ses raisonnements n'y valent plus) ; Mistral garde la discussion."""
        fake = Claude([([text_block('Un.')], 'end_turn'), ([text_block('Deux.')], 'end_turn')])
        c = chat.Conversation('anthropic', '', 'cle', Tools(), client=fake)
        c.send('premier')
        c.retool(Tools(('add', 'big', 'cam')))
        self.assertEqual(c._backend.messages, [])
        c.send('second')
        r = fake.requests[-1]
        self.assertEqual([t['name'] for t in r['tools']], ['add', 'big', 'cam'])
        self.assertTrue(r['messages'][0]['content'].startswith('<earlier_conversation>'))
        m = Mistral([reply('Un.'), reply('Deux.')])
        c2 = mistral(m)
        c2.send('premier')
        c2.retool(Tools(('add', 'cam')))
        c2.send('second')
        self.assertEqual([m2['role'] for m2 in m.bodies[-1]['messages']], ['system', 'user', 'assistant', 'user'])
        self.assertEqual([t['function']['name'] for t in m.bodies[-1]['tools']], ['add', 'cam'])

    def test_local_model_context_guard(self):
        """Modèle local : résultats raccourcis à un quart de son contexte ; plein, la demande s'arrête et le dit
        (avant : Ollama coupait le début de la discussion sans rien dire, le modèle tournait en rond) ; la demande
        suivante part du résumé, pas de la discussion pleine."""
        bodies, answers = [], []

        def client(body):
            bodies.append(json.loads(json.dumps(body)))
            if answers:
                return answers.pop(0)
            return {'model': 'x', 'message': {'role': 'assistant', 'content': '', 'tool_calls': [
                {'function': {'name': 'big', 'arguments': {}}}]}, 'done': True, 'done_reason': 'stop'}
        c = chat.Conversation('local', '', 'ollama', Tools(), client=client, context=8192)
        c.send('liste')
        self.assertEqual(c.notes, ['context'], BEFORE)
        self.assertLess(len(bodies), 6)
        self.assertLessEqual(len(bodies[1]['messages'][-1]['content']), 8192 * 3.5 / 4 + 600)
        answers.append({'model': 'x', 'message': {'role': 'assistant', 'content': 'Bien.'}, 'done': True,
                        'done_reason': 'stop'})
        self.assertEqual(c.send('et après ?'), 'Bien.')
        msgs = bodies[-1]['messages']
        self.assertEqual([m['role'] for m in msgs], ['system', 'user'])
        self.assertTrue(msgs[1]['content'].startswith('<earlier_conversation>'))
        self.assertTrue(msgs[1]['content'].endswith('et après ?'))


class Panel(unittest.TestCase):

    def setUp(self):
        framing()
        self.base = pathlib.Path(tempfile.mkdtemp())
        env = mock.patch.dict(os.environ, {'VECTORDRIVE_ASSISTANT_DIR': str(self.base / 'assistant'),
                                           'VECTORDRIVE_MEMORY': str(self.base / 'memoire.md')})
        env.start()
        self.addCleanup(env.stop)
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        if not self.w.docs:
            self.w.new_document()
        self.addCleanup(self.forget)                     # après `clean` (dernier appelé) : rien ne reste écrit
        self.addCleanup(self.clean)
        doc = self.w.canvas.doc
        self.a = Shape(path=geom.Path([geom.rect(0, 0, 20, 10)]), tool=0)
        self.b = Shape(path=geom.Path([geom.rect(40, 0, 20, 10)]), tool=0)
        for s in (self.a, self.b):
            doc.add(s)
        self.p = self.w.show_assistant_panel()
        self.p.provider.setCurrentIndex(self.p.provider.findData('mistral'))
        self.p.mode.setCurrentIndex(self.p.mode.findData('avance'))
        self.p.model.setEditText('mistral-large-latest')
        self.bodies = []

    def clean(self):
        self.p.wait(10)
        self.p.shutdown()
        self.forget()
        self.w.modified = False
        for t in self.w.docs:
            t.modified = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def forget(self):
        try:
            self._forget(self.w.settings)
        except RuntimeError:                             # la fenêtre (et ses réglages) déjà détruite
            pass

    def _forget(self, st):
        for k in ('assistant/mode', 'assistant/fournisseur', 'assistant/modele_mistral', 'assistant/modele_anthropic',
                  'assistant/budget_demande', 'assistant/avertir_jetons', 'assistant/boutons'):
            st.remove(k)
        for k in st.allKeys():
            if k.startswith('ia_bouton_') or '/ia_bouton_' in k:
                st.remove(k)

    def client(self, replies, then=None):
        def send(body):
            self.bodies.append(json.loads(json.dumps(body)))
            if replies:
                return replies.pop(0)
            return then(len(self.bodies))
        self.p.client_for = lambda _p: send
        self.p.conv = None

    def test_doc_summary_is_short(self):
        FR = framing()
        doc = self.w.canvas.doc
        for i in range(300):
            doc.add(Shape(path=geom.Path([geom.rect(i, 0, 1, 1)]), tool=0))
        self.w.canvas.select([it for L in doc.layers for it in L.items])
        s = FR.doc_summary(self.w)
        self.assertLessEqual(len(s), 1500)
        self.assertIn('objects: 302', s)
        self.assertIn('selection (302)', s)
        self.assertIn('290 more', s)

    def test_request_framed_with_the_useful_tools(self):
        """Une demande tapée part cadrée (intention, sélection résumée, cotes, mots tapés) avec les outils du dessin
        seulement ; une demande suivante qui parle de FAO reprend les outils de la FAO, la discussion gardée."""
        self.w.canvas.select([self.a])
        self.client([reply('Fait.'), reply('Prêt.')])
        self.assertTrue(self.p.send('Agrandis la sélection de 10 %'))
        self.assertTrue(self.p.wait(20))
        first = self.bodies[0]
        user = first['messages'][-1]['content']
        for part in ('<request>', 'intent: change existing objects', 'the selection (1 object(s))', '10 %',
                     self.a.id, '<user>\nAgrandis la sélection de 10 %\n</user>'):
            self.assertIn(part, user, BEFORE)
        names = {t['function']['name'] for t in first['tools']}
        self.assertIn('move_objects', names)
        self.assertIn('run_command', names)
        self.assertFalse({'cam_add_operation', 'step_build', 'shape_search', 'save_copy'} & names)
        self.assertIn('Demande cadrée', self.p.view.toPlainText())
        self.assertIn('Agrandis la sélection de 10 %', self.p.view.toPlainText())
        self.assertTrue(self.p.send('Prépare la FAO'))
        self.assertTrue(self.p.wait(20))
        second = self.bodies[1]
        self.assertIn('cam_add_operation', {t['function']['name'] for t in second['tools']})
        self.assertEqual([m['role'] for m in second['messages']], ['system', 'user', 'assistant', 'user'])
        self.assertIn('unchanged since your previous request', second['messages'][-1]['content'])

    def test_each_tab_keeps_its_tools(self):
        """Deux onglets, deux discussions : les outils retirés retenus sur chacune (avant : sur le panneau, l'onglet
        revenu croyait avoir ceux de l'autre et « Prépare la FAO » partait sans les outils de la FAO)."""
        self.w.canvas.select([self.a])
        self.client([reply('Fait.'), reply('Prêt B.'), reply('Prêt A.')])
        self.assertTrue(self.p.send('Agrandis la sélection de 10 %'))
        self.assertTrue(self.p.wait(20))
        first = self.w.doc_index
        self.w.new_document()
        app.processEvents()
        self.assertNotEqual(self.w.doc_index, first)
        self.assertTrue(self.p.send('Prépare la FAO'))
        self.assertTrue(self.p.wait(20))
        self.w.switch_tab(first)
        app.processEvents()
        self.assertTrue(self.p.send('Prépare la FAO'))
        self.assertTrue(self.p.wait(20))

        def names(b):
            return {t['function']['name'] for t in b['tools']}
        self.assertNotIn('cam_add_operation', names(self.bodies[0]))
        self.assertIn('cam_add_operation', names(self.bodies[1]))
        self.assertIn('cam_add_operation', names(self.bodies[2]), BEFORE)
        self.assertEqual([m['role'] for m in self.bodies[2]['messages']], ['system', 'user', 'assistant', 'user'])

    def test_ai_button_gets_the_base_tools_back(self):
        """Un bouton IA (outils d'office, même discussion) après une demande cadrée : les outils de base reviennent
        (avant : il partait avec les outils réduits de la demande d'avant)."""
        from vectordrive.agent import ai_buttons as AB
        self.w.canvas.select([self.a])
        self.client([reply('Fait.'), reply('Bouton fait.')])
        self.assertTrue(self.p.send('Agrandis la sélection de 10 %'))
        self.assertTrue(self.p.wait(20))
        b = AB.AIButton(label='Essai', task='Range la sélection', new_chat=False)
        self.p._ai_buttons_changed(AB.load(self.w.settings) + [b])
        self.assertTrue(self.p.run_button(b.id))
        self.assertTrue(self.p.wait(20))
        self.assertNotIn('cam_add_operation', {t['function']['name'] for t in self.bodies[0]['tools']})
        self.assertIn('cam_add_operation', {t['function']['name'] for t in self.bodies[1]['tools']}, BEFORE)

    def test_continue_after_a_stop_keeps_the_conversation(self):
        """Claude arrêté par le budget, puis « continue » (sans intention reconnue) : la discussion gardée telle
        quelle — ni résumée, ni d'autres outils — l'étape interrompue reprise."""
        self.p.provider.setCurrentIndex(self.p.provider.findData('anthropic'))
        self.p.model.setEditText('claude-opus-5-5')
        self.w.settings.setValue('assistant/budget_demande', 15)
        fake = Claude([([use_block('a', 'move_objects')], 'tool_use'), ([text_block('Repris.')], 'end_turn')])
        self.p.client_for = lambda _p: fake
        self.p.conv = None
        self.assertTrue(self.p.send('Agrandis le rectangle de 10 %'))
        self.assertTrue(self.p.wait(20))
        self.assertIn('budget', self.p.status.text(), BEFORE)
        self.assertTrue(self.p.send('continue'))
        self.assertTrue(self.p.wait(20))
        self.assertEqual(len(fake.requests), 2)
        self.assertNotIn('compact', self.p.conv.notes)
        msgs = fake.requests[-1]['messages']
        self.assertEqual([m['role'] for m in msgs], ['user', 'assistant', 'user'])   # (les résultats + « continue »)
        self.assertIn('tool_result', json.dumps(msgs[-1], ensure_ascii=False, default=str))
        self.assertIn('continue', json.dumps(msgs[-1], ensure_ascii=False, default=str))
        self.assertNotIn('<earlier_conversation>', json.dumps(msgs, ensure_ascii=False, default=str))
        self.assertIn('Agrandis le rectangle de 10 %', json.dumps(msgs[0], ensure_ascii=False, default=str))
        self.assertEqual([t['name'] for t in fake.requests[0]['tools']], [t['name'] for t in fake.requests[1]['tools']])

    def test_budget_message_in_the_panel(self):
        self.w.settings.setValue('assistant/budget_demande', 15)
        self.client([], then=lambda n: {'choices': [{'message': {'role': 'assistant', 'content': '', 'tool_calls': [
            {'id': f'k{n}', 'type': 'function', 'function': {'name': 'move_objects', 'arguments': json.dumps(
                {'ids': [self.a.id], 'dx': 1, 'dy': 0})}}]}, 'finish_reason': 'tool_calls'}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': 5}})
        self.assertTrue(self.p.send('Déplace le rectangle'))
        self.assertTrue(self.p.wait(30))
        self.assertEqual(len(self.bodies), 1, BEFORE)
        msg = self.p.status.text()
        self.assertIn('budget', msg)
        self.assertIn('fait : move_objects', msg)
        self.assertIn('« continue »', msg)

    def test_big_request_announced(self):
        """Plus de jetons que le réglage dès le premier tour : la question (envoyer, résumer, annuler) avant
        d'envoyer quoi que ce soit."""
        self.w.settings.setValue('assistant/avertir_jetons', 100)
        asked = []
        self.p.big_hook = lambda n, cost: asked.append((n, cost)) or 'cancel'
        self.client([reply('Fait.')])
        self.assertFalse(self.p.send('Dessine un cercle'))
        self.assertEqual(self.bodies, [], BEFORE)
        self.assertGreater(asked[0][0], 100)
        self.assertIn('$', asked[0][1])
        self.assertEqual(self.p.status.text(), 'Demande non envoyée')
        self.p.big_hook = lambda n, cost: 'send'
        self.assertTrue(self.p.send('Dessine un cercle'))
        self.assertTrue(self.p.wait(20))
        self.assertEqual(len(self.bodies), 1)
        self.p.big_hook = None
        box = self.p.ask_big(1000, '≈ 0,01 $', exec_dialog=False)
        self.assertIn('≈ 0,01 $', box.text())
        box.deleteLater()


if __name__ == '__main__':
    unittest.main()
