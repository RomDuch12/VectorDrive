"""Registre des formats : extension → lecteur / écrivain. Les programmes
machine (SimPl, CLJOB…) sont apportés par les plugins (`Api.add_format`)."""
from __future__ import annotations

import pathlib
from dataclasses import dataclass
from typing import Callable

from ..core.document import Document


@dataclass(frozen=True)
class Format:
    key: str
    label: str
    extensions: tuple[str, ...]
    reader: Callable[[str], Document] | None = None
    writer: Callable[[Document, str], None] | None = None
    export: Callable | None = None          # export(fenêtre, chemin) : réglages puis écriture (plugins)
    machine: bool = False                   # programme machine : dessin vérifié avant l'écriture
    save_label: str = ''                    # libellé à l'écriture, quand elle ne fait pas l'inverse de la lecture
    adopt: Callable | None = None           # adopt(dessin, lu) : ses opérations ajoutées au dessin à l'import (plugins)

    def written_label(self) -> str:
        """Le libellé du format dans « Enregistrer sous » et « Exporter »."""
        return self.save_label or self.label


def _lazy(module: str, attr: str):
    def call(*a, **k):
        import importlib
        mod = importlib.import_module(f'vectordrive.io.{module}')
        return getattr(mod, attr)(*a, **k)
    return call


FORMATS: tuple[Format, ...] = (
    Format('vdz', 'VectorDrive', ('.vdz',), _lazy('native', 'read'), _lazy('native', 'write')),
    Format('vnd', 'TypeEdit / Gravostyle', ('.vnd',), _lazy('vnd', 'read'), _lazy('vnd_write', 'write')),
    Format('dxf', 'AutoCAD DXF', ('.dxf',), _lazy('dxf', 'read'), _lazy('dxf', 'write')),
    Format('dwg', 'AutoCAD DWG (par ODA File Converter)', ('.dwg',), _lazy('dwg', 'read'), _lazy('dwg', 'write')),
    Format('svg', 'SVG', ('.svg',), _lazy('svg', 'read'), _lazy('svg', 'write')),
    Format('pdf', 'PDF', ('.pdf',), _lazy('pdf', 'read'), _lazy('pdf', 'write')),
    Format('ai', 'Adobe Illustrator', ('.ai',), _lazy('registry', '_read_ai'), _lazy('pdf', 'write')),
    Format('step', 'STEP (vue de dessus)', ('.stp', '.step'), _lazy('step', 'read'), _lazy('write3d', 'write_step'),
           save_label='STEP (le dessin en volume)'),
    Format('iges', 'IGES (vue de dessus)', ('.igs', '.iges'), _lazy('iges', 'read'), _lazy('iges_write', 'write'),
           save_label='IGES'),
    Format('mesh', 'STL / 3D XML (vue de dessus)', ('.stl', '.3dxml'), _lazy('mesh3d', 'read'),
           _lazy('write3d', 'write_mesh'), save_label='STL / 3D XML (le dessin en volume)'),
    # 3MF et OBJ : la pièce entière (corps nommés, couleurs) pour la vue 3D, sa vue de dessus pour le dessin ;
    # écrits comme SolidCraft les lit (un objet par corps, en mm)
    Format('mesh', '3MF, OBJ (vue de dessus)', ('.3mf', '.obj'), _lazy('mesh_exchange', 'read'),
           _lazy('mesh_exchange', 'write'), save_label='3MF, OBJ (le dessin en volume)'),
    # conceptions SolidCraft : l'aperçu enregistré, sinon les imports STEP et maillés qu'elles gardent (lecture seule)
    Format('solidcraft', 'SolidCraft (.sc, vue de dessus)', ('.sc', '.solidcraft', '.solvecraft'),
           _lazy('solidcraft', 'read'), None),
    Format('catia', 'CATIA (par un convertisseur en STEP)', ('.catpart', '.catproduct', '.cgr', '.catdrawing'),
           _lazy('mesh3d', 'read_catia'), None),
    Format('eps', 'EPS / PostScript', ('.eps', '.ps'), _lazy('postscript', 'read'), _lazy('postscript', 'write')),
    Format('smb', 'Symbole TypeEdit', ('.smb',), _lazy('smb', 'read'), _lazy('smb', 'write_document')),
    Format('gvt', 'TypeEdit GVT', ('.gvt',), _lazy('vnd', 'read'), None),
    # dessin LaserType et modèle TypeEdit : la même archive que le VND, écrite de même (TypeEdit 13 les rouvre)
    Format('vnl', 'Dessin LaserType', ('.vnl',), _lazy('vnd', 'read'), _lazy('vnd_write', 'write')),
    Format('vnm', 'Modèle TypeEdit', ('.vnm',), _lazy('vnd', 'read'), _lazy('vnd_write', 'write')),
    Format('image', 'Image (PNG, JPEG…)', ('.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.gif'),
           _lazy('raster', 'read'), _lazy('raster', 'write')),
    Format('image', 'Image WebP', ('.webp',), _lazy('raster', 'read'), None),
    # photos de téléphone : lues par le décodeur du poste (`io.heif`), jamais écrites ; une image comme les autres
    Format('image', 'Image HEIC, HEIF, AVIF (photos de téléphone)', ('.heic', '.heif', '.avif'),
           _lazy('raster', 'read'), None),
    Format('hpgl', 'HPGL (traceurs, découpeuses)', ('.plt', '.hpgl', '.hpg', '.hgl', '.gl2'), _lazy('hpgl', 'read'), _lazy('hpgl', 'write')),
    Format('inkscape', 'CorelDRAW, EMF, WMF, Visio (par Inkscape)', ('.cdr', '.cmx', '.emf', '.wmf', '.vsd', '.vsdx', '.wpg'),
           _lazy('inkscape_import', 'read'), None),
    # écrits par Inkscape ; après le format qui les lit : `by_extension` rend celui-là, `writer_for` celui-ci
    Format('metafile', 'EMF, WMF (par Inkscape)', ('.emf', '.wmf'), _lazy('inkscape_import', 'read'),
           _lazy('inkscape_export', 'write')),
)


