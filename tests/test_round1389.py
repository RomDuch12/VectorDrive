"""Round rpanels (demande du 16/12 : « Conserver mise en page panels lors de la màj ») : la mise en page des panneaux
survit à une mise à jour de l'édition portable. `mise_en_page_1224.json` : réglages et session écrits par le code de la
1.224.0 (disposition fabriquée : largeurs, pile, onglets dans un ordre choisi, panneau détaché), passés à la nouvelle
version comme par le bouton de mise à jour."""
import base64
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rpanels.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtGui import QAction  # noqa: E402
from PySide6.QtWidgets import QApplication, QDockWidget, QLabel, QMenu  # noqa: E402

from vectordrive import app_update as AU  # noqa: E402
from vectordrive import plugins, portable  # noqa: E402

try:
    from vectordrive.ui import layout_keep as LK  # noqa: E402
except ImportError:                                      # l'arbre d'avant : chaque essai échoue à son sujet
    LK = None

app = QApplication.instance() or QApplication(sys.argv[:1])
GIVEN = json.loads((pathlib.Path(__file__).with_name('mise_en_page_1224.json')).read_text(encoding='utf-8'))
ENV = ('VECTORDRIVE_SETTINGS', 'VECTORDRIVE_SESSION', 'VECTORDRIVE_SESSION_TEMP', 'VECTORDRIVE_PORTABLE_DIR')


def pump(n=12):
    for _ in range(n):
        app.processEvents()


def tell(w) -> dict:
    """La disposition : par colonne les blocs (leurs onglets dans l'ordre, celui de devant, sa largeur), le reste."""
    c, out = w.columns, {}
    for side in ('gauche', 'droite'):
        out[side] = []
        for b in c.blocks(side):
            b = sorted(b, key=lambda d: c._bar_of(d)[1])
            vis = [d for d in b if c.in_front(d)]
            out[side].append(([d.objectName() for d in b], [d.objectName() for d in vis],
                              vis[0].width() if vis else None))
    out['groupes'] = {g.objectName(): [m.objectName() for m in c.members(g)] for g in c.groups()}
    out['detaches'] = sorted(d.objectName() for d in c.docks() if d.isFloating() and not d.isHidden())
    return out


def wanted() -> dict:
    d = GIVEN['disposition']
    return {**{s: [(b['onglets'], b['devant'], b['taille'][0]) for b in d[s]] for s in ('gauche', 'droite')},
            'groupes': d['groupes'], 'detaches': d['detaches']}


class Base(unittest.TestCase):
    def setUp(self):
        kept = {k: os.environ.pop(k, None) for k in ENV}
        self.root = pathlib.Path(tempfile.mkdtemp(prefix='rpanels_'))
        self.windows = []

        def back():
            for w in self.windows:
                self.close(w)
            for k, v in kept.items():
                os.environ.pop(k, None)
                if v is not None:
                    os.environ[k] = v
            if LK is not None:
                LK.START.clear()
                LK.forget()
            shutil.rmtree(self.root, ignore_errors=True)
        self.addCleanup(back)
        self.app = self.version('VectorDrive-neuve')
        os.environ['VECTORDRIVE_PORTABLE_DIR'] = str(self.app)

    def version(self, name: str, ini: str = '; version portable\n') -> pathlib.Path:
        d = self.root / name / 'VectorDrive'
        d.mkdir(parents=True)
        (d / 'VectorDrive.exe').write_bytes(b'x')
        (d / 'VectorDrive.ini').write_text(ini, encoding='utf-8')
        return d

    def update_from_1224(self, **index) -> pathlib.Path:
        """Ce que la 1.224.0 laisse dans la nouvelle version : ses réglages, et ses onglets dans un passage."""
        (self.app / 'VectorDrive.ini').write_text(GIVEN['reglages'], encoding='utf-8')
        f = AU.new_handover(self.app)
        (f / 'session.json').write_text(json.dumps({**GIVEN['session'], **index}), encoding='utf-8')
        return f

    def open(self):
        """Comme `VectorDrive.py` (mêmes appels, même ordre)."""
        from vectordrive.ui.main_window import MainWindow
        if LK is not None:
            LK.at_start(portable.settings())
        w = MainWindow()
        self.windows.append(w)
        w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self.assertTrue(w.start_session())
        w.show_at_start(True)
        pump()
        w.restore_session()
        w.reopen_after_update()
        if LK is not None:
            LK.tell(w)
        pump()
        return w

    def close(self, w):
        if w in self.windows:
            self.windows.remove(w)
        w.modified = False
        for t in w.docs:
            t.modified = False
        w._update_settled = True
        w.close()
        w.deleteLater()
        pump()

    def dock(self, w, name):
        return w.findChild(QDockWidget, name)

    def panel(self, key: str, area: str):
        """Un panneau de plugin de plus, montré d'office."""
        r = plugins.REGISTRY
        before = list(r.panels)
        plugins.Api(r, plugins.PluginInfo('essai', 'essai')).add_panel(key, f'Panneau {key}', lambda win: QLabel(key),
                                                                       area=area)

        def remove():
            r.panels[:] = before
        self.addCleanup(remove)
        return remove


