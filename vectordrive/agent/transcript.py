"""Les conversations de l'assistant IA gardées dans le dessin (demande du 07/12 : « AI-assist : Sauvegarder la
conversation horodatée et mtadata (modèle etc) avec affichage résumé des demandes user et cout associé dans le vdz ») :
`doc.extra[KEY]`, donc dans son .vdz (JSON), relues à l'ouverture, poursuivies, résumées.

- Une conversation : son identifiant, ses dates (ISO 8601 avec le fuseau), le fournisseur, le modèle exact, la version
  de VectorDrive, les réglages qui la bornent (tours, budget, délai, contexte du modèle local…), ses messages (date,
  rôle, texte ; un outil : son nom et une ligne de détail, jamais son résultat ni une image) et ses échanges — un par
  demande : date, première ligne de la demande, modèle, tours, jetons (entrée, sortie, lus et écrits en cache), coût,
  devise et source du tarif (prix d'office relevés le 19/11/2026, ou ceux des options).
- Bornes : `MAX_TEXT` caractères par message, `MAX_TOOL` par outil (la troncature est dite dans le texte et comptée,
  `tronque`) ; au-delà de `MAX_CONVERSATION_CHARS` caractères de messages, les plus anciens messages d'une conversation
  sont retirés (`retires` ; ses échanges, petits, restent pour le résumé, au plus `MAX_EXCHANGES`) ; au plus
  `MAX_CONVERSATIONS` conversations et `MAX_DOCUMENT_CHARS` caractères de messages par dessin (les plus anciennes
  conversations retirées, `retirees`).
- Jamais de clé d'API ni de jeton d'authentification (`scrub` : les clés connues et les formes courantes remplacées),
  ni d'adresse (toute URL remplacée : celle du serveur, un identifiant ou une clé qu'elle porterait), ni de chemin du
  profil (dossier de l'utilisateur, %LOCALAPPDATA%, %APPDATA% : remplacés par leur nom).
- Relue, une conversation est assainie (`conversations`) : une donnée abîmée ou écrite à la main n'arrête rien.
- Une conversation gardée n'est jamais modifiée en place (`put` rend un tout neuf) : un enregistrement en cours lit
  l'ancien.
- Un ancien VectorDrive garde la clé telle quelle sans la lire (`io.native` : `extra` relu entier) ; un ancien .vdz
  sans elle s'ouvre comme avant, ses crédits (`agent.credits`) repris dans le total du résumé.
"""
from __future__ import annotations

import os
import math
import re
import uuid
from datetime import datetime, timezone

from ..i18n import tr

#: clé de `doc.extra` : les conversations du dessin
KEY = 'ia_conversations'
FORMAT = 1
#: le réglage (F10 › Assistant) : les conversations gardées dans le dessin (oui d'office)
OPTION = 'assistant/conversations_document'
#: bornes (caractères) : un message, la ligne d'un outil, les messages d'une conversation ; conversations par dessin
MAX_TEXT = 8000
MAX_TOOL = 300
MAX_CONVERSATION_CHARS = 400_000
MAX_CONVERSATIONS = 30
#: bornes du dessin entier : caractères de messages de toutes ses conversations ; échanges d'une conversation
MAX_DOCUMENT_CHARS = 2_000_000
MAX_EXCHANGES = 2000
#: la première ligne d'une demande, dans le résumé
SHORT = 80
#: les prix d'office (`agent.credits.PRICES`) : relevés ce jour-là
PRICES_DATE = '2026-11-19'
ROLES = ('user', 'assistant', 'tool', 'note')
#: des formes courantes de clés et de jetons, retirées même si la clé n'est pas celle retenue (« Basic » : en
#: majuscule, suivi d'au moins 20 caractères base64, pour ne pas prendre un mot ordinaire)
_TOKENS = re.compile(r'(?i:\b(?:sk|pk|rk)-)[A-Za-z0-9_\-]{12,}|(?i:\bBearer)\s+[A-Za-z0-9._~+/=\-]{12,}'
                     r'|\bBasic\s+[A-Za-z0-9+/]{20,}={0,2}|(?i:\b(?:x-api-key|api[_-]?key|authorization)\s*[:=]\s*)'
                     r'\S{8,}')
