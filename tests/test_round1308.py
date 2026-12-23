"""Round rdevis2 (demande du 08/12 soir) : « Création d'une boite noire à parametres figés pour le devisage, devis
totalemet programmable pour la direction, non pour users. Cases à cocher pour les 3 types de délais eux aussi
paramétrables et présents dans un devis à choix multiple (pdf fillable); ». Données inventées ; les mots de passe
d'essai sont tirés au hasard à chaque lancement (`secrets`), jamais écrits ici."""
import tests  # noqa: F401  (dossiers du poste redirigés)
import atexit
import json
import os
import pathlib
import re
import secrets
import shutil
import tempfile
import types
import unittest
import zipfile
from unittest import mock

TMP = tempfile.mkdtemp()                                 # effacé à la fin
atexit.register(shutil.rmtree, TMP, True)
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(TMP, 'rdevis2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', os.path.join(TMP, 'session'))
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pypdf import PdfReader  # noqa: E402

from vectordrive.core import geom  # noqa: E402
from vectordrive.core.document import Document, Shape  # noqa: E402
from vectordrive.io import proof  # noqa: E402
from vectordrive.plugins import REGISTRY, Api, PluginInfo  # noqa: E402

app = QApplication.instance() or QApplication([])
BEFORE = 'avant : pas de boîte noire du devis ni de délais à cocher'
PASS, PASS2, OTHER, WRONG = (secrets.token_urlsafe(12) for _ in range(4))   # mots de passe d'essai, au hasard
SHORT = secrets.token_urlsafe(3)                         # 4 caractères : trop court
#: 2 × 10 € + 1 × 30 € → 50 € HT
DATA = {'numero': 'D-7', 'date': '08/12/2026', 'client': 'Client essai',
        'lignes': [{'designation': 'Plaque gravée', 'quantite': 2, 'prix_unitaire': 10.0},
                   {'designation': 'Préparation', 'quantite': 1, 'prix_unitaire': 30.0}]}


def bb():
    try:
        from vectordrive.io import blackbox
    except ImportError:
        raise AssertionError(BEFORE)
    return blackbox


def qp():
    from vectordrive.io import quote_page
    if not hasattr(quote_page, 'DELAY_KEYS'):
        raise AssertionError(BEFORE)
    return quote_page


def two_squares():
    d = Document()
    d.plate = None
    d.add(Shape(path=geom.Path([geom.rect(0, 0, 20, 20)])))
    d.add(Shape(path=geom.Path([geom.rect(40, 0, 20, 20)])))
    return d


def bat_info(**kw):
    kw.setdefault('title_block', False)
    kw.setdefault('legend', False)
    kw.setdefault('orientation', 'portrait')
    return proof.ProofInfo(**kw)


def with_delays(**kw):
    d = json.loads(json.dumps(DATA))
    d['delais'] = kw.get('delais', [{'cle': 'standard', 'total': 100.0}, {'cle': 'eco', 'total': 90.0},
                                    {'cle': 'garanti', 'total': 150.0}])
    return d


class Base(unittest.TestCase):
    """Réglages d'un poste dans un fichier à part, PBKDF2 allégé pour les essais, mode direction fermé à la fin."""

    def setUp(self):
        B = bb()
        self.B = B
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)                      # en dernier (après les fenêtres)
        self.share = self.dir / 'partage'
        self.share.mkdir()
        self.s = self.station('poste1')
        p = mock.patch.object(B, 'ITERATIONS', 1000)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(B.lock)
        self.addCleanup(B._CACHE.clear)
        self.old = (list(REGISTRY.quotes), dict(REGISTRY.blackbox_sections)
                    if hasattr(REGISTRY, 'blackbox_sections') else None)

    def tearDown(self):
        REGISTRY.quotes[:] = self.old[0]
        if self.old[1] is not None:
            REGISTRY.blackbox_sections.clear()
            REGISTRY.blackbox_sections.update(self.old[1])

    def station(self, name):
        return QSettings(str(self.dir / f'{name}.ini'), QSettings.Format.IniFormat)

    def make(self, secs=None, settings=None, folder=None, password=PASS):
        return self.B.create(folder or self.share, password, secs if secs is not None else
                             {'devis_page': {'tva': 5.5}, 'essai': {'taux': 241.5}}, settings or self.s)

    def rewrite(self, path, fn):
        d = json.loads(path.read_text(encoding='utf-8'))
        fn(d)
        path.write_text(json.dumps(d), encoding='utf-8')
        self.B._CACHE.clear()


# --- Ed25519 ----------------------------------------------------------------------------------------------------
class Signature(unittest.TestCase):

    def test_rfc8032_vectors(self):
        B = bb()
        for seed, pub, msg, sig in (
                ('9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60',
                 'd75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a', '',
                 'e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25'
                 'bf5f0595bbe24655141438e7a100b'),
                ('4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb',
                 '3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c', '72',
                 '92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2'
                 'eaeb4302aeeb00d291612bb0c00')):
            seed, pub, msg, sig = (bytes.fromhex(x) for x in (seed, pub, msg, sig))
            self.assertEqual(B.public_key(seed), pub)
            self.assertEqual(B.sign(seed, msg), sig)
            self.assertTrue(B.verify(pub, msg, sig))
            self.assertFalse(B.verify(pub, msg + b'x', sig))                # message changé
            bad = bytearray(sig)
            bad[40] ^= 1
            self.assertFalse(B.verify(pub, msg, bytes(bad)))                 # signature abîmée

    def keys(self):
        B = bb()
        seed = secrets.token_bytes(32)
        return B, seed, B.public_key(seed)

    def test_s_not_below_group_order_refused(self):
        B, seed, pub = self.keys()
        msg = b'devis'
        sig = B.sign(seed, msg)
        s = int.from_bytes(sig[32:], 'little')
        self.assertTrue(B.verify(pub, msg, sig))
        malleable = sig[:32] + int.to_bytes(s + B._Q, 32, 'little')          # même S modulo L : refusée
        self.assertFalse(B.verify(pub, msg, malleable))

    def test_non_canonical_r_refused(self):
        B, seed, pub = self.keys()
        sig = B.sign(seed, b'devis')
        y_ge_p = int.to_bytes(B._P + 1, 32, 'little')                        # y ≥ p (forme non canonique de y = 1)
        self.assertIsNone(B._decode(y_ge_p))
        self.assertFalse(B.verify(pub, b'devis', y_ge_p + sig[32:]))
        neg_zero = int.to_bytes(1 | (1 << 255), 32, 'little')                # x = 0 avec le bit de signe
        self.assertIsNone(B._decode(neg_zero))
        self.assertFalse(B.verify(pub, b'devis', neg_zero + sig[32:]))

    def test_invalid_point_refused(self):
        B, seed, pub = self.keys()
        sig = B.sign(seed, b'devis')
        y = 2
        while B._decode(int.to_bytes(y, 32, 'little')) is not None:          # un y sans point sur la courbe
            y += 1
        bad = int.to_bytes(y, 32, 'little')
        self.assertFalse(B.verify(bad, b'devis', sig))                       # clé publique invalide
        self.assertFalse(B.verify(pub, b'devis', bad + sig[32:]))            # R invalide
        self.assertFalse(B.verify(pub[:31], b'devis', sig))                  # tailles fausses
        self.assertFalse(B.verify(pub, b'devis', sig[:63]))

    def test_signature_of_another_message_or_key_refused(self):
        B, seed, pub = self.keys()
        other = B.sign(seed, b'devis B')
        self.assertFalse(B.verify(pub, b'devis A', other))
        self.assertFalse(B.verify(B.public_key(secrets.token_bytes(32)), b'devis B', other))

    def test_password_derivation_single_block_then_hmac(self):
        import hashlib
        import hmac
        B = bb()
        self.assertGreaterEqual(B.ITERATIONS, 600_000)                       # OWASP 2023
        salt, pw = secrets.token_bytes(16), secrets.token_urlsafe(12)
        master = hashlib.pbkdf2_hmac('sha256', pw.encode(), salt, 1000, 32)
        verif, wrap = B._derive(pw, salt, 1000)
        self.assertEqual(verif, hmac.new(master, b'verif', hashlib.sha256).digest())
        self.assertEqual(wrap, hmac.new(master, b'wrap', hashlib.sha256).digest())
        self.assertNotEqual(verif, wrap)
        for it in (B.ITERATIONS_RANGE[1] + 1, 10 ** 9, 0):
            with self.assertRaises(ValueError):                              # tours hors bornes : jamais calculés
                B._derive(pw, salt, it)


