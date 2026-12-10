"""Fichier composé de Microsoft (« Compound File Binary », spécification ouverte MS-CFB) : lecture seule, en Python
pur, d'après la spécification publiée — écrite pour les messages .msg d'Outlook classique (09/12 : « Mails boite
propre à chaque technicien (roundcube) avec utilisation de outlook ou thunderbird »), sans dépendance ni code GPL.

Un tel fichier est un petit système de fichiers : des secteurs de 512 (version 3) ou 4096 octets (version 4), une
table d'allocation (FAT) qui chaîne les secteurs, des « stockages » (dossiers) et des « flux » (fichiers) rangés dans
un répertoire en arbre ; les petits flux (moins de 4096 octets) vivent dans un flux miniature découpé en secteurs de
64 octets (mini-FAT).

Lecture défensive, car le fichier vient d'un courriel : tout est borné — taille du fichier, nombre de secteurs de FAT
(ce que le fichier peut chaîner, pas plus), DIFAT sans secteur cité deux fois, mini-FAT limitée à ce qu'annonce
l'en-tête, tables en `array('I')` (4 octets par entrée), entrées du répertoire, profondeur, taille d'un flux ; une
chaîne n'est suivie que jusqu'aux secteurs utiles et gardée en cache ; le total des pas de chaîne, des octets rendus
et des entrées parcourues est plafonné (un fichier forgé qui fait partager à mille stockages le même flux au bout
d'une longue chaîne ne fait pas tourner des minutes). Une chaîne qui boucle, sort du fichier ou s'arrête trop tôt,
une entrée qui pointe hors du répertoire, un arbre qui se reboucle : `CfbError` (une `ValueError`), jamais une boucle
sans fin ni une lecture hors du fichier. Rien n'est exécuté : on ne lit que des octets.
"""
from __future__ import annotations

import struct
from array import array
from dataclasses import dataclass

MAGIC = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'
MAX_FILE = 64 * 1024 * 1024                          # au-delà : refusé (un message .msg en est très loin)
MAX_ENTRIES = 50_000                                 # entrées du répertoire
MAX_DEPTH = 32                                       # stockages imbriqués
MAXREGSECT = 0xFFFFFFFA                              # au-delà : marques (fin de chaîne, secteur libre, de FAT…)
ENDOFCHAIN = 0xFFFFFFFE
FREESECT = 0xFFFFFFFF
NOSTREAM = 0xFFFFFFFF
STORAGE, STREAM, ROOT = 1, 2, 5


class CfbError(ValueError):
    """Fichier composé malformé ou hors des bornes."""


@dataclass
class Entry:
    sid: int                                         # numéro dans le répertoire
    name: str
    kind: int                                        # STORAGE, STREAM, ROOT (0 : vide)
    left: int
    right: int
    child: int
    start: int                                       # premier secteur
    size: int                                        # octets du flux