def _read_ai(path):
    """Illustrator ≥ 9 = PDF ; ≤ 8 = PostScript."""
    from . import pdf, postscript
    if pdf.sniff(path) == 'pdf':
        doc = pdf.read(path)
    else:
        doc = postscript.read(path)
    doc.source_format = 'ai'
    return doc


def all_formats() -> tuple[Format, ...]:
    """Formats du cœur, puis ceux des plugins chargés."""
    try:
        from ..plugins import REGISTRY
        extra = tuple(Format(s.key, s.label, tuple(s.extensions), s.read, s.write, s.export, s.machine,
                             adopt=s.adopt)
                      for s in REGISTRY.formats)
    except Exception:                               # pragma: no cover - registre illisible
        extra = ()
    return FORMATS + extra


def by_extension(path) -> Format | None:
    ext = pathlib.Path(path).suffix.lower()
    for f in all_formats():
        if ext in f.extensions:
            return f
    return None


class UnreadableFile(ValueError):
    """Fichier endommagé ou d'une variante non lue : l'erreur de la
    bibliothèque de lecture (zip, PDF, DXF…) gardée en détail."""

    def __init__(self, path, label: str, cause: Exception):
        from ..i18n import tr
        self.cause = cause
        super().__init__(tr('Fichier endommagé ou illisible ({0}) : {1}').format(label, pathlib.Path(path).name)
                         + f'\n({type(cause).__name__} : {str(cause)[:200]})')


#: débuts des messages des conversions de Python (float('abc'), int('x')…) : une valeur abîmée dans le fichier
_BUILTIN = ('could not convert string to float', 'invalid literal for int()', 'cannot convert float',
            'math domain error', 'not enough values to unpack', 'too many values to unpack')


def _library_error(ex: ValueError) -> bool:
    """L'erreur vient d'une bibliothèque ou d'une conversion de Python (JSON abîmé, mauvais encodage, nombre
    illisible), pas d'un lecteur qui dit en clair ce qu'il refuse : montrée comme un fichier abîmé."""
    import json
    return isinstance(ex, (UnicodeError, json.JSONDecodeError)) or \
        (type(ex) is ValueError and str(ex).startswith(_BUILTIN))


def read_for_open(path: str, traits: str | None = None):
    """Document lu pour l'ouverture, ou l'exception rencontrée (rendue, pas
    levée : une lecture de plusieurs fichiers en processus continue) ;
    `traits` : le réglage des traits des PDF et AI (`pdf_stroke.MODE`), que
    les processus de calcul ne connaissent pas."""
    from . import import_choice
    try:
        with import_choice.reading(import_choice.Choice(traits) if traits else None):
            return open_document(path)
    except Exception as ex:                              # noqa: BLE001 — rendue à l'appelant
        return ex


