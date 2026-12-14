"""Thunderbird et Outlook comme MailCraft (demande du 14/12 : « compatibilité thunderbird outlook idem mailcraft ») :

* **détection**, en lecture seule, des messageries installées sur le poste (`find`, `detect`) : le programme réglé
  dans F10 › BAT, sinon la clé « App Paths » de Windows (lue, jamais écrite), sinon les dossiers d'installation
  habituels et le PATH ;
* **nouveau message prérempli** (`compose`), le pendant de « Ouvrir dans MailCraft » : destinataire, objet, texte
  standard du devis et du BAT, pièces jointes ; l'utilisateur le relit et clique lui-même sur Envoyer, rien n'est
  envoyé d'ici. Par les lignes de commande documentées de chaque messagerie :
  - Thunderbird : `thunderbird.exe -compose "to='…',subject='…',message='<fichier du texte>',format=2,
    attachment='file:///…,file:///…'"` (le texte passe par un fichier : ni guillemet ni longueur de ligne de
    commande à craindre ; les pièces en adresses file:/// où virgules et apostrophes sont échappées) ;
  - Outlook classique : `OUTLOOK.EXE /eml <message.eml>` — le .eml de « Répondre par mail » (`build_eml`, marqué
    `X-Unsent` : Outlook l'ouvre en nouveau message à envoyer, accents, fil d'origine, catégories et toutes les
    pièces compris) ; au choix (F10 › BAT) `OUTLOOK.EXE /c ipm.note /m "adresse?subject=…&body=…" /a <pièce>`
    quand il n'y a qu'une pièce et que la ligne reste courte, sinon le .eml ;
* **boîtes de Thunderbird** (`thunderbird_boxes`) : les dossiers de courrier des profils (fichiers mbox avec leur
  index « .msf »), listés sans être ouverts, pour « Demande depuis Thunderbird… » (lus ensuite comme toute .mbox,
  `io.mailcraft.mbox_*`, sans rien y écrire) ; `box_kind` dit d'où vient une boîte (journal des demandes).

Sûreté : aucun envoi, aucune connexion, aucun profil écrit ; le programme est lancé sans interpréteur de commandes
(liste d'arguments), sans attendre, avec l'environnement sans secrets de `io.mailcraft.clean_env` ; les fichiers
écrits (texte du message, .eml) vont dans un dossier de travail de VectorDrive sous le Temp de Windows
(`work_dir`), retirés après `KEEP_DAYS` jours. `LAUNCH` et `REGISTRY` sont remplaçables : les essais lancent un faux
programme et ne lisent jamais le vrai registre (`VECTORDRIVE_MAIL_CLIENTS=0` : ni registre, ni lancement réel).
"""
from __future__ import annotations

import configparser
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote

from ..i18n import tr
from . import mailcraft as MC
from . import mail_request as MR

THUNDERBIRD, OUTLOOK = 'thunderbird', 'outlook'
#: les messageries reconnues : (clé, nom montré)
CLIENTS = ((THUNDERBIRD, 'Thunderbird'), (OUTLOOK, 'Outlook'))
NAMES = dict(CLIENTS)
#: nom du programme de chaque messagerie
EXE = {THUNDERBIRD: 'thunderbird.exe' if sys.platform == 'win32' else 'thunderbird', OUTLOOK: 'OUTLOOK.EXE'}
#: le réglage F10 › BAT qui donne le programme (vide : cherché)
SETTING = {THUNDERBIRD: 'bat/thunderbird', OUTLOOK: 'bat/outlook'}
#: façon d'ouvrir le message dans Outlook (F10 › BAT) : le .eml, ou la ligne /m + /a
OUTLOOK_MODE = 'bat/outlook_mode'
#: longueur au plus de l'adresse « mailto » passée à Outlook par /m (au-delà : le .eml)
MAX_MAILTO = 1800
#: dossier de travail : sous-dossier du Temp de Windows ; ses dossiers plus vieux que KEEP_DAYS sont retirés
WORK_NAME = 'vectordrive_messagerie'
KEEP_DAYS = 7
#: dossiers de courrier de Thunderbird relevés au plus, et profondeur de dossiers parcourue
MAX_BOXES = 400
MAX_DEPTH = 8
#: fichiers d'un profil de Thunderbird qui ne sont jamais des dossiers de courrier
NOT_BOX = ('.msf', '.dat', '.json', '.sqlite', '.html', '.htm', '.js', '.txt', '.mab', '.wdseml', '.tmp')
#: VECTORDRIVE_MAIL_CLIENTS=0 (les essais) : ni registre lu, ni messagerie réelle lancée
ENV_OFF = 'VECTORDRIVE_MAIL_CLIENTS'


