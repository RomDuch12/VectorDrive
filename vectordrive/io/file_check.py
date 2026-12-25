"""Fichiers qui ne peuvent pas s'importer : dire pourquoi et quoi faire (demande du 16/12 : « Imports impossibles
eps-ai-pdf »).

* Fiche de Mac : un Mac qui copie « dessin.ai » sur une clé, un partage ou dans une archive y ajoute « ._dessin.ai »,
  souvent devenu « _dessin.ai » : 4 Ko d'attributs, aucun dessin. Elle porte la même extension et vient avant le vrai
  fichier dans la liste. Reconnue par son contenu (format AppleDouble, quatre premiers octets) ; le vrai fichier voisin
  est proposé.
* Extension fausse : le contenu choisit le lecteur (un PDF nommé .eps, une photo nommée .pdf).
* Fichier vide, en cours de téléchargement, coupé, page web enregistrée à sa place, PDF protégé, Illustrator enregistré
  sans PDF compatible : un message qui dit quoi faire.

Sans Qt ; chaque fonction ne lit que le début ou la fin du fichier.
"""
from __future__ import annotations

import os
import pathlib
import re

from ..i18n import tr

#: premiers octets d'une fiche AppleDouble
MAC = b'\x00\x05\x16\x07'
#: un fichier encore en cours de téléchargement (Chrome, Edge, Firefox, Opera, Safari)
DOWNLOADS = ('.crdownload', '.part', '.partial', '.opdownload', '.download')
IMAGES = ('.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.gif', '.webp', '.heic', '.heif', '.avif')
#: contenu reconnu → (extension du lecteur, nom dit à l'utilisateur)
KINDS = {'pdf': ('.pdf', 'PDF'), 'ps': ('.eps', 'PostScript'), 'svg': ('.svg', 'SVG'), 'dwg': ('.dwg', 'DWG'),
         'png': ('.png', 'PNG'), 'jpeg': ('.jpg', 'JPEG'), 'gif': ('.gif', 'GIF'), 'tiff': ('.tif', 'TIFF')}
#: ce que chaque extension contient d'ordinaire ; autre chose de reconnu : le lecteur de ce contenu
EXPECTED = {'.pdf': ('pdf', 'ps'), '.ai': ('pdf', 'ps'), '.eps': ('ps',), '.ps': ('ps',), '.svg': ('svg',),
            '.dxf': (), '.dwg': ('dwg',), **{e: ('png', 'jpeg', 'gif', 'tiff') for e in IMAGES}}
#: attributs Windows d'un fichier resté en ligne (OneDrive…) : le lire le télécharge
_ONLINE = 0x1000 | 0x40000 | 0x400000
HEAD, TAIL = 1024, 65536


class UnfitFile(ValueError):
    """Le fichier ne contient pas de dessin lisible : le message dit pourquoi et quoi faire. `neighbour` : le vrai
    fichier, à côté d'une fiche de Mac ('' sinon)."""

    def __init__(self, message: str, neighbour: str = ''):
        super().__init__(message, neighbour)             # les deux dans `args` : l'erreur passe entre processus
        self.neighbour = neighbour

    def __str__(self) -> str:
        return str(self.args[0])


def _head(path, n: int = HEAD) -> bytes:
    with open(path, 'rb') as f:
        return f.read(n)


def _tail(path, n: int = TAIL) -> bytes:
    with open(path, 'rb') as f:
        f.seek(0, os.SEEK_END)
        f.seek(max(0, f.tell() - n))
        return f.read()


# --- fiches de Mac -----------------------------------------------------------

def suspect(path) -> bool:
    """Le nom peut être celui d'une fiche (« ._nom », « _nom ») ; sans lire le fichier."""
    return pathlib.PurePath(str(path)).name.startswith(('._', '_'))


def is_mac_file(path) -> bool:
    """Le contenu est celui d'une fiche de Mac."""
    try:
        return _head(path, 4) == MAC
    except OSError:
        return False