def open_document(path) -> Document:
    from . import file_check
    f = by_extension(path)
    known = f is not None and f.reader is not None
    other = file_check.check(path, known)         # fiche de Mac, fichier vide, coupé… : refusé, avec quoi faire (16/12)
    if other:                                     # contenu d'un autre format que l'extension : son lecteur
        f = by_extension('x' + other)
    elif not known:
        raise ValueError(f'format non pris en charge en lecture : {pathlib.Path(path).suffix}')
    try:
        doc = f.reader(str(path))
        file_check.review(doc, path)
    except (OSError, MemoryError):
        raise
    except Exception as ex:
        why = file_check.explain(path, ex)        # PDF protégé, fichier coupé… : dit en clair
        if why is not None:
            raise why from ex
        if isinstance(ex, ValueError) and not _library_error(ex):     # le lecteur dit lui-même ce qu'il refuse
            raise
        raise UnreadableFile(path, f.label, ex) from ex     # abîmé : erreur interne d'une bibliothèque de lecture
    if other:
        from ..i18n import tr
        doc.report.insert(0, tr('contenu {0} malgré son extension : lu comme tel').format(
            file_check.content_label(other)))
    doc.source_path = str(path)
    doc.source_format = doc.source_format or f.key
    if f.key not in ('vnd', 'vnl', 'vdz'):
        doc.infer_layer_tools()
    return doc


def warm(doc: Document) -> Document:
    """Calcule d'avance les cadres des objets (gardés sur leurs tracés) : le premier affichage d'un dessin ouvert les
    demande tous (`Canvas.fit`). Appelé dans le fil de calcul de l'ouverture, il épargne au fil de l'interface 1 à 2 s
    pour 20 000 objets (15/12). De même les contours des textes lus sans leur tracé (DXF), que le premier affichage
    calculait un à un (1 ms par texte : 3 s pour 3 000). Ne change rien au dessin ; rend `doc`."""
    from ..core import memory, missing_fonts, progress
    from ..core.document import Text
    from ..core.text import outline_for
    late = [t for t in doc.iter_leaves() if isinstance(t, Text) and t.outline is None and (t.text or '').strip()]
    with memory.bulk():
        for k, t in enumerate(late):
            if not k % 50:
                progress.check()
            try:
                if not missing_fonts.absent(t):          # (police absente : `missing_fonts` s'en occupe)
                    t.outline = outline_for(t)
            except Exception:                            # noqa: BLE001 — police illisible : comme à l'affichage
                continue
    doc.bbox(include_plate=True, visible_only=True)
    doc.bbox()
    return doc


def writer_for(path) -> Format | None:
    """Le format qui écrit `path` : le premier, pour son extension, qui a un écrivain."""
    ext = pathlib.Path(path).suffix.lower()
    return next((f for f in all_formats() if ext in f.extensions and f.writer is not None), None)


#: formats écrits à côté puis mis à leur place (`_write_safely`) : ceux dont l'écrivain du cœur écrit un seul fichier,
#: droit dans le fichier demandé (les autres — VND, IGES, STEP, 3D XML, DWG — le font déjà eux-mêmes)
SAFE_WRITE = frozenset(('vdz', 'dxf', 'svg', 'pdf', 'ai', 'eps', 'hpgl', 'smb'))
#: chemin provisoire le plus long (caractères) : au-delà, écriture directe (limite de Windows à 260)
_PATH_MAX = 250


class InterruptedSave(OSError):
    """L'écriture de repli s'est arrêtée en route : le fichier demandé est entamé, le dessin complet est gardé dans
    le fichier provisoire que le message nomme."""


def _explain(ex: OSError, path, tmp=None) -> None:
    """L'erreur d'écriture dite en clair, dans l'erreur même (sa classe et son numéro gardés) : disque plein, fichier
    en lecture seule ou ouvert ailleurs, dossier ou lecteur absent, nom refusé. Seulement si l'erreur concerne le
    fichier écrit (`path`, ou son provisoire `tmp`, alors remplacé par le fichier demandé) ou ne nomme aucun fichier :
    une erreur sur un autre fichier (police, image, modèle lus par l'écrivain) reste telle quelle."""
    import errno
    import os
    from ..i18n import tr
    ours = {os.path.normcase(str(p)) for p in (path, tmp, tmp and os.path.dirname(str(tmp))) if p is not None}
    named = [os.path.normcase(str(n)) for n in (ex.filename, ex.filename2) if n is not None]
    if isinstance(ex, InterruptedSave) or any(n not in ours for n in named):
        return
    code, win = ex.errno, getattr(ex, 'winerror', None)
    if code == errno.ENOSPC or win in (39, 112):
        why = tr('disque plein')
    elif code in (errno.EACCES, errno.EPERM, errno.EROFS) or win in (5, 19, 32, 33):
        why = tr('écriture refusée (fichier en lecture seule, ouvert dans un autre programme, ou dossier protégé)')
    elif code in (errno.ENOENT, errno.ENOTDIR) or win in (3, 15, 21, 53, 67):
        why = tr('dossier introuvable (lecteur ou partage réseau absent ?)')
    elif code in (errno.ENAMETOOLONG, errno.EINVAL) or win in (123, 206):
        why = tr('nom de fichier refusé (trop long, ou caractères interdits : \\ / : * ? " < > |)')
    else:
        return
    ex.strerror = why
    if named:                                            # (une erreur sans nom de fichier reste sans nom)
        ex.filename = str(path)
        del ex.filename2                                 # (mis à None, il s'écrirait « -> None » dans le message)


