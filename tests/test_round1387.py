"""Round rftd (demande du 15/12) : parcours laser de la Tau — formulaire et fiche sans broche, ébauche, finition ni
numéro d'outil ; couples F-T proposés d'après la table de la source ; « Graver le contour » ; outils laser échangés avec
TauDrive dans les deux sens, dossiers gardés.

Fichiers `.process.json` fabriqués d'après le format de TauDrive, jamais de vrais fichiers du poste."""
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rftd.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import QEvent, QMimeData, QSettings, QUrl  # noqa: E402
from PySide6.QtWidgets import QApplication, QDoubleSpinBox, QSpinBox  # noqa: E402

app = QApplication.instance() or QApplication([])

from vectordrive.cam import model, tauprocess, toollib  # noqa: E402

#: un process complet, comme TauDrive l'écrit (`recipe_to_dict`), et un champ d'une version future
PLEIN = {'name': 'Laiton plein', 'power_percent': 80.0, 'frequency_khz': 60.0, 'pulse_width_ns': 200,
         'speed_mm_min': 120000.0, 'passes': 3, 'hatch_mm': 0.02, 'hatch_angle_deg': 45.0, 'hatch_angle_step_deg': 90.0,
         'hatch_cross': True, 'hatch_inset_mm': 0.015, 'link_paths': True, 'fill_style': 'hatch', 'wobble': 'circle',
         'wobble_amp_mm': 0.1, 'wobble_pitch_mm': 0.05, 'tool_number': 2, 'depth_mode': 'step', 'depth_step_mm': 0.005,
         'depth_total_mm': 0.0, 'folder': 'Laiton', 'comment': 'coupon', 'hatch_outline': False, 'futur': {'a': [1, 2]}}
#: un process de marquage, contour gravé (champ absent), un cran plus bas dans l'arborescence
TRAIT = {'name': 'Trait', 'power_percent': 20.0, 'frequency_khz': 200.0, 'pulse_width_ns': 60,
         'speed_mm_min': 60000.0, 'tool_number': 5, 'folder': 'Laiton/Poli'}
RACINE = {'name': 'À plat', 'power_percent': 50.0, 'frequency_khz': 100.0, 'pulse_width_ns': 80,
          'speed_mm_min': 30000.0, 'tool_number': 6}


def write(folder, name='atelier.process.json', recipes=(PLEIN, TRAIT, RACINE), bom=False) -> pathlib.Path:
    p = pathlib.Path(folder) / name
    data = {'ecrit': '2026-12-15 09:30', 'poste': 'POSTE-ESSAI', 'programme': 'TauDrive', 'recipes': list(recipes)}
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8-sig' if bom else 'utf-8')
    return p


def entries(path) -> list:
    return json.loads(pathlib.Path(path).read_text(encoding='utf-8'))['recipes']


