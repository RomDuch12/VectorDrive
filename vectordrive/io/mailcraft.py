"""Pont avec MailCraft (demande du 12/12 : « Full compatibilité Mailcraft via plugin import depuis mail, form
prerempli que user peut completer/corriger, export mail avec devis/BaT en pj et texte prérempli depuis form ») :

* **import** : les messages d'une boîte MailCraft (`.mailcraft`) choisie par l'utilisateur, listés et lus par son
  outil en ligne de commande (`mailcraft-cli folders / list / show`), le message choisi tiré en .eml
  (`export --id`) puis lu comme un .eml enregistré (`io.mail_request`, même chemin que « BAT depuis un mail… ») ;
  une boîte .mbox (Thunderbird, export de MailCraft ou d'un webmail) est lue directement, sans MailCraft ;
* **export** : la réponse (texte prérempli depuis le formulaire du BAT et du devis, BAT et devis en pièces jointes)
  écrite en .eml (`build_eml`), que l'utilisateur ouvre et envoie lui-même depuis sa messagerie, ou déposée en
  brouillon dans la boîte MailCraft choisie (`import … --folder drafts`).

MailCraft (MIT OR Apache-2.0) est un programme à part : il est appelé, aucun code n'en est repris. Sûreté :

* seules les commandes de `ALLOWED` sont passées au programme (lecture et dépôt d'un brouillon) : jamais `sync`
  (envoi/réception), `run`, `mcp`, `detect` (réseau), `import-pst` ; aucun envoi, aucune connexion. Seule
  exception, à part : « Ouvrir dans MailCraft » (`io.mailcraft_compose`) lance `mcp --connect 127.0.0.1:<port>`
  vers MailCraft ouvert sur ce poste, pour `mail.new` / `compose.set` / `compose.attach` seulement, jamais d'envoi ;
* `import` ne sert qu'à déposer un brouillon (`--folder drafts`) dans une boîte `.mailcraft` qui existe (jamais
  une boîte neuve créée par une faute de frappe) ;
* les variables de MailCraft (`MAILCRAFT_*`) et toutes celles dont le nom dit un secret (`SECRET_WORDS`) sont
  retirées de son environnement ; le verrou `.lock` qu'un appel laisse est retiré (jamais celui d'un MailCraft
  ouvert sur la boîte) ;
* le programme est lancé sans console, sans interpréteur de commandes (liste d'arguments), avec un délai
  (`TIMEOUT`), dans le fil de calcul (Annuler l'arrête) ; sa réponse est bornée (`MAX_OUT`) et un message tiré l'est
  comme un .eml (`mail_request.MAX_FILE`) ;
* l'appel passe par `MailCraft.runner`, remplaçable : les essais n'exigent pas MailCraft (faux programme) ;
* un programme arrêté en cours (Annuler, délai) lève `MailCraftUnsure` : un brouillon a pu être enregistré juste
  avant l'arrêt, il est cherché dans la boîte (`find_draft`) avant de rien dire, jamais déposé deux fois.

Ressemblance (round « rmail3 ») : la recherche passe telle quelle à MailCraft (mots, `from:`, `subject:`,
`category:`, `hasattachments:yes`, `is:unread`, `is:flagged`) et `local_match` la suit pour une .mbox ; les
filtres (`FILTERS`) sont ceux de « Filtrer le courrier » ; les catégories sont l'en-tête `Keywords` (MailCraft le
lit à l'import et l'écrit à l'export) ; une conversation (fil) suit Message-ID, In-Reply-To et References.
"""
from __future__ import annotations

import json
import mimetypes
import mmap
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from email import policy
from email.message import EmailMessage
from email.parser import HeaderParser
from email.utils import formatdate, make_msgid, parsedate_to_datetime

from ..i18n import tr
from . import mail_request as MR

