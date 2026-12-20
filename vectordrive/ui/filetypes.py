"""Type d'un fichier d'après son nom, sans l'ouvrir, et fenêtres de fichiers de Qt qui ne gèlent pas (demande du 15/12 :
« les lags de certaines fonctions qui donnent l'impression que vd ne répond pas »).

Les fenêtres de fichiers de Qt (pas celles du système) remplissent leur colonne Type dans le fil de l'interface. Quand
Qt ne connaît pas l'extension (.vdz, .vnd, .step, .stl, .catpart…) ou qu'il n'y en a pas, il ouvre le fichier et en lit
le début : un par un, pour tout le dossier, et de nouveau à chaque changement du dossier. Sur un partage, la fenêtre se
figeait. `set_light(dlg)` leur donne des types tirés du nom : les mêmes que la colonne Type du navigateur.

Leur dossier de départ, sur un partage, est demandé avant elles (`answering`) : c'est une action de l'utilisateur, la
réponse est attendue avec Annuler (règle de `core.netguard`)."""
from __future__ import annotations

import os
import pathlib
import threading
import time

from PySide6.QtCore import QFileInfo
from PySide6.QtWidgets import QFileDialog, QFileIconProvider, QLabel

from ..core import netguard
from ..i18n import tr


def type_name(path) -> str:
    """Nom du format de VectorDrive (« AutoCAD DXF », « Symbole TypeEdit »…), « Programme … » pour un programme
    machine, sinon « Fichier XXX » (« Fichier » sans extension). Seul le nom compte : le fichier n'est pas regardé."""
    from ..io import registry
    from .nc_preview import is_program
    ext = pathlib.Path(path).suffix.lower()
    fmt = registry.by_extension(path)
    if is_program(path):
        return tr('Programme {0}').format(ext.lstrip('.').upper())
    if fmt is not None:
        return tr(fmt.label)
    return tr('Fichier {0}').format(ext.lstrip('.').upper()) if len(ext) > 1 else tr('Fichier')


class FileKinds(QFileIconProvider):
    """Les icônes de Qt, et le type des fichiers d'après leur nom. Dossiers et disques : Qt, qui n'ouvre rien."""

    def __init__(self):
        super().__init__()
        self.names: dict = {}                            # extension → type (18 000 fichiers : une poignée de noms)

    def type(self, info) -> str:
        if not isinstance(info, QFileInfo):
            return super().type(info)
        link = info.isShortcut()                         # .lnk : lui-même, sans suivre sa cible (un partage ?)
        if not link and not info.isFile():
            return super().type(info)
        ext = info.suffix().lower()
        if ext not in self.names:                        # jamais vide : Qt écarterait alors toute la liste
            self.names[ext] = tr('Raccourci') if link else type_name('x.' + ext if ext else 'x')
        return self.names[ext]


_KINDS: list = []


def kinds() -> FileKinds:
    """Le fournisseur commun (Qt ne possède pas celui qu'on lui donne : il doit survivre aux fenêtres). Ses noms sont
    oubliés à chaque fenêtre : la langue, ou les formats d'un plugin, ont pu changer."""
    if not _KINDS:
        _KINDS.append(FileKinds())
    _KINDS[0].names.clear()
    return _KINDS[0]


def set_light(dlg: QFileDialog) -> None:
    """La fenêtre de Qt `dlg` n'ouvre plus les fichiers qu'elle montre, ni le desktop.ini de ses dossiers. Après
    `DontUseNativeDialog` : avant, Qt n'a pas encore bâti sa liste et ignore la demande. L'option des icônes de dossier
    vient en dernier : Qt la garde dans le fournisseur, un fournisseur posé après elle la perdrait."""
    dlg.setIconProvider(kinds())
    dlg.setOption(QFileDialog.Option.DontUseCustomDirectoryIcons, True)


