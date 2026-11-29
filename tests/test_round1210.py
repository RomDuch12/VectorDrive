"""Round 1210 (relecture du round 1209) : texte du programme remis à gauche → place du dessin refaite ; rien de
programmé la fenêtre pas montrée."""
import os
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'r1210.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

import tests  # noqa: E402,F401
from PySide6.QtWidgets import QApplication  # noqa: E402

from vectordrive.ui import columns as C  # noqa: E402
from vectordrive.ui import program_window as P  # noqa: E402

app = QApplication.instance() or QApplication([])


class TextFloated(unittest.TestCase):
    def test_nothing_scheduled_window_not_shown(self):
        f = types.SimpleNamespace(_text_released=mock.Mock(), _room_soon=mock.Mock(), _win_shown=False)
        C.Columns._text_floated(f, False)
        f._room_soon.assert_not_called()

    def test_scheduled_window_shown(self):
        f = types.SimpleNamespace(_text_released=mock.Mock(), _room_soon=mock.Mock(), _win_shown=True)
        C.Columns._text_floated(f, False)
        f._room_soon.assert_called_once_with()


class PutTextLeft(unittest.TestCase):
    def run_put(self, shown):
        viewer = object()
        d = mock.Mock()
        d.isFloating.return_value = False
        d.widget.return_value = viewer
        cols = mock.Mock()
        cols.free_program.return_value = False
        cols.side.return_value = None
        cols._quiet.side_effect = lambda fn: fn()
        cols._win_shown = shown
        win = mock.Mock()
        win.columns = cols
        win.isVisible.return_value = True
        win.isMinimized.return_value = False
        win.tabifiedDockWidgets.return_value = []
        f = types.SimpleNamespace(win=win, text_dock=lambda: d, viewer=viewer, text_side=lambda: 'gauche',
                                  _laid=None)
        P.ProgramPanel.put_text_dock(f, 'gauche')
        win.addDockWidget.assert_called_once()
        return cols

    def test_left_remakes_the_drawing_room(self):
        self.run_put(True)._room_soon.assert_called_once_with()

    def test_left_window_not_shown_nothing_scheduled(self):
        self.run_put(False)._room_soon.assert_not_called()


if __name__ == '__main__':
    unittest.main()
