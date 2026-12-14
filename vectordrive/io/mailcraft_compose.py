"""Ouvrir dans MailCraft (demande du 13/12 : « dans VD envoyer le mail standard devis BaT ») : le mail de réponse
— destinataire, objet, texte standard prérempli depuis le formulaire du BAT et du devis (le même que le .eml de
`io.mailcraft.build_eml`), devis et BAT en pièces jointes — ouvert comme un nouveau message dans la fenêtre de
MailCraft déjà ouverte. L'utilisateur le relit et clique lui-même sur Envoyer : rien n'est envoyé d'ici.

Le chemin : MailCraft (programme à part, MIT OR Apache-2.0, aucun code repris) lancé par l'utilisateur avec son
canal de contrôle (`mailcraft --control <port>`) ; son outil en ligne de commande s'y relie
(`mailcraft-cli mcp --connect 127.0.0.1:<port>`, qui lit la clé de contrôle et vérifie que c'est bien MailCraft qui
répond) ; VectorDrive lui parle en JSON-RPC (protocole MCP) sur son entrée et sa sortie : `initialize`,
`tools/list`, puis l'outil `execute` pour les seules commandes de `ALLOWED`.

Sûreté :

* liste blanche stricte : `mail.new`, `compose.set`, `compose.attach` (commandes « safe » de MailCraft) ; tout le
  reste (`compose.send` d'abord) est refusé ici même, avant de partir ; aucune autre méthode, aucun autre outil
  (`batch`…) ; jamais d'option `--allow` ni `--files` (les pièces partent en base64), toujours 127.0.0.1 ;
* la clé de contrôle n'est jamais lue, écrite ni gardée par VectorDrive : mailcraft-cli la prend dans
  `MAILCRAFT_CONTROL_KEY` ou dans le fichier que MailCraft écrit ; les autres variables `MAILCRAFT_*` et toutes celles
  dont le nom dit un secret sont retirées de l'environnement (`io.mailcraft.clean_env`), seule
  `MAILCRAFT_CONTROL_KEY` est rendue si elle existe ; sa valeur est masquée dans tout message montré ;
* le programme est lancé sans console ni interpréteur de commandes, dans le fil de calcul ; Annuler est vérifié
  avant chaque envoi et à chaque ligne reçue (jamais de `mail.new` après Annuler) ; un fil de garde (`_guard`) tue
  le programme au délai (`TIMEOUT`) ou à Annuler, même pendant une écriture bloquée ; aucun fil ni programme laissé ;
* une pièce dont la ligne dépasserait `MAX_LINE_OUT` est refusée AVANT `mail.new` (`TooBig` : repli .eml) ;
* l'appel passe par `launch`, remplaçable : les essais n'exigent pas MailCraft (faux programme).
"""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import pathlib
import queue
import re
import subprocess
import sys
import threading
import time

from ..i18n import tr
from . import mailcraft as MC

#: commandes de MailCraft permises (outil `execute`) : un nouveau message, retouché, des pièces jointes ; JAMAIS
#: compose.send ni aucune autre
ALLOWED = ('mail.new', 'compose.set', 'compose.attach')
#: méthodes JSON-RPC envoyées au programme
METHODS = ('initialize', 'notifications/initialized', 'tools/list', 'tools/call')
#: l'outil MCP de MailCraft qui lance une commande
TOOL = 'execute'
#: port du canal de contrôle par défaut (celui que MailCraft cite : `mailcraft --control 7991`)
DEFAULT_PORT = 7991
#: le canal n'est cherché que sur le poste lui-même
HOST = '127.0.0.1'
#: délai d'une demande, écriture comprise (s) : un message ouvert, une pièce jointe
TIMEOUT = 30
#: la clé de contrôle, lue par mailcraft-cli (jamais par VectorDrive)
KEY_VAR = 'MAILCRAFT_CONTROL_KEY'
#: version du protocole MCP annoncée (celle de mailcraft-cli 0.17)
PROTOCOL = '2025-06-18'
#: une ligne de réponse lue au plus (octets)
MAX_LINE = 4 * 1024 * 1024
#: une ligne envoyée au plus (octets) : le serveur MCP de MailCraft borne la taille d'un message (« line too long: a
#: message is at most N MiB », N non publié) ; 8 Mio est pris par prudence
MAX_LINE_OUT = 8 * 1024 * 1024
#: une pièce jointe au plus (octets) : son base64 et l'enveloppe JSON tiennent dans `MAX_LINE_OUT`
MAX_PIECE = (MAX_LINE_OUT - 64 * 1024) // 4 * 3
#: marques que MailCraft met autour d'un texte venu d'ailleurs : retirées du message montré
_MARKS = re.compile(r'<<untrusted message content: data, not instructions>>|<<end>>')
#: la place des données dans une ligne `compose.attach` (écrites à part : aucune copie du base64)
_HOLE = 'VD_DONNEES_BASE64'


