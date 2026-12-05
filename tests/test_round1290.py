"""Round « rmajweb » (demande du 05/12 : « queue bouton màj peut pointer sur vectordrive.fr », puis « (pour la
version libre) ») : la source de « Mettre à jour l’application » est un dossier ou une adresse https ; d'office, pour
la version libre, le site (manifeste `maj/latest.json`, archive téléchargée, taille et empreinte SHA-256 vérifiées
avant toute décompression) ; le dossier réseau d'office n'est plus dans le cœur (un plugin fixe la sienne).

Aucun accès réseau : un site simulé (`Web`) tient lieu de `urllib.request.urlopen` ; rien n'est lancé (lanceur, sonde
du canal d'instance et quitter factices), tout dans des dossiers temporaires."""
import collections
import email.message
import hashlib
import io
import json
import os
import pathlib
import ssl
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import urllib.response
import zipfile
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rmajweb.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')
os.environ.setdefault('VECTORDRIVE_APP_UPDATE', os.path.join(tempfile.mkdtemp(), 'maj_application'))

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : la source de la mise à jour était un dossier seulement, d’office un dossier réseau'
SITE = 'https://exemple.test'
MAN = SITE + '/maj/latest.json'
ZIP_URL = 'https://telechargement.exemple.test/v9.9.9/VectorDrive-9.9.9-windows-portable.zip'
EMPTY_INI = '; VectorDrive portable : réglages enregistrés ici\n'
ENV = 'VECTORDRIVE_APP_UPDATE'


def au():
    from vectordrive import app_update
    return app_update


def auw():
    try:
        from vectordrive import app_update_web
    except ImportError:
        raise AssertionError(BEFORE) from None
    return app_update_web


def tmp() -> pathlib.Path:
    return pathlib.Path(tempfile.mkdtemp())


