"""Message .msg d'Outlook classique (09/12 : « Mails boite propre à chaque technicien (roundcube) avec utilisation de
outlook ou thunderbird ») : lu d'après les spécifications ouvertes de Microsoft — MS-CFB pour le fichier composé
(`io.cfb`, Python pur), MS-OXMSG pour sa structure et MS-OXPROPS pour les propriétés MAPI — sans dépendance ni code
GPL. Rend un `mail_request.MailRequest`, comme un .eml : mêmes contrôles des pièces jointes, mêmes bornes, même
fenêtre de relecture.

Ce qu'on lit (propriétés MAPI, flux `__substg1.0_PPPPTTTT` : identifiant puis type, 001F texte Unicode, 001E texte
dans la page de code du message, 0102 binaire, 000D objet) : objet (0037), nom et adresse de l'expéditeur (0C1A,
5D01, 0C1F, 0042, 0065 ; à défaut l'en-tête From des en-têtes Internet 007D), date de remise ou d'envoi (0E06, 0039,
dans `__properties_version1.0`), corps en texte (1000), sinon en HTML (1013, lu comme du texte), les pièces jointes
(`__attach_version1.0_#n` : nom long 3707, nom court 3704, nom affiché 3001, type 370E, contenu 37010102, méthode
3705, masquée 7FFE, identifiant de contenu 3712) et les messages joints (méthode 5, stockage 3701000D : leur texte et
leurs pièces, comme le parcours d'un .eml). Le corps en RTF compressé (1009) seul n'est pas décompressé : rare, le
texte (1000) l'accompagne presque toujours ; un objet OLE incorporé (méthode 6) n'est jamais écrit.
"""
from __future__ import annotations

import datetime
import pathlib
import re
import struct
from email.parser import HeaderParser
from email.utils import parseaddr, parsedate_to_datetime

from ..i18n import tr
from . import cfb
from . import mail_request as MR

MAX_NEST = 6                                         # messages joints dans des messages joints
MAX_VISITS = 4 * MR.MAX_PARTS                        # stockages de pièces et de messages joints lus, en tout
MAX_STR = 64 * 1024                                  # octets lus pour un objet, un nom, une adresse
MAX_PROPS = 64 * 1024                                # octets lus du flux des propriétés fixes (4096 propriétés)
ATTACH = '__attach_version1.0_#'
PROPS = '__properties_version1.0'
PT_UNICODE, PT_STRING8, PT_BINARY, PT_OBJECT, PT_LONG, PT_BOOLEAN, PT_SYSTIME = \
    0x001F, 0x001E, 0x0102, 0x000D, 0x0003, 0x000B, 0x0040


def _unreadable() -> MR.MsgNotRead:
    return MR.MsgNotRead(tr('Message Outlook (.msg) illisible ou abîmé : l’enregistrer à nouveau depuis Outlook, ou '
                            'au format .eml'))