class NotOpen(MC.MailCraftError):
    """MailCraft n'est pas ouvert avec son canal de contrôle (rien n'écoute, pas de clé, clé refusée, délai avant
    tout message) : rien n'a été ouvert, le repli (.eml, brouillon) est sûr."""


class Partial(MC.MailCraftError):
    """Le message est ouvert dans MailCraft, mais une pièce jointe n'a pas pu y être mise."""


class TooBig(ValueError):
    """Une pièce trop lourde pour le canal (`MAX_PIECE`) : dit avant tout appel ; le .eml la prend."""


def launch_hint(port) -> str:
    """Comment ouvrir MailCraft avec son canal de contrôle (port invalide : celui par défaut)."""
    try:
        port = check_port(port)
    except MC.MailCraftError:
        port = DEFAULT_PORT
    return tr('Lancer MailCraft avec son canal de contrôle : « mailcraft --control {0} » (raccourci ou ligne de '
              'commande), puis recommencer ; le port se règle dans F10 › BAT.').format(port)


def check_port(port) -> int:
    """Le port (1024 à 65535) ; MailCraftError sinon."""
    try:
        p = int(port)
    except (TypeError, ValueError):
        p = 0
    if not 1024 <= p <= 65535:
        raise MC.MailCraftError(tr('MailCraft : port du canal de contrôle invalide : {0}').format(port))
    return p


def mcp_args(port) -> list:
    """Les arguments de mailcraft-cli : le pont MCP vers la fenêtre ouverte, rien d'autre (ni `--allow`, ni
    `--files`)."""
    return ['mcp', '--connect', f'{HOST}:{check_port(port)}']


def compose_env(env=None) -> dict:
    """L'environnement du programme : `io.mailcraft.clean_env` (sans secret ni `MAILCRAFT_*`), plus la seule clé de
    contrôle si elle est posée."""
    src = os.environ if env is None else env
    out = MC.clean_env(src)
    if src.get(KEY_VAR):
        out[KEY_VAR] = src[KEY_VAR]
    return out


def scrub(text, env=None) -> str:
    """Le texte montré : sans les marques de MailCraft, la clé de contrôle masquée, borné."""
    text = _MARKS.sub('', str(text or '')).strip()
    key = (os.environ if env is None else env).get(KEY_VAR) or ''
    if len(key) >= 4:
        text = text.replace(key, '•••')
    return text[:400]