def online(path) -> bool:
    """Le fichier est resté en ligne (OneDrive… : attributs RECALL_ON_DATA_ACCESS, RECALL_ON_OPEN, OFFLINE) : le
    lire le télécharge."""
    try:
        return bool(getattr(os.stat(path), 'st_file_attributes', 0) & _ONLINE)
    except OSError:
        return False


def _mac_by_name(path) -> bool:
    """Fiche de Mac d'après le nom seul (fichier resté en ligne, jamais lu) : « ._nom », ou « _nom » de 4 Ko au plus
    dont le vrai fichier est à côté."""
    p = pathlib.Path(str(path))
    if p.name.startswith('._'):
        return True
    try:
        return p.stat().st_size <= 4096 and any(p.with_name(n).is_file() for n in _true_names(p.name))
    except OSError:
        return False


def mac_files(paths) -> list:
    """Les fiches de Mac parmi `paths` ; seuls les noms qui s'y prêtent sont lus (4 octets), et jamais un fichier
    resté en ligne : son nom seul en décide (17/12)."""
    return [p for p in paths if suspect(p) and (_mac_by_name(p) if online(p) else is_mac_file(p))]


def _true_names(name: str) -> list[str]:
    """Noms possibles du vrai fichier d'une fiche : « _dessin (1).pdf » → « dessin (1).pdf », « dessin.pdf »."""
    base = name[2:] if name.startswith('._') else name[1:] if name.startswith('_') else ''
    if not base or base.startswith('.'):
        return []
    return list(dict.fromkeys((base, re.sub(r' \(\d+\)(?=\.[^.]+$)', '', base))))


def neighbour_of(path) -> str:
    """Le vrai fichier à côté de la fiche `path`, ou ''."""
    p = pathlib.Path(path)
    for name in _true_names(p.name):
        q = p.with_name(name)
        try:
            if q.is_file() and q.stat().st_size and (online(q) or not is_mac_file(q)):
                return str(q)
        except OSError:
            continue
    return ''


def mac_names(entries, remote: bool = False) -> set:
    """Noms des fiches de Mac parmi les entrées de `os.scandir` d'un même dossier : à ne pas montrer dans une liste.
    Un partage (`remote`) : seules sont lues celles dont le vrai fichier est dans la liste. Un fichier resté en ligne
    (OneDrive) n'est pas lu."""
    names = {e.name for e in entries}
    out = set()
    for e in entries:
        if not suspect(e.name) or (remote and not names.intersection(_true_names(e.name))):
            continue
        try:
            if getattr(e.stat(follow_symlinks=False), 'st_file_attributes', 0) & _ONLINE:
                continue
        except OSError:
            continue
        if is_mac_file(e.path):
            out.add(e.name)
    return out


def mac_error(path) -> UnfitFile:
    near = neighbour_of(path)
    text = tr('Ce fichier est une fiche créée par un Mac, il ne contient aucun dessin.')
    if near:
        return UnfitFile(text + '\n' + tr('Le vrai fichier est à côté : {0}').format(pathlib.Path(near).name), near)
    names = _true_names(pathlib.Path(path).name)
    if names:
        return UnfitFile(text + '\n' + tr('Le vrai fichier, « {0} », n’est pas dans ce dossier : le demander à '
                                          'l’expéditeur.').format(names[-1]))
    return UnfitFile(text + '\n' + tr('Demander le vrai fichier à l’expéditeur.'))


# --- contenu -------------------------------------------------------------------

def kind_of(head: bytes) -> str:
    """Nature du contenu d'après le début du fichier ('' : pas reconnue)."""
    h = head.lstrip(b'\xef\xbb\xbf \t\r\n')
    low = h.lower()
    if h.startswith(b'%PDF-'):
        return 'pdf'
    if h.startswith(b'%!PS') or head[:4] == b'\xc5\xd0\xd3\xc6':
        return 'ps'
    if h.startswith(b'\x89PNG\r\n'):
        return 'png'
    if h.startswith(b'\xff\xd8\xff'):
        return 'jpeg'
    if h.startswith((b'GIF87a', b'GIF89a')):
        return 'gif'
    if head[:4] in (b'II*\x00', b'MM\x00*'):
        return 'tiff'
    if re.match(rb'AC10\d\d', h):
        return 'dwg'
    if low.startswith((b'<!doctype html', b'<html')):
        return 'html'
    if low.startswith((b'<svg', b'<?xml', b'<!doctype svg', b'<!--')) and b'<svg' in low:
        return 'svg'
    return ''


