"""Mise à jour de l'application par le site (demande du 05/12 : « queue bouton màj peut pointer sur vectordrive.fr »,
« (pour la version libre) »).

La source de « Mettre à jour l’application » (F10 › Mises à jour, réglage `maj/dossier_source`, `app_update.source_of`)
est un dossier (local ou réseau : `app_update.scan`, comme avant) ou une adresse https. D'office, pour la version
libre : le site `https://vectordrive.fr` (`app_update.DEFAULT_SOURCE`) ; un plugin d'édition fixe la sienne par
`api.set_defaults('options', {'maj/dossier_source': …})` ; un réglage enregistré par l'utilisateur l'emporte toujours.

Une adresse : son petit manifeste `maj/latest.json` (une adresse qui finit par `.json` : ce manifeste même) :

    {"version": "1.140.0", "date": "2026-12-03",
     "url": "https://github.com/…/releases/download/v1.140.0/VectorDrive-1.140.0-windows-portable.zip",
     "size": 104830436, "sha256": "…", "notes": "…", "min_version": "1.0.0"}

Types stricts : `version`, `url`, `sha256` (et `date`, `notes`, `min_version`, `edition` s'ils sont là) sont des
chaînes, `size` un entier JSON (2 Go au plus, `MAX_SIZE`) ; versions en chiffres ASCII. `url` (absolue, ou relative
au manifeste) et chaque redirection, intermédiaire comprise (`HttpsOnlyRedirect`) : https seulement. `edition`
(facultatif, vide d'office : la version libre) : jamais une autre édition que celle qui tourne. `min_version`
(facultatif) : la plus ancienne version qui peut se mettre à jour d'elle-même vers celle-ci (en deçà : à télécharger
à la main). `notes` : texte simple, montré tel quel (jamais comme du HTML : `plain`).

La lecture du manifeste est annulable et bornée dans le temps (`MANIFEST_DEADLINE`, même face à un serveur au
compte-gouttes). L'archive est téléchargée par morceaux (avancement, Annuler : `core.progress`) dans `zips/` du
dossier VD, sous un nom provisoire (`….telechargement`), après un contrôle de la place libre ; sa taille puis son
empreinte SHA-256 sont vérifiées AVANT toute décompression, puis elle suit le chemin de la mise à jour par dossier
(`app_update.install` : `check_archive`, dossier provisoire marqué, renommage ; reprise des réglages, onglets passés,
relance : `MainWindow.app_update`). Une archive refusée, un téléchargement interrompu ou impossible à ranger
n'efface que ce nom provisoire ; rien d'autre n'est touché. Une version déjà dans le dossier VD, ou son archive déjà
téléchargée (même taille, même empreinte), n'est pas téléchargée de nouveau.

Réseau : aucun appel au démarrage, sauf si « Rechercher les mises à jour au démarrage » (`maj/auto`, décochée
d'office) est cochée — alors une seule lecture discrète du manifeste ; rien n'est jamais téléchargé sans accord (la
confirmation de `MainWindow.app_update` vient avant). Hors ligne, proxy, pare-feu, certificat refusé, site muet,
erreur HTTP, manifeste faux : `AppUpdateError` au texte clair, rien n'est changé. Le proxy est celui du système
(`urllib`). Essais (`VECTORDRIVE_APP_UPDATE`) : sans ouvreur injecté (`opener`), aucun accès réseau.
"""
from __future__ import annotations

import hashlib
import html
import http.client
import json
import os
import pathlib
import re
import shutil
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import NamedTuple

from . import __version__
from . import app_update as AU
from .core import progress as P
from .i18n import tr
from .update import sha256_file