class Env(unittest.TestCase):
    """Modèles FAO et Mes outils dans des dossiers jetables."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        old = {k: os.environ.get(k) for k in ('VECTORDRIVE_CAM_TEMPLATES', 'VECTORDRIVE_TOOLS')}
        os.environ['VECTORDRIVE_CAM_TEMPLATES'] = os.path.join(self.dir, 'modeles_fao')
        os.environ['VECTORDRIVE_TOOLS'] = os.path.join(self.dir, 'outils', 'tools.json')
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in old.items()])

    def dialog(self, *args):
        from vectordrive.ui.toollib_dialog import ToolLibraryDialog
        dlg = ToolLibraryDialog(*(args or (None,)), path=os.environ['VECTORDRIVE_TOOLS'])
        self.addCleanup(dlg.deleteLater)
        return dlg


class Table(unittest.TestCase):
    """Point 2 : la table de la source, données du cœur."""

    def test_sixteen_durations_and_reference(self):
        from vectordrive.cam import waveforms as W
        self.assertEqual([w.pulse for w in W.waves()],
                         [2, 4, 6, 9, 13, 20, 30, 45, 60, 80, 100, 150, 200, 250, 350, 500])
        self.assertTrue(W.reference())
        self.assertIsNone(W.wave(50))                            # pas une forme d'onde, et pas « la plus proche »
        self.assertEqual(len(W.waves('20')), 16)

    def test_energy_formula_of_the_document(self):
        from vectordrive.cam import waveforms as W
        formula = W.data()
        self.assertIn('coupure', json.dumps(formula, ensure_ascii=False))
        for src, watts in (('30', 30.0), ('20', 20.0)):
            for w in W.waves(src):
                self.assertAlmostEqual(W.pulse_energy_uj(w.cutoff, w, 100, src), watts / w.cutoff * 1000)
                self.assertAlmostEqual(W.pulse_energy_uj(w.cutoff / 2, w, 100, src),  # plancher : pas plus d'énergie
                                       W.pulse_energy_uj(w.cutoff, w, 100, src))
                self.assertAlmostEqual(W.pulse_energy_uj(w.cutoff * 2, w, 50, src),
                                       W.pulse_energy_uj(w.cutoff, w, 100, src) / 4)

    def test_cutoff_is_a_floor_not_a_maximum(self):
        from vectordrive.cam import waveforms as W
        w = W.wave(60)
        self.assertEqual(W.diagnose(w.cutoff, 60)[0], 'ok')
        self.assertEqual(W.diagnose(w.cutoff * 2, 60)[0], 'ok')              # au-dessus : permis
        level, text = W.diagnose(w.cutoff / 2, 60)                           # au-dessous : la puissance baisse
        self.assertEqual(level, 'avis')
        self.assertIn('50 %', text)

    def test_long_pulses_stop_at_400_khz(self):
        from vectordrive.cam import waveforms as W
        for w in W.waves():
            if w.pulse >= 80:
                self.assertLessEqual(w.top, 400.0)
                self.assertEqual(W.diagnose(401, w.pulse)[0], 'alarme')
        self.assertEqual(W.diagnose(401, 60)[0], 'ok')

    def test_energy_never_above_the_source(self):
        from vectordrive.cam import waveforms as W
        top = W.data()['source']['energie_max_mj'] * 1000.0
        over = [w for w in W.waves() if W.pulse_energy_uj(w.cutoff, w) > top]
        self.assertTrue(over, 'la formule dépasse le maximum de la source à la coupure')
        for w in over:
            text = W.diagnose(w.cutoff, w.pulse, 100)[1]
            self.assertIn(f'{W.energy_text(top)} (le plus que donne la source)', text)
            self.assertNotIn(W.energy_text(W.pulse_energy_uj(w.cutoff, w)), text)

    def test_out_of_table_is_said(self):
        from vectordrive.cam import waveforms as W
        level, text = W.diagnose(100, 120)
        self.assertEqual(level, 'alarme')
        self.assertIn('120 ns', text)
        self.assertEqual(W.proposals(120), [])


class Couple(Env):
    """Point 2 : T d'abord, puis F, proposés ; rien n'est corrigé en silence."""

    def box(self, f=200.0, t=60, p=80.0):
        from vectordrive.ui.laser_couple import CoupleBox
        self.f, self.t, self.p = QDoubleSpinBox(), QSpinBox(), QDoubleSpinBox()
        for w, v in ((self.f, f), (self.t, t), (self.p, p)):
            w.setRange(0, 100000)
            w.setValue(v)
        self.s = QSettings(os.path.join(self.dir, 's.ini'), QSettings.Format.IniFormat)
        b = CoupleBox(self.f, self.t, self.p, self.s)
        self.addCleanup(b.deleteLater)
        return b

    def choose(self, menu, start):
        menu.fill()
        next(a for a in menu.actions() if a.text().startswith(start)).trigger()

    def test_choose_duration_then_frequency(self):
        b = self.box()
        self.assertIn('200-60', b.note.text())
        b.t_list.fill()
        self.assertEqual(len(b.t_list.actions()), 16)            # les seize durées de la source
        self.assertEqual([a.text()[:5] for a in b.t_list.actions() if a.isChecked()], ['60 ns'])
        self.choose(b.t_list, '200 ns')
        self.assertEqual((self.t.value(), self.f.value()), (200, 200.0))     # F n'est pas touchée
        from vectordrive.cam import waveforms as W
        self.choose(b.f_list, f'{W.wave(200).cutoff:g} kHz')
        cut = W.wave(200).cutoff
        self.assertEqual(self.f.value(), cut)
        self.assertIn(f'{cut:g}-200', b.note.text())
        self.assertIn('µJ par tir', b.note.text())

    def test_value_out_of_the_table_kept_and_flagged(self):
        b = self.box(f=90.0, t=120)
        self.assertEqual((self.f.value(), self.t.value()), (90.0, 120))
        self.assertEqual(b.level, 'alarme')
        self.assertIn('hors table', self.t.text())               # dans le champ où on l'a tapée
        self.assertIn('background', b.note.styleSheet())         # et sur le bandeau
        b.f_list.fill()
        self.assertFalse(any(a.isEnabled() for a in b.f_list.actions()))
        self.t.setValue(100)
        self.assertNotIn('hors table', self.t.text())
        self.assertEqual(b.note.styleSheet() == '', b.level not in ('avis', 'alarme'))

    def test_one_field_per_quantity(self):
        from PySide6.QtWidgets import QComboBox
        b = self.box()
        self.assertEqual([c for c in b.findChildren(QComboBox) if c is not b.s_box], [],
                         'avant : F et T saisies deux fois')
        self.assertFalse(hasattr(b, 't_box') or hasattr(b, 'f_box'))

    def test_source_of_the_workshop_kept(self):
        b = self.box()
        before = b.note.text()
        b.set_source('20')
        self.assertNotEqual(b.note.text(), before)
        self.assertEqual((self.f.value(), self.t.value(), self.s.value('fao/laser_source')), (200.0, 60, '20'))
        self.assertEqual(b.s_box.count(), 2)


class Exchange(Env):
    """Point 4 : la bibliothèque, un dossier ou une sélection en `*.process.json`, et retour sans perte."""

    def test_round_trip_keeps_every_field_and_folder(self):
        dlg = self.dialog()
        src = write(self.dir)
        self.assertEqual(dlg.import_file(str(src)), 3)
        self.assertEqual({t.name: t.folder for t in dlg.mine},
                         {'Laser — Laiton plein': 'atelier/Laiton', 'Laser — Trait': 'atelier/Laiton/Poli',
                          'Laser — À plat': 'atelier'})
        dlg.persist()
        tools = toollib.load(os.environ['VECTORDRIVE_TOOLS'])
        notes = toollib.export_file(tools, os.path.join(self.dir, 'retour.process.json'))
        self.assertEqual(notes, [])
        self.assertEqual({r['name']: r for r in entries(os.path.join(self.dir, 'retour.process.json'))},
                         {r['name']: r for r in (PLEIN, TRAIT, RACINE)}, 'avant : aucune écriture de process')

    def test_only_what_was_changed_changes(self):
        (t,), _n = toollib.import_file(write(self.dir, recipes=(PLEIN,)))
        t.folder, t.frequency, t.pulse = 'Laiton', 100.0, 80
        out = tauprocess.recipe_of(t)
        self.assertEqual({k for k in PLEIN if out.get(k) != PLEIN[k]}, {'frequency_khz', 'pulse_width_ns'})
        self.assertEqual(out['futur'], {'a': [1, 2]})

    def test_folder_export_is_relative(self):
        dlg = self.dialog()
        dlg.import_file(str(write(self.dir)))
        p, n, _r = tauprocess.write(os.path.join(self.dir, 'x'), dlg.mine[:], 'atelier/Laiton')
        self.assertEqual((p.name, n), ('x.process.json', 3))
        got = {r['name']: r.get('folder', '') for r in entries(p)}
        self.assertEqual((got['Laiton plein'], got['Trait']), ('', 'Poli'))

    def test_renamed_library_folder_still_stripped(self):
        dlg = self.dialog()
        dlg.import_file(str(write(self.dir)))
        toollib.rename_folder(dlg.mine, 'atelier', 'Poste 2')
        t = next(t for t in dlg.mine if t.name.endswith('Trait'))
        self.assertEqual((t.folder, tauprocess.recipe_of(t)['folder']), ('Poste 2/Laiton/Poli', 'Laiton/Poli'))

    def test_tool_made_here_exported_and_read_back(self):
        mine = model.CamTool(name='Laser à moi', kind='laser', diameter=0.06, number=9, power=33.0, frequency=200.0,
                             pulse=60, feed=12000.0, folder='Neufs', notes='ici', catalog={'prix': '3 €'})
        mill = model.CamTool(name='Fraise', diameter=2.0)
        p, n, notes = tauprocess.write(os.path.join(self.dir, 'm.process.json'), [mine, mill])
        (r,) = entries(p)
        self.assertEqual((n, r['name'], r['power_percent'], r['frequency_khz'], r['pulse_width_ns'], r['tool_number'],
                          r['folder']), (1, 'Laser à moi', 33.0, 200.0, 60, 9, 'Neufs'))
        self.assertTrue(any('pas exportés' in x for x in notes))
        (back,), _n = toollib.import_file(p)
        self.assertEqual((back.name, back.diameter, back.catalog.get('prix')), ('Laser à moi', 0.06, '3 €'))

    def test_tool_imported_before_is_said(self):
        old = model.CamTool(name='Laser — Vieux', kind='laser', diameter=0.03, power=10.0, frequency=200.0, pulse=60,
                            catalog={'origine': 'TauDrive', 'process_taudrive': 'TauDrive/Vieux'})
        _p, n, notes = tauprocess.write(os.path.join(self.dir, 'v.process.json'), [old])
        self.assertEqual(n, 1)
        self.assertTrue(any('réimportez' in x and 'Vieux' in x for x in notes), notes)

    def test_no_laser_writes_nothing(self):
        p = pathlib.Path(self.dir) / 'rien.process.json'
        with self.assertRaises(tauprocess.ProcessError):
            tauprocess.write(p, [model.CamTool(name='Fraise', diameter=2.0)])
        self.assertFalse(p.exists())

    def test_file_with_byte_order_mark(self):
        tools, _n = toollib.import_file(write(self.dir, bom=True))
        self.assertEqual(len(tools), 3)

    def test_outline_field_known(self):
        tools, notes = toollib.import_file(write(self.dir))
        self.assertFalse(any('hatch_outline' in n for n in notes), 'avant : signalé comme champ inconnu')
        self.assertEqual([tauprocess.outline_of(t) for t in tools], [False, True, True])
        self.assertIsNone(tauprocess.outline_of(model.CamTool(name='x', kind='laser', diameter=0.05)))


def through_taudrive(path, taken=(), out='revenu.process.json') -> pathlib.Path:
    """Le fichier `path` lu puis réécrit comme le fait TauDrive : les champs qu'il ne connaît pas perdus, un nom déjà
    pris (`taken` : les noms de sa bibliothèque) suivi d'un rang."""
    names, done = set(taken), []
    for r in entries(path):
        r = {k: v for k, v in r.items() if k in PLEIN and k != 'futur'}
        name, i = r['name'], 2
        while name in names:
            name, i = f"{r['name']} {i}", i + 1
        names.add(name)
        done.append(dict(r, name=name))
    return write(pathlib.Path(path).parent, out, done)


