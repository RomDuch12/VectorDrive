"""Demande reçue par courriel (exploration du 08/12 : « Explorer une automatisation des devis BaT depuis les mails
reçus et pjointes ») : un message enregistré en .eml, lu sans rien exécuter ni rien ouvrir, ses pièces jointes
extraites dans un dossier choisi, des indices relevés dans son texte (quantité, dimensions en mm, épaisseur,
matière, délai, référence) et le client reconnu dans le carnet de clients du BAT (`io.clients`) : de quoi proposer un
brouillon de BAT et de devis, relu par l'utilisateur avant toute création (`ui.mail_bat_dialog`).

Rien ici ne se connecte à une messagerie ni au réseau : on lit le fichier que l'utilisateur a enregistré ou glissé
(Thunderbird : glisser le message vers le bureau ou un dossier, puis le fichier ici — glissé directement, il arrive
en adresse `imap://` ou `mailbox://`, pas en fichier — ou « Enregistrer sous » ; webmail : « Télécharger » ;
nouvel Outlook : « Enregistrer sous » au format .eml). Le format .msg d'Outlook classique (fichier composé OLE) est
lu par `io.msg_file` (Python pur, d'après les spécifications ouvertes de Microsoft, 09/12), reconnu à son contenu
même renommé ; un message glissé depuis la messagerie sans fichier arrive en octets (`read_data`, `ui.mail_drop`).

Sûreté :

* taille du message bornée (`MAX_FILE`), celle de chaque pièce (`MAX_PART`), leur nombre (`MAX_PARTS`), leur total
  (`MAX_TOTAL`) et le texte lu (`MAX_TEXT`) ; une pièce trop grosse est refusée sans être décodée ;
* pièces jointes jamais ouvertes ni exécutées : seules les extensions de `KINDS` sont écrites (dessins, PDF, images,
  documents sans macros), sous un nom nettoyé (`clean_name` : ni chemin, ni caractère interdit ou invisible, ni nom
  réservé de Windows, ni nom caché), sans jamais écraser un fichier (« nom (2).ext ») ; une signature qui contredit
  l'extension (PDF, PNG, JPEG, GIF) est refusée ;
* les fichiers écrits portent la marque « venu d'Internet » de Windows (flux `Zone.Identifier`), comme ceux
  qu'enregistre un client de messagerie : Windows et Office les traitent avec la même prudence ;
* le HTML d'un message est lu comme du texte (balises retirées) : aucune image distante chargée, aucun lien suivi.
"""
from __future__ import annotations

import base64
import hashlib
import os
import pathlib
import quopri
import re
import unicodedata
from dataclasses import dataclass, field
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser

from ..i18n import tr

MAX_FILE = 60 * 1024 * 1024                              # un message enregistré (pièces encodées comprises)
MAX_PART = 25 * 1024 * 1024                              # une pièce jointe décodée
MAX_PARTS = 40                                           # pièces jointes relevées au plus
MAX_TOTAL = 80 * 1024 * 1024                             # toutes les pièces décodées
MAX_TEXT = 200_000                                       # caractères du texte lu
#: la demande gardée dans le dessin (`doc.extra`) : relue par un devis ou un plugin
DOC_KEY = 'demande_mail'
#: un fichier composé OLE (.msg d'Outlook, même renommé)
OLE_MAGIC = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'

#: extensions écrites (les autres pièces sont listées, jamais écrites) → famille montrée
KINDS = {**{e: 'dessin' for e in ('.svg', '.dxf', '.dwg', '.ai', '.eps', '.ps', '.cdr', '.emf', '.wmf', '.plt',
                                  '.hpgl', '.vdz', '.vnd', '.vnl', '.gvt', '.stp', '.step', '.igs', '.iges', '.stl')},
         '.pdf': 'pdf',
         **{e: 'image' for e in ('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tif', '.tiff', '.webp', '.heic')},
         **{e: 'document' for e in ('.txt', '.csv', '.docx', '.xlsx', '.odt', '.ods')}}   # pas le RTF (objets OLE)
#: extensions qu'on propose d'importer dans le dessin : lues par VectorDrive lui-même, sans programme extérieur
#: (pas le DWG, ni CorelDRAW / EMF / WMF, qui passent par un convertisseur)
IMPORTABLE = ('.svg', '.dxf', '.pdf', '.ai', '.eps', '.ps', '.plt', '.hpgl', '.png', '.jpg', '.jpeg', '.gif',
              '.bmp', '.tif', '.tiff')
#: cochées d'office pour l'import : les dessins (une image jointe est souvent une photo ou une signature ; un PDF peut
#: être lourd à décoder — pypdf ne borne la décompression que depuis sa version 6 : au choix de l'utilisateur)
IMPORT_FIRST = ('.svg', '.dxf', '.ai', '.eps', '.ps', '.plt', '.hpgl')
#: début attendu du contenu, par extension (un .pdf qui n'en est pas un est refusé)
MAGIC = {'.pdf': (b'%PDF',), '.png': (b'\x89PNG',), '.jpg': (b'\xff\xd8',), '.jpeg': (b'\xff\xd8',),
         '.gif': (b'GIF87a', b'GIF89a')}
RESERVED = {'CON', 'PRN', 'AUX', 'NUL', 'CLOCK$', 'CONIN$', 'CONOUT$', *(f'COM{i}' for i in range(1, 10)),
            *(f'LPT{i}' for i in range(1, 10))}
#: messageries publiques : leur domaine ne désigne pas un client
WEBMAIL = {'gmail.com', 'googlemail.com', 'outlook.com', 'outlook.fr', 'hotmail.com', 'hotmail.fr', 'live.com',
           'live.fr', 'msn.com', 'yahoo.com', 'yahoo.fr', 'orange.fr', 'wanadoo.fr', 'free.fr', 'sfr.fr', 'neuf.fr',
           'laposte.net', 'icloud.com', 'me.com', 'bbox.fr', 'aol.com', 'gmx.fr', 'gmx.com', 'gmx.de', 'proton.me',
           'protonmail.com', 'numericable.fr', 'web.de', 'mail.com'}


class MsgNotRead(ValueError):
    """Un message Outlook .msg (fichier composé OLE) illisible, abîmé ou qui n'est pas un message : dit à
    l'utilisateur, qui l'enregistre à nouveau (ou en .eml)."""