#: le manifeste, sous l'adresse du site
MANIFEST = 'maj/latest.json'
#: attente d'une réponse (s) : ouverture, puis chaque morceau lu
TIMEOUT = 20.0
#: durée totale (s) au-delà de laquelle la lecture du manifeste est abandonnée (serveur au compte-gouttes)
MANIFEST_DEADLINE = 60.0
#: un manifeste plus gros est refusé (ce n'en est pas un)
MANIFEST_MAX = 64 * 1024
#: une archive annoncée plus grosse est refusée
MAX_SIZE = 2 * 1024 ** 3
#: place libre demandée avant de télécharger : tant de fois la taille de l'archive (elle, puis sa décompression)
ROOM = 4
#: notes gardées (caractères)
NOTES_MAX = 2000
#: taille d'un morceau lu (l'avancement et Annuler entre deux)
CHUNK = 1 << 16
#: suffixe de l'archive en cours de téléchargement, dans `zips/`
PART = '.telechargement'
_SHA = re.compile(r'^[0-9a-f]{64}$')
_VERSION = re.compile(AU.VERSION_RE, re.ASCII)


class Release(NamedTuple):
    """La dernière version que publie le site (`read`) : `url` de l'archive (https), `size` en octets, `sha256` en
    minuscules, `manifest` : l'adresse du manifeste lu."""
    version: str
    url: str
    size: int
    sha256: str
    manifest: str
    date: str = ''
    notes: str = ''
    min_version: str = ''
    edition: str = ''


def is_web(source) -> bool:
    """`source` est une adresse (http ou https — seule https est suivie), pas un dossier."""
    return urllib.parse.urlparse(str(source or '').strip()).scheme.lower() in ('http', 'https')


def manifest_url(source) -> str:
    """L'adresse du manifeste d'une source web : `<source>/maj/latest.json`, ou la source même si elle finit par
    `.json`."""
    s = str(source).strip()
    if urllib.parse.urlparse(s).path.lower().endswith('.json'):
        return s
    return s.rstrip('/') + '/' + MANIFEST


def site_hint(source) -> str:
    """Le conseil ajouté quand le dossier réglé est injoignable : le site, s'il est la source d'office (version libre,
    sans plugin qui en fixe une autre) et que `source` n'est pas déjà une adresse ; sinon ''."""
    from .plugins import default
    office = str(default('options', AU.SOURCE_KEY, AU.DEFAULT_SOURCE) or '')
    if not is_web(office) or is_web(source):
        return ''
    return ' ' + tr('Pour chercher plutôt sur le site de VectorDrive : écrire {0} dans F10 › Mises à jour (« Où '
                    'chercher la dernière version »).').format(office)


def plain(text) -> str:
    """Un message pour `QMessageBox` (qui devine le HTML) : tel quel s'il n'a ni « < » ni « & », sinon échappé — une
    adresse, une raison HTTP ou des notes venues du réseau ne sont jamais interprétées."""
    text = str(text)
    if '<' not in text and '&' not in text:
        return text
    return '<p style="white-space:pre-wrap">' + html.escape(text) + '</p>'


def _is_https(url) -> bool:
    return urllib.parse.urlparse(str(url)).scheme.lower() == 'https'


def _https(url: str) -> None:
    if not _is_https(url):
        raise AU.AppUpdateError(tr('Adresse refusée : {0} — les mises à jour par Internet passent seulement par '
                                   'https.').format(url))


class HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    """Les redirections : chacune, intermédiaire comprise, doit rester en https (sinon `AppUpdateError`)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urljoin(req.full_url, newurl)
        if not _is_https(target):
            raise AU.AppUpdateError(tr('Adresse refusée : {0} renvoie vers {1}, qui n’est pas en https.').format(
                req.full_url, target))
        return super().redirect_request(req, fp, code, msg, headers, target)


def https_opener(*handlers) -> urllib.request.OpenerDirector:
    """L'ouvreur de `urllib` (proxy du système) qui refuse toute redirection hors de https ; `handlers` : en plus
    (essais)."""
    return urllib.request.build_opener(HttpsOnlyRedirect, *handlers)


def _open_https(req, timeout=TIMEOUT):
    return https_opener().open(req, timeout=timeout)


#: l'ouvreur d'office (`_open_https`) ; pendant les essais, il est refusé (un ouvreur injecté, ou ceci remplacé, passe)
OPEN = _open_https


def net_error(ex, url: str) -> AU.AppUpdateError:
    """Une erreur réseau dite clairement : site introuvable, proxy, certificat, délai, hors ligne."""
    host = urllib.parse.urlparse(url).netloc or url
    if isinstance(ex, urllib.error.HTTPError):
        if ex.code == 404:
            text = tr('{0} est introuvable sur le site (erreur 404).').format(url)
        elif ex.code == 407:
            text = tr('Le proxy demande une identification (erreur 407) : la régler dans Windows, ou déposer '
                      'l’archive dans un dossier choisi comme source (F10 › Mises à jour).')
        else:
            text = tr('Le site {0} a répondu par une erreur {1}.').format(host, f'{ex.code} {ex.reason or ""}'.strip())
    else:
        why = getattr(ex, 'reason', None) or ex
        if isinstance(why, ssl.SSLError):
            text = tr('Connexion sécurisée à {0} refusée (certificat non reconnu ; un proxy filtrant ?) : {1}').format(
                host, why)
        elif isinstance(why, TimeoutError):
            text = tr('{0} ne répond pas (délai dépassé) : connexion lente, hors ligne ou proxy ?').format(host)
        else:
            text = tr('Site {0} injoignable (hors ligne, proxy ou pare-feu ?) : {1}').format(host, why)
    return AU.AppUpdateError(text + ' ' + tr('Rien n’a été changé.'))


def _open(url: str, opener=None, timeout: float = TIMEOUT):
    """La réponse à une adresse https (en-tête `User-Agent` de VectorDrive) ; erreurs : `net_error`. `opener` :
    d'office `OPEN` (proxy du système, redirections en https seulement)."""
    _https(url)
    P.check()
    if opener is None:
        opener = OPEN
        if os.environ.get(AU.ENV) and opener is _open_https:
            raise AU.AppUpdateError(tr('Essais : aucun accès réseau ({0}).').format(url))
    req = urllib.request.Request(url, headers={'User-Agent': f'VectorDrive/{__version__}', 'Accept': '*/*'})
    try:
        r = opener(req, timeout=timeout)
    except (AU.AppUpdateError, P.Cancelled):
        raise
    except (OSError, http.client.HTTPException, ValueError) as ex:   # URLError, HTTPError, délai, certificat
        raise net_error(ex, url) from ex
    final = str(getattr(r, 'geturl', lambda: url)() or url)
    if not _is_https(final):                             # second garde-fou : l'adresse où l'on a abouti
        r.close()
        raise AU.AppUpdateError(tr('Adresse refusée : {0} renvoie vers {1}, qui n’est pas en https.').format(
            url, final))
    return r


def _chunk(r, url: str, n: int, some: bool = False) -> bytes:
    """Un morceau lu ; `some` : ce qui est déjà arrivé (`read1`), sans attendre d'en avoir `n`."""
    try:
        read = getattr(r, 'read1', None) if some else None
        return (read or r.read)(n)
    except (OSError, http.client.HTTPException) as ex:          # coupure, délai pendant la lecture
        raise net_error(ex, url) from ex


def _length(r) -> int | None:
    """La taille annoncée par le site (`Content-Length`), ou None."""
    headers = getattr(r, 'headers', None)
    try:
        v = str(headers.get('Content-Length')).strip() if headers is not None else ''
        return int(v) if v.isascii() and v.isdigit() else None
    except (TypeError, ValueError):
        return None


def _read_manifest(r, url: str) -> bytes:
    """Le manifeste lu par petits morceaux, `MANIFEST_MAX` + 1 octets au plus : Annuler entre deux, abandon après
    `MANIFEST_DEADLINE` secondes en tout."""
    end = time.monotonic() + MANIFEST_DEADLINE
    out = bytearray()
    while len(out) <= MANIFEST_MAX:
        P.check()
        if time.monotonic() > end:
            host = urllib.parse.urlparse(url).netloc or url
            raise AU.AppUpdateError(tr('{0} ne répond pas (délai dépassé) : connexion lente, hors ligne ou proxy ?')
                                    .format(host) + ' ' + tr('Rien n’a été changé.'))
        got = _chunk(r, url, min(4096, MANIFEST_MAX + 1 - len(out)), some=True)
        if not got:
            break
        out += got
    return bytes(out)


