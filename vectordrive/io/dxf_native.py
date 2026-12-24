"""DXF : les entités courantes par le moteur natif (`vdpathops`, Rust, module `dxf`), sans une étiquette ezdxf par
nombre (1 500 textes, 463 000 courbes : 9 s à écrire et 13 s à lire). ezdxf garde tout le reste : en-tête, tables,
blocs, textes, cotes, hachures… Même fichier écrit à l'octet près, même dessin lu au bit près.

- Écriture (`Writer`) : LWPOLYLINE, CIRCLE et SPLINE mises en texte ici, posées dans l'espace objet en un seul objet
  ezdxf (`_Raw`) qui rend ce texte ; leurs pointeurs viennent du même compteur que les autres.
- Lecture (`load`) : LINE, CIRCLE, ARC, LWPOLYLINE, POLYLINE 2D et SPLINE cubique ordinaires, retirées du texte donné à
  ezdxf ; un POINT de repère tient la place de chaque suite d'entités retirées, l'ordre du dessin est gardé.

Repli : ezdxf pour tout, comme avant, si le moteur natif manque ou date d'avant ces fonctions (`DXF_API`), si le fichier
sort de l'ordinaire (binaire, structure abîmée, pointeurs en double…), ou si la variable d'environnement
VECTORDRIVE_DXF_PYTHON vaut 1 (essais, comparaison)."""
from __future__ import annotations

import io
import math
import os
import pathlib

import ezdxf
from ezdxf.entities import DXFEntity

from ..core import geom
from ..core.geom import Conic, Contour, Cubic, Line, RunCubic, arc_conics, bulge_segment

try:
    from .. import vdpathops as _mod             # type: ignore[attr-defined]
except ImportError:                              # pragma: no cover
    _mod = None

#: version attendue de ces fonctions du moteur natif
API = 1
#: forcer ezdxf (comparaison, diagnostic)
FORCE_PYTHON = os.environ.get('VECTORDRIVE_DXF_PYTHON', '').strip() not in ('', '0')
#: début du nom des calques des POINT de repère
MARK = '__vd_dxf_suite_'


def _circle(center, r: float) -> Contour:
    return Contour(arc_conics(center, r, r, 0, 360), True)


def _arc(center, r: float, a0: float, a1: float) -> Contour:
    return Contour(arc_conics(center, r, r, a0, (a1 - a0) % 360 or 360))


#: ce que le moteur natif emploie de `core/geom.py`, ou None : ezdxf pour tout (les essais le remplacent par None)
KIT = None
if _mod is not None and getattr(_mod, 'DXF_API', 0) >= API and not FORCE_PYTHON:
    KIT = _mod.DxfKit(geom._NEW, Line, Cubic, list(geom._SET[:6]), Contour, bulge_segment, _circle, _arc)


# --- écriture --------------------------------------------------------------------------------------------------------

class _Raw(DXFEntity):
    """Des entités déjà en texte, à leur place dans l'espace objet."""
    DXFTYPE = 'VD_TEXTE'

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []

    def export_dxf(self, tagwriter) -> None:
        for part in self.parts:
            tagwriter.write_str(part)


class Writer:
    """Les contours d'un dessin écrits dans `msp`, l'espace objet du document ezdxf `out`."""

    def __init__(self, out, msp):
        self.space, self.owner = msp.entity_space, msp.layout_key
        self.next_handle = out.entitydb.next_handle
        self.raw = None
        self.layers: dict[str, bool] = {}                # nom de calque → admis par ezdxf

    def add(self, c: Contour, attribs: dict) -> bool:
        """Ajoute le contour ; False : rien n'est fait, il est à écrire par ezdxf."""
        segs, layer = c.segments, attribs['layer']
        if type(segs) is not list or not self._known(layer):
            return False
        kinds = set(map(type, segs))
        if not kinds <= _KINDS:
            return False
        name, body = 'LWPOLYLINE', None
        if kinds == {Line}:
            body = _mod.dxf_poly(segs, bool(c.closed), None)
        elif Conic in kinds:
            name, body = _with_arcs(c, kinds)
        elif segs:
            name, body = 'SPLINE', _mod.dxf_spline(segs, bool(c.closed), Line, Cubic, Conic)
        if body is None:
            return False
        if self.raw is None or self.space[-1] is not self.raw:
            self.raw = _Raw()
            self.space.add(self.raw)
        true = f"420\n{attribs['true_color']}\n" if 'true_color' in attribs else ''
        self.raw.parts.append(f"  0\n{name}\n  5\n{self.next_handle()}\n330\n{self.owner}\n100\nAcDbEntity\n"
                              f"  8\n{layer}\n 62\n{attribs['color']}\n{true}{body}")
        return True

    def _known(self, layer: str) -> bool:
        ok = self.layers.get(layer)
        if ok is None:
            from ezdxf.lldxf.validator import is_valid_layer_name
            ok = self.layers[layer] = is_valid_layer_name(layer)
        return ok