@dataclass
class Attachment:
    name: str                                            # nom nettoyé (celui du fichier écrit)
    original: str                                        # nom donné par le message (montré seulement)
    mime: str = ''
    size: int = 0                                        # octets décodés (0 : refusée avant décodage)
    kind: str = ''                                       # famille de `KINDS` ; vide : jamais écrite
    reason: str = ''                                     # pourquoi elle n'est pas écrite (texte montré)
    inline: bool = False                                 # image dans le corps (signature, logo d'expéditeur)
    data: bytes = field(default=b'', repr=False)

    @property
    def ok(self) -> bool:
        return bool(self.kind) and not self.reason

    @property
    def importable(self) -> bool:
        return self.ok and pathlib.PurePath(self.name).suffix.lower() in IMPORTABLE


@dataclass
class MailRequest:
    path: str = ''
    subject: str = ''
    sender_name: str = ''
    sender: str = ''                                     # adresse de l'expéditeur, en minuscules
    date: str = ''                                       # jj/mm/aaaa hh:mm (vide : illisible)
    text: str = ''
    attachments: list = field(default_factory=list)
    skipped: int = 0                                     # pièces au-delà de `MAX_PARTS`, non relevées
    name: str = ''                                       # nom du message (nettoyé), même sans fichier (`read_data`)
    message_id: str = ''                                 # en-tête Message-ID (vide : absent, .msg)
    digest: str = ''                                     # empreinte du contenu (`read_data`) : identité sans Message-ID


@dataclass
class Hints:
    """Indices relevés dans le texte (`hints`) : à relire, jamais pris pour sûrs."""
    quantity: int = 0
    dims: list = field(default_factory=list)             # [(largeur, hauteur)] en mm, dans l'ordre du texte
    diameter: float = 0.0                                # mm
    thickness: float = 0.0                               # mm
    material: str = ''
    delay: str = ''
    reference: str = ''
    #: dimensions douteuses (« 2 x 100 x 50 » lu quantité × dimensions, plusieurs tailles citées) : proposées, la
    #: plaque n'est pas cochée d'office
    doubtful: bool = False
    products: list = field(default_factory=list)         # réf(s) produit citées (12/12), dans l'ordre du texte
    others: str = ''                                     # autres infos (12/12) : « Libellé : valeur », une par ligne


# --- noms de fichiers -------------------------------------------------------------------------------------------
def clean_name(name: str, used: set | None = None) -> str:
    """Un nom de pièce jointe sans danger pour Windows : dernier élément seul (aucun chemin), caractères interdits
    remplacés, caractères invisibles retirés (dont l'inversion de sens qui maquille « fdp.exe » en « exe.pdf »),
    ni point ni espace en tête ou en fin (ni fichier caché), nom réservé (CON, NUL, COM1…) préfixé, longueur
    bornée. `used` (noms en minuscules) : un nom déjà pris reçoit « (2) », « (3) »… ; le nom rendu y est ajouté."""
    s = unicodedata.normalize('NFC', str(name or '')).replace('\\', '/').split('/')[-1]
    s = ''.join('' if unicodedata.category(c) in ('Cf', 'Cc', 'Co', 'Cs') and c not in '\t'
                else '_' if c in '<>:"|?*\t' else c for c in s)
    s = re.sub(r'\s+', ' ', s).strip(' .')
    stem, dot, ext = s.rpartition('.')
    if not dot:
        stem, ext = s, ''
    stem, ext = stem.strip(' .')[:80].rstrip(' .'), re.sub(r'[^0-9A-Za-z]', '', ext)[:10].lower()
    if not stem:
        stem = 'piece'
    if stem.split('.')[0].upper() in RESERVED:
        stem = '_' + stem
    out = stem + ('.' + ext if ext else '')
    if used is not None:
        i = 2
        while out.lower() in used:
            out = f'{stem} ({i})' + ('.' + ext if ext else '')
            i += 1
        used.add(out.lower())
    return out


def free_path(folder: pathlib.Path, name: str) -> pathlib.Path:
    """`folder/name`, ou « nom (2).ext »… si le fichier existe : jamais un fichier écrasé."""
    p = folder / name
    stem, ext = p.stem, p.suffix
    i = 2
    while p.exists():
        p = folder / f'{stem} ({i}){ext}'
        i += 1
    return p


# --- lecture du message -----------------------------------------------------------------------------------------
class _Text(HTMLParser):
    """Le texte d'un HTML (balises retirées, ni script ni style) : rien n'est chargé ni suivi."""

    BLOCKS = {'p', 'div', 'br', 'tr', 'li', 'h1', 'h2', 'h3', 'h4', 'table', 'blockquote'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'head'):
            self.skip += 1
        elif tag in self.BLOCKS:
            self.out.append('\n')

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'head'):
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCKS:
            self.out.append('\n')

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_text(html: str) -> str:
    p = _Text()
    try:
        p.feed(html)
        p.close()
    except Exception:                                    # noqa: BLE001 — HTML abîmé : le texte lu jusque-là
        pass
    return re.sub(r'\n[ \t]*\n(?:[ \t]*\n)+', '\n\n', ''.join(p.out).replace('\xa0', ' ')).strip()


def _header(msg, key: str) -> str:
    try:
        got = str(msg.get(key, '') or '')
    except Exception:                                    # noqa: BLE001 — en-tête mal formé : vide
        return ''
    return (_header_8bit(msg, key) or got) if '\ufffd' in got else got


#: un mot encodé de la RFC 2047 : =?jeu?B|Q?texte?=
_WORD = r'=\?[^?\s]+\?[bBqQ]\?[^?\s]*\?='


def _encoded_word(m) -> str:
    """Un mot encodé décodé ; jeu de caractères inconnu ou qui échoue : ses octets en Latin-1 (jamais le mot brut)."""
    charset, kind, text = m.group(0)[2:-2].split('?', 2)
    try:
        data = (base64.b64decode(text + '=' * (-len(text) % 4)) if kind in 'bB'
                else quopri.decodestring(text.encode('ascii'), header=True))
    except (ValueError, UnicodeEncodeError):
        return m.group(0)
    try:
        return data.decode(charset.split('*')[0])
    except (LookupError, UnicodeDecodeError):
        return data.decode('latin-1')


