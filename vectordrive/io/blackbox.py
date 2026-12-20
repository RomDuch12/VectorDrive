"""Boîte noire du devis (demande du 08/12 : « Création d'une boite noire à parametres figés pour le devisage, devis
totalement programmable pour la direction, non pour users »).

Les paramètres du devis (mise en page, TVA, conditions, délais du cœur ; taux, marges, coefficients… d'un plugin de
devis) sont gardés dans UN fichier scellé, d'ordinaire dans un dossier partagé de l'entreprise. Les postes le lisent
pour calculer et écrire les devis ; l'interface ne montre ni ne laisse changer ces paramètres, sauf en « mode
direction », ouvert par le mot de passe de la direction.

Le fichier (JSON, extension `.vdbn`) :

- `donnees` : les sections (`{nom : réglages}`), en JSON compressé (zlib) puis base64 : illisibles au bloc-notes, ce
  n'est pas un chiffrement (un poste doit pouvoir les lire sans le mot de passe pour calculer le devis) ;
- `kdf`, `verif` : l'empreinte salée du mot de passe de la direction ; le mot de passe lui-même n'est écrit nulle
  part. Une seule dérivation PBKDF2-HMAC-SHA256 de 32 octets (600 000 tours, sel de 16 octets, `hashlib`), dont
  l'empreinte et la clé qui scelle la graine sont tirées par HMAC-SHA256 : qui essaie des mots de passe hors ligne
  paie la dérivation entière, comme la direction ;
- `cle_publique`, `cle_scellee`, `signature` : une signature Ed25519 (RFC 8032, écrite ici d'après l'algorithme) de
  tout le reste du fichier. La clé de signature n'existe en clair qu'en mémoire, le temps du mode direction ; dans le
  fichier elle est scellée par une clé tirée du mot de passe. Tout poste vérifie la signature sans le mot de passe :
  un fichier modifié hors du mode direction (à la main, par un autre outil, abîmé) est refusé, et le devis avec lui,
  avec un message clair — jamais de repli silencieux sur les réglages du poste.

Chaque poste retient l'empreinte de la clé de la direction (`PIN_KEY`, avec l'empreinte salée du mot de passe, jamais
le mot de passe) à la première lecture : un fichier remplacé par un autre, signé d'une autre clé, est refusé ; la
direction le fait reconnaître par le poste avec l'ancien mot de passe. Un poste qui a connu une boîte noire refuse le
devis si le fichier n'est plus là. Les deux réglages du poste (`LOCAL_PREFIX`) ne passent jamais par l'export ni
l'import des réglages ou des paramètres (F10) : un import ne peut ni les vider ni imposer une autre boîte.

Ce que cela garantit, et pas plus : seul qui connaît le mot de passe produit un fichier accepté ; la sécurité du
dossier partagé (écriture réservée à la direction) et celle des postes restent celles de Windows. Le code est
ouvert : quelqu'un qui modifie l'application ou les réglages de son propre poste n'est pas arrêté par la boîte noire.

Les modules donnent la valeur actuelle de leurs réglages pour la première programmation (`sources`) : la boîte
reprend ainsi les anciens réglages du poste de la direction.

Politique par champ (réponse du 09/12 : « sous boite noire, la direction doit pouvoir décider de ce qu'elle
masque/affiche fixe le réglage ou laisse le champ à technicien ») : chaque section déclare ses champs (`fields_of` :
la page du devis du cœur, `Api.add_blackbox_fields` pour un plugin) ; la direction donne à chacun un état, scellé
dans la section `POLICY_SECTION` : « masqué » (le technicien ne le voit pas, la valeur scellée s'applique), « affiché,
figé » (vu en lecture seule, valeur scellée) ou « laissé au technicien » (il le règle ; sa valeur reste sur son poste
ou dans le document, jamais dans la boîte : la valeur scellée n'est que celle d'office). Un champ sans état scellé
(boîte d'avant le 09/12, champ neuf) prend l'état d'office de sa déclaration, « masqué » sauf mention."""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import pathlib
import zlib

from ..i18n import tr

FORMAT = 'vectordrive-boite-noire'
VERSION = 1
SUFFIX = '.vdbn'
FILE_NAME = 'devis_boite_noire.vdbn'
LOCATION_KEY = 'devis/boite_noire'               # le fichier de la boîte noire de ce poste ('' : aucune)
PIN_KEY = 'devis/boite_noire_cle'                # la clé de la direction connue de ce poste (JSON)
LOCAL_PREFIX = 'devis/boite_noire'               # ces deux réglages : propres au poste, jamais exportés ni importés
KDF = 'pbkdf2-sha256-hmac'                       # une dérivation de 32 octets, puis empreinte et scellement par HMAC
ITERATIONS = 600_000                             # PBKDF2 d'un mot de passe neuf ; ceux du fichier sont relus
ITERATIONS_RANGE = (1_000, 2_000_000)            # tours lus (fichier, poste) : au-delà, refusé (jamais d'attente)
MIN_PASSWORD = 12                                # longueur minimale du mot de passe de la direction (décidé)
PAGE_SECTION = 'devis_page'                      # section du cœur : page PDF du devis et délais


class BlackBoxError(Exception):
    """Boîte noire inutilisable : le devis est refusé ; le message dit pourquoi et quoi faire."""


class Tampered(BlackBoxError):
    """Fichier altéré, ou signé d'une autre clé que celle connue du poste."""


class Missing(BlackBoxError):
    """Fichier introuvable (dossier hors d'atteinte, fichier retiré)."""


