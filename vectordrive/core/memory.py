"""Ramasse-miettes et gros dessins.

Un dessin d'atelier compte des centaines de milliers d'objets Python
(segments, points) qui vivent tant qu'il est ouvert : chaque collecte
complète du ramasse-miettes les parcourt tous (50 à 100 ms sur un gros
VND) et fige l'interface — ou la sauvegarde de fond, qui tient alors le
verrou de l'interpréteur. Après le chargement d'un gros dessin, on les
« gèle » (`gc.freeze`) : les collectes les ignorent, le comptage de
références les libère toujours. Au chargement suivant, on dégèle et on
collecte d'abord, pour libérer les éventuels cycles de l'ancien dessin.
Pendant un calcul de parcours (`computing`), les collectes complètes sont
espacées : elles parcouraient les millions d'objets neufs du calcul.

Avec une fenêtre (`only_here`), on ne ramasse que dans le fil de l'interface.
Python ramasse d'office dans le fil qui crée le deux-millième objet : la
sauvegarde de fond ou l'assistant détruisaient ainsi une fenêtre déjà fermée,
et Shiboken remettait sa destruction au fil de l'interface, une entrée par
widget que Python croit encore à lui — les champs d'une ligne de formulaire
faite d'une disposition (`QFormLayout.addRow('texte', disposition)`) en sont.
La fenêtre détruite emportait ses champs, puis chacun l'était une seconde
fois : l'application se fermait d'un coup (19/12 et 27/12). La collecte se fait
au retour à la boucle d'événements (`served`), pas au milieu d'un événement :
une fenêtre à qui Qt parle encore ne doit pas disparaître.
"""
from __future__ import annotations

import contextlib
import gc
import sys
import threading
import time

#: segments à partir desquels un dessin est gelé après son chargement
LARGE = 20_000


def settle(segments: int) -> bool:
    """À appeler après le chargement d'un dessin de `segments` segments.
    Rend True si les objets vivants ont été gelés."""
    large = segments >= LARGE
    if not large and not gc.get_freeze_count():
        return False                       # petit dessin, rien de gelé : rien à faire
    if not _here():                        # jamais dans un autre fil (`only_here`) : l'interface le fera
        _WATCH.ask(2, freeze=large, thaw=True)
        return large
    gc.unfreeze()
    gc.collect()
    if large:
        gc.freeze()
    if _WATCH is not None:
        _WATCH.mark()                      # après le gel : ce qu'une collecte complète parcourrait encore
    return large


def is_large(doc) -> bool:
    """Le dessin `doc` compte-t-il au moins `LARGE` segments ?"""
    n = 0
    for it in doc.iter_leaves():
        path = getattr(it, 'path', None) or getattr(it, 'outline', None)
        n += sum(len(c.segments) for c in path.contours) if path else 0
        if n >= LARGE:
            return True
    return False


def give_back() -> None:
    """Un gros dessin vient de se fermer : Python garde pour ses nombres et ses points la place qu'ils tenaient jusqu'à
    la prochaine collecte complète, qui ne vient pas au repos (110 Mo pour 1 500 textes). Une collecte tout de suite ;
    les dessins encore ouverts, gelés, n'y sont pas parcourus."""
    collect()


