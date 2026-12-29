"""Suite des essais répartie sur les cœurs du poste : les fichiers ``tests/test_*.py`` sont partagés en
petits morceaux, les mêmes sur tous les postes, et chaque processus libre prend le morceau suivant : aucun
cœur n'attend le morceau le plus long. Un processus neuf par morceau : une chute n'emporte qu'un morceau,
et son journal dit le fichier en cours et la pile de chaque fil. Résumé, puis erreurs à la fin ; code de
sortie 1 au moindre échec. Les fichiers temporaires vont dans un dossier à part, supprimé à la fin.

    python outils/tests_paralleles.py [--processus N]   (sinon la variable VD_ESSAIS_PROCESSUS, sinon un
                                                         processus par cœur, 4 au moins)
    python outils/tests_paralleles.py --morceau K N     (le morceau K de 1 à N seul, pour rejouer un échec)
"""
from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PIECES = 48                      # morceaux de la suite, quel que soit le nombre de processus
LIMIT = 40 * 60                  # secondes : un morceau plus long est bloqué (quelques minutes d'ordinaire)
EXIT = 120                       # secondes : une fois les essais finis, le processus doit sortir


def _order(name: str) -> tuple:
    """Les rounds en dernier, dans l'ordre de leurs numéros (99 avant 100) : l'essai d'un nouveau round va à la fin,
    sans déplacer les autres — chacun garde ses voisins de processus."""
    return (name.startswith('tests.test_round'),
            [(1, int(x)) if x.isdigit() else (0, x) for x in re.split(r'(\d+)', name) if x])


def modules() -> list[str]:
    return sorted((f'tests.{p.stem}' for p in (ROOT / 'tests').glob('test_*.py')), key=_order)