class WrongPassword(BlackBoxError):
    """Mot de passe de la direction incorrect."""


# --- Ed25519 (RFC 8032), écrit d'après l'algorithme --------------------------------------------------------------
_P = 2 ** 255 - 19
_Q = 2 ** 252 + 27742317777372353535851937790883648493       # ordre du groupe
_D = -121665 * pow(121666, _P - 2, _P) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)
_GY = 4 * pow(5, _P - 2, _P) % _P


def _recover_x(y: int, sign: int) -> int | None:
    if y >= _P:
        return None
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P:
        x = x * _SQRT_M1 % _P
    if (x * x - x2) % _P:
        return None
    return _P - x if (x & 1) != sign else x


_GX = _recover_x(_GY, 0)
_G = (_GX, _GY, 1, _GX * _GY % _P)                       # point de base, coordonnées étendues (X, Y, Z, T)
_ZERO = (0, 1, 1, 0)


def _add(a, b):
    """Somme de deux points (formule unifiée, vaut aussi pour le double)."""
    x1, y1, z1, t1 = a
    x2, y2, z2, t2 = b
    A = (y1 - x1) * (y2 - x2) % _P
    B = (y1 + x1) * (y2 + x2) % _P
    C = 2 * t1 * t2 * _D % _P
    D = 2 * z1 * z2 % _P
    E, F, G, H = B - A, D - C, D + C, B + A
    return E * F % _P, G * H % _P, F * G % _P, E * H % _P


def _mul(k: int, pt):
    out = _ZERO
    while k:
        if k & 1:
            out = _add(out, pt)
        pt = _add(pt, pt)
        k >>= 1
    return out


def _same(a, b) -> bool:
    return (a[0] * b[2] - b[0] * a[2]) % _P == 0 and (a[1] * b[2] - b[1] * a[2]) % _P == 0


def _encode(pt) -> bytes:
    zi = pow(pt[2], _P - 2, _P)
    x, y = pt[0] * zi % _P, pt[1] * zi % _P
    return int.to_bytes(y | ((x & 1) << 255), 32, 'little')


def _decode(s: bytes):
    if len(s) != 32:
        return None
    y = int.from_bytes(s, 'little')
    sign, y = y >> 255, y & ((1 << 255) - 1)
    x = _recover_x(y, sign)
    return None if x is None else (x, y, 1, x * y % _P)


def _h(*parts: bytes) -> int:
    return int.from_bytes(hashlib.sha512(b''.join(parts)).digest(), 'little')


def _expand(seed: bytes) -> tuple[int, bytes]:
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], 'little')
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def public_key(seed: bytes) -> bytes:
    """La clé publique (32 octets) de la graine `seed` (32 octets)."""
    return _encode(_mul(_expand(seed)[0], _G))


def sign(seed: bytes, msg: bytes) -> bytes:
    """Signature Ed25519 (64 octets) de `msg`."""
    a, prefix = _expand(seed)
    pub = _encode(_mul(a, _G))
    r = _h(prefix, msg) % _Q
    rs = _encode(_mul(r, _G))
    k = _h(rs, pub, msg) % _Q
    return rs + int.to_bytes((r + k * a) % _Q, 32, 'little')


def verify(pub: bytes, msg: bytes, sig: bytes) -> bool:
    """La signature `sig` de `msg` est-elle celle de la clé `pub` ?"""
    if len(sig) != 64 or len(pub) != 32:
        return False
    A, R = _decode(pub), _decode(sig[:32])
    s = int.from_bytes(sig[32:], 'little')
    if A is None or R is None or s >= _Q:
        return False
    k = _h(sig[:32], pub, msg) % _Q
    return _same(_mul(s, _G), _add(R, _mul(k, A)))


# --- le fichier ---------------------------------------------------------------------------------------------------
def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode('ascii')


def _unb64(s, size: int | None = None) -> bytes:
    try:
        b = base64.b64decode(str(s), validate=True)
    except (ValueError, TypeError):
        raise ValueError('base64')
    if size is not None and len(b) != size:
        raise ValueError('taille')
    return b


def _canonical(d: dict) -> bytes:
    """Ce qui est signé : tout le fichier sauf la signature, en JSON canonique."""
    return json.dumps({k: v for k, v in d.items() if k != 'signature'}, sort_keys=True, ensure_ascii=True,
                      separators=(',', ':')).encode('ascii')


def _derive(password: str, salt: bytes, iterations: int) -> tuple[bytes, bytes]:
    """(empreinte du mot de passe, clé qui scelle la graine) : une clé maîtresse PBKDF2-HMAC-SHA256 de 32 octets (un
    seul bloc : l'attaquant ne peut pas en calculer moins que la direction), séparée par HMAC-SHA256."""
    it = int(iterations)
    if not ITERATIONS_RANGE[0] <= it <= ITERATIONS_RANGE[1]:
        raise ValueError('tours')
    master = hashlib.pbkdf2_hmac('sha256', str(password).encode('utf-8'), salt, it, 32)
    return (hmac.new(master, b'verif', hashlib.sha256).digest(),
            hmac.new(master, b'wrap', hashlib.sha256).digest())


def _kdf(salt: bytes, iterations: int) -> dict:
    return {'algo': KDF, 'iterations': int(iterations), 'sel': _b64(salt)}


def _xor(a: bytes, b: bytes) -> bytes:
    return bytes(x ^ y for x, y in zip(a, b))