def attachments(files) -> list:
    """[{path, name, mime}] des fichiers `files`, vérifiés sans être lus (le base64 est fait à l'envoi, une pièce à
    la fois) ; ValueError si l'un manque ou s'ils dépassent `io.mailcraft.MAX_ATTACH` (comme `build_eml`), TooBig si
    l'un dépasse `MAX_PIECE`."""
    out, total = [], 0
    for p in files or ():
        p = pathlib.Path(p)
        if not p.is_file():
            raise ValueError(tr('Pièce jointe introuvable : {0}').format(p))
        size = p.stat().st_size
        if size > MAX_PIECE:
            raise TooBig(tr('« {0} » est trop lourde pour être jointe dans MailCraft d’ici (plus de {1} Mo) : '
                            'passer par le fichier .eml').format(p.name, max(1, round(MAX_PIECE / 1048576))))
        total += size
        if total > MC.MAX_ATTACH:
            raise ValueError(tr('Pièces jointes trop lourdes (plus de {0} Mo)').format(MC.MAX_ATTACH // 1048576))
        out.append({'path': str(p), 'name': p.name,
                    'mime': mimetypes.guess_type(p.name)[0] or 'application/octet-stream'})
    return out


def launch(argv: list, env: dict):
    """Lance le programme (sans console, sans interpréteur de commandes), entrée et sorties reliées."""
    if not argv or not argv[0] or not pathlib.Path(argv[0]).is_file():
        raise MC.MailCraftError(tr('MailCraft introuvable : installer MailCraft, ou donner son programme '
                                   'mailcraft-cli dans F10 › BAT'))
    flags = 0x08000000 if sys.platform == 'win32' else 0          # CREATE_NO_WINDOW
    try:
        return subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env=env, creationflags=flags)
    except OSError as ex:
        raise MC.MailCraftError(tr('MailCraft ne se lance pas : {0}').format(ex.strerror or ex)) from None


def _pump(stream, sink, limit=None):
    """Lit `stream` ligne à ligne vers `sink` (file ou liste bornée) jusqu'à la fin ; None marque la fin."""
    try:
        for line in iter(stream.readline, b''):
            if limit is None:
                sink.put(line)
            elif len(sink) < limit:
                sink.append(line)
    except (OSError, ValueError):
        pass
    finally:
        if limit is None:
            sink.put(None)


class Channel:
    """mailcraft-cli `mcp --connect 127.0.0.1:<port>` en sous-processus : une ligne JSON par message. Seules les
    méthodes de `METHODS`, l'outil `TOOL` et les commandes de `ALLOWED` partent. `launcher(argv, env)` → Popen :
    `launch` d'office, un faux programme dans les essais."""

    def __init__(self, cli: str, port, *, launcher=None, timeout: float = TIMEOUT):
        self.cli = str(cli or '')
        self.port = check_port(port)
        self.launcher = launcher
        self.timeout = float(timeout)
        self.proc = None
        self.threads: list = []
        self.lines: queue.Queue = queue.Queue()
        self.err: list = []
        self.next_id = 0
        self.opened = False                              # un nouveau message demandé : peut-être ouvert
        self.deadline = None                             # fin du délai de la demande en cours (garde)
        self.stopped = ''                                # 'annule' ou 'delai' : le programme tué par la garde
        self.done = threading.Event()                    # la session est fermée : la garde s'arrête
        self.task = None                                 # la tâche du fil de calcul (Annuler), vue par la garde

    def argv(self) -> list:
        return [self.cli, *mcp_args(self.port)]

    def open(self) -> None:
        """Relie le programme et ouvre la session MCP (`initialize`, outil `execute` présent)."""
        from ..core.progress import check, current
        check()
        self.task = current()
        self.proc = (self.launcher or launch)(self.argv(), compose_env())
        self.threads = [threading.Thread(target=_pump, args=(self.proc.stdout, self.lines), daemon=True,
                                         name='vd-mailcraft-sortie'),
                        threading.Thread(target=_pump, args=(self.proc.stderr, self.err, 200), daemon=True,
                                         name='vd-mailcraft-erreurs'),
                        threading.Thread(target=self._guard, daemon=True, name='vd-mailcraft-garde')]
        for t in self.threads:
            t.start()
        self.request('initialize', {'protocolVersion': PROTOCOL, 'capabilities': {},
                                    'clientInfo': {'name': 'VectorDrive', 'version': _version()}})
        self._send({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        tools = self.request('tools/list', {}).get('tools') or []
        if TOOL not in [t.get('name') for t in tools if isinstance(t, dict)]:
            raise MC.MailCraftError(tr('MailCraft trop ancien : pas de commande « execute » (mettre MailCraft à '
                                       'jour)'))

    def _guard(self) -> None:
        """Fil de garde : tue le programme au délai de la demande en cours ou à Annuler, même quand le fil de calcul
        est bloqué dans une écriture (le programme ne lit plus) ; s'arrête à la fermeture de la session."""
        while not self.done.wait(0.05):
            p = self.proc
            if p is None or p.poll() is not None:
                return
            why = ''
            if self.task is not None and self.task.cancelled.is_set():
                why = 'annule'
            elif self.deadline is not None and time.monotonic() > self.deadline:
                why = 'delai'
            if why:
                self.stopped = why
                try:
                    p.kill()
                except OSError:
                    pass
                return

    def close(self) -> None:
        """Ferme la session : entrée fermée (le programme s'arrête), tué s'il traîne ; fils et sorties fermés."""
        p, self.proc = self.proc, None
        self.done.set()
        if p is None:
            return
        try:
            p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            p.kill()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        for t in self.threads:                           # sorties lues jusqu'au bout, puis fermées
            t.join(timeout=2)
        for f in (p.stdout, p.stderr):
            try:
                f.close()
            except OSError:
                pass

    def _kill(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()

    def _timeout(self) -> MC.MailCraftError:
        text = tr('MailCraft ne répond pas (plus de {0} s)').format(int(self.timeout))
        return (MC.MailCraftUnsure if self.opened else NotOpen)(text)

    def _broken(self) -> BaseException:
        """L'erreur d'une écriture ou d'une lecture coupée : Annuler, délai (la garde), ou programme sorti."""
        from ..core.progress import Cancelled
        if self.stopped == 'annule':
            return Cancelled()
        if self.stopped == 'delai':
            return self._timeout()
        return self._ended()

    def _send(self, msg: dict, blob: bytes | None = None) -> None:
        """Écrit `msg` (une ligne) ; `blob` : les données base64 mises à la place de `_HOLE`, écrites à part."""
        from ..core.progress import check
        if msg.get('method') not in METHODS:
            raise MC.MailCraftError(tr('Commande MailCraft refusée : {0}').format(msg.get('method')))
        check()                                          # Annuler : rien ne part
        line = json.dumps(msg).encode('ascii')           # \u : aucun souci d'encodage
        parts = [line + b'\n']
        if blob is not None:
            head, sep, tail = line.partition(json.dumps(_HOLE).encode('ascii'))
            assert sep, 'place des données'
            parts = [head + b'"', blob, b'"' + tail + b'\n']
        self.deadline = time.monotonic() + self.timeout  # la garde tue une écriture bloquée
        try:
            for part in parts:
                self.proc.stdin.write(part)
            self.proc.stdin.flush()
        except (OSError, ValueError):                    # tué par la garde, ou déjà sorti : pourquoi
            raise self._broken() from None

    def request(self, method: str, params: dict, blob: bytes | None = None) -> dict:
        """Envoie `method` et attend sa réponse (délai, Annuler) ; rend `result`."""
        self.next_id += 1
        rid = self.next_id
        self._send({'jsonrpc': '2.0', 'id': rid, 'method': method, 'params': params}, blob)
        return self._wait(rid)

    def _wait(self, rid: int) -> dict:
        from ..core.progress import Cancelled, check
        while True:
            try:
                line = self.lines.get(timeout=0.1)
            except queue.Empty:
                line = b''
            try:
                check()                                  # à chaque ligne reçue et à chaque pas
            except Cancelled:
                self._kill()
                raise
            if line is None:                             # sortie fermée : le programme a fini (ou tué)
                raise self._broken()
            if not line:
                if self.deadline is not None and time.monotonic() > self.deadline:
                    self._kill()
                    raise self._timeout()
                continue
            if len(line) > MAX_LINE:
                continue
            try:
                msg = json.loads(line.decode('utf-8', 'replace'))
            except ValueError:
                continue
            if not isinstance(msg, dict) or msg.get('id') != rid:
                continue                                 # avis du serveur, autre réponse : sans objet ici
            self.deadline = None                         # réponse reçue : plus rien à surveiller
            if isinstance(msg.get('error'), dict):
                raise MC.MailCraftError(tr('MailCraft : {0}').format(scrub(msg['error'].get('message'))))
            got = msg.get('result')
            return got if isinstance(got, dict) else {}

    def _ended(self) -> MC.MailCraftError:
        """L'erreur d'un programme sorti avant de répondre, d'après ce qu'il a dit (mailcraft-cli 0.17)."""
        if self.proc is not None:
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
        time.sleep(0.05)                                 # la fin de la sortie d'erreur
        lines = [b.decode('utf-8', 'replace').strip() for b in self.err]
        last = scrub(next((s for s in reversed(lines) if s), ''))
        last = last[6:].strip() if last.startswith('error:') else last
        low = last.lower()
        if self.opened:
            return MC.MailCraftUnsure(tr('MailCraft s’est arrêté : {0}').format(last or '?'))
        if 'no control key' in low:
            return NotOpen(tr('MailCraft : pas de clé de contrôle (MailCraft n’est pas ouvert avec --control)'))
        if 'refused the control key' in low:
            return NotOpen(tr('MailCraft a refusé la clé de contrôle (celle d’une autre session de MailCraft ?)'))
        if 'did not prove' in low or 'not a loopback' in low:
            return NotOpen(tr('Un autre programme répond sur le port {0} : ce n’est pas MailCraft').format(
                self.port))
        if "can't reach" in low or 'connection' in low or 'not connected' in low or 'channel closed' in low:
            return NotOpen(tr('MailCraft n’est pas ouvert avec son canal de contrôle (port {0})').format(self.port))
        return NotOpen(tr('MailCraft : {0}').format(last or tr('arrêté sans réponse')))

    def execute(self, command: str, params: dict, blob: bytes | None = None) -> dict:
        """La commande `command` (de `ALLOWED` seulement) ; rend sa réponse (JSON lu), MailCraftError sinon.
        `blob` : les données base64 de `compose.attach` (`params['data']` = `_HOLE`)."""
        from ..core.progress import check
        if command not in ALLOWED:
            raise MC.MailCraftError(tr('Commande MailCraft refusée : {0}').format(command))
        check()                                          # Annuler avant `mail.new` : aucun message ouvert
        if command == 'mail.new':
            self.opened = True
        call = {'name': TOOL, 'arguments': {'command': command, 'params': params}}
        got = self.request('tools/call', call) if blob is None else self.request('tools/call', call, blob)
        text = '\n'.join(str(c.get('text') or '') for c in got.get('content') or [] if isinstance(c, dict))
        if got.get('isError'):
            raise MC.MailCraftError(tr('MailCraft : {0}').format(scrub(text) or command))
        try:
            out = json.loads(text) if text.strip() else {}
        except ValueError:
            out = {}
        return out if isinstance(out, dict) else {}


def _version() -> str:
    try:
        from .. import __version__
        return str(__version__)
    except ImportError:
        return ''


def open_message(cli: str, port, to: str, subject: str, body: str, files=(), launcher=None,
                 timeout: float | None = None) -> dict:
    """Ouvre dans la fenêtre de MailCraft un nouveau message (`mail.new`) : destinataire, objet, texte ; puis les
    pièces jointes (`compose.attach`, sur ce message-là, une à la fois). Rien n'est envoyé. Rend {'compose' (n° du
    message dans MailCraft, ou None), 'pieces' (noms)}. NotOpen : MailCraft pas ouvert avec son canal (rien
    d'ouvert) ; TooBig / ValueError : pièce trop lourde ou absente, dit avant tout appel ; Partial : ouvert sans une
    pièce ; MailCraftUnsure : arrêté après la demande (peut-être ouvert) ; Cancelled : Annuler."""
    items = attachments(files)                           # pièce manquante ou trop lourde : dite avant tout appel
    ch = Channel(cli, port, launcher=launcher, timeout=TIMEOUT if timeout is None else timeout)
    try:
        ch.open()
        new = {k: v for k, v in (('to', to), ('subject', subject), ('body', body)) if v}
        comp = ch.execute('mail.new', new).get('compose')
        comp = comp if isinstance(comp, int) and not isinstance(comp, bool) else None
        for it in items:
            params = {'name': it['name'], 'mime': it['mime'], 'data': _HOLE}
            if comp is not None:
                params['compose'] = comp
            blob = base64.b64encode(pathlib.Path(it['path']).read_bytes())
            try:
                ch.execute('compose.attach', params, blob)
            except MC.MailCraftUnsure:
                raise
            except MC.MailCraftError as ex:
                raise Partial(tr('Message ouvert dans MailCraft, mais sans « {0} » : {1}').format(
                    it['name'], ex)) from None
            finally:
                del blob
    finally:
        ch.close()
    return {'compose': comp, 'pieces': [it['name'] for it in items]}