class ClientError(RuntimeError):
    """La messagerie introuvable, ou qui ne se lance pas : rien n'a été ouvert (le .eml est proposé à la place)."""


def _off() -> bool:
    return os.environ.get(ENV_OFF) == '0'


# --- détection ---------------------------------------------------------------------------------------------------
def candidates(kind: str, env=None) -> list:
    """Où chercher le programme de la messagerie `kind` : dossiers d'installation habituels, puis le PATH."""
    env = os.environ if env is None else env
    out = []
    bases = [env.get(v) for v in ('ProgramFiles', 'ProgramW6432', 'ProgramFiles(x86)')]
    bases = [pathlib.Path(b) for i, b in enumerate(bases) if b and b not in bases[:i]]
    if kind == THUNDERBIRD:
        out += [b / 'Mozilla Thunderbird' / EXE[kind] for b in bases]
        if env.get('LOCALAPPDATA'):
            out.append(pathlib.Path(env['LOCALAPPDATA']) / 'Mozilla Thunderbird' / EXE[kind])
    elif kind == OUTLOOK:
        for b in bases:
            for sub in ('root/Office16', 'Office16', 'root/Office15', 'Office15'):
                out.append(b / 'Microsoft Office' / sub / EXE[kind])
    found = shutil.which(EXE[kind]) or (shutil.which('thunderbird') if kind == THUNDERBIRD else None)
    if found:
        out.append(pathlib.Path(found))
    return out


def registry_path(kind: str) -> str:
    """Le programme que Windows connaît pour `kind` (clé « App Paths », utilisateur puis machine), lu sans rien
    écrire ; '' : inconnu, hors de Windows, ou registre fermé aux essais (`ENV_OFF`)."""
    if sys.platform != 'win32' or _off() or kind not in EXE:
        return ''
    import winreg
    sub = 'SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\App Paths\\' + EXE[kind]
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, sub, 0, winreg.KEY_READ) as key:
                got = str(winreg.QueryValueEx(key, '')[0] or '').strip().strip('"')
        except OSError:
            continue
        if got:
            return os.path.expandvars(got)
    return ''


#: lecteur du registre (remplaçable : les essais posent le leur)
REGISTRY = registry_path


def find(kind: str, path: str = '', *, look=None, reg=None) -> str:
    """Le programme de la messagerie `kind` : `path` s'il existe (réglage F10 › BAT), sinon celui du registre, sinon
    le premier trouvé (`look(kind)` : `candidates` d'office) ; '' : introuvable."""
    if path and pathlib.Path(path).is_file():
        return str(path)
    got = (reg or REGISTRY)(kind)
    if got and pathlib.Path(got).is_file():
        return got
    return next((str(p) for p in (look or candidates)(kind) if p.is_file()), '')


def detect(paths=None, *, look=None, reg=None) -> dict:
    """{clé : programme ('' : introuvable)} de chaque messagerie de `CLIENTS` ; `paths` : {clé : programme réglé
    dans F10 › BAT}."""
    paths = paths or {}
    return {kind: find(kind, str(paths.get(kind) or ''), look=look, reg=reg) for kind, _name in CLIENTS}


# --- dossier de travail ------------------------------------------------------------------------------------------
def work_dir(base=None, now=None) -> pathlib.Path:
    """Un dossier neuf pour les fichiers d'un message (texte, .eml), que la messagerie lit après notre retour ;
    les dossiers de plus de `KEEP_DAYS` jours laissés par les fois d'avant sont retirés (les nôtres seulement)."""
    root = pathlib.Path(base) if base else pathlib.Path(tempfile.gettempdir()) / WORK_NAME
    root.mkdir(parents=True, exist_ok=True)
    limit = (time.time() if now is None else now) - KEEP_DAYS * 86400
    for old in root.glob('mail_*'):
        try:
            if old.is_dir() and old.stat().st_mtime < limit:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            continue
    return pathlib.Path(tempfile.mkdtemp(prefix='mail_', dir=str(root)))