#: une adresse (http://, https://…) : retirée en entier — elle peut porter un identifiant, un mot de passe ou une clé
#: (utilisateur:motdepasse@, ?key=…), et celle du serveur n'a pas à suivre le dessin ; ni la parenthèse, ni la
#: ponctuation qui la suit (« (voir https://…). ») ne sont prises avec elle
_URL = re.compile(r'\b[A-Za-z][A-Za-z0-9+.\-]{1,15}://[^\s<>"\'«»()\[\]{}]*[^\s<>"\'«»()\[\]{}.,;:!?]')
#: les années d'une date relue (hors de là, `astimezone` peut lever OSError sous Windows) : sinon, date vidée
YEARS = (1970, 3000)


def now_iso() -> str:
    """Maintenant, ISO 8601 avec le fuseau du poste (2026-12-07T14:03:12+01:00)."""
    return datetime.now().astimezone().isoformat(timespec='seconds')


def _date(iso):
    """Une date gardée, lue : datetime avec fuseau, ou None (illisible, ou hors de `YEARS`)."""
    try:
        d = datetime.fromisoformat(str(iso))
        if not YEARS[0] <= d.year <= YEARS[1]:
            return None
        return d if d.tzinfo is not None else d.astimezone()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def when_text(iso: str) -> str:
    """Une date gardée, à l'heure du poste : 07/12/2026 14:03 ('' : illisible)."""
    d = _date(iso)
    try:
        return d.astimezone().strftime('%d/%m/%Y %H:%M') if d is not None else ''
    except (ValueError, OverflowError, OSError):
        return ''


def _when(iso):
    """Une date gardée en datetime avec fuseau (pour trier) ; illisible : la plus ancienne possible."""
    d = _date(iso)
    return d if d is not None else datetime.min.replace(tzinfo=timezone.utc)


def _iso(v) -> str:
    """Une date relue gardée telle quelle si elle se lit (années `YEARS`), sinon vidée."""
    return v if isinstance(v, str) and _date(v) is not None else ''


def _int(v) -> int:
    """Un compteur relu (jamais négatif ; une donnée abîmée : 0)."""
    if isinstance(v, bool):
        return 0
    try:
        return max(0, int(v))
    except (TypeError, ValueError, OverflowError):
        return 0


def _float(v):
    """Un coût relu : un nombre fini positif, sinon None."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    v = float(v)
    return v if math.isfinite(v) and v >= 0 else None


def _text(v) -> str:
    return v if isinstance(v, str) else ''


def short(text: str, n: int = SHORT) -> str:
    """La première ligne non vide d'une demande, espaces resserrés, au plus `n` caractères (calculée ici : aucun appel
    au modèle)."""
    line = next((x for x in str(text or '').splitlines() if x.strip()), '')
    line = ' '.join(line.split())
    return line if len(line) <= n else line[:n - 1].rstrip() + '…'


def clip(text: str, limit: int) -> tuple:
    """(texte, caractères retirés) : au plus `limit` caractères, la coupure dite à la fin."""
    text = str(text or '')
    if len(text) <= limit:
        return text, 0
    cut = len(text) - limit
    return text[:limit] + ' … ' + tr('[tronqué : {0} caractères de plus]').format(cut), cut


# --- jamais de clé ni de chemin du profil --------------------------------------------------------------------
def profile_paths() -> list:
    """(chemin, nom) des dossiers du profil, les plus longs d'abord : ils sont remplacés par leur nom."""
    import pathlib
    out = []
    for env in ('LOCALAPPDATA', 'APPDATA', 'USERPROFILE'):
        v = os.environ.get(env, '')
        if v:
            out.append((v, f'%{env}%'))
    try:
        out.append((str(pathlib.Path.home()), '%USERPROFILE%'))
    except RuntimeError:                                 # pas de dossier de l'utilisateur
        pass
    try:
        from ..portable import data_dir
        out.append((str(data_dir()), '%DONNEES_VECTORDRIVE%'))
    except Exception:                                    # noqa: BLE001 — jamais une panne pour un nom de dossier
        pass
    out = [(p.rstrip('\\/'), name) for p, name in out if len(p.rstrip('\\/')) > 3]
    return sorted(set(out), key=lambda x: -len(x[0]))