# --- le dossier de départ et les derniers dossiers, sur un partage ----------------------------------------------------
_stat = os.stat
#: partages dont l'attente a été annulée, ou restés sans réponse (racine) : pas attendus de nouveau tant que
#: `netguard` les tient pour muets. Un partage tenu pour muet par une question de 0,8 s ne l'est peut-être pas : attendu
_GAVE_UP: set = set()
#: questions des derniers dossiers encore sans réponse : racine du partage → fil (une seule par partage)
_ASKED: dict = {}


def _answers(path) -> bool:
    """Le partage de `path` répond-il ? Le dossier lui-même est demandé (la racine peut être refusée et lui permis) ;
    « accès refusé » ou « absent » sont des réponses, seule une erreur réseau est un silence. Dans un fil ; note le
    partage vivant ou muet (`netguard`)."""
    def look(p):
        try:
            _stat(p)
        except OSError as ex:
            if netguard.is_net_error(ex):
                raise
        return True
    return netguard.probe(look, path) is True


def answering(folder: str, parent=None) -> str:
    """Le dossier de départ d'une fenêtre de Qt, une fois que son partage a répondu : Qt l'interroge plusieurs fois
    dans le fil de l'interface, 20 à 60 s chacune sur un serveur éteint. Attente avec Annuler ; annulée, ou partage
    muet : le dossier personnel (`tell_silent` le dit)."""
    if not folder or not netguard.is_remote(folder):
        return folder
    from .progress import Cancelled, run
    root = netguard.share_root(folder)
    if not (root in _GAVE_UP and netguard.is_down(folder)):
        try:
            if run(parent, tr('Attente du partage {0}').format(root), _answers, folder):
                _GAVE_UP.discard(root)
                return folder
        except Cancelled:
            netguard.mark_down(folder)                   # (une réponse tardive l'efface)
        _GAVE_UP.add(root)
    return os.path.expanduser('~')


def tell_silent(dlg: QFileDialog, wanted: str, start: str) -> None:
    """Sous la liste de `dlg` : le partage du dossier voulu ne répond pas, un autre est proposé. `dlg.silent_share` :
    ce partage ('' : rien à dire) — le dernier dossier retenu ne doit alors pas changer."""
    dlg.silent_share = '' if start == wanted else netguard.share_root(wanted)
    lay = dlg.layout()
    if dlg.silent_share and lay is not None and hasattr(lay, 'rowCount'):
        note = QLabel(tr('Le partage {0} ne répond pas : dossier personnel proposé. Le dernier dossier reste retenu '
                         'pour la prochaine fois.').format(dlg.silent_share))
        note.setObjectName('silentShare')
        note.setWordWrap(True)
        lay.addWidget(note, lay.rowCount(), 0, 1, lay.columnCount())


def answering_folders(folders) -> list[str]:
    """Ceux de ces dossiers dont le partage répond : Qt les interroge tous quand on déroule « Regarder dans ». Chaque
    partage est interrogé une fois, tous ensemble, `REMOTE_WAIT` au plus ; muet, il n'est plus interrogé pendant
    `netguard.DOWN_FOR`, ni tant que la question d'avant court encore."""
    roots = {f: netguard.share_root(f) if netguard.is_remote(f) else '' for f in folders}
    up = {'': True}
    asked = {}
    for f, r in roots.items():
        if not r or r in asked or netguard.is_down(f) or (r in _ASKED and _ASKED[r].is_alive()):
            continue
        asked[r] = f
        _ASKED[r] = threading.Thread(target=lambda r=r, f=f: up.__setitem__(r, _answers(f)), daemon=True,
                                     name='dossiers-recents')
        _ASKED[r].start()
    end = time.monotonic() + netguard.REMOTE_WAIT
    for r, f in asked.items():
        _ASKED[r].join(max(0.0, end - time.monotonic()))
        if r not in up:
            netguard.mark_down(f)
            if r in up:                                  # la réponse est arrivée à cet instant
                netguard.mark_up(f)
    return [f for f, r in roots.items() if up.get(r)]