# --- lignes de commande ------------------------------------------------------------------------------------------
def _one_line(s) -> str:
    """Une valeur sur une ligne, sans caractère de contrôle (un NUL venu d'un mail importé ferait échouer le
    lancement)."""
    return ' '.join(re.sub(r'[\x00-\x1f\x7f]', ' ', str(s or '')).split())


def file_uri(path) -> str:
    """L'adresse file: d'une pièce, que Thunderbird retrouve : le chemin tel quel (`os.path.abspath`, jamais
    `resolve` : un lecteur réseau monté, P:\\ ou T:\\, resterait sinon un chemin \\\\serveur\\… et l'adresse se
    perdrait) ; lecteur → file:///P:/… ; partage réseau \\\\serveur\\partage\\… → file://serveur/partage/… ; tout ce
    qui n'est ni lettre, ni chiffre, ni « /._-~ » est échappé (une virgule ou une apostrophe du nom ne coupe jamais la
    liste des pièces de Thunderbird)."""
    text = os.path.abspath(str(path))
    if sys.platform == 'win32' or re.match(r'^(?:[A-Za-z]:|\\\\)', text):
        text = text.replace('\\', '/')
    if text.startswith('//'):                            # partage réseau : serveur en hôte de l'adresse
        host, _, rest = text[2:].partition('/')
        return 'file://' + quote(host, safe='') + '/' + quote(rest, safe='/')
    m = re.match(r'^([A-Za-z]:)(.*)$', text)
    if m:                                                # lecteur, local ou réseau monté
        return 'file:///' + m.group(1) + quote(m.group(2) or '/', safe='/')
    return 'file://' + quote(text, safe='/')


def thunderbird_args(to: str, subject: str, text: str, files, folder) -> list:
    """Les arguments de `thunderbird -compose` : le texte écrit dans `folder/message.txt` (UTF-8), les pièces en
    adresses file:. Lève ClientError si une valeur ne peut pas passer (apostrophe dans l'adresse ou le dossier
    temporaire, compte « D'Amico ») : le .eml est alors proposé à la place."""
    to, subject = _one_line(to), _one_line(subject).replace("'", '’')    # l'apostrophe fermerait la valeur
    body = pathlib.Path(folder) / 'message.txt'
    if "'" in to or "'" in str(body):
        raise ClientError(tr('Thunderbird : une apostrophe dans l’adresse ou le dossier temporaire ne passe pas'))
    body.write_text(str(text or ''), encoding='utf-8')
    parts = ([f"to='{to}'"] if to else []) + [f"subject='{subject}'", f"message='{body}'", 'format=2']
    pieces = [file_uri(p) for p in files or ()]
    if pieces:
        parts.append("attachment='" + ','.join(pieces) + "'")
    return ['-compose', ','.join(parts)]


def mailto(to: str, subject: str, text: str) -> str:
    """L'adresse « mailto » de `/m` d'Outlook : destinataire, objet et texte échappés (aucun espace ni guillemet)."""
    return (quote(_one_line(to), safe='@.+-_,') + '?subject=' + quote(_one_line(subject), safe='')
            + '&body=' + quote(str(text or '').replace('\r\n', '\n').replace('\n', '\r\n'), safe=''))


def eml_name(subject: str) -> str:
    """Le nom du .eml d'Outlook, tiré de l'objet : barres obliques remplacées (« Devis 12/2024 » ne devient pas
    « 2024 »), assaini (`clean_name`), extension .eml toujours là."""
    stem = re.sub(r'[\\/]+', '-', _one_line(subject))[:80]
    name = MR.clean_name(stem + '.eml')
    return name if name.lower().endswith('.eml') and len(name) > 4 else 'message.eml'


def outlook_args(to: str, subject: str, text: str, files, folder, *, mode: str = 'eml', in_reply_to: str = '',
                 references: str = '', categories=()) -> tuple:
    """(arguments d'Outlook, voie) : `mode` 'ligne' et au plus une pièce et une ligne courte → `/c ipm.note /m
    mailto [/a pièce]` (voie 'ligne') ; sinon le .eml de « Répondre par mail » marqué X-Unsent, écrit dans `folder`,
    ouvert par `/eml` (voie 'eml'). Lève ValueError comme `build_eml` (pièce absente ou trop lourde)."""
    files = [str(p) for p in files or ()]
    for p in files:
        if not pathlib.Path(p).is_file():
            raise ValueError(tr('Pièce jointe introuvable : {0}').format(p))
    if mode == 'ligne' and len(files) <= 1 and _one_line(to):
        m = mailto(to, subject, text)
        if len(m) <= MAX_MAILTO:
            return ['/c', 'ipm.note', '/m', m] + (['/a', files[0]] if files else []), 'ligne'
    data = MC.build_eml(to, subject, text, files, in_reply_to=in_reply_to, references=references, unsent=True,
                        categories=categories)
    eml = pathlib.Path(folder) / eml_name(subject)
    eml.write_bytes(data)
    return ['/eml', str(eml)], 'eml'