def _text(data: dict, key: str, bad, required: bool = False) -> str:
    """Un champ texte du manifeste : une chaîne (absent ou null : '' s'il est facultatif), sinon refusé."""
    v = data.get(key)
    if v is None and not required:
        return ''
    if not isinstance(v, str) or (required and not v.strip()):
        bad(tr('« {0} » absente ou n’est pas un texte').format(key))
    return v.strip()


def read(source, opener=None) -> Release:
    """Le manifeste de la source web, lu et vérifié (version, adresse https de l'archive, taille, empreinte ; version
    minimale et édition facultatives ; types stricts). Refusé : `AppUpdateError`. À appeler dans un fil."""
    url = manifest_url(source)

    def bad(detail: str):
        raise AU.AppUpdateError(tr('Manifeste de mise à jour {0} refusé : {1}.').format(url, detail))

    with _open(url, opener) as r:
        raw = _read_manifest(r, url)
    if len(raw) > MANIFEST_MAX:
        bad(tr('plus de 64 Kio'))
    try:
        data = json.loads(raw.decode('utf-8-sig'))
    except (ValueError, RecursionError) as ex:           # UnicodeDecodeError compris ; imbrication sans fin
        bad(tr('JSON illisible ({0})').format(ex.__class__.__name__ if isinstance(ex, RecursionError) else ex))
    if not isinstance(data, dict):
        bad(tr('ce n’est pas un objet JSON'))
    version = _text(data, 'version', bad, True).lstrip('vV')
    if not _VERSION.fullmatch(version):
        bad(tr('« version » absente ou mal formée'))
    link = _text(data, 'url', bad, True)
    try:
        link = urllib.parse.urljoin(url, link)
    except ValueError as ex:
        bad(tr('« url » mal formée ({0})').format(ex))
    _https(link)
    size = data.get('size')
    if type(size) is not int or size <= 0:               # un entier JSON seulement (ni texte, ni booléen, ni réel)
        bad(tr('« size » absente ou mal formée (un nombre d’octets)'))
    if size > MAX_SIZE:
        bad(tr('archive annoncée de plus de 2 Go'))
    sha = _text(data, 'sha256', bad, True).lower()
    if not _SHA.match(sha):
        bad(tr('« sha256 » absente ou mal formée (64 chiffres hexadécimaux)'))
    low = _text(data, 'min_version', bad).lstrip('vV')
    if low and not _VERSION.fullmatch(low):
        bad(tr('« min_version » mal formée'))
    ed = _text(data, 'edition', bad)
    if AU._BAD_NAME.search(ed):
        bad(tr('« edition » mal formée'))
    return Release(version, link, size, sha, url, _text(data, 'date', bad)[:40],
                   _text(data, 'notes', bad)[:NOTES_MAX], low, ed)


def download(rel: Release, part, opener=None) -> None:
    """L'archive de `rel` écrite dans `part`, par morceaux (avancement de 0 à la moitié, Annuler) ; refusée dès
    qu'elle dépasse la taille annoncée, puis vérifiée : taille exacte, empreinte SHA-256. Refusée, interrompue ou
    annulée : `part` est effacé (et lui seul)."""
    part = pathlib.Path(part)
    h = hashlib.sha256()
    done = 0
    try:
        part.unlink(missing_ok=True)                     # reste d'un téléchargement interrompu
        with _open(rel.url, opener) as r, open(part, 'xb') as fo:
            told = _length(r)
            if told is not None and told != rel.size:
                raise AU.AppUpdateError(tr('Archive refusée : le site annonce {0} octets, le manifeste {1} ; rien '
                                           'n’est installé.').format(told, rel.size))
            total = max(1, round(rel.size / 1e6))
            while True:
                chunk = _chunk(r, rel.url, CHUNK)
                if not chunk:
                    break
                done += len(chunk)
                if done > rel.size:
                    raise AU.AppUpdateError(tr('Archive refusée : plus grande que la taille annoncée par le manifeste '
                                               '({0} octets) ; rien n’est installé.').format(rel.size))
                h.update(chunk)
                fo.write(chunk)
                AU._report(0.5 * done / rel.size, tr('Téléchargement : {0} / {1} Mo').format(round(done / 1e6), total))
        if done != rel.size:
            raise AU.AppUpdateError(tr('Téléchargement incomplet : {0} octets reçus sur {1} (connexion coupée ?) ; '
                                       'rien n’est installé.').format(done, rel.size))
        if h.hexdigest() != rel.sha256:
            raise AU.AppUpdateError(tr('Empreinte SHA-256 incorrecte : l’archive téléchargée n’est pas celle '
                                       'qu’annonce le manifeste ; refusée, rien n’est installé.'))
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def _verified(path: pathlib.Path, rel: Release) -> bool:
    """`path` est déjà l'archive de `rel` : même taille, même empreinte (jamais un lien)."""
    try:
        if not path.is_file() or AU._is_link(path) or path.stat().st_size != rel.size:
            return False
        return sha256_file(path) == rel.sha256
    except OSError:
        return False