# --- la boîte noire ---------------------------------------------------------------------------------------------
class Box(Base):

    def test_no_box_changes_nothing(self):
        B, Q = self.B, qp()
        self.assertFalse(B.active(self.s))
        self.assertIsNone(B.sections(self.s))
        self.assertIsNone(B.section('devis_page', self.s))
        Q.save_layout(Q.QuoteLayout(tva=7.0), self.s)
        self.assertEqual(Q.saved_layout(self.s).tva, 7.0)                    # les réglages du poste, comme avant

    def test_created_sealed_and_read_without_password(self):
        B = self.B
        path = self.make()
        self.assertEqual(path, self.share / B.FILE_NAME)
        self.assertTrue(B.is_direction(self.s))                             # ouvert par la première programmation
        B.lock()
        self.assertFalse(B.is_direction(self.s))
        self.assertEqual(B.section('essai', self.s), {'taux': 241.5})        # lue sans le mot de passe
        text = path.read_text(encoding='utf-8')
        self.assertNotIn(PASS, text)                                         # jamais le mot de passe…
        self.assertNotIn('241.5', text)                                      # … ni les paramètres en clair
        self.s.sync()
        ini = (self.dir / 'poste1.ini').read_text(encoding='utf-8')
        self.assertNotIn(PASS, ini)
        self.assertIn('boite_noire', ini)                                    # emplacement et clé retenus
        d = json.loads(text)
        self.assertEqual(d['kdf']['algo'], 'pbkdf2-sha256-hmac')
        self.assertEqual(len(B._unb64(d['verif'])), 32)                     # empreinte salée seulement

    def test_short_password_and_second_box_refused(self):
        B = self.B
        with self.assertRaises(B.BlackBoxError):
            B.create(self.share, SHORT, {}, self.s)
        self.make()
        with self.assertRaises(B.BlackBoxError):                            # ce poste en a déjà une
            B.create(self.dir, PASS, {}, self.s)

    def test_hand_edited_file_is_refused_with_clear_message(self):
        B, Q = self.B, qp()
        path = self.make()
        B.lock()
        import base64
        import zlib

        def cheaper(d):
            secs = json.loads(zlib.decompress(base64.b64decode(d['donnees'])))
            secs['essai']['taux'] = 10.0                                     # un taux baissé à la main
            d['donnees'] = base64.b64encode(zlib.compress(json.dumps(secs).encode())).decode()
        self.rewrite(path, cheaper)
        with self.assertRaises(B.Tampered) as cm:
            B.section('essai', self.s)
        self.assertIn('altérée', str(cm.exception))
        self.assertIn('devis refusé', str(cm.exception))
        with self.assertRaises(B.BlackBoxError):                            # la page du devis aussi : jamais de repli
            Q.saved_layout(self.s)
        self.rewrite(path, lambda d: d['kdf'].update(iterations=2000))      # un champ du sceau changé
        with self.assertRaises(B.Tampered):
            B.sections(self.s)

    def test_replaced_by_another_key_needs_old_password(self):
        B = self.B
        path = self.make()
        B.lock()
        other_station = self.station('ailleurs')
        other_dir = self.dir / 'ailleurs'
        other_dir.mkdir()
        forged = B.create(other_dir, OTHER, {'essai': {'taux': 1.0}}, other_station)
        B.lock()
        shutil.copyfile(forged, path)                                        # le fichier remplacé par un autre
        B._CACHE.clear()
        with self.assertRaises(B.Tampered) as cm:
            B.sections(self.s)
        self.assertIn('remplacée', str(cm.exception))
        self.assertTrue(B.replaced(self.s))
        with self.assertRaises(B.Tampered):
            B.unlock(OTHER, self.s)                                          # son mot de passe ne suffit pas
        with self.assertRaises(B.Tampered):
            B.unlock(OTHER, self.s, previous_password=WRONG)
        B.unlock(OTHER, self.s, previous_password=PASS)                      # l'ancien mot de passe : reconnue
        self.assertEqual(B.section('essai', self.s), {'taux': 1.0})
        self.assertFalse(B.replaced(self.s))

    def test_older_copy_put_back_is_refused(self):
        B = self.B
        path = self.make()
        B.program({'essai': {'taux': 250.0}}, self.s)
        old = path.read_bytes()
        B.program({'essai': {'taux': 260.0}}, self.s)
        B.lock()
        self.assertEqual(B.section('essai', self.s), {'taux': 260.0})        # révision vue par le poste
        path.write_bytes(old)                                                # une vieille copie remise
        B._CACHE.clear()
        with self.assertRaises(B.Tampered) as cm:
            B.sections(self.s)
        self.assertIn('plus ancienne', str(cm.exception))

    def test_missing_file_is_refused(self):
        B = self.B
        path = self.make()
        B.lock()
        path.unlink()
        B._CACHE.clear()
        with self.assertRaises(B.Missing) as cm:
            B.sections(self.s)
        self.assertIn('introuvable', str(cm.exception))
        self.s.remove(B.LOCATION_KEY)                                        # emplacement effacé : clé toujours connue
        self.assertTrue(B.active(self.s))
        with self.assertRaises(B.Missing):
            B.sections(self.s)

    def test_direction_only_with_password(self):
        B = self.B
        self.make()
        B.lock()
        with self.assertRaises(B.BlackBoxError):
            B.program({'essai': {'taux': 1.0}}, self.s)                      # hors mode direction : refusé
        with self.assertRaises(B.WrongPassword):
            B.unlock(WRONG, self.s)
        B.unlock(PASS, self.s)
        B.program({'essai': {'taux': 300.0}}, self.s)
        self.assertEqual(B.section('essai', self.s), {'taux': 300.0})
        self.assertEqual(B.section('devis_page', self.s), {'tva': 5.5})      # les autres sections gardées
        with self.assertRaises(B.BlackBoxError):
            B.section('absente', self.s)                                     # section non scellée : refusée

    def test_password_changed_other_station_still_reads(self):
        B = self.B
        path = self.make()
        s2 = self.station('poste2')
        B.join(self.share, s2)                                               # un autre poste la rejoint
        self.assertEqual(B.section('essai', s2), {'taux': 241.5})
        B.change_password(PASS2, self.s)
        B.lock()
        with self.assertRaises(B.WrongPassword):
            B.unlock(PASS, self.s)
        B.unlock(PASS2, self.s)
        self.assertEqual(B.section('essai', s2), {'taux': 241.5})            # même clé : reconnue partout
        self.assertNotIn(PASS2, path.read_text(encoding='utf-8'))

    def test_join_and_move(self):
        B = self.B
        self.make()
        B.lock()
        s2 = self.station('poste2')
        B.join(self.share / B.FILE_NAME, s2)
        other_dir = self.dir / 'autre'
        other_dir.mkdir()
        other = self.station('autre')
        B.create(other_dir, OTHER, {}, other)
        B.lock()
        with self.assertRaises(B.BlackBoxError):                            # une autre boîte : direction seulement
            B.join(other_dir, s2)
        self.assertEqual(B.location(s2), self.share / B.FILE_NAME)
        moved = self.dir / 'nouveau_partage'
        moved.mkdir()
        with self.assertRaises(B.BlackBoxError):
            B.join(moved, self.s)                                            # déplacer : direction seulement
        B.unlock(PASS, self.s)
        B.join(moved, self.s)                                                # copiée à son nouvel endroit
        self.assertEqual(B.location(self.s), moved / B.FILE_NAME)
        self.assertFalse((self.share / B.FILE_NAME).exists())                # l'ancienne retirée : déplacée
        self.assertTrue((self.share / (B.FILE_NAME + '.ancien')).exists())   # renommée, jamais effacée
        self.assertEqual(B.section('essai', self.s), {'taux': 241.5})
        B.lock()
        B.join(moved, s2)                                                    # la même boîte ailleurs : permis
        self.assertEqual(B.section('essai', s2), {'taux': 241.5})

    def test_password_of_eleven_characters_refused(self):
        B = self.B
        self.assertEqual(B.MIN_PASSWORD, 12)
        with self.assertRaises(B.BlackBoxError):
            B.create(self.share, secrets.token_urlsafe(16)[:11], {}, self.s)
        self.assertFalse(B.active(self.s))
        self.make(password=secrets.token_urlsafe(16)[:12])

    def test_move_by_code_forces_the_suffix_and_keeps_old_files(self):
        B = self.B
        path = self.make()
        self.assertEqual(path.suffix, B.SUFFIX)
        (self.share / (B.FILE_NAME + '.ancien')).write_text('déjà là', encoding='utf-8')
        moved = self.dir / 'ailleurs'
        moved.mkdir()
        self.assertTrue(B.is_move(moved / 'boite.txt', self.s))
        notes = []
        done = B.join(moved / 'boite.txt', self.s, notes)                    # extension imposée par le code aussi
        self.assertEqual(done, moved / 'boite.vdbn')
        self.assertEqual(notes, [])
        self.assertFalse((moved / 'boite.txt').exists())
        self.assertEqual(B.location(self.s), moved / 'boite.vdbn')
        self.assertEqual((self.share / (B.FILE_NAME + '.ancien')).read_text(encoding='utf-8'), 'déjà là')
        kept = [p for p in self.share.iterdir() if p.name.startswith(B.FILE_NAME + '.ancien-')]
        self.assertEqual(len(kept), 1)                                       # nom pris : horodaté
        made = B.create(self.dir / 'neuve.json', PASS, {}, self.station('poste3'))
        self.assertEqual(made, self.dir / 'neuve.vdbn')

    def test_failed_move_removes_its_copy_or_says_so(self):
        B = self.B
        path = self.make()
        moved = self.dir / 'ailleurs'
        moved.mkdir()
        real = B._load

        def load(p, settings=None):
            if pathlib.Path(p).parent == moved:
                raise B.Tampered('relue fausse')
            return real(p, settings)
        with mock.patch.object(B, '_load', side_effect=load):
            with self.assertRaises(B.Tampered):
                B.join(moved, self.s)
        self.assertEqual(list(moved.iterdir()), [])                          # la copie retirée
        self.assertEqual(B.location(self.s), path)
        self.assertTrue(path.exists())
        with mock.patch.object(B, '_load', side_effect=load), \
                mock.patch.object(pathlib.Path, 'unlink', side_effect=PermissionError('verrouillé')):
            with self.assertRaises(B.BlackBoxError) as cm:
                B.join(moved, self.s)
        self.assertIn('relue fausse', str(cm.exception))
        self.assertIn('retirez-la', str(cm.exception))                       # dit à la direction
        self.assertEqual(B.location(self.s), path)

    def test_move_rename_failure_is_reported(self):
        B = self.B
        self.make()
        moved = self.dir / 'ailleurs'
        moved.mkdir()
        notes = []
        with mock.patch.object(pathlib.Path, 'rename', side_effect=PermissionError('verrouillé')):
            B.join(moved, self.s, notes)
        self.assertEqual(B.location(self.s), moved / B.FILE_NAME)
        self.assertTrue((self.share / B.FILE_NAME).exists())                 # resté en place : la direction le sait
        self.assertEqual(len(notes), 1)
        self.assertIn('renommé', notes[0])
        self.assertIn('verrouillé', notes[0])

    def test_forget_needs_direction(self):
        B = self.B
        self.make()
        B.lock()
        with self.assertRaises(B.BlackBoxError):
            B.forget(self.s)
        B.unlock(PASS, self.s)
        B.forget(self.s)
        self.assertFalse(B.active(self.s))
        self.assertIsNone(B.sections(self.s))

    def test_rescue_without_the_file(self):
        """Fichier perdu : la direction retire la boîte du poste sur preuve du mot de passe (empreinte gardée par le
        poste), sans le fichier, puis en programme une nouvelle ; un mauvais mot de passe ne retire rien."""
        B = self.B
        path = self.make()
        B.lock()
        path.unlink()
        B._CACHE.clear()
        with self.assertRaises(B.Missing):
            B.unlock(PASS, self.s)                                           # plus de fichier : pas de mode direction
        with self.assertRaises(B.BlackBoxError):
            B.forget(self.s)                                                 # sans mot de passe : refusé
        with self.assertRaises(B.WrongPassword):
            B.forget(self.s, WRONG)
        self.assertTrue(B.active(self.s))
        B.forget(self.s, PASS)                                               # la preuve : retirée
        self.assertFalse(B.active(self.s))
        again = self.dir / 'nouvelle'
        again.mkdir()
        B.create(again, PASS2, {'essai': {'taux': 5.0}}, self.s)             # recréée
        B.lock()
        self.assertEqual(B.section('essai', self.s), {'taux': 5.0})

    def test_rescue_from_the_window(self):
        B = self.B
        from vectordrive.ui.blackbox_dialog import open_blackbox
        path = self.make()
        B.lock()
        self.rewrite(path, lambda d: d.update(cle_publique='abîmée'))       # clé illisible : fichier inutilisable
        answers = iter([WRONG, PASS])
        dlg = open_blackbox(None, self.s, exec_dialog=False, ask=lambda *_a: next(answers))
        self.addCleanup(dlg.deleteLater)
        self.assertTrue(dlg.forget_btn.isVisibleTo(dlg))                     # proposé quand la boîte est en erreur
        self.assertFalse(dlg.forget_box())
        self.assertIn('incorrect', dlg.message.text())
        self.assertTrue(dlg.forget_box())
        self.assertFalse(B.active(self.s))
        self.assertTrue(dlg.program_btn.isVisibleTo(dlg))                    # la direction peut en programmer une

    def test_frozen_local_copy_cannot_be_joined(self):
        B = self.B
        path = self.make()
        B.lock()
        s2 = self.station('poste2')
        B.join(self.share, s2)
        local = self.dir / 'copie_locale'
        local.mkdir()
        shutil.copyfile(path, local / B.FILE_NAME)                           # même clé, même révision
        with self.assertRaises(B.BlackBoxError) as cm:
            B.join(local, s2)
        self.assertIn('toujours à sa place', str(cm.exception))
        self.assertEqual(B.location(s2), path)
        B.join(self.share, s2)                                               # la même : toujours permis
        path.unlink()                                                        # le partage a disparu : la copie, oui
        B._CACHE.clear()
        B.join(local, s2)
        self.assertEqual(B.location(s2), local / B.FILE_NAME)

    def test_trial_format_refused_with_clear_message(self):
        B = self.B
        path = self.make()
        B.lock()
        self.rewrite(path, lambda d: d['kdf'].update(algo='pbkdf2-sha256'))  # première forme d'essai (64 octets)
        with self.assertRaises(B.Tampered) as cm:
            B.sections(self.s)
        self.assertIn('format d’essai abandonné', str(cm.exception))
        B.unlock(PASS, self.s)                                               # clé connue du poste : réparable
        B.lock()
        stranger = self.station('inconnu')
        stranger.setValue(B.LOCATION_KEY, str(path))
        with self.assertRaises(B.Tampered) as cm:                            # ailleurs : refusé, message clair
            B.unlock(PASS, stranger)
        self.assertIn('format d’essai abandonné', str(cm.exception))

    def test_unlock_checks_signature_before_deriving(self):
        B = self.B
        path = self.make()
        B.lock()
        self.rewrite(path, lambda d: d['kdf'].update(iterations=10 ** 9))   # hors bornes : jamais calculés…
        with self.assertRaises(B.Tampered):
            B.sections(self.s)
        with mock.patch.object(B, '_derive', wraps=B._derive) as derive:
            B.unlock(PASS, self.s)                                           # … la clé connue : la direction entre
            self.assertEqual([c.args[2] for c in derive.call_args_list], [1000])
        note = B.program({'essai': {'taux': 7.0}}, self.s)                   # réparée ; le reste oublié, et dit
        self.assertIn('altéré', note)
        self.assertIn('Page PDF du devis et délais', note)
        self.assertEqual(B.section('essai', self.s), {'taux': 7.0})
        self.assertEqual(B.program({'essai': {'taux': 8.0}}, self.s), '')    # fichier sain : rien à dire
        B.lock()
        self.rewrite(path, lambda d: d['kdf'].update(iterations=1_500_000))  # dans les bornes, mais non signé
        with mock.patch.object(B, '_derive', wraps=B._derive) as derive:
            B.unlock(PASS, self.s)                                           # boîte connue : la direction la répare
            self.assertEqual([c.args[2] for c in derive.call_args_list], [1000])   # tours retenus par le poste
        B.lock()
        stranger = self.station('neuf')                                      # un poste qui ne connaît pas la clé
        stranger.setValue(B.LOCATION_KEY, str(path))
        with mock.patch.object(B, '_derive', wraps=B._derive) as derive:
            with self.assertRaises(B.Tampered):
                B.unlock(PASS, stranger)
            self.assertEqual(derive.call_count, 0)

    def test_program_resigns_only_verified_key_fields(self):
        B = self.B
        path = self.make()                                                   # mode direction ouvert
        good = json.loads(path.read_text(encoding='utf-8'))
        intruder = self.dir / 'intrus'
        intruder.mkdir()
        foreign = json.loads(B.create(intruder, OTHER, {}, self.station('intrus')).read_text(encoding='utf-8'))
        B.unlock(PASS, self.s)                                               # (create a ouvert l'autre boîte)

        def swap(d):                                                         # écrit pendant le mode direction
            d.update(kdf=foreign['kdf'], verif=foreign['verif'], cle_scellee=foreign['cle_scellee'])
        self.rewrite(path, swap)
        B.program({'essai': {'taux': 1.5}}, self.s)
        d = json.loads(path.read_text(encoding='utf-8'))
        for k in ('kdf', 'verif', 'cle_scellee', 'cle_publique'):
            self.assertEqual(d[k], good[k], k)                               # ceux vérifiés à l'ouverture
        self.assertEqual(B.sections(self.s), {'essai': {'taux': 1.5}})       # fichier altéré : ses sections oubliées
        B.lock()
        B.unlock(PASS, self.s)                                               # la direction entre toujours
        self.rewrite(path, swap)
        with self.assertRaises(B.Tampered):                                  # mot de passe changé : pas sur un altéré
            B.change_password(PASS2, self.s)

    def test_first_programming_takes_old_settings(self):
        """Migration : la première programmation reprend la mise en page du poste et les réglages des plugins."""
        B, Q = self.B, qp()
        Q.save_layout(Q.QuoteLayout(tva=8.5, conditions='Valable 30 jours'), self.s)
        api = Api(REGISTRY, PluginInfo('essaiboite', name='Essai'))
        api.add_blackbox_section('essai_devis', 'Devis d’essai', lambda s: {'taux': float(s.value('essai/taux', 0))})
        self.s.setValue('essai/taux', 199.0)
        from vectordrive.ui.blackbox_dialog import open_blackbox
        answers = iter([PASS, PASS])
        dlg = open_blackbox(None, self.s, exec_dialog=False, ask=lambda *_a: next(answers),
                            pick=lambda *_a: str(self.share))
        self.addCleanup(dlg.deleteLater)
        self.assertTrue(dlg.program_btn.isVisibleTo(dlg))
        self.assertTrue(dlg.create_box())
        B.lock()
        page = B.section('devis_page', self.s)
        self.assertEqual(page['tva'], 8.5)
        self.assertEqual(page['conditions'], 'Valable 30 jours')
        self.assertEqual(B.section('essai_devis', self.s), {'taux': 199.0})
        Q.save_layout(Q.QuoteLayout(tva=1.0), self.s)                        # un réglage du poste changé…
        self.assertEqual(Q.saved_layout(self.s).tva, 8.5)                    # … sans effet : celui de la boîte


