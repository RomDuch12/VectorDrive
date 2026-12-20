"""Versions à prendre d'un PDF ou d'un AI qui s'importe de plusieurs façons (demande du 19/12 : « popup import si
plusieurs choix possible, option import plusieurs versions »).

Une lecture peut porter :
- un choix (`Choice`) : le filaire, les contours de l'épaisseur du trait, ou les deux (chacun dans son calque, à la même
  place, voir `pdf_stroke`), et les pages prises ; sans choix, le réglage F10 (`pdf_stroke.MODE`) et toutes les pages ;
- un relevé (`Probe`) : le dessin lu est celui du filaire, et ce que le fichier offre est noté au passage (traits d'une
  vraie épaisseur, pages dessinées) ; la fenêtre (`ui/import_choice_dialog`) n'est montrée que s'il y a le choix.

L'un et l'autre valent pour la lecture faite dans `with reading(…)`, dans ce fil (et le fil de calcul qui en part :
`ui/progress.run` copie le contexte) : un import fait ailleurs au même moment (assistant, mail, lot) n'en voit rien.
"""
from __future__ import annotations

import contextlib
import contextvars
import pathlib
from dataclasses import dataclass, field

#: réglage `import/traits` : demander quand il y a le choix (d'office) ; ses autres valeurs : `pdf_stroke.MODES`
ASK = 'demander'
#: `ask` d'une lecture où l'utilisateur vient de demander à choisir (bouton « Choisir les versions… », 20/12) : la
#: fenêtre vient quel que soit le réglage, même s'il n'y a qu'une version (elle le dit)
ALWAYS = 'toujours'
#: les formats dont le lecteur donne plusieurs versions (un .ai d'avant la version 9 est du PostScript : filaire seul,
#: sa lecture ne note rien, rien n'est demandé)
SUFFIXES = ('.ai', '.pdf')
#: un trait plus fin (mm) n'a pas d'épaisseur à graver : un filet, pas un choix
MIN_WIDTH = 0.02
#: traits gardés pour l'aperçu (au-delà : comptés seulement)
KEPT = 4000


@dataclass(frozen=True)
class Choice:
    """Ce que l'utilisateur prend d'un fichier : `traits` (une valeur de `pdf_stroke.MODES`), `pages` (numéros à partir
    de 1 ; None : toutes)."""
    traits: str = 'filaire'
    pages: tuple | None = None


@dataclass
class Page:
    """Une page dessinée : ses objets (ceux du dessin lu) et ses traits [(objet, tracé en mm, épaisseur en mm, bout,
    jointure)]."""
    number: int
    items: list = field(default_factory=list)
    strokes: list = field(default_factory=list)


@dataclass
class Probe:
    """Ce que le fichier offre, noté pendant sa lecture en filaire."""
    pages: list = field(default_factory=list)            # les pages où quelque chose est dessiné
    count: int = 0                                       # traits d'une vraie épaisseur
    thin: float = 0.0                                    # la plus petite et la plus grande épaisseur (mm)
    thick: float = 0.0
    waiting: list = field(default_factory=list)          # les traits de la page en cours
    read: int = 0                                        # pages lues, blanches comprises ; 0 : un format sans relevé

    def stroke(self, item, path, pen: tuple, ctm) -> None:
        """Un trait peint de la page en cours (`pen` : la plume, `ctm` : sa matrice vers le mm)."""
        width = pen[0] * ctm.scale_factor
        if not width >= MIN_WIDTH:
            return
        self.thin = min(self.thin, width) if self.count else width
        self.thick = max(self.thick, width)
        self.count += 1
        if self.count <= KEPT:
            self.waiting.append((item, path, width, pen[1], pen[2]))

    def page(self, number: int, items: list) -> None:
        """La page `number` est lue : ses objets, avant leur rangement en calques ; ses traits viennent d'être notés."""
        strokes, self.waiting = self.waiting, []
        self.read += 1
        if items:
            self.pages.append(Page(number, list(items), strokes))

    def several(self) -> bool:
        """Le fichier s'importe vraiment de plusieurs façons."""
        return self.count > 0 or len(self.pages) > 1


_choice: contextvars.ContextVar = contextvars.ContextVar('vd_import_choix', default=None)
_probe: contextvars.ContextVar = contextvars.ContextVar('vd_import_releve', default=None)
_original: contextvars.ContextVar = contextvars.ContextVar('vd_import_original', default=False)


@contextlib.contextmanager
def reading(choice: Choice | None = None, probe: Probe | None = None, original: bool = False):
    """Les lectures faites dedans, dans ce fil : avec ce choix ; ou en filaire, ce que le fichier offre noté dans
    `probe` ; `original` : sans le travail gardé dans son compagnon .vdz."""
    a = _choice.set(Choice() if choice is None and probe is not None else choice)
    b = _probe.set(probe)
    c = _original.set(original)
    try:
        yield
    finally:
        _original.reset(c)
        _probe.reset(b)
        _choice.reset(a)


def original() -> bool:
    """Cette lecture veut le fichier lui-même, sans son compagnon."""
    return _original.get()


def current_probe() -> Probe | None:
    """Le relevé de cette lecture, s'il y en a un."""
    return _probe.get()


def traits(default: str) -> str:
    """Le mode des traits de cette lecture : le choix fait, sinon `default` (le réglage)."""
    c = _choice.get()
    return default if c is None else c.traits


def wanted(number: int) -> bool:
    """La page `number` est-elle prise ?"""
    c = _choice.get()
    return c is None or c.pages is None or number in c.pages


def may_ask(path) -> bool:
    """Un format qui peut offrir plusieurs versions (le relevé de sa lecture dira s'il y en a)."""
    return pathlib.Path(path).suffix.lower() in SUFFIXES