def _room(folder: pathlib.Path, rel: Release) -> None:
    """Assez de place libre pour l'archive et sa décompression (`ROOM` fois sa taille), sinon `AppUpdateError` ; place
    illisible : pas de refus (la copie dira l'erreur)."""
    try:
        free = shutil.disk_usage(folder).free
    except OSError:
        return
    need = ROOM * rel.size
    if free < need:
        raise AU.AppUpdateError(tr('Place insuffisante dans {0} : {1} Mo libres, il en faut environ {2} (archive et '
                                   'décompression) ; rien n’est téléchargé.').format(
                                       folder, free // 10 ** 6, -(-need // 10 ** 6)))


def install(rel: Release, versions_dir, *, opener=None, special=None) -> AU.Installed:
    """Met la version du site en place dans le dossier VD : déjà là (marquée) — reprise telle quelle, rien de
    téléchargé ; sinon l'archive téléchargée dans `zips/` (`download` : place libre, taille et empreinte vérifiées),
    à son nom d'archive portable (une autre archive de ce nom y est mise de côté, jamais effacée), puis
    `app_update.install` (vérification, décompression, marque qui garde l'adresse d'origine). Annulable."""
    root = pathlib.Path(versions_dir)
    problem = AU.unsafe_root(root, special=special)
    if problem:
        raise AU.AppUpdateError(problem)
    if not _VERSION.fullmatch(rel.version) or AU._BAD_NAME.search(rel.edition):
        raise AU.AppUpdateError(tr('Archive sans numéro de version : {0}').format(rel.url))
    dest = AU.version_folder(root, rel.version, rel.edition)
    zips = root / AU.ZIPS
    kept = zips / AU.zip_name(rel.version, rel.edition)
    if os.path.lexists(dest):                            # déjà là : reprise (marquée) ou refus, sans téléchargement
        return AU.install(kept, root, version=rel.version, edition=rel.edition, special=special)
    try:
        if AU._is_link(zips):
            raise OSError(tr('« zips » est un lien'))
        zips.mkdir(parents=True, exist_ok=True)
    except OSError as ex:
        raise AU.AppUpdateError(tr('Dossier VD inutilisable : {0}').format(f'{root} ({ex.strerror or ex})')) from ex
    if not _verified(kept, rel):                         # pas déjà téléchargée
        _room(zips, rel)
        part = kept.with_name(kept.name + PART)
        download(rel, part, opener)
        try:
            if os.path.lexists(kept):                    # une autre archive de ce nom : gardée, à côté
                AU.set_aside(kept)
            os.replace(part, kept)
        except BaseException as ex:                      # rangement impossible : le téléchargement est effacé
            part.unlink(missing_ok=True)
            if isinstance(ex, OSError):
                raise AU.AppUpdateError(tr('Archive téléchargée mais impossible à ranger dans {0} : {1} ; rien n’est '
                                           'installé.').format(zips, ex.strerror or ex)) from ex
            raise
    return AU.install(kept, root, version=rel.version, edition=rel.edition, special=special, origin=rel.url)