class Return(Env):
    """Relecture, point 5 : un process qui revient retrouve son outil ; changé, il est proposé ; jamais doublé."""

    def lasers(self, dlg) -> list:
        return sorted((t.name, t.folder, t.power) for t in dlg.mine if t.kind == 'laser')

    def same_after(self, dlg, path) -> None:
        before = self.lasers(dlg)
        dlg.import_file(str(path))
        self.assertEqual(self.lasers(dlg), before, 'avant : doublé')
        imp = dlg.import_paths([str(path)], exec_dialog=False)
        self.addCleanup(imp.deleteLater)
        self.assertFalse(imp.changed)
        self.assertEqual(set(imp.checked_ids()), set(imp.updates))    # coché : celui qu'il remplace, rien d'autre
        dlg.add_chosen(imp.chosen(), imp.replacing())
        self.assertEqual([(n, p) for n, _f, p in self.lasers(dlg)], [(n, p) for n, _f, p in before])

    def test_folder_exported_and_read_back(self):
        dlg = self.dialog()
        dlg.import_file(str(write(self.dir)))
        out = os.path.join(self.dir, 'poli.process.json')
        tauprocess.write(out, [t for t in dlg.mine if t.folder.endswith('Poli')], 'atelier/Laiton/Poli')
        self.assertEqual([r.get('folder', '') for r in entries(out)], [''])          # le début du chemin est perdu
        dlg.import_file(out)
        self.assertIn('déjà dans Mes outils', dlg.info.text())
        self.assertEqual(len(dlg.mine), 3, 'avant : « Trait » en double')
        self.same_after(dlg, out)
        self.same_after(dlg, through_taudrive(out))

    def test_name_numbered_by_taudrive(self):
        dlg = self.dialog()
        one, two = dict(TRAIT, folder='Laiton'), dict(TRAIT, folder='Inox', power_percent=45.0)
        dlg.import_file(str(write(self.dir, recipes=(one, two))))
        out = os.path.join(self.dir, 'tout.process.json')
        tauprocess.write(out, dlg.mine)
        back = through_taudrive(out)
        self.assertEqual([r['name'] for r in entries(back)], ['Trait', 'Trait 2'])
        self.same_after(dlg, back)

    def test_two_names_of_the_same_key(self):
        a, b = dict(TRAIT, name='A / B'), dict(TRAIT, name='A - B', power_percent=35.0)
        dlg = self.dialog()
        dlg.import_file(str(write(self.dir, recipes=(a, b))))
        self.assertEqual([n for n, _f, _p in self.lasers(dlg)], ['Laser — A - B', 'Laser — A / B'])
        out = os.path.join(self.dir, 'tout.process.json')
        tauprocess.write(out, dlg.mine)
        dlg.import_file(str(through_taudrive(out)))
        self.assertEqual([(n, p) for n, _f, p in self.lasers(dlg)], [('Laser — A - B', 35.0), ('Laser — A / B', 20.0)])

    def test_tool_made_here_comes_back(self):
        dlg = self.dialog()
        mine = model.CamTool(name='Mon trait', kind='laser', diameter=0.03, number=9, power=33.0, frequency=200.0,
                             pulse=60, feed=1234.5, folder='Essais')
        dlg.mine.append(mine)
        out = os.path.join(self.dir, 'm.process.json')
        tauprocess.write(out, [mine])
        self.same_after(dlg, through_taudrive(out))

    def test_changed_process_offered_then_replaced_or_kept(self):
        for replace in (True, False):
            dlg = self.dialog()
            dlg.mine[:] = []
            dlg.import_file(str(write(self.dir, recipes=(TRAIT,))))
            (mine,) = dlg.mine
            mine.diameter, where = 0.04, mine.folder
            new = dict(TRAIT, folder='', power_percent=55.0, pulse_width_ns=100)
            back = write(self.dir, 'autre.process.json', (new,))
            imp = dlg.import_paths([str(back)], exec_dialog=False)
            self.addCleanup(imp.deleteLater)
            (tid,) = imp.changed
            self.assertIn('Puissance 20 → 55 %', imp.updates[tid])
            self.assertIn('Durée T 60 → 100 ns', imp.updates[tid])
            self.assertFalse(imp.replace_box.isHidden() or imp.replace_box.isChecked())
            imp.replace_box.setChecked(replace)
            dlg.add_chosen(imp.chosen(), imp.replacing())
            self.assertEqual(sorted(x.power for x in dlg.mine), [55.0] if replace else [20.0, 55.0])
            if replace:
                self.assertEqual((mine.power, mine.pulse, mine.diameter, mine.folder), (55.0, 100, 0.04, where))
                again = os.path.join(self.dir, 'encore.process.json')
                tauprocess.write(again, dlg.mine)
                self.same_after(dlg, again)

    def test_folder_export_changed_in_taudrive(self):
        """Contre-relecture, point 2 : « atelier/Laiton » exporté, P changé dans TauDrive, relu — P n'a plus le
        début de son chemin ; proposé dans l'aperçu, repris par l'import direct, jamais « retouché » à tort."""
        p = dict(TRAIT, name='P', folder='Laiton/Poli', power_percent=40.0)
        q = dict(TRAIT, name='Q', folder='Laiton', power_percent=30.0)
        for touched in (False, True):
            dlg = self.dialog()
            dlg.mine[:] = []
            dlg.import_file(str(write(self.dir, recipes=(p, q))))
            out = os.path.join(self.dir, 'Laiton.process.json')
            tauprocess.write(out, dlg.mine, 'atelier/Laiton')
            back = [dict(r, power_percent=77.0) if r['name'] == 'P' else r for r in entries(through_taudrive(out))]
            self.assertEqual([r.get('folder', '') for r in back], ['Poli', ''])
            back = write(self.dir, 'Laiton.process.json', back)
            if touched:
                next(t for t in dlg.mine if t.name == 'Laser — P').notes = 'retouché ici'
            imp = dlg.import_paths([str(back)], exec_dialog=False)
            self.addCleanup(imp.deleteLater)
            (tid,) = imp.changed                                 # proposé : Remplacer ou Garder les deux
            self.assertIn('Puissance 40 → 77 %', imp.updates[tid])
            dlg.import_file(str(back))
            text = dlg.info.text()
            if touched:
                self.assertEqual(self.lasers(dlg), [('Laser — P', 'Laiton/Poli', 77.0),
                                                    ('Laser — P', 'atelier/Laiton/Poli', 40.0),
                                                    ('Laser — Q', 'atelier/Laiton', 30.0)])
                self.assertIn('retouché ou copié', text)
                continue
            self.assertEqual(self.lasers(dlg), [('Laser — P', 'atelier/Laiton/Poli', 77.0),
                                                ('Laser — Q', 'atelier/Laiton', 30.0)], 'avant : trois outils')
            self.assertIn('réglages repris du fichier', text)
            self.assertNotIn('retouché', text)
            self.same_after(dlg, back)
        dlg = self.dialog()                                      # Garder les deux, dans l'aperçu : le texte juste
        dlg.mine[:] = []
        dlg.import_file(str(write(self.dir, recipes=(p, q))))
        imp = dlg.import_paths([str(back)], exec_dialog=False)
        self.addCleanup(imp.deleteLater)
        imp.replace_box.setChecked(False)
        dlg.add_chosen(imp.chosen(), imp.replacing())
        self.assertEqual(len(dlg.mine), 3)
        self.assertIn('réglé autrement dans le fichier ; gardé', dlg.info.text())
        self.assertNotIn('retouché', dlg.info.text())

    def returned(self):
        """« atelier/Laiton » exporté, P et Q changés dans TauDrive : (bibliothèque, dossier du fichier revenu)."""
        p = dict(TRAIT, name='P', folder='Laiton/Poli', power_percent=40.0)
        q = dict(TRAIT, name='Q', folder='Laiton', power_percent=30.0)
        dlg = self.dialog()
        dlg.mine[:] = []
        dlg.import_file(str(write(self.dir, recipes=(p, q))))
        out = os.path.join(self.dir, 'Laiton.process.json')
        tauprocess.write(out, dlg.mine, 'atelier/Laiton')
        back = [dict(r, power_percent=r['power_percent'] + 37.0) for r in entries(through_taudrive(out))]
        where = pathlib.Path(tempfile.mkdtemp(dir=self.dir))
        write(where, 'Laiton.process.json', back)
        return dlg, where

    def answer(self, choice, texts):
        """La fenêtre de la question, sans l'ouvrir : None = Échap ; 'tout' = Tout remplacer ; 'un' = le premier
        remplacé ; '' = rien changé (Garder les deux)."""
        from PySide6.QtWidgets import QDialog, QLabel

        def run(box):
            texts.append(' | '.join(x.text() for x in box.findChildren(QLabel)))
            if choice is None:
                return QDialog.DialogCode.Rejected
            if choice == 'tout':
                box.set_all(True)
            elif choice == 'un':
                first = next(iter(box.boxes.values()))
                first.setCurrentIndex(first.findData(True))
            return QDialog.DialogCode.Accepted
        return run

    def test_direct_import_asks_replace_or_keep_both(self):
        """Décision du 17/12 : l'import direct pose la question de l'aperçu, une fenêtre pour tout le lot."""
        from vectordrive.ui.tool_import import ReturnDialog
        want = {None: [('Laser — P', 'atelier/Laiton/Poli', 40.0), ('Laser — Q', 'atelier/Laiton', 30.0)],
                'tout': [('Laser — P', 'atelier/Laiton/Poli', 77.0), ('Laser — Q', 'atelier/Laiton', 67.0)],
                'un': [('Laser — P', 'atelier/Laiton/Poli', 77.0), ('Laser — Q', 'atelier/Laiton', 30.0),
                       ('Laser — Q (2)', 'atelier/Laiton', 67.0)],             # gardé à côté de l'ancien
                '': [('Laser — P', 'atelier/Laiton/Poli', 40.0), ('Laser — P (2)', 'atelier/Laiton/Poli', 77.0),
                     ('Laser — Q', 'atelier/Laiton', 30.0), ('Laser — Q (2)', 'atelier/Laiton', 67.0)]}
        for choice, lasers in want.items():
            for folder in (False, True):
                dlg, where = self.returned()
                texts = []
                with mock.patch.object(ReturnDialog, 'exec', self.answer(choice, texts)):      # (reçoit la fenêtre)
                    if folder:                                   # Importer un dossier, sans aperçu
                        n = dlg.import_folder(where, replace=False, ask=True)
                    else:
                        n = dlg.import_file(str(where / 'Laiton.process.json'), ask=True)
                self.assertEqual(len(texts), 1, 'une seule fenêtre pour le lot')
                self.assertIn('2 process du fichier', texts[0])
                self.assertIn('Puissance 40 → 77 %', texts[0])
                self.assertIn('Puissance 30 → 67 %', texts[0])
                self.assertEqual(self.lasers(dlg), lasers, (choice, folder))
                self.assertEqual(n, len(lasers) - 2, (choice, folder))
                if choice is None:
                    self.assertIn('rien n’a été importé', dlg.info.text())
                if choice:
                    self.assertIn('réglages repris du fichier', dlg.info.text())
                    self.assertNotIn('retouché', dlg.info.text())
        dlg, where = self.returned()                             # sans fenêtre (scripts, essais) : la règle d'avant
        asked = []
        with mock.patch.object(ReturnDialog, 'exec', self.answer('tout', asked)):
            dlg.import_file(str(where / 'Laiton.process.json'))
        self.assertEqual(asked, [], 'question posée sans fenêtre')
        self.assertEqual(self.lasers(dlg), want['tout'])

    def test_direct_import_asks_for_the_tool_found_too(self):
        """Contre-vérification du 17/12 : la question aussi quand le réimport retrouve l'outil d'un import d'avant ;
        Remplacer garde la note écrite ici ; le même fichier relu ne redemande rien."""
        from vectordrive.ui.tool_import import ReturnDialog
        dlg = self.dialog()
        dlg.mine[:] = []
        dlg.import_file(str(write(self.dir, 'poste.process.json', (dict(TRAIT, folder='Laiton'),))))
        (mine,) = dlg.mine
        out = os.path.join(self.dir, 'tout.process.json')
        tauprocess.write(out, dlg.mine)                          # le fichier entier, changé dans TauDrive
        back = write(self.dir, 'poste.process.json',
                     [dict(r, power_percent=33.0) for r in entries(through_taudrive(out))])
        mine.notes = 'note écrite ici'
        texts = []
        with mock.patch.object(ReturnDialog, 'exec', self.answer('tout', texts)):
            dlg.import_file(str(back), ask=True)
            self.assertEqual(len(texts), 1, 'avant : remplacé sans question')
            self.assertIn('Puissance 20 → 33 %', texts[0])
            self.assertEqual((len(dlg.mine), mine.power, mine.notes), (1, 33.0, 'note écrite ici'))
            dlg.import_file(str(back), ask=True)
        self.assertEqual(len(texts), 1, 'le même fichier : déjà là')
        self.assertEqual(len(dlg.mine), 1)
        two = self.dialog()                                      # deux fichiers, un « Poli » sans dossier chacun
        two.mine[:] = []
        poli = dict(TRAIT, name='Poli', folder='', power_percent=90.0)
        two.import_file(str(write(self.dir, 'g1.process.json', (poli,))))
        texts = []
        with mock.patch.object(ReturnDialog, 'exec', self.answer(None, texts)):
            n = two.import_file(str(write(self.dir, 'g2.process.json', (dict(poli, power_percent=10.0),))), ask=True)
        self.assertEqual((n, len(texts), [t.power for t in two.mine]), (0, 1, [90.0]))
        self.assertIn('Puissance 90 → 10 %', texts[0])

    def test_no_computer_name_and_notes_tell_the_truth(self):
        import socket
        tools, notes = toollib.import_file(write(self.dir))
        out, _n, _notes = tauprocess.write(os.path.join(self.dir, 'x.process.json'), tools)
        text = out.read_text(encoding='utf-8')
        self.assertNotIn('"poste"', text)
        self.assertNotIn(socket.gethostname(), text)
        self.assertNotIn('ignorés', ' '.join(notes))             # « futur » est gardé et rendu
        self.assertIn('futur', text)

    def test_nothing_filled_in(self):
        bare = model.CamTool(name='Vide', kind='laser', number=0)
        r = tauprocess.recipe_of(bare)
        self.assertEqual((r['power_percent'], r['frequency_khz'], r['pulse_width_ns'], r['speed_mm_min']),
                         tuple(float(getattr(bare, k)) for k in ('power', 'frequency', 'pulse', 'feed')))