class Update(Base):
    def test_the_layout_of_1224_survives_the_update(self):
        self.update_from_1224()
        w = self.open()
        self.assertEqual(tell(w), wanted(), 'avant : seule la colonne de chaque panneau était gardée')
        self.close(w)
        self.assertEqual(tell(self.open()), wanted(), 'lancement suivant')

    def test_a_crash_before_the_first_session_loses_nothing(self):
        self.update_from_1224()
        w = self.open()                                  # le passage est consommé à ce lancement
        w.session_dir = None                             # arrêt brutal : aucune session écrite
        w._session_lock.unlock()
        self.close(w)
        self.assertFalse((self.app / 'donnees' / 'session' / 'session.json').exists())
        self.assertEqual(tell(self.open()), wanted())

    def test_new_panels_take_their_tab_behind(self):
        self.update_from_1224()
        self.panel('neuf_g', 'gauche')
        self.panel('neuf_d', 'droite')
        w = self.open()
        got, want = tell(w), wanted()
        self.assertEqual(got['gauche'], [(['dims', 'layers', 'plugin_neuf_g'], ['dims'], want['gauche'][0][2])],
                         'avant : un panneau neuf s’empilait au-dessus du groupe')
        self.assertIn('plugin_neuf_d', got['droite'][-1][0])
        self.assertEqual([b[1] for b in got['droite']], [b[1] for b in want['droite']])
        self.assertEqual([b[2] for b in got['droite']], [b[2] for b in want['droite']])

    def test_a_plugin_removed_then_back_finds_its_place(self):
        self.update_from_1224()
        remove = self.panel('essai', 'gauche')
        w = self.open()
        w.columns.move(self.dock(w, 'plugin_essai'), 'droite')
        w.columns.set_order(['symbols', 'couleur', 'plugin_essai', 'historique', 'polices', 'dims', 'layers'])
        pump()
        self.close(w)
        remove()
        w = self.open()
        self.assertIsNone(self.dock(w, 'plugin_essai'))
        self.assertEqual([b[2] for b in tell(w)['gauche']], [420])
        self.close(w)
        self.panel('essai', 'gauche')
        self.assertEqual(tell(self.open())['droite'][-1][0], ['plugin_essai', 'historique', 'polices'])

    def test_settings_not_taken_back_leave_the_default_layout(self):
        """« Reprendre ses réglages » décoché : les onglets passent, pas la mise en page."""
        self.update_from_1224()
        (self.app / 'VectorDrive.ini').write_text('[portable]\nreprise=non\n', encoding='utf-8')
        w = self.open()
        self.assertTrue(LK is not None and self.dock(w, 'polices').isHidden())
        self.assertEqual(tell(w)['detaches'], [])

    def test_the_first_start_takes_the_layout_of_the_version_next_to_it(self):
        """Version décompressée à la main, « Reprendre » à la question du premier lancement, aucun onglet à rouvrir."""
        old = self.version('VectorDrive-1.224.0', GIVEN['reglages'])
        session = old / 'donnees' / 'session'
        session.mkdir(parents=True)
        (session / 'session.json').write_text(json.dumps(GIVEN['session']), encoding='utf-8')
        with mock.patch.object(portable, 'LAST', AU.adopt_previous(old, self.app)):
            self.assertEqual(tell(self.open()), wanted())

    def test_an_old_handover_left_there_is_not_reapplied(self):
        self.update_from_1224()
        w = self.open()
        w.columns.close(self.dock(w, 'couleur'))
        self.close(w)
        self.update_from_1224(saved='2020-01-01T00:00:00')
        w = self.open()
        self.assertTrue(LK is not None and self.dock(w, 'couleur').isHidden(), 'la session d’ici est plus récente')