class _Watch:
    """Le veilleur de `only_here` : un fil qui compte, et ne ramasse jamais lui-même. Les seuils sont ceux de Python
    (`gc.get_threshold`), relevés ou non par `computing`."""
    PERIOD_S = 0.1
    #: et le dixième du premier seuil suffit une fois par seconde : Python, lui, voit passer chaque pointe d'objets
    #: temporaires, le veilleur seulement ce qui reste au moment où il regarde
    CALM_S = 1.0
    #: l'interface prévenue ramasse à son retour à la boucle d'événements (`served`) ; pas revenue au bout de ce temps
    #: (long calcul dans son fil, pas de boucle) : Python l'y fait passer, à sa prochaine instruction. Jamais d'abord :
    #: cette instruction est souvent celle d'un filtre d'événements, et la fenêtre fermée à qui Qt remet encore un
    #: événement était détruite sous ses pieds
    LATE_S = 1.0

    def __init__(self):
        self.home = threading.get_ident()
        self.on = gc.isenabled()                         # faux : le ramassage attend (`hold`)
        self.asked = False                               # remis à Python (`_run`), pas encore passé
        self.rung = None                                 # l'heure où l'interface a été prévenue, pas encore passée
        self.gen, self.freeze, self.thaw = -1, False, False                # demandé par un autre fil (`ask`)
        self.young = self.old = 0                        # objets neufs depuis la collecte complète, et restés d'elle
        self.last = time.monotonic()                     # dernière collecte
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True, name='vd-menage')
        gc.disable()

    def ask(self, gen: int, freeze: bool = False, thaw: bool = False) -> None:
        """Une collecte de la génération `gen` au moins, dès que l'interface passe ; puis un gel (`freeze`), après un
        dégel (`thaw`)."""
        with self.lock:
            self.gen = max(self.gen, gen)
            self.freeze, self.thaw = self.freeze or freeze, self.thaw or thaw

    def due(self) -> bool:
        if gc.isenabled():                               # remis en marche par d'autres (`gc.enable`) : ramassé ici
            self.on = True
            gc.disable()
        if self.gen >= 0:
            return True
        young, new = gc.get_threshold()[0], gc.get_count()[0]
        if not self.on or young <= 0:
            return False
        return new > young or new * 10 > young and time.monotonic() - self.last >= self.CALM_S

    def sweep(self) -> None:
        """Dans le fil de l'interface : ce que Python aurait ramassé tout seul (mêmes seuils ; une collecte complète
        seulement si les objets neufs dépassent le quart des anciens, comme lui), et ce qui a été demandé."""
        self.asked = False
        if self.stop.is_set() or threading.get_ident() != self.home or not self.due():
            return
        with self.lock:
            asked, freeze, thaw = self.gen, self.freeze, self.thaw
            self.gen, self.freeze, self.thaw = -1, False, False
        count, limit = gc.get_count(), gc.get_threshold()
        gen = 0
        if len(count) == len(limit) == 3:
            gen = 1 if limit[1] and count[1] > limit[1] else 0
            if limit[2] and count[2] > limit[2] and self.young * 4 >= self.old:
                gen = 2
        gen = max(gen, asked)
        if thaw:
            gc.unfreeze()
        self.young += max(0, count[0] - gc.collect(gen))
        self.last = time.monotonic()
        if freeze:
            gc.freeze()
        if gen == 2:
            self.mark()

    def passed(self) -> None:
        """Python fait passer l'interface, entre deux instructions quelconques."""
        self.asked = False
        if _filtering():
            self.rung = None                             # la boucle d'événements tourne : prévenue de nouveau
        else:
            self.sweep()

    def mark(self) -> None:
        """Une collecte complète vient de passer : ce qu'elle laisse, pour juger quand la suivante vaut la peine."""
        # comptés d'un trait, sans une instruction Python entre la liste et sa longueur : un autre fil qui passait là
        # trouvait ses objets tenus deux fois (`tuple(… for …)` en cours : SystemError)
        self.young, self.old = 0, next(map(len, map(gc.get_objects, (2,))))

    def run(self) -> None:
        try:
            self._run()
        except Exception:                                # noqa: BLE001 — veilleur perdu : Python ramasse de nouveau,
            self.give_up()                               # plutôt que plus personne

    def give_up(self) -> None:
        global _WATCH
        self.stop.set()
        if _WATCH is self:
            _WATCH = None
        if self.on:
            gc.enable()

    def _run(self) -> None:
        import ctypes
        done = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p)

        def call(_arg):
            self.passed()
            return 0
        self.call = done(call)                           # gardée : Python l'appelle plus tard
        add = ctypes.pythonapi.Py_AddPendingCall         # « à faire par le fil principal, à sa prochaine instruction »
        add.argtypes, add.restype = [done, ctypes.c_void_p], ctypes.c_int
        while not self.stop.wait(self.PERIOD_S):
            if self.asked or not self.due():
                continue
            wake, now, rung = WAKE, time.monotonic(), self.rung
            if wake is not None:
                if rung is None:
                    rung = self.rung = now
                    wake()
                if now - rung < self.LATE_S:
                    continue
            self.asked = True                            # avant l'appel : l'interface peut passer aussitôt
            if add(self.call, None) != 0:                # file de Python pleine : au tour suivant
                self.asked = False


def _filtering() -> bool:
    """L'instruction interrompue est-elle celle d'un filtre d'événements ? Qt remet alors un événement à une fenêtre,
    peut-être déjà fermée : ne rien détruire."""
    f = sys._getframe(1)
    while f is not None:
        if f.f_code.co_name in ('eventFilter', 'nativeEventFilter'):
            return True
        f = f.f_back
    return False


#: veilleur en place (`only_here`), None : Python ramasse d'office, dans n'importe quel fil
_WATCH: _Watch | None = None
#: appelée du fil du veilleur : fait passer une interface au repos par une instruction Python (`resources.collect_here`)
WAKE = None