def _stamp(path):
    """(taille, date) du fichier, ou None s'il n'existe pas : pour savoir si une écriture l'a entamé."""
    import os
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_size, st.st_mtime_ns


def _put_in_place(tmp, path) -> None:
    """Met le fichier complet `tmp` à la place de `path` : `os.replace`, réessayé deux fois après une courte attente
    (antivirus ou indexeur qui tient un instant le fichier neuf, sous Windows) ; toujours refusé (fichier tenu ouvert
    par un programme qui laisse écrire dedans mais pas le remplacer) : copié dedans, comme avant. Si cette copie
    s'arrête en route, `InterruptedSave` : `tmp` est alors la seule copie complète, à garder."""
    import os
    import shutil
    import time
    for wait in (0.1, 0.3, None):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if wait is None:
                break
            time.sleep(wait)
    before = _stamp(path)
    try:
        shutil.copyfile(tmp, path)
    except OSError as ex:
        if _stamp(path) == before:                       # refusé dès l'ouverture (lecture seule) : rien d'entamé
            raise
        from ..i18n import tr
        raise InterruptedSave(ex.errno, tr('enregistrement interrompu ({0}) : le fichier demandé est incomplet, le '
                                           'dessin complet est gardé dans {1}').format(ex.strerror or ex, tmp)) from ex


def write_whole(path, data: bytes) -> None:
    """Un fichier déjà composé (programme machine, PDF), écrit à côté puis mis à sa place d'un coup : un disque plein ou
    un partage coupé en route laisse le fichier d'avant intact, jamais un programme coupé sous son nom. Un dossier où
    l'on ne peut pas créer de fichier : écrit droit dedans, comme avant. L'erreur est dite en clair (`_explain`)."""
    import os
    import secrets
    path = pathlib.Path(path)
    tmp = path.with_name(f'.~vd{secrets.token_hex(4)}.tmp')
    keep = False
    try:
        try:
            with open(tmp, 'xb') as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
        except PermissionError:
            path.write_bytes(data)
            return
        try:
            _put_in_place(tmp, path)
        except InterruptedSave:
            keep = True
            raise
    except OSError as ex:
        _explain(ex, path, tmp)
        raise
    finally:
        if not keep:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:                              # partage parti : le provisoire y reste
                pass


def write_whole_text(path, text: str, encoding: str = 'utf-8') -> None:
    """Un texte (réglages exportés, bibliothèque d'outils, fiche…) écrit d'un coup comme `write_whole` : les mêmes octets
    que `Path.write_text`, fins de ligne du poste comprises."""
    import os
    write_whole(path, text.replace('\n', os.linesep).encode(encoding))


#: {fichier : dossiers provisoires dont la copie a été reprise} : effacés une fois le fichier enregistré de nouveau
_TAKEN: dict = {}


def left_copies(path, newer: bool = False) -> list:
    """Les copies de `path` laissées à côté (`.~vd…/`) par un enregistrement arrêté en route, la plus récente d'abord :
    entières ou non (à relire). `newer` : seulement celles d'après le fichier."""
    path = pathlib.Path(path)
    out = []
    try:
        since = path.stat().st_mtime_ns if newer else -1
        for d in path.parent.glob('.~vd*'):
            f = d / path.name
            if f.is_file() and f.stat().st_mtime_ns > since:
                out.append((f.stat().st_mtime_ns, f))
    except OSError:                                      # partage parti, dossier refusé : rien à proposer
        return []
    return [f for _t, f in sorted(out, reverse=True)]