class Copies(Base):
    def test_a_copy_is_kept_before_the_first_write(self):
        self.update_from_1224()
        self.close(self.open())
        files = sorted((self.app / 'donnees' / 'mises_en_page').glob('*.json'))
        self.assertEqual(len(files), 1)
        data = json.loads(files[0].read_text(encoding='utf-8'))
        self.assertEqual(data['state'], GIVEN['session']['state'])
        self.assertEqual(data['reglages']['panneaux_colonnes/place/symbols'], 'droite')
        self.close(self.open())                          # même version : pas d'autre copie
        self.assertEqual(sorted((self.app / 'donnees' / 'mises_en_page').glob('*.json')), files)

    def test_the_last_three_versions_are_kept(self):
        self.update_from_1224()
        st = portable.settings()
        for v in ('3.0.1', '3.0.2', '3.0.3', '3.0.4', '3.0.5'):
            with mock.patch('vectordrive.__version__', v):
                LK.at_start(st)
        self.assertEqual([c['avant'] for c in LK.copies()], ['3.0.5', '3.0.4', '3.0.3'])
        self.assertIn('3.0.4', LK.label(LK.copies()[0]), 'la version d’avant est nommée')

    def test_a_copy_is_taken_back_and_the_present_one_kept(self):
        self.update_from_1224()
        w = self.open()
        c = w.columns
        for n in ('couleur', 'historique', 'polices', 'accrochages'):
            c.close(self.dock(w, n))
        c.move(self.dock(w, 'symbols'), 'gauche')
        pump()
        mine = tell(w)
        m = c.menu(self.dock(w, 'layers'))
        sub = m.findChild(QMenu, 'mise_en_page')
        LK.fill_menu(sub, w)
        name = LK.copies()[0]['fichier']
        self.assertIn(name, [a.objectName() for a in sub.actions()])
        self.assertTrue(LK.ask_resume(w, name, params=True))
        self.assertEqual(tell(w), mine, 'rien ne bouge avant le prochain lancement')
        self.close(w)
        w = self.open()
        self.assertEqual(tell(w), wanted())
        self.assertIn('reprise', w.statusBar().currentMessage())
        back = next(x for x in LK.copies() if x['nature'] == 'reprise')
        LK.ask_resume(w, back['fichier'], params=True)
        self.close(w)
        self.assertEqual(tell(self.open()), mine, 'et retour à la mise en page d’avant la reprise')

    def test_the_default_layout_comes_back(self):
        fresh = tell(self.open())
        self.close(self.windows[0])
        shutil.rmtree(self.app / 'donnees')
        self.update_from_1224()
        w = self.open()
        w.settings.setValue('ruban/favoris', ['save'])
        LK.ask_resume(w, LK.OFFICE, params=True)
        self.close(w)
        w = self.open()
        got = tell(w)
        self.assertEqual(got['detaches'], [])
        shown = [n for s in ('gauche', 'droite') for b in got[s] for n in b[0]]
        self.assertEqual(sorted(shown), sorted(n for s in ('gauche', 'droite') for b in fresh[s] for n in b[0]))
        self.assertEqual(w.settings.value('ruban/favoris'), ['save'], 'les favoris ne changent pas')

    def test_a_request_can_be_withdrawn(self):
        self.update_from_1224()
        w = self.open()
        self.assertTrue(LK.ask_resume(w, LK.OFFICE, params=True))
        self.assertFalse(LK.ask_resume(w, LK.OFFICE, params=True))
        self.assertFalse(w.settings.contains(LK.RESUME_KEY))

    def old(self, name: str) -> pathlib.Path:
        """Une autre version portable posée à côté, avec la disposition de la 1.224.0."""
        old = self.version(name, GIVEN['reglages'])
        session = old / 'donnees' / 'session'
        session.mkdir(parents=True)
        (session / 'session.json').write_text(json.dumps(GIVEN['session']), encoding='utf-8')
        return old

    def test_the_layout_of_a_version_next_to_it(self):
        """L'ancienne version, gardée à côté par la mise à jour : sa mise en page se reprend, elle n'est pas changée."""
        old = self.old('VectorDrive-1.224.0')
        before = {p: p.read_bytes() for p in old.rglob('*') if p.is_file()}
        (self.app / 'VectorDrive.ini').write_text('[vue]\nmode=expert\n[fenetre]\nplein_ecran=false\n',
                                                  encoding='utf-8')
        w = self.open()
        self.assertNotEqual(tell(w), wanted())
        self.assertEqual([n['version'] for n in LK.neighbors(10)], ['1.224.0'])
        self.assertTrue(LK.ask_neighbor(w, LK.neighbors()[0], params=True))
        self.close(w)
        self.assertEqual(tell(self.open()), wanted())
        self.assertEqual({p: p.read_bytes() for p in old.rglob('*') if p.is_file()}, before)

    def test_only_older_versions_of_the_same_edition_by_number(self):
        for name in ('VectorDrive-1.99.0', 'VectorDrive-1.224.0', 'VectorDrive-9.0.0', 'VectorDrive-Atelier-1.200.0'):
            self.old(name)
        with mock.patch('vectordrive.__version__', '1.237.0'):
            got = LK.neighbors(10)
        self.assertEqual([n['version'] for n in got], ['1.224.0', '1.99.0'],
                         'avant : une version plus récente, l’autre édition, et 1.99.0 avant 1.224.0')
        w = self.open()
        sub = w.columns.menu(self.dock(w, 'layers')).findChild(QMenu, 'mise_en_page')
        LK.fill_menu(sub, w)
        self.assertEqual([a.text() for a in sub.actions() if a.objectName().startswith('version:')],
                         ['Version 1.224.0', 'Version 1.99.0'])

    def test_the_menu_never_reads_the_folders_itself(self):
        """Les versions posées à côté (Bureau, Téléchargements, un partage…) : lues une fois, dans un fil de travail ;
        le menu dit « Recherche des versions… » en attendant, puis cesse d'attendre."""
        import threading
        import time
        self.old('VectorDrive-1.224.0')
        gate, calls, real = threading.Event(), [], LK._apps_next_to

        def slow(app):
            calls.append(threading.current_thread() is threading.main_thread())
            gate.wait(20)
            return real(app)
        w = self.open()
        sub = w.columns.menu(self.dock(w, 'layers')).findChild(QMenu, 'mise_en_page')
        with mock.patch.object(LK, '_apps_next_to', slow):
            t0 = time.monotonic()
            LK.fill_menu(sub, w)
            self.assertLess(time.monotonic() - t0, 1.0, 'avant : le menu attendait le dossier')
            self.assertFalse(sub.findChild(QAction, 'recherche').isEnabled())
            with mock.patch.object(LK, 'NEAR_WAIT', 0.0):
                LK.fill_menu(sub, w)
                self.assertIn('Pas de réponse', sub.findChild(QAction, 'recherche').text())
            gate.set()
            LK.neighbors(10)
            LK.fill_menu(sub, w)
            LK.fill_menu(sub, w)
        self.assertIsNone(sub.findChild(QAction, 'recherche'))
        self.assertTrue(any(a.objectName() == 'version:1.224.0' for a in sub.actions()))
        self.assertEqual(calls, [False], 'lus une seule fois, hors du fil de l’interface')

    def test_no_qt_object_is_made_by_the_search(self):
        """Un QSettings fait puis détruit hors du fil de l'interface : le plantage de la nuit du 16/12. La recherche ne
        crée aucun objet Qt ; les réglages de la version choisie sont lus au clic, dans le fil de l'interface."""
        import threading
        from PySide6.QtCore import QObject, QTimer
        for name in ('VectorDrive-1.99.0', 'VectorDrive-1.224.0', 'VectorDrive-1.230.0', 'dossier'):
            self.old(name)
        w = self.open()
        made = []

        def spy(cls):
            real = cls.__init__

            def init(obj, *a, **k):
                made.append((cls.__name__, threading.current_thread() is threading.main_thread()))
                real(obj, *a, **k)
            return mock.patch.object(cls, '__init__', init)
        with spy(QSettings), spy(QObject), spy(QTimer):
            got = LK.neighbors(10)
            self.assertEqual([n['version'] for n in got], ['1.230.0', '1.224.0', '1.99.0'])
            self.assertEqual([m for m in made if not m[1]], [], 'avant : un QSettings par dossier voisin, dans le fil')
            self.assertTrue(LK.ask_neighbor(w, got[1], params=True))
        self.assertIn(('QSettings', True), made, 'les réglages de la version choisie : lus au clic')
        self.close(w)
        self.assertEqual(tell(self.open()), wanted())

    def test_a_copy_after_going_back_names_the_version_it_comes_from(self):
        """La nouvelle version, puis la 1.235.0 (qui n'écrit pas `app`), puis de nouveau la nouvelle."""
        self.update_from_1224()
        w = self.open()
        w.columns.close(self.dock(w, 'couleur'))         # une mise en page changée sous la nouvelle version
        pump()
        self.close(w)
        st = portable.settings()
        st.setValue(LK.RAN_KEY, '1.235.0')                # ce que chaque version écrit en se lançant
        f = self.app / 'donnees' / 'session' / 'session.json'
        index = json.loads(f.read_text(encoding='utf-8'))
        index.pop('app')
        f.write_text(json.dumps(index), encoding='utf-8')
        self.close(self.open())
        labels = [LK.label(c) for c in LK.copies()]
        self.assertEqual(len(labels), len(set(labels)), labels)
        self.assertTrue(any('1.235.0' in t for t in labels), labels)
        self.close(self.open())
        self.assertEqual([LK.label(c) for c in LK.copies()], labels, 'pas de copie de plus à l’identique')