def fingerprint(pub: bytes) -> str:
    """L'empreinte d'une clé publique (montrée et retenue par le poste)."""
    return hashlib.sha256(pub).hexdigest()[:32]


def _settings(settings=None):
    if settings is not None:
        return settings
    from ..portable import settings as app_settings
    return app_settings()


def location(settings=None) -> pathlib.Path | None:
    """Le fichier de la boîte noire de ce poste, ou None (aucune)."""
    v = str(_settings(settings).value(LOCATION_KEY, '') or '').strip()
    return pathlib.Path(v) if v else None


def _pin(settings=None) -> dict:
    try:
        d = json.loads(str(_settings(settings).value(PIN_KEY, '') or '{}'))
    except (ValueError, TypeError):
        d = {}
    return d if isinstance(d, dict) else {}


def active(settings=None) -> bool:
    """Une boîte noire est-elle en vigueur sur ce poste (emplacement réglé, ou clé déjà connue) ?"""
    return location(settings) is not None or bool(_pin(settings).get('cle'))


#: fichier lu : (chemin, date, taille) → (contenu, sections) ; la signature n'est vérifiée qu'une fois par version
_CACHE: dict = {}


def _read_raw(path: pathlib.Path) -> dict:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise Missing(tr('Boîte noire du devis introuvable ({0}) : devis refusé. Vérifiez l’accès au dossier ou '
                         'demandez à la direction.').format(path))
    except OSError as ex:
        raise Missing(tr('Boîte noire du devis illisible ({0}) : devis refusé. {1}').format(path, ex))
    try:
        d = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        d = None
    if not isinstance(d, dict) or d.get('format') != FORMAT:
        raise Tampered(_altered(path, tr('ce n’est pas un fichier de boîte noire lisible')))
    if d.get('version') != VERSION:
        raise Tampered(_altered(path, tr('version {0} inconnue').format(d.get('version'))))
    return d


def _altered(path, why: str) -> str:
    return tr('Boîte noire du devis altérée ({0} : {1}) : devis refusé. Seule la direction peut la '
              'reprogrammer.').format(path, why)


def _parts(d: dict, path) -> dict:
    """Les champs du fichier décodés ; un champ illisible, des tours hors bornes : altéré. L'empreinte de la première
    forme d'essai (« pbkdf2-sha256 », 64 octets en deux moitiés : trop faible) est refusée, message clair."""
    try:
        kdf = d['kdf']
        algo = kdf.get('algo')
    except (KeyError, TypeError, AttributeError):
        raise Tampered(_altered(path, tr('champ illisible')))
    if algo == 'pbkdf2-sha256':
        raise Tampered(tr('Boîte noire du devis d’un format d’essai abandonné ({0}) : devis refusé. La direction doit '
                          'en créer une nouvelle.').format(path))
    try:
        it = int(kdf['iterations'])
        if algo != KDF or not ITERATIONS_RANGE[0] <= it <= ITERATIONS_RANGE[1]:
            raise ValueError('kdf')
        return {'sel': _unb64(kdf['sel'], 16), 'iterations': it, 'verif': _unb64(d['verif'], 32),
                'pub': _unb64(d['cle_publique'], 32), 'scellee': _unb64(d['cle_scellee'], 32),
                'signature': _unb64(d['signature'], 64)}
    except (KeyError, TypeError, ValueError):
        raise Tampered(_altered(path, tr('champ illisible')))


def _sections_of(d: dict, path) -> dict:
    try:
        secs = json.loads(zlib.decompress(_unb64(d['donnees'])).decode('utf-8'))
    except (KeyError, TypeError, ValueError, zlib.error, UnicodeDecodeError):
        raise Tampered(_altered(path, tr('données illisibles')))
    if not isinstance(secs, dict):
        raise Tampered(_altered(path, tr('données illisibles')))
    return secs


def _revision(d: dict) -> int:
    try:
        return max(0, int(d.get('revision') or 0))
    except (TypeError, ValueError):
        return 0


def _pin_of(d: dict, parts: dict) -> dict:
    return {'cle': fingerprint(parts['pub']), 'algo': KDF, 'sel': _b64(parts['sel']),
            'iterations': parts['iterations'], 'verif': _b64(parts['verif']), 'revision': _revision(d)}


def _pin_kdf(pin: dict) -> tuple[bytes, int, bytes]:
    """(sel, tours, empreinte) retenus par le poste (relus d'un fichier à la signature vérifiée) ; ValueError si
    illisibles, d'une autre forme ou hors bornes."""
    try:
        it = int(pin.get('iterations') or 0)
        if pin.get('algo') != KDF or not ITERATIONS_RANGE[0] <= it <= ITERATIONS_RANGE[1]:
            raise ValueError('kdf')
        return _unb64(pin.get('sel'), 16), it, _unb64(pin.get('verif'), 32)
    except (TypeError, AttributeError):
        raise ValueError('kdf')


def _key_parts(d: dict, pin: dict) -> dict | None:
    """La clé publique et la graine scellée d'un fichier dont le reste (`kdf`…) ne se lit plus, si cette clé est
    celle connue du poste (la direction le répare alors avec l'empreinte retenue) ; None sinon."""
    try:
        pub, sealed = _unb64(d['cle_publique'], 32), _unb64(d['cle_scellee'], 32)
    except (KeyError, TypeError, ValueError):
        return None
    if not pin.get('cle') or fingerprint(pub) != pin['cle']:
        return None
    return {'pub': pub, 'scellee': sealed, 'signature': b''}