def scrub(text: str, secrets=(), paths=None) -> str:
    """Le texte sans clé d'API (`secrets` : les clés connues ; les formes courantes aussi), sans adresse (URL) ni
    chemin du profil."""
    s = str(text or '')
    hidden = tr('[clé retirée]')
    for k in sorted({str(x) for x in secrets if x and len(str(x)) >= 8}, key=len, reverse=True):
        s = s.replace(k, hidden)
    address = tr('[adresse retirée]')
    s = _URL.sub(lambda _m: address, s)
    s = _TOKENS.sub(lambda _m: hidden, s)
    for p, name in (profile_paths() if paths is None else paths):
        for variant in {p, p.replace('\\', '/'), p.replace('/', '\\'), p.replace('\\', '\\\\')}:
            s = re.sub(re.escape(variant) + r'(?!\w)', lambda _m, n=name: n, s, flags=re.IGNORECASE)
    return s


# --- une conversation ----------------------------------------------------------------------------------------
def new_record(provider: str, model: str, version: str, settings: dict | None = None) -> dict:
    t = now_iso()
    return {'id': 'c' + uuid.uuid4().hex[:12], 'debut': t, 'maj': t, 'fournisseur': provider, 'modele': model,
            'version': version, 'reglages': dict(settings or {}), 'messages': [], 'echanges': [], 'retires': 0,
            'tronque': 0}


def add_message(rec: dict, role: str, text: str, *, secrets=(), paths=None, tool: str = '') -> dict:
    """Un message ajouté (date, rôle, texte borné et nettoyé) ; rend le message."""
    limit = MAX_TOOL if role == 'tool' else MAX_TEXT
    body, cut = clip(scrub(text, secrets, paths), limit)
    m = {'t': now_iso(), 'role': role if role in ROLES else 'note', 'texte': body}
    if tool:
        m['outil'] = scrub(tool, secrets, paths)[:120]
    if cut:
        m['tronque'] = cut
        rec['tronque'] = _int(rec.get('tronque')) + cut
    rec.setdefault('messages', []).append(m)
    rec['maj'] = m['t']
    bound(rec)
    return m


def start_exchange(rec: dict, request: str, provider: str, model: str, version: str, *, secrets=(),
                   paths=None) -> dict:
    """Un échange (une demande) commencé : rend son dictionnaire, que `add_usage` et `finish` complètent."""
    ex = {'n': len(rec.get('echanges') or []) + 1, 'debut': now_iso(), 'fin': '',
          'demande': short(scrub(request, secrets, paths)), 'fournisseur': scrub(provider, secrets, paths)[:60],
          'modele': scrub(model, secrets, paths)[:120], 'version': version, 'tours': 0,
          'jetons': {'entree': 0, 'sortie': 0, 'cache': 0, 'ecrit': 0}, 'cout': 0.0, 'devise': '', 'tarif': None}
    exs = rec.setdefault('echanges', [])
    exs.append(ex)
    if len(exs) > MAX_EXCHANGES:                         # les plus anciens retirés, comptés
        rec['echanges_retires'] = _int(rec.get('echanges_retires')) + len(exs) - MAX_EXCHANGES
        rec['echanges'] = exs[-MAX_EXCHANGES:]
    rec['fournisseur'], rec['modele'] = ex['fournisseur'], ex['modele']
    rec['version'], rec['maj'] = version, ex['debut']
    return ex


def price_source(settings=None) -> str:
    """D'où viennent les prix, comme `credits.prices` les prend : 'office' (`credits.PRICES` : pas de tableau dans les
    réglages, ou illisible) ou 'reglages' (le tableau des options, dès qu'il se lit — même vide ou d'une autre forme :
    alors sans prix)."""
    import json
    from . import credits as CR
    raw = settings.value(CR.KEY_PRICES, '') if settings is not None else ''
    if not raw:
        return 'office'
    try:
        json.loads(str(raw))
        return 'reglages'                                # lisible, même vide ou d'une autre forme : ses prix (aucun)
    except ValueError:
        return 'office'