def _header_8bit(msg, key: str) -> str:
    """Un en-tête aux octets 8 bits bruts, sans l'encodage de la RFC 2047 (« Subject: Entête » écrit en Latin-1 par
    une vieille messagerie, gardé tel quel dans une boîte .mbox) : UTF-8, sinon CP1252, sinon Latin-1, comme
    `io.mailcraft.head_text` ; les mots encodés qui s'y mêlent sont décodés (accolés s'ils se suivent, RFC 2047
    § 6.2) ; '' : rien à relire (aucun octet 8 bits : le décodage habituel est gardé)."""
    raw = next((v for k, v in msg.raw_items() if k.lower() == key.lower()), None)
    if not isinstance(raw, str) or not re.search('[\udc80-\udcff]', raw):
        return ''
    try:
        data = raw.encode('ascii', 'surrogateescape')
    except UnicodeEncodeError:
        return ''
    for charset in ('utf-8', 'cp1252', 'latin-1'):
        try:
            text = data.decode(charset)
            break
        except UnicodeDecodeError:
            continue
    text = re.sub(f'({_WORD})\\s+(?={_WORD})', r'\1', ' '.join(text.split()))
    return re.sub(_WORD, _encoded_word, text)


def _part_text(part) -> str:
    try:
        return str(part.get_content())
    except Exception:                                    # noqa: BLE001 — jeu de caractères inconnu
        raw = part.get_payload(decode=True) or b''
        return raw.decode('utf-8', 'replace') if isinstance(raw, bytes) else str(raw)


def _is_attachment(part) -> bool:
    if part.is_multipart():
        return False
    try:
        return part.get_content_disposition() == 'attachment' or bool(part.get_filename())
    except Exception:                                    # noqa: BLE001
        return False