class Transfer(Base):
    """F10 › Exporter / Importer des réglages (`.ini`) et des paramètres (`.vdparam`) : la boîte noire du poste
    (emplacement, clé retenue) n'en sort ni n'y entre jamais — un import ne peut ni la vider ni en imposer une."""

    def setUp(self):
        super().setUp()
        B = self.B
        self.make()
        B.lock()
        self.s.setValue('essai/couleur', 'bleu')
        self.s.sync()
        self.mine = (self.s.value(B.LOCATION_KEY), self.s.value(B.PIN_KEY))
        self.pirate = self.station('pirate')                                 # un poste avec SA boîte
        pirate_dir = self.dir / 'pirate'
        pirate_dir.mkdir()
        B.create(pirate_dir, OTHER, {'devis_page': {}}, self.pirate)
        B.lock()
        self.pirate.setValue('essai/couleur', 'rouge')
        self.pirate.sync()

    def assert_box_untouched(self):
        B = self.B
        self.assertEqual((self.s.value(B.LOCATION_KEY), self.s.value(B.PIN_KEY)), self.mine)
        self.assertEqual(B.section('essai', self.s), {'taux': 241.5})        # toujours la boîte de la direction
        with self.assertRaises(B.WrongPassword):
            B.unlock(OTHER, self.s)                                          # pas de mode direction « pirate »

    def window(self, settings):
        from vectordrive.ui.main_window import MainWindow
        return types.SimpleNamespace(settings=settings, LOCAL_KEYS=MainWindow.LOCAL_KEYS,
                                     _apply_imported_settings=lambda: None)

    def test_prefix_is_local_everywhere(self):
        from vectordrive.io import params
        from vectordrive.ui.main_window import MainWindow
        B = self.B
        for k in (B.LOCATION_KEY, B.PIN_KEY):
            self.assertTrue(k.startswith(B.LOCAL_PREFIX))
            self.assertTrue(k.startswith(MainWindow.LOCAL_KEYS))
            self.assertTrue(k.startswith(params.ALWAYS_LOCAL))
        self.assertFalse('devis/reglages'.startswith(params.ALWAYS_LOCAL))   # le reste du devis voyage

    def test_export_settings_ini_leaves_the_box_out(self):
        from vectordrive.ui.main_window import MainWindow
        out = self.dir / 'reglages.ini'
        MainWindow.export_settings(self.window(self.s), str(out))
        got = QSettings(str(out), QSettings.Format.IniFormat)
        self.assertEqual(got.value('essai/couleur'), 'bleu')
        self.assertFalse([k for k in got.allKeys() if k.startswith('devis/boite_noire')])

    def test_import_settings_ini_cannot_empty_or_replace_the_box(self):
        from vectordrive.ui.main_window import MainWindow
        B = self.B
        empty = self.dir / 'vide.ini'
        q = QSettings(str(empty), QSettings.Format.IniFormat)
        q.setValue(B.LOCATION_KEY, '')
        q.setValue(B.PIN_KEY, '')
        q.setValue('essai/couleur', 'vert')
        q.sync()
        MainWindow.import_settings(self.window(self.s), str(empty))
        self.assertEqual(self.s.value('essai/couleur'), 'vert')             # le reste est repris
        self.assert_box_untouched()
        forged = self.dir / 'pirate.ini'
        q = QSettings(str(forged), QSettings.Format.IniFormat)
        for k in self.pirate.allKeys():                                      # tous les réglages du poste pirate
            q.setValue(k, self.pirate.value(k))
        q.sync()
        MainWindow.import_settings(self.window(self.s), str(forged))
        self.assert_box_untouched()

    def test_export_params_leaves_the_box_out(self):
        from vectordrive.io import params
        for local in ((), self.window(self.s).LOCAL_KEYS):                  # même sans les clés de la fenêtre
            out = self.dir / f'p{len(local)}{params.EXT}'
            params.export(out, self.s, ['reglages'], local_keys=local)
            with zipfile.ZipFile(out) as z:
                ini = z.read(params.SETTINGS_INI).decode('utf-8')
            self.assertIn('bleu', ini)
            self.assertNotIn('boite_noire', ini)

    def box_keys(self, settings):
        """Les clés de la boîte noire du poste, quelle que soit leur casse, leur séparateur (« \\ », « // ») ou un
        repli Unicode (« ſ » → « s », « ı » → « i »)."""
        def forms(k):
            k = re.sub('/+', '/', k.replace('\\', '/')).strip('/')
            return (k.casefold(), k.upper().lower())
        return sorted(k for k in settings.allKeys() if any(f.startswith('devis/boite_noire') for f in forms(k)))

    def raw_ini(self, name, extra, normal=None):
        """Un .ini écrit par QSettings (`normal`), puis retouché au bloc-notes : `extra` (lignes brutes) ajoutées
        sous [devis]."""
        path = self.dir / name
        q = QSettings(str(path), QSettings.Format.IniFormat)
        for k, v in (normal or {}).items():
            q.setValue(k, v)
        q.setValue('devis/autre', 'x')                                       # la section [devis] existe
        q.setValue('essai/couleur', 'violet')
        q.sync()
        del q
        text = path.read_text(encoding='utf-8')
        head = re.search(r'^\[devis\]\r?\n', text, re.M)
        path.write_text(text[:head.end()] + extra + text[head.end():], encoding='utf-8')
        return path

    def import_everywhere(self, path):
        """F10 › Importer des réglages, puis Importer des paramètres (avec et sans les clés de la fenêtre) : la
        boîte du poste reste la même après chacun."""
        from vectordrive.io import params
        from vectordrive.ui.main_window import MainWindow
        before = self.box_keys(self.s)
        MainWindow.import_settings(self.window(self.s), str(path))
        self.assertEqual(self.s.value('essai/couleur'), 'violet')
        self.assertEqual(self.box_keys(self.s), before)
        self.assert_box_untouched()
        for local in ((), self.window(self.s).LOCAL_KEYS):
            params.import_(path, self.s, ['reglages'], local_keys=local, backup_dir=self.dir / f'bk{len(local)}')
            self.assertEqual(self.box_keys(self.s), before)
            self.assert_box_untouched()

    def test_double_slash_key_cannot_empty_the_box(self):
        """[devis] + « \\boite_noire= » : Qt lit « devis//boite_noire », l'écrit « devis/boite_noire »."""
        self.import_everywhere(self.raw_ini('slash.ini', '\\boite_noire=\n\\boite_noire_cle=\n'))

    def test_double_slash_key_cannot_bring_another_box(self):
        B = self.B
        normal = {B.LOCATION_KEY: self.pirate.value(B.LOCATION_KEY), B.PIN_KEY: self.pirate.value(B.PIN_KEY)}
        self.import_everywhere(self.raw_ini('slash2.ini', '\\boite_noire=x\n\\boite_noire_cle=x\n', normal))

    def test_unicode_fold_key_cannot_touch_the_box(self):
        """« ſ » (U+017F) se replie en « s » pour Qt sous Windows, pas pour `str.lower()`."""
        B = self.B
        path = self.dir / 'fold.ini'
        q = QSettings(str(path), QSettings.Format.IniFormat)
        q.setValue('DEVIſ/BOITE_NOIRE', '')
        q.setValue('devis/boite_noire_cle'.replace('s', 'ſ'), self.pirate.value(B.PIN_KEY))
        q.setValue('essai/couleur', 'violet')
        q.sync()
        del q
        self.import_everywhere(path)

    def test_local_key_normalises_like_qt(self):
        from vectordrive.io import params
        for k in ('devis//boite_noire', 'devis\\\\boite_noire_cle', 'DEVIſ/BOITE_NOIRE', 'devıs/boıte_noıre_cle',
                  '//Devis///Boite_Noire/'):
            self.assertTrue(params.local_key(k), k)
        for k in ('devis/reglages', 'devis/boite', 'essai/devis/boite_noire'):
            self.assertFalse(params.local_key(k), k)

    def test_ini_preview_does_not_count_box_keys(self):
        from vectordrive.io import params
        path = self.raw_ini('apercu.ini', '\\boite_noire=\n')
        self.assertEqual(params.contents(path)['reglages'], 2)               # devis/autre, essai/couleur

    def forged_case_ini(self):
        """Un .ini retouché au bloc-notes : les clés de la boîte en MAJUSCULES ou casse mêlée (Windows : même clé)."""
        B = self.B
        forged = self.dir / 'casse.ini'
        q = QSettings(str(forged), QSettings.Format.IniFormat)
        q.setValue('DEVIS/BOITE_NOIRE', '')
        q.setValue('Devis\\Boite_Noire_Cle', self.pirate.value(B.PIN_KEY))
        q.setValue('essai/couleur', 'jaune')
        q.sync()
        return forged

    def test_import_keys_in_other_case_cannot_touch_the_box(self):
        from vectordrive.io import params
        from vectordrive.ui.main_window import MainWindow
        B = self.B
        before = self.box_keys(self.s)
        self.assertEqual(before, sorted([B.LOCATION_KEY, B.PIN_KEY]))
        forged = self.forged_case_ini()
        MainWindow.import_settings(self.window(self.s), str(forged))         # F10 › Importer des réglages
        self.assertEqual(self.s.value('essai/couleur'), 'jaune')
        self.assertEqual(self.box_keys(self.s), before)                      # aucune clé de boîte écrite
        self.assert_box_untouched()
        for local in ((), self.window(self.s).LOCAL_KEYS):                   # F10 › Importer des paramètres
            params.import_(forged, self.s, ['reglages'], local_keys=local, backup_dir=self.dir / f'bc{len(local)}')
            self.assertEqual(self.box_keys(self.s), before)
            self.assert_box_untouched()

    def test_local_key_ignores_case_and_backslash(self):
        from vectordrive.io import params
        from vectordrive.ui.main_window import MainWindow
        fake = types.SimpleNamespace(allKeys=lambda: ['DEVIS\\BOITE_NOIRE', '/Devis/Boite_Noire_Cle',
                                                      'Devis\\Boite_noire_cle\\', 'essai/x', 'devis/reglages'])
        self.assertEqual(params._settings_keys(fake, ()), ['essai/x', 'devis/reglages'])
        self.assertEqual(params._settings_keys(fake, MainWindow.LOCAL_KEYS), ['essai/x', 'devis/reglages'])
        out = self.dir / 'export.ini'
        self.s.setValue('DEVIS/BOITE_NOIRE_CLE_BIS', 'x')                    # même préfixe, autre casse : local
        MainWindow.export_settings(self.window(self.s), str(out))
        self.assertEqual(self.box_keys(QSettings(str(out), QSettings.Format.IniFormat)), [])

    def test_import_params_cannot_empty_or_replace_the_box(self):
        from vectordrive.io import params
        out = self.dir / ('pirate' + params.EXT)
        params.export(out, self.pirate, ['reglages'])                        # exporté sans aucun filtre de fenêtre…
        for local in ((), self.window(self.s).LOCAL_KEYS):
            params.import_(out, self.s, ['reglages'], local_keys=local, backup_dir=self.dir / f'bk{len(local)}')
            self.assertEqual(self.s.value('essai/couleur'), 'rouge')
            self.assert_box_untouched()
        empty = self.dir / 'vide.ini'                                        # un ancien export .ini qui la vide
        q = QSettings(str(empty), QSettings.Format.IniFormat)
        q.setValue(self.B.LOCATION_KEY, '')
        q.setValue(self.B.PIN_KEY, '')
        q.sync()
        params.import_(empty, self.s, ['reglages'], backup_dir=self.dir / 'bk_ini')
        self.assert_box_untouched()

    def test_portable_takeover_cannot_touch_the_box(self):
        """F10 › Mises à jour › « Reprendre d’une ancienne version… » : son VectorDrive.ini retouché au bloc-notes."""
        from vectordrive import app_update as U
        B = self.B
        before = self.box_keys(self.s)
        pirate = {B.LOCATION_KEY: self.pirate.value(B.LOCATION_KEY), B.PIN_KEY: self.pirate.value(B.PIN_KEY)}
        for name, extra, normal in (('vieux1.ini', '\\boite_noire=\n\\boite_noire_cle=\n', None),
                                    ('vieux2.ini', '\\boite_noire=x\nBOITE_NOIRE_CLE=x\n', pirate)):
            values, failed = U.read_settings(self.raw_ini(name, extra, normal))
            self.assertEqual(failed, [])
            self.assertTrue([k for k in values if 'oite_noire' in k.lower()])   # elles y sont bien
            U.merge_settings(values, self.s, 'ancienne')
            self.assertEqual(self.s.value('devis/autre'), 'x')               # le reste est repris
            self.assertEqual(self.box_keys(self.s), before)
            self.assert_box_untouched()

    def test_portable_upgrade_keeps_the_box_of_the_old_version(self):
        """Premier lancement d'une nouvelle version portable (aucune boîte ici) : celle de l'ancienne est reprise sous
        sa forme exacte ; toute autre forme est écartée."""
        from vectordrive import app_update as U
        B = self.B
        fresh = self.station('nouvelle')
        normal = {B.LOCATION_KEY: self.s.value(B.LOCATION_KEY), B.PIN_KEY: self.s.value(B.PIN_KEY)}
        values, failed = U.read_settings(self.raw_ini('vieux3.ini', '\\boite_noire=\nBOITE_NOIRE_BIS=x\n', normal))
        self.assertEqual(failed, [])
        U.merge_settings(values, fresh, 'ancienne')
        self.assertEqual(self.box_keys(fresh), sorted([B.LOCATION_KEY, B.PIN_KEY]))
        self.assertEqual((fresh.value(B.LOCATION_KEY), fresh.value(B.PIN_KEY)), self.mine)
        self.assertEqual(B.section('essai', fresh), {'taux': 241.5})

    def test_import_settings_restores_the_box_even_on_error(self):
        """`MainWindow.import_settings` : la boîte rétablie même si l'import s'arrête en route (filtre défaillant)."""
        from vectordrive.io import params
        from vectordrive.ui.main_window import MainWindow
        B = self.B
        path = self.dir / 'panne.ini'
        q = QSettings(str(path), QSettings.Format.IniFormat)
        q.setValue(B.LOCATION_KEY, '')
        q.setValue(B.PIN_KEY, '')
        q.setValue('zz/panne', 'x')
        q.sync()
        del q
        real_key, real_snap, real_restore = params.local_key, params.local_snapshot, params.local_restore
        state = {'loop': False}

        def snap(s):
            kept = real_snap(s)
            state['loop'] = True
            return kept

        def restore(s, kept):
            state['loop'] = False
            real_restore(s, kept)

        def key(k, local=()):
            if not state['loop']:
                return real_key(k, local)
            if k.startswith('zz/'):
                raise RuntimeError('panne')
            return False                                                     # un filtre qui laisserait tout passer
        with mock.patch.multiple(params, local_key=key, local_snapshot=snap, local_restore=restore):
            with self.assertRaises(RuntimeError):
                MainWindow.import_settings(self.window(self.s), str(path))
        self.assert_box_untouched()


