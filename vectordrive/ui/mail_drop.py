"""Un message glissé directement depuis la messagerie sur le plan de travail (09/12 : « Mails boite propre à chaque
technicien (roundcube) avec utilisation de outlook ou thunderbird ») : ce que le glisser apporte, lu dans le
`QMimeData`, sans rien enregistrer.

Sous Windows, une messagerie qui glisse un message sans fichier sur le disque le remet en « fichier virtuel » : le
format `FileGroupDescriptorW` (noms et tailles annoncés, structure FILEDESCRIPTORW de 592 octets) et le format
`FileContents` (le contenu). Qt les présente sous les noms `application/x-qt-windows-mime;value="…"` et ne lit le
contenu que du premier fichier, et seulement s'il est remis en mémoire ou en flux : Outlook classique remet un message
.msg en « stockage » OLE (IStorage), que Qt ne lit pas — le contenu arrive alors vide, et l'on dit de glisser d'abord le
message sur le bureau (ce qui fait un vrai fichier .msg, lu par `io.msg_file`). Thunderbird peut remettre un .eml
virtuel, ou seulement une adresse `imap://` / `mailbox://` (`text/x-moz-message`, `text/x-moz-url`) qui ne se lit
pas sans la messagerie : on dit d'enregistrer le message en .eml. Rien de cela n'a pu être essayé ici sur une vraie
messagerie : les essais simulent les formats décrits par la documentation de Windows.
"""
from __future__ import annotations

import pathlib
import struct
from dataclasses import dataclass

WIN = 'application/x-qt-windows-mime;value="{0}"'
DESC_W, DESC_A, CONTENTS = WIN.format('FileGroupDescriptorW'), WIN.format('FileGroupDescriptor'), \
    WIN.format('FileContents')
MOZ_FORMATS = ('text/x-moz-message', 'text/x-moz-url')
#: adresses d'un message dans une messagerie (Thunderbird, Outlook) : pas un fichier
MAIL_SCHEMES = ('imap', 'imap-message', 'mailbox', 'mailbox-message', 'news', 'news-message', 'outlook')
MESSAGE_EXT = ('.eml', '.msg')
SIZE_W, SIZE_A = 592, 332                            # FILEDESCRIPTORW, FILEDESCRIPTORA
MAX_ITEMS = 1000


@dataclass
class Dropped:
    """Un message glissé sans fichier : `name` et `data` (vide : la messagerie n'a pas remis le contenu), `count`
    fichiers annoncés (seul le premier est lu), ou seulement l'adresse `url` dans la messagerie."""
    name: str = ''
    data: bytes = b''
    count: int = 0
    url: str = ''


def descriptor_names(raw: bytes, wide: bool = True) -> list:
    """Les noms annoncés par un `FileGroupDescriptor(W)` (structure de Windows : un compte, puis un FILEDESCRIPTOR
    par fichier, dont le nom de 260 caractères au plus) ; compte faux ou tronqué : ceux qui tiennent."""
    if len(raw) < 4:
        return []
    size = SIZE_W if wide else SIZE_A
    count = min(struct.unpack_from('<I', raw)[0], (len(raw) - 4) // size, MAX_ITEMS)
    out = []
    for i in range(count):
        rec = raw[4 + i * size:4 + (i + 1) * size]
        name = rec[72:].decode('utf-16-le', 'replace') if wide else rec[72:].decode('mbcs' if _has_mbcs() else
                                                                                   'cp1252', 'replace')
        name = name.split('\x00')[0].strip()
        if name:
            out.append(name)
    return out


def _has_mbcs() -> bool:
    import codecs
    try:
        codecs.lookup('mbcs')
        return True
    except LookupError:
        return False


def _bytes(mime, fmt: str) -> bytes:
    try:
        return bytes(mime.data(fmt)) if mime.hasFormat(fmt) else b''
    except Exception:                                    # noqa: BLE001 — format remis de travers : rien
        return b''


def _names(mime) -> list:
    return descriptor_names(_bytes(mime, DESC_W)) or descriptor_names(_bytes(mime, DESC_A), wide=False)


def _mail_url(mime, urls) -> str:
    """L'adresse d'un message dans la messagerie (imap:, mailbox:…) portée par le glisser, ou ''."""
    for u in urls:
        if u.scheme().lower() in MAIL_SCHEMES:
            return u.toString()
    for f in MOZ_FORMATS:
        text = _bytes(mime, f).decode('utf-8', 'replace').replace('\x00', '').strip()
        first = text.splitlines()[0].strip() if text else ''
        if first.split(':', 1)[0].lower() in MAIL_SCHEMES:
            return first
    return ''


def wanted(mime) -> bool:
    """Vrai si le glisser porte un message sans fichier que `read_drop` prendra (le plan de travail l'accepte
    alors) : un premier fichier virtuel en .eml/.msg, ou une adresse de messagerie — pas un lien web (Firefox), ni une
    pièce jointe glissée seule, ni une image ; sans lire le contenu."""
    if mime is None:
        return False
    names = _names(mime)
    if names:
        return pathlib.PurePath(names[0]).suffix.lower() in MESSAGE_EXT
    return bool(_mail_url(mime, list(mime.urls()) if mime.hasUrls() else []))


def read_drop(mime) -> Dropped | None:
    """Le message glissé sans fichier (`Dropped`, octets copiés), ou None : un vrai fichier est glissé (chemin
    d'avant, qui lit déjà un .eml ou un .msg), ou rien qui ressemble à un message (glisser ignoré comme avant)."""
    if mime is None:
        return None
    urls = list(mime.urls()) if mime.hasUrls() else []
    if any(u.isLocalFile() for u in urls):
        return None
    names = _names(mime)
    if names:
        if pathlib.PurePath(names[0]).suffix.lower() not in MESSAGE_EXT:
            return None                                  # une pièce jointe glissée seule : pas un message
        return Dropped(names[0], _bytes(mime, CONTENTS), len(names))
    url = _mail_url(mime, urls)
    return Dropped(url=url) if url else None