def incomplete() -> UnfitFile:
    return UnfitFile(tr('Ce fichier est incomplet : téléchargement ou copie pas encore terminés, ou interrompus.\n'
                        'Attendre la fin et recommencer, sinon le télécharger ou le copier à nouveau.'))


def cut_note() -> str:
    """La remarque d'un fichier dont il manque la fin, lu quand même."""
    return tr('fichier sans doute coupé avant la fin (téléchargement ou copie interrompus) : dessin partiel, à '
              'comparer avec l’original')


def _cut(path, ext: str) -> bool:
    """Il manque à ce DXF ou à ce STEP la ligne qui finit tout fichier entier."""
    try:
        tail = _tail(path, HEAD).rstrip(b'\0\x1a \t\r\n').upper()
    except OSError:
        return False
    return not tail.endswith(b'EOF') if ext == '.dxf' else b'END-ISO-10303-21' not in tail


def check(path, known: bool = True) -> str:
    """Avant la lecture : `UnfitFile` si le fichier ne peut contenir aucun dessin ; sinon l'extension du lecteur qui
    convient au contenu, ou '' (celle du fichier est la bonne, ou le contenu n'est pas reconnu). `known` faux : aucun
    lecteur pour l'extension du fichier."""
    ext = pathlib.PurePath(str(path)).suffix.lower()
    if os.path.isdir(path):                              # un dossier nommé « x.pdf » (17/12)
        raise UnfitFile(tr('C’est un dossier, pas un fichier.'))
    if not os.path.isfile(path):                         # absent : l'erreur du lecteur
        return ''
    if ext in DOWNLOADS:
        raise incomplete()
    head = _head(path)
    if not head:
        if any(os.path.exists(f'{path}{d}') for d in DOWNLOADS):       # Firefox : le nom final, vide, et « .part »
            raise incomplete()
        raise UnfitFile(tr('Ce fichier est vide (0 octet) : la copie ou le téléchargement n’a pas abouti.\n'
                           'Le copier ou le télécharger à nouveau, ou le redemander à l’expéditeur.'))
    if head[:4] == MAC:
        raise mac_error(path)
    if ext != '.stl' and len(head) >= 64 and not any(head) and not any(_tail(path, HEAD)):
        raise incomplete()                              # place réservée sur le disque, rien d'écrit dedans
    if known and ext not in EXPECTED:
        return ''
    kind = kind_of(head)
    if kind == 'html':
        raise UnfitFile(tr('Ce fichier est une page web enregistrée à la place du dessin (lien expiré, ou connexion '
                           'demandée par le site).\nOuvrir le lien dans le navigateur et télécharger à nouveau.'))
    if kind not in KINDS or kind in EXPECTED.get(ext, ()):
        return ''
    if ext in ('.pdf', '.ai') and b'%PDF' in head:       # (précédé d'autre chose : le lecteur de PDF s'en arrange)
        return ''
    if kind == 'dwg':                                    # lu par un programme qui regarde l'extension
        raise UnfitFile(tr('Ce fichier est un DWG (AutoCAD), pas un {0}.\nLe renommer en .dwg, puis recommencer.')
                        .format(ext.lstrip('.').upper() or '?'))
    return KINDS[kind][0]


def content_label(ext: str) -> str:
    """Le nom du contenu que lit l'extension `ext` rendue par `check`."""
    return next((label for e, label in KINDS.values() if e == ext), ext.lstrip('.').upper())