def _table(raw: bytes) -> array:
    t = array('I')
    t.frombytes(raw[:len(raw) // 4 * 4])
    if t.itemsize != 4:                              # (jamais sous Windows : 'I' y fait 4 octets)
        raise CfbError('entiers de 32 bits indisponibles')
    return t


class CompoundFile:
    """Le fichier composé `data` (octets) : `root`, `children(entrée)` {nom en minuscules : entrée} et
    `read(entrée)` (les octets d'un flux, `limit` au plus)."""

    def __init__(self, data: bytes):
        if len(data) > MAX_FILE:
            raise CfbError('fichier trop gros')
        if len(data) < 512 or not data.startswith(MAGIC):
            raise CfbError('pas un fichier composé')
        self.data = data
        (_minor, major, order, shift, mini_shift, _r1, _r2, _n_dir, n_fat, dir_start, _tx, self.cutoff,
         mini_fat_start, n_mini_fat, difat_start, n_difat) = struct.unpack_from('<HHHHHHIIIIIIIIII', data, 24)
        if order != 0xFFFE or (major, shift) not in ((3, 9), (4, 12)) or mini_shift != 6:
            raise CfbError('en-tête inattendu')
        if self.cutoff != 4096:
            raise CfbError('seuil des petits flux inattendu')
        self.v3 = major == 3
        self.ssize = 1 << shift
        self.msize = 64
        self.nsect = max(0, (len(data) - self.ssize) // self.ssize)   # secteurs entiers après l'en-tête
        per = self.ssize // 4                        # entrées par secteur de table
        if n_fat > -(-self.nsect // per) + 1 or n_difat > self.nsect or n_mini_fat > self.nsect:
            raise CfbError('tables plus grandes que le fichier')
        #: pas de chaîne permis en tout (un vrai fichier suit chaque chaîne une fois : quelques fois ses secteurs)
        self.steps = 4 * (self.nsect + len(data) // self.msize) + 4096
        #: octets que `read` rendra au plus en tout ; entrées parcourues par `children`
        self.budget = 4 * len(data) + (16 << 20)
        self._cache = {}                             # (table, début) → (secteurs, chaîne complète ?)
        self.fat = self._load_fat(data, n_fat, difat_start, n_difat)
        dir_bytes = self._big(dir_start, (MAX_ENTRIES + 1) * 128)    # au-delà : refusé sans tout lire
        if len(dir_bytes) // 128 > MAX_ENTRIES:
            raise CfbError('répertoire trop grand')
        self.entries = [self._entry(i, dir_bytes[i * 128:(i + 1) * 128]) for i in range(len(dir_bytes) // 128)]
        if not self.entries or self.entries[0].kind != ROOT:
            raise CfbError('racine absente')
        self.root = self.entries[0]
        self.walk_budget = 2 * len(self.entries) + 16
        self.minifat = array('I')
        if n_mini_fat and mini_fat_start <= MAXREGSECT:
            self.minifat = _table(self._big(mini_fat_start, n_mini_fat * self.ssize))   # n_mini_fat secteurs au plus
        self._ministream = None                      # lu à la première demande
        self._kids = {}

    # --- secteurs et chaînes ------------------------------------------------------------------------------------
    def _sector(self, n: int) -> bytes:
        if n >= self.nsect:
            raise CfbError('secteur hors du fichier')
        off = (n + 1) * self.ssize
        return self.data[off:off + self.ssize]

    def _load_fat(self, data: bytes, n_fat: int, difat_start: int, n_difat: int) -> array:
        locs = list(struct.unpack_from('<109I', data, 76))
        per = self.ssize // 4 - 1                    # numéros par secteur de DIFAT (le dernier : le suivant)
        seen, nxt = set(), difat_start
        for _ in range(n_difat):
            if nxt > MAXREGSECT:
                break
            if nxt in seen:
                raise CfbError('chaîne de DIFAT en boucle')
            seen.add(nxt)
            vals = struct.unpack('<%dI' % (per + 1), self._sector(nxt))
            locs.extend(vals[:per])
            nxt = vals[per]
            if len(locs) > n_fat + 109 + per:        # déjà de quoi : le reste ne servirait pas
                break
        locs = [x for x in locs if x <= MAXREGSECT][:n_fat]
        if len(locs) < n_fat:
            raise CfbError('table d’allocation incomplète')
        if len(set(locs)) != len(locs):
            raise CfbError('secteur de FAT cité deux fois')
        return _table(b''.join(self._sector(n) for n in locs))

    def _chain(self, start: int, table: array, count: int, need: int | None = None) -> list:
        """Les secteurs de la chaîne qui part de `start` (au plus `count` secteurs existants), seulement les `need`
        premiers s'il est donné ; gardés en cache. Boucle, secteur hors de la table, chaîne trop longue ou total des
        pas dépassé → `CfbError`."""
        key = (id(table), start)
        hit = self._cache.get(key)
        if hit is not None and (hit[1] or (need is not None and len(hit[0]) >= need)):
            return hit[0] if need is None else hit[0][:need]
        out, seen, n = [], set(), start
        while n != ENDOFCHAIN and (need is None or len(out) < need):
            if n > MAXREGSECT or n >= len(table) or n >= count:
                raise CfbError('chaîne de secteurs hors du fichier')
            if n in seen:
                raise CfbError('chaîne de secteurs en boucle')
            self.steps -= 1
            if self.steps < 0:
                raise CfbError('chaînes parcourues démesurément')
            seen.add(n)
            out.append(n)
            n = table[n]
        self._cache[key] = (out, n == ENDOFCHAIN)
        return out

    def _big(self, start: int, limit: int | None = None) -> bytes:
        """Les octets de la chaîne de secteurs qui part de `start` (`limit` au plus, arrondis au secteur)."""
        if start == ENDOFCHAIN or limit == 0:
            return b''
        need = None if limit is None else -(-limit // self.ssize)
        return b''.join(self._sector(n) for n in self._chain(start, self.fat, self.nsect, need))

    def _small(self, start: int, limit: int) -> bytes:
        """Les octets d'un petit flux : chaîne de la mini-FAT dans le flux miniature."""
        mini = self._mini()
        if start == ENDOFCHAIN or limit == 0:
            return b''
        sectors = self._chain(start, self.minifat, len(mini) // self.msize, -(-limit // self.msize))
        return b''.join(mini[n * self.msize:(n + 1) * self.msize] for n in sectors)

    def _mini(self) -> bytes:
        if self._ministream is None:
            r = self.root
            size = self.size(r)
            self._ministream = b''
            if size and r.start <= MAXREGSECT:
                if size > len(self.data):
                    raise CfbError('flux miniature trop grand')
                self._ministream = self._big(r.start, size)[:size]
        return self._ministream

    # --- répertoire ---------------------------------------------------------------------------------------------
    @staticmethod
    def _entry(sid: int, raw: bytes) -> Entry:
        nlen = struct.unpack_from('<H', raw, 64)[0]
        name = raw[:max(0, min(nlen, 64) - 2)].decode('utf-16-le', 'replace')
        kind = raw[66]
        left, right, child = struct.unpack_from('<III', raw, 68)
        start, size = struct.unpack_from('<IQ', raw, 116)
        return Entry(sid, name, kind if kind in (STORAGE, STREAM, ROOT) else 0, left, right, child, start, size)

    def children(self, entry: Entry) -> dict:
        """{nom en minuscules : entrée} des enfants du stockage `entry` (arbre parcouru sans récursion, chaque
        entrée vue une seule fois ; total des entrées parcourues borné)."""
        if entry.sid in self._kids:
            return self._kids[entry.sid]
        out, seen, todo = {}, set(), [entry.child]
        while todo:
            i = todo.pop()
            if i == NOSTREAM:
                continue
            if i >= len(self.entries) or i in seen or i == entry.sid:
                raise CfbError('répertoire en boucle ou hors des bornes')
            seen.add(i)
            self.walk_budget -= 1
            if self.walk_budget < 0:
                raise CfbError('répertoire parcouru démesurément')
            e = self.entries[i]
            if e.kind in (STORAGE, STREAM):
                out.setdefault(e.name.lower(), e)
            todo += [e.left, e.right]
        self._kids[entry.sid] = out
        return out

    def find(self, path: str, start: Entry | None = None) -> Entry | None:
        """L'entrée `a/b/c` (noms sans casse) à partir de `start` (la racine d'office), ou None."""
        e = start or self.root
        parts = [p for p in path.split('/') if p]
        if len(parts) > MAX_DEPTH:
            raise CfbError('chemin trop profond')
        for p in parts:
            if e.kind not in (STORAGE, ROOT):
                return None
            e = self.children(e).get(p.lower())
            if e is None:
                return None
        return e

    def size(self, entry: Entry) -> int:
        """Taille d'un flux (version 3 : les 32 bits du bas seulement, comme le veut la spécification)."""
        return entry.size & 0xFFFFFFFF if self.v3 else entry.size

    def read(self, entry: Entry, limit: int | None = None) -> bytes:
        """Les octets du flux `entry` (`limit` premiers au plus) ; taille annoncée plus grande que le fichier, chaîne
        trop courte ou total des octets rendus dépassé : `CfbError`."""
        if entry.kind != STREAM:
            raise CfbError('pas un flux')
        size = self.size(entry)
        if size > len(self.data):
            raise CfbError('flux plus grand que le fichier')
        want = size if limit is None else min(size, limit)
        if want == 0:
            return b''
        self.budget -= want
        if self.budget < 0:
            raise CfbError('lecture démesurée')
        if size < self.cutoff:
            raw = self._small(entry.start, want)
        else:
            raw = self._big(entry.start, want)
        if len(raw) < want:
            raise CfbError('flux tronqué')
        return raw[:want]