def portable_zip(version='9.9.9') -> bytes:
    """Une archive portable d'essai, en mémoire : VectorDrive/VectorDrive.exe (faux), VectorDrive.ini."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('VectorDrive/VectorDrive.exe', b'MZ faux ' + version.encode('ascii'))
        z.writestr('VectorDrive/VectorDrive.ini', EMPTY_INI)
        z.writestr('VectorDrive/_internal/base.txt', 'bibliotheques')
    return buf.getvalue()


class Response:
    """La réponse simulée d'une adresse : `data` lu par morceaux ; `final` : l'adresse où l'on aboutit ; `fail` :
    exception levée à la lecture après `fail_after` octets ; `on_read` : appelé à chaque lecture ; `length` : la taille
    annoncée (None : pas d'en-tête)."""

    def __init__(self, data, url, *, final=None, fail=None, fail_after=0, on_read=None, length='auto'):
        self.buf, self.url, self.final = io.BytesIO(data), url, final or url
        self.fail, self.fail_after, self.on_read = fail, fail_after, on_read
        self.headers = {} if length is None else {'Content-Length': str(len(data) if length == 'auto' else length)}
        self.closed = False

    def read(self, n=-1):
        if self.on_read is not None:
            self.on_read()
        if self.fail is not None and self.buf.tell() >= self.fail_after:
            raise self.fail
        return self.buf.read(n)

    def geturl(self):
        return self.final

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class Trickle(Response):
    """Un serveur au compte-gouttes : `read1` rend un octet après `pause` secondes."""

    def __init__(self, data, url, pause=0.05, on_read=None):
        super().__init__(data, url, on_read=on_read)
        self.pause = pause

    def read1(self, n=-1):
        if self.on_read is not None:
            self.on_read()
        time.sleep(self.pause)
        return self.buf.read(1)


class FakeNet(urllib.request.HTTPHandler, urllib.request.HTTPSHandler):
    """Le réseau simulé SOUS `urllib` (les vraies redirections de `HTTPRedirectHandler`) : adresse → (code, Location,
    contenu) ; `asked` : les adresses demandées."""

    def __init__(self, routes):
        urllib.request.HTTPSHandler.__init__(self)
        self.routes, self.asked = routes, []

    def _serve(self, req):
        url = req.full_url
        self.asked.append(url)
        code, where, body = self.routes[url]
        msg = email.message.Message()
        if where:
            msg['Location'] = where
        msg['Content-Length'] = str(len(body))
        r = urllib.response.addinfourl(io.BytesIO(body), msg, url, code)
        r.msg = 'Found' if where else 'OK'
        return r

    http_open = https_open = _serve


class Web:
    """Un site simulé, à la place de `urllib.request.urlopen` : adresse → octets, exception, ou fonction (adresse →
    `Response`). Une adresse inconnue : erreur 404. `asked` : les adresses demandées."""

    def __init__(self, pages=None):
        self.pages = dict(pages or {})
        self.asked, self.agents = [], []

    def __call__(self, req, timeout=None):
        url = getattr(req, 'full_url', req)
        self.asked.append(url)
        self.agents.append(req.get_header('User-agent') if hasattr(req, 'get_header') else '')
        page = self.pages.get(url)
        if page is None:
            raise urllib.error.HTTPError(url, 404, 'Not Found', {}, None)
        if isinstance(page, BaseException):
            raise page
        if callable(page):
            return page(url)
        return Response(page, url)


def manifest(data: bytes, **kw) -> bytes:
    d = {'version': '9.9.9', 'date': '2026-12-05', 'url': ZIP_URL, 'size': len(data),
         'sha256': hashlib.sha256(data).hexdigest(), 'notes': 'Notes <b>courtes</b>'}
    d.update(kw)
    return json.dumps({k: v for k, v in d.items() if v is not None}).encode('utf-8')


def site(version='9.9.9', data=None, **kw) -> Web:
    data = portable_zip(version) if data is None else data
    return Web({MAN: manifest(data, version=version, **kw), ZIP_URL: data})


class Source(unittest.TestCase):
    """La source d'office et son réglage : le site pour la version libre ; un plugin fixe la sienne ; un réglage
    enregistré l'emporte ; jamais le réseau ni un vrai lecteur pendant les essais."""

    def setUp(self):
        self.AU = au()
        self.assertTrue(hasattr(self.AU, 'source_of'), BEFORE)

    def test_site_is_the_default_of_the_free_version(self):
        AU = self.AU
        from vectordrive.ui.options import BY_KEY, default_of
        self.assertEqual(AU.DEFAULT_SOURCE, 'https://vectordrive.fr')
        self.assertEqual(default_of(BY_KEY['maj/dossier_source']), 'https://vectordrive.fr')
        with mock.patch.dict(os.environ):                                    # hors essais (rien n'est lu)
            del os.environ[ENV]
            self.assertEqual(AU.source_of(None), 'https://vectordrive.fr')
        self.assertIn('https', BY_KEY['maj/dossier_source'].label)           # libellé : les deux genres de source
        self.assertIn('dossier', BY_KEY['maj/dossier_source'].label)
        self.assertIn('maj/latest.json', BY_KEY['maj/dossier_source'].tip)
        self.assertIn('aucun accès au réseau', BY_KEY['maj/auto'].tip)       # rien au démarrage, d'office
        self.assertFalse(default_of(BY_KEY['maj/auto']))
        import vectordrive.ui.options as O
        for mod in (AU, O):                                                  # le dossier réseau d'office : hors du cœur
            text = pathlib.Path(mod.__file__).read_text(encoding='utf-8').replace('\\\\', '\\')
            self.assertNotIn('P:\\Partage', text)

    def test_plugin_default_and_saved_value(self):
        AU, W = self.AU, auw()
        from PySide6.QtCore import QSettings
        from vectordrive import plugins
        saved = {k: dict(v) for k, v in plugins.REGISTRY.defaults.items()}
        self.addCleanup(lambda: (plugins.REGISTRY.defaults.clear(), plugins.REGISTRY.defaults.update(saved)))
        api = plugins.Api(plugins.REGISTRY, plugins.PluginInfo(module='essai_rmajweb'))
        api.set_defaults('options', {'maj/dossier_source': 'X:\\depot'})      # le mécanisme de défauts de l'API
        st = QSettings(str(tmp() / 'r.ini'), QSettings.Format.IniFormat)
        with mock.patch.dict(os.environ):
            del os.environ[ENV]
            self.assertEqual(AU.source_of(None), 'X:\\depot')                # celle du plugin
            self.assertEqual(AU.source_of(st), 'X:\\depot')
            st.setValue('maj/dossier_source', 'D:/mien')
            self.assertEqual(AU.source_of(st), 'D:/mien')                    # un réglage enregistré l'emporte
            st.setValue('maj/dossier_source', 'https://ailleurs.test/maj')
            self.assertEqual(AU.source_of(st), 'https://ailleurs.test/maj')
            self.assertEqual(W.site_hint('X:\\absent'), '')                  # pas de site conseillé : édition
        base = pathlib.Path(os.environ[ENV])
        st.setValue('maj/dossier_source', 'x:\\DEPOT\\')                     # essais : ni le lecteur du plugin…
        self.assertEqual(AU.source_of(st), str(base / 'source'))
        st.setValue('maj/dossier_source', AU.DEFAULT_SOURCE)                 # … ni le site
        self.assertEqual(AU.source_of(st), str(base / 'source'))
        self.assertEqual(AU.source_of(None), str(base / 'source'))
        for s in ('https://vectordrive.fr', 'HTTPS://x.test/a.json', 'http://x.test'):
            self.assertTrue(W.is_web(s), s)
        for s in ('X:\\depot', '\\\\serveur\\partage', 'D:/a', '', None, pathlib.Path('C:/x')):
            self.assertFalse(W.is_web(s), s)

    def test_no_real_network_in_tests(self):
        W = auw()
        with self.assertRaises(self.AU.AppUpdateError) as cm:
            W.read('https://vectordrive.fr')
        self.assertIn('aucun accès réseau', str(cm.exception))
        with self.assertRaises(self.AU.AppUpdateError):                      # http : jamais suivi
            W.read('http://exemple.test', Web())


class Manifest(unittest.TestCase):
    """Le manifeste du site : lu, vérifié ; une version plus récente détectée (`update.look`)."""

    def setUp(self):
        self.W, self.AU = auw(), au()

    def test_manifest_read_and_checked(self):
        W = self.W
        self.assertEqual(W.manifest_url('https://vectordrive.fr'), 'https://vectordrive.fr/maj/latest.json')
        self.assertEqual(W.manifest_url('https://vectordrive.fr/'), 'https://vectordrive.fr/maj/latest.json')
        self.assertEqual(W.manifest_url('https://x.test/a/derniere.json'), 'https://x.test/a/derniere.json')
        data = portable_zip()
        web = Web({MAN: manifest(data, url='VectorDrive-9.9.9-windows-portable.zip', min_version='v1.2.0')})
        rel = W.read(SITE, web)
        self.assertEqual(rel.version, '9.9.9')
        self.assertEqual(rel.url, SITE + '/maj/VectorDrive-9.9.9-windows-portable.zip')   # relative au manifeste
        self.assertEqual((rel.size, rel.sha256), (len(data), hashlib.sha256(data).hexdigest()))
        self.assertEqual((rel.min_version, rel.edition, rel.manifest), ('1.2.0', '', MAN))
        self.assertEqual(rel.notes, 'Notes <b>courtes</b>')
        self.assertEqual(web.asked, [MAN])                                   # le manifeste seul : rien de téléchargé
        self.assertTrue(web.agents[0].startswith('VectorDrive/'))
        bad = {
            'http': manifest(data, url='http://exemple.test/a.zip'),
            'sha256': manifest(data, sha256='abc'),
            'size': manifest(data, size=None),
            'zero': manifest(data, size=0),
            'vrai': manifest(data, size=True),
            'version': manifest(data, version='neuve'),
            'url': manifest(data, url=''),
            'json': b'<html>pas un manifeste</html>',
            'liste': b'[1, 2]',
            'gros': b' ' * (W.MANIFEST_MAX + 1),
            'edition': manifest(data, edition='a/b'),
            # durcissements de la relecture : types stricts, imbrication sans fin, chiffres non ASCII, plafond
            'imbrique': b'[' * 60000,
            'size texte': manifest(data, size=str(len(data))),
            'size chiffres arabes': manifest(data, size='١٢'),
            'size reel': manifest(data, size=float(len(data))),
            'size enorme': manifest(data, size=10 ** 400),
            'plus de 2 Go': manifest(data, size=3 * 1024 ** 3),
            'url nombre': manifest(data, url=123),
            'url liste': manifest(data, url=['https://exemple.test/a.zip']),
            'url ipv6': manifest(data, url='https://[::1/a.zip'),
            'version nombre': manifest(data, version=1.5),
            'version pleine chasse': manifest(data, version='１.２.３'),
            'notes liste': manifest(data, notes=['a']),
            'min_version nombre': manifest(data, min_version=1),
        }
        for why, raw in bad.items():
            with self.subTest(why=why), self.assertRaises(self.AU.AppUpdateError) as cm:
                W.read(SITE, Web({MAN: raw}))
            self.assertTrue('refusé' in str(cm.exception) or 'refusée' in str(cm.exception), str(cm.exception))

    def test_every_redirection_stays_https(self):
        """Relecture : une redirection intermédiaire hors de https est refusée, même si la dernière revient en https
        (les vraies redirections de `urllib`, sur un réseau simulé)."""
        W, data = self.W, portable_zip()
        net = FakeNet({MAN: (302, 'http://milieu.test/m.json', b''),
                       'http://milieu.test/m.json': (302, 'https://exemple.test/fin.json', b''),
                       'https://exemple.test/fin.json': (200, None, manifest(data))})
        op = W.https_opener(net)
        with self.assertRaises(self.AU.AppUpdateError) as cm:
            W.read(SITE, lambda req, timeout=None: op.open(req, timeout=timeout))
        self.assertIn('pas en https', str(cm.exception))
        self.assertEqual(net.asked, [MAN])                                   # l'adresse http jamais demandée
        net = FakeNet({MAN: (301, 'https://cdn.exemple.test/m.json', b''),
                       'https://cdn.exemple.test/m.json': (200, None, manifest(data))})
        op = W.https_opener(net)
        rel = W.read(SITE, lambda req, timeout=None: op.open(req, timeout=timeout))   # https → https : suivie
        self.assertEqual((rel.version, net.asked), ('9.9.9', [MAN, 'https://cdn.exemple.test/m.json']))
        self.assertIs(W.OPEN, W._open_https)                                 # l'ouvreur d'office est celui-là

    def test_manifest_read_is_bounded_and_cancellable(self):
        from vectordrive.core import progress as P
        W = self.W
        slow = Web({MAN: lambda u: Trickle(manifest(portable_zip()), u)})
        with mock.patch.object(W, 'MANIFEST_DEADLINE', 0.2), self.assertRaises(self.AU.AppUpdateError) as cm:
            W.read(SITE, slow)                                               # compte-gouttes : abandon borné
        self.assertIn('ne répond pas', str(cm.exception))
        task = P.Task('essai')
        calls = []
        drip = Web({MAN: lambda u: Trickle(manifest(portable_zip()), u, pause=0.0,
                                            on_read=lambda: calls.append(1) or (len(calls) == 3 and task.cancel()))})
        token = P.attach(task)
        try:
            with self.assertRaises(P.Cancelled):                             # Annuler pendant la lecture
                W.read(SITE, drip)
        finally:
            P.detach(token)
        self.assertEqual(len(calls), 3)

    def test_newer_version_detected(self):
        from vectordrive import update
        web = site('9.9.9')
        got = update.look('', current='1.0.0', folders=[SITE], edition='', opener=web)
        self.assertIsNotNone(got.update)
        self.assertEqual((got.update.version, got.update.folder, got.update.installer), ('9.9.9', SITE, ZIP_URL))
        self.assertTrue(got.update.portable)
        self.assertEqual((got.sites, got.folders, got.errors), ([SITE], [], []))
        self.assertEqual(got.web.version, '9.9.9')
        got = update.look('', current='9.9.9', folders=[SITE], edition='', opener=site('9.9.9'))
        self.assertIsNone(got.update)                                        # à jour
        self.assertEqual((got.web.version, got.errors), ('9.9.9', []))
        got = update.look('', current='1.0.0', folders=[SITE], edition='', opener=site('9.9.9', edition='AUTRE'))
        self.assertIsNone(got.update)                                        # jamais une autre édition
        off = Web({MAN: urllib.error.URLError(OSError('getaddrinfo failed'))})
        got = update.look('', current='1.0.0', folders=[SITE], edition='', opener=off)
        self.assertIsNone(got.update)
        self.assertIn('injoignable', got.errors[0])                          # hors ligne : dit
        with mock.patch.object(self.W, 'OPEN', off), self.assertRaises(update.UpdateError):
            update.check('', current='1.0.0', folders=[SITE], edition='')    # jamais « à jour » sans avoir pu lire


class Download(unittest.TestCase):
    """Le téléchargement : taille et empreinte vérifiées avant toute décompression ; refusé ou interrompu, rien ne
    reste ; erreurs réseau dites clairement."""

    def setUp(self):
        self.W, self.AU = auw(), au()
        self.vd = tmp() / 'VD'

    def rel(self, web):
        return self.W.read(SITE, web)

    def test_download_installs_after_checks(self):
        W, AU, web = self.W, self.AU, site('9.9.9')
        inst = W.install(self.rel(web), self.vd, opener=web, special=[])
        self.assertFalse(inst.reused)
        self.assertEqual(inst.folder, self.vd / 'VectorDrive-9.9.9')
        self.assertTrue(inst.exe.is_file())
        self.assertEqual(AU.read_mark(inst.folder)['source'], ZIP_URL)      # la marque garde l'adresse
        self.assertEqual(sorted(p.name for p in (self.vd / 'zips').iterdir()), ['VectorDrive-9.9.9-portable.zip'])
        self.assertEqual(web.asked, [MAN, ZIP_URL])
        again = W.install(self.rel(web), self.vd, opener=web, special=[])    # déjà là : rien de téléchargé
        self.assertTrue(again.reused)
        self.assertEqual(web.asked, [MAN, ZIP_URL, MAN])
        self.assertEqual(sorted(p.name for p in self.vd.iterdir()), ['VectorDrive-9.9.9', 'zips'])

    def test_archive_already_downloaded_is_not_fetched_again(self):
        W, web = self.W, site('9.9.9')
        zips = self.vd / 'zips'
        zips.mkdir(parents=True)
        (zips / 'VectorDrive-9.9.9-portable.zip').write_bytes(web.pages[ZIP_URL])
        W.install(self.rel(web), self.vd, opener=web, special=[])
        self.assertEqual(web.asked, [MAN])
        other = site('9.9.8')                                                # une autre archive de ce nom : gardée
        (zips / 'VectorDrive-9.9.8-portable.zip').write_bytes(b'autre chose')
        W.install(self.rel(other), self.vd, opener=other, special=[])
        self.assertEqual((zips / 'VectorDrive-9.9.8-portable.zip.ancienne').read_bytes(), b'autre chose')

    def assert_nothing_left(self):
        self.assertFalse((self.vd / 'VectorDrive-9.9.9').exists())
        left = sorted(p.name for p in (self.vd / 'zips').iterdir()) if (self.vd / 'zips').exists() else []
        self.assertEqual(left, [])                                           # ni archive, ni téléchargement

    def test_wrong_archive_refused_before_unzip(self):
        W, AU = self.W, self.AU
        data = portable_zip()
        cases = {
            'SHA-256': Web({MAN: manifest(data, sha256=hashlib.sha256(b'autre').hexdigest()), ZIP_URL: data}),
            'plus grande': Web({MAN: manifest(data, size=len(data) - 5),
                                ZIP_URL: lambda u: Response(data, u, length=None)}),
            'annonce': Web({MAN: manifest(data), ZIP_URL: lambda u: Response(data, u, length=len(data) + 1)}),
            'incomplet': Web({MAN: manifest(data), ZIP_URL: lambda u: Response(data[:-7], u, length=None)}),
            'injoignable': Web({MAN: manifest(data), ZIP_URL: lambda u: Response(     # connexion coupée en route
                data, u, fail=ConnectionResetError('connexion réinitialisée'), fail_after=10)}),
            'pas en https': Web({MAN: manifest(data), ZIP_URL: lambda u: Response(
                data, u, final='http://miroir.test/a.zip')}),
        }
        with mock.patch.object(AU, 'install', side_effect=AssertionError('décompressée')), \
                mock.patch.object(W, 'CHUNK', 10):
            for why, web in cases.items():
                with self.subTest(why=why):
                    with self.assertRaises(AU.AppUpdateError) as cm:
                        W.install(self.rel(web), self.vd, opener=web, special=[])
                    self.assertIn(why, str(cm.exception))
                    self.assert_nothing_left()

    def test_free_space_checked_before_download(self):
        W, web = self.W, site('9.9.9')
        rel = self.rel(web)
        usage = collections.namedtuple('usage', 'total used free')
        with mock.patch.object(W.shutil, 'disk_usage', return_value=usage(10 ** 9, 10 ** 9, rel.size * 2)), \
                self.assertRaises(self.AU.AppUpdateError) as cm:
            W.install(rel, self.vd, opener=web, special=[])
        self.assertIn('Place insuffisante', str(cm.exception))
        self.assertEqual(web.asked, [MAN])                                   # rien de téléchargé
        self.assert_nothing_left()

    def test_download_removed_if_it_cannot_be_stored(self):
        W, AU = self.W, self.AU
        web = site('9.9.9')
        zips = self.vd / 'zips'
        zips.mkdir(parents=True)
        (zips / 'VectorDrive-9.9.9-portable.zip').write_bytes(b'autre chose')   # à mettre de côté…
        with mock.patch.object(AU, 'set_aside', side_effect=PermissionError(13, 'verrouillé')), \
                self.assertRaises(AU.AppUpdateError) as cm:                  # … impossible
            W.install(self.rel(web), self.vd, opener=web, special=[])
        self.assertIn('impossible à ranger', str(cm.exception))
        self.assertEqual(sorted(p.name for p in zips.iterdir()), ['VectorDrive-9.9.9-portable.zip'])
        self.assertEqual((zips / 'VectorDrive-9.9.9-portable.zip').read_bytes(), b'autre chose')
        (zips / 'VectorDrive-9.9.9-portable.zip').unlink()
        with mock.patch.object(W.os, 'replace', side_effect=PermissionError(13, 'verrouillé')), \
                self.assertRaises(AU.AppUpdateError):
            W.install(self.rel(web), self.vd, opener=web, special=[])
        self.assert_nothing_left()                                           # le .telechargement effacé

    def test_network_errors_said_clearly(self):
        W, AU = self.W, self.AU
        errors = {
            'injoignable': urllib.error.URLError(OSError('getaddrinfo failed')),
            'délai': urllib.error.URLError(TimeoutError('timed out')),
            '404': urllib.error.HTTPError(MAN, 404, 'Not Found', {}, None),
            'proxy': urllib.error.HTTPError(MAN, 407, 'Proxy Authentication Required', {}, None),
            '503': urllib.error.HTTPError(MAN, 503, 'Service Unavailable', {}, None),
            'certificat': urllib.error.URLError(ssl.SSLCertVerificationError(1, 'certificate verify failed')),
        }
        for why, ex in errors.items():
            with self.subTest(why=why), self.assertRaises(AU.AppUpdateError) as cm:
                W.read(SITE, Web({MAN: ex}))
            self.assertIn(why, str(cm.exception))
            self.assertIn('Rien n’a été changé', str(cm.exception))

    def test_cancel_removes_the_partial_download(self):
        from vectordrive.core import progress as P
        W, AU = self.W, self.AU
        data = portable_zip()
        task = P.Task('essai')
        reads = []

        def opened(url):
            return Response(data, url, on_read=lambda: reads.append(1) or (len(reads) == 3 and task.cancel()))
        web = Web({MAN: manifest(data), ZIP_URL: opened})
        rel = self.rel(web)
        token = P.attach(task)
        try:
            with mock.patch.object(W, 'CHUNK', 16), self.assertRaises(P.Cancelled):
                W.install(rel, self.vd, opener=web, special=[])
        finally:
            P.detach(token)
        self.assertGreater(task.fraction, 0)                                 # l'avancement suivait
        self.assertIn('Téléchargement', task.text)
        self.assert_nothing_left()
        with self.assertRaises(AU.AppUpdateError):                           # dossier VD refusé : rien d'écrit
            W.install(rel, pathlib.Path(self.vd.anchor), opener=web, special=[])


class Window(unittest.TestCase):
    """`MainWindow.app_update` avec une source web ; la source dossier inchangée ; la confirmation."""

    @classmethod
    def setUpClass(cls):
        from vectordrive.ui.main_window import MainWindow
        cls.w = MainWindow()
        if not cls.w.docs:
            cls.w.new_document()

    @classmethod
    def tearDownClass(cls):
        w = cls.w
        for t in w.docs:
            t.modified = False
        w.modified = False
        w.close()
        w.deleteLater()
        app.processEvents()

    def setUp(self):
        self.AU, self.W = au(), auw()
        for name in ('run_powershell', 'launch', 'answers'):
            p = mock.patch.object(self.AU, name, side_effect=AssertionError('processus lancé dans un essai'))
            p.start()
            self.addCleanup(p.stop)
        self.box = tmp()
        self.vd = self.box / 'VD'
        self.launched, self.quits = [], []
        self.addCleanup(lambda: setattr(self.w, '_closing', False))

    def params(self, **kw):
        base = {'source': SITE, 'dossier': self.vd, 'ok': True, 'raccourcis': False,
                'lanceur': lambda exe: self.launched.append(exe) or True, 'sonde': lambda: bool(self.launched),
                'delai': 0.3, 'quitter': lambda: self.quits.append(1) or setattr(self.w, '_closing', True)}
        base.update(kw)
        return base

    def test_installs_from_the_site(self):
        web = site('999.5.0')
        res = self.w.app_update(self.params(urlopen=web), exec_dialog=False)
        exe = self.vd / 'VectorDrive-999.5.0' / 'VectorDrive' / 'VectorDrive.exe'
        self.assertEqual((res['etat'], res['demarrage']), ('lance', 'ok'))
        self.assertTrue(exe.is_file())
        self.assertTrue((self.vd / 'zips' / 'VectorDrive-999.5.0-portable.zip').is_file())
        self.assertEqual(self.launched, [exe])
        self.assertEqual(self.quits, [1])
        self.assertEqual(web.asked, [MAN, ZIP_URL])

    def test_offline_wrong_archive_up_to_date_too_old(self):
        w = self.w
        off = Web({MAN: urllib.error.URLError(OSError('getaddrinfo failed'))})
        res = w.app_update(self.params(urlopen=off), exec_dialog=False)
        self.assertEqual(res['etat'], 'erreur')                              # hors ligne : dit, rien de cassé
        self.assertIn('injoignable', res['message'])
        self.assertIn('injoignable', w.statusBar().currentMessage())
        data = portable_zip('999.6.0')
        bad = Web({MAN: manifest(data, version='999.6.0', sha256='0' * 64), ZIP_URL: data})
        res = w.app_update(self.params(urlopen=bad), exec_dialog=False)
        self.assertEqual(res['etat'], 'erreur')                              # empreinte fausse : refusée
        self.assertIn('SHA-256', res['message'])
        self.assertFalse((self.vd / 'VectorDrive-999.6.0').exists())
        self.assertEqual(list((self.vd / 'zips').iterdir()), [])
        old = site('0.0.1')
        self.assertEqual(w.app_update(self.params(urlopen=old), exec_dialog=False)['etat'], 'a_jour')
        self.assertEqual(old.asked, [MAN])                                   # rien de téléchargé
        far = site('999.7.0', min_version='999.0.0')
        res = w.app_update(self.params(urlopen=far), exec_dialog=False)
        self.assertEqual(res['etat'], 'trop_ancienne')
        self.assertIn(SITE, res['message'])
        self.assertEqual(far.asked, [MAN])
        self.assertEqual((self.launched, self.quits), ([], []))

    def test_folder_source_unchanged(self):
        src = self.box / 'partage'
        src.mkdir()
        (src / 'VectorDrive-999.8.0-portable.zip').write_bytes(portable_zip('999.8.0'))
        with mock.patch.object(self.W, 'OPEN', side_effect=AssertionError('réseau')):
            res = self.w.app_update(self.params(source=src), exec_dialog=False)
        self.assertEqual(res['etat'], 'lance')
        self.assertTrue((self.vd / 'VectorDrive-999.8.0' / 'VectorDrive' / 'VectorDrive.exe').is_file())
        res = self.w.app_update(self.params(source=self.box / 'absent'), exec_dialog=False)
        self.assertEqual(res['etat'], 'erreur')                              # injoignable : le site conseillé
        self.assertIn('https://vectordrive.fr', res['message'])

    def test_confirmation_shows_the_site_as_plain_text(self):
        from PySide6.QtCore import Qt
        from vectordrive.ui.app_update_dialog import AppUpdateDialog
        rel = self.W.read(SITE, site('999.9.0'))
        dlg = AppUpdateDialog(self.w, self.AU.Found(rel.url, rel.version, ''), self.vd / 'VectorDrive-999.9.0',
                              zips=self.vd / 'zips', web=rel)
        self.addCleanup(dlg.deleteLater)
        self.assertIn(ZIP_URL, dlg.origin.text())
        self.assertIn('SHA-256', dlg.origin.text())
        self.assertEqual(dlg.origin.textFormat(), Qt.TextFormat.PlainText)
        self.assertEqual(dlg.notes.text(), 'Notes <b>courtes</b>')
        self.assertEqual(dlg.notes.textFormat(), Qt.TextFormat.PlainText)    # jamais lu comme du HTML

    def test_network_texts_shown_as_plain_text(self):
        from PySide6.QtWidgets import QMessageBox
        W, w = self.W, self.w
        self.assertEqual(W.plain('Site injoignable : délai'), 'Site injoignable : délai')   # tel quel
        self.assertEqual(W.plain('a <b>gras</b> & c\nd'), '<p style="white-space:pre-wrap">a &lt;b&gt;gras&lt;/b&gt; '
                                                          '&amp; c\nd</p>')
        bad = Web({MAN: urllib.error.HTTPError(MAN, 500, '<img src="https://pistage.test/x.png">', {}, None)})
        with mock.patch.object(QMessageBox, 'warning') as box:
            res = w.app_update(self.params(urlopen=bad))                     # à l'écran : la boîte d'erreur
        self.assertEqual(res['etat'], 'erreur')
        shown = box.call_args[0][2]
        self.assertIn('&lt;img', shown)
        self.assertNotIn('<img', shown)
        w._upd_silent = False
        with mock.patch.object(QMessageBox, 'warning') as box:
            w._update_failed('Site <b>x</b> injoignable')
        self.assertNotIn('<b>', box.call_args[0][2])

    def test_check_goes_to_the_site(self):
        from vectordrive import update
        w = self.w
        w.settings.setValue('maj/dossier_source', SITE)
        self.addCleanup(lambda: w.settings.remove('maj/dossier_source'))
        self.assertEqual(w._update_sources()[1], [SITE])
        calls = []
        w.app_update = lambda params=None, exec_dialog=True: calls.append(params) or {'etat': 'vu'}
        self.addCleanup(lambda: w.__dict__.pop('app_update', None))
        got = update.look('', current='1.0.0', folders=[SITE], edition='', opener=site('999.9.0'))
        w._upd_silent = False
        self.assertEqual(w._update_found(got), {'etat': 'vu'})
        self.assertEqual(calls, [{'source': SITE}])                          # la mise à jour, sa confirmation
        got = update.look('', folders=[SITE], edition='', opener=site('0.0.1'))
        text = w._update_seen(got)
        self.assertIn('à jour', text)
        self.assertIn(MAN, text)
        self.assertIn('0.0.1', text)


if __name__ == '__main__':
    unittest.main()
