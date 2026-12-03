"""Round rfont11 (suite du round 1256 des polices, relecture) : le nettoyage des temporaires de polices.json continue
après un temporaire disparu entre `glob` et `stat`. Dossiers temporaires seulement, aucune police lue."""
import os
import pathlib
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfont11.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from vectordrive.core import fonts  # noqa: E402

BEFORE = 'avant : défaut relevé à la relecture du round 1256'


class Sweep(unittest.TestCase):
    def test_vanished_temp_does_not_stop_sweep(self):
        cf = pathlib.Path(tempfile.mkdtemp()) / 'polices.json'
        gone, old = (cf.parent / f'{cf.name}.{n}.tmp' for n in ('111-1', '222-2'))
        for p in (gone, old):
            p.write_text('{', encoding='utf-8')
            two_hours = time.time() - 7200
            os.utime(p, (two_hours, two_hours))
        real_glob, real_stat = pathlib.Path.glob, pathlib.Path.stat

        def glob(d, pattern, *a, **k):                       # `gone` d'abord : vu par `glob`…
            return sorted(real_glob(d, pattern, *a, **k), key=lambda p: p != gone)

        def stat(p, *a, **k):                                # … puis remplacé par son processus avant `stat`
            if p == gone:
                raise FileNotFoundError(str(p))
            return real_stat(p, *a, **k)
        with mock.patch.object(pathlib.Path, 'glob', glob), mock.patch.object(pathlib.Path, 'stat', stat):
            fonts._sweep_temps(cf)
        self.assertFalse(old.exists(), BEFORE)                              # le suivant est nettoyé quand même


if __name__ == '__main__':
    unittest.main()
