"""Chasse aux gels : lance des commandes ordinaires de VectorDrive sur des données fabriquées, grandes et réalistes,
fenêtre hors écran, avec la sonde des gels (`vectordrive/ui/freeze_probe.py`) réglée fin, et classe les pires gels
du fil de l'interface : scénario, durée du plus long blocage, fonction de VectorDrive en cause (fichier, ligne).

    python outils/chasse_gels.py                          # tous les scénarios, échelle 1
    python outils/chasse_gels.py --liste                  # les scénarios
    python outils/chasse_gels.py --scenarios combiner,decaler --echelle 0.5
    python outils/chasse_gels.py --step piece.step --sortie dossier   # + ouverture 3D ; JSON et texte écrits là

Le but (demande du 15/12) : aucune commande ordinaire ne bloque la fenêtre plus de 1 s. Un blocage est le temps
entre deux battements d'un minuteur du fil de l'interface (`--battement` ms) ; au-delà de `--seuil` s, la sonde
relève la pile du fil de l'interface toutes les `--pile` s. Les calculs déjà dans un fil de travail (`ui/progress.run`)
laissent battre le minuteur : ils ne comptent pas. Tout est isolé comme pour les essais (`import tests` : réglages,
données, dossiers temporaires), rien n'est écrit dans le profil ; le journal des gels de la chasse reste en mémoire.
Mesure faite pendant que d'autres programmes tournent : `--fois 3` refait chaque scénario et garde la médiane."""
from __future__ import annotations

import argparse
import json
import math
import os
import pathlib
import statistics
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
__import__('tests')                                      # dossiers du poste redirigés (réglages, données, Temp)