def add_usage(ex: dict, provider: str, model: str, used: dict, table: dict, money: str, source: str) -> None:
    """Les jetons d'un tour ajoutés à l'échange, avec son coût (None : le modèle n'a pas de prix) et son tarif."""
    from . import credits as CR
    u = CR.normal(used)
    j = ex.setdefault('jetons', {'entree': 0, 'sortie': 0, 'cache': 0, 'ecrit': 0})
    for k, name in (('in', 'entree'), ('out', 'sortie'), ('cache', 'cache'), ('write', 'ecrit')):
        j[name] = _int(j.get(name)) + u[k]
    ex['tours'] = _int(ex.get('tours')) + 1
    c = CR.cost(provider, model, u, table)
    if c is None:
        ex['cout'] = None                                # sans prix : les jetons seulement
    elif ex.get('cout') is not None:
        ex['cout'] = (_float(ex.get('cout')) or 0.0) + c
    ex['devise'] = money
    p = table.get(CR.model_key(provider, model))
    ex['tarif'] = {'source': source, 'par_million': list(p) if p is not None else None,
                   'cache_ecrit': CR.CACHE_WRITE.get(provider, 1.0)}
    if source == 'office' and p is not None:             # le relevé des prix d'office, seulement s'il y en a un
        ex['tarif']['releve'] = PRICES_DATE


def finish(rec: dict, ex: dict, note: str = '') -> None:
    ex['fin'] = now_iso()
    if note:
        ex['note'] = str(note)[:300]
    rec['maj'] = ex['fin']


def _size(m) -> int:
    return len(str(m.get('texte') or '')) + 60


def bound(rec: dict) -> dict:
    """Les plus anciens messages retirés au-delà de `MAX_CONVERSATION_CHARS` (comptés : `retires`)."""
    msgs = rec.get('messages') or []
    total = sum(_size(m) for m in msgs)
    drop = 0
    while total > MAX_CONVERSATION_CHARS and drop < len(msgs) - 1:
        total -= _size(msgs[drop])
        drop += 1
    if drop:
        rec['messages'] = msgs[drop:]
        rec['retires'] = _int(rec.get('retires')) + drop
    return rec


def frozen(rec: dict) -> dict:
    """Une copie à garder dans le dessin (messages et échanges copiés : la conversation en cours continue à part)."""
    return dict(rec, messages=list(rec.get('messages') or []),
                echanges=[dict(e, jetons=dict(e.get('jetons') or {})) for e in rec.get('echanges') or []],
                reglages=dict(rec.get('reglages') or {}))


# --- les conversations d'un dessin -------------------------------------------------------------------------
def _clean_message(m: dict) -> dict:
    out = {'t': _iso(m.get('t')), 'role': m.get('role') if m.get('role') in ROLES else 'note',
           'texte': _text(m.get('texte'))}
    if _text(m.get('outil')):
        out['outil'] = m['outil']
    if _int(m.get('tronque')):
        out['tronque'] = _int(m.get('tronque'))
    return out


def _clean_exchange(e: dict) -> dict:
    j = e.get('jetons') if isinstance(e.get('jetons'), dict) else {}
    out = {'n': _int(e.get('n')), 'debut': _iso(e.get('debut')), 'fin': _iso(e.get('fin')),
           'demande': _text(e.get('demande')), 'fournisseur': _text(e.get('fournisseur')),
           'modele': _text(e.get('modele')), 'version': _text(e.get('version')), 'tours': _int(e.get('tours')),
           'jetons': {k: _int(j.get(k)) for k in ('entree', 'sortie', 'cache', 'ecrit')},
           'cout': _float(e.get('cout')), 'devise': _text(e.get('devise')),
           'tarif': e.get('tarif') if isinstance(e.get('tarif'), dict) else None}
    if _text(e.get('note')):
        out['note'] = e['note']
    return out