class Window(Base):

    def test_dialog_confirm_mismatch_and_direction(self):
        B = self.B
        from vectordrive.ui.blackbox_dialog import open_blackbox
        answers = iter([PASS, WRONG])
        dlg = open_blackbox(None, self.s, exec_dialog=False, ask=lambda *_a: next(answers),
                            pick=lambda *_a: str(self.share))
        self.addCleanup(dlg.deleteLater)
        self.assertFalse(dlg.create_box())                                   # confirmation différente : rien
        self.assertFalse(B.active(self.s))
        self.assertTrue(dlg.create_box(str(self.share), PASS))
        self.assertTrue(dlg.password_btn.isVisibleTo(dlg))
        self.assertFalse(dlg.toggle_direction())                             # fermé
        self.assertFalse(dlg.password_btn.isVisibleTo(dlg))
        self.assertFalse(dlg.toggle_direction(WRONG))
        self.assertIn('incorrect', dlg.message.text())
        self.assertTrue(dlg.toggle_direction(PASS))
        self.assertTrue(B.is_direction(self.s))

    def test_move_asks_confirmation_and_reports_rename_failure(self):
        B = self.B
        from vectordrive.ui.blackbox_dialog import open_blackbox
        path = self.make()
        moved = self.dir / 'ailleurs'
        moved.mkdir()
        asked, replies = [], iter([False, True])

        def confirm(title, question):
            asked.append(question)
            return next(replies)
        dlg = open_blackbox(None, self.s, exec_dialog=False, ask=lambda *_a: None,
                            pick=lambda *_a: str(moved), confirm=confirm)
        self.addCleanup(dlg.deleteLater)
        self.assertFalse(dlg.move_box())                                     # refusé : rien ne change
        self.assertEqual(len(asked), 1)
        self.assertIn(str(moved / B.FILE_NAME), asked[0])
        self.assertEqual(B.location(self.s), path)
        self.assertTrue(path.exists())
        self.assertFalse((moved / B.FILE_NAME).exists())
        with mock.patch.object(pathlib.Path, 'rename', side_effect=PermissionError('verrouillé')):
            self.assertTrue(dlg.move_box())
        self.assertEqual(B.location(self.s), moved / B.FILE_NAME)
        self.assertIn('renommé', dlg.message.text())                         # dit à la direction
        self.assertIn('c92a2a', dlg.message.styleSheet())
        self.assertTrue(dlg.move_box(str(moved)))                            # même boîte : pas un déplacement
        self.assertEqual(len(asked), 2)