def cores() -> int:
    """Cœurs du poste : la moitié des fils (deux fils par cœur), 4 au moins."""
    return max(4, (os.cpu_count() or 4) // 2)


def processes(args, environ=os.environ) -> int:
    """Nombre de processus en même temps : l'option, sinon la variable d'environnement, sinon `cores`."""
    if args[:1] == ['--processus']:
        return max(1, int(args[1]))
    text = environ.get('VD_ESSAIS_PROCESSUS', '').strip()
    return max(1, int(text)) if text.isdigit() else cores()


# --- dans le processus d'un morceau --------------------------------------------------------------------------------
class _Result(unittest.TextTestResult):
    """Note le temps pris par chaque fichier d'essais, préparation de ses classes comprise."""
    spent: dict = {}
    _mod, _since = None, 0.0

    def switch(self, name):
        now = time.monotonic()
        if self._mod:
            self.spent[self._mod] = self.spent.get(self._mod, 0.0) + now - self._since
        self._mod, self._since = name, now
        if name:
            self.stream.write(f'\nfichier {name}\n')
            self.stream.flush()


class _File(unittest.TestSuite):
    """Les essais d'un fichier : son nom est écrit au journal avant sa préparation. Un processus tombé l'est dans le
    dernier fichier écrit, ou, sans aucun point après ce nom, en fermant les fenêtres du fichier d'avant."""
    name = ''

    def run(self, result, debug=False):
        result.switch(self.name)
        return super().run(result, debug)


def run_piece(k: int, n: int) -> int:
    """Les modules k, k + n, k + 2n… (k de 1 à n) dans ce processus."""
    import faulthandler
    for out in (sys.stdout, sys.stderr):                     # journal relu en UTF-8, quelle que soit la console
        if hasattr(out, 'reconfigure'):
            out.reconfigure(encoding='utf-8', errors='backslashreplace')
    faulthandler.enable()
    faulthandler.dump_traceback_later(LIMIT, exit=True)      # bloqué : la pile de chaque fil, puis la sortie
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    _Result.spent = {}
    suite = unittest.TestSuite()
    for name in modules()[k - 1::n]:
        one = _File([unittest.defaultTestLoader.loadTestsFromName(name)])
        one.name = name
        suite.addTest(one)
    res = unittest.TextTestRunner(stream=sys.stderr, verbosity=1, resultclass=_Result).run(suite)
    res.switch(None)
    for name, s in res.spent.items():
        print(f'durée {s:.1f} {name}', file=sys.stderr)
    sys.stderr.flush()
    faulthandler.dump_traceback_later(EXIT, exit=True)       # un fil ou une fermeture qui retient la sortie : dit
    return 0 if res.wasSuccessful() else 1


# --- dans le lanceur -----------------------------------------------------------------------------------------------
class _Job:
    """Windows : le processus d'un morceau et tout ce qu'il lance, arrêtés ensemble à `close` — ou quand le lanceur
    lui-même est arrêté. Ailleurs : le processus seul."""

    def __init__(self, p):
        self.p, self.handle = p, None
        if os.name != 'nt' or not hasattr(p, '_handle'):
            return
        import ctypes
        from ctypes import wintypes as w

        class Limits(ctypes.Structure):                      # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
            _fields_ = [('times', ctypes.c_int64 * 2), ('LimitFlags', w.DWORD), ('sets', ctypes.c_size_t * 2),
                        ('active', w.DWORD), ('affinity', ctypes.c_size_t), ('classes', w.DWORD * 2),
                        ('io', ctypes.c_uint64 * 6), ('memory', ctypes.c_size_t * 4)]
        self.k = k = ctypes.WinDLL('kernel32', use_last_error=True)
        k.CreateJobObjectW.restype = w.HANDLE
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
        k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
        k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
        k.CloseHandle.argtypes = [w.HANDLE]
        info = Limits()
        info.LimitFlags = 0x2000 | 0x0800                    # arrêtés avec le job ; un essai peut en détacher un
        self.handle = k.CreateJobObjectW(None, None)
        if self.handle and not (k.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info))
                                and k.AssignProcessToJobObject(self.handle, int(p._handle))):
            k.CloseHandle(self.handle)
            self.handle = None

    def close(self) -> None:
        if self.handle:
            self.k.CloseHandle(self.handle)
            self.handle = None
        elif self.p.poll() is None:
            self.p.kill()