def _clean(c: dict) -> dict:
    """Une conversation relue, assainie : des dictionnaires seulement, textes en textes, nombres convertis sûrement
    (une donnée abîmée ou écrite à la main ne fait jamais lever d'erreur plus loin)."""
    out = {k: _text(c.get(k)) for k in ('id', 'fournisseur', 'modele', 'version')}
    out.update({k: _iso(c.get(k)) for k in ('debut', 'maj')})
    out['reglages'] = c.get('reglages') if isinstance(c.get('reglages'), dict) else {}
    out['messages'] = [_clean_message(m) for m in (c.get('messages') if isinstance(c.get('messages'), list)
                                                     else ()) if isinstance(m, dict)]
    out['echanges'] = [_clean_exchange(e) for e in (c.get('echanges') if isinstance(c.get('echanges'), list)
                                                     else ()) if isinstance(e, dict)]
    for k in ('retires', 'tronque', 'echanges_retires'):
        if _int(c.get(k)):
            out[k] = _int(c.get(k))
    return out


def conversations(store) -> list:
    """Les conversations lisibles d'un dessin, assainies (une donnée abîmée ou d'un autre format : ignorée), la plus
    récente en dernier."""
    if not isinstance(store, dict) or not isinstance(store.get('conversations'), list):
        return []
    return [_clean(c) for c in store['conversations'] if isinstance(c, dict) and _text(c.get('id'))]


def active(store):
    """La conversation active : la plus récente (None : aucune)."""
    got = conversations(store)
    return got[-1] if got else None


def find(store, cid: str):
    return next((c for c in conversations(store) if c['id'] == cid), None)


def put(store, rec: dict) -> dict:
    """Le tout neuf des conversations, `rec` à jour et en dernier (la plus récente, active) ; au plus
    `MAX_CONVERSATIONS`, et `MAX_DOCUMENT_CHARS` caractères de messages en tout (les plus anciennes retirées)."""
    old = conversations(store)
    rest = [c for c in old if c['id'] != rec['id']]
    gone = _int(store.get('retirees')) if isinstance(store, dict) else 0
    out = rest + [rec]
    if len(out) > MAX_CONVERSATIONS:
        gone += len(out) - MAX_CONVERSATIONS
        out = out[-MAX_CONVERSATIONS:]
    total = sum(_size(m) for c in out for m in c.get('messages') or ())
    while total > MAX_DOCUMENT_CHARS and len(out) > 1:
        total -= sum(_size(m) for m in out[0].get('messages') or ())
        out = out[1:]
        gone += 1
    new = {'format': FORMAT, 'conversations': out}
    if gone:
        new['retirees'] = gone
    return new


def log_of(rec: dict) -> list:
    """Le journal d'une conversation gardée, pour la poursuivre (`agent.chat.Conversation.log`, résumé par
    `framing.digest`)."""
    out = []
    for m in rec.get('messages') or []:
        role, text = m.get('role'), str(m.get('texte') or '')
        if role == 'user':
            out.append(('user', text))
        elif role == 'assistant':
            out.append(('assistant', text))
        elif role == 'tool':
            out.append(('tool', str(m.get('outil') or text.split(' ')[0]), False))
    return out


# --- le résumé ------------------------------------------------------------------------------------------------
def requests(store) -> list:
    """Les demandes de toutes les conversations, de la plus ancienne à la plus récente (date et heure, fuseaux
    compris) : des dictionnaires {t, demande, fournisseur, modele, cout (None : sans prix), devise, jetons, tours}."""
    rows = []
    for c in conversations(store):
        for e in c['echanges']:
            rows.append({'t': e['debut'], 'demande': e['demande'], 'fournisseur': e['fournisseur'] or c['fournisseur'],
                         'modele': e['modele'] or c['modele'], 'cout': e['cout'], 'devise': e['devise'],
                         'jetons': sum(e['jetons'].values()), 'tours': e['tours']})
    rows.sort(key=lambda r: _when(r['t']))
    return rows


