import tests  # noqa: F401  (dossiers du poste redirigés)

"""Round rshift (demande du 05/12) : « Datron ShiftWcsInc n'est actif que pendant le programme, à la fin prog l'origine
machine revient à la même valeur qu'avant l'execution ».

La règle, dans la vérification des rapides (`cam.rapid_check`, lecture SimPL) : un ShiftWcsInc s'ajoute aux précédents
et reste actif dans tout le reste du programme, sous-programmes et programmes appelés compris ; un décalage fait dans
un programme appelé reste actif après son retour ; chaque programme relu repart de zéro.

- `Rule` : la règle fixée (déjà suivie avant ce round : ces essais passent aussi sur l'arbre d'avant) ;
- `ModuleShift` : le contrôle « module lancé à un décalage hors de la surface » compare le décalage où le module
  usine (ses propres décalages compris ; texte gravé compris) ; un module qui n’usine rien n’est pas comparé."""
import os
import pathlib
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rshift.ini'))

from tests import test_round1254 as R1254  # noqa: E402

from vectordrive.cam import model  # noqa: E402
from vectordrive.cam import rapid_check as RC  # noqa: E402

BEFORE = 'avant : le décalage comparé était celui de l’appel, même pour un module qui n’usine rien'

#: un module qui décale le repère sans le rendre, puis usine un peu
MOD = """module M
export program Main
\tShiftWcsInc Z=-0.5
\tTool type="REF1"
\tRapid X=1 Y=1 Z=3
endprogram
end
"""
#: un programme qui l'appelle deux fois puis usine lui-même
MAIN = """module M
usermodule UM_a="{p}"
export program Main
\tAbsolute
\tUM_a
\tUM_a
\tTool type="REF1"
\tRapid X=2 Y=2 Z=3
endprogram
end
"""
#: un sous-programme du même fichier qui décale, puis un mouvement dans le programme principal
SUB = """module M
export program Main
\tAbsolute
\tNiveau
\tTool type="REF1"
\tRapid X=2 Y=2 Z=3
endprogram
program Niveau
\tShiftWcsInc Z=-0.25
endprogram
end
"""


def z_of(runs, name) -> list:
    return [[round(s[3], 6) for s in r.steps] for r in runs if r.name == name and r.steps]


class Rule(unittest.TestCase):
    """La règle de la machine (fixée ; déjà suivie avant ce round)."""

    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        (self.dir / 'a.simpl').write_text(MOD, encoding='utf-8')
        self.main = MAIN.replace('{p}', str(self.dir / 'a.simpl'))
        self.path = str(self.dir / 'main.simpl')

    def read(self, text, name='main.simpl'):
        rd = RC._SimplReader(None, RC.Heights(), rules=[])
        rd.read(text, name, self.path)
        return rd

    def test_called_twice_shifts_twice_and_stays_after_return(self):
        rd = self.read(self.main)
        self.assertAlmostEqual(rd.shift[2], -1.0)                       # deux appels : -0,5 deux fois
        self.assertEqual(z_of(rd.runs, 'a.simpl'), [[99.5, 2.5], [99.0, 2.0]])   # le 2e appel part de -0,5
        self.assertEqual(z_of(rd.runs, 'main.simpl'), [[99.0, 2.0]])    # au retour : toujours -1

    def test_subprogram_shift_stays_in_the_main_program(self):
        rd = self.read(SUB)
        self.assertEqual(z_of(rd.runs, 'main.simpl'), [[99.75, 2.75]])

    def test_each_program_starts_from_zero(self):
        runs, issues, _box, _top = RC._program_runs([('main.simpl', self.main), ('reprise.simpl', self.main)], None,
                                                    path=self.path, heights=RC.Heights())
        self.assertEqual(issues, [])
        self.assertEqual(z_of(runs, 'a.simpl'), [[99.5, 2.5], [99.0, 2.0]] * 2)   # la reprise : rien d'hérité
        self.assertEqual(z_of(runs, 'reprise.simpl'), [[99.0, 2.0]])