def copy_taken(path, copy) -> None:
    """La copie `copy` de `path` est reprise dans un onglet : son dossier s'en va quand `path` est enregistré."""
    import os
    _TAKEN.setdefault(os.path.normcase(os.path.abspath(path)), []).append(pathlib.Path(copy).parent)


def _drop_taken(path) -> None:
    import os
    import shutil
    for d in _TAKEN.pop(os.path.normcase(os.path.abspath(path)), ()):
        if d.name.startswith('.~vd'):
            shutil.rmtree(d, ignore_errors=True)


def _write_safely(f: Format, doc: Document, path) -> None:
    """L'écrivain écrit à côté — dans un dossier provisoire du même dossier, où le fichier porte déjà son vrai nom
    (titre d'un PDF, d'un EPS) — puis le fichier est mis à sa place d'un coup (`_put_in_place`). Un arrêt en pleine
    écriture (disque plein, réseau coupé, objet que l'écrivain refuse) laisse le fichier d'avant intact : avant,
    l'écrivain ouvrait le fichier demandé, vidé dès l'ouverture. Formats de `SAFE_WRITE` seulement ; écriture
    directe si le dossier provisoire ne peut pas être créé (droits) ou si son chemin serait trop long."""
    import secrets
    import shutil
    given = path if isinstance(path, str) else str(pathlib.Path(path))     # écrivain direct : le chemin demandé
    path = pathlib.Path(path)
    work = path.parent / f'.~vd{secrets.token_hex(4)}'
    tmp = work / path.name
    direct = f.key not in SAFE_WRITE or len(str(tmp)) > _PATH_MAX
    keep = False                                         # le provisoire est la seule copie complète : pas supprimé
    try:
        if not direct:
            try:
                work.mkdir()
            except FileNotFoundError:                    # le dossier demandé n'existe pas : l'erreur, en clair
                raise
            except OSError:
                direct = True
        if direct:
            f.writer(doc, given)
            return
        try:
            f.writer(doc, str(tmp))
            from .native import to_disk
            to_disk(tmp)
            try:
                _put_in_place(tmp, path)
            except InterruptedSave:
                keep = True
                raise
            _drop_taken(path)
        finally:
            if not keep:
                shutil.rmtree(work, ignore_errors=True)
    except OSError as ex:
        _explain(ex, path, None if direct else tmp)
        raise


#: formats de tracés écrits sans les images du dessin (le HPGL et l'IGES le disent eux-mêmes)
NO_IMAGES = frozenset(('dxf', 'dwg', 'svg', 'eps', 'metafile'))


def _images_shown(items) -> int:
    from ..core.document import Group, Image
    return sum(_images_shown(it.children) if isinstance(it, Group) else isinstance(it, Image)
               for it in items if it.visible)


def save_document(doc: Document, path) -> None:
    f = writer_for(path)
    if f is None or f.writer is None:
        raise ValueError(f'format non pris en charge en écriture : {pathlib.Path(path).suffix}')
    from ..core.text import ensure_outlines
    ensure_outlines(doc)                             # textes jamais affichés : contours calculés avant d'écrire
    if f.key != 'vdz':                               # une plaque de reprise posée : un repère de VectorDrive, écrit
        from ..cam.fixture import without_plates     # dans le VDZ seulement (réponse du 15/11 à la question 35) ;
        doc = without_plates(doc)                    # le compagnon la garde (`companion.reasons`)
    _write_safely(f, doc, path)
    images = sum(_images_shown(L.items) for L in doc.layers if L.visible) if f.key in NO_IMAGES else 0
    if images:                                           # jamais une image perdue sans un mot
        from ..i18n import tr
        doc.report.append(tr('{0} image(s) du dessin non écrite(s) : ce format ne garde ici que les tracés (le PDF et '
                             'le VDZ gardent les images)').format(images))


def save_formats() -> list:
    """Formats d'« Enregistrer sous » : ceux qu'on sait écrire comme des dessins — pas les programmes machine, qui
    s'exportent avec leurs réglages."""
    return [f for f in all_formats() if f.writer is not None and not f.machine]


def filter_string(*, write: bool = False) -> str:
    """Filtre pour les boîtes de dialogue Qt."""
    fmts = [f for f in all_formats() if ((f.writer or f.export) if write else f.reader)]
    parts = []
    if not write:
        all_ext = ' '.join(f'*{e}' for f in fmts for e in f.extensions)
        parts.append(f'Tous les dessins ({all_ext})')
    for f in fmts:
        parts.append(f'{f.written_label() if write else f.label} ({" ".join("*" + e for e in f.extensions)})')
    return ';;'.join(parts)