# --- délais à cocher et PDF remplissable ------------------------------------------------------------------------
class Delays(Base):

    def test_three_delays_bounded(self):
        Q = qp()
        L = Q.QuoteLayout()
        self.assertEqual([x['cle'] for x in L.delays], ['standard', 'eco', 'garanti'])
        L = Q.QuoteLayout.from_dict({'delays': [{'cle': 'garanti', 'libelle': 'Express', 'majoration': 1e6},
                                                {'cle': 'inconnu', 'libelle': 'X'}, 'rien']})
        self.assertEqual([x['cle'] for x in L.delays], ['standard', 'eco', 'garanti'])
        self.assertEqual(L.delays[2]['libelle'], 'Express')
        self.assertEqual(L.delays[2]['majoration'], Q.MAJORATION[1])
        self.assertEqual(L.to_dict()['delays'][0]['majoration'], 0.0)

    def test_rows_from_given_totals_and_layout_texts(self):
        Q = qp()
        L = Q.QuoteLayout(discount=10.0, tva=20.0)
        L.delays[1]['libelle'], L.delays[1]['duree'] = 'Économique', '10 jours'
        d = with_delays()
        d['delais'][2]['libelle'] = 'Urgent'                                 # ce que le devis donne passe avant
        rows = Q.delay_rows(d, L)
        self.assertEqual([r['cle'] for r in rows], ['standard', 'eco', 'garanti'])
        self.assertEqual([r['ht'] for r in rows], [90.0, 81.0, 135.0])       # remise de la page déduite
        self.assertEqual([r['ttc'] for r in rows], [108.0, 97.2, 162.0])
        self.assertEqual((rows[1]['libelle'], rows[1]['duree']), ('Économique', '10 jours'))
        self.assertEqual(rows[0]['libelle'], 'Standard')                     # vide : celui d'office
        self.assertEqual(rows[2]['libelle'], 'Urgent')

    def test_rows_from_majoration_without_totals(self):
        Q = qp()
        L = Q.QuoteLayout(show_tva=False)
        L.delays[2]['majoration'] = 30.0
        rows = Q.delay_rows(with_delays(delais=[{'cle': k} for k in Q.DELAY_KEYS]), L)
        self.assertEqual([r['ht'] for r in rows], [50.0, 50.0, 65.0])
        self.assertEqual(rows[2]['ttc'], 65.0)                               # sans TVA : TTC = HT
        self.assertEqual(Q.delay_rows(with_delays(), Q.QuoteLayout(show_delays=False)), [])

    def test_page_without_delays_unchanged(self):
        Q = qp()
        page = Q.build(DATA, Q.QuoteLayout())
        self.assertEqual((page.delays, page.fields), ([], []))
        self.assertNotIn('Délai : cochez votre choix', page.texts)

    def test_fillable_pdf_has_one_checkbox_per_delay(self):
        Q = qp()
        p = self.dir / 'devis.pdf'
        page = Q.write(p, with_delays(), Q.QuoteLayout())
        self.assertIn('Délai : cochez votre choix', page.texts)
        self.assertIn('Standard (5 jours ouvrés au plus*)', page.texts)
        self.assertIn('100,00 € HT · 120,00 € TTC', page.texts)
        r = PdfReader(str(p), strict=True)
        fields = r.get_fields()
        self.assertEqual(set(fields), {'delai_standard', 'delai_eco', 'delai_garanti'})
        for f in fields.values():
            self.assertEqual(f.get('/FT'), '/Btn')
            self.assertEqual(f.get('/V'), '/Off')                            # rien de coché d'office
        annots = [a.get_object() for a in r.pages[0]['/Annots']]
        self.assertEqual(len(annots), 3)
        w, h = float(r.pages[0].mediabox.width), float(r.pages[0].mediabox.height)
        for a in annots:
            self.assertEqual(a['/Subtype'], '/Widget')
            self.assertIn('/Oui', a['/AP']['/N'])                            # l'état coché a son apparence
            x0, y0, x1, y1 = (float(v) for v in a['/Rect'])
            self.assertTrue(0 < x0 < x1 < w and 0 < y0 < y1 < h)
        self.assertIn('/AcroForm', r.trailer['/Root'])

    def test_not_fillable_keeps_drawn_boxes_only(self):
        Q = qp()
        p = self.dir / 'devis.pdf'
        page = Q.write(p, with_delays(), Q.QuoteLayout(fillable=False))
        self.assertEqual(len(page.delays), 3)
        self.assertEqual(page.fields, [])
        self.assertIsNone(PdfReader(str(p)).get_fields())

    def test_bat_page_two_is_fillable(self):
        REGISTRY.quotes[:] = [lambda doc, e, i: with_delays()]
        p = self.dir / 'bat.pdf'
        got = proof.write(two_squares(), p, bat_info(quote_page=True))
        self.assertEqual(got, {'pages': 2, 'devis': True})                  # sans boîte noire : sans « erreur »
        r = PdfReader(str(p))
        self.assertNotIn('/Annots', r.pages[0])                              # la page technique sans case
        self.assertEqual(len(r.pages[1]['/Annots']), 3)
        self.assertEqual(set(r.get_fields()), {'delai_standard', 'delai_eco', 'delai_garanti'})

    def test_bat_says_why_quote_is_refused(self):
        B = self.B
        from vectordrive import portable
        s = portable.settings()
        for k in (B.LOCATION_KEY, B.PIN_KEY):
            self.addCleanup(s.remove, k)
        path = self.make(settings=s)
        B.lock()
        self.rewrite(path, lambda d: d.update(programmee_le='2000-01-01T00:00:00'))
        REGISTRY.quotes[:] = [lambda doc, e, i: with_delays()]
        got = proof.write(two_squares(), self.dir / 'bat.pdf', bat_info(quote_page=True))
        self.assertFalse(got['devis'])
        self.assertIn('altérée', got['erreur'])
        errors = []
        self.assertIsNone(proof.quote_page_of(two_squares(), bat_info(quote_page=True), errors=errors))
        self.assertIn('devis refusé', errors[0])

    def portable_box(self, secs):
        B = self.B
        from vectordrive import portable
        s = portable.settings()
        for k in (B.LOCATION_KEY, B.PIN_KEY):
            self.addCleanup(s.remove, k)
        self.make(secs=secs, settings=s)
        B.lock()

    def test_bat_says_why_when_plugin_section_is_missing(self):
        """La boîte est saine mais n'a pas la section du plugin : le BAT dit pourquoi (plus le message muet)."""
        B, Q = self.B, qp()
        self.portable_box({'devis_page': Q.QuoteLayout().to_dict()})
        REGISTRY.quotes[:] = [lambda doc, e, i: B.section('devis_essai') or with_delays()]
        got = proof.write(two_squares(), self.dir / 'bat.pdf', bat_info(quote_page=True))
        self.assertFalse(got['devis'])
        self.assertIn('ne contient pas encore', got['erreur'])

    def test_bat_says_why_when_page_section_is_missing(self):
        self.portable_box({'essai': {}})
        REGISTRY.quotes[:] = [lambda doc, e, i: with_delays()]
        got = proof.write(two_squares(), self.dir / 'bat.pdf', bat_info(quote_page=True))
        self.assertFalse(got['devis'])
        self.assertIn('ne contient pas encore', got['erreur'])

    def test_other_quote_errors_stay_silent(self):
        def broken(doc, e, i):
            raise RuntimeError('devis cassé')
        REGISTRY.quotes[:] = [broken]
        got = proof.write(two_squares(), self.dir / 'bat.pdf', bat_info(quote_page=True))
        self.assertEqual(got, {'pages': 1, 'devis': False})                 # le contrat d'avant, inchangé

    def test_duplicate_delay_keys_give_unique_fields(self):
        Q = qp()
        d = with_delays(delais=[{'cle': 'eco', 'total': 90.0}, {'cle': 'eco', 'total': 1.0},
                                {'cle': 'standard', 'total': 100.0}])
        rows = Q.delay_rows(d, Q.QuoteLayout())
        self.assertEqual([(r['cle'], r['ht']) for r in rows], [('eco', 90.0), ('standard', 100.0)])
        p = self.dir / 'devis.pdf'
        page = Q.write(p, d, Q.QuoteLayout())
        names = [f['nom'] for f in page.fields]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(PdfReader(str(p)).get_fields()), {'delai_eco', 'delai_standard'})

    def test_field_names_have_no_dot(self):
        p = self.dir / 'f.pdf'
        p.write_bytes(proof.pdf_bytes([], 100.0, 100.0, [], forms=[[{'nom': 'a.b', 'rect': (10, 10, 20, 20)}]]))
        self.assertEqual(set(PdfReader(str(p)).get_fields()), {'ab'})        # « . » : séparateur des noms PDF
        p.write_bytes(proof.pdf_bytes([], 100.0, 100.0, [], forms=[[{'nom': 'éèà', 'rect': (10, 10, 20, 20)}]]))
        self.assertEqual(set(PdfReader(str(p)).get_fields()), {'case1'})     # hors ASCII : jamais « /T () »
        self.assertNotIn(b'/T ()', p.read_bytes())