def only_here() -> bool:
    """Désormais on ne ramasse que dans ce fil, celui de l'interface (voir l'en-tête). Une fois par processus, et
    seulement du fil principal (celui à qui Python remet les appels) ; rend vrai si le veilleur est en place."""
    global _WATCH
    if _WATCH is None and threading.current_thread() is threading.main_thread():
        with _BULK_LOCK:
            _WATCH = _Watch()
        _WATCH.thread.start()
    return _WATCH is not None


def served(nested: bool = False) -> None:
    """L'interface, revenue à sa boucle d'événements après `WAKE` : elle ramasse ici, hors de tout événement remis à
    une autre fenêtre. `nested` : boucle ouverte pendant un événement (message, menu, calcul suivi) ; la fenêtre fermée
    qui l'a reçu y serait détruite. On n'y ramasse que ce qui s'accumule (dix fois le seuil : un calcul suivi)."""
    w = _WATCH
    if w is not None:
        w.rung = None
        if nested and w.gen < 0 and gc.get_count()[0] <= 10 * gc.get_threshold()[0]:
            w.last = time.monotonic()                    # le repos se compte à partir d'ici
            return
        w.sweep()


def anywhere() -> bool:
    """Rend le ramassage à Python, dans n'importe quel fil (contraire de `only_here`) ; dit s'il y avait un veilleur."""
    w = _WATCH
    if w is None:
        return False
    w.stop.set()
    w.thread.join(5)                                     # il ne coupera plus ce qu'on remet en marche
    w.give_up()
    return True


def _here() -> bool:
    return _WATCH is None or threading.get_ident() == _WATCH.home


def collecting() -> bool:
    """Le ramasse-miettes passe-t-il de lui-même en ce moment (`gc.isenabled`, veilleur compris) ?"""
    return gc.isenabled() or _WATCH is not None and _WATCH.on


def hold() -> bool:
    """Arrête le ramassage d'office ; rend s'il était en marche (à rendre à `resume`)."""
    was = collecting()
    gc.disable()
    if _WATCH is not None:
        _WATCH.on = False
    return was


def resume(was: bool = True) -> None:
    """Le remet en marche si `was`."""
    if was and _WATCH is not None:
        _WATCH.on = True
    elif was:
        gc.enable()


def collect(gen: int = 2) -> None:
    """`gc.collect(gen)`, remise au fil de l'interface quand on est dans un autre."""
    if not _here():
        _WATCH.ask(gen)
        return
    gc.collect(gen)
    if gen == 2 and _WATCH is not None:
        _WATCH.mark()


#: créations en masse en cours (`bulk`, imbriquées ou dans plusieurs fils) ; ramasse-miettes actif avant la première
#: et rien que des objets sans cycle (`bulk(plain=True)`)
_BULK = [0, False, False]
_BULK_LOCK = threading.Lock()


#: objets neufs d'une création en masse à partir desquels ils sont gelés eux aussi (`_keep`)
GROWN = 100_000
#: objets gelés ainsi au bout desquels tout est dégelé et collecté une fois (cycles gelés par mégarde)
CLEAN_EVERY = 20_000_000
_KEPT = [0]


def _keep(count: int, plain: bool = False) -> None:
    """Les `count` objets qu'on vient de créer en masse (tracés d'un gros dessin déplacé, pas de Défaire) vivent
    longtemps : comme au chargement (`settle`), gelés après une collecte des jeunes. Sinon la collecte complète suivante
    parcourait tout l'historique : 0,9 à 1,2 s sans réponse, au hasard, une fois sur cinq Ctrl+Z environ (23/12).
    `plain` : aucun cycle parmi eux, et les jeunes d'avant déjà collectés (`bulk`) : gelés tels quels."""
    _KEPT[0] += count
    clean = _KEPT[0] >= CLEAN_EVERY
    if not _here():                                      # une lecture en fond : gelés quand l'interface passera
        _KEPT[0] = 0 if clean else _KEPT[0]
        _WATCH.ask(2 if clean else 1, freeze=True, thaw=clean)
        return
    if clean:
        _KEPT[0] = 0
        gc.unfreeze()
        gc.collect()
    elif not plain:
        gc.collect(1)
    gc.freeze()


