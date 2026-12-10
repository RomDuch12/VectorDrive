"""Round 1209 (relecture du round 1208) : texte du programme reposé → place du dessin refaite ; « Largeur naturelle »
garde `DRAWING_MIN` au dessin ; plan non déplié pendant que la colonne Datron se refait."""
import os
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'r1209.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.ui import columns as C  # noqa: E402

app = QApplication.instance() or QApplication([])


def fake(**kw):
    f = types.SimpleNamespace(_text_released=mock.Mock(), _room_soon=mock.Mock(), _program_grown=mock.Mock(),
                              _busy=False, _settling=False, _win_shown=True)
    f.__dict__.update(kw)
    return f


class TextDock(unittest.TestCase):
    def test_redocked_text_remakes_the_drawing_room(self):
        f = fake()
        C.Columns._text_floated(f, False)
        f._room_soon.assert_called_once_with()
        f._text_released.assert_not_called()

    def test_floated_text_releases_the_outline(self):
        f = fake()
        C.Columns._text_floated(f, True)
        f._text_released.assert_called_once_with()
        f._room_soon.assert_not_called()


class Outline(unittest.TestCase):
    def prog(self):
        return types.SimpleNamespace(outline_released=mock.Mock())

    def test_not_released_while_the_column_is_rebuilt(self):
        for busy, settling in ((True, False), (False, True)):
            p = self.prog()
            f = fake(win=types.SimpleNamespace(program_panel=p), _busy=busy, _settling=settling)
            C.Columns._text_released(f)
            p.outline_released.assert_not_called()

    def test_released_otherwise(self):
        p = self.prog()
        f = fake(win=types.SimpleNamespace(program_panel=p))
        C.Columns._text_released(f)
        p.outline_released.assert_called_once_with()


class NaturalWidth(unittest.TestCase):
    def test_drawing_keeps_drawing_min(self):
        st = mock.Mock()
        central = mock.Mock()
        central.width.return_value = 1500
        dp = object()
        win = types.SimpleNamespace(dock_program=dp, centralWidget=lambda: central)
        f = fake(win=win, _st=lambda: st, side=lambda d: 'gauche')
        C.Columns.program_natural_width(f)
        st.remove.assert_called_once_with(C.PROGRAM_SET_KEY)
        f._program_grown.assert_called_once_with('gauche', 1500 - C.DRAWING_MIN, asked=True)   # (en onglet aussi)
        f._room_soon.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
