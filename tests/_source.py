"""Le texte de la fenêtre principale pour les essais qui le lisent : `ui/main_window.py` et les modules
`ui/mainwin/*.py` où ses méthodes sont rangées par sujet (outil split_mw.py)."""
import contextlib
import importlib
import pathlib
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
UI = ROOT / 'vectordrive' / 'ui'


def window_files() -> list:
    """`main_window.py`, puis les modules de `mainwin/` dans l'ordre des noms."""
    return [UI / 'main_window.py'] + sorted((UI / 'mainwin').glob('*.py'))


def window_source() -> str:
    """Tout le texte de la fenêtre (ce que donnait `main_window.py` seul avant la découpe)."""
    return '\n'.join(p.read_text(encoding='utf-8') for p in window_files())


def window_modules() -> list:
    """Les modules chargés : `main_window`, puis ceux de `mainwin`."""
    from vectordrive.ui import main_window
    return [main_window] + [importlib.import_module(f'vectordrive.ui.mainwin.{p.stem}')
                            for p in window_files()[1:] if p.stem != '__init__']


@contextlib.contextmanager
def window_patch(name: str, new=mock.DEFAULT, **kwargs):
    """`mock.patch('vectordrive.ui.main_window.<name>', new, **kwargs)` pour toute la fenêtre : le même objet
    remplace le nom dans `main_window` et dans chaque module de `mainwin` qui l'importe. Sans `new` : un
    `MagicMock(**kwargs)` (`return_value=`, `side_effect=`… comme `mock.patch`)."""
    if new is mock.DEFAULT:
        new = mock.MagicMock(**kwargs)
    elif kwargs:
        raise TypeError('window_patch : new et des arguments de MagicMock à la fois')
    with contextlib.ExitStack() as stack:
        for m in window_modules():
            if hasattr(m, name):
                stack.enter_context(mock.patch.object(m, name, new))
        yield new