def _attachment(part, used: set, total: int) -> Attachment:
    """Une pièce relevée : décodée seulement si son encodage annonce une taille permise ; son contenu contrôlé."""
    try:
        original = str(part.get_filename() or '')
    except Exception:                                    # noqa: BLE001
        original = ''
    mime = part.get_content_type()
    if not original:
        original = 'piece' + {'application/pdf': '.pdf', 'image/png': '.png', 'image/jpeg': '.jpg'}.get(mime, '')
    att = Attachment(clean_name(original, used), original, mime, inline=part.get_content_disposition() == 'inline')
    ext = pathlib.PurePath(att.name).suffix.lower()
    raw = part.get_payload()
    if isinstance(raw, str) and len(raw) * 3 // 4 > MAX_PART:
        att.reason = tr('trop grosse (plus de {0} Mo)').format(MAX_PART // (1024 * 1024))
        return att
    if ext not in KINDS:
        att.reason = tr('type non retenu ({0}) : jamais écrite').format(ext or tr('sans extension'))
        return att
    try:
        data = part.get_payload(decode=True) or b''
    except Exception:                                    # noqa: BLE001
        data = b''
    return vet(att, data, total)


def vet(att: Attachment, data: bytes, total: int) -> Attachment:
    """Les contrôles d'une pièce décodée (.eml ou .msg) d'extension permise : vide, trop grosse, au-delà du total
    (`total` : octets déjà gardés), signature qui contredit l'extension ; sinon `att.kind` et `att.data` posés."""
    ext = pathlib.PurePath(att.name).suffix.lower()
    att.size = len(data)
    if not data:
        att.reason = tr('vide ou illisible')
    elif att.size > MAX_PART:
        att.reason = tr('trop grosse (plus de {0} Mo)').format(MAX_PART // (1024 * 1024))
    elif total + att.size > MAX_TOTAL:
        att.reason = tr('au-delà de {0} Mo de pièces jointes').format(MAX_TOTAL // (1024 * 1024))
    elif ext in MAGIC and not (any(data.startswith(m) for m in MAGIC[ext])
                               or (ext == '.pdf' and b'%PDF' in data[:1024])):
        att.reason = tr('contenu qui ne correspond pas à l’extension')
    else:
        att.kind, att.data = KINDS[ext], data
    return att


def read_eml(path) -> MailRequest:
    """Le message enregistré `path` — .eml, ou .msg d'Outlook classique reconnu à son contenu, même renommé
    (`io.msg_file`) — : objet, expéditeur, date, texte (parties texte, sinon HTML lu comme texte ; un message transféré
    en pièce jointe compris) et pièces jointes contrôlées (`Attachment`). Lève ValueError pour un message trop gros,
    `MsgNotRead` (une ValueError) pour un .msg illisible, OSError si le fichier ne se lit pas."""
    p = pathlib.Path(path)
    size = p.stat().st_size
    if size > MAX_FILE:
        raise ValueError(tr('Message trop gros ({0} Mo ; au plus {1} Mo)').format(
            round(size / 1048576), MAX_FILE // 1048576))
    return read_data(p.name, p.read_bytes(), str(p))


def _named(req: MailRequest, name: str, path: str, raw: bytes = b'') -> MailRequest:
    req.path, req.name = str(path or ''), clean_name(str(name or '') or 'message.eml')
    if raw:                                              # l'identité d'un message sans Message-ID (`identity`) :
        norm = raw.replace(b'\r\n', b'\n').rstrip(b'\n')   # mêmes octets en CRLF (fichier) ou LF (glissé)
        req.digest = hashlib.sha256(norm).hexdigest()[:24]
    return req


def read_data(name: str, raw: bytes, path: str = '') -> MailRequest:
    """Le message `raw` (octets) nommé `name`, lu comme par `read_eml` ; `path` vide : un message reçu en mémoire
    (glissé depuis la messagerie sans fichier sur le disque, `ui.mail_drop`)."""
    if len(raw) > MAX_FILE:
        raise ValueError(tr('Message trop gros ({0} Mo ; au plus {1} Mo)').format(
            round(len(raw) / 1048576), MAX_FILE // 1048576))
    if raw.startswith(OLE_MAGIC):                        # .msg d'Outlook classique, même renommé
        from .msg_file import read_msg
        return _named(read_msg(raw), name, path, raw)
    if pathlib.PurePath(str(name or '')).suffix.lower() == '.msg':
        raise MsgNotRead(tr('Ce fichier .msg n’est pas un message Outlook : non lu ; l’enregistrer à nouveau, ou au '
                            'format .eml'))
    try:                                                 # analyse et parcours récursifs (bibliothèque standard) :
        return _named(_read(raw), name, path, raw)       # un message imbriqué sur des centaines de niveaux les
    except RecursionError:                               # épuise
        raise ValueError(tr('Message trop imbriqué : illisible')) from None


def cap_total(parts, limit: int) -> list:
    """Les textes `parts` coupés pour ne pas dépasser `limit` caractères en tout (HTML à analyser : plafond total,
    pas par partie, contre un message à des dizaines de parties HTML)."""
    out = []
    for p in parts:
        if limit <= 0:
            break
        out.append(p[:limit])
        limit -= len(out[-1])
    return out


def _read(raw: bytes) -> MailRequest:
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    name, addr = parseaddr(_header(msg, 'from'))
    req = MailRequest(subject=re.sub(r'\s+', ' ', _header(msg, 'subject')).strip()[:300],
                      sender_name=name.strip()[:120], sender=addr.strip().lower()[:200],
                      message_id=_header(msg, 'message-id').strip()[:300])
    try:                                                 # à l'heure du poste (le fuseau de l'expéditeur : non)
        req.date = parsedate_to_datetime(_header(msg, 'date')).astimezone().strftime('%d/%m/%Y %H:%M')
    except (TypeError, ValueError, IndexError, OverflowError, OSError):
        req.date = ''
    plain, html, used, total = [], [], set(), 0
    for part in msg.walk():
        if _is_attachment(part):
            if len(req.attachments) >= MAX_PARTS:
                req.skipped += 1
                continue
            att = _attachment(part, used, total)
            total += len(att.data)
            req.attachments.append(att)
        elif not part.is_multipart() and part.get_content_type() == 'text/plain':
            plain.append(_part_text(part))
        elif not part.is_multipart() and part.get_content_type() == 'text/html':
            html.append(_part_text(part))
    text = '\n\n'.join(t.strip() for t in plain if t.strip()) or \
        '\n\n'.join(html_text(h) for h in cap_total(html, MAX_TEXT * 4))
    req.text = text.replace('\r\n', '\n')[:MAX_TEXT]
    return req


# --- pièces jointes écrites -------------------------------------------------------------------------------------
def mark_internet(path) -> bool:
    """La marque « venu d'Internet » de Windows (flux `Zone.Identifier`, zone 3) sur `path` ; faux ailleurs ou si le
    disque ne la prend pas (FAT, partage)."""
    if os.name != 'nt':
        return False
    try:
        with open(str(path) + ':Zone.Identifier', 'w', encoding='ascii', newline='\r\n') as f:
            f.write('[ZoneTransfer]\nZoneId=3\n')
        return True
    except OSError:
        return False


def extract(req: MailRequest, folder, names=None) -> tuple:
    """Les pièces permises de `req` (seulement celles de `names` s'il est donné : noms nettoyés) écrites dans
    `folder` (créé), jamais un fichier écrasé ; aucune n'est ouverte. Rend (chemins écrits {nom : chemin},
    erreurs « nom : raison »)."""
    d = pathlib.Path(folder)
    want = None if names is None else {str(n) for n in names}
    todo = [a for a in req.attachments if a.ok and (want is None or a.name in want)]
    written, errors = {}, []
    if not todo:
        return written, errors
    d.mkdir(parents=True, exist_ok=True)
    base = os.path.realpath(d)
    for a in todo:
        p = free_path(d, a.name)
        if os.path.dirname(os.path.realpath(p)) != base:          # jamais hors du dossier choisi
            errors.append(f'{a.name} : ' + tr('nom refusé'))
            continue
        try:
            with open(p, 'xb') as f:
                f.write(a.data)
        except OSError as ex:
            errors.append(f'{a.name} : {ex.strerror or ex}')
            continue
        mark_internet(p)
        written[a.name] = str(p)
    return written, errors


# --- indices relevés dans le texte ------------------------------------------------------------------------------
NUM = r'(\d{1,5}(?:[.,]\d{1,3})?)'
UNIT = r'(?:(mm|cm|m)(?![a-zà-ÿ]))'                     # suivi de « ? » : unité facultative
_DIMS = re.compile(rf'(?<![\w.,]){NUM}\s*{UNIT}?\s*(?:[x×X*]|sur)\s*{NUM}\s*{UNIT}?'
                   rf'(?:\s*(?:[x×X*])\s*{NUM}\s*{UNIT}?)?', re.I)
_DIAM = re.compile(rf'(?:Ø|ø|⌀|(?<![a-zà-ÿ])diam(?:[èe]tre|\.)?)\s*:?\s*(?:de\s+)?{NUM}\s*{UNIT}?', re.I)
_THICK = re.compile(rf'(?<![a-zà-ÿ])(?:[ée]paisseur|[ée]p\.?)\s*(?:de\s+)?:?\s*{NUM}\s*(mm)?', re.I)
WORDS = {'un': 1, 'une': 1, 'deux': 2, 'trois': 3, 'quatre': 4, 'cinq': 5, 'six': 6, 'sept': 7, 'huit': 8,
         'neuf': 9, 'dix': 10, 'douze': 12, 'quinze': 15, 'vingt': 20, 'trente': 30, 'cinquante': 50, 'cent': 100}
_COUNTED = (r'pi[èe]ces?|pcs?|pces?|ex(?:emplaires?|\.)?|unit[ée]s?|plaques?|plaquettes?|[ée]tiquettes?|badges?'
            r'|panneaux?|copies?|gravures?|pi[èe]ce')
_QTY = re.compile(rf'(?<![a-zà-ÿ])(?:quantit[ée]s?|qt[ée]|qty|nombre|nb)\s*(?:souhait[ée]e?|demand[ée]e?)?'
                  rf'\s*[:=]?\s*(\d{{1,6}})|(?<![\w.,])(\d{{1,6}}|{"|".join(WORDS)})\s+(?:{_COUNTED})\b'
                  rf'(?!\s+joint)', re.I)                # « pièce(s) jointe(s) » : pas une quantité
_DELAYS = (re.compile(r'(?:pour le|avant le|d[\'’]ici le|au plus tard le|livr[ée]e?s? le|livraison le)\s+'
                      r'(\d{1,2}[/.-]\d{1,2}(?:[/.-]\d{2,4})?)', re.I),
           re.compile(r'sous\s+(\d{1,3})\s*(h\b|heures?|jours?(?:\s+ouvr[ée]s)?|j\b|semaines?)', re.I),
           re.compile(r'semaine\s+(\d{1,2})\b', re.I),
           re.compile(r'\b(urgent|urgence|express|au plus vite|asap|d[èe]s que possible)\b', re.I))
_REF = re.compile(r'(?<![a-zà-ÿ])(?:r[ée]f(?:[ée]rence)?\.?|n°\s*de\s*commande|bon de commande|commande|cde)\s*'
                  r'(?:n[°ºo]\.?\s*)?[:#]?\s*([A-Za-z0-9][A-Za-z0-9_/.-]{1,30})', re.I)
#: matières reconnues : (nom écrit, motif) ; la première citée dans le texte l'emporte
MATERIALS = (('Inox', r'inox(?:ydable)?|acier inoxydable'), ('Laiton', r'laiton'),
             ('Aluminium', r'alu(?:minium)?(?![a-zà-ÿ])'), ('Composite aluminium', r'dibond|composite alu'),
             ('Acier', r'acier'), ('Cuivre', r'cuivre'), ('Bronze', r'bronze'),
             ('PMMA', r'plexi(?:glas|glass)?|pmma|altuglas|acrylique'), ('Stratifié', r'stratifi[ée]|gravoply'),
             ('Polycarbonate', r'polycarbonate'), ('PVC', r'pvc'), ('Bois', r'bois|ch[êe]ne|h[êe]tre|noyer|mdf'),
             ('Verre', r'verre'), ('Cuir', r'cuir'), ('Plastique', r'plastique'))
_MATS = [(n, re.compile(rf'(?<![a-zà-ÿ])(?:{m})(?![a-zà-ÿ])', re.I)) for n, m in MATERIALS]
#: début d'une citation (réponse ou transfert) : les indices viennent d'abord du texte d'avant
_QUOTE = re.compile(r'^(?:>|-{2,}\s*(?:original message|message d.origine|courriel original|forwarded message|'
                    r'message transf[ée]r[ée])|le .{4,120} a [ée]crit\s*:|on .{4,120} wrote\s*:|de\s*:.+\n'
                    r'(?:envoy[ée]|date)\s*:)', re.I | re.M)


def _mm(v: str, unit: str | None) -> float:
    x = float(v.replace(',', '.'))
    return x * {'cm': 10.0, 'm': 1000.0}.get((unit or 'mm').lower(), 1.0)


def strip_quoted(text: str) -> str:
    """Le texte avant la première citation (« Le … a écrit : », « De : … Envoyé : », lignes « > »)."""
    m = _QUOTE.search(text or '')
    return (text or '')[:m.start()] if m else (text or '')


def _scan(text: str, ignore=()) -> Hints:
    h = Hints()
    dims_qty = 0                                         # « 2 x 100 x 50 mm » : 2 pièces de 100 × 50 ?
    for m in _DIMS.finditer(text):
        if 'sur' in m.group(0).lower() and not (m.group(2) or m.group(4)):
            continue                                     # « 5 sur 7 » : une note, pas des dimensions
        unit = m.group(6) or m.group(4) or m.group(2)                   # la dernière unité écrite vaut pour toutes
        try:
            w, ht = _mm(m.group(1), m.group(2) or unit), _mm(m.group(3), m.group(4) or unit)
            third = _mm(m.group(5), m.group(6) or unit) if m.group(5) else 0.0
        except ValueError:
            continue
        counted = bool(m.group(5)) and m.group(1).isdigit() and int(m.group(1)) < 10 and not m.group(2) \
            and min(ht, third) >= 10
        if counted:                                      # un petit entier devant deux cotes : une quantité, à relire
            dims_qty = dims_qty or int(m.group(1))
            w, ht, third = ht, third, 0.0
            h.doubtful = True
        if 0.5 <= w <= 5000 and 0.5 <= ht <= 5000 and (w, ht) not in h.dims:
            h.dims.append((w, ht))
            if third and not h.thickness:
                h.thickness = third if 0 < third <= 50 else 0.0
    if len(h.dims) > 1:                                  # plusieurs tailles citées : laquelle ? à relire
        h.doubtful = True
    m = _DIAM.search(text)
    if m:
        d = _mm(m.group(1), m.group(2))
        h.diameter = d if 0.5 <= d <= 5000 else 0.0
    m = _THICK.search(text)
    if m:
        t = _mm(m.group(1), 'mm')
        h.thickness = t if 0 < t <= 50 else h.thickness
    sure, words = 0, 0                                   # « quantité : n » ou « n plaques » d'abord ; « une plaque »
    for m in _QTY.finditer(text):                        # (en lettres) seulement à défaut
        v = m.group(1) or m.group(2)
        if v.isdigit():
            sure = int(v)
            break
        words = words or WORDS.get(v.lower(), 0)
    h.quantity = sure or dims_qty or words
    for rx in _DELAYS:
        m = rx.search(text)
        if m:
            h.delay = re.sub(r'\s+', ' ', m.group(0)).strip().lower()
            break
    for m in _REF.finditer(text):
        v = m.group(1).rstrip('./-')
        if _ref_ok(v):                                   # ni « commande 50 », ni « réf. 2026 », ni une date (12/12)
            h.reference = v
            break
    found = [(m.start(), -len(m.group(0)), n) for n, rx in _MATS for m in [rx.search(text)] if m]
    h.material = min(found)[2] if found else ''
    h.products = products(plain(text, ignore, signature=False))      # ni signature ni pied de page légal
    h.others = other_infos(plain(text, ignore), h.reference)
    return h


def hints(text: str, ignore=()) -> Hints:
    """Indices de la demande, par règles simples : d'abord dans le texte propre au message (avant toute citation),
    puis, pour ce qui manque, dans le message entier s'il est transféré (« TR: », « Message transféré » : il porte la
    demande dans sa citation). Une réponse : jamais dans sa citation (lignes « > », « Le … a écrit : », « De : …
    Envoyé : »), qui porte le mail d'avant, souvent celui de l'atelier (12/12). `ignore` : les coordonnées de
    l'atelier (`atelier`), jamais relevées."""
    own = _scan(strip_quoted(text), ignore)
    if not forwarded(text):
        return own
    full = _scan(unquoted(text), ignore)
    for k in ('quantity', 'diameter', 'thickness', 'material', 'delay', 'reference', 'products', 'others'):
        if not getattr(own, k):
            setattr(own, k, getattr(full, k))
    if not own.dims:
        own.dims, own.doubtful = full.dims, full.doubtful
    return own


# --- réf(s) produit, autres infos, identité, formulaire prérempli (12/12) ----------------------------------------
#: un message transféré : objet « TR: » / « Fwd: » (le texte passé à `hints` commence par l'objet), ou la marque du
#: transfert dans le texte
_FWD = re.compile(r'^\s*(?:(?:re|aw)\s*:\s*)*(?:tr|fw|fwd|wg)\s*:|message transf[ée]r[ée]|forwarded message|'
                  r'courriel transf[ée]r[ée]', re.I)
#: une ligne de mentions légales (pied de page) : jamais une réf. produit ni une autre info
_LEGAL = re.compile(r'(?<![a-zà-ÿ])(?:siret|siren|rcs|ape|naf|iban|bic|swift|tva intra\w*|n°[ \t]*(?:de[ \t]*)?tva|'
                    r'capital (?:social )?de|code (?:de commerce|de la consommation|civil|g[ée]n[ée]ral)|'
                    r'p[ée]nalit[ée]s? de retard|indemnit[ée] forfaitaire|conditions g[ée]n[ée]rales|'
                    r'mentions l[ée]gales|loi n°|art(?:icle|\.)[ \t]*[LRD]\.?[ \t]?\d)(?![a-zà-ÿ])', re.I)
_SIG = re.compile(r'^--[ \t]*$', re.M)                   # début d'une signature
#: le mot qui annonce une réf. produit (pas « commande » : le n° de la demande, relevé à part dans `reference` ;
#: « article » seulement suivi de « n° », « : » ou « # » ; jamais « art. » : un article de loi)
_PROD = re.compile(r'(?<![a-zà-ÿ])(?:r[ée]f(?:[ée]rence)?s?\.?|articles?(?=[ \t]*(?:n[°ºo]|[:#]))|'
                   r'code[ \t]+(?:article|produit)|mod[èe]les?|produits?)[ \t]*(?:(?:produits?|clients?)[ \t]*)?'
                   r'(?:n[°ºo]\.?[ \t]*)?[:#]?[ \t]*', re.I)
_PTOK = re.compile(r'[A-Za-z0-9][A-Za-z0-9_/.-]{1,30}')
_PSEP = re.compile(r'[ \t]*(?:[,;+&]|(?<![a-zà-ÿ])et(?![a-zà-ÿ]))[ \t]*', re.I)
#: pas une réf. : des dimensions (« 100x50 », « 30mm »), une date, une année seule, un article de code (« L.441-10 »)
_NOT_REF = re.compile(r'^\d+(?:[.,]\d+)?(?:[x×*]\d|mm|cm)|^\d{1,2}[/.-]\d{1,2}(?:[/.-]\d{2,4})?$|^(?:19|20)\d\d$|'
                      r'^[LRD]\.\d|^L\d{3}-\d', re.I)
_LAW = re.compile(r'[ \t]+(?:du|de la|des)[ \t]+(?:code|loi|cgi|d[ée]cret)', re.I)   # « 1234-5 du code civil »
MAX_PRODUCTS = 12
_PHONE = re.compile(r'(?<![\d+])(?:\+33[ .]?(?:\(0\)[ .]?)?|0)[1-9](?:[ .-]?\d{2}){4}(?!\d)')
_COLORS = (r'(?:noire?s?|blanc(?:he)?s?|rouges?|bleue?s?|verte?s?|jaunes?|gris(?:es?)?|dor[ée]e?s?|argent[ée]?e?s?|'
           r'or|marron|orange|violet(?:te)?s?|roses?|beiges?|bordeaux|anthracite|cuivr[ée]e?s?|RAL[ \t]*\d{4}|'
           r'pantone[ \t]*[\w-]+)')
#: une couleur : après « Couleur : » (libellé), ou un nom de couleur reconnu juste après le mot
_COLOR = re.compile(rf'(?<![a-zà-ÿ])(?:couleurs?|teintes?|coloris)(?:[ \t]*:[ \t]*([^\n.;,]{{2,40}})|'
                    rf'[ \t]+(?:en[ \t]+)?({_COLORS})(?![a-zà-ÿ]))', re.I)
_FINISH_LABEL = re.compile(r'(?<![a-zà-ÿ])(?:finitions?|aspect)[ \t]*:[ \t]*([^\n.;,]{2,40})', re.I)
#: une finition sans libellé : des mots sans autre sens (« mat » seulement après « finition » ou « aspect »)
_FINISH = re.compile(r'(?<![a-zà-ÿ])(bross[ée]e?s?|polie?s?|satin[ée]e?s?|anodis[ée]e?s?|vernie?s?|laqu[ée]e?s?|'
                     r'miroir|(?<=finition )mate?s?|(?<=aspect )mate?s?)(?![a-zà-ÿ-])', re.I)
_FIX_LABEL = re.compile(r'(?<![a-zà-ÿ])fixations?[ \t]*:[ \t]*([^\n.;,]{2,40})', re.I)
#: une fixation sans libellé (« vis » : pas dans « vis-à-vis »)
_FIX = re.compile(r'(?<![a-zà-ÿ])(adh[ée]sif|double[- ]face|entretoises?|(?<![àa] )(?<![àa]-)vis'
                  r'(?![ \t-]*[àa][ \t-]*vis)|per[çc]ages?|trous? de fixation|aimant[ée]?e?s?|rivets?|'
                  r'pattes? de fixation)(?![a-zà-ÿ-])', re.I)
#: une police : après « Police : », ou un nom qui commence par une majuscule (« police Arial », pas « police
#: d'assurance »)
_FONT = re.compile(r'(?<![A-Za-zÀ-ÿ])(?:[Pp]olice|[Tt]ypo(?:graphie)?)(?:[ \t]*:[ \t]*([^\n.;,]{2,40})|'
                   r'[ \t]+(?:de caract[èe]res[ \t]+)?([A-Z][^\n.;,]{1,39}))')
_ORDER = re.compile(r'(?<![a-zà-ÿ])(?:n°[ \t]*de[ \t]*commande|bon de commande|commande|cde)[ \t]*'
                    r'(?:n[°ºo]\.?[ \t]*)?[:#]?[ \t]*([A-Za-z0-9][A-Za-z0-9_/.-]{2,30})', re.I)


def forwarded(text: str) -> bool:
    """Un message transféré (sa citation porte la demande), pas une réponse."""
    return bool(_FWD.search(text or ''))


def unquoted(text: str) -> str:
    """Le texte sans ses lignes citées « > »."""
    return '\n'.join(ln for ln in (text or '').split('\n') if not ln.lstrip().startswith('>'))


def _digits(s: str) -> str:
    return re.sub(r'\D', '', s)[-9:]                     # « +33 (0)5 … » et « 05 … » : les mêmes 9 chiffres


def plain(text: str, ignore=(), signature: bool = True) -> str:
    """Le texte sans ses lignes de mentions légales (SIRET, IBAN, pénalités de retard…), sans les lignes qui portent
    les coordonnées de l'atelier (`ignore` : un de ses numéros de téléphone, une de ses lignes entière) ; sans la
    signature (après « -- ») si `signature` est faux."""
    t = text or ''
    if not signature:
        m = _SIG.search(t)
        t = t[:m.start()] if m else t
    phones = {_digits(m.group(0)) for s in ignore or () for m in _PHONE.finditer(str(s or ''))}
    lines = {fold(x) for s in ignore or () for x in str(s or '').splitlines() if len(fold(x)) >= 6}
    keep = []
    for ln in t.split('\n'):
        if _LEGAL.search(ln) or (lines and fold(ln) in lines):
            continue
        if phones and any(_digits(m.group(0)) in phones for m in _PHONE.finditer(ln)):
            continue
        keep.append(ln)
    return '\n'.join(keep)


def atelier(settings=None) -> list:
    """Les coordonnées de l'atelier, jamais relevées dans une demande (12/12) : F10 › BAT (en-tête : entreprise,
    établi par) et l'en-tête de la page du devis."""
    if settings is None:
        return []
    out = [str(settings.value(k, '') or '') for k in ('bat/company', 'bat/author')]
    try:
        from . import quote_page
        out.append(str(quote_page.saved_layout(settings).company or ''))
    except Exception:                                    # noqa: BLE001 — réglages illisibles : sans
        pass
    return [x for x in out if x.strip()]


def _ref_ok(v: str) -> bool:
    return any(c.isdigit() for c in v) and len(v) >= 3 and not (v.isdigit() and len(v) < 4) \
        and not _NOT_REF.match(v)


def products(text: str) -> list:
    """Les réf(s) produit citées (« Réf. PL-1001 », « article n° 4521-B, 4522-B et 4523-B », « code produit :
    X12 ») : une suite de codes après le mot qui les annonce, sur la même ligne ; au plus `MAX_PRODUCTS`, sans
    doublon ; ni une année seule, ni un article de code ou de loi (« L.441-10 », « 1234-5 du code civil »)."""
    t, out = text or '', []
    for m in _PROD.finditer(t):
        pos = m.end()
        while len(out) < MAX_PRODUCTS:
            k = _PTOK.match(t, pos)
            if not k:
                break
            v = k.group(0).rstrip('./-')
            if not _ref_ok(v) or _LAW.match(t, k.end()):
                break
            if v not in out:
                out.append(v)
            sep = _PSEP.match(t, k.end())
            if not sep:
                break
            pos = sep.end()
    return out


def _uniq(values) -> list:
    out = []
    for v in values:
        v = re.sub(r'\s+', ' ', v).strip().lower()
        if v and v not in out:
            out.append(v)
    return out


def other_infos(text: str, reference: str = '') -> str:
    """Les autres infos relevées, « Libellé : valeur » une par ligne (téléphone, couleur, finition, fixation,
    police, n° de commande s'il n'est pas déjà la référence) ; '' si rien n'est trouvé. À relire : jamais sûr."""
    t, lines = text or '', []
    m = _PHONE.search(t)
    if m:
        lines.append(tr('Téléphone : {0}').format(m.group(0).strip()))
    m = _COLOR.search(t)
    if m and (m.group(1) or m.group(2) or '').strip():
        lines.append(tr('Couleur : {0}').format((m.group(1) or m.group(2)).strip()))
    m = _FINISH_LABEL.search(t)
    fin = [m.group(1).strip()] if m and m.group(1).strip() else _uniq(x.group(1) for x in _FINISH.finditer(t))
    if fin:
        lines.append(tr('Finition : {0}').format(', '.join(fin[:3])))
    m = _FIX_LABEL.search(t)
    fix = [m.group(1).strip()] if m and m.group(1).strip() else _uniq(x.group(1) for x in _FIX.finditer(t))
    if fix:
        lines.append(tr('Fixation : {0}').format(', '.join(fix[:4])))
    m = _FONT.search(t)
    if m and (m.group(1) or m.group(2) or '').strip():
        lines.append(tr('Police : {0}').format((m.group(1) or m.group(2)).strip()))
    m = _ORDER.search(t)
    if m:
        v = m.group(1).rstrip('./-')
        if any(c.isdigit() for c in v) and v != reference:
            lines.append(tr('N° de commande : {0}').format(v))
    return '\n'.join(lines)


def split_refs(text: str) -> list:
    """Les réf(s) d'un champ tapé (« A1, A2 ; A3 ») : sans vide ni doublon."""
    out = []
    for v in re.split(r'[,;\n]+', str(text or '')):
        v = v.strip()
        if v and v not in out:
            out.append(v)
    return out


def identity(req: MailRequest) -> str:
    """L'identité du message pour le journal des demandes (`io.mail_log`) : son Message-ID (le même, qu'il vienne
    d'un .eml, d'un glisser ou d'une boîte MailCraft), sinon l'empreinte de son contenu ; '' sans l'un ni l'autre."""
    mid = str(req.message_id or '').strip().strip('<>').strip().lower()
    if mid:
        return 'mid:' + mid
    return 'sha:' + req.digest if req.digest else ''


def prefill(req: MailRequest, clients=(), ignore=()) -> dict:
    """Le formulaire prérempli d'une demande, sans fenêtre (le même que celui de « BAT depuis un mail… ») : chaque
    champ vide (`''`, 0, []) si rien n'est trouvé ; `client` seulement s'il est sûr (sinon `suggestion`) ; `ignore` :
    les coordonnées de l'atelier (`atelier(settings)`), jamais relevées."""
    h = hints(req.subject + '\n' + req.text, ignore)
    name, sure = client_guess(req.sender, req.sender_name, [c for c in clients or () if isinstance(c, dict)])
    w, ht = h.dims[0] if h.dims else (h.diameter, h.diameter)
    return {'client': name if sure else '', 'suggestion': '' if sure else name, 'references': list(h.products),
            'reference': h.reference, 'designation': clean_subject(req.subject), 'matiere': h.material,
            'quantite': h.quantity, 'largeur': w, 'hauteur': ht, 'epaisseur': h.thickness, 'delai': h.delay,
            'autres': h.others, 'corps': req.text, 'empreinte': identity(req)}


# --- client du carnet -------------------------------------------------------------------------------------------
_ADDR = re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+')


def fold(s: str) -> str:
    """Sans casse, sans accents, lettres et chiffres seuls (« Durand-Gravure » → « durandgravure »)."""
    s = unicodedata.normalize('NFD', str(s or '').lower())
    return ''.join(c for c in s if c.isalnum() and not unicodedata.combining(c))


def client_addresses(client: dict) -> set:
    """Les adresses de courriel écrites dans une fiche du carnet (tout champ texte : courriel, adresse…)."""
    out = set()
    for k, v in client.items():
        if k not in ('logo', 'dos') and isinstance(v, str):
            out.update(a.lower() for a in _ADDR.findall(v))
    return out


def words(s: str) -> list:
    """Les mots repliés (`fold`) de `s` : « Société Lambda » → ['societe', 'lambda']."""
    return [w for w in (fold(x) for x in re.split(r'[\W_]+', str(s or ''))) if w]


def _within(part: list, whole: list) -> bool:
    """Les mots `part` (au moins un mot de 3 lettres ou plus) se suivent dans `whole` : des mots entiers, jamais une
    sous-chaîne (« Martin » n'est pas dans « Martine Dupont »)."""
    n = len(part)
    return bool(part) and any(len(w) >= 3 for w in part) and \
        any(whole[i:i + n] == part for i in range(len(whole) - n + 1))


def client_guess(sender: str, sender_name: str, clients: list) -> tuple:
    """(nom du client du carnet qui a écrit, sûr ?) ; ('', False) sans piste. Sûr : son adresse écrite dans la
    fiche, sinon même domaine (pas une messagerie publique, `WEBMAIL`) que l'une de ses adresses. Suggestion
    seulement (jamais choisie d'office) : le nom du client en mots entiers dans le domaine (ou le domaine dans son
    nom), sinon dans le nom affiché de l'expéditeur — un nom affiché ou un domaine générique ne prouvent rien.
    Plusieurs clients au même niveau : aucun. L'expéditeur d'un mail n'est pas authentifié, et un « TR: » interne
    porte le domaine du collègue qui transfère : tout reste relu."""
    addr = str(sender or '').strip().lower()
    dom = addr.rpartition('@')[2] if '@' in addr else ''
    named = [c for c in clients if isinstance(c, dict) and str(c.get('nom') or '').strip()]
    tests = [(True, lambda c: addr and addr in client_addresses(c))]
    if dom and dom not in WEBMAIL:
        label = dom.rsplit('.', 1)[0].split('.')[-1]
        lw = words(label)
        tests.append((True, lambda c: any(a.endswith('@' + dom) for a in client_addresses(c))))
        tests.append((False, lambda c: _within(words(c['nom']), lw) or _within(lw, words(c['nom']))
                      or (len(fold(label)) >= 4 and fold(label) == fold(c['nom']))))
    who = words(sender_name)
    tests.append((False, lambda c: _within(words(c['nom']), who)))
    for sure, t in tests:
        names = {str(c['nom']) for c in named if t(c)}
        if len(names) == 1:
            return next(iter(names)), sure
        if names:                                        # plusieurs à ce niveau : pas de devinette
            return '', False
    return '', False


def match_client(sender: str, sender_name: str, clients: list) -> str:
    """Le client sûr (`client_guess`), ou ''."""
    name, sure = client_guess(sender, sender_name, clients)
    return name if sure else ''


# --- brouillon --------------------------------------------------------------------------------------------------
def clean_subject(subject: str) -> str:
    """L'objet sans « RE: », « TR: », « Fwd: »… répétés."""
    s = re.sub(r'^\s*(?:(?:re|tr|fw|fwd|aw|wg|réf)\s*(?:\[\d+\])?\s*:\s*)+', '', str(subject or ''), flags=re.I)
    return s.strip()[:120]


def dims_text(dims) -> str:
    def n(v):
        return f'{v:g}'.replace('.', ',')
    return ' ; '.join(f'{n(w)} × {n(h)} mm' for w, h in dims)


def summary(req: MailRequest, h: Hints) -> str:
    """Le résumé de la demande (commentaires du document) : d'où elle vient (le nom affiché, sinon le domaine :
    jamais l'adresse) et ce qui a été relevé."""
    who = req.sender_name or req.sender.rpartition('@')[2]
    lines = [tr('Demande reçue le {0} de {1} : « {2} »').format(req.date or '?', who or '?', req.subject)]
    if h.quantity:
        lines.append(tr('Quantité : {0}').format(h.quantity))
    if h.dims:
        lines.append(tr('Dimensions : {0}').format(dims_text(h.dims)))
    if h.diameter:
        lines.append(tr('Diamètre : {0} mm').format(f'{h.diameter:g}'.replace('.', ',')))
    if h.thickness:
        lines.append(tr('Épaisseur : {0} mm').format(f'{h.thickness:g}'.replace('.', ',')))
    if h.material:
        lines.append(tr('Matière : {0}').format(h.material))
    if h.delay:
        lines.append(tr('Délai demandé : {0}').format(h.delay))
    if h.products:
        lines.append(tr('Réf(s) produit : {0}').format(', '.join(h.products)))
    names = [a.name for a in req.attachments]
    if names:
        lines.append(tr('Pièces jointes : {0}').format(', '.join(names)))
    return '\n'.join(lines)


def record(req: MailRequest, h: Hints, files=()) -> dict:
    """La demande gardée dans le dessin (`doc.extra[DOC_KEY]`), pour un devis ou un plugin : jamais le texte entier
    du message ni ses pièces (seulement leurs noms)."""
    return {'version': 1, 'fichier': req.name or pathlib.Path(req.path).name, 'sujet': req.subject,
            'de': req.sender_name,
            'adresse': req.sender, 'date': req.date, 'quantite': h.quantity,
            'dimensions': [[w, ht] for w, ht in h.dims], 'diametre': h.diameter, 'epaisseur': h.thickness,
            'matiere': h.material, 'delai': h.delay, 'reference': h.reference,
            'pieces': [a.name for a in req.attachments], 'extraites': list(files),
            'references': list(h.products), 'autres': h.others, 'empreinte': identity(req)}