class Unreadable(Base):
    def aside(self):
        return list((self.app / 'donnees' / 'mises_en_page').glob('*_illisible.json'))

    def test_a_refused_layout_is_kept_aside_and_told(self):
        bad = base64.b64encode(b'\x00\x00\x00\xff' + b'abime' * 20).decode('ascii')
        self.update_from_1224(state=bad)
        w = self.open()
        self.assertFalse(self.dock(w, 'layers').isHidden())
        self.assertEqual(len(self.aside()), 1)
        self.assertIn(bad, self.aside()[0].read_text(encoding='utf-8'))
        self.assertIn('n’a pas pu être relue', w.statusBar().currentMessage())

    def test_a_damaged_session_is_kept_aside_and_told(self):
        self.update_from_1224()
        self.close(self.open())
        f = self.app / 'donnees' / 'session' / 'session.json'
        raw = f.read_bytes()[:400]
        f.write_bytes(raw)
        w = self.open()                                  # seconde copie de l'index (dmaj) : rien de perdu
        self.assertEqual((self.aside(), tell(w)), ([], wanted()))
        self.close(w)
        f.write_bytes(raw)
        f.with_name('session.json.bak').write_bytes(b'')
        w = self.open()
        self.assertEqual([p.read_bytes() for p in self.aside()], [raw])
        self.assertEqual(tell(w), wanted(), 'la copie faite avant cette version sert')