def _play(k: int, n: int, env: dict, scratch: pathlib.Path, out_dir: pathlib.Path, jobs: set):
    """Le morceau k dans un processus à lui ; (code, journal). Code None : il ne finissait pas, arrêté."""
    tmp = scratch / str(k)
    tmp.mkdir()
    env = dict(env, TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp))
    path = out_dir / f'morceau{k}.txt'
    with open(path, 'w', encoding='utf-8', errors='replace') as log:
        # environnement séparé (venv) : son python.exe est un lanceur dont les enfants sortent du job ; le vrai
        # interpréteur, qui retrouve l'environnement par cette variable
        exe = getattr(sys, '_base_executable', None) or sys.executable
        if os.name == 'nt' and os.path.normcase(exe) != os.path.normcase(sys.executable):
            env['__PYVENV_LAUNCHER__'] = sys.executable
        else:
            exe = sys.executable
        p = subprocess.Popen([exe, str(pathlib.Path(__file__).resolve()), '--morceau', str(k), str(n)],
                             cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
        job = _Job(p)
        jobs.add(job)
        try:
            code = p.wait(LIMIT + 2 * EXIT)
        except subprocess.TimeoutExpired:
            code = None
        job.close()                                          # et ce que le morceau aurait laissé tourner
        jobs.discard(job)
    shutil.rmtree(tmp, ignore_errors=True)
    return code, path.read_text(encoding='utf-8', errors='replace')


def _report(k: int, n: int, code, text: str) -> tuple[str, str]:
    """Du journal d'un morceau : la ligne de résumé, et ce qu'il faut lire s'il n'est pas vert ('' s'il l'est)."""
    summary = [ln for ln in text.splitlines() if re.match(r'Ran \d+ test|OK\b|FAILED \(', ln)][-2:]
    if code == 0 and len(summary) == 2 and summary[1].startswith('OK'):
        return ' ; '.join(summary), ''
    how = 'ne finit pas, arrêté' if code is None else f'code {code}'
    blocks = text.split('=' * 70)[1:4]                       # les premières erreurs
    if not summary or summary[-1].startswith('OK'):          # tombé, ou pas sorti : la fin du journal
        blocks = [text[-3000:]]
    return ' ; '.join([*summary, how]), (''.join('=' * 70 + b.rstrip()[:3000] + '\n' for b in blocks)
                                         + f'à rejouer seul : python outils/tests_paralleles.py --morceau {k} {n}')


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ['--morceau']:
        return run_piece(int(args[1]), int(args[2]))
    if hasattr(sys.stdout, 'reconfigure'):            # console cp1252 : un échec cité ne plante plus
        sys.stdout.reconfigure(errors='replace')
    from concurrent.futures import ThreadPoolExecutor, as_completed
    names, at_once, t0 = modules(), processes(args), time.time()
    n = min(PIECES, len(names))
    if not n:
        print(f"ÉCHEC : aucun fichier d'essais dans {ROOT / 'tests'}")
        return 1
    scratch = pathlib.Path(tempfile.mkdtemp(prefix='vd_essais_'))     # Temp des essais, supprimé à la fin
    out_dir = pathlib.Path(tempfile.mkdtemp(prefix='vd_journaux_'))
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', PYTHONDONTWRITEBYTECODE='1')
    red, ran, skipped, spent, jobs = {}, 0, 0, {}, set()
    pool = ThreadPoolExecutor(at_once)
    try:
        todo = {pool.submit(_play, k, n, env, scratch, out_dir, jobs): k for k in range(1, n + 1)}
        for job in as_completed(todo):
            k, (code, text) = todo[job], job.result()
            line, trouble = _report(k, n, code, text)
            print(f'morceau {k}/{n} : {line}', flush=True)
            if trouble:
                red[k] = trouble
            ran += sum(map(int, re.findall(r'(?m)^Ran (\d+) test', text)[-1:]))
            skipped += sum(map(int, re.findall(r'(?m)^(?:OK|FAILED) \(.*skipped=(\d+)', text)[-1:]))
            for s, name in re.findall(r'(?m)^durée ([\d.]+) (tests\.\w+)\s*$', text):
                spent[name] = float(s)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
        for job in list(jobs):                               # interrompu : aucun morceau ne continue seul
            job.close()
        pool.shutdown()
        shutil.rmtree(scratch, ignore_errors=True)
    print('les plus longs : ' + ', '.join(f'{name[6:]} {s:.0f} s' for name, s in
                                          sorted(spent.items(), key=lambda kv: -kv[1])[:8]))
    for k in sorted(red)[:6]:                                # à la fin : seules les dernières lignes sont montrées
        print(f'--- morceau {k}/{n}\n{red[k]}')
    problem = f'morceaux {", ".join(map(str, sorted(red)))}' if red else ''
    if modules() != names:                                   # chaque morceau relit la liste à son départ
        problem += (' ; ' if problem else '') + "des fichiers d'essais ont été ajoutés ou retirés pendant la suite"
    elif not ran:
        problem = problem or 'aucun essai joué'
    if problem:
        print(f'journaux : {out_dir}')                       # en cas d'échec, les journaux restent
    else:
        shutil.rmtree(out_dir, ignore_errors=True)
    print(f'{ran} essais ({skipped} sautés), {n} morceaux sur {at_once} processus en {time.time() - t0:.0f} s : '
          + (f'ÉCHEC ({problem})' if problem else 'OK'))
    return 1 if problem else 0


if __name__ == '__main__':
    sys.exit(main())
