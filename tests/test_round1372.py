"""Round « rgelio » (demande du 15/12 : « invest debug improve […] en ciblant les lags de certaines fonctions qui
donnent l'impression que vd ne répond pas et windows propose de kill or wait ») : ouvrir, importer, enregistrer,
garder un onglet fermé, la récupération et les annulations ne figent plus la fenêtre sur les grands dessins, et
leur résultat ne change pas."""
import copy
import json
import os
import pathlib
import shutil
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rgelio.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ.setdefault('VECTORDRIVE_CLOSED_TABS', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Group, Layer, Shape, Text  # noqa: E402
from vectordrive.io import native, registry  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : ce travail se faisait dans le fil de l’interface (fenêtre figée sur un grand dessin)'


def drawing(n=300, layers=4, groups=True):
    """Dessin fabriqué : rectangles arrondis, cercles, polylignes, étoiles ; des groupes imbriqués, un texte."""
    import math
    doc = Document(layers=[Layer(name=f'Calque {k + 1} é', tool=k % 8) for k in range(layers)])
    for i in range(n):
        x, y = (i % 100) * 6.0, (i // 100) * 6.0
        k = i % 4
        c = (geom.rect(x, y, 5, 4, 0.5) if k == 0 else geom.circle((x + 2.5, y + 2.5), 2.2) if k == 1 else
             geom.polyline([(x + 5 * j / 23, y + 2 + 1.5 * math.sin(j + i)) for j in range(24)]) if k == 2 else
             geom.star((x + 2.5, y + 2.5), 2.4, 1.1, 5))
        doc.layers[i % layers].items.append(Shape(path=geom.Path([c]), tool=i % 3, extra={'n': i, 'é': [1.5, None]}))
    if groups:
        inner = Group(children=[Shape(path=geom.Path([geom.rect(-20, -20, 3, 3)])),
                                Shape(path=geom.Path([geom.circle((-10, -10), 1)]))])
        doc.layers[0].items.append(Group(children=[inner, Shape(path=geom.Path([geom.rect(-30, -5, 2, 2)]))],
                                         name='groupe « deux »'))
        doc.layers[1].items.append(Text(text='Plaque n° 1', font='VD Géo', size=4,
                                        matrix=geom.Affine.translation(0, -40)))
    return doc


def no_ids(v):
    """Le dessin écrit en dictionnaire, sans ses identifiants (un DXF, un SVG relu en donne de nouveaux)."""
    if isinstance(v, dict):
        return {k: no_ids(x) for k, x in v.items() if k != 'id'}
    if isinstance(v, list):
        return [no_ids(x) for x in v]
    return v


def lag_during(fn, *a, **k):
    """(retard le plus long d'un minuteur de 50 ms du fil de l'interface pendant fn, résultat de fn) : fn est lancée
    depuis la boucle d'événements, comme une commande."""
    gaps, last, box = [], [time.perf_counter()], {}
    t = QTimer()
    t.setInterval(50)

    def tick():
        now = time.perf_counter()
        gaps.append(now - last[0])
        last[0] = now
    t.timeout.connect(tick)
    loop = QEventLoop()

    def go():
        try:
            box['r'] = fn(*a, **k)
        finally:
            QTimer.singleShot(200, loop.quit)
    t.start()
    QTimer.singleShot(100, go)
    loop.exec()
    t.stop()
    return (max(gaps) - 0.05 if gaps else 0.0), box.get('r')


class MainThreadBoxes:
    """Compte les cadres (`bbox`) calculés — pas lus dans leur mémoire — dans le fil de l'interface."""

    def __enter__(self):
        real = geom._memo
        self.n = 0
        main = threading.main_thread()

        def spy(obj, name, key, fn):
            def counted():
                if name == 'bbox' and threading.current_thread() is main:
                    self.n += 1
                return fn()
            return real(obj, name, key, counted)
        self.p = mock.patch.object(geom, '_memo', spy)
        self.p.start()
        return self

    def __exit__(self, *exc):
        self.p.stop()
        return False


class Loads(unittest.TestCase):
    """`native.loads` : le JSON d'un .vdz décodé valeur par valeur — même résultat que `json.loads`."""

    def test_same_as_json_loads(self):
        doc = drawing(3000)
        text = native.dumps(native.to_dict(doc))
        self.assertGreater(len(text), native.LOADS_CHUNKED)
        calls = []
        real = native._DECODER.raw_decode

        def spy(s, i=0):
            calls.append(i)
            return real(s, i)
        with mock.patch.object(native._DECODER, 'raw_decode', spy):
            got = native.loads(text)
        self.assertEqual(got, json.loads(text))
        self.assertGreater(len(calls), 3000, BEFORE)          # au moins une fois par objet, jamais tout d'un coup
        # écrit autrement (espaces, retours à la ligne, clés en double, nombres, échappements) : idem
        spaced = json.dumps(native.to_dict(doc), indent=2, ensure_ascii=True)
        self.assertEqual(native.loads(spaced), json.loads(spaced))
        dup = ('{"format": "VectorDrive", "a": 1, "a": [1e5, -0.0, true, null, "\\u00e9\\n"]'
               + ' ' * native.LOADS_CHUNKED + '}')
        self.assertEqual(native.loads(dup), json.loads(dup))

    def test_errors_like_json(self):
        good = native.dumps(native.to_dict(drawing(3000)))
        for bad in (good[:-1], good + ']', good.replace('"layers"', '"layers" "x"', 1), '﻿' + good, ''):
            with self.assertRaises(ValueError) as a:
                json.loads(bad)
            with self.assertRaises(ValueError) as b:
                native.loads(bad)
            self.assertEqual(str(a.exception), str(b.exception))

    def test_read_vdz_and_companion_text(self):
        d = pathlib.Path(tempfile.mkdtemp())
        doc = drawing(3000)
        registry.save_document(doc, d / 'g.vdz')
        with mock.patch.object(native, 'loads', wraps=native.loads) as spy, \
                mock.patch.object(native, 'release', wraps=native.release) as rel:
            back = registry.open_document(d / 'g.vdz')
            native.write(back, d / 'h.vdz')
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(rel.call_count, 2)                 # le JSON relu, le dictionnaire écrit : libérés pas à pas
        self.assertEqual(zipfile.ZipFile(d / 'h.vdz').read('document.json'),
                         zipfile.ZipFile(d / 'g.vdz').read('document.json'))
        big = {'layers': [{'items': [{'k': [1.0] * 3} for _ in range(5)]}], 'extra': {'a': 1}}
        native.release(big)
        self.assertEqual(big, {'layers': [{'items': []}], 'extra': {'a': 1}})
        self.assertEqual(native.to_dict(back), native.to_dict(native.from_dict(json.loads(
            zipfile.ZipFile(d / 'g.vdz').read('document.json').decode('utf-8')))))
        # le compagnon d'un DXF : son texte est celui de json.dumps (encodé objet par objet)
        from vectordrive.io import companion
        doc.layers[0].items[0].extra['pontets'] = [[1.0, 2.0]]
        registry.save_document(doc, d / 'g.dxf')
        cp, _why = companion.sync(doc, d / 'g.dxf', mode='toujours')
        self.assertIsNotNone(cp)
        data = zipfile.ZipFile(cp).read('document.json').decode('utf-8')
        self.assertEqual(data, json.dumps(native.to_dict(doc), ensure_ascii=False, separators=(',', ':')))


class PdfSlices(unittest.TestCase):
    """Lecture des PDF : les expressions régulières travaillent par tranches de lignes, même découpage."""

    def stream(self, lines=40000):
        rows = []
        for i in range(lines):
            rows.append(f'{i % 97}.5 {i % 13} m {i}.25 -{i % 7}.0 l % note {i} sans parenthèse'.encode('latin-1'))
            if i % 1000 == 0:
                rows.append(b'/OC /MC0 BDC 0 0 1 RG')
            rows.append(b'S')
        return b'\r\n'.join(rows) + b'\nQ'

    def test_same_operations_and_small_calls(self):
        from vectordrive.io import pdf
        data = self.stream()
        self.assertGreater(len(data), 4 * pdf.SLICE)
        expected = []                                    # le découpage d'avant : tout le flux d'un coup
        operands = []
        for tok in pdf._TOKEN.findall(data):
            c = tok[:1]
            if c == b'%':
                continue
            if c == b'/':
                operands.append(pdf._name(tok))
            elif pdf._NUMBER.match(tok):
                operands.append(float(tok))
            else:
                expected.append((operands, tok.decode('latin-1')))
                operands = []
        sizes = []

        class Spy:
            def __init__(self, rx):
                self.rx = rx

            def findall(self, s, *a):
                sizes.append(len(s))
                return self.rx.findall(s, *a)

            def search(self, s, *a):
                sizes.append(len(s))
                return self.rx.search(s, *a)
        with mock.patch.object(pdf, '_TOKEN', Spy(pdf._TOKEN)), mock.patch.object(pdf, '_COMPLEX', Spy(pdf._COMPLEX)):
            got = pdf.fast_operations(data)
        self.assertEqual(got, expected)
        self.assertLess(max(sizes), pdf.SLICE + 200, BEFORE)      # jamais tout le flux en un appel (GIL rendu)
        # mots coupés juste au bord d'une tranche : `BI` (image en ligne) et une chaîne y sont vus comme dans le tout
        for tail in (b'\nBI /W 1 ID x EI', b'\n(texte) Tj', b'\n[1 2] 0 d'):
            for cut in range(-3, 4):
                pad = b'0 0 m\n' * ((pdf.SLICE + cut) // 6)
                d = pad + tail + b'\n' + pad
                self.assertEqual(pdf._search(pdf._COMPLEX, d), bool(pdf._COMPLEX.search(d)))
                self.assertEqual(pdf._search(pdf._INLINE_IMAGE, d), bool(pdf._INLINE_IMAGE.search(d)))
        one_line = b'0 0 m 1 1 l S ' * 50000                     # sans saut de ligne : un seul morceau, comme avant
        self.assertEqual(list(pdf._slices(one_line)), [one_line])

    def test_pdf_file_same_drawing(self):
        from vectordrive.io import flux_native, pdf
        d = pathlib.Path(tempfile.mkdtemp())
        registry.save_document(drawing(400, groups=False), d / 'g.pdf')
        a = registry.open_document(d / 'g.pdf')
        sizes = []
        real = pdf._slices

        def spy(data, size=None):
            parts = list(real(data, size))
            sizes.append((len(data), max(map(len, parts), default=0)))
            return iter(parts)
        with (mock.patch.object(flux_native, 'KIT', None), mock.patch.object(pdf, 'SLICE', 64),
              mock.patch.object(pdf, '_slices', spy)):    # le repli Python, par tranches minuscules
            b = registry.open_document(d / 'g.pdf')
        big = [m for n, m in sizes if n > 4096]
        self.assertTrue(big)                                      # les flux du dessin passent bien par tranches…
        self.assertLess(max(big), 4096)                           # … de la taille réglée (lue à l'appel)
        strip = lambda doc: [[(type(it).__name__, native._path_out(getattr(it, 'path', None)), it.tool)  # noqa: E731
                              for it in L.items] for L in doc.layers]
        self.assertEqual(strip(a), strip(b))


class StructCopy(unittest.TestCase):
    """Instantanés d'annulation : `struct_copy` copie comme `copy.copy`, sans son détour."""

    def test_same_copy_without_copy_copy(self):
        from vectordrive.core import document as D
        doc = drawing(200)
        items = [it for L in doc.layers for it in L.items]
        expect = []
        for it in items:
            c = copy.copy(it)
            expect.append(dict(c.__dict__, extra=dict(it.extra)))
        with mock.patch.object(D.copy, 'copy', wraps=copy.copy) as cc:
            got = [D.struct_copy(it) for it in items]
        plain = [c for c in got if not isinstance(c, Group)]
        self.assertEqual(cc.call_count, 0, BEFORE)
        for it, c, e in zip(items, got, expect):
            self.assertIsNot(c, it)
            self.assertIs(type(c), type(it))
            self.assertIsNot(c.extra, it.extra)
            if isinstance(c, Group):
                self.assertEqual(len(c.children), len(it.children))
                self.assertTrue(all(a is not b and a.id == b.id for a, b in zip(c.children, it.children)))
                continue
            self.assertEqual(c.__dict__, e)
            if isinstance(c, Shape):
                self.assertIs(c.path, it.path)                    # tracés partagés, comme avant
        self.assertTrue(plain)
        # une classe (d'un plugin…) qui a sa propre copie : `copy.copy`, comme avant

        class Odd(Shape):
            def __copy__(self):
                c = Shape.__new__(type(self))
                c.__dict__.update(self.__dict__)
                c.name = 'copié à ma façon'
                return c

        class Slotted(Shape):
            __slots__ = ('w',)

        o = Odd(path=geom.Path([geom.rect(0, 0, 1, 1)]))
        self.assertEqual(D.struct_copy(o).name, 'copié à ma façon')
        s = Slotted(path=geom.Path([geom.rect(0, 0, 1, 1)]))
        s.w = 3
        self.assertEqual(D.struct_copy(s).w, 3)

        class Args(Shape):                                   # construite avec des arguments : `copy.copy` les rend
            def __getnewargs__(self):
                return ()
        a = Args(path=geom.Path([geom.rect(0, 0, 1, 1)]))
        with mock.patch.object(D.copy, 'copy', wraps=copy.copy) as cc:
            self.assertIs(type(D.struct_copy(a)), Args)
        self.assertEqual(cc.call_count, 1)


class Switch(unittest.TestCase):
    """Pendant un calcul suivi (et un fil de fond `responsive`), le GIL revient vite au fil de l'interface."""

    def test_interval_during_run_and_back(self):
        from vectordrive.ui import progress
        from PySide6.QtWidgets import QWidget
        before = sys.getswitchinterval()
        seen = []
        w = QWidget()

        def work():                                      # Python pur, 2 s, avec un fil de fond « responsive » dedans
            seen.append(sys.getswitchinterval())
            with progress.responsive():
                seen.append(sys.getswitchinterval())
            seen.append(sys.getswitchinterval())
            t, n = time.perf_counter(), 0
            while time.perf_counter() - t < 2.0:
                n += 1
            return n
        lag, n = lag_during(progress.run, w, 'calcul', work)
        self.assertGreater(n, 0)
        self.assertEqual(seen, [progress.SWITCH_S] * 3, BEFORE)
        self.assertLess(lag, 1.5)                        # le minuteur de 50 ms de l'interface tourne (seuil large)
        self.assertEqual(sys.getswitchinterval(), before)
        with self.assertRaises(ZeroDivisionError):                # une erreur : rendu quand même
            progress.run(w, 'c', lambda: 1 / 0)
        self.assertEqual(sys.getswitchinterval(), before)
        with progress.responsive():
            got = sys.getswitchinterval()
            with progress.responsive():
                pass
            self.assertEqual(sys.getswitchinterval(), got)
        self.assertEqual(got, progress.SWITCH_S)
        self.assertEqual(sys.getswitchinterval(), before)

class Window(unittest.TestCase):
    """Ouvrir, importer, glisser, dupliquer, garder un onglet fermé et le rouvrir, la récupération : dans la fenêtre."""

    @classmethod
    def setUpClass(cls):
        from vectordrive.ui import closed_store
        cls.store = pathlib.Path(closed_store.folder())
        cls.dir = pathlib.Path(tempfile.mkdtemp())
        cls.doc = drawing(600)
        for ext in ('.vdz', '.dxf', '.svg'):
            registry.save_document(cls.doc, cls.dir / f'g{ext}')
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()
        if not cls.w.docs:
            cls.w.new_document()
        cls.w.settings.remove('options/garder_onglets')

    @classmethod
    def tearDownClass(cls):
        for t in cls.w.docs:
            t.modified = False
        cls.w.modified = False
        cls.w.close()
        cls.w.deleteLater()
        app.processEvents()
        shutil.rmtree(cls.store, ignore_errors=True)

    def setUp(self):
        ask = mock.patch.object(QMessageBox, 'exec', side_effect=AssertionError('question posée'))
        ask.start()
        self.addCleanup(ask.stop)

    def tearDown(self):
        w = self.w
        while len(w.docs) > 1:
            w.close_tab(w.doc_index, answer='discard')
        w.close_tab(w.doc_index, answer='discard')

    def leaves(self, doc):
        return [it for it in doc.iter_leaves() if isinstance(it, Shape) or getattr(it, 'outline', None)]

    def check_cache(self, doc, minimum):
        from vectordrive.ui.canvas import to_qpath
        cache = self.w.canvas._cache
        shapes = [it for it in doc.iter_leaves() if isinstance(it, Shape)]
        ready = [it for it in shapes if id(it.path) in cache and cache[id(it.path)][0] is it.path]
        self.assertGreaterEqual(len(ready), minimum, BEFORE)      # le premier repeint les trouve tout faits
        for it in ready[:50]:
            self.assertEqual(cache[id(it.path)][1], to_qpath(it.path))     # les mêmes que ceux du repeint

    def test_open_vdz_dxf_svg_in_worker_same_drawing(self):
        w = self.w
        for ext in ('.vdz', '.dxf', '.svg'):
            p = str(self.dir / f'g{ext}')
            ref = registry.open_document(p)
            tol = w._chain_tol(p)
            from vectordrive.ui.mainwin.files import after_read
            after_read(ref, p, tol)
            with MainThreadBoxes() as boxes:
                self.assertTrue(w.open_path(p))
            self.assertLess(boxes.n, 20, f'{ext} : {BEFORE}')    # avant : un cadre par objet, ici
            got = w.canvas.doc
            self.assertEqual(no_ids(native.to_dict(got)['layers']), no_ids(native.to_dict(ref)['layers']), ext)
            self.check_cache(got, 600)
            w.close_tab(w.doc_index, answer='discard')

    def test_import_and_drop_in_worker(self):
        w = self.w
        p = str(self.dir / 'g.dxf')
        w.new_document()
        with MainThreadBoxes() as boxes, \
                mock.patch('vectordrive.ui.mainwin.files.QFileDialog.getOpenFileName', return_value=(p, '')):
            w.import_dialog()
        self.assertLess(boxes.n, 20, BEFORE)
        self.assertEqual(sum(1 for _ in w.canvas.doc.iter_leaves()),
                         sum(1 for _ in registry.open_document(p).iter_leaves()))
        self.check_cache(w.canvas.doc, 600)
        w.new_document()
        with MainThreadBoxes() as boxes:
            w._file_dropped(str(self.dir / 'g.svg'), 0.0, 0.0)
        self.assertLess(boxes.n, 20, BEFORE)
        self.assertGreaterEqual(sum(1 for _ in w.canvas.doc.iter_leaves()), 600)

    def test_duplicate_keeps_display_paths(self):
        w = self.w
        w.open_path(str(self.dir / 'g.vdz'))
        before = dict(w.canvas._cache)
        w.duplicate_tab()
        self.assertGreaterEqual(len(before), 600)
        self.check_cache(w.canvas.doc, 600)

    def test_kept_tab_written_and_read_in_worker(self):
        from vectordrive.ui import closed_store
        w = self.w
        shutil.rmtree(self.store, ignore_errors=True)
        w.open_path(str(self.dir / 'g.vdz'))
        w.modified = True
        ref = native.to_dict(w.canvas.doc)
        threads = []
        real_keep, real_load = closed_store.keep, closed_store.load

        def keep(*a, **k):
            threads.append(('keep', threading.current_thread() is threading.main_thread()))
            return real_keep(*a, **k)

        def load(*a, **k):
            threads.append(('load', threading.current_thread() is threading.main_thread()))
            return real_load(*a, **k)
        n = len(w.docs)
        with mock.patch.object(closed_store, 'keep', keep), mock.patch.object(closed_store, 'load', load):
            self.assertTrue(w.close_tab(w.doc_index))            # gardé sans question
            self.assertTrue(w.reopen_tab())
        self.assertEqual(threads, [('keep', False), ('load', False)], BEFORE)
        self.assertEqual(len(w.docs), n)
        self.assertTrue(w.modified)
        self.assertEqual(native.to_dict(w.canvas.doc)['layers'], ref['layers'])
        self.check_cache(w.canvas.doc, 600)
        # écriture impossible (erreur levée dans le fil de calcul) : la question revient, comme avant
        w.new_document()
        w.switch_tab(0)
        w.modified = True
        with mock.patch.object(closed_store, 'keep', side_effect=OSError('disque plein')), \
                mock.patch.object(w, '_ask_save', return_value='cancel') as ask:
            self.assertFalse(w.close_tab(0))
        self.assertEqual(ask.call_count, 1)                 # l'erreur du fil de calcul : la question, comme avant

    def test_kept_write_cancelled_leaves_nothing(self):
        """Annuler pendant l'écriture de l'onglet gardé : la question revient, et l'écriture qui finit après ne laisse
        rien dans « Rouvrir un onglet fermé » (« Ne pas enregistrer » comme Annuler) ; le fil n'écrit qu'une copie du
        dessin, que l'interface peut changer pendant ce temps."""
        from vectordrive.ui import closed_store, progress
        w = self.w
        real_keep = closed_store.keep
        for answer in ('cancel', 'discard'):
            shutil.rmtree(self.store, ignore_errors=True)
            w.open_path(str(self.dir / 'g.vdz'))
            w.modified = True
            tab = w.docs[w.doc_index]
            written, done = [], threading.Event()

            def slow_keep(t, *a, **k):                       # un grand dessin : l'écriture dure
                written.append(t.doc is tab.doc)
                time.sleep(0.6)
                try:
                    return real_keep(t, *a, **k)
                finally:
                    done.set()
            with mock.patch.object(progress, 'AUTO_CANCEL_AFTER_MS', 100), \
                    mock.patch.object(closed_store, 'keep', slow_keep), \
                    mock.patch.object(w, '_ask_save', return_value=answer) as ask:
                self.assertEqual(w.close_tab(w.doc_index), answer == 'discard')
                self.assertTrue(done.wait(10))
                for t in threading.enumerate():              # l'effacement suit l'écriture, dans le même fil
                    if t.name.startswith('vd-calcul-'):
                        t.join(10)
            self.assertEqual(ask.call_count, 1, answer)
            self.assertEqual(written, [False], answer)
            self.assertNotIn(tab.uid, [e.uid for e in closed_store.entries()], f'{answer} ; {BEFORE}')
            self.assertEqual(list(self.store.glob(f'{tab.uid}.*')), [], answer)
            if answer == 'cancel':
                w.close_tab(w.doc_index, answer='discard')

    def test_open_again_after_reading_reuses_the_tab(self):
        """Pendant la lecture, la fenêtre vit : le même fichier ouvert entre-temps (fichier reçu…) n'est pas ouvert
        une seconde fois à côté ; sa place est revue après la lecture."""
        from vectordrive.ui import progress
        w = self.w
        p = str(self.dir / 'g.vdz')
        real_run, once = progress.run, []

        def run(parent, title, fn, *a, **k):
            got = real_run(parent, title, fn, *a, **k)
            if not once:                                     # reçu pendant la lecture : ouvert dans un onglet
                once.append(1)
                w._open_in_tab(registry.open_document(p), p)
            return got
        with mock.patch.object(progress, 'run', run):
            self.assertTrue(w.open_path(p))
        same = [t for t in w.docs if t.path and os.path.normcase(os.path.abspath(t.path)) == os.path.normcase(p)]
        self.assertEqual(len(same), 1, BEFORE)

    def test_autosave_thread_is_responsive(self):
        from vectordrive.ui import progress
        w = self.w
        w.open_path(str(self.dir / 'g.vdz'))
        w.modified = True
        seen = []
        real = native.write_atomic

        def spy(*a, **k):
            seen.append(sys.getswitchinterval())
            return real(*a, **k)
        keep_dir, w.session_dir = w.session_dir, None
        had_pid = hasattr(w, '_pid')
        try:
            w._pid = os.getpid() + 100000
            with mock.patch.object(native, 'write_atomic', spy):
                w._autosave(wait=True)
        finally:
            w.session_dir = keep_dir
            if not had_pid:
                del w._pid
            for ext in ('vdz', 'json'):
                (w._recovery_dir() / f'{os.getpid() + 100000}.{ext}').unlink(missing_ok=True)
        self.assertEqual(seen, [progress.SWITCH_S], BEFORE)
        self.assertNotEqual(sys.getswitchinterval(), progress.SWITCH_S)


class BigOpen(unittest.TestCase):
    """Un grand dessin (40 000 objets) : pendant son ouverture, la fenêtre reste vivante (minuteur de 50 ms, seuil
    large : d'autres essais tournent) — avant, 2 s figées ou plus."""

    def test_big_vdz_open_keeps_ui_alive(self):
        d = pathlib.Path(tempfile.mkdtemp())
        doc = drawing(40000, layers=8, groups=False)
        registry.save_document(doc, d / 'grand.vdz')
        n = sum(1 for _ in doc.iter_leaves())
        del doc
        from vectordrive.ui.main_window import MainWindow
        w = MainWindow()
        try:
            if not w.docs:
                w.new_document()
            t = time.perf_counter()
            with MainThreadBoxes() as boxes:
                lag, ok = lag_during(w.open_path, str(d / 'grand.vdz'))
            total = time.perf_counter() - t
            self.assertTrue(ok)
            self.assertEqual(sum(1 for _ in w.canvas.doc.iter_leaves()), n)
            self.assertLess(boxes.n, 20, BEFORE)         # avant : un cadre par objet, dans ce fil (sans horloge)
            self.assertLess(lag, 0.6 * total, f"{lag:.2f} s sur {total:.2f} ; {BEFORE}")
        finally:
            for t in w.docs:
                t.modified = False
            w.modified = False
            w.close()
            w.deleteLater()
            app.processEvents()


if __name__ == '__main__':
    unittest.main()
