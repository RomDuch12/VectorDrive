"""Fenêtre principale : commandes CAO : attaques, déformation, export STL, gribouillage, points, centre de masse.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `CadMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

import pathlib

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox

from ...core import geom
from ...core.document import Group, Shape, Text
from ...core.geom import Affine
from ..canvas import _leaves
from ...i18n import tr


class CadMixin:
    """Méthodes de la fenêtre principale : commandes CAO : attaques, déformation, export STL, gribouillage, points,
    centre de masse."""

    def contour_lead(self, dp, params: dict | None = None):
        """Entrée et sortie du contour cliqué, à la place de celles de l'opération (TE : Ponts et E/S tangentielles manuels). Rend
        la marque posée ou changée, None si rien n'a changé. `params` : réponses données d'avance (essais)."""
        got = self.canvas.lead_pick(dp)
        if got is None:
            self.statusBar().showMessage(tr('Cliquer près d\'un contour fermé.'), 5000)
            return None
        leaf, i, q = got
        old = leaf.extra['lead_xy'][i] if i is not None else None
        if old is not None:                              # ce qu'il a déjà, et « retirer » n'est jamais gardé
            self.settings.setValue('cad/contour_lead', {'lead_in': float(old[2]), 'lead_out': float(old[3]), 'remove': False})
        else:
            last = self.settings.value('cad/contour_lead', None)
            if isinstance(last, dict):
                self.settings.setValue('cad/contour_lead', dict(last, remove=False))
        p = self._ask('contour_lead', tr('Entrée et sortie de ce contour'),
                      [('lead_in', float, 2.0, tr('Entrée : rayon, longueur ou distance (mm, 0 = sans)')),
                       ('lead_out', float, 2.0, tr('Sortie : rayon, longueur ou distance (mm, 0 = sans)')),
                       ('remove', bool, False, tr('Retirer ce réglage'))], params=params)
        if p is None:
            return None
        steps = self.step_state()
        self.push_undo()
        marks = list(leaf.extra.get('lead_xy') or [])    # liste neuve : le pas d'annulation garde l'ancienne
        if p['remove']:
            if i is not None:
                del marks[i]
            mark = None
        else:
            mark = [q[0], q[1], max(0.0, float(p['lead_in'])), max(0.0, float(p['lead_out']))]
            if i is not None:
                marks[i] = mark
            else:
                marks.append(mark)
        if marks:
            leaf.extra['lead_xy'] = marks
        else:
            leaf.extra.pop('lead_xy', None)
        self.drop_idle_step(steps)                       # (les mêmes valeurs qu'avant)
        self.canvas.documentChanged.emit()
        return mark

    def _selected_contours(self):
        from ...cam import strategies as S
        return [c for it in _leaves(self.canvas.selection) if (p := S.item_geometry(it)) is not None
                for c in p.contours if c.segments]

    def distort(self, kind: str, params: dict | None = None) -> list:
        """Déformations des formes choisies (textes en contours) ; rend les
        nouvelles formes, qui remplacent la sélection (annulable)."""
        from ...core import distort as D
        shapes = self._selected_shapes()
        if not shapes:
            self.statusBar().showMessage(tr('Sélectionnez des formes.'), 4000)
            return []
        spec = {'zigzag': [('amplitude', float, 1.0, tr('Amplitude (mm)')),
                           ('wavelength', float, 4.0, tr('Longueur d\'onde (mm)')),
                           ('smooth', bool, False, tr('Vagues arrondies'))],
                'roughen': [('size', float, 0.5, tr('Écart maxi (mm)')), ('detail', float, 1.0,
                                                                           tr('Points par mm')),
                            ('seed', int, 1, tr('Tirage (autre nombre : autre résultat)'))],
                'pucker': [('amount', float, 30.0, tr('Dilater (+) / contracter (−) (%)'))],
                'twist': [('angle', float, 45.0, tr('Angle au centre (°)'))],
                'scallop': [('step', float, 5.0, tr('Largeur d\'un feston (mm)')),
                            ('bulge', float, 0.5, tr('Bombé : 0,5 nuage, 1 demi-cercles')),
                            ('inward', bool, False, tr('Vers l\'intérieur'))]}[kind]
        title = {'zigzag': tr('Zigzag'), 'roughen': tr('Rugosité'), 'pucker': tr('Contracter / dilater'),
                 'twist': tr('Torsion'), 'scallop': tr('Festons')}[kind]
        p = self._ask(f'fx_{kind}', title, spec, params=params)
        if p is None:
            return []
        fn = {'zigzag': lambda q: D.zigzag(q, float(p['amplitude']), float(p['wavelength']), bool(p['smooth'])),
              'roughen': lambda q: D.roughen(q, float(p['size']), float(p['detail']), int(p['seed'])),
              'pucker': lambda q: D.pucker_bloat(q, float(p['amount']) / 100.0),
              'twist': lambda q: D.twist(q, float(p['angle'])),
              'scallop': lambda q: D.scallop(q, float(p['step']), float(p['bulge']), bool(p['inward']))}[kind]
        new = self._each_path(title, fn, shapes)
        if new is None:                                  # annulé
            return []
        self._replace_selection(new, one=self._selected_leaves())
        if kind == 'scallop' and float(p['step']) > 0:
            wide = max(D.scallop_step(s.path, float(p['step'])) for s in shapes)
            if wide > float(p['step']) * 1.001:
                self.statusBar().showMessage(tr('Festons élargis à {0} mm : {1} au plus par contour').format(
                    f'{wide:.3f}'.replace('.', ','), D.MAX_ARCS), 15000)
        return new

    def export_stl(self, path: str | None = None, params: dict | None = None) -> int:
        """Reliefs choisis (socle compris) et formes fermées choisies (extrudées)
        en un fichier STL ; rend le nombre de triangles écrits."""
        import numpy as np
        from ...core import galbe as GB
        from ...core import progress
        from ...core.document import Image
        from ...io import stl_write as STL
        from ...core import solids as SO
        onto_all = [it for it in _leaves(self.canvas.selection) if isinstance(it, Image) and 'galbe' in it.extra]
        vols = [s for it in _leaves(self.canvas.selection) if (s := SO.of_item(it)) is not None]
        _o, _m, others = self._typeart_selection()
        try:
            reg = self._region_followed([it for it in others if not SO.is_solid(it)], tr('Exporter en STL'))
        except progress.Cancelled:
            return 0
        if not onto_all and reg is None and not vols:
            self.statusBar().showMessage(tr('Sélectionnez des reliefs, des volumes ou des formes fermées.'), 5000)
            return 0
        p = self._ask('stl', tr('Exporter en STL'),
                      [('base', float, 2.0, tr('Socle sous les reliefs (mm)')),
                       ('height', float, 3.0, tr('Hauteur des formes extrudées (mm)')),
                       ('max_cells', int, 1_000_000, tr('Points d\'un relief au plus (allège le fichier)'))],
                      params=params)
        if p is None:
            return 0
        if path is None:
            start = str(pathlib.Path(self._last_dir('stl')) / (pathlib.Path(self.path or 'dessin').stem + '.stl'))
            path, _ = QFileDialog.getSaveFileName(self, tr('Exporter en STL'), start, tr('STL (*.stl)'))
            if not path:
                return 0
            self._remember_dir('stl', path)

        def mesh() -> int:
            parts = []
            for img in onto_all:
                progress.check()
                got = GB.decode(img)
                if got is None:
                    continue
                H, x0, y1, res = got
                stride = max(1, int(np.ceil(np.sqrt(H.size / max(1000, int(p['max_cells']))))))
                parts.append(STL.heightmap_mesh(H, x0, y1, res, float(p['base']), stride))
            if reg is not None:
                parts.append(STL.extrude_mesh(reg, float(p['height'])))
            parts.extend(s.triangles() for s in vols if not s.is_empty())   # volumes : tels quels
            progress.check()                             # au-delà, le fichier s'écrit d'une traite
            return STL.write_stl(path, np.concatenate(parts)) if parts else 0
        try:
            n = self._tracked(tr('Exporter en STL'), mesh)
        except OSError as ex:
            QMessageBox.warning(self, tr('Exporter en STL'), str(ex))
            return 0
        if not n:                                        # annulé, ou rien à écrire
            return 0
        self.statusBar().showMessage(tr('STL écrit : {0} ({1} triangles)').format(path, n), 8000)
        return n

    def scribble(self, params: dict | None = None):
        """Gribouillis : zigzag continu dans les formes fermées choisies (ajouté,
        au même outil) ; rend le groupe."""
        from ...core import scribble as SB
        from ...core.document import Group
        shapes = self._selected_shapes()
        if not shapes:
            self.statusBar().showMessage(tr('Sélectionnez des formes fermées.'), 4000)
            return None
        p = self._ask('gribouillis', tr('Gribouillis'),
                      [('angle', float, 45.0, tr('Angle des lignes (°)')), ('spacing', float, 1.0, tr('Écart (mm)')),
                       ('overshoot', float, 0.0, tr('Débord des pointes (mm, négatif : en deçà du bord)')),
                       ('variation', float, 0.0, tr('Variation (0 à 1)')),
                       ('seed', int, 1, tr('Tirage (autre nombre : autre résultat)'))], params=params)
        if p is None:
            return None
        spec = SB.ScribbleSpec(**{k: p[k] for k in ('angle', 'spacing', 'overshoot', 'variation', 'seed')})
        out = self._each_path(tr('Gribouillis'), lambda q: SB.scribble(q, spec), shapes)
        if out is None:                                  # annulé
            return None
        out = [s for s in out if s.path.contours]
        if not out:
            self.statusBar().showMessage(tr('Aucune forme fermée à remplir.'), 4000)
            return None
        g = Group(children=out, name=tr('Gribouillis'))
        self._add_items([g])
        return g

    def cad_points(self, kind: str, params: dict | None = None):
        """Diviser (n parts) / Mesurer (tous les d mm) : des marqueurs le long
        des courbes choisies, groupés ; rend le groupe."""
        from ...core import cadtools as C, forms as F, progress
        from ...core.document import Group
        cs = self._selected_contours()
        if not cs:
            self.statusBar().showMessage(tr('Sélectionnez une courbe.'), 4000)
            return None
        spec = ([('count', int, 5, tr('Nombre de parts'))] if kind == 'divide' else
                [('step', float, 10.0, tr('Longueur entre repères (mm)')),
                 ('from_end', bool, False, tr('Depuis la fin de la courbe'))])
        spec += [('look', int, 2, tr('Aspect du repère (0 à 9)')), ('size', float, float(self.canvas.marker_size),
                                                                     tr('Taille (mm)')),
                 ('orient', bool, False, tr('Repères tournés selon la courbe'))]
        p = self._ask(kind, tr('Diviser') if kind == 'divide' else tr('Mesurer'), spec, params=params)
        if p is None:
            return None
        want = C.marks_count(cs, kind, p['count'] if kind == 'divide' else float(p['step']))
        if not want <= C.MAX_MARKS:                      # (10 000 000 parts : figé, puis la mémoire épuisée)
            self.statusBar().showMessage(tr('Trop de repères : {0}, {1} au plus. Moins de parts, ou un pas plus long.')
                                         .format(f'{want:,.0f}'.replace(',', '\u202f'),
                                                 f'{C.MAX_MARKS:,}'.replace(',', '\u202f')), 10000)
            return None
        title = tr('Diviser') if kind == 'divide' else tr('Mesurer')

        def work() -> list:
            pts = []
            for k, c in enumerate(cs):
                progress.step(k / 2, len(cs))
                pts += C.divide(c, int(p['count'])) if kind == 'divide' else C.measure(c, float(p['step']),
                                                                                      bool(p['from_end']))
            marks = []
            for k, (x, y, a) in enumerate(pts):
                progress.step((len(pts) + k) / 2, len(pts))
                marks.append(F.make(F.Marker(cx=x, cy=y, look=int(p['look']) % 10, size=float(p['size']),
                                             angle=a if p.get('orient') else 0.0), tool))
            return marks
        tool = self.canvas.current_tool_index
        marks = self._tracked(title, work)
        if marks is None:                                # annulé
            return None
        if not marks:
            self.statusBar().showMessage(tr('Courbe trop courte pour ce pas.'), 5000)
            return None
        g = Group(children=marks, name=tr('Division') if kind == 'divide' else tr('Mesure'))
        self._add_items([g])
        self.statusBar().showMessage(tr('{0} repère(s) posé(s)').format(len(marks)), 5000)
        return g

    def cad_change(self, point=None) -> list:
        """Changer par un point (CHANGE, d'après CADCraft) : le point cliqué
        (ou donné) devient le bout le plus proche de chaque trait droit
        choisi et un point de chaque cercle choisi (même centre) ; un texte
        choisi seul y est posé par son origine. Objets verrouillés écartés ;
        une annulation. Rend les objets changés."""
        from ...core import cadtools as CT
        from ...core.document import struct_copy
        sel = [it for it in self.canvas.selection if not it.locked]
        if not sel:
            self.statusBar().showMessage(tr('Sélectionnez d\'abord les traits, cercles ou le texte à changer.'), 6000)
            return []
        if point is None:
            from .. import tools as T
            self._pick_point(T, lambda q: self.cad_change(q), tr('Cliquez le point de changement'))
            return []
        p = (float(point[0]), float(point[1]))
        new_for = {}
        if len(sel) == 1 and isinstance(sel[0], Text):
            x, y = sel[0].matrix.apply((0.0, 0.0))
            new_for[id(sel[0])] = sel[0].transformed(Affine.translation(p[0] - x, p[1] - y))
        else:
            for it in sel:
                if not isinstance(it, Shape) or 'solid' in it.extra:
                    continue
                cs = [CT.change_point(c, p) for c in it.path.contours]
                if any(c is not None for c in cs):
                    n = struct_copy(it)
                    n.path = geom.Path([c2 or c for c, c2 in zip(it.path.contours, cs)])
                    new_for[id(it)] = n
        if not new_for:
            self.statusBar().showMessage(tr('Point de changement ignoré : ni trait droit, ni cercle, ni texte seul.'),
                                         6000)
            return []
        self.push_undo()

        def swap(items):                                 # objets dans les groupes aussi
            for g in items:
                if isinstance(g, Group):
                    g.children = swap(g.children)
            return [new_for.get(id(it), it) for it in items]
        for L in self.canvas.doc.layers:
            L.items = swap(L.items)
        new = list(new_for.values())
        self.canvas.select(new)
        self.canvas.invalidate()
        self._on_selection()
        self._on_doc_changed()
        self.statusBar().showMessage(tr('{0} objet(s) changé(s)').format(len(new)), 6000)
        return new

    def cad_lengthen(self, params: dict | None = None) -> int:
        """Allonger / raccourcir les contours ouverts choisis ; rend leur nombre."""
        from ...core import cadtools as C
        from ...core.geom import Path as P
        sel = [it for it in _leaves(self.canvas.selection) if isinstance(it, Shape)
               and any(not c.closed for c in it.path.contours)]
        if not sel:
            self.statusBar().showMessage(tr('Sélectionnez un contour ouvert.'), 4000)
            return 0
        p = self._ask('allonger', tr('Allonger'),
                      [('mode', str, 'delta', tr('Mode')), ('value', float, 5.0, tr('Valeur (mm ou %)')),
                       ('end', str, 'fin', tr('Bout'))],
                      choices={'mode': [('delta', tr('De Δ (négatif : raccourcir)')), ('total', tr('Longueur totale')),
                                        ('pourcent', tr('Pourcentage de la longueur'))],
                               'end': [('fin', tr('Fin')), ('debut', tr('Début')), ('les_deux', tr('Les deux'))]},
                      params=params)
        if p is None:
            return 0
        made, short = [], 0                              # tout est calculé avant de toucher au dessin
        for sh in sel:
            out, moved = [], False
            for c in sh.path.contours:
                try:
                    out.append(c if c.closed else C.lengthen(c, p['mode'], float(p['value']), p['end']))
                    moved = moved or not c.closed
                except ValueError:                       # plus rien n'en resterait : laissé tel quel, et dit
                    out.append(c)
                    short += 1
            if moved:
                made.append((sh, P(out)))
        if made:
            self.push_undo(tr('Allonger'))
            for sh, path in made:
                sh.path = path
            self.canvas.invalidate([sh for sh, _path in made])
            self._on_doc_changed()
        if short:
            self.statusBar().showMessage(tr('{0} forme(s) changée(s) ; {1} contour(s) trop court(s) pour cette valeur, '
                                            'laissé(s) tel(s) quel(s)').format(len(made), short), 8000)
        return len(made)

    def cad_center_marks(self, params: dict | None = None):
        """Repères de centre des cercles et arcs choisis ; rend le groupe."""
        from ...core import cadtools as C
        from ...core.document import Group
        found = [cr for c in self._selected_contours() if (cr := C.circle_of(c)) is not None]
        if not found:
            self.statusBar().showMessage(tr('Aucun cercle ni arc dans la sélection.'), 4000)
            return None
        p = self._ask('centre', tr('Repères de centre'),
                      [('size', float, 2.0, tr('Taille de la croix (mm)')),
                       ('lines', bool, True, tr('Traits débordant du cercle')),
                       ('extend', float, 2.0, tr('Débord (mm)'))], params=params)
        if p is None:
            return None
        tool = self.canvas.current_tool_index
        marks = [Shape(path=C.center_mark(ctr, r, float(p['size']), float(p['extend']), bool(p['lines'])), tool=tool)
                 for ctr, r in found]
        g = Group(children=marks, name=tr('Repères de centre'))
        self._add_items([g])
        return g

    def cad_massprop(self, show: bool = True) -> dict | None:
        """Propriétés de masse des formes fermées choisies (fenêtre, texte copiable)."""
        from ...core import cadtools as C
        from ...core.geom import Path as P
        cs = self._selected_contours()
        if not cs:
            self.statusBar().showMessage(tr('Sélectionnez des formes fermées.'), 4000)
            return None
        m = self._tracked(tr('Propriétés de masse'), C.mass_properties, P(cs))
        if m is None:                                    # annulé
            return None
        if show:
            if 'centroid' in m:
                ox, oy = self.canvas.origin
                gx, gy = m['centroid']
                lines = [tr('Aire : {0:.3f} mm²').format(m['area']), tr('Périmètre : {0:.3f} mm').format(m['perimeter']),
                         tr('Centre de gravité : X {0:.3f} ; Y {1:.3f} mm').format(gx - ox, gy - oy),
                         tr('Moments d\'inertie (au centre de gravité) : Ix {0:.1f} ; Iy {1:.1f} ; Ixy {2:.1f} mm⁴')
                         .format(m['Ixx'], m['Iyy'], m['Ixy']),
                         tr('Moment polaire : {0:.1f} mm⁴').format(m['J']),
                         tr('Rayons de giration : kx {0:.3f} ; ky {1:.3f} mm').format(m['kx'], m['ky'])]
            else:
                lines = [tr('Aucune forme fermée : périmètre {0:.3f} mm').format(m['perimeter'])]
            box = QMessageBox(self)
            from ..fit import release
            release(box)                                     # fermée : détruite
            box.setWindowTitle(tr('Propriétés de masse'))
            box.setText('\n'.join(lines))
            box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            box.exec()
            box.deleteLater()
        return m