_KINDS = {Line, Cubic, RunCubic, Conic}


def _with_arcs(c: Contour, kinds: set) -> tuple[str, str | None]:
    """(entité, son texte) d'un contour qui a des arcs, comme `dxf._write_contour`."""
    from .dxf import _bulge_of, full_circle
    circ = full_circle(c) if kinds == {Conic} else None
    if circ is not None:
        (x, y), r = circ
        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(r)):
            return 'CIRCLE', None
        return 'CIRCLE', f'100\nAcDbCircle\n 10\n{float(x)!r}\n 20\n{float(y)!r}\n 30\n0.0\n 40\n{float(r)!r}\n'
    if kinds <= {Line, Conic}:
        bulges = []
        for s in c.segments:
            b = 0.0 if type(s) is Line else _bulge_of(s)
            if b is None:
                break
            bulges.append(b)
        else:
            return 'LWPOLYLINE', _mod.dxf_poly(c.segments, bool(c.closed), bulges)
    segs: list = []
    for s in c.segments:
        if type(s) is Conic and abs(s.w - 1.0) >= 1e-12:  # (poids 1 : fait par le moteur natif)
            segs += s.to_cubics()
        else:
            segs.append(s)
    return 'SPLINE', _mod.dxf_spline(segs, bool(c.closed), Line, Cubic, Conic)


# --- lecture ---------------------------------------------------------------------------------------------------------

class Loaded:
    """Un DXF lu : `doc`, le document ezdxf sans les entités courantes, et celles-ci, suite par suite."""

    def __init__(self, doc, scan, encoding: str):
        self.doc, self._scan = doc, scan
        #: calque du POINT de repère → (première, après la dernière) entité de la suite
        self.runs = {f'{MARK}{k}': span for k, span in enumerate(scan.runs())}
        #: (calque, couleur indexée ou None, couleur vraie ou None) ; chaque entité donne le rang du sien
        self.styles = [(layer.decode(encoding, 'surrogateescape'), aci, rgb) for layer, aci, rgb in scan.styles()]

    def items(self, layer: str):
        """Les entités de la suite dont le repère est sur le calque `layer`, une seule fois : (rang du style, contour
        ou None)."""
        lo, hi = self.runs.pop(layer)
        while lo < hi:
            got = self._scan.items(KIT, lo, hi)          # par paquets : les autres fils avancent entre deux
            lo += len(got)
            yield from got


def load(path) -> Loaded | None:
    """Le DXF `path`, ses entités courantes lues à part ; None : à lire tout entier par ezdxf."""
    if KIT is None:
        return None
    from ezdxf.filemanagement import dxf_file_info
    from ezdxf.lldxf.validator import is_dxf_file
    try:
        data = pathlib.Path(path).read_bytes()
        if data.startswith(b'AutoCAD Binary DXF') or MARK.encode() in data or not is_dxf_file(str(path)):
            return None
        info = dxf_file_info(str(path))
        r12 = info.version <= 'AC1009'
        scan = _mod.DxfScan.of(data, r12, MARK)
        del data
        if scan is None:
            return None
        doc = ezdxf.read(io.StringIO(scan.rest().decode(info.encoding, 'surrogateescape'), newline=None))
        doc.filename = str(path)
        paper = doc.block_records.get('*Paper_Space').dxf.handle
        if (doc.loaded_dxfversion <= 'AC1009') != r12 or str(paper).encode() in scan.owners():
            return None                                  # version mal devinée ; entités d'une présentation
        return Loaded(doc, scan, info.encoding)
    except Exception:                                    # noqa: BLE001 — ezdxf redira ce qui ne va pas, sur le fichier
        return None