def totals(store, credits=None) -> dict:
    """Total du document et par modèle : les crédits du dessin s'il en a (toutes ses dépenses, même d'avant les
    conversations gardées), sinon la somme des demandes ; `hors` : ce que les demandes listées ne comptent pas."""
    from . import credits as CR
    rows = requests(store)
    listed = sum(r['cout'] or 0.0 for r in rows)
    by: dict = {}
    for r in rows:
        k = CR.model_key(r['fournisseur'], r['modele'])
        one = by.setdefault(k, {'cout': 0.0, 'demandes': 0, 'tours': 0, 'jetons': 0})
        one['cout'] += r['cout'] or 0.0
        one['demandes'] += 1
        one['tours'] += r['tours']
        one['jetons'] += r['jetons']
    money = next((r['devise'] for r in reversed(rows) if r['devise']), '')
    if CR.spent(credits):
        total, tokens = _float(credits.get('cout')) or 0.0, CR.tokens(credits)
        money = _text(credits.get('devise')) or money
        per = credits.get('par_modele') if isinstance(credits.get('par_modele'), dict) else {}
        for k, t in per.items():
            if not isinstance(t, dict):
                continue
            one = by.setdefault(str(k), {'cout': 0.0, 'demandes': 0, 'tours': 0, 'jetons': 0})
            one['cout'] = _float(t.get('cout')) or 0.0
            one['tours'] = _int(t.get('tours'))
            one['jetons'] = CR.tokens(t)
    else:
        total, tokens = listed, sum(r['jetons'] for r in rows)
    return {'demandes': len(rows), 'conversations': len(conversations(store)), 'total': total, 'jetons': tokens,
            'liste': listed, 'hors': max(0.0, total - listed), 'par_modele': by, 'devise': money}


def summary_lines(store, credits=None, money: str = '$', sep: str = ',', md: bool = False) -> list:
    """Le résumé en lignes de texte (copiées telles quelles, ou en Markdown avec `md`)."""
    from . import credits as CR
    t = totals(store, credits)
    cur = t['devise'] or money
    rows = requests(store)
    head = '## ' if md else ''

    def price(v, m) -> str:
        return CR.money_text(v, m or cur, sep) if v is not None else tr('prix inconnu')
    out = [('# ' if md else '') + tr('Résumé des demandes à l’assistant IA'), '']
    out.append(tr('Gardées dans ce dessin : {0} demande(s), {1} conversation(s)').format(t['demandes'],
                                                                                         t['conversations']))
    out.append('')
    out.append(head + tr('Demandes'))
    if not rows:
        out.append(tr('Aucune demande gardée'))
    for r in rows:
        out.append('- ' + ' · '.join((when_text(r['t']), r['modele'] or r['fournisseur'], price(r['cout'],
                                                                                              r['devise']),
                                      r['demande'] or '…')))
    out.append('')
    out.append(head + tr('Total du document : {0} ({1} jetons)').format(CR.money_text(t['total'], cur, sep),
                                                                        CR.tokens_text(t['jetons'])))
    if t['hors'] > 0.000001:
        out.append(tr('dont hors des demandes listées (dépenses d’avant, conversations effacées) : {0}')
                   .format(CR.money_text(t['hors'], cur, sep)))
    if t['par_modele']:
        out.append('')
        out.append(head + tr('Par modèle'))
        for k, one in sorted(t['par_modele'].items()):
            out.append('- ' + tr('{0} : {1} · {2} demande(s) · {3} tour(s) · {4} jetons').format(
                k, CR.money_text(one['cout'], cur, sep), one['demandes'], one['tours'],
                CR.tokens_text(one['jetons'])))
    return out


def summary_text(store, credits=None, money: str = '$', sep: str = ',', md: bool = False) -> str:
    return '\n'.join(summary_lines(store, credits, money, sep, md)) + '\n'


def clear(doc) -> bool:
    """Les conversations gardées du dessin retirées (ses crédits restent) ; rend True s'il y en avait."""
    extra = getattr(doc, 'extra', None)
    if not isinstance(extra, dict) or KEY not in extra:
        return False
    del extra[KEY]
    return True