class Rest(Base):
    def test_an_older_version_still_reads_the_session(self):
        """La forme lue par la 1.224.0 est inchangée : même numéro, mêmes clés ; deux de plus, qu'elle ignore."""
        self.update_from_1224()
        self.close(self.open())
        index = json.loads((self.app / 'donnees' / 'session' / 'session.json').read_text(encoding='utf-8'))
        self.assertEqual(index['version'], GIVEN['session']['version'])
        self.assertEqual(set(index) - set(GIVEN['session']), {'app', 'pris'})
        st = QSettings(str(self.app / 'VectorDrive.ini'), QSettings.Format.IniFormat)
        self.assertEqual(st.value('panneaux_colonnes/partage/couleur'), 'symbols|dessus')

    def test_the_launcher_keeps_a_copy_before_any_window(self):
        text = (pathlib.Path(tests.__file__).parents[1] / 'VectorDrive.py').read_text(encoding='utf-8')
        main = text[text.index('def main('):]
        self.assertLess(main.index('layout_keep.at_start(st)'), main.index('w = MainWindow()'))
        self.assertLess(main.index('w.reopen_after_update()'), main.index('layout_keep.tell(w)'))

    def test_these_settings_stay_on_this_computer(self):
        from vectordrive.io import params
        from vectordrive.ui.main_window import MainWindow
        self.assertTrue(params.local_key('mise_en_page/version', MainWindow.LOCAL_KEYS))

    def test_a_tab_whose_panel_is_hidden_is_not_swapped(self):
        """Plein écran, la FAO ouverte et la colonne de gauche cachée dans le même tour, des onglets dans un ordre
        choisi : Qt garde l'onglet d'un panneau caché, l'échanger arrêtait VectorDrive (violation d'accès dans
        `QTabBar.moveTab`). Dans un processus à part : l'arrêt ne doit pas emporter les autres essais."""
        app = self.version('VectorDrive-plein')
        script = self.root / 'plein_fao_cachee.py'
        script.write_text(CRASH, encoding='utf-8')
        env = {**os.environ, 'VECTORDRIVE_PORTABLE_DIR': str(app), 'QT_QPA_PLATFORM': 'offscreen'}
        for k in ('VECTORDRIVE_SETTINGS', 'VECTORDRIVE_SESSION', 'VECTORDRIVE_SESSION_TEMP', 'VECTORDRIVE_PLUGINS'):
            env.pop(k, None)
        root = pathlib.Path(tests.__file__).parents[1]
        run = subprocess.run([sys.executable, '-X', 'faulthandler', str(script), str(root)], cwd=str(root), env=env,
                             capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=150)
        where = 'à la sortie, après le scénario' if 'fini' in run.stdout else 'dans le scénario (avant : order_tabs)'
        self.assertEqual(run.returncode, 0, f'arrêt brutal {where}\n' + run.stderr[-3000:])
        self.assertIn('fini', run.stdout)