@contextlib.contextmanager
def bulk(grown: int | None = None, plain: bool = False):
    """Beaucoup d'objets créés d'un coup (Déplacer 20 000 formes : 230 000 segments neufs, des hachures : des dizaines
    de milliers de traits) : le ramasse-miettes attend la fin. Sinon, pendant la création, il parcourt plusieurs fois
    tous les objets vivants non gelés — trois collectes complètes, 0,4 à 0,65 s du fil de l'interface pour Déplacer
    20 000 formes ; après, une seule collecte des jeunes objets. Rien d'autre ne change : le comptage de références
    libère toujours ce qui ne sert plus. Imbriquable ; sûr entre fils (le dernier sorti rétablit l'état d'avant). Au
    moins `grown` objets neufs à la sortie (`GROWN` d'office) : gelés (`_keep`). `plain` : l'appelant ne crée que des
    objets sans cycle (tracés, segments, points) — les jeunes objets sont collectés avant, quand il y en a peu, et les
    neufs ne sont pas parcourus après (Déplacer 20 000 formes : 0,15 à 0,2 s de moins)."""
    with _BULK_LOCK:
        if _BULK[0] == 0:
            _BULK[1] = hold()
            _BULK[2] = plain and _here()
            if _BULK[2] and _BULK[1]:
                gc.collect(1)
        else:
            _BULK[2] = _BULK[2] and plain
        _BULK[0] += 1
    try:
        yield
    finally:
        with _BULK_LOCK:
            _BULK[0] -= 1
            if _BULK[0] == 0 and _BULK[1]:
                new = gc.get_count()[0]
                if new >= (GROWN if grown is None else grown):
                    _keep(new, _BULK[2])
                resume()


#: seuil de la vieille génération pendant un calcul de parcours (`computing`) : passages de la génération du milieu
#: entre deux collectes complètes (10 d'office ; 2 000 objets neufs par jeune collecte, 10 jeunes par passage) — au
#: plus une collecte complète tous les ~20 millions d'objets suivis créés, borne si un très long calcul laissait des
#: cycles
HELD = 1000
#: objets neufs restés d'un calcul de parcours à partir desquels ils sont gelés à sa sortie (`_keep`), comme ceux d'un
#: gros dessin ouvert : la collecte complète qui suivait les parcourait tous, sans rien libérer (30/12 : 6 millions de
#: mouvements, 1,1 à 1,8 s sans réponse)
MANY = 1_000_000
#: calculs de parcours en cours (`computing`, imbriqués ou dans plusieurs fils) ; (seuils d'avant, seuils posés)
_HELD = [0, None]
_HELD_LOCK = threading.Lock()


@contextlib.contextmanager
def computing():
    """Calcul de parcours (`strategies.compute`, `compute_linked`, `compute_all`) : les collectes complètes du
    ramasse-miettes sont espacées le temps du calcul. Un calcul crée des millions d'objets qui vivent jusqu'à sa fin
    (mouvements, listes du graphe des passes de la Finition) ; une collecte complète les parcourt tous, et il en
    revenait une à chaque quart d'objets de plus — 40 gravures liées : 19 collectes complètes, 4,2 s, rien de libéré,
    le verrou de l'interpréteur tenu (les fils de calcul et l'interface attendent). Les jeunes générations sont
    collectées comme avant (cycles de courte vie) ; une collecte complète reste possible tous les `HELD` passages de
    la génération du milieu. Imbriquable, utilisable en décorateur, sûr entre fils : le premier calcul entré relève le
    seuil, le dernier sorti rend ceux d'avant — y compris après une annulation ou une erreur ; si quelqu'un les a
    changés entre-temps, les siens restent. Rien d'autre ne change : le comptage de références libère toujours ce qui
    ne sert plus, les mêmes objets sont créés (mêmes parcours), les objets gelés (`settle`) le restent."""
    with _HELD_LOCK:
        if _HELD[0] == 0:
            old = gc.get_threshold()
            new = (old[0], old[1], max(old[2], HELD)) if len(old) == 3 else old
            if new != old:
                gc.set_threshold(*new)
                _HELD[1] = (old, new)
            else:                                        # déjà au moins aussi haut (ou autre ramasse-miettes) : rien
                _HELD[1] = None
        _HELD[0] += 1
    try:
        yield
    finally:
        with _HELD_LOCK:
            _HELD[0] -= 1
            if _HELD[0] == 0 and _HELD[1] is not None:
                old, new = _HELD[1]
                _HELD[1] = None
                if gc.get_threshold() == new:            # changés entre-temps par un autre : les leurs restent
                    gc.set_threshold(*old)
                w = _WATCH
                if w is not None and w.on and w.young >= MANY:
                    many, w.young = w.young, 0
                    _keep(many)