#: commandes de mailcraft-cli permises (lecture, dépôt d'un brouillon) ; tout le reste est refusé ici même
ALLOWED = ('info', 'folders', 'list', 'show', 'export', 'import')
#: délai d'une commande (s) : une grosse boîte se lit en quelques secondes
TIMEOUT = 60
#: réponse du programme lue au plus (octets)
MAX_OUT = 16 * 1024 * 1024
#: messages listés au plus
MAX_LIST = 500
#: pièces jointes d'un mail écrit, en tout (octets) : au-delà, la plupart des serveurs le refusent
MAX_ATTACH = 20 * 1024 * 1024
#: extensions d'une boîte lue directement (sans MailCraft)
MBOX = ('.mbox', '.mbx')
#: une variable d'environnement dont le nom contient l'un de ces mots n'est jamais passée au programme
SECRET_WORDS = ('TOKEN', 'SECRET', 'PASSWORD', 'KEY', 'CREDENTIAL')
#: en-têtes d'un message de .mbox lus au plus pour la liste (octets)
MAX_HEAD = 64 * 1024
#: filtres de la liste, comme « Filtrer le courrier » de MailCraft : (clé, termes de recherche de mailcraft-cli)
FILTERS = (('tous', ''), ('non_lus', 'is:unread'), ('suivis', 'is:flagged'), ('pieces', 'hasattachments:yes'))
#: programmes lancés et pas encore arrêtés (`wait_idle`)
_LIVE: set = set()
#: noms du programme cherchés
CLI_NAME = 'mailcraft-cli.exe' if sys.platform == 'win32' else 'mailcraft-cli'


class MailCraftError(RuntimeError):
    """MailCraft absent, refusé, ou qui répond par une erreur : le texte est montré à l'utilisateur."""


class MailCraftUnsure(MailCraftError):
    """Le programme arrêté en cours (Annuler, délai) : ce qu'il faisait est peut-être fait (un brouillon enregistré
    juste avant l'arrêt) ; à vérifier avant de recommencer."""


# --- le programme ------------------------------------------------------------------------------------------------
def candidates() -> list:
    """Où chercher mailcraft-cli : dossiers d'installation habituels, puis le PATH."""
    out = []
    for var in ('ProgramFiles', 'ProgramW6432', 'ProgramFiles(x86)'):
        base = os.environ.get(var)
        if base:
            out.append(pathlib.Path(base) / 'MailCraft' / CLI_NAME)
    local = os.environ.get('LOCALAPPDATA')
    if local:
        out.append(pathlib.Path(local) / 'Programs' / 'MailCraft' / CLI_NAME)
    found = shutil.which('mailcraft-cli')
    if found:
        out.append(pathlib.Path(found))
    return out


def find_cli(path: str = '', look=candidates) -> str:
    """Le programme `path` s'il existe (réglage F10 › BAT), sinon le premier trouvé (`look`) ; '' : absent."""
    if path and pathlib.Path(path).is_file():
        return str(path)
    return next((str(p) for p in look() if p.is_file()), '')


def clean_env(env=None) -> dict:
    """L'environnement passé au programme : sans les variables de MailCraft (`MAILCRAFT_*`), ni aucune dont le nom
    dit un secret (`SECRET_WORDS` : mot de passe, jeton, clé, identifiant)."""
    env = dict(os.environ if env is None else env)
    return {k: v for k, v in env.items()
            if not k.upper().startswith('MAILCRAFT_') and not any(w in k.upper() for w in SECRET_WORDS)}