class _Msg:
    """Accès aux propriétés d'un stockage (message ou pièce jointe)."""

    def __init__(self, cf: cfb.CompoundFile, st: cfb.Entry, header: int, codepage: str = 'cp1252',
                 html_codepage: str = ''):
        self.cf, self.st, self.cp = cf, st, codepage
        self.kids = cf.children(st)
        self.fixed = {}                              # {identifiant : (type, 8 octets)}
        e = self.kids.get(PROPS.lower())
        if e is not None and e.kind == cfb.STREAM:
            raw = cf.read(e, MAX_PROPS)
            for off in range(header, len(raw) - 15, 16):
                ptype, pid, _flags, value = struct.unpack_from('<HHI8s', raw, off)
                self.fixed.setdefault(pid, (ptype, value))
        cpid = self.long(0x3FFD)                     # page de code du message : les textes PT_STRING8
        if cpid:
            self.cp = _codec(cpid, self.cp)
        hpid = self.long(0x3FDE)                     # page de code Internet : le corps HTML binaire (1013)
        self.cp_html = _codec(hpid, self.cp) if hpid else (html_codepage or self.cp)

    def stream(self, pid: int, ptype: int) -> cfb.Entry | None:
        e = self.kids.get(f'__substg1.0_{pid:04x}{ptype:04x}')
        return e if e is not None and e.kind == cfb.STREAM else None

    def storage(self, pid: int) -> cfb.Entry | None:
        e = self.kids.get(f'__substg1.0_{pid:04x}{PT_OBJECT:04x}')
        return e if e is not None and e.kind == cfb.STORAGE else None

    def text(self, pid: int, limit: int = MAX_STR) -> str:
        e = self.stream(pid, PT_UNICODE)
        if e is not None:
            return self.cf.read(e, limit - limit % 2).decode('utf-16-le', 'replace').split('\x00')[0]
        e = self.stream(pid, PT_STRING8)
        if e is not None:
            return self.cf.read(e, limit).decode(self.cp, 'replace').split('\x00')[0]
        return ''

    def binary(self, pid: int, limit: int) -> bytes:
        e = self.stream(pid, PT_BINARY)
        return self.cf.read(e, limit) if e is not None else b''

    def long(self, pid: int) -> int:
        t = self.fixed.get(pid)
        return struct.unpack_from('<i', t[1])[0] if t and t[0] in (PT_LONG, PT_BOOLEAN) else 0

    def time(self, pid: int) -> datetime.datetime | None:
        t = self.fixed.get(pid)
        if not t or t[0] != PT_SYSTIME:
            return None
        ticks = struct.unpack_from('<Q', t[1])[0]
        try:                                         # centaines de nanosecondes depuis le 01/01/1601 (UTC)
            return datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc) + \
                datetime.timedelta(microseconds=ticks // 10)
        except OverflowError:
            return None


def _codec(cpid: int, default: str) -> str:
    import codecs
    name = {65001: 'utf-8', 20127: 'ascii', 28591: 'latin-1'}.get(cpid, f'cp{cpid}')
    try:
        return codecs.lookup(name).name
    except LookupError:
        return default


def read_msg(raw: bytes) -> MR.MailRequest:
    """Le message .msg `raw` (octets) en `MailRequest` (sans chemin : à poser par l'appelant). Fichier composé
    malformé, hors des bornes ou qui n'est pas un message : `MsgNotRead` (une ValueError) dite à l'utilisateur."""
    try:
        cf = cfb.CompoundFile(raw)
        top = _Msg(cf, cf.root, 32)
        if not any(k.startswith('__substg1.0_') for k in top.kids):
            raise _unreadable()
        req = MR.MailRequest()
        req.subject = re.sub(r'\s+', ' ', top.text(0x0037)).strip()[:300]
        heads = HeaderParser().parsestr(top.text(0x007D, 256 * 1024)) if top.stream(0x007D, PT_UNICODE) or \
            top.stream(0x007D, PT_STRING8) else None
        name, addr = parseaddr(str(heads.get('from', '') or '')) if heads is not None else ('', '')
        req.sender_name = (top.text(0x0C1A) or top.text(0x0042) or name).strip()[:120]
        for cand in (top.text(0x5D01), top.text(0x0C1F), top.text(0x5D02), top.text(0x0065), addr):
            if '@' in cand and not cand.startswith('/'):         # « /O=… » : adresse interne Exchange
                req.sender = cand.strip().lower()[:200]
                break
        when = top.time(0x0E06) or top.time(0x0039)
        if when is None and heads is not None:
            try:
                when = parsedate_to_datetime(str(heads.get('date', '') or ''))
            except (TypeError, ValueError, IndexError, OverflowError):
                when = None
        try:
            req.date = when.astimezone().strftime('%d/%m/%Y %H:%M') if when is not None else ''
        except (ValueError, OverflowError, OSError):
            req.date = ''
        texts = []
        _walk(top, req, texts, {'used': set(), 'total': 0, 'seen': {cf.root.sid}, 'visits': 0,
                                'html': MR.MAX_TEXT * 4, 'chars': 0}, 0)
        req.text = '\n\n'.join(t.strip() for t in texts if t.strip()).replace('\r\n', '\n')[:MR.MAX_TEXT]
        return req
    except cfb.CfbError:
        raise _unreadable() from None
    except (struct.error, IndexError):
        raise _unreadable() from None


def _walk(m: _Msg, req: MR.MailRequest, texts: list, ctx: dict, depth: int) -> None:
    """Le texte et les pièces du message `m`, puis ceux de ses messages joints (au plus `MAX_NEST` niveaux). Chaque
    stockage lu une fois ; au-delà de `MR.MAX_PARTS` pièces, ou de `MAX_VISITS` stockages en tout, les suivants sont
    comptés (`skipped`) sans rien lire. Corps : plus aucun lu une fois `MR.MAX_TEXT` caractères réunis, et HTML
    analysé limité à `MR.MAX_TEXT * 4` octets en tout (`ctx['html']`) — des messages joints qui partagent un même
    gros corps ne le font pas analyser une fois chacun."""
    body = ''
    if ctx['chars'] < MR.MAX_TEXT:
        body = m.text(0x1000, MR.MAX_TEXT * 2)
        if not body.strip() and ctx['html'] > 0:
            html = m.binary(0x1013, ctx['html'])
            if html:
                ctx['html'] -= len(html)
                body = MR.html_text(html.decode(m.cp_html, 'replace'))
            else:
                raw = m.text(0x1013, ctx['html'])
                ctx['html'] -= len(raw)
                body = MR.html_text(raw)
        ctx['chars'] += len(body.strip())
    if depth and (m.text(0x0037) or body.strip()):
        texts.append(tr('Message joint : {0}').format(m.text(0x0037)))
    texts.append(body)
    for key in sorted(k for k in m.kids if k.startswith(ATTACH)):
        st = m.kids[key]
        if st.kind != cfb.STORAGE or st.sid in ctx['seen']:
            continue
        ctx['seen'].add(st.sid)
        if len(req.attachments) >= MR.MAX_PARTS or ctx['visits'] >= MAX_VISITS:
            req.skipped += 1                             # rien lu : ni ses propriétés, ni son contenu
            continue
        ctx['visits'] += 1
        a = _Msg(m.cf, st, 8, m.cp, m.cp_html)
        inner = a.storage(0x3701)
        if a.long(0x3705) == 5 and inner is not None:            # un message joint : parcouru comme un .eml
            if depth + 1 > MAX_NEST:
                texts.append(tr('(message joint trop imbriqué : non lu)'))
            elif inner.sid not in ctx['seen']:
                ctx['seen'].add(inner.sid)
                ctx['visits'] += 1
                _walk(_Msg(m.cf, inner, 24, m.cp, m.cp_html), req, texts, ctx, depth + 1)
            continue
        req.attachments.append(_attachment(a, inner, ctx))


def _attachment(a: _Msg, inner, ctx: dict) -> MR.Attachment:
    used = ctx['used']
    original = (a.text(0x3707) or a.text(0x3704) or a.text(0x3001)).strip()
    mime = a.text(0x370E).strip().lower()[:100]
    if not original:
        original = 'piece' + {'application/pdf': '.pdf', 'image/png': '.png', 'image/jpeg': '.jpg'}.get(mime, '')
    inline = bool(a.long(0x7FFE)) or bool(a.text(0x3712).strip() and mime.startswith('image/'))
    att = MR.Attachment(MR.clean_name(original, used), original, mime, inline=inline)
    ext = pathlib.PurePath(att.name).suffix.lower()
    e = a.stream(0x3701, PT_BINARY)
    if e is None:
        att.reason = tr('objet incorporé : jamais écrit') if inner is not None else tr('vide ou illisible')
        return att
    if a.cf.size(e) > MR.MAX_PART:                       # refusée avant toute lecture
        att.reason = tr('trop grosse (plus de {0} Mo)').format(MR.MAX_PART // (1024 * 1024))
        return att
    if ext not in MR.KINDS:
        att.reason = tr('type non retenu ({0}) : jamais écrite').format(ext or tr('sans extension'))
        return att
    if ctx['total'] + a.cf.size(e) > MR.MAX_TOTAL:       # total des pièces dépassé : refusée avant lecture
        att.reason = tr('au-delà de {0} Mo de pièces jointes').format(MR.MAX_TOTAL // (1024 * 1024))
        return att
    att = MR.vet(att, a.cf.read(e), ctx['total'])
    ctx['total'] += len(att.data)
    return att