#: un module qui ne fait que descendre le repère à la surface surfacée (0,04 - 0,1 = -0,06)
DOWN = """module M
export program Main
\tShiftWcsInc Z=-0.1
endprogram
end
"""
#: un module qui ne fait que graver du texte (cycle de la machine non tracé)
TEXT = """module M
import Engrave
export program Main
\tTool type="REF1"
\tSafeRapid X=20 Y=20 Z=5
\tEngrave::StandardTextEngrave (text="A" height=3 depth=0.1)
endprogram
end
"""


class ModuleShift(unittest.TestCase):
    """Le programme d'ensemble du round 1254 (surfaçage à +0,04, 0,1 de passe : surface à -0,06), son décalage
    -0,06 devant le logo remplacé par `between`."""

    def setUp(self):                                     # le lecteur T:\ du poste jamais interrogé
        from vectordrive.cam import ncpaths
        p = mock.patch.dict(ncpaths._DOWN, {'t:': float('inf')})
        p.start()
        self.addCleanup(p.stop)

    def files(self, between='', logo=None):
        d = pathlib.Path(tempfile.mkdtemp())
        text = R1254.MAIN.replace('    ShiftWcsInc Z={shift}\n', between)
        text = text.replace('usermodule UM_logo=', 'usermodule UM_bas="network:T:\\Atelier\\essai\\bas.simpl"\n'
                                                   'usermodule UM_logo=')
        (d / 'ensemble.simpl').write_text(text, encoding='utf-8')
        (d / 'bas.simpl').write_text(DOWN, encoding='utf-8')
        (d / 'logo.simpl').write_text(R1254.LOGO if logo is None else logo, encoding='utf-8')
        return d / 'ensemble.simpl'

    def run_check(self, main):
        s = model.CamSetup(tools=[model.CamTool(name='Fraise 1', kind='fraise', diameter=1.0, ref='REF1')])
        return RC.check_file(main, s, heights=RC.Heights(raw=2.0, cut=0.2), rules=[])

    def test_reference_logo_launched_too_high_is_said(self):
        got = self.run_check(self.files())                               # sans rien entre : logo à +0,04
        self.assertEqual([i.kind for i in got].count('decalage'), 1)

    def test_module_that_only_shifts_is_not_compared(self):
        got = self.run_check(self.files(between='    UM_bas\n'))          # le logo lancé à -0,06 : la surface
        self.assertNotIn('decalage', R1254.kinds(got), BEFORE)

    def test_shift_made_in_the_module_counts_where_it_cuts(self):
        logo = R1254.LOGO.replace('\tAbsolute\n', '\tAbsolute\n\tShiftWcsInc Z=-0.1\n')
        got = self.run_check(self.files(between='', logo=logo))         # appelé à +0,04, usine à -0,06
        self.assertNotIn('decalage', R1254.kinds(got), BEFORE)

    def test_text_only_module_still_compared(self):
        got = self.run_check(self.files(between='', logo=TEXT))         # texte gravé seul, lancé à +0,04
        dec = [i for i in got if i.kind == 'decalage']
        self.assertEqual(len(dec), 1, [i.kind for i in got])
        self.assertIn('usine au décalage ShiftWcsInc cumulé Z 0,040', dec[0].text())
        self.assertIn('0,100 mm au-dessus de la surface', dec[0].text())

    def test_still_said_when_the_module_cuts_off_the_surface(self):
        got = self.run_check(self.files(between='    UM_bas\n    UM_bas\n'))   # deux fois : -0,16, sous la surface
        dec = [i for i in got if i.kind == 'decalage']
        self.assertEqual(len(dec), 1, R1254.kinds(got))                  # le logo seul, pas les UM_bas
        self.assertIn('« logo.simpl »', dec[0].text())
        self.assertIn('0,100 mm sous la surface', dec[0].text())


if __name__ == '__main__':
    unittest.main()