def explain(path, ex: Exception) -> UnfitFile | None:
    """Après l'échec `ex` de la lecture d'un PDF, d'un Illustrator ou d'un EPS : la cause courante en clair, ou None
    (l'erreur du lecteur reste)."""
    if isinstance(ex, UnfitFile):
        return ex
    ext = pathlib.PurePath(str(path)).suffix.lower()
    if type(ex).__name__ == 'ArchiveError':              # symbole TypeEdit : « fin de fichier à 44493 »
        return incomplete() if str(ex).startswith('fin de fichier') else None
    if ext == '.svg':
        return incomplete() if type(ex).__name__ == 'SvgError' and str(ex).startswith('XML invalide') \
            and b'svg>' not in _tail(path) else None
    if ext == '.dxf':                                    # coupé dans son en-tête : l'erreur ne disait rien
        return incomplete() if b'SECTION' in _head(path) and _cut(path, ext) else None
    if ext not in ('.pdf', '.ai', '.eps', '.ps', '.3mf', '.3dxml'):
        return None
    try:
        head, tail = _head(path), _tail(path)
    except OSError:
        return None
    if ext in ('.3mf', '.3dxml'):                        # une archive : sa table est à la fin
        return incomplete() if head.startswith(b'PK\x03\x04') and b'PK\x05\x06' not in tail else None
    if b'%PDF' in head:
        if type(ex).__name__ in ('FileNotDecryptedError', 'WrongPasswordError', 'DependencyError') \
                and b'/Encrypt' in head + tail:
            return UnfitFile(tr('Ce PDF est protégé : VectorDrive ne peut pas le lire.\nL’ouvrir dans un lecteur de '
                                'PDF avec son mot de passe et l’imprimer dans un nouveau PDF, ou demander à '
                                'l’expéditeur une copie sans protection.'))
        return incomplete() if b'%%EOF' not in tail else None
    if ext in ('.pdf', '.ai') and kind_of(head) == '' and b'%!PS' not in head:
        return UnfitFile(tr('Ce fichier porte l’extension {0} mais ne contient ni PDF ni dessin Illustrator.\nLe '
                            'redemander à l’expéditeur, en PDF, SVG ou EPS.').format(ext))
    return None


#: phrase qu'Illustrator met dans la page d'un .ai enregistré sans PDF compatible (toutes langues), sans ses espaces
_NO_PDF = 'withoutpdfcontent'


def review(doc, path) -> None:
    """Après la lecture : un DXF ou un STEP coupé, un fichier sans dessin sont dits.
    PDF et Illustrator : `UnfitFile` si la page ne porte que l'avis d'Illustrator
    (enregistré sans PDF compatible), ou si un fichier coupé n'a rien donné ; remarque en tête du compte rendu si le
    fichier ne contient qu'une image, ou rien."""
    from ..core.document import Image, Text
    ext = pathlib.PurePath(str(path)).suffix.lower()
    if ext in ('.dxf', '.stp', '.step') and _cut(path, ext):
        if not any(doc.iter_leaves()):
            raise incomplete()
        doc.report.insert(0, cut_note())
    if ext in ('.dxf', '.svg', '.eps', '.ps') and not doc.report and not any(doc.iter_leaves()):
        doc.report.append(tr('ce fichier ne contient ni tracé, ni texte, ni image'))
    if ext not in ('.pdf', '.ai'):
        return
    leaves = list(doc.iter_leaves())
    words = ''.join(str(t.text) for t in leaves if isinstance(t, Text))
    if _NO_PDF in re.sub(r'\s+', '', words).lower():
        raise UnfitFile(tr('Ce fichier Illustrator a été enregistré sans PDF compatible : son dessin n’est lisible que '
                           'par Illustrator.\nDans Illustrator : Fichier › Enregistrer sous, cocher « Créer un '
                           'fichier PDF compatible » ; ou l’exporter en PDF, SVG ou EPS.'))
    if not leaves:
        try:
            cut = b'%%EOF' not in _tail(path)
        except OSError:
            cut = False
        if cut:
            raise incomplete()
        doc.report.insert(0, tr('ce fichier ne contient ni tracé, ni texte, ni image'))
    elif all(isinstance(t, Image) for t in leaves):
        doc.report.insert(0, tr('ce fichier ne contient que des images, aucun tracé : choisir l’image puis Vectoriser '
                                'pour la graver'))