# --- la fenêtre de la page du devis ------------------------------------------------------------------------------
class PageDialog(Base):

    def dialog(self, data=None):
        from vectordrive.ui.quote_page_dialog import open_quote_page
        dlg = open_quote_page(None, data or with_delays(), self.s, exec_dialog=False)
        self.addCleanup(dlg.deleteLater)
        return dlg

    def tab(self, dlg, title):
        return [dlg.tabs.widget(i) for i in range(dlg.tabs.count()) if dlg.tabs.tabText(i) == title]

    def shown(self, dlg, title):
        """L'onglet `title` est-il montré (pas seulement actif) ?"""
        return [dlg.tabs.isTabVisible(i) for i in range(dlg.tabs.count()) if dlg.tabs.tabText(i) == title][0]

    def test_delays_tab_sets_the_layout(self):
        Q = qp()
        dlg = self.dialog()
        self.assertTrue(self.tab(dlg, 'Délais'))
        lab, dur, maj = dlg.delay_edits['garanti']
        lab.setText('Express')
        dur.setText('48 h')
        maj.setValue(25.0)
        dlg.checks['fillable'].setChecked(False)
        dlg.refresh()
        L = Q.saved_layout(self.s)                                           # sans boîte noire : gardée sur le poste
        self.assertEqual((L.delays[2]['libelle'], L.delays[2]['duree'], L.delays[2]['majoration']),
                         ('Express', '48 h', 25.0))
        self.assertFalse(L.fillable)
        self.assertTrue(dlg.direction_btn.isVisibleTo(dlg))
        self.assertFalse(dlg.seal_btn.isVisibleTo(dlg))
        self.assertTrue(all(dlg.tabs.widget(i).isEnabled() for i in range(dlg.tabs.count())))

    def test_locked_for_users_and_sealed_by_direction(self):
        B, Q = self.B, qp()
        Q.save_layout(Q.QuoteLayout(tva=20.0), self.s)
        self.make(secs={'devis_page': Q.QuoteLayout(tva=5.5).to_dict()})
        B.lock()
        dlg = self.dialog()
        self.assertEqual(dlg.tva.value(), 5.5)                               # la mise en page de la boîte
        for title in ('En-tête', 'Tableau', 'Totaux', 'Délais'):              # masqués pour l'utilisateur
            self.assertFalse(self.shown(dlg, title), title)
        self.assertTrue(self.shown(dlg, 'Devis'))
        first = dlg.tabs.widget(0).layout()
        self.assertFalse(first.isRowVisible(dlg.title))
        self.assertFalse(first.isRowVisible(dlg.checks['show_number']))
        for w in (dlg.template, dlg.template_save, dlg.template_del, dlg.template_label):
            self.assertFalse(w.isVisibleTo(dlg))
        self.assertTrue(first.isRowVisible(dlg.number))                      # numéro, client : toujours tapés
        self.assertTrue(dlg.number.isEnabled())
        self.assertTrue(dlg.client.isEnabled())
        self.assertIn('figés par la direction', dlg.lock_note.text())
        dlg.refresh()
        self.assertEqual(Q.settings_layout(self.s).tva, 20.0)                # rien écrit dans le poste
        p = self.dir / 'devis.pdf'
        self.assertEqual(dlg.write_pdf(str(p)), str(p))                      # le PDF se fait, avec ses cases
        self.assertEqual(len(PdfReader(str(p)).get_fields()), 3)
        B.unlock(PASS, self.s)                                               # la direction
        dlg.box_changed()
        self.assertTrue(self.tab(dlg, 'Totaux')[0].isEnabled())
        self.assertTrue(self.shown(dlg, 'Délais'))                           # la direction voit tout
        self.assertTrue(dlg.tabs.widget(0).layout().isRowVisible(dlg.title))
        self.assertTrue(dlg.template.isVisibleTo(dlg))
        self.assertTrue(dlg.seal_btn.isVisibleTo(dlg))
        dlg.tva.setValue(10.0)
        dlg.delay_edits['eco'][2].setValue(-5.0)
        self.assertTrue(dlg.seal())
        B.lock()
        L = Q.saved_layout(self.s)
        self.assertEqual((L.tva, L.delays[1]['majoration']), (10.0, -5.0))

    def test_direction_change_sealed_on_close(self):
        B, Q = self.B, qp()
        self.make(secs={'devis_page': Q.QuoteLayout().to_dict()})
        dlg = self.dialog()
        dlg.conditions.setPlainText('Conditions de la direction')
        dlg.accept()
        B.lock()
        self.assertEqual(Q.saved_layout(self.s).conditions, 'Conditions de la direction')

    def test_seal_on_altered_file_says_other_settings_are_lost(self):
        B, Q = self.B, qp()
        path = self.make(secs={'devis_page': Q.QuoteLayout().to_dict(), 'essai': {'taux': 1.0}})
        self.rewrite(path, lambda d: d.update(revision=77))                 # altéré pendant le mode direction
        dlg = self.dialog()
        self.assertTrue(dlg.seal())
        self.assertIn('autres réglages scellés sont oubliés', dlg.lock_note.text())
        with self.assertRaises(B.BlackBoxError):
            B.section('essai', self.s)                                       # oubliée, comme annoncé

    def test_tampered_box_refuses_the_pdf(self):
        B = self.B
        path = self.make()
        B.lock()
        self.rewrite(path, lambda d: d.update(revision=99))
        dlg = self.dialog()
        self.assertIn('altérée', dlg.lock_note.text())
        self.assertFalse(dlg.pdf_btn.isEnabled())
        self.assertEqual(dlg.write_pdf(str(self.dir / 'x.pdf')), '')
        self.assertFalse((self.dir / 'x.pdf').exists())

    def test_direction_button_opens_the_box_window(self):
        dlg = self.dialog()
        box = dlg.open_direction(exec_dialog=False, ask=lambda *_a: PASS, pick=lambda *_a: str(self.share))
        self.addCleanup(box.deleteLater)
        self.assertTrue(box.create_box(str(self.share), PASS))
        dlg.box_changed()
        self.assertTrue(dlg.seal_btn.isVisibleTo(dlg))                       # programmée : mode direction ouvert
        self.assertIsNotNone(self.B.section('devis_page', self.s))


