"""Round « dseries » (24/12) : retoucher une opération refait celles qui lui sont liées, sans mettre le reste à refaire ;
une autre opération changée, éteinte ou déplacée entre-temps est toujours refaite avant l'écriture."""
import os
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'dseries.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401  (dossiers du poste redirigés)
from tests import test_round1454 as dundo  # noqa: E402

from vectordrive.cam import model  # noqa: E402


def cuts(tps) -> list:
    return [(t.op_id, [(m.kind, round(m.x, 6), round(m.y, 6), round(m.z, 6)) for m in t.moves]) for t in tps]


class Linked(dundo.Base):
    def setUp(self):
        super().setUp()
        self.a, self.c, self.b = self.new(0), self.new(1), self.new(0)
        self.cp._select_row(self.cp.ops, 2)
        self.cp.toggle_link(True)
        self.cp.current_paths()
        self.assertFalse(self.cp.outdated())

    def change(self, fn):
        """Un réglage changé sans passer par le calcul."""
        s = self.cp.setup()
        fn(s.operations)
        model.store(self.w.canvas.doc, s)

    def right(self):
        """Les parcours écrits sont ceux d'un calcul entier."""
        got = cuts(self.cp.current_paths())
        self.cp.toolpaths = []
        self.assertEqual(sorted(got), sorted(cuts(self.cp.compute())))

    def test_only_what_follows_is_done_again(self):
        kept = self.path(self.c)
        self.form(0, depth=self.a.depth + 1)
        self.assertFalse(self.cp.outdated())             # (avant : toute la liste à refaire)
        self.assertIs(self.path(self.c), kept)
        self.right()

    def test_another_one_changed_meanwhile(self):
        def deeper(ops):
            ops[1].depth += 0.7
        self.change(deeper)
        self.form(0, depth=self.a.depth + 1)
        self.assertTrue(self.cp.outdated())
        self.right()

    def test_another_one_off_meanwhile(self):
        def off(ops):
            ops[1].enabled = False
        self.change(off)
        self.form(0, depth=self.a.depth + 1)
        self.right()

    def test_order_changed_meanwhile(self):
        def turn(ops):
            ops[1], ops[2] = ops[2], ops[1]
        self.change(turn)
        self.form(0, depth=self.a.depth + 1)
        self.right()

    def test_the_last_one_changed(self):
        self.form(2, depth=self.b.depth + 0.5)
        self.assertFalse(self.cp.outdated())
        self.right()


if __name__ == '__main__':
    unittest.main()