def run_cli(cli: str, args: list, timeout: float = TIMEOUT) -> tuple:
    """Lance `cli args` (sans console ni interpréteur de commandes) ; rend (code, sortie, erreurs) en texte. Appelé
    dans le fil de calcul (`ui.progress.run`) : Annuler (`core.progress.check`) arrête le programme."""
    from ..core.progress import Cancelled, check
    flags = 0x08000000 if sys.platform == 'win32' else 0         # CREATE_NO_WINDOW
    try:
        p = subprocess.Popen([cli, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags,
                             env=clean_env(), stdin=subprocess.DEVNULL)
    except OSError as ex:
        raise MailCraftError(tr('MailCraft ne se lance pas : {0}').format(ex.strerror or ex)) from None
    end = time.monotonic() + timeout
    _LIVE.add(p)
    try:
        while True:
            try:
                out, err = p.communicate(timeout=0.1)    # rien n'est perdu d'un essai à l'autre
                break
            except subprocess.TimeoutExpired:
                cancelled = False
                try:
                    check()
                except Cancelled:
                    cancelled = True
                if not cancelled and time.monotonic() <= end:
                    continue
                p.kill()                                 # annulé ou trop long : le programme est arrêté
                p.communicate()
                if cancelled:
                    raise Cancelled() from None
                raise MailCraftUnsure(tr('MailCraft ne répond pas (plus de {0} s)').format(int(timeout))) from None
    finally:
        _LIVE.discard(p)
    return p.returncode, out[:MAX_OUT].decode('utf-8', 'replace'), err[:65536].decode('utf-8', 'replace')


def wait_idle(limit: float = 5.0) -> bool:
    """Attend (au plus `limit` s) que les programmes arrêtés aient fini : un dépôt tué pendant qu'il enregistre la
    boîte ne croise pas l'appel suivant ; vrai : plus aucun ne tourne."""
    end = time.monotonic() + limit
    while _LIVE and time.monotonic() < end:
        time.sleep(0.05)
    return not _LIVE


def search_query(text: str = '', filtre: str = '', categorie: str = '') -> str:
    """La recherche passée à mailcraft-cli (`list --query`) : le texte tapé (sa syntaxe : mots, `from:`,
    `subject:`…), le filtre (`FILTERS`) et la catégorie choisie (`category:`), ces deux-là en tête : un guillemet
    laissé ouvert dans le texte ne les avale pas."""
    terms = [dict(FILTERS).get(filtre or '', '')]
    cat = ' '.join(str(categorie or '').replace('"', '').split())
    if cat:
        terms.append(f'category:"{cat}"' if ' ' in cat else f'category:{cat}')
    terms.append(str(text or '').strip())
    return ' '.join(t for t in terms if t)


_TERM = re.compile(r'(\w+):("[^"]*"|\S+)|("[^"]*"|\S+)')


def local_match(m: dict, query: str) -> bool:
    """Le message `m` (dict de `mbox_messages`) répond-il à la recherche `query`, lue comme MailCraft la lit : tous
    les termes, sans casse ni accents ; `from:`, `subject:`, `category:`, `hasattachments:yes`, `is:unread`,
    `is:read`, `is:flagged` ; un autre « mot:valeur » (une heure…) est un mot. Pour une .mbox, sans MailCraft."""
    cats = [str(c) for c in m.get('categories') or ()]
    for key, val, word in _TERM.findall(str(query or '')):
        key = key.lower()
        val = (val or word).strip('"')
        if key in ('from', 'de'):
            ok = MR.fold(val) in MR.fold(m.get('de'))
        elif key in ('subject', 'objet'):
            ok = MR.fold(val) in MR.fold(m.get('objet'))
        elif key in ('category', 'categorie'):
            ok = any(MR.fold(val) == MR.fold(c) for c in cats)
        elif key == 'hasattachments':
            ok = bool(m.get('joint') or m.get('pieces')) == (val.lower() in ('yes', 'oui', 'true', '1'))
        elif key == 'is' and val.lower() in ('unread', 'read', 'flagged'):
            ok = {'unread': not m.get('lu', True), 'read': bool(m.get('lu', True)),
                  'flagged': bool(m.get('suivi'))}[val.lower()]
        else:
            ok = MR.fold((key + ':' if key else '') + val) in MR.fold(' '.join([str(m.get('objet') or ''),
                                                                                str(m.get('de') or ''), *cats]))
        if not ok:
            return False
    return True


def keywords(value) -> list:
    """Les catégories d'un en-tête `Keywords` (« Devis, Urgent »), sans doublon."""
    out = []
    for c in str(value or '').split(','):
        c = ' '.join(c.split())[:60]
        if c and c not in out:
            out.append(c)
    return out[:20]


def local_date(iso: str) -> str:
    """« 2026-12-11T08:30:00Z » → « 11/12/2026 09:30 » à l'heure du poste ('' : illisible)."""
    try:
        return datetime.fromisoformat(str(iso).replace('Z', '+00:00')).astimezone().strftime('%d/%m/%Y %H:%M')
    except (TypeError, ValueError, OverflowError, OSError):
        return ''


def is_mbox(box) -> bool:
    """Une boîte .mbox (lue sans MailCraft) : son extension, ou, sans extension connue (boîte de Thunderbird,
    « Inbox »), un fichier qui commence par « From », ou un dossier de Thunderbird encore vide (son index « .msf » à
    côté, 14/12 : jamais passé à mailcraft-cli)."""
    suffix = pathlib.PurePath(str(box or '')).suffix.lower()
    if suffix in MBOX:
        return True
    if suffix == '.mailcraft' or not box:
        return False
    try:
        with open(str(box), 'rb') as f:
            if f.read(5) == b'From ':
                return True
    except OSError:
        return False
    return pathlib.Path(str(box)).with_name(pathlib.PurePath(str(box)).name + '.msf').is_file()


class MailCraft:
    """Une boîte MailCraft lue par `mailcraft-cli`. `runner(cli, args, timeout)` → (code, sortie, erreurs) :
    `run_cli` d'office, un faux programme dans les essais."""

    def __init__(self, cli: str = '', runner=None):
        self.cli = str(cli or '')
        self.runner = runner or run_cli
        self.last_err = ''

    @property
    def ready(self) -> bool:
        return bool(self.cli) and (self.runner is not run_cli or pathlib.Path(self.cli).is_file())

    def call(self, *args) -> str:
        """La commande `args` (de `ALLOWED`) ; rend sa sortie, lève `MailCraftError` sinon."""
        args = [str(a) for a in args]
        if not args or args[0] not in ALLOWED:
            raise MailCraftError(tr('Commande MailCraft refusée : {0}').format(args[0] if args else ''))
        if args[0] == 'import':                          # dépôt d'un brouillon seulement, dans une boîte qui existe
            if len(args) != 5 or args[3:] != ['--folder', 'drafts']:
                raise MailCraftError(tr('Commande MailCraft refusée : {0}').format(' '.join(args[:1] + args[3:])))
            if pathlib.Path(args[1]).suffix.lower() != '.mailcraft' or not pathlib.Path(args[1]).is_file():
                raise MailCraftError(tr('MailCraft : boîte introuvable : {0}').format(args[1]))
        if not self.ready:
            raise MailCraftError(tr('MailCraft introuvable : installer MailCraft, ou donner son programme '
                                    'mailcraft-cli dans F10 › BAT'))
        locks = [pathlib.Path(a + '.lock') for a in args[1:3] if a and not a.startswith('-')]
        mine = [p for p in locks if not p.exists()]      # verrous qui n'existent pas avant l'appel
        try:
            code, out, err = self.runner(self.cli, args, TIMEOUT)
        finally:
            for p in mine:                               # celui que l'appel a laissé (vide) : retiré ; jamais celui
                try:                                     # d'un MailCraft ouvert sur la boîte
                    if p.is_file() and p.stat().st_size == 0:
                        p.unlink()
                except OSError:
                    pass
        self.last_err = err or ''                        # `import` rend son compte rendu sur la sortie d'erreur
        if code != 0:
            msg = (err or out or '').strip().splitlines()
            msg = msg[-1] if msg else str(code)
            raise MailCraftError(tr('MailCraft : {0}').format(msg[6:].strip() if msg.startswith('error:') else msg))
        return out

    def _json(self, *args):
        out = self.call(*args)
        try:
            return json.loads(out)
        except ValueError:
            raise MailCraftError(tr('MailCraft : réponse illisible')) from None

    def folders(self, box) -> list:
        """[(id, nom, sorte, nombre de messages, profondeur)] de tous les comptes de la boîte, dans l'ordre."""
        got = self._json('folders', str(box))
        out = []

        def walk(items, depth):
            for f in items or ():
                if isinstance(f, dict) and 'id' in f:
                    out.append((f['id'], str(f.get('name') or ''), str(f.get('kind') or ''),
                                int(f.get('messages') or 0), depth))
                    walk(f.get('folders'), depth + 1)
        for acc in (got.get('accounts') or []) if isinstance(got, dict) else []:
            walk(acc.get('folders') if isinstance(acc, dict) else None, 0)
        return out

    def messages(self, box, folder='inbox', query: str = '', limit: int = MAX_LIST) -> list:
        """Les messages du dossier `folder` (id, sorte ou chemin), les plus récents d'abord : dicts `id`, `date`,
        `de`, `objet`, `pieces`, `extrait`, `lu`."""
        n = max(1, min(int(limit), MAX_LIST))
        args = ['list', str(box), '--folder', str(folder or 'inbox'), '--limit', str(n)]
        if query.strip():                                # « -devis » : jamais lu comme une option
            q = query.strip()
            args += [f'--query={q}'] if q.startswith('-') else ['--query', q]
        got = self._json(*args)
        out = []
        for m in (got.get('messages') or []) if isinstance(got, dict) else []:
            if isinstance(m, dict) and 'id' in m:
                out.append({'id': m['id'], 'date': local_date(m.get('received') or m.get('date')),
                            'de': str(m.get('from') or ''), 'objet': str(m.get('subject') or ''),
                            'pieces': [str(a) for a in m.get('attachments') or []],
                            'extrait': str(m.get('snippet') or ''), 'lu': bool(m.get('read')),
                            'quand': str(m.get('received') or m.get('date') or ''),
                            'categories': [str(c) for c in m.get('categories') or [] if str(c).strip()],
                            'suivi': str(m.get('flag') or 'none') not in ('none', ''),
                            'joint': bool(m.get('attachments'))})
        return out

    def show(self, box, msg_id) -> dict:
        """Le message `msg_id` (texte `body`, `messageId`…) tel que MailCraft le montre."""
        got = self._json('show', str(box), str(int(msg_id)))
        return got if isinstance(got, dict) else {}

    def find_draft(self, box, mid: str, recent: int = 5):
        """Le n° du brouillon de Message-ID `mid` dans la boîte : après un dépôt arrêté en cours, il a peut-être été
        enregistré ; le savoir avant de rien dire. Les `recent` brouillons les plus récents sont lus un à un (sans se
        fier à l'objet, que MailCraft peut rendre autrement) : n° trouvé ; 0 : absent (moins de `recent` brouillons,
        tous lus sans lui) ; None : on ne peut pas le savoir (programme arrêté qui tourne encore, un brouillon
        illisible, ou `recent` brouillons sans lui : il peut être plus loin). MailCraftError si la liste échoue."""
        if not wait_idle():
            return None
        mid, read = str(mid or '').strip().strip('<>'), 0
        drafts = self.messages(box, 'drafts', limit=recent)[:recent]
        for m in drafts:
            try:
                got = str(self.show(box, m['id']).get('messageId') or '').strip().strip('<>')
            except MailCraftError:
                continue
            read += 1
            if got == mid:
                return int(m['id'])
        return 0 if read == len(drafts) < recent else None

    def export_eml(self, box, msg_id) -> bytes:
        """Le message `msg_id` en .eml (octets), tiré dans un dossier temporaire aussitôt effacé."""
        tmp = pathlib.Path(tempfile.mkdtemp(prefix='vd_mailcraft_'))
        try:
            out = tmp / 'message.eml'
            self.call('export', str(box), str(out), '--id', str(int(msg_id)))
            if not out.is_file():
                raise MailCraftError(tr('MailCraft : message non tiré'))
            if out.stat().st_size > MR.MAX_FILE:
                raise MailCraftError(tr('Message trop gros ({0} Mo ; au plus {1} Mo)').format(
                    round(out.stat().st_size / 1048576), MR.MAX_FILE // 1048576))
            return out.read_bytes()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def add_draft(self, box, eml) -> int:
        """Dépose le .eml `eml` dans les brouillons de la boîte (jamais envoyé) ; rend son id (0 : inconnu). Un
        message déjà dans la boîte (même Message-ID) n'est pas déposé deux fois : MailCraftError."""
        out = self.call('import', str(box), str(eml), '--folder', 'drafts') + '\n' + self.last_err
        for line in out.splitlines():
            _, sep, rest = line.partition(': {')
            if not sep:
                continue
            try:
                got = json.loads('{' + rest)
            except ValueError:
                continue
            if not isinstance(got, dict):
                continue
            ids = got.get('ids') or []
            if not ids and got.get('already'):
                raise MailCraftError(tr('MailCraft : ce mail est déjà dans la boîte'))
            return int(ids[0]) if ids else 0
        return 0


# --- boîte .mbox, lue sans MailCraft ----------------------------------------------------------------------------
def head_text(raw: bytes) -> str:
    """Les en-têtes bruts d'un message en texte : UTF-8, sinon CP1252 (Windows : ’, €), sinon Latin-1 (en-têtes 8
    bits non encodés ; même ordre que `mail_request._header_8bit`)."""
    for charset in ('utf-8', 'cp1252'):
        try:
            return raw.decode(charset)
        except UnicodeDecodeError:
            continue
    return raw.decode('latin-1')


def _head(raw: bytes):
    cut = min((i for i in (raw.find(b'\n\n'), raw.find(b'\r\n\r\n')) if i >= 0), default=len(raw))
    return HeaderParser(policy=policy.default).parsestr(head_text(raw[:cut]), headersonly=True)


class MboxIndex:
    """Une boîte .mbox relevée UNE fois (`mbox_index`) : la position de chaque message ; un message cliqué est lu
    seul (`message`), sans relire la boîte. Rien n'y est écrit."""

    def __init__(self, path):
        p = pathlib.Path(path)
        st = p.stat()
        self.path, self.stamp = str(p), (st.st_size, st.st_mtime_ns)
        self.spans = []                                  # [(début du message, après la ligne « From »), fin)]
        self.threads = None                              # conversation de chaque message (`conversation`)
        if not st.st_size:
            return
        with open(p, 'rb') as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
            if m[:5] != b'From ':
                raise ValueError(tr('Ce fichier n’est pas une boîte .mbox : {0}').format(p.name))
            starts, pos = [0], 0
            while True:
                pos = m.find(b'\nFrom ', pos)
                if pos < 0:
                    break
                starts.append(pos + 1)
                pos += 1
            starts.append(st.st_size)
            for a, b in zip(starts, starts[1:]):
                body = m.find(b'\n', a, b)
                self.spans.append((b if body < 0 else body + 1, b))

    def __len__(self) -> int:
        return len(self.spans)

    def _read(self, key: int, limit: int | None = None) -> bytes:
        a, b = self.spans[int(key)]
        with open(self.path, 'rb') as f:
            f.seek(a)
            return f.read(b - a if limit is None else min(limit, b - a))

    def message(self, key) -> bytes:
        """Le message `key` (rang) en octets .eml : « >From » rendu à « From » (règle des boîtes mbox)."""
        a, b = self.spans[int(key)]
        if b - a > MR.MAX_FILE:
            raise ValueError(tr('Message trop gros ({0} Mo ; au plus {1} Mo)').format(
                round((b - a) / 1048576), MR.MAX_FILE // 1048576))
        return re.sub(rb'(?m)^>(>*From )', rb'\1', self._read(key))

    def headers(self, key):
        return _head(self._read(key, MAX_HEAD))

    def conversation(self, key) -> list:
        """Les rangs des messages de la même conversation que `key` (Message-ID, In-Reply-To, References, comme
        « Afficher en conversations » de MailCraft), dans l'ordre du fichier ; relevé une fois pour la boîte."""
        if self.threads is None:
            parent: dict = {}

            def find(x):
                while parent.setdefault(x, x) != x:
                    parent[x] = parent[parent[x]]
                    x = parent[x]
                return x
            own = []
            for k in range(len(self)):
                h = self.headers(k)
                ids = re.findall(r'<([^<>\s]+)>', str(h.get('message-id', '') or ''))
                own.append(ids[0] if ids else f'#{k}')
                for r in re.findall(r'<([^<>\s]+)>', ' '.join(str(h.get(n, '') or '')
                                                              for n in ('in-reply-to', 'references'))):
                    parent[find(own[-1])] = find(r)
            self.threads = [find(x) for x in own]
        root = self.threads[int(key)]
        return [k for k, r in enumerate(self.threads) if r == root]


#: boîtes .mbox relevées : {chemin : MboxIndex}, refaites si le fichier change (taille, date)
_MBOX: dict = {}


def mbox_index(path) -> MboxIndex:
    """L'index de la boîte `path`, relevé une fois tant qu'elle ne change pas."""
    p = pathlib.Path(path)
    if not p.is_file():
        raise FileNotFoundError(str(path))
    st = p.stat()
    got = _MBOX.get(str(p))
    if got is None or got.stamp != (st.st_size, st.st_mtime_ns):
        got = MboxIndex(p)
        if len(_MBOX) >= 4:
            _MBOX.clear()
        _MBOX[str(p)] = got
    return got


def mbox_messages(path, limit: int = MAX_LIST) -> list:
    """Les messages de la boîte .mbox `path` (mêmes dicts que `MailCraft.messages`, `id` = rang), les plus récents
    d'abord ; rien n'y est écrit."""
    idx = mbox_index(path)
    got = []
    for key in range(len(idx)):
        h = idx.headers(key)
        when = None
        try:
            when = parsedate_to_datetime(str(h.get('date', ''))).astimezone()
        except (TypeError, ValueError, IndexError, OverflowError, OSError):
            pass
        status, moz = str(h.get('status', '') or ''), str(h.get('x-mozilla-status', '') or '').strip()
        try:                                             # Thunderbird : 1 = lu, 4 = suivi
            moz = int(moz, 16) if moz else None
        except ValueError:
            moz = None
        got.append((when.timestamp() if when else 0.0, {
            'id': key, 'date': when.strftime('%d/%m/%Y %H:%M') if when else '', 'de': str(h.get('from', '')),
            'objet': str(h.get('subject', '')), 'pieces': [], 'extrait': '',
            'lu': ('R' in status or bool(moz is not None and moz & 1)) if (status or moz is not None) else True,
            'quand': f'{when.timestamp():020.3f}' if when else '', 'categories': keywords(h.get('keywords', '')),
            'suivi': 'F' in str(h.get('x-status', '') or '') or bool(moz and moz & 4),
            'joint': 'multipart/mixed' in str(h.get('content-type', '') or '').lower()}))
    got.sort(key=lambda tm: -tm[0])                      # les plus récents d'abord (tri stable : ordre du fichier)
    return [m for _, m in got[:max(1, int(limit))]]


def mbox_bytes(path, key) -> bytes:
    """Le message `key` de la boîte .mbox `path`, en octets (.eml), lu seul."""
    return mbox_index(path).message(key)


def mbox_conversation(path, key) -> list:
    """Les rangs des messages de la conversation du message `key` de la boîte .mbox `path`."""
    return mbox_index(path).conversation(key)


def message_categories(raw: bytes) -> list:
    """Les catégories (étiquettes) d'un message : son en-tête `Keywords`, que MailCraft lit et écrit."""
    return keywords(_head(bytes(raw)[:MAX_HEAD * 4]).get('keywords', ''))


def message_refs(raw: bytes) -> tuple:
    """(Message-ID sans < >, chaîne `References` d'origine) d'un message, pour que la réponse s'y rattache."""
    h = _head(bytes(raw)[:MAX_HEAD * 4])
    refs = ' '.join(str(h.get('references', '') or '').split())
    return str(h.get('message-id', '') or '').strip().strip('<>')[:250], refs[:4000]


def message_id(raw: bytes) -> str:
    """Le Message-ID d'un message (sans < >) ; '' sans."""
    return message_refs(raw)[0]


# --- la réponse --------------------------------------------------------------------------------------------------
def reply_fields(extra: dict) -> dict:
    """Ce que le formulaire sait de la demande (`doc.extra` : demande relue, cartouche du BAT, devis, informations) :
    destinataire, objet, client, référence, désignation, matière, quantité, délai, Message-ID d'origine."""
    extra = extra if isinstance(extra, dict) else {}

    def d(key):
        v = extra.get(key)
        return v if isinstance(v, dict) else {}
    ask, bat, quote, info = d(MR.DOC_KEY), d('bat'), d('devis'), d('info')
    name, addr = str(ask.get('de') or ''), str(ask.get('adresse') or '')
    return {'a': readable_address(name, addr), 'adresse': addr, 'nom': name,
            'sujet': str(ask.get('sujet') or ''),
            'client': str(bat.get('client') or quote.get('client') or info.get('client') or ''),
            'reference': str(bat.get('reference') or quote.get('reference') or ask.get('reference') or
                             info.get('reference') or ''),
            'designation': str(bat.get('designation') or info.get('title') or ''),
            'matiere': str(bat.get('material') or ask.get('matiere') or ''),
            'quantite': int(ask.get('quantite') or 0), 'delai': str(ask.get('delai') or ''),
            'devis': str(quote.get('numero') or ''), 'message_id': str(ask.get('message_id') or ''),
            'references': str(ask.get('references') or ''),
            'categories': [str(c) for c in ask.get('categories') or [] if str(c).strip()]}


def readable_address(name: str, addr: str) -> str:
    """« Hélène Côté <h@x> » lisible (jamais encodé : l'encodage se fait à l'écriture du .eml) ; un nom qui porte
    une virgule, des chevrons… entre guillemets ; '' sans adresse."""
    if not addr:
        return ''
    name = ' '.join(str(name or '').split())
    if not name:
        return addr
    if any(c in name for c in '()<>@,;:\\".[]'):
        name = '"' + name.replace('\\', '\\\\').replace('"', '\\"') + '"'
    return f'{name} <{addr}>'


def reply_subject(f: dict) -> str:
    """« Re: objet de la demande », sinon « BAT et devis — référence »."""
    if f.get('sujet'):
        return 'Re: ' + MR.clean_subject(f['sujet'])
    what = ' — '.join(x for x in (f.get('reference'), f.get('designation')) if x)
    return tr('BAT et devis') + (' — ' + what if what else '')


def reply_text(f: dict, files=(), signature: str = '') -> str:
    """Le texte prérempli depuis le formulaire : à relire et à compléter avant l'envoi."""
    names = [pathlib.Path(p).name for p in files]
    lines = [tr('Bonjour {0},').format(f['nom']) if f.get('nom') else tr('Bonjour,'), '']
    if f.get('sujet'):
        lines.append(tr('Suite à votre demande « {0} », veuillez trouver ci-joint :').format(
            MR.clean_subject(f['sujet'])))
    else:
        lines.append(tr('Veuillez trouver ci-joint :'))
    lines += ['- ' + n for n in names] or ['- ' + tr('le BAT et le devis')]
    lines.append('')
    for label, v in ((tr('Référence'), f.get('reference')), (tr('Désignation'), f.get('designation')),
                     (tr('Matière'), f.get('matiere')), (tr('Quantité'), f.get('quantite') or ''),
                     (tr('Devis n°'), f.get('devis')), (tr('Délai demandé'), f.get('delai'))):
        if v:
            lines.append(f'{label} : {v}')
    lines += ['', tr('Merci de nous retourner le BAT validé (bon pour accord), daté et signé, pour lancer la '
                     'fabrication.'), '', tr('Cordialement,')]
    if signature.strip():
        lines.append(signature.strip())
    return '\n'.join(lines).replace('\n\n\n', '\n\n')


def build_eml(to: str, subject: str, text: str, files=(), *, sender: str = '', in_reply_to: str = '',
              references: str = '', unsent: bool = True, categories=()) -> bytes:
    """Le mail (octets .eml) : texte, pièces jointes `files` (chemins), rattaché au message d'origine
    (`In-Reply-To` ; `References` : la chaîne d'origine puis son Message-ID) ; `unsent` : marqué à envoyer
    (`X-Unsent`, Outlook l'ouvre prêt à partir). Lève ValueError si les pièces dépassent `MAX_ATTACH` ou si l'une
    manque. `categories` : l'en-tête `Keywords`, lu par MailCraft comme les catégories du brouillon."""
    m = EmailMessage(policy=policy.SMTP)
    if sender:
        m['From'] = sender
    if to:
        m['To'] = to
    m['Subject'] = subject
    m['Date'] = formatdate(localtime=True)
    m['Message-ID'] = make_msgid(domain='vectordrive.local')
    if in_reply_to:
        m['In-Reply-To'] = f'<{in_reply_to}>'
        m['References'] = ' '.join(x for x in (' '.join(str(references or '').split()), f'<{in_reply_to}>') if x)
    if unsent:
        m['X-Unsent'] = '1'
    cats = keywords(','.join(str(c).replace(',', ' ') for c in categories or ()))
    if cats:
        m['Keywords'] = ', '.join(cats)
    m.set_content(text)
    total = 0
    for p in files:
        p = pathlib.Path(p)
        if not p.is_file():
            raise ValueError(tr('Pièce jointe introuvable : {0}').format(p))
        total += p.stat().st_size
        if total > MAX_ATTACH:
            raise ValueError(tr('Pièces jointes trop lourdes (plus de {0} Mo)').format(MAX_ATTACH // 1048576))
        ctype = mimetypes.guess_type(p.name)[0] or 'application/octet-stream'
        main, _, sub = ctype.partition('/')
        m.add_attachment(p.read_bytes(), maintype=main, subtype=sub, filename=p.name)
    return bytes(m)