class WindowMessage(Base):

    def test_bat_status_says_the_box_is_altered(self):
        from vectordrive import portable
        from vectordrive.ui.main_window import MainWindow
        B = self.B
        s = portable.settings()
        for k in (B.LOCATION_KEY, B.PIN_KEY):
            self.addCleanup(s.remove, k)
        path = self.make(settings=s)
        B.lock()
        self.rewrite(path, lambda d: d.update(revision=42))
        REGISTRY.quotes[:] = [lambda doc, e, i: with_delays()]
        w = MainWindow()
        self.addCleanup(w.close)
        old_dir = w.settings.value('dossier/bat')
        self.addCleanup(lambda: w.settings.remove('dossier/bat') if old_dir is None
                        else w.settings.setValue('dossier/bat', old_dir))
        if not w.docs:
            w.new_document()
        w.canvas.doc.add(Shape(path=geom.Path([geom.rect(0, 0, 10, 10)]), tool=1))
        p = self.dir / 'bat.pdf'
        self.assertEqual(w.write_proof(str(p), bat_info(quote_page=True)), str(p))
        msg = w.statusBar().currentMessage()
        self.assertIn('sans la page du devis', msg)
        self.assertIn('altérée', msg)
        w.modified = False
        for t in w.docs:
            t.modified = False


if __name__ == '__main__':
    unittest.main()