# --- lancement ---------------------------------------------------------------------------------------------------
def _popen(argv: list):
    """Lance la messagerie sans attendre (elle reste ouverte), sans console ni interpréteur de commandes."""
    if _off():
        raise ClientError(tr('messagerie réelle jamais lancée ici (essais)'))
    flags = (0x00000008 | 0x00000200) if sys.platform == 'win32' else 0      # DETACHED_PROCESS, NEW_PROCESS_GROUP
    return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            close_fds=True, creationflags=flags, env=MC.clean_env())


#: lanceur (remplaçable : les essais lancent un faux programme)
LAUNCH = _popen


def compose(kind: str, exe: str, to: str, subject: str, text: str, files=(), *, mode: str = 'eml',
            in_reply_to: str = '', references: str = '', categories=(), base=None) -> dict:
    """Le message ouvert dans la messagerie `kind` (programme `exe`), jamais envoyé : rend {'cible', 'programme',
    'argv', 'voie', 'dossier', 'pieces'}. Lève ClientError (introuvable, ne se lance pas, valeur qui ne passe pas :
    le .eml est proposé à la place) ou ValueError (pièce absente, trop lourde) : rien n'a été ouvert, le dossier de
    travail est retiré."""
    if kind not in NAMES:
        raise ValueError(kind)
    if not exe or not pathlib.Path(exe).is_file():
        raise ClientError(tr('{0} introuvable sur ce poste (F10 › BAT : programme de {0})').format(NAMES[kind]))
    files = [str(p) for p in files or ()]
    total = 0
    for p in files:
        if not pathlib.Path(p).is_file():
            raise ValueError(tr('Pièce jointe introuvable : {0}').format(p))
        total += pathlib.Path(p).stat().st_size
    if total > MC.MAX_ATTACH:
        raise ValueError(tr('Pièces jointes trop lourdes (plus de {0} Mo)').format(MC.MAX_ATTACH // 1048576))
    folder = work_dir(base)
    try:                                                 # toute erreur : le dossier de travail retiré
        if kind == THUNDERBIRD:
            args, way = thunderbird_args(to, subject, text, files, folder), 'compose'
        else:
            args, way = outlook_args(to, subject, text, files, folder, mode=mode, in_reply_to=in_reply_to,
                                     references=references, categories=categories)
        argv = [str(exe), *args]
        try:
            LAUNCH(argv)
        except (OSError, ValueError) as ex:              # ValueError : argument refusé par Windows (NUL…)
            raise ClientError(tr('{0} ne se lance pas : {1}').format(
                NAMES[kind], getattr(ex, 'strerror', None) or ex)) from None
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return {'cible': kind, 'programme': str(exe), 'argv': argv, 'voie': way, 'dossier': str(folder),
            'pieces': files}


# --- boîtes de Thunderbird ---------------------------------------------------------------------------------------
def profiles_dir(appdata=None) -> pathlib.Path | None:
    """Le dossier des profils de Thunderbird (%APPDATA%\\Thunderbird) ; None : absent, ou essais
    (`VECTORDRIVE_MAIL_CLIENTS=0` : seul un `appdata` donné est lu, jamais les profils du poste)."""
    if appdata is None and _off():
        return None
    if appdata is None:
        appdata = os.environ.get('APPDATA', '') if sys.platform == 'win32' else str(pathlib.Path.home())
    if not appdata:
        return None
    root = pathlib.Path(appdata) / ('Thunderbird' if sys.platform == 'win32' else '.thunderbird')
    return root if root.is_dir() else None


def profiles(appdata=None) -> list:
    """[(nom, dossier)] des profils de Thunderbird (profiles.ini lu, jamais écrit), celui par défaut d'abord."""
    root = profiles_dir(appdata)
    if root is None:
        return []
    ini = configparser.RawConfigParser(strict=False)
    try:
        ini.read(root / 'profiles.ini', encoding='utf-8')
    except (OSError, configparser.Error, UnicodeDecodeError):
        return []
    found = []
    for sec in ini.sections():
        if not sec.lower().startswith('profile') or not ini.has_option(sec, 'Path'):
            continue
        rel = ini.get(sec, 'IsRelative', fallback='1').strip() == '1'
        p = (root / ini.get(sec, 'Path')) if rel else pathlib.Path(ini.get(sec, 'Path'))
        if p.is_dir():
            first = ini.get(sec, 'Default', fallback='0').strip() == '1'
            found.append((not first, ini.get(sec, 'Name', fallback=p.name), p))
    found.sort(key=lambda t: t[0])                       # le profil par défaut d'abord, puis l'ordre du fichier
    return [(name, p) for _o, name, p in found]


def _is_box_file(p: pathlib.Path) -> bool:
    """Un dossier de courrier de Thunderbird (mbox) : son index « nom.msf » à côté ; ni ouvert ni lu."""
    return p.suffix.lower() not in NOT_BOX and p.with_name(p.name + '.msf').is_file()


def thunderbird_boxes(appdata=None, limit: int = MAX_BOXES) -> list:
    """[(libellé, chemin)] des dossiers de courrier des profils de Thunderbird (Courrier local et comptes
    IMAP/POP), « Inbox » d'abord dans chaque compte ; seuls les noms sont lus. Le libellé : profil › compte ›
    dossier › sous-dossier."""
    out = []
    for name, prof in profiles(appdata):
        for top in ('Mail', 'ImapMail'):
            base = prof / top
            if not base.is_dir():
                continue
            try:
                accounts = sorted((a for a in base.iterdir() if a.is_dir()), key=lambda a: MR.fold(a.name))
            except OSError:
                continue
            for acc in accounts:
                got = []
                for dirpath, dirnames, filenames in os.walk(acc):
                    rel = pathlib.Path(dirpath).relative_to(acc)
                    if len(rel.parts) >= MAX_DEPTH:
                        dirnames[:] = []
                    dirnames[:] = [d for d in dirnames if d.lower().endswith('.sbd')]   # sous-dossiers de courrier
                    for f in filenames:
                        p = pathlib.Path(dirpath) / f
                        if _is_box_file(p):
                            parts = [x[:-4] if x.lower().endswith('.sbd') else x for x in rel.parts] + [f]
                            got.append((parts, p))
                    if len(got) >= max(limit, MAX_BOXES):           # borne du compte : trié puis coupé
                        break
                acc_name = tr('Dossiers locaux') if acc.name.lower() == 'local folders' else acc.name
                got.sort(key=lambda t: (t[0][0].lower() != 'inbox', [MR.fold(x) for x in t[0]]))
                out += [(' › '.join([name, acc_name, *parts]), str(p)) for parts, p in got]
                if len(out) >= limit:
                    return out[:limit]
    return out


def box_kind(box) -> str:
    """D'où vient la boîte `box` : 'thunderbird' (dossier d'un profil, index .msf à côté), 'mailcraft' (.mailcraft)
    ou 'mbox' (une autre boîte)."""
    p = pathlib.PurePath(str(box or ''))
    if p.suffix.lower() == '.mailcraft':
        return 'mailcraft'
    try:
        if pathlib.Path(str(box)).with_name(p.name + '.msf').is_file():
            return THUNDERBIRD
    except (OSError, ValueError):
        pass
    return 'mbox'


def origin(box, msg) -> str:
    """La ligne « origine » du journal partagé des demandes pour le message `msg` de la boîte `box` (en français
    quelle que soit la langue du poste : le journal sert à tous)."""
    name = pathlib.PurePath(str(box)).name
    kind = box_kind(box)
    if kind == THUNDERBIRD:
        return f'Thunderbird : dossier « {name} », message {msg}'
    return f'MailCraft : boîte « {name} », message {msg}'


#: une boîte d'Outlook classique (non lue : glisser les messages, ou les enregistrer en .msg ou .eml)
OUTLOOK_STORES = ('.pst', '.ost')


def is_outlook_store(path) -> bool:
    return pathlib.PurePath(str(path or '')).suffix.lower() in OUTLOOK_STORES