class Library(Env):
    """Point 4 : l'accès, dans la bibliothèque d'outils."""

    def test_visible_button_and_exports(self):
        dlg = self.dialog()
        labels = [a.text() for a in dlg.buttons['taudrive'].menu().actions() if a.text()]
        self.assertEqual(len(labels), 4)
        dlg.import_file(str(write(self.dir)))
        out = os.path.join(self.dir, 'tout.process.json')
        self.assertEqual(dlg.export_process('tout', out), 3)
        self.assertEqual(sorted(r.get('folder', '') for r in entries(out)), ['', 'Laiton', 'Laiton/Poli'])
        self.assertIn('tout.process.json', dlg.info.text())

    def test_files_and_folders_dropped(self):
        from vectordrive.ui.toollib_dialog import dropped_paths
        sub = pathlib.Path(self.dir) / 'depot'
        sub.mkdir()
        a, b = write(self.dir, 'a.process.json', (PLEIN,)), write(sub, 'b.process.json', (TRAIT,))
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(a)), QUrl.fromLocalFile(str(sub)), QUrl.fromLocalFile('C:/x/photo.png')])
        self.assertEqual([pathlib.Path(p).name for p in dropped_paths(mime)], ['a.process.json', 'depot'])
        got, _n, errors = toollib.import_paths([str(a), str(sub)])
        self.assertEqual((sorted(t.name for ts in got.values() for t in ts), errors),
                         (['Laser — Laiton plein', 'Laser — Trait'], []))
        self.assertTrue(b.exists())
        dlg = self.dialog()
        self.assertTrue(dlg.acceptDrops())
        preview = dlg.import_paths([str(a), str(sub)], exec_dialog=False)
        self.assertIsNotNone(preview)

    def test_card_without_milling_fields(self):
        dlg = self.dialog()
        dlg.import_file(str(write(self.dir, recipes=(PLEIN,))))
        t = dlg.mine[0]
        before = t.to_dict()
        dlg._load_form(t)
        shown = {k for k, _l, w, form in dlg._form_rows() if form.isRowVisible(w)}
        self.assertTrue({'power', 'frequency', 'pulse', 'couple', 'number'} <= shown, shown)
        self.assertFalse(shown & {'spindle', 'finish_feed', 'plunge', 'ramp_feed', 'step_down', 'stepover',
                                  'cut_length', 'cotes'}, shown)
        dlg._form_into(t)
        self.assertEqual(t.to_dict(), before)                    # fiche lue et rendue : rien ne change
        mill = model.CamTool(name='Fraise', diameter=2.0)
        dlg._load_form(mill)
        shown = {k for k, _l, w, form in dlg._form_rows() if form.isRowVisible(w)}
        self.assertTrue({'number', 'spindle', 'plunge', 'cotes'} <= shown)
        self.assertFalse(shown & {'power', 'frequency', 'pulse', 'couple'})

    def test_sheet_and_tooltip_of_a_laser(self):
        from vectordrive.ui import tool_sheet as TS
        sheet = TS.ToolSheet(None)
        self.addCleanup(sheet.deleteLater)
        t = model.CamTool(name='Laser', kind='laser', diameter=0.05, number=3, power=50.0, frequency=200.0, pulse=60,
                          feed=6000.0, spindle=12000.0)
        before = t.to_dict()
        sheet.show_tool(t, TS.DOC)
        self.assertTrue(sheet.w['spindle'].isHidden() and sheet.w['plunge'].isHidden())
        self.assertFalse(sheet.w['number'].isHidden())           # son entrée du magasin laser
        self.assertIn('n° 3', sheet.couple_box.note.text())
        self.assertFalse(sheet.w['pulse'].isHidden() or sheet.couple_box.isHidden())
        sheet.read_into(t)
        self.assertEqual(t.to_dict(), before)
        self.assertNotIn('tr/min', toollib.summary(t))
        self.assertTrue(toollib.summary(t).startswith('Laser'))
        sheet.show_tool(model.CamTool(name='Fraise', diameter=2.0), TS.DOC)
        self.assertFalse(sheet.w['number'].isHidden() or sheet.w['spindle'].isHidden())