#: le scénario de l'arrêt brutal, lancé à part (argument : la racine de l'arbre)
CRASH = '''import os
import sys

sys.path.insert(0, sys.argv[1])
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
import tests  # noqa: F401
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QDockWidget
from vectordrive import portable
from vectordrive.ui.main_window import MainWindow

app = QApplication.instance() or QApplication([])


def pump(n=15):
    for _ in range(n):
        app.processEvents()


st = portable.settings()
st.setValue('fenetre/plein_ecran', False)
w = MainWindow()
w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
w.start_session()
w.show_at_start(True)
pump()
w.restore_session()
pump()
w.resize(1700, 950)
pump()
c = w.columns


def dock(n):
    return w.findChild(QDockWidget, n)


c.move(dock('symbols'), 'droite')
c.move(dock('layers'), 'gauche')
c.move(dock('dims'), 'gauche')
for n in ('historique', 'couleur', 'polices'):
    c.move(dock(n), 'droite')
pump()
c.set_order(['symbols', 'couleur', 'historique', 'polices', 'dims', 'layers'])
pump()


def end():
    print('fini', flush=True)
    w.modified = False
    w._update_settled = True
    w.close()
    app.quit()


def scenario():
    w.set_full_screen(True)                               # le même tour : plein écran, FAO, colonne cachée
    w.A['cam_panel'].trigger()
    c.set_shown('gauche', False)
    QTimer.singleShot(500, end)                           # la suite, par la boucle d'événements (la base y plantait)


# Comme VectorDrive : la boucle d'événements, puis une sortie normale. Jamais os._exit : il tuait les fils du réservoir
# de dessin de Qt (QRasterPaintEngine) puis passait les destructeurs globaux de Qt sur eux, l'application encore en
# vie (« QThreadStorage: entry 0 destroyed before end of thread ») : violation d'accès à la sortie, parfois.
QTimer.singleShot(0, scenario)
sys.exit(app.exec())
'''


if __name__ == '__main__':
    unittest.main()
