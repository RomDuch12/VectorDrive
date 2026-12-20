"""Fichiers reçus d'un autre programme (demande du 13/12 : ouvrir dans VectorDrive les pièces jointes d'un mail depuis
MailCraft, qui lance le programme associé par Windows ; de même Outlook, Thunderbird, un navigateur).

Le programme de messagerie écrit la pièce jointe dans un dossier temporaire, souvent en lecture seule, et l'efface
plus tard (à sa fermeture, à son prochain lancement). Ouverte telle quelle, la pièce 3D d'un STEP disparaît sous le
dessin et le .vdz enregistré viserait un fichier effacé. `is_transient` reconnaît ces dossiers ; `secure` copie le
fichier dans les données de VectorDrive (`portable.data_dir() / KEEP`, un dossier par jour), sans l'attribut lecture
seule ; la fenêtre ouvre la copie (`MainWindow.open_received`).

Logique pure, sans Qt : les dossiers temporaires et le dossier de copie se passent en paramètres (essais).
"""
from __future__ import annotations

import filecmp
import os
import pathlib
import shutil
import tempfile
import time

#: sous-dossier des données de VectorDrive où vont les copies (jamais effacé par VectorDrive : un .vdz enregistré
#: peut viser la pièce 3D qui y est)
KEEP = 'pieces_recues'
#: dossiers de messagerie hors du Temp de Windows (nom d'un dossier du chemin, en minuscules) : pièces ouvertes par
#: MailCraft, cache d'Outlook
MAIL_DIRS = ('opened_files', 'content.outlook', 'content.mso')


def _norm(p) -> str:
    """Chemin comparable : absolu, nom long (pas de « DELL~1 »), casse de Windows."""
    try:
        p = os.path.realpath(os.path.abspath(str(p)))
    except (OSError, ValueError):
        p = os.path.abspath(str(p))
    return os.path.normcase(p)


def _under(path: str, root: str) -> bool:
    root = root.rstrip('\\/')
    return bool(root) and (path == root or path.startswith(root + os.sep))


#: un dossier temporaire a au moins ce nombre de parties (lecteur compris) : jamais la racine d'un lecteur (TEMP=C:\)
#: ni un dossier de premier niveau trop court (« C:\T ») — sinon tout fichier du disque passerait pour une pièce jointe
MIN_PARTS = 2
MIN_NAME = 3


def _root_ok(root: str) -> bool:
    parts = pathlib.PurePath(root).parts
    return len(parts) >= MIN_PARTS and (len(parts) > MIN_PARTS or len(parts[-1]) >= MIN_NAME)


def temp_roots(env=None) -> list[str]:
    """Les dossiers temporaires du poste : celui de Python, %TEMP%, %TMP%, %LOCALAPPDATA%\\Temp et le cache
    Internet de Windows (pièces jointes d'Outlook)."""
    env = os.environ if env is None else env
    out = [tempfile.gettempdir(), env.get('TEMP'), env.get('TMP')]
    local = env.get('LOCALAPPDATA')
    if local:
        out += [os.path.join(local, 'Temp'), os.path.join(local, 'Microsoft', 'Windows', 'INetCache')]
    seen: list[str] = []
    for r in out:
        if r and _norm(r) not in seen and _root_ok(_norm(r)):
            seen.append(_norm(r))
    return seen


def keep_root() -> pathlib.Path:
    """Le dossier des copies : dans les données de VectorDrive."""
    from .. import portable
    return portable.data_dir() / KEEP


def is_transient(path, roots=None, keep=None) -> bool:
    """`path` est dans un dossier temporaire ou de messagerie (et pas déjà une copie de `keep`, d'office
    `keep_root()` : les données de VectorDrive peuvent elles-mêmes être sous le Temp, portable lancé d'une archive,
    essais)."""
    if not path:
        return False
    p = _norm(path)
    try:
        k = _norm(keep if keep is not None else keep_root())
    except Exception:                                    # noqa: BLE001 — données introuvables : pas d'exception
        k = ''
    if k and _under(p, k):
        return False
    parts = [x.lower() for x in pathlib.PurePath(p).parts[:-1]]
    if any(d in parts for d in MAIL_DIRS):
        return True
    return any(_under(p, _norm(r)) for r in (temp_roots() if roots is None else roots) if r and _root_ok(_norm(r)))


def secure(path, keep=None, day: str | None = None, made: set | None = None) -> pathlib.Path | None:
    """Copie `path` dans `keep` (d'office `keep_root()`) / AAAA-MM-JJ, sous son nom (« nom (2).ext » si un autre
    fichier du même nom y est déjà ; le même contenu déjà copié ce jour-là : cette copie, sans doublon). La copie est
    inscriptible même si l'original est en lecture seule. `made` : y est ajoutée une copie faite à l'instant (pas une
    déjà là). Rend la copie, ou None (fichier absent, copie impossible)."""
    src = pathlib.Path(path)
    if not src.is_file():
        return None
    folder = pathlib.Path(keep if keep is not None else keep_root()) / (day or time.strftime('%Y-%m-%d'))
    try:
        folder.mkdir(parents=True, exist_ok=True)
        n, dest = 2, folder / src.name
        while dest.exists():
            if dest.is_file() and filecmp.cmp(src, dest, shallow=False):
                return dest                              # la même pièce, rouverte
            dest = folder / f'{src.stem} ({n}){src.suffix}'
            n += 1
        shutil.copyfile(src, dest)                       # le contenu seul : jamais l'attribut lecture seule
    except OSError:
        return None
    if made is not None:
        made.add(str(dest))
    return dest