def dlg_text(dlg, name):
    return dlg.rows[name][0].text()


class Form(Env):
    """Points 1 et 3 : le formulaire d'opération."""

    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()                                     # une fenêtre pour tous : en ouvrir vingt ralentit tout

    @classmethod
    def tearDownClass(cls):
        cls.saved()
        cls.w.close()

    @classmethod
    def saved(cls):
        for t in cls.w.docs:
            t.modified = False
        cls.w.modified = False

    def setUp(self):
        super().setUp()
        self.w.new_document()
        self.addCleanup(self.close)
        self.p = self.w.cam_panel
        self.laser = model.CamTool(name='Laser A', kind='laser', diameter=0.05, number=4, power=80.0, frequency=200.0,
                                   pulse=60, feed=12000.0, spindle=1234.0, plunge=77.0)
        self.setup = self.p.setup()
        self.setup.tools.append(self.laser)

    def close(self):
        self.saved()
        self.flush()

    @staticmethod
    def flush():
        """Les formulaires finis, détruits tout de suite : gardés, ils ralentissent les suivants."""
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)

    def form(self, op, **kw):
        from vectordrive.ui.cam_panel import FieldsDialog
        dlg = FieldsDialog(self.p, 'Opération', op, doc=self.p.doc, tools=self.setup.tools, **kw)
        import shiboken6
        self.addCleanup(lambda: dlg.deleteLater() if shiboken6.isValid(dlg) else None)
        return dlg

    def op(self, kind='laser_gravure', **kw):
        o = model.Operation(name='Marquage', kind=kind, tool_id=self.laser.id, resolution=0.1, **kw)
        self.setup.operations.append(o)
        return o

    def test_no_spindle_roughing_finishing_nor_number(self):
        o = self.op(spindle=5000.0, plunge=33.0, finish_feed=44.0, depth=0.7, step_down=0.2)
        before = o.to_dict()
        dlg = self.form(o)
        for n in ('spindle', 'plunge', 'finish_feed', 'depth', 'step_down'):
            if n in dlg.rows:
                self.assertTrue(dlg.rows[n][1].isHidden(), f'avant : « {n} » montré pour un laser')
        self.assertFalse(dlg.rows['feed'][1].isHidden())
        self.assertTrue(all(t.isHidden() for t in dlg.feed_titles.values()))
        box = dlg.widgets['tool_id']
        self.assertFalse([box.itemText(i) for i in range(box.count()) if box.itemText(i).startswith('T4')])
        box.refresh_labels()                                     # après une fiche modifiée : toujours sans T
        self.assertFalse([box.itemText(i) for i in range(box.count()) if box.itemText(i).startswith('T4')])
        dlg.apply()
        self.assertEqual(o.to_dict(), before)                    # masqué, pas changé
        self.assertEqual((self.laser.number, self.laser.spindle, self.laser.plunge), (4, 1234.0, 77.0))

    def test_milling_form_unchanged(self):
        mill = model.CamTool(name='Fraise', diameter=2.0, number=1)
        self.setup.tools.append(mill)
        o = model.Operation(name='D', kind='detourage', tool_id=mill.id)
        dlg = self.form(o)
        self.assertFalse(dlg.rows['spindle'][1].isHidden())
        self.assertFalse(dlg.rows['plunge'][1].isHidden())
        self.assertTrue(dlg.rows['laser_couple'][1].isHidden())
        dlg._changed()
        self.assertFalse(dlg.feed_titles and all(t.isHidden() for t in dlg.feed_titles.values()))

    def test_internal_fields_never_shown_and_kept(self):
        from vectordrive.ui import modes
        from vectordrive.ui.cam_panel import INTERNAL_FIELDS, LABELS
        kept = {'wrap_guide': [[0.0, 0.0], [5.0, 1.0]], 'gravure_rule': 879, 'finish_rule': 0, 'gamme_rule': 884,
                'prism_rule': 882, 'link_rule': 0, 'sweep_rule': 0, 'link_group': 'g1', 'link_color': '#2f9e44',
                'restart_from': 1, 'restart_to': 2, 'restart_sig': 'abc'}
        troch = {'troch_table': {'mat': 'Laiton', 'pct': [4.0, 6.0, 9.0], 'down': [0.25, 0.5, 0.75]}, 'troch_rule': 1}
        self.assertEqual({*kept, *troch}, set(INTERNAL_FIELDS))
        mill = model.CamTool(name='Fraise', diameter=2.0, number=1)
        self.setup.tools.append(mill)
        self.addCleanup(lambda: self.w.settings.remove(modes.KEY))
        for mode in modes.MODES:
            self.w.settings.setValue(modes.KEY, mode)
            for kind in model.OP_KINDS if mode == 'expert' else ('laser_gravure', 'contour'):
                tool = self.laser if kind.startswith('laser') else mill
                o = model.Operation(name='X', kind=kind, tool_id=tool.id, **kept, **troch)
                dlg = self.form(o)
                raw = [n for n in (*dlg.widgets, *dlg.rows) if n not in LABELS and n not in (
                    'laser_power', 'laser_pulse', 'laser_frequency', 'laser_couple', 'kind_label', 'family')]
                self.assertEqual(raw, [], f'avant : champs sans libellé ({mode}, {kind})')
                self.assertNotIn('Autres', dlg.board.tiles)
                dlg.apply()
                got = o.to_dict()
                want = dict(kept, prism_rule=max(882, model.Operation.prism_rule)) if kind == 'prismatique' else kept
                self.assertEqual({k: got[k] for k in kept}, want, kind)
                self.assertEqual({k: getattr(o, k) for k in troch}, troch, kind)
                self.assertEqual({k: got[k] for k in troch if k in got}, troch if kind == 'trochoidal' else {}, kind)
                dlg.deleteLater()
                self.flush()

    def test_template_gives_its_rules_without_a_field(self):
        from vectordrive.cam import templates as TPL
        tpl = TPL.single(model.Operation(name='M', kind='vcarve', gravure_rule=879), None, 'M', 'vcarve')
        o = model.Operation(name='X', kind='vcarve', link_group='g1')
        dlg = self.form(o)
        with mock.patch.object(TPL, 'all_templates', return_value={'M': ('', tpl)}):
            self.assertTrue(dlg.load_template('M'))
        dlg.apply()
        self.assertEqual((o.gravure_rule, o.link_group), (879, 'g1'))

    def test_fields_without_effect_on_a_laser_are_hidden(self):
        for kind in ('laser', 'laser_gravure', 'laser_decoupe'):
            o = self.op(kind, safe_z=7.0, safe_z_faced=1.5, clear_z=1.0, wrap_radius=20.0)
            before = o.to_dict()
            dlg = self.form(o)
            for n in ('safe_z', 'safe_z_faced', 'clear_z', 'z_start', 'wrap', 'wrap_radius'):
                self.assertTrue(dlg.rows[n][1].isHidden(), f'avant : « {n} » montré ({kind})')
            self.assertEqual(dlg.rows['resolution'][1].isHidden(), kind != 'laser_gravure')
            dlg.apply()
            self.assertEqual(o.to_dict(), before)
        self.assertIn('lignes du remplissage', dlg_text(self.form(self.op()), 'resolution'))
        high = self.form(self.op(z_start=0.5))                   # au-dessus de 0, le programme laser est vide : montré
        self.assertFalse(high.rows['z_start'][1].isHidden())
        self.assertIn('ne marque rien', dlg_text(high, 'z_start'))

    def test_laser_section_first_and_milling_layout_kept(self):
        from vectordrive.ui import cam_panel as CP
        st = self.w.settings
        for k in (CP.CASES_KEYS[True], 'fao/cases_laser'):
            self.addCleanup(lambda k=k: st.remove(k))
        mine = [['Vitesses', 'Outil'], ['Entrées et liaisons', 'Profondeurs', 'Laser']]
        st.setValue(CP.SWAPPED_KEY, True)
        st.setValue(CP.CASES_KEYS[True], json.dumps(mine))
        dlg = self.form(self.op())
        self.assertEqual(dlg.board.layout_now()[1][:3], ['Laser', 'Vitesses', 'Entrées et liaisons'])
        dlg.board.save()
        self.assertEqual(json.loads(st.value(CP.CASES_KEYS[True])), mine)            # celle du fraisage : pas touchée
        mill = model.CamTool(name='Fraise', diameter=2.0, number=1)
        self.setup.tools.append(mill)
        cut = self.form(model.Operation(name='D', kind='contour', tool_id=mill.id), kind_choice=True)
        self.assertEqual(cut.board.layout_now()[0][:2], ['Vitesses', 'Outil'])
        box = cut.widgets['kind']
        box.setCurrentIndex(box.findData('laser_gravure'))       # la stratégie devient laser : sa disposition
        self.assertEqual(cut.board.layout_now()[1][0], 'Laser')
        box.setCurrentIndex(box.findData('contour'))
        self.assertEqual(cut.board.layout_now()[0][:2], ['Vitesses', 'Outil'])

    def test_alarm_visible_without_scrolling(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QApplication
        self.laser.frequency, self.laser.pulse = 90.0, 120
        for kind in ('laser', 'laser_gravure', 'laser_decoupe'):
            dlg = self.form(self.op(kind))
            dlg.resize(1300, 700)
            dlg.show()
            for _ in range(4):
                QApplication.processEvents()
            note = dlg.couple_box.note
            sa = next(x for x in dlg.board.scrolls if x.isAncestorOf(note))
            self.assertEqual(dlg.couple_box.level, 'alarme')
            self.assertTrue(sa.viewport().rect().contains(note.mapTo(sa.viewport(), QPoint(0, 0))))
            self.assertTrue(sa.viewport().rect().contains(note.mapTo(sa.viewport(), note.rect().bottomRight())),
                            'avant : sous le bord droit, ou plus bas que la zone montrée')
            self.assertFalse(any(x.horizontalScrollBar().isVisible() for x in dlg.board.scrolls))
            dlg.hide()

    def test_source_set_on_the_tool_at_ok(self):
        o = self.op()
        dlg = self.form(o)
        self.assertEqual((dlg.source_spins['frequency'].value(), dlg.source_spins['pulse'].value()), (200.0, 60))
        self.assertIn('200-60', dlg.couple_box.note.text())
        dlg.source_spins['pulse'].setValue(100)
        dlg.source_spins['frequency'].setValue(150.0)
        self.assertEqual((self.laser.frequency, self.laser.pulse), (200.0, 60))      # pas avant l'OK
        dlg.apply()
        self.assertEqual((self.laser.frequency, self.laser.pulse, self.laser.power), (150.0, 100, 80.0))

    def test_outline_box_labelled_and_default(self):
        from vectordrive.ui.cam_panel import PRESETS, field_label
        self.assertIn('contour', field_label('finish', 'laser_gravure').lower())
        self.assertTrue(PRESETS['laser_gravure'][2].get('finish'), 'nouvelle gravure laser : contour gravé d’office')
        self.assertFalse(model.Operation(kind='laser_gravure').finish)               # anciens dessins : inchangés
        o = self.op()
        dlg = self.form(o)
        self.assertFalse(dlg.rows['finish'][1].isHidden())
        self.assertFalse(dlg.widgets['finish'].isChecked())

    def test_process_tool_sets_the_outline(self):
        (a, b), _n = toollib.import_file(write(self.dir, recipes=(PLEIN, TRAIT)))
        self.setup.tools += [a, b]
        dlg = self.form(self.op(finish=True))
        box = dlg.widgets['tool_id']
        box.setCurrentIndex(box.findData(a.id))
        self.assertFalse(dlg.widgets['finish'].isChecked(), 'process `hatch_outline: false`')
        box.setCurrentIndex(box.findData(b.id))
        self.assertTrue(dlg.widgets['finish'].isChecked())

    def test_old_last_values_do_not_untick_the_outline(self):
        from vectordrive.ui.cam_panel import CamPanel
        self.assertEqual(CamPanel._outline_skip({'op': {'finish': False}}), {'finish'})
        self.assertEqual(CamPanel._outline_skip({'contour_laser': 1}), frozenset())

    def new(self, finish=None):
        """Nouvelle gravure laser par la palette, formulaire validé sans être montré ; `finish` : retenu ensuite."""
        from vectordrive.ui.cam_panel import FieldsDialog
        with mock.patch.object(FieldsDialog, 'exec', side_effect=AssertionError('formulaire ouvert')):
            o = self.p.new_operation('laser_gravure', form=False)
        if finish is not None:
            o.finish = finish
            self.p.remember('laser_gravure', o, self.p.setup())
        return o

    def test_new_operation_engraves_the_outline(self):
        from vectordrive.cam import templates as TPL
        from vectordrive.core import geom
        from vectordrive.core.document import Shape
        sh = Shape(path=geom.Path([geom.rect(0, 0, 10, 6)]), tool=0)
        self.p.doc.add(sh)
        self.p._scope = lambda: {'items': [sh.id], 'sources': []}
        self.addCleanup(lambda: self.p.__dict__.pop('_scope', None))
        self.p.save(self.setup)
        self.w.settings.remove(self.p.LAST_KEY)
        self.addCleanup(lambda: self.w.settings.remove(self.p.LAST_KEY))
        self.assertTrue(self.new().finish, 'avant : contour pas gravé')
        self.assertFalse(self.new(finish=False).finish)          # décoché par l'utilisateur : retenu
        self.assertFalse(self.new().finish)
        old = {'laser_gravure': TPL.single(model.Operation(kind='laser_gravure', finish=False), self.laser, '',
                                           'laser_gravure')}     # dernières valeurs d'avant ce round
        self.w.settings.setValue(self.p.LAST_KEY, json.dumps(old, ensure_ascii=False))
        self.assertTrue(self.new().finish)

    def test_source_of_a_library_tool_goes_to_the_drawing_copy(self):
        lib = model.CamTool(name='Laser de ma liste', kind='laser', diameter=0.03, number=8, power=50.0,
                            frequency=200.0, pulse=60, feed=9000.0)
        o = self.op()
        dlg = self.form(o, library=[lib])
        box = dlg.widgets['tool_id']
        box.setCurrentIndex(box.findData('lib:' + lib.id))
        self.assertEqual(dlg.source_spins['power'].value(), 50.0)
        dlg.source_spins['power'].setValue(35.0)
        dlg.apply()
        (copy,) = dlg.new_tools
        self.assertEqual((copy.power, o.tool_id, lib.power, self.laser.power), (35.0, copy.id, 50.0, 80.0))

    def choose(self, dlg, tool, lib=False):
        box = dlg.widgets['tool_id']
        box.setCurrentIndex(box.findData(('lib:' if lib else '') + tool.id))

    def shown(self, dlg) -> tuple:
        w = dlg.widgets['feed']                                  # (0 : l'avance de l'outil, écrite dans le champ)
        self.assertTrue(w.value() or w.specialValueText() or w.lineEdit().placeholderText() or w.toolTip())
        return tuple(dlg.source_spins[k].value() for k in ('power', 'frequency', 'pulse'))

    def test_namesake_set_otherwise_is_never_taken(self):
        """Relecture, point 1 : le dessin a « Laser A » à 80 %, Mes outils un autre « Laser A » de même Ø à 20 %."""
        for k, v in (('power', 20.0), ('pulse', 200), ('frequency', 150.0), ('feed', 5000.0), ('number', 7)):
            lib = model.CamTool.from_dict(dict(self.laser.to_dict(), id=model.new_id(), **{k: v}))
            o = self.op()
            dlg = self.form(o, library=[lib])
            self.choose(dlg, lib, lib=True)
            seen = self.shown(dlg)
            dlg.apply()
            (got,) = [t for t in self.setup.tools + dlg.new_tools if t.id == o.tool_id]
            self.assertIsNot(got, self.laser, 'avant : 20 % montrés, 80 % écrits')
            self.assertEqual((got.power, got.frequency, got.pulse), seen)
            self.assertEqual((getattr(got, k), self.laser.power, self.laser.pulse), (v, 80.0, 60))
        twin = model.CamTool.from_dict(dict(self.laser.to_dict(), id=model.new_id()))
        o = self.op()
        dlg = self.form(o, library=[twin])
        self.choose(dlg, twin, lib=True)
        dlg.apply()
        self.assertEqual((o.tool_id, dlg.new_tools), (self.laser.id, []))        # les mêmes réglages : pas de doublon

    def test_an_edit_takes_the_shown_values_only(self):
        lib = model.CamTool.from_dict(dict(self.laser.to_dict(), id=model.new_id(), power=20.0))
        o = self.op()
        dlg = self.form(o, library=[lib])
        self.choose(dlg, lib, lib=True)
        dlg.source_spins['pulse'].setValue(100)
        seen = self.shown(dlg)
        dlg.apply()
        (got,) = dlg.new_tools
        self.assertEqual((got.power, got.frequency, got.pulse, got.feed), (*seen, lib.feed))
        self.assertEqual((seen[0], seen[2], self.laser.power, self.laser.pulse), (20.0, 100, 80.0, 60))

    def test_other_duration_takes_a_free_entry(self):
        """Contre-relecture, point 1 : le dessin a T4 à 60 ns ; la même entrée à 80 ns ne se crée pas."""
        free = max(t.number for t in self.setup.tools) + 1
        for lib in (True, False):
            twin = model.CamTool.from_dict(dict(self.laser.to_dict(), id=model.new_id()))
            o = self.op()
            if not lib:                                          # un autre laser du dessin, à la même entrée
                self.setup.tools.append(twin)
                o.tool_id = twin.id
            dlg = self.form(o, library=[twin] if lib else [])
            if lib:
                self.choose(dlg, twin, lib=True)
            dlg.source_spins['pulse'].setValue(80)
            self.assertIn(f'entrée libre n° {free}', dlg.source_note.text())
            dlg.apply()
            got = next(t for t in self.setup.tools + dlg.new_tools if t.id == o.tool_id)
            self.assertEqual((got.pulse, got.number, self.laser.pulse, self.laser.number), (80, free, 60, 4),
                             'avant : T4 à 60 ns et T4 à 80 ns')
            self.assertTrue(model.auto_entry(got))               # dit à la vérification, jusqu'à la fiche validée
            self.setup.tools[:] = [self.laser]
        o = self.op()                                            # seul à son entrée : il la garde
        dlg = self.form(o)
        dlg.source_spins['pulse'].setValue(80)
        self.assertNotIn('entrée libre', dlg.source_note.text())
        dlg.apply()
        self.assertEqual((self.laser.pulse, self.laser.number), (80, 4))

    def test_duration_comes_from_the_store_and_it_is_said(self):
        """Relecture, points 2 et 3 : le programme n'écrit pas la durée ; l'entrée du magasin est dite et se règle."""
        dlg = self.form(self.op())
        self.assertIn('n° 4 du magasin laser de la machine vaille 60 ns', dlg.couple_box.note.text())
        dlg.source_spins['pulse'].setValue(200)
        self.assertIn('vaille 200 ns', dlg.couple_box.note.text())
        other = model.CamTool(name='Laser B', kind='laser', diameter=0.05, number=0, power=30.0, frequency=200.0,
                              pulse=60)
        self.setup.tools.append(other)
        dlg = self.form(self.op())
        self.choose(dlg, other)
        self.assertIn('n’est pas réglée', dlg.couple_box.note.text())
        card = self.form(self.laser)                             # la fiche de l'outil
        self.assertEqual(dlg_text(card, 'number'), 'Entrée du magasin laser (T)')
        self.assertFalse(card.rows['number'][1].isHidden())
        near = card.rows['pulse'][1].parentWidget().layout()
        rows = [near.getWidgetPosition(card.rows[n][1])[0] for n in ('pulse', 'number')]
        self.assertEqual(rows[1], rows[0] + 1)                   # juste sous la durée
        card.widgets['number'].setValue(6)
        self.assertIn('n° 6', card.couple_box.note.text())
        card.apply()
        self.assertEqual(self.laser.number, 6)

    def test_entry_given_automatically_is_said(self):
        from vectordrive.cam import preflight, strategies
        from vectordrive.core import geom
        from vectordrive.core.document import Shape
        lib = model.CamTool(name='Laser neuf', kind='laser', diameter=0.05, number=0, power=30.0, frequency=200.0,
                            pulse=60)
        o = self.op()
        dlg = self.form(o, library=[lib])
        self.choose(dlg, lib, lib=True)
        dlg.apply()
        (got,) = dlg.new_tools
        self.assertTrue(got.number > 0 and model.auto_entry(got))
        self.setup.tools.append(got)
        self.assertIn('donné d’office', self.form(o).couple_box.note.text())
        doc = self.p.doc
        doc.add(Shape(path=geom.Path([geom.rect(0, 0, 10, 6)]), tool=0))

        def said():
            r = preflight.inspect(doc, self.setup, [strategies.compute(doc, self.setup, o)])
            return [x for _lv, x in r.notes if 'donnée d’office' in x]
        self.assertEqual(len(said()), 1)
        self.form(got).apply()                                   # fiche vue et validée
        self.assertFalse(model.auto_entry(got) or said())
        self.assertNotIn(model.AUTO_ENTRY, json.dumps(tauprocess.recipe_of(got)))

    def test_laser_made_automatically_is_to_be_set(self):
        """Laser créé d'office (assistant, sans formulaire) : marqué, dit, bloquant, jusqu'à ce qu'il soit validé."""
        from vectordrive.cam import preflight, strategies
        from vectordrive.core import geom
        from vectordrive.core.document import Shape
        from vectordrive.ui import cam_panel as CP
        doc = self.p.doc
        sh = Shape(path=geom.Path([geom.rect(0, 0, 10, 6)]), tool=0)
        doc.add(sh)
        self.p._scope = lambda: {'items': [sh.id], 'sources': []}
        self.addCleanup(lambda: self.p.__dict__.pop('_scope', None))
        self.p.new_operation('laser', exec_dialog=False)
        s = self.p.setup()
        (t,), o = s.tools, s.operations[-1]
        self.assertEqual((t.extra, t.power, t.frequency, t.feed), ({'a_regler': True}, 50.0, 20.0, 1000.0))
        self.assertTrue(self.p.ops.item(0, 0).text().startswith('⚠'))
        self.assertIn('Laser à régler : puissance, fréquence et vitesse d’office', self.p.ops.item(0, 0).toolTip())
        kept = model.CamSetup.from_dict(json.loads(json.dumps(doc.extra['fao'])))
        self.assertTrue(model.to_set(kept.tools[0]), 'gardée dans le .vdz')
        tps = [strategies.compute(doc, s, o)]

        def stops():
            r = preflight.inspect(doc, s, tps)
            return [x for x in r.blocking() if 'Laser à régler' in x], \
                [x for x in preflight.safety(doc, s, tps) if 'Laser à régler' in x]
        self.assertEqual([len(x) for x in stops()], [1, 1])
        for way in ('operation', 'fiche', 'process', 'sans le montrer'):
            t.extra = {'a_regler': True}
            o.tool_id = t.id
            lib = model.CamTool(name=t.name, kind='laser', diameter=t.diameter, number=t.number, power=50.0,
                                frequency=20.0, feed=1000.0)
            dlg = CP.FieldsDialog(self.p, 'x', t if way == 'fiche' else o, doc=doc, tools=s.tools, library=[lib])
            self.addCleanup(dlg.deleteLater)
            if way == 'process':
                self.choose(dlg, lib, lib=True)
            elif way == 'sans le montrer':
                dlg.unseen = True
            elif way == 'operation':
                self.assertIn('Laser à régler', dlg.source_note.text())
            dlg.apply()
            s.tools += dlg.new_tools
            self.assertEqual([len(x) for x in stops()], [1, 1] if way == 'sans le montrer' else [0, 0], way) \
                if way != 'process' else self.assertFalse(model.to_set(s.tool(o.tool_id)))
        self.assertNotIn('extra', model.CamTool(kind='laser').to_dict())         # sans marque : écrit comme avant
        self.assertEqual(model.CamTool.from_dict({'extra': 3}).extra, {})

    def test_hidden_values_do_not_act(self):
        """Relecture, point 4 : surépaisseur et finition d'un dessin d'avant restent montrées ; une fraise garde les
        siennes, même sur une machine laser."""
        names = ('stock', 'finish', 'climb')
        plain = self.form(self.op('laser_decoupe', climb=model.Operation().climb))
        self.assertTrue(all(plain.rows[n][1].isHidden() for n in names if n in plain.rows))
        old = self.form(self.op('laser_decoupe', stock=0.3, finish=True))
        self.assertFalse(old.rows['stock'][1].isHidden() or old.rows['finish'][1].isHidden(),
                         'avant : masquées, et 72 traits au lieu de 60')
        cut = self.form(self.op('contour', stock=0.3, finish=True))
        self.assertFalse(cut.rows['finish'][1].isHidden())
        self.assertTrue(cut.rows['spindle'][1].isHidden())
        mill = model.CamTool(name='Fraise', diameter=2.0, number=1)
        self.setup.tools.append(mill)
        from vectordrive.cam import machines
        with mock.patch.object(machines, 'kind_of', return_value='laser'):
            dlg = self.form(model.Operation(name='D', kind='contour', tool_id=mill.id, stock=0.3, finish=True))
            for n in ('spindle', 'plunge', 'finish', 'finish_feed'):
                self.assertFalse(dlg.rows[n][1].isHidden(), f'avant : « {n} » masqué pour une fraise')

    def test_outline_acts_on_the_path(self):
        from vectordrive.cam import strategies
        from vectordrive.core import geom
        from vectordrive.core.document import Shape
        doc = self.p.doc
        sh = Shape(path=geom.Path([geom.rect(0, 0, 10, 6)]), tool=0)
        doc.add(sh)
        (plein, trait), _n = toollib.import_file(write(self.dir, recipes=(PLEIN, TRAIT)))
        self.setup.tools += [plein, trait]

        def border(tool):                                        # longueur gravée le long du bas de la forme
            o = self.op(finish=False)
            dlg = self.form(o)                                   # comme à l'écran : l'outil choisi dans le formulaire
            box = dlg.widgets['tool_id']
            box.setCurrentIndex(box.findData(tool.id))
            dlg.apply()
            pos, total = None, 0.0
            for m in strategies.compute(doc, self.setup, o).moves:
                if m.kind == 'feed' and pos is not None and abs(m.x) < 1e-6 and abs(pos[0]) < 1e-6:
                    total += abs(m.y - pos[1])
                pos = (m.x, m.y)
            return total
        self.assertEqual(round(border(plein), 3), 0.0)           # `hatch_outline: false` : le remplissage seul
        self.assertEqual(round(border(trait), 3), 6.0)           # contour gravé


class Entry(unittest.TestCase):
    """Contre-relecture, point 1 : deux durées pour une entrée du magasin bloquent, même vérification coupée."""

    def test_two_durations_for_one_entry_block(self):
        from vectordrive.cam import preflight, strategies
        from vectordrive.core import geom
        from vectordrive.core.document import Document, Shape
        doc = Document()
        doc.plate = None
        doc.add(Shape(path=geom.Path([geom.rect(0, 0, 4, 2)]), tool=0))
        for pulse, blocks in ((80, True), (100, False)):
            a = model.CamTool(name='A', kind='laser', diameter=0.03, number=9, power=50.0, frequency=80.0, pulse=100)
            b = model.CamTool(name='B', kind='laser', diameter=0.03, number=9, power=80.0, frequency=80.0, pulse=pulse)
            s = model.CamSetup(tools=[a, b], operations=[model.Operation(kind='laser', tool_id=a.id),
                                                         model.Operation(kind='laser', tool_id=b.id)])
            tps = [strategies.compute(doc, s, o) for o in s.operations]
            stop = [t for t in preflight.safety(doc, s, tps) if 'n° 9 du magasin laser' in t]
            self.assertEqual(len(stop), int(blocks), 'avant : un avertissement, programme écrit')
            r = preflight.inspect(doc, s, tps)
            levels = {lv for lv, t in r.notes if 'n° 9 du magasin laser' in t}
            self.assertEqual(levels, {preflight.BLOQUANT if blocks else preflight.ATTENTION})
            if blocks:
                self.assertIn('80 et 100 ns', stop[0])
            self.assertEqual(preflight.safety(doc, s, tps[:1]), [])             # un seul des deux : rien


if __name__ == '__main__':
    unittest.main()