def _check_pin(d: dict, parts: dict, path, settings) -> None:
    """La clé du fichier est-elle celle connue du poste ? Inconnue : retenue (première lecture). Connue : l'empreinte
    du mot de passe retenue suit celle du fichier (mot de passe changé par la direction) ; une révision plus ancienne
    que la dernière vue (une vieille copie remise à sa place) est refusée."""
    s = _settings(settings)
    pin = _pin(s)
    new = _pin_of(d, parts)
    if pin.get('cle') and pin['cle'] != new['cle']:
        raise Tampered(tr('Boîte noire du devis remplacée ({0}) : elle est signée d’une autre clé que celle connue de '
                          'ce poste. Devis refusé ; la direction doit la faire reconnaître (mode direction, ancien mot '
                          'de passe).').format(path))
    seen = _revision(pin)
    if new['revision'] < seen:
        raise Tampered(tr('Boîte noire du devis plus ancienne que celle déjà vue par ce poste ({0} : révision {1}, '
                          'déjà vue {2}) : devis refusé. Demandez à la direction.').format(path, new['revision'], seen))
    if new != pin:
        s.setValue(PIN_KEY, json.dumps(new))


def _load(path: pathlib.Path, settings=None) -> tuple[dict, dict]:
    """(contenu du fichier, sections) vérifiés : signature, clé connue du poste. Lève BlackBoxError."""
    try:
        st = path.stat()
        stamp = (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        stamp = None
    got = _CACHE.get(stamp) if stamp else None
    if got is None:
        d = _read_raw(path)
        parts = _parts(d, path)
        if not verify(parts['pub'], _canonical(d), parts['signature']):
            raise Tampered(_altered(path, tr('signature invalide : le fichier a été modifié hors du mode '
                                             'direction')))
        got = (d, _sections_of(d, path), parts)
        if stamp:
            _CACHE.clear()
            _CACHE[stamp] = got
    _check_pin(got[0], got[2], path, settings)
    return got[0], got[1]


def sections(settings=None) -> dict | None:
    """Les sections de la boîte noire de ce poste (copie), ou None sans boîte noire. Lève `BlackBoxError` (message
    clair) si elle est introuvable, altérée ou remplacée : le devis est alors refusé."""
    s = _settings(settings)
    path = location(s)
    if path is None:
        if _pin(s).get('cle'):                           # une boîte connue dont l'emplacement a été effacé
            raise Missing(tr('Boîte noire du devis sans emplacement sur ce poste : devis refusé. Demandez à la '
                             'direction.'))
        return None
    fresh = json.loads(json.dumps(_load(path, s)[1]))
    held = getattr(s, 'box_sections', None)              # 19/12 : un BAT ouvert garde le contenu de son ouverture
    return held(fresh) if held is not None else fresh


def section(name: str, settings=None):
    """La section `name` de la boîte noire ; None sans boîte noire. Lève `BlackBoxError` si la boîte est inutilisable
    ou ne contient pas cette section (la direction doit la sceller)."""
    secs = sections(settings)
    if secs is None:
        return None
    if name not in secs:
        raise BlackBoxError(tr('La boîte noire du devis ne contient pas encore « {0} » : devis refusé. La direction '
                               'doit sceller ces réglages (mode direction).').format(label_of(name)))
    return secs[name]


def info(settings=None) -> dict:
    """État pour la fenêtre : {'etat' : 'aucune' | 'ok' | 'erreur', 'chemin', 'message', 'date', 'cle',
    'sections'}."""
    s = _settings(settings)
    path = location(s)
    out = {'etat': 'aucune', 'chemin': str(path or ''), 'message': '', 'date': '', 'cle': '', 'sections': []}
    if not active(s):
        return out
    try:
        secs = sections(s)
        d = _load(path, s)[0]
    except BlackBoxError as ex:
        out.update(etat='erreur', message=str(ex))
        return out
    out.update(etat='ok', date=str(d.get('programmee_le') or ''), cle=_pin(s).get('cle', ''),
               sections=sorted(secs or {}))
    return out


# --- mode direction -----------------------------------------------------------------------------------------------
#: mode direction ouvert dans ce processus : {'cle' : empreinte, 'graine' : clé de signature}
_SESSION: dict = {}


def from_bat(settings=None) -> bool:
    """Ces réglages sont-ils ceux, gardés, d'un BAT ouvert (`io.quote_hold`, 19/12) ? Rien ne s'y programme."""
    return getattr(_settings(settings), 'held_for_bat', False) is True


def bat_refusal() -> str:
    return tr('Le mode direction ne s’ouvre pas depuis un BAT : la boîte noire sert à tous les postes, et ce BAT garde '
              'le devis de son ouverture. Allez sur un dessin sans BAT ouvert, puis « Mise en page du devis… » '
              '(Ctrl+K pour la chercher) et « Direction… ».')


def _not_from_bat(settings) -> None:
    if from_bat(settings):
        raise BlackBoxError(bat_refusal())


def is_direction(settings=None) -> bool:
    """Le mode direction est-il ouvert pour la boîte noire de ce poste ? Jamais depuis un BAT ouvert."""
    if not _SESSION or from_bat(settings):
        return False
    pin = _pin(settings).get('cle')
    return bool(pin) and pin == _SESSION.get('cle')


def lock() -> None:
    """Ferme le mode direction (la clé de signature oubliée)."""
    _SESSION.clear()


def unlock(password: str, settings=None, previous_password: str | None = None) -> None:
    """Ouvre le mode direction. Un fichier signé d'une autre clé que celle connue du poste n'est reconnu qu'avec
    `previous_password`, le mot de passe de la boîte connue. La signature est vérifiée AVANT toute dérivation du mot
    de passe (un fichier altéré ne fait jamais attendre). Un fichier aux données altérées d'une boîte connue du poste
    s'ouvre quand même, pour que la direction le reprogramme : le sel, les tours et l'empreinte sont alors ceux
    retenus par le poste, jamais ceux du fichier ; pas un fichier à la clé abîmée. Lève `WrongPassword`, `Missing`,
    `Tampered`."""
    s = _settings(settings)
    _not_from_bat(s)
    path = location(s)
    if path is None:
        raise Missing(tr('Aucune boîte noire du devis sur ce poste.'))
    d = _read_raw(path)
    pin = _pin(s)
    first = None
    try:
        parts = _parts(d, path)                          # tours bornés
    except Tampered as ex:                               # `kdf` illisible : la clé connue du poste suffit
        first, parts = ex, _key_parts(d, pin)
        if parts is None:
            raise
    fp = fingerprint(parts['pub'])
    signed = first is None and verify(parts['pub'], _canonical(d), parts['signature'])
    try:
        if signed:
            salt, it, ref = parts['sel'], parts['iterations'], parts['verif']
        elif pin.get('cle') == fp:
            salt, it, ref = _pin_kdf(pin)
        else:
            raise ValueError('signature')
    except ValueError:
        if first is not None:
            raise first
        raise Tampered(_altered(path, tr('signature invalide : le fichier a été modifié hors du mode direction')))
    verif, wrap = _derive(password, salt, it)
    if not hmac.compare_digest(verif, ref):
        raise WrongPassword(tr('Mot de passe de la direction incorrect.'))
    seed = _xor(wrap, parts['scellee'])
    if public_key(seed) != parts['pub']:
        raise Tampered(_altered(path, tr('clé scellée abîmée')))
    if pin.get('cle') and pin['cle'] != fp:              # signée (sinon refusée plus haut) d'une autre clé
        ok = False
        if previous_password is not None:
            try:
                o_salt, o_it, o_ref = _pin_kdf(pin)
                ok = hmac.compare_digest(_derive(previous_password, o_salt, o_it)[0], o_ref)
            except ValueError:
                ok = False
        if not ok:
            raise Tampered(tr('Boîte noire du devis remplacée ({0}) : elle est signée d’une autre clé que celle '
                              'connue de ce poste. Donnez l’ancien mot de passe de la direction pour la faire '
                              'reconnaître.').format(path))
    if signed:
        new = _pin_of(d, parts)
        if pin.get('cle') == fp:
            new['revision'] = max(new['revision'], _revision(pin))   # plus ancien : la direction le reprogramme
        s.setValue(PIN_KEY, json.dumps(new))
    _SESSION.clear()                                     # champs vérifiés : seuls re-signés par program/…
    _SESSION.update(cle=fp, graine=seed, pub=parts['pub'], kdf=_kdf(salt, it), verif=_b64(ref),
                    scellee=_b64(parts['scellee']))


def replaced(settings=None) -> bool:
    """La boîte noire du poste est-elle signée d'une autre clé que celle qu'il connaît (à faire reconnaître avec
    l'ancien mot de passe) ?"""
    s = _settings(settings)
    path, pin = location(s), _pin(s).get('cle')
    if path is None or not pin:
        return False
    try:
        return fingerprint(_parts(_read_raw(path), path)['pub']) != pin
    except BlackBoxError:
        return False


def _need_direction(settings) -> None:
    _not_from_bat(settings)
    if not is_direction(settings):
        raise BlackBoxError(tr('Réservé à la direction : ouvrez d’abord le mode direction.'))


def _write(path: pathlib.Path, d: dict, seed: bytes) -> None:
    d['signature'] = _b64(sign(seed, _canonical(d)))
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_bytes(json.dumps(d, ensure_ascii=False, indent=1).encode('utf-8'))
    os.replace(tmp, path)
    _CACHE.clear()


def _pack(secs: dict) -> str:
    return _b64(zlib.compress(json.dumps(secs, ensure_ascii=False, sort_keys=True).encode('utf-8'), 9))


def _now() -> str:
    return dt.datetime.now().isoformat(timespec='seconds')


def target(path) -> pathlib.Path:
    """Le fichier de boîte noire visé par `path` : un dossier → `FILE_NAME` dedans ; sinon l'extension `.vdbn`
    imposée (création, déplacement, rejoindre — par la fenêtre comme par le code)."""
    path = pathlib.Path(path)
    if path.is_dir():
        return path / FILE_NAME
    return path if path.suffix.lower() == SUFFIX else path.with_suffix(SUFFIX)


def is_move(path, settings=None) -> bool:
    """`join(path)` déplacerait-il la boîte de ce poste (mode direction, aucun fichier à la cible) ? La fenêtre
    demande alors confirmation."""
    s = _settings(settings)
    return active(s) and is_direction(s) and not target(path).exists()


def create(path, password: str, secs: dict, settings=None) -> pathlib.Path:
    """Première programmation : la boîte noire écrite à `path` (un dossier : `FILE_NAME` dedans) avec les sections
    `secs`, le mot de passe choisi par la direction (empreinte salée seulement) ; elle devient celle du poste et le
    mode direction est ouvert. Lève `BlackBoxError` (mot de passe trop court, boîte déjà là, dossier hors
    d'atteinte)."""
    s = _settings(settings)
    _not_from_bat(s)
    if active(s):
        raise BlackBoxError(tr('Ce poste a déjà une boîte noire du devis : reprogrammez-la en mode direction.'))
    if len(str(password or '')) < MIN_PASSWORD:
        raise BlackBoxError(tr('Mot de passe trop court ({0} caractères au moins).').format(MIN_PASSWORD))
    path = target(path)
    if path.exists():
        raise BlackBoxError(tr('Une boîte noire existe déjà à cet endroit ({0}) : rejoignez-la (Emplacement…).')
                            .format(path))
    seed, salt = os.urandom(32), os.urandom(16)
    verif, wrap = _derive(password, salt, ITERATIONS)
    d = _file(dict(secs), 1, public_key(seed), _kdf(salt, ITERATIONS), _b64(verif), _b64(_xor(wrap, seed)))
    try:
        _write(path, d, seed)
    except OSError as ex:
        raise BlackBoxError(tr('Boîte noire non écrite ({0}) : {1}').format(path, ex))
    s.setValue(LOCATION_KEY, str(path))
    _load(path, s)                                       # relue : la clé retenue par le poste
    unlock(password, s)
    return path


def _file(secs: dict, revision: int, pub: bytes, kdf: dict, verif: str, sealed: str) -> dict:
    """Le contenu d'un fichier à signer : les champs de clé et d'empreinte viennent toujours de valeurs vérifiées
    (création, ou mode direction ouvert), jamais du fichier tel qu'il est lu."""
    return {'format': FORMAT, 'version': VERSION, 'programmee_le': _now(), 'revision': int(revision),
            'kdf': dict(kdf), 'verif': verif, 'cle_publique': _b64(pub), 'cle_scellee': sealed,
            'donnees': _pack(secs)}


def _signed_state(path) -> tuple[dict, int] | None:
    """(sections, révision) du fichier s'il est signé de la clé du mode direction ; None s'il est altéré ou signé
    d'une autre clé. Lève `Missing`."""
    try:
        d = _read_raw(path)
        parts = _parts(d, path)
        if parts['pub'] != _SESSION['pub'] or not verify(parts['pub'], _canonical(d), parts['signature']):
            return None
        return _sections_of(d, path), _revision(d)
    except Tampered:
        return None


def program(secs: dict, settings=None) -> str:
    """En mode direction : les sections `secs` scellées dans la boîte noire (les autres sections gardées ; celles
    d'un fichier altéré, oubliées). Seuls la clé, l'empreinte et la graine scellée vérifiées à l'ouverture du mode
    direction sont re-signées. Rend '' ou, si le fichier était altéré, le message à montrer : les autres réglages
    sont oubliés et sont à sceller de nouveau. Lève `BlackBoxError`."""
    s = _settings(settings)
    _need_direction(s)
    path = location(s)
    got = _signed_state(path)
    old, rev = got if got is not None else ({}, 0)
    old.update(secs)
    d = _file(old, max(rev, _revision(_pin(s))) + 1, _SESSION['pub'], _SESSION['kdf'], _SESSION['verif'],
              _SESSION['scellee'])
    try:
        _write(path, d, _SESSION['graine'])
    except OSError as ex:
        raise BlackBoxError(tr('Boîte noire non écrite ({0}) : {1}').format(path, ex))
    if got is not None:
        return ''
    lost = [label_of(n) for n in sources() if n not in secs]
    if POLICY_SECTION not in secs:                       # 09/12 : les états des champs aussi (repli : états d'office)
        lost.append(label_of(POLICY_SECTION))
    return tr('Le fichier de la boîte noire était altéré : les autres réglages scellés sont oubliés ({0}) ; '
              'scellez-les de nouveau depuis leur fenêtre.').format(', '.join(lost) or '—')


def change_password(new_password: str, settings=None) -> None:
    """En mode direction : nouveau mot de passe (nouveau sel ; même clé : les postes la reconnaissent). Refusé sur un
    fichier altéré (la direction le reprogramme d'abord)."""
    s = _settings(settings)
    _need_direction(s)
    if len(str(new_password or '')) < MIN_PASSWORD:
        raise BlackBoxError(tr('Mot de passe trop court ({0} caractères au moins).').format(MIN_PASSWORD))
    path = location(s)
    got = _signed_state(path)
    if got is None:
        raise Tampered(_altered(path, tr('signature invalide : scellez d’abord les réglages, puis changez le mot de '
                                         'passe')))
    secs, rev = got
    salt = os.urandom(16)
    verif, wrap = _derive(new_password, salt, ITERATIONS)
    kdf, v, sealed = _kdf(salt, ITERATIONS), _b64(verif), _b64(_xor(wrap, _SESSION['graine']))
    d = _file(secs, max(rev, _revision(_pin(s))) + 1, _SESSION['pub'], kdf, v, sealed)
    try:
        _write(path, d, _SESSION['graine'])
    except OSError as ex:
        raise BlackBoxError(tr('Boîte noire non écrite ({0}) : {1}').format(path, ex))
    _SESSION.update(kdf=kdf, verif=v, scellee=sealed)
    _load(path, s)                                       # l'empreinte retenue par le poste suit


def join(path, settings=None, notes: list | None = None) -> pathlib.Path:
    """Ce poste rejoint la boîte noire `path` (fichier existant, vérifié ; sa clé retenue ; extension `.vdbn`
    imposée, cf. `target`). Permis sans boîte noire sur le poste (cela n'ajoute que des contraintes) et pour la boîte
    déjà connue du poste (même clé, révision pas plus ancienne) quand son fichier actuel n'est plus là (le dossier
    partagé a changé de place) — jamais une copie ailleurs du fichier encore en place (une copie locale figée ne
    verrait plus les scellements suivants) ; une autre, en mode direction seulement, qui peut aussi y déplacer la
    sienne (fichier absent, cf. `is_move` : la boîte en cours y est copiée, puis l'ancien fichier RENOMMÉ en
    `….vdbn.ancien` — jamais effacé — pour que les postes qui le lisaient rejoignent le nouveau). Un renommage
    impossible est ajouté à `notes` (à montrer à la direction). Lève `BlackBoxError`."""
    s = _settings(settings)
    _not_from_bat(s)
    path = target(path)
    moved_from = None
    if active(s) and not is_direction(s):
        d = _read_raw(path)                              # même clé que celle connue : `_load` vérifie le reste
        if fingerprint(_parts(d, path)['pub']) != _pin(s).get('cle'):
            raise BlackBoxError(tr('Réservé à la direction : ouvrez d’abord le mode direction.'))
        cur = location(s)
        if cur is not None and not _same_file(cur, path) and _exists(cur):
            raise BlackBoxError(tr('La boîte noire de ce poste est toujours à sa place ({0}) : une copie ailleurs '
                                   'n’est reprise qu’en mode direction.').format(cur))
    elif active(s):
        if not path.exists():                            # déplacement : la boîte en cours (vérifiée) copiée ailleurs
            cur = location(s)
            if cur is None:
                raise Missing(tr('Aucune boîte noire du devis sur ce poste.'))
            d = dict(_load(cur, s)[0])
            try:
                _write(path, d, _SESSION['graine'])
            except OSError as ex:
                raise BlackBoxError(tr('Boîte noire non écrite ({0}) : {1}').format(path, ex))
            moved_from = cur
        try:
            d = _read_raw(path)
            if fingerprint(_parts(d, path)['pub']) != _SESSION.get('cle'):
                raise BlackBoxError(tr('Cette boîte noire n’est pas celle de la direction de ce poste ({0}).')
                                    .format(path))
        except BlackBoxError as ex:
            _drop_copy(moved_from, path, ex)
            raise
    old = str(s.value(LOCATION_KEY, '') or '')
    s.setValue(LOCATION_KEY, str(path))
    try:
        _load(path, s)
    except BlackBoxError as ex:
        s.setValue(LOCATION_KEY, old)                    # refusée : ce poste garde ce qu'il avait
        if not old:
            s.remove(LOCATION_KEY)
        _drop_copy(moved_from, path, ex)
        raise
    if moved_from is not None and not _same_file(moved_from, path):
        note = _retire(moved_from)                       # déplacée : les autres postes la rejoignent à sa place
        if note and notes is not None:
            notes.append(note)
        _CACHE.clear()
    return path


def _drop_copy(moved_from, path: pathlib.Path, ex: BlackBoxError) -> None:
    """Un déplacement manqué après l'écriture de sa copie (`moved_from` : l'ancien fichier, None hors déplacement) :
    la copie écrite à `path` est retirée ; si elle ne peut pas l'être, `BlackBoxError` le dit (avec `ex`)."""
    if moved_from is None or _same_file(moved_from, path):
        return
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError as gone:
        raise BlackBoxError(tr('{0}\nLa copie écrite pour le déplacement n’a pas pu être retirée ({1} : {2}) : '
                               'retirez-la à la main.').format(ex, path, gone)) from ex
    _CACHE.clear()


def _retire(old: pathlib.Path) -> str:
    """Renomme l'ancien fichier d'une boîte déplacée en `<nom>.ancien` (horodaté si ce nom est pris) ; rend '' ou
    le message d'échec (l'ancien fichier, toujours en place, garde les postes qui le lisent sur l'ancienne révision)."""
    dest = old.with_name(old.name + '.ancien')
    if dest.exists():
        dest = old.with_name(old.name + '.ancien-' + dt.datetime.now().strftime('%Y%m%d-%H%M%S'))
    try:
        old.rename(dest)
    except OSError as ex:
        return tr('L’ancien fichier de la boîte noire n’a pas pu être renommé ({0} : {1}) : retirez-le à la main, '
                  'sinon les postes qui le lisent encore ne verront pas les scellements suivants.').format(old, ex)
    return ''


def _same_file(a, b) -> bool:
    def norm(p):
        return os.path.normcase(os.path.abspath(str(p)))
    return norm(a) == norm(b)


def _exists(p) -> bool:
    try:
        return pathlib.Path(p).exists()
    except OSError:
        return False


def forget(settings=None, password: str | None = None) -> None:
    """Ce poste quitte la boîte noire (emplacement et clé oubliés ; le fichier reste) : en mode direction, ou — sortie
    de secours, fichier perdu ou abîmé — sur preuve du mot de passe de la direction contre l'empreinte que le poste
    garde déjà (`PIN_KEY`), sans le fichier. Le poste peut ensuite recevoir une nouvelle boîte (`create`, `join`).
    Lève `BlackBoxError`, `WrongPassword`."""
    s = _settings(settings)
    _not_from_bat(s)
    if not is_direction(s):
        if password is None:
            _need_direction(s)
        try:
            salt, it, ref = _pin_kdf(_pin(s))
        except ValueError:
            raise BlackBoxError(tr('Ce poste ne garde pas d’empreinte lisible du mot de passe de la direction : '
                                   'retrait impossible sans le mode direction.'))
        if not hmac.compare_digest(_derive(password, salt, it)[0], ref):
            raise WrongPassword(tr('Mot de passe de la direction incorrect.'))
    s.remove(LOCATION_KEY)
    s.remove(PIN_KEY)
    lock()


# --- sources : la valeur actuelle des réglages de chaque module, pour la première programmation -----------------
def _page_source(settings) -> dict:
    from . import quote_page
    return quote_page.settings_layout(settings).to_dict()


def sources() -> dict:
    """{nom de section : (libellé, valeur(réglages) → réglages actuels)} : la page du devis du cœur et les sections
    déclarées par les plugins (`Api.add_blackbox_section`)."""
    out = {PAGE_SECTION: ('Page PDF du devis et délais', _page_source)}
    try:
        from ..plugins import REGISTRY
        out.update(getattr(REGISTRY, 'blackbox_sections', {}) or {})
    except ImportError:                                  # pragma: no cover
        pass
    return out


def label_of(name: str) -> str:
    if name == POLICY_SECTION:
        return tr('Champs des techniciens')
    got = sources().get(name)
    return tr(got[0]) if got else name


def collect(settings=None) -> dict:
    """Les réglages actuels de chaque source (anciens réglages du poste) : ce que la première programmation scelle.
    Une source en défaut est laissée de côté (la direction la scellera de sa fenêtre)."""
    s = _settings(settings)
    out = {}
    for name, (_label, fn) in sources().items():
        try:
            v = fn(s)
        except Exception:                                # noqa: BLE001 — réglages d'un module illisibles
            continue
        if isinstance(v, (dict, list)):
            out[name] = json.loads(json.dumps(v))
    return out


# --- politique par champ (09/12) ------------------------------------------------------------------------------------
HIDDEN, SHOWN, FREE = 'masque', 'affiche', 'technicien'
STATES = (HIDDEN, SHOWN, FREE)
STATE_LABELS = {HIDDEN: 'Masqué', SHOWN: 'Affiché, figé', FREE: 'Laissé au technicien'}
POLICY_SECTION = 'politique'                     # section de la boîte : {section : {champ : état}}


def clean_fields(raw) -> list:
    """[(clé, libellé, état d'office)] d'une déclaration : (clé, libellé), (clé, libellé, état) ou
    {'cle', 'libelle', 'defaut'} ; un état inconnu vaut « masqué » ; une clé en double : la première gardée."""
    out, seen = [], set()
    for f in raw or ():
        if isinstance(f, dict):
            f = (f.get('cle'), f.get('libelle'), f.get('defaut'))
        try:
            key, label, *rest = f
        except (TypeError, ValueError):
            continue
        key = str(key or '').strip()
        if not key or key in seen:
            continue
        seen.add(key)
        state = rest[0] if rest and rest[0] in STATES else HIDDEN
        out.append((key, str(label or key), state))
    return out


def fields_of(name: str) -> list:
    """Les champs déclarés de la section `name` : [(clé, libellé, état d'office)]."""
    if name == PAGE_SECTION:
        from . import quote_page
        return clean_fields((k, lab, HIDDEN) for k, (lab, _attrs) in quote_page.PAGE_FIELDS.items())
    try:
        from ..plugins import REGISTRY
    except ImportError:                                  # pragma: no cover
        return []
    return clean_fields((getattr(REGISTRY, 'blackbox_fields', {}) or {}).get(name, ()))


def policy(name: str, settings=None) -> dict | None:
    """{champ : état} de la section `name` (champs déclarés, état scellé sinon celui d'office) ; None sans boîte
    noire. Lève `BlackBoxError` si elle est inutilisable."""
    secs = sections(settings)
    if secs is None:
        return None
    out = {k: d for k, _label, d in fields_of(name)}
    stored = secs.get(POLICY_SECTION)
    stored = stored.get(name) if isinstance(stored, dict) else None
    for k, v in (stored.items() if isinstance(stored, dict) else ()):
        if v in STATES:
            out[str(k)] = v
    return out


def state(name: str, key: str, settings=None) -> str:
    """L'état du champ `key` de la section `name` : « laissé au technicien » sans boîte noire (tout est libre),
    « masqué » pour un champ inconnu. Lève `BlackBoxError`."""
    got = policy(name, settings)
    return FREE if got is None else got.get(key, HIDDEN)


def set_policy(states: dict, settings=None) -> str:
    """En mode direction : {section : {champ : état}} scellé dans la boîte (les autres champs et sections gardent
    le leur). Rend '' ou le message de `program` (fichier altéré). Lève `BlackBoxError`, `ValueError` (état
    inconnu)."""
    s = _settings(settings)
    _need_direction(s)
    try:
        cur = (sections(s) or {}).get(POLICY_SECTION)
    except BlackBoxError:                                # fichier altéré : la politique est à refaire
        cur = None
    cur = json.loads(json.dumps(cur)) if isinstance(cur, dict) else {}
    for name, got in (states or {}).items():
        for k, v in (got or {}).items():
            if v not in STATES:
                raise ValueError(v)
        sec = cur.get(str(name)) if isinstance(cur.get(str(name)), dict) else {}
        sec.update({str(k): v for k, v in (got or {}).items()})
        cur[str(name)] = sec
    return program({POLICY_SECTION: cur}, s)