# --- données fabriquées ---------------------------------------------------------------------------------------------
def big_document(n: int, seed: int = 7):
    """Un dessin de `n` objets : rectangles arrondis, cercles, étoiles et polygones en grille, sur 3 calques et 3
    outils — taille d'une grande plaque de gravure."""
    import random
    from vectordrive.core import geom
    from vectordrive.core.document import Document, Layer, Shape
    rnd = random.Random(seed)
    doc = Document()
    while len(doc.layers) < 3:
        doc.layers.append(Layer(name=f'Calque {len(doc.layers) + 1}'))
    side = max(1, int(math.ceil(math.sqrt(n))))
    for k in range(n):
        x, y = (k % side) * 6.0, (k // side) * 6.0
        kind = k % 4
        if kind == 0:
            c = geom.rect(x, y, 4.0, 3.0, 0.5)
        elif kind == 1:
            c = geom.circle((x + 2, y + 2), 1.5 + rnd.random() * 0.4)
        elif kind == 2:
            c = geom.star((x + 2, y + 2), 2.0, 0.9, 5)
        else:
            c = geom.polygon((x + 2, y + 2), 2.0, 6)
        doc.add(Shape(path=geom.Path([c]), tool=1 + k % 3), doc.layers[k % 3])
    return doc


def overlapping_circles(n: int):
    """`n` cercles qui se chevauchent en chaîne (pour Combiner, Décaler avec réunion)."""
    from vectordrive.core import geom
    from vectordrive.core.document import Shape
    side = max(1, int(math.ceil(math.sqrt(n))))
    return [Shape(path=geom.Path([geom.circle(((k % side) * 2.2, (k // side) * 2.2), 1.5)]), tool=1)
            for k in range(n)]


# --- la fenêtre -----------------------------------------------------------------------------------------------------
class Hunt:
    """La fenêtre hors écran, la sonde, les scénarios et leurs mesures."""

    def __init__(self, args):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        from vectordrive.ui import freeze_probe as FP
        from vectordrive.ui import progress
        self.FP = FP
        self.args = args
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix='chasse_gels_'))
        progress.AUTO_CANCEL_AFTER_MS = None
        from vectordrive.ui.main_window import MainWindow
        self.w = MainWindow()
        self.w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.w.resize(1600, 1000)
        self.w.show()
        self.idle(300)
        FP.stop()                                        # celle de la fenêtre (réglage) : remplacée par la nôtre
        self.probe = FP.start(threshold=args.seuil, sample_s=args.pile, beat_ms=args.battement, poll_s=0.02,
                              write=False, max_samples=400)
        self.results = []                                # [{scenario, fois: [...], blocage, total, gels}]

    def idle(self, ms: int) -> None:
        """Laisse vivre la boucle d'événements `ms` millisecondes (repeints, minuteurs différés)."""
        from PySide6.QtCore import QEventLoop
        end = time.monotonic() + ms / 1000.0
        while time.monotonic() < end:
            self.app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
            time.sleep(0.005)

    def measure(self, name: str, fn) -> dict:
        """Un passage d'un scénario : durée de la commande (son appel, sans les suites différées), gels vus par la
        sonde pendant l'appel et ses suites (le plus long d'abord)."""
        FP = self.FP
        self.probe.settle(3.0)
        before = len(self.probe.freezes)
        FP.note_command(name)
        t0 = time.perf_counter()
        err = ''
        try:
            fn()
        except Exception as ex:                          # noqa: BLE001 — un scénario cassé n'arrête pas la chasse
            import traceback
            err = f'{type(ex).__name__} : {ex}'
            traceback.print_exc()
        total = time.perf_counter() - t0
        self.idle(self.args.apres)                       # repeints et minuteurs différés de la commande : comptés
        FP.command_done()
        self.probe.settle(5.0)
        gels = sorted(list(self.probe.freezes)[before:], key=lambda r: -r['duree'])
        return {'total': total, 'gels': gels, 'erreur': err,
                'blocage': gels[0]['duree'] if gels else 0.0}

    def run(self, name: str, prepare, fn) -> None:
        """`prepare()` (non mesuré) puis `fn()` mesuré, `--fois` fois ; la médiane du plus long blocage."""
        runs = []
        for _ in range(max(1, self.args.fois)):
            try:
                prepare()
            except Exception as ex:                      # noqa: BLE001
                runs.append({'total': 0.0, 'gels': [], 'erreur': f'préparation : {type(ex).__name__} : {ex}',
                             'blocage': 0.0})
                break
            runs.append(self.measure(name, fn))
        med = statistics.median(r['blocage'] for r in runs)
        best = min(runs, key=lambda r: abs(r['blocage'] - med))
        res = {'scenario': name, 'blocage': med, 'total': statistics.median(r['total'] for r in runs),
               'passages': [round(r['blocage'], 2) for r in runs], 'erreur': next((r['erreur'] for r in runs
                                                                                    if r['erreur']), ''),
               'gels': best['gels']}
        self.results.append(res)
        top = best['gels'][0] if best['gels'] else None
        where = _where(top)
        print(f'  {name:24s} blocage {med:6.2f} s   total {res["total"]:6.2f} s   {where}'
              + (f'   [{res["erreur"]}]' if res['erreur'] else ''), flush=True)

    # --- aides ------------------------------------------------------------------------------------------------------
    def load(self, doc) -> None:
        """Le dessin dans un onglet neuf, sans sélection, les autres onglets fermés (non mesuré)."""
        w = self.w
        self.close_tabs()
        w._open_in_tab(doc, None)
        w.canvas.select([])
        self.idle(100)

    def close_tabs(self) -> None:
        """Tous les onglets fermés sans question (le dernier laisse un dessin vide) : la mémoire ne s'accumule pas."""
        w = self.w
        for i in range(len(w.docs) - 1, -1, -1):
            w.close_tab(i, answer='discard')

    def quit(self) -> None:
        """La fenêtre fermée sans question ni session gardée."""
        self.probe.stop()
        self.close_tabs()
        self.w.session_dir = None
        self.w._update_settled = True                    # (`_confirm_discard` : rien n'est redemandé)
        self.w.close()
        self.idle(100)


def _where(rec) -> str:
    if not rec:
        return ''
    w = rec.get('en_cause')
    e = rec.get('goulot') or rec.get('entree')
    s = f'{w[0]}:{w[1]} {w[2]}()' if w else '(pile non relevée)'
    if rec.get('fil_en_cause'):
        s += f' [fil {rec["fil_en_cause"]}]'
    if e and e != w:
        s += f'  ← {e[0]}:{e[1]} {e[2]}()'
    return s


# --- scénarios ------------------------------------------------------------------------------------------------------
def scenarios(h: Hunt) -> list:
    """[(nom, préparation, commande mesurée)] ; échelle `--echelle` sur les tailles."""
    a = h.args
    n = max(10, int(a.objets * a.echelle))
    small = max(10, int(2000 * a.echelle))
    w = h.w
    from vectordrive.io import registry
    state = {}

    def fresh():
        h.load(big_document(n))

    def fresh_selected():
        fresh()
        w.canvas.select_all()

    def write_vdz():
        p = h.tmp / 'grand.vdz'
        if not p.exists():
            registry.save_document(big_document(n), str(p))
        state['vdz'] = p

    def circles(k):
        def prep():
            from vectordrive.core.document import Document
            d = Document()
            for s in overlapping_circles(k):
                d.add(s)
            h.load(d)
            w.canvas.select_all()
        return prep

    def offset():
        w.offset_selection({'distance': 0.3, 'join': 'round', 'count': 1, 'keep': True, 'last_only': False,
                            'union': True})

    def hatch():
        w._hatch_dialog = lambda spec: spec              # la fenêtre des hachures : ses valeurs telles quelles
        try:
            w.new_hatch()
        finally:
            del w._hatch_dialog

    def cam_prep():
        fresh()
        cp = w.cam_panel
        items = [it for L in w.canvas.doc.layers for it in L.items]
        step = max(1, len(items) // 10)
        for k in range(10):                              # 10 opérations de découpe, chacune sur un dixième
            w.canvas.select(items[k * step:(k + 1) * step])
            cp.new_operation('decoupe', exec_dialog=False)
        w.canvas.select([])
        h.idle(200)

    def cam_compute():
        w.cam_panel.compute()

    def save_as(ext):
        def run():
            p = h.tmp / f'sortie{ext}'
            if p.exists():
                p.unlink()
            assert w._write(str(p)), ext
        return run

    def open_vdz():
        assert w.open_path(str(state['vdz']))

    def nothing():
        pass

    def theme():
        from vectordrive.ui.options import value
        cur = value(w.settings, 'vue/theme')
        w.set_theme('clair' if cur != 'clair' else 'crepuscule')

    out = [
        ('ouvrir_vdz', write_vdz, open_vdz),
        ('premier_affichage', fresh, lambda: (w.canvas.fit(), w.canvas.repaint())),
        ('tout_selectionner', fresh, w.select_all),
        ('deplacer_fleche', fresh_selected, lambda: w.arrow_step_move(1, 0, value=1.0)),   # Ctrl+flèche, pas 1 mm
        ('annuler', lambda: (fresh_selected(), w.arrow_step_move(1, 0, value=1.0)), w.user_undo),
        ('combiner', circles(small), w.combine_items),
        ('decaler', circles(small), offset),
        ('hachures', circles(max(10, small // 4)), hatch),
        ('enregistrer_vdz', fresh, save_as('.vdz')),
        ('exporter_dxf', fresh, save_as('.dxf')),
        ('exporter_svg', fresh, save_as('.svg')),
        ('fao_calcul', cam_prep, cam_compute),
        ('options_f10', nothing, lambda: w.options_dialog(exec_dialog=False).deleteLater()),
        ('bascule_theme', nothing, theme),
    ]
    def closed(p):
        def prep():                                      # rouvert à chaque passage, pas seulement montré
            i = w.tab_of(str(p))
            if i >= 0:
                w.close_tab(i, answer='discard')
            h.idle(200)
        return prep

    def opened(p):
        def run():
            assert w.open_path(str(p)), p
        return run

    for k, p in enumerate(a.step or []):
        out.append((f'ouvrir_3d_{k + 1}', closed(p), opened(p)))
    return out


# --- classement -----------------------------------------------------------------------------------------------------
def ranking(results: list) -> list:
    """Les fonctions en cause, de la pire à la moins grave : [(fichier, ligne, fonction, blocage max, scénarios)]."""
    by: dict = {}
    for r in results:
        for g in r['gels']:
            w = g.get('en_cause') or ['(pile non relevée)', 0, r['scenario']]
            key = (w[0], w[2])
            cur = by.setdefault(key, {'fichier': w[0], 'ligne': w[1], 'fonction': w[2], 'max': 0.0,
                                      'scenarios': [], 'fil': bool(g.get('fil_en_cause'))})
            if g['duree'] > cur['max']:
                cur['max'], cur['ligne'] = g['duree'], w[1]
            if r['scenario'] not in cur['scenarios']:
                cur['scenarios'].append(r['scenario'])
    return sorted(by.values(), key=lambda d: -d['max'])


def _call(f) -> str:
    return f'`{f[0]}:{f[1]}` {f[2]}()' if f else ''


def report(results: list, args) -> str:
    """Le classement en Markdown : les scénarios du pire blocage au moindre (le plus long gel de chacun : fonction en
    cause — celle du fil de calcul, marquée « fil », quand l'interface attendait un calcul qui garde le GIL —, goulot,
    premier appel de VectorDrive), puis les fonctions en cause."""
    lines = [f'Chasse aux gels — seuil {args.seuil} s, battement {args.battement} ms, échelle {args.echelle}, '
             f'{args.objets} objets, {args.fois} passage(s) (médiane)', '',
             '| Scénario | Blocage max (s) | Total (s) | En cause | Goulot | Lancé par |', '|---|---:|---:|---|---|---|']
    for r in sorted(results, key=lambda r: -r['blocage']):
        g = r['gels'][0] if r['gels'] else None
        w = g.get('en_cause') if g else None
        cause = (_call(w) + (f" (fil {g['fil_en_cause']})" if g.get('fil_en_cause') else '')) if w else \
            ('—' if not g else '(pile non relevée)')
        gl = g.get('goulot') if g else None
        e = g.get('entree') if g else None
        lines.append(f"| {r['scenario']} | {r['blocage']:.2f} | {r['total']:.2f} | {cause} | "
                     f"{_call(gl) if gl and gl != w else ''} | {_call(e) if e and e not in (w, gl) else ''} |"
                     + (f" erreur : {r['erreur']}" if r['erreur'] else ''))
    lines += ['', '| Fonction en cause | Pire blocage (s) | Scénarios |', '|---|---:|---|']
    for d in ranking(results):
        lines.append(f"| `{d['fichier']}:{d['ligne']}` {d['fonction']}(){' (fil de calcul)' if d['fil'] else ''} | "
                     f"{d['max']:.2f} | {', '.join(d['scenarios'])} |")
    from vectordrive.ui import freeze_probe as FP
    for r in sorted(results, key=lambda r: -r['blocage']):
        if r['blocage'] < args.profil or not r['gels'] or not r['gels'][0].get('piles'):
            continue
        g = r['gels'][0]
        lines += ['', f"Profil du plus long gel de « {r['scenario']} » ({g['duree']:.2f} s, {len(g['piles'])} piles) : "
                  'part des piles où l’appel est présent', '']
        lines += [f'- {share * 100:3.0f} % {_call(f)}' for share, f in FP.profile(g['piles'])]
    return '\n'.join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--scenarios', default='', help='noms séparés par des virgules (d’office : tous)')
    ap.add_argument('--liste', action='store_true', help='les scénarios, sans rien lancer')
    ap.add_argument('--objets', type=int, default=20000, help='objets du grand dessin')
    ap.add_argument('--echelle', type=float, default=1.0, help='multiplie toutes les tailles')
    ap.add_argument('--seuil', type=float, default=0.25, help='un blocage plus long est relevé (s)')
    ap.add_argument('--pile', type=float, default=0.05, help='une pile relevée tous les… (s) pendant un gel')
    ap.add_argument('--battement', type=int, default=25, help='minuteur du fil de l’interface (ms)')
    ap.add_argument('--fois', type=int, default=1, help='passages par scénario (médiane)')
    ap.add_argument('--profil', type=float, default=1.0, help='profil des appels écrit pour les blocages d’au moins… '
                                                              '(s)')
    ap.add_argument('--apres', type=int, default=600, help='temps laissé après chaque commande à ses suites '
                                                             'différées (repeints, minuteurs), comptées (ms)')
    ap.add_argument('--step', action='append', help='fichier 3D à ouvrir (STEP, STL…) ; plusieurs possibles')
    ap.add_argument('--sortie', default='', help='dossier où écrire chasse_gels.json et chasse_gels.md')
    ap.add_argument('--relire', nargs='+', default=[], help='chasse_gels.json de chasses d’avant (des lots) : leur '
                                                              'classement commun, sans rien lancer')
    a = ap.parse_args(argv)
    if a.relire:
        results = [r for p in a.relire for r in json.loads(pathlib.Path(p).read_text(encoding='utf-8'))]
        a.fois = max((len(r.get('passages') or ()) for r in results), default=1)
        print(f'(relu de {len(a.relire)} chasse(s) : échelle, objets et seuil de la ligne suivante = ceux d’office)')
        print(report(results, a))
        return 0
    h = Hunt(a)
    try:
        return hunt(h, a)
    finally:
        h.quit()


def hunt(h: Hunt, a) -> int:
    todo = scenarios(h)
    if a.liste:
        print('\n'.join(name for name, _p, _f in todo))
        return 0
    want = [s.strip() for s in a.scenarios.split(',') if s.strip()]
    unknown = sorted(set(want) - {name for name, _p, _f in todo})
    if unknown:
        print('scénarios inconnus :', ', '.join(unknown))
        return 2
    print(f'Chasse aux gels : {len(want) or len(todo)} scénario(s)', flush=True)
    for name, prep, fn in todo:
        if not want or name in want:
            h.run(name, prep, fn)
    h.probe.stop()
    text = report(h.results, a)
    print()
    print(text)
    if a.sortie:
        out = pathlib.Path(a.sortie)
        out.mkdir(parents=True, exist_ok=True)
        (out / 'chasse_gels.md').write_text(text + '\n', encoding='utf-8')
        (out / 'chasse_gels.json').write_text(json.dumps(h.results, ensure_ascii=False, indent=1), encoding='utf-8')
    return 0


if __name__ == '__main__':
    sys.exit(main())
