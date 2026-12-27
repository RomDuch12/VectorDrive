"""Fenêtre principale : objets paramétrés : cadrans, hachures, tampons, enveloppes, courbures, ombres, trous.

Méthodes de `MainWindow` rangées ici par sujet (outil `split_mw.py`, texte inchangé) ;
`MainWindow` hérite de `EffectsMixin` (voir `ui/main_window.py`)."""
from __future__ import annotations

from PySide6.QtWidgets import QFileDialog, QMessageBox

from ...core.document import Group, Shape, Text
from ...i18n import tr
from ..canvas import _leaves


class EffectsMixin:
    """Méthodes de la fenêtre principale : objets paramétrés : cadrans, hachures, tampons, enveloppes, courbures,
    ombres, trous."""

    # --- cadrans, multicopie ---------------------------------------------------------
    DIAL_LABELS = {
        'radius': 'Rayon extérieur (mm)', 'start': 'Angle de départ (°, 0 = haut)',
        'sweep': 'Étendue (°, sens horaire)', 'divisions': 'Divisions',
        'major_every': 'Graduation longue toutes les', 'medium_every': 'Graduation moyenne toutes les',
        'major_len': 'Longueur longue (mm)', 'medium_len': 'Longueur moyenne (mm)',
        'minor_len': 'Longueur courte (mm)', 'tick_width': 'Épaisseur (0 = trait)',
        'value_from': 'Première valeur', 'value_to': 'Dernière valeur', 'decimals': 'Décimales',
        'text_height': 'Hauteur des chiffres (mm)', 'text_gap': 'Écart graduations / chiffres (mm)',
        'labels_upright': 'Chiffres droits', 'circle': 'Cercle de base', 'font': 'Police'}

    def _dial_dialog(self, spec):
        from ..dialogs import ParamsDialog
        dlg = ParamsDialog(self, tr('Cadran'), spec, {k: tr(v) for k, v in self.DIAL_LABELS.items()})
        return dlg.result_params() if dlg.exec() else None

    def new_dial(self) -> None:
        from ...core import dial as DL
        circ = self._circle_of_selection()
        center, radius = circ if circ else (self._view_center(), 40.0)
        spec = self._dial_dialog(DL.DialSpec(radius=radius))
        if spec is None:
            return
        tool = self.canvas.selection[0].tool if circ else self.canvas.current_tool_index
        self._add_items([DL.build(spec, center, tool)])

    def edit_dial(self, g: Group) -> None:
        from ...core import dial as DL
        d = dict(g.extra['dial'])
        center = tuple(d.pop('center', (0.0, 0.0)))
        spec = self._dial_dialog(DL.DialSpec.from_dict(d))
        if spec is None:
            return
        new = DL.build(spec, center, g.tool)
        self.push_undo()
        out = self._replace_in_layers([g], {id(g): [new]})
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()

    HATCH_LABELS = {'spacing': 'Pas entre les traits (mm)', 'angle': 'Angle (°)', 'cross': 'Hachures croisées',
                    'inset': 'Retrait du bord (mm)', 'outline': 'Graver aussi le contour', 'pattern': 'Motif',
                    'scale': 'Échelle (motifs de DAO)', 'dot': 'Points des motifs de DAO : Ø (mm, 0 = aucun)'}

    #: motifs de hachure lus dans des fichiers .pat (JSON : [{name, description, lines}])
    HATCH_PAT_KEY = 'hachures/motifs_pat'

    def hatch_user_patterns(self) -> list:
        """Motifs .pat retenus (core.hatch_patterns.HatchPattern)."""
        import json
        from ...core import hatch_patterns as HP
        try:
            raw = json.loads(str(self.settings.value(self.HATCH_PAT_KEY, '') or '') or '[]')
        except ValueError:
            return []
        out = []
        for d in raw if isinstance(raw, list) else []:
            try:
                out.append(HP.HatchPattern(str(d['name']), str(d.get('description', '')),
                                           [HP.PatternLine.from_list(v) for v in d['lines']]))
            except (KeyError, TypeError, ValueError):
                continue
        return out

    def import_hatch_patterns(self, path: str | None = None) -> list:
        """Motifs d'un fichier .pat ajoutés aux motifs retenus ; rend les nouveaux."""
        import json
        from ...core import hatch_patterns as HP
        if path is None:
            path, _f = QFileDialog.getOpenFileName(self, tr('Motifs de hachure'), '',
                                                   tr('Motifs de hachure (*.pat);;Tous les fichiers (*)'))
            if not path:
                return []
        try:
            data = open(path, 'rb').read(4_000_000)
        except OSError as ex:
            QMessageBox.warning(self, tr('Hachures'), str(ex))
            return []
        try:
            text = data.decode('utf-8')
        except UnicodeDecodeError:
            text = data.decode('cp1252', 'replace')
        items, warnings = HP.parse_pat(text)
        mine = self.hatch_user_patterns()
        known = {p.name.lower() for p in mine} | {n.lower() for n in HP.standard()}
        new = [p for p in items if p.name.lower() not in known]
        self.settings.setValue(self.HATCH_PAT_KEY, json.dumps(
            [{'name': p.name, 'description': p.description, 'lines': [ln.to_list() for ln in p.lines]}
             for p in mine + new], ensure_ascii=False))
        if warnings:
            self.statusBar().showMessage(tr('Motifs de hachure : {0} lu(s) ; {1}').format(len(new), warnings[0]), 10000)
        return new

    def _hatch_dialog(self, spec):
        from PySide6.QtWidgets import QPushButton
        from ..dialogs import ParamsDialog
        from ...core import hatch_patterns as HP
        from ...core.hatch import PATTERNS
        user = {p.name: p for p in self.hatch_user_patterns()}
        choices = [(k, tr(v)) for k, v in PATTERNS]
        choices += [(f'pat:{n}', f'{n} — {tr(p.description)}') for n, p in HP.standard().items()]
        choices += [(f'pat:{n}', f'{n} — {p.description}' if p.description else n) for n, p in user.items()]
        if spec.pattern.startswith('pat:') and all(v != spec.pattern for v, _t in choices):
            choices.append((spec.pattern, spec.pattern[4:]))              # motif .pat gardé dans les hachures
        dlg = ParamsDialog(self, tr('Hachures'), spec, {k: tr(v) for k, v in self.HATCH_LABELS.items()},
                           choices={'pattern': choices})
        box, angle = dlg.fields.get('pattern'), dlg.fields.get('angle')
        if box is not None and angle is not None:
            last = [str(box.currentData() or '')]

            def kind_changed(_i):                         # motif de DAO : son angle à lui (0), sinon 45°
                now = str(box.currentData() or '')
                if now.startswith('pat:') != last[0].startswith('pat:'):
                    angle.setValue(0.0 if now.startswith('pat:') else 45.0)
                last[0] = now
            box.currentIndexChanged.connect(kind_changed)

            def import_pat():
                for p in self.import_hatch_patterns():
                    user[p.name] = p
                    box.addItem(f'{p.name} — {p.description}' if p.description else p.name, f'pat:{p.name}')
                    box.setCurrentIndex(box.count() - 1)
            b = QPushButton(tr('Fichier .pat…'))
            b.setToolTip(tr('Lire les motifs de hachure d\'un fichier .pat (gardés pour la prochaine fois)'))
            b.clicked.connect(lambda _=False: import_pat())
            dlg.layout().insertRow(dlg.layout().rowCount() - 1, '', b)
        if not dlg.exec():
            return None
        spec = dlg.result_params()
        spec.spacing = max(0.01, spec.spacing)
        spec.scale = max(0.001, spec.scale)
        name = spec.pattern[4:] if spec.pattern.startswith('pat:') else ''
        if name in user and name not in HP.standard():
            spec.pat = [ln.to_list() for ln in user[name].lines]       # le groupe reste modifiable sans le fichier
        elif not (name and spec.pat and name not in HP.standard()):
            spec.pat = []
        return spec

    def _closed_leaves(self) -> set:
        """Les id() des objets choisis qui ont un contour fermé (`core.hatch.closed_path`) : un trait ouvert reste."""
        from ...core.combine import traced
        from ...core.hatch import closed_path
        return {id(x.source) for x in traced(self.canvas.selection)
                if isinstance(x.source, (Shape, Text)) and closed_path([x.source]).contours}

    def _shown_leaves(self) -> set:
        """Les id() des objets choisis visibles qui ont un tracé : les seuls que les enveloppes prennent."""
        return {id(x) for x in _leaves(self.canvas.selection, True)
                if (x.path if isinstance(x, Shape) else x.outline if isinstance(x, Text) else None)}

    def new_hatch(self) -> None:
        from ...core import hatch as HT
        sel = list(self.canvas.selection)
        source = HT.closed_path(sel)
        if not source.contours:
            QMessageBox.information(self, tr('Hachures'), tr('Sélectionnez des contours fermés.'))
            return
        s = self.settings
        spec = HT.HatchSpec(spacing=float(s.value('hachures/pas', 0.5)), angle=float(s.value('hachures/angle', 45.0)),
                            cross=s.value('hachures/croisees', 'false') in (True, 'true'),
                            inset=float(s.value('hachures/retrait', 0.0)),
                            outline=s.value('hachures/contour', 'true') in (True, 'true'),
                            pattern=str(s.value('hachures/motif', 'lignes') or 'lignes'),
                            scale=float(s.value('hachures/echelle', 1.0) or 1.0),
                            dot=float(s.value('hachures/point', 0.2) or 0.0))
        spec = self._hatch_dialog(spec)
        if spec is None:
            return
        for k, v in (('pas', spec.spacing), ('angle', spec.angle), ('croisees', spec.cross),
                     ('retrait', spec.inset), ('contour', spec.outline), ('motif', spec.pattern),
                     ('echelle', spec.scale), ('point', spec.dot)):
            s.setValue(f'hachures/{k}', v)
        from ..progress import Cancelled, run
        try:                                             # grands dessins : l'interface reste vivante, Annuler possible
            g = run(self, tr('Hachures'), HT.build_from, source, spec, sel[0].tool)
        except Cancelled:
            return
        g = self._minimal_group(g, tr('Hachures'))
        if g is not None:
            self._replace_selection([g], used=self._closed_leaves())
        few = HT.skipped_lines(source, spec)
        if few:                                          # (avant : hachures absentes ou en partie, sans un mot)
            from ...core.hatch_patterns import MAX_FAMILY_LINES
            self.statusBar().showMessage(tr('Motif trop serré : {0} famille(s) de plus de {1} traits non tracée(s) — '
                                            'agrandir l’échelle').format(few, MAX_FAMILY_LINES), 15000)

    def edit_hatch(self, g: Group) -> None:
        from ...core import hatch as HT
        spec = self._hatch_dialog(HT.HatchSpec.from_dict(g.extra['hatch']))
        if spec is None:
            return
        from ..progress import Cancelled, run
        try:
            new = run(self, tr('Hachures'), HT.rebuild, g, spec)
        except Cancelled:
            return
        new = self._minimal_group(new, tr('Hachures'))
        self.push_undo()
        out = self._replace_in_layers([g], {id(g): [new]})
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()

    def _stamp_formats(self) -> list:
        """Les formats de support enregistrés par l'utilisateur : [(nom, forme, largeur, hauteur)]."""
        import json
        from ...core import stamp as SP
        try:
            raw = json.loads(str(self.settings.value('tampon/formats', '[]')))
            return [(str(f[0]), str(f[1]), float(f[2]), float(f[3])) for f in raw if str(f[1]) in SP.SUPPORT_KINDS[1:]]
        except (ValueError, TypeError, IndexError, KeyError):
            return []

    def _stamp_dialog(self, spec):
        import json
        from ..stamp_dialog import StampDialog
        dlg = StampDialog(self, spec, self._stamp_formats())
        if not dlg.exec():
            return None
        self.settings.setValue('tampon/formats', json.dumps(dlg.saved, ensure_ascii=False))
        spec = dlg.result_params()
        for k in ('margin', 'radius', 'border', 'shoulder', 'hatch'):
            setattr(spec, k, max(0.0, getattr(spec, k)))
        if 0 < spec.hatch < 0.01:
            spec.hatch = 0.01
        return spec

    def new_stamp(self) -> None:
        from ...core import stamp as SP
        from ...core.hatch import closed_path
        sel = list(self.canvas.selection)
        if not closed_path(sel).contours:
            QMessageBox.information(self, tr('Tampon'), tr('Sélectionnez des contours fermés.'))
            return
        s = self.settings
        d = SP.StampSpec()
        spec = SP.StampSpec(**{k: (s.value(f'tampon/{k}', v) in (True, 'true')) if isinstance(v, bool)
                               else str(s.value(f'tampon/{k}', v)) if isinstance(v, str)
                               else float(s.value(f'tampon/{k}', v)) for k, v in d.to_dict().items()})
        if spec.support not in SP.SUPPORT_KINDS:
            spec.support = 'auto'
        if spec.cut not in SP.CUT_KINDS:
            spec.cut = 'support'
        spec = self._stamp_dialog(spec)
        if spec is None:
            return
        for k, v in spec.to_dict().items():
            s.setValue(f'tampon/{k}', v)
        g = self._tracked(tr('Tampon'), SP.build, sel, spec, sel[0].tool)
        g = self._minimal_group(g, tr('Tampon'))
        if g is not None:
            self._replace_selection([g], used=self._closed_leaves())
            self._stamp_report(sel, spec)

    def _stamp_report(self, sel, spec) -> None:
        from ...core import stamp as SP
        from ...core.hatch import closed_path
        if SP.overflows(closed_path(sel), spec):
            self.statusBar().showMessage(tr('Attention : le dessin dépasse du support. Cochez « Ajuster le dessin au support » '
                                            'ou réduisez la marge.'), 10000)

    def edit_stamp(self, g: Group) -> None:
        from ...core import stamp as SP
        spec = self._stamp_dialog(SP.StampSpec.from_dict(g.extra['stamp']))
        if spec is None:
            return
        new = self._tracked(tr('Tampon'), SP.rebuild, g, spec)
        if new is None:                                  # annulé
            return
        new = self._minimal_group(new, tr('Tampon'))
        self.push_undo()
        out = self._replace_in_layers([g], {id(g): [new]})
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()

    ENVELOPE_LABELS = {'kind': 'Forme', 'amount': 'Intensité (% de la hauteur, négatif = inversé)',
                       'tolerance': 'Écart maximal (mm)'}

    def _envelope_dialog(self, spec):
        from ..dialogs import ParamsDialog
        from ...core.envelope import KINDS, NAMES
        names = {k: tr(v) for k, v in NAMES.items()}
        dlg = ParamsDialog(self, tr('Enveloppe'), spec, {k: tr(v) for k, v in self.ENVELOPE_LABELS.items()},
                           choices={'kind': [(k, names[k]) for k in KINDS]})
        if not dlg.exec():
            return None
        spec = dlg.result_params()
        spec.tolerance = max(1e-4, spec.tolerance)
        return spec

    def _tracked(self, title: str, fn, *args):
        """`fn(*args)` dans le fil de calcul, avec avancement et Annuler (22/12 : un logo vectorisé de 50 000 points
        laissait la fenêtre sans réponse plus de 45 s) ; None si l'utilisateur annule : rien n'a changé."""
        from ..progress import Cancelled, run
        try:
            return run(self, title, fn, *args)
        except Cancelled:
            self.statusBar().showMessage(tr('Calcul annulé'), 5000)
            return None

    def new_envelope(self) -> None:
        from ...core import envelope as EN
        sel = list(self.canvas.selection)
        if not sel:
            QMessageBox.information(self, tr('Enveloppe'), tr('Sélectionnez au moins un objet.'))
            return
        s = self.settings
        spec = EN.EnvelopeSpec(kind=str(s.value('enveloppe/forme', 'arc')), amount=float(s.value('enveloppe/intensite', 30.0)),
                               tolerance=float(s.value('enveloppe/ecart', 0.005)))
        if spec.kind not in EN.KINDS:
            spec.kind = 'arc'
        spec = self._envelope_dialog(spec)
        if spec is None:
            return
        for k, v in (('forme', spec.kind), ('intensite', spec.amount), ('ecart', spec.tolerance)):
            s.setValue(f'enveloppe/{k}', v)
        g = self._tracked(tr('Enveloppe'), EN.build, sel, spec)
        if g is not None:
            self._replace_selection([g], used=self._shown_leaves(), into=g)

    def _curves_dialog(self, spec, creating: bool = True, keep: bool = True):
        """Réglages de l'enveloppe par courbes ; rend (réglages, garder les courbes) ou None."""
        from dataclasses import asdict, field, make_dataclass
        from ..dialogs import ParamsDialog
        fields = [('turn', int, field(default=spec.turn)), ('tolerance', float, field(default=spec.tolerance))]
        labels = {'turn': tr('Rangement des côtés'), 'tolerance': tr('Écart toléré (mm)')}
        if creating:
            fields.append(('keep', bool, field(default=keep)))
            labels['keep'] = tr('Garder les courbes dans le dessin')
        P = make_dataclass('P', fields)
        dlg = ParamsDialog(self, tr('Enveloppe par courbes'), P(), labels, choices={'turn': self._turn_choices()})
        if not dlg.exec():
            return None
        out = asdict(dlg.result_params())
        spec.turn, spec.tolerance = int(out['turn']), max(1e-4, float(out['tolerance']))
        return spec, bool(out.get('keep', keep))

    def _turn_choices(self) -> list:
        return [(0, tr('Le bas du dessin sur le bas de l’enveloppe')), (1, tr('Sur son côté droit')),
                (2, tr('Sur son haut')), (3, tr('Sur son côté gauche'))]

    def _envelope_why(self, ex) -> str:
        return {'join': tr('Les quatre courbes doivent se toucher bout à bout.'),
                'corners': tr('Le contour de l’enveloppe a besoin de quatre coins.'),
                'area': tr('Les courbes de l’enveloppe n’entourent aucune surface.'),
                'count': tr('Il faut quatre courbes qui se touchent, ou un seul contour fermé.')}.get(str(ex), str(ex))

    def envelope_curves(self, turn: int | None = None, keep: bool | None = None, tolerance: float = 0.005) -> list:
        """Déforme les objets sélectionnés entre les courbes sélectionnées en dernier ; rend le groupe créé."""
        from ...core import coons as CO, envelope as EN
        sel = list(self.canvas.selection)
        picked = CO.pick(sel)
        if picked is None:
            QMessageBox.information(self, tr('Enveloppe par courbes'),
                                    tr('Sélectionnez les objets puis, en dernier, quatre courbes qui se touchent '
                                       'ou un contour fermé.'))
            return []
        objs, curves, sides = picked
        if not objs:
            QMessageBox.information(self, tr('Enveloppe par courbes'), tr('Sélectionnez aussi les objets à déformer.'))
            return []
        s = self.settings
        if turn is None or keep is None:
            base = EN.EnvelopeSpec(kind='courbes', tolerance=float(s.value('enveloppe/ecart', 0.005)),
                                   turn=int(s.value('enveloppe/rangement', 0) or 0))
            answer = self._curves_dialog(base, keep=s.value('enveloppe/garder', 'true') in (True, 'true'))
            if answer is None:
                return []
            base, keep = answer
            turn, tolerance = base.turn, base.tolerance
            s.setValue('enveloppe/rangement', turn)
            s.setValue('enveloppe/garder', keep)
        from ..progress import Cancelled, run
        try:
            g = run(self, tr('Enveloppe par courbes'), EN.build_in_curves, objs, sides, turn, tolerance)
        except Cancelled:
            return []
        if g is None:
            QMessageBox.information(self, tr('Enveloppe par courbes'), tr('Ces objets n’ont pas de contours à déformer.'))
            return []
        self.push_undo(tr('Enveloppe par courbes'))
        gone = objs + ([] if keep else curves)
        from ...core.combine import traced
        out = self._replace_in_layers(gone, {id(objs[0]): [g]}, {g.id: traced(objs)})
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()
        return out

    def relief_warp(self, params: dict | None = None):
        """Grille de déformation : le relief déformé entre les courbes choisies avec lui."""
        from ...core import coons as CO, galbe as GB
        title = tr('Grille de déformation')
        onto, _markers, others = self._typeart_selection()
        if onto is None or not others:
            self.statusBar().showMessage(tr('Sélectionnez le relief et les courbes de l’enveloppe.'), 6000)
            return None
        got = GB.decode(onto)
        if got is None:
            self.statusBar().showMessage(tr('Ce relief ne se relit pas : il doit être posé droit.'), 6000)
            return None
        try:
            sides = CO.sides_of([c for it in others if isinstance(it, Shape) for c in it.path.contours])
        except CO.EnvelopeError as ex:
            self.statusBar().showMessage(self._envelope_why(ex), 6000)
            return None
        v = self._ask('relief_warp', title,
                      [('resolution', float, round(got[3], 4), tr('Pas du relief déformé (mm)')),
                       ('turn', int, 0, tr('Rangement des côtés'))],
                      choices={'turn': self._turn_choices()}, params=params)
        if v is None:
            return None
        from ..progress import Cancelled, run
        try:
            img = run(self, title, CO.warp_image, onto, sides, int(v['turn']), max(0.01, float(v['resolution'])))
        except Cancelled:
            return None
        return self._typeart_put(img, onto, title)

    def edit_envelope(self, g: Group) -> None:
        from ...core import envelope as EN
        if g.extra['envelope'].get('kind') == 'courbes':
            answer = self._curves_dialog(EN.EnvelopeSpec.from_dict(g.extra['envelope']), creating=False)
            spec = answer[0] if answer else None
        else:
            spec = self._envelope_dialog(EN.EnvelopeSpec.from_dict(g.extra['envelope']))
        if spec is None:
            return
        new = self._tracked(tr('Enveloppe'), EN.rebuild, g, spec)
        if new is None:
            return
        self.push_undo()
        out = self._replace_in_layers([g], {id(g): [new]})
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()

    def _bend_dialog(self, spec, creating: bool = True):
        from ...core import pathbend as PB
        from ..dialogs import ParamsDialog
        labels = {'mode': tr('Pose'), 'align': tr('Sur le tracé'), 'height': tr('Hauteur du dessin (%)'),
                  'offset': tr('Écart au tracé (mm, + : à gauche du sens)'),
                  'start': tr('Départ le long du tracé (mm)'), 'gap': tr('Écart entre les copies (mm)'),
                  'flip': tr('En miroir, de l’autre côté du tracé'), 'reverse': tr('Parcourir le tracé dans l’autre sens')}
        if creating:
            labels['keep_guide'] = tr('Garder le tracé dans le dessin')
        labels['tolerance'] = tr('Écart toléré (mm)')
        dlg = ParamsDialog(self, tr('Courber le long d’un tracé'), spec, labels, choices={
            'mode': [('etirer', tr('Étiré sur toute la longueur')), ('garder', tr('À sa taille')),
                     ('repeter', tr('Répété à la suite')), ('repeter_etirer', tr('Répété sur toute la longueur'))],
            'align': [('milieu', tr('Le milieu du dessin')), ('bas', tr('Le bas du dessin')), ('haut', tr('Le haut du dessin'))]})
        if not dlg.exec():
            return None
        spec = dlg.result_params()
        spec.tolerance = max(PB.MIN_TOLERANCE, spec.tolerance)
        spec.height = max(PB.MIN_HEIGHT, abs(spec.height))
        return spec

    def _bend_refused(self, ex: ValueError) -> None:
        from ...core import pathbend as PB
        why = {'start': tr('Le départ est au-delà de la fin du tracé.'),
               'gap': tr('L’écart entre les copies ne laisse plus de place sur le tracé.'),
               'copies': tr('Trop de copies sur ce tracé (plus de {0}) : agrandissez le dessin ou l’écart.').format(PB.MAX_COPIES)}
        QMessageBox.information(self, tr('Courber le long d’un tracé'), why.get(str(ex), str(ex)))

    def _bend_report(self, sources, contour, spec) -> None:
        from ...core import pathbend as PB
        risk = PB.fold_risk(sources, contour, spec)
        if risk:
            self.statusBar().showMessage(tr('Attention : le tracé tourne plus serré ({0} mm de rayon) que le dessin ne s’en écarte '
                                            '({1} mm) : il se replie sur lui-même dans ce virage.').format(
                round(risk[0], 2), round(risk[1], 2)), 12000)

    def bend_along_path(self, spec=None) -> list:
        """Courbe les objets sélectionnés le long du dernier sélectionné."""
        from ...core import pathbend as PB
        title = tr('Courber le long d’un tracé')
        sel = list(self.canvas.selection)
        guide = sel[-1] if sel else None
        if len(sel) < 2 or not isinstance(guide, Shape) or not guide.path.contours:
            QMessageBox.information(self, title, tr('Sélectionnez les objets puis, en dernier, le tracé à suivre.'))
            return []
        if len(guide.path.contours) > 1:
            QMessageBox.information(self, title, tr('Le tracé à suivre doit être d’un seul morceau.'))
            return []
        objs = sel[:-1]
        if spec is None:
            s = self.settings
            spec = PB.BendSpec(mode=str(s.value('courber/pose', 'etirer')), align=str(s.value('courber/place', 'milieu')),
                               height=float(s.value('courber/hauteur', 100.0)), offset=float(s.value('courber/ecart', 0.0)),
                               start=float(s.value('courber/depart', 0.0)), gap=float(s.value('courber/entre', 0.0)),
                               flip=s.value('courber/retourne', 'false') in (True, 'true'),
                               reverse=s.value('courber/sens', 'false') in (True, 'true'),
                               keep_guide=s.value('courber/garder', 'false') in (True, 'true'),
                               tolerance=float(s.value('courber/tolerance', 0.005)))
            if spec.mode not in PB.MODES:
                spec.mode = 'etirer'
            if spec.align not in PB.ALIGNS:
                spec.align = 'milieu'
            spec = self._bend_dialog(spec)
            if spec is None:
                return []
            for k, v in (('pose', spec.mode), ('place', spec.align), ('hauteur', spec.height), ('ecart', spec.offset),
                         ('depart', spec.start), ('entre', spec.gap), ('retourne', spec.flip), ('sens', spec.reverse),
                         ('garder', spec.keep_guide), ('tolerance', spec.tolerance)):
                s.setValue(f'courber/{k}', v)
        from ..progress import Cancelled, run
        try:
            g = run(self, title, PB.build, objs, guide, spec)
        except Cancelled:
            return []
        except ValueError as ex:
            self._bend_refused(ex)
            return []
        if g is None:
            QMessageBox.information(self, title, tr('Rien à courber : le tracé est sans longueur, ou les objets sans contour.'))
            return []
        if spec.keep_guide:
            self.canvas.select(objs)
        self._replace_selection([g], used=self._shown_leaves())
        self._bend_report(objs, guide.path.contours[0], spec)
        return [g]

    def bend_edit(self, g: Group, spec=None) -> Group | None:
        """Double-clic : reprend les réglages d'un dessin courbé."""
        from ...core import pathbend as PB
        if spec is None:
            spec = self._bend_dialog(PB.BendSpec.from_dict(g.extra['path_bend']), creating=False)
            if spec is None:
                return None
        from ..progress import Cancelled, run
        try:
            new = run(self, tr('Courber le long d’un tracé'), PB.rebuild, g, spec)
        except Cancelled:
            return None
        except ValueError as ex:
            self._bend_refused(ex)
            return None
        if new is None:
            return None
        self.push_undo()
        out = self._replace_in_layers([g], {id(g): [new]})
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()
        return new

    SHADOW_LABELS = {'kind': 'Ombre', 'angle': 'Direction (°, 0 = vers la droite)', 'distance': 'Longueur (mm)',
                     'gap': 'Écart avec l\'objet (mm)', 'keep': 'Garder l\'objet'}

    def _shadow_dialog(self, spec):
        from ..dialogs import ParamsDialog
        dlg = ParamsDialog(self, tr('Ombrage'), spec, {k: tr(v) for k, v in self.SHADOW_LABELS.items()},
                           choices={'kind': [('pleine', tr('Pleine (extrusion)')), ('portee', tr('Portée (copie décalée)')),
                                             ('eclairage', tr('Parties éclairées (liseré côté lumière)'))]})
        if not dlg.exec():
            return None
        spec = dlg.result_params()
        spec.distance, spec.gap = max(0.001, spec.distance), max(0.0, spec.gap)
        return spec

    def new_shadow(self) -> None:
        from ...core import shadow as SH
        from ...core.hatch import closed_path
        sel = list(self.canvas.selection)
        if not closed_path(sel).contours:
            QMessageBox.information(self, tr('Ombrage'), tr('Sélectionnez des contours fermés.'))
            return
        s = self.settings
        spec = SH.ShadowSpec(kind=str(s.value('ombrage/type', 'pleine')), angle=float(s.value('ombrage/angle', -45.0)),
                             distance=float(s.value('ombrage/longueur', 1.0)), gap=float(s.value('ombrage/ecart', 0.0)),
                             keep=s.value('ombrage/garder', 'true') in (True, 'true'))
        if spec.kind not in SH.KINDS:
            spec.kind = 'pleine'
        spec = self._shadow_dialog(spec)
        if spec is None:
            return
        for k, v in (('type', spec.kind), ('angle', spec.angle), ('longueur', spec.distance),
                     ('ecart', spec.gap), ('garder', spec.keep)):
            s.setValue(f'ombrage/{k}', v)
        g = self._tracked(tr('Ombrage'), SH.build, sel, spec, sel[0].tool)
        if g is None:
            return
        g = self._minimal_group(g, tr('Ombrage'))
        if g is not None:
            self._replace_selection([g], used=self._closed_leaves())

    def edit_shadow(self, g: Group) -> None:
        from ...core import shadow as SH
        spec = self._shadow_dialog(SH.ShadowSpec.from_dict(g.extra['shadow']))
        if spec is None:
            return
        new = self._tracked(tr('Ombrage'), SH.rebuild, g, spec)
        if new is None:
            return
        new = self._minimal_group(new, tr('Ombrage'))
        self.push_undo()
        out = self._replace_in_layers([g], {id(g): [new]})
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()

    HOLE_LABELS = {'diameter': 'Diamètre (mm)', 'depth': 'Profondeur (mm)'}

    def _hole_dialog(self, spec, title: str, keep: bool | None = None):
        """Diamètre et profondeur ; `keep` : case « garder le diamètre des
        cercles » (conversion). Rend (spec, keep) ou None."""
        from dataclasses import make_dataclass
        from ..dialogs import ParamsDialog
        labels = {k: tr(v) for k, v in self.HOLE_LABELS.items()}
        if keep is not None:
            P = make_dataclass('P', [('diameter', float), ('depth', float), ('keep', bool)])
            params = P(spec.diameter, spec.depth, keep)
            labels['keep'] = tr('Garder le diamètre des cercles')
        else:
            params = spec
        dlg = ParamsDialog(self, title, params, labels)
        if not dlg.exec():
            return None
        r = dlg.result_params()
        from ...core.holes import HoleSpec
        out = HoleSpec(diameter=max(0.001, r.diameter), depth=max(0.0, r.depth))
        return out, getattr(r, 'keep', False)

    def new_holes(self) -> None:
        """Cercles sélectionnés → trous ; sans cercle, un trou au centre de la vue."""
        from ...core import holes as HO
        sel = list(self.canvas.selection)
        circles = [it for it in sel if HO.circle_of(it) is not None]
        if circles:
            first = HO.spec_of(circles[0])
            res = self._hole_dialog(HO.HoleSpec(first.diameter, first.depth),
                                    tr('Changer {0} cercle(s) en trous').format(len(circles)), keep=True)
            if res is None:
                return
            spec, keep = res
            new = HO.convert(circles, spec, keep_diameter=keep)
            self.push_undo()
            out = self._replace_in_layers(circles, {k: [v] for k, v in new.items()})
            self.canvas.invalidate()
            self.canvas.select(out)
            self._on_doc_changed()
            return
        res = self._hole_dialog(HO.HoleSpec(), tr('Trou de perçage'))
        if res is None:
            return
        self._add_items([HO.make(self._view_center(), res[0], self.canvas.current_tool_index)])

    def edit_holes(self, items=None) -> None:
        """Diamètre et profondeur des trous sélectionnés (centres gardés)."""
        from ...core import holes as HO
        holes = [it for it in (items or self.canvas.selection) if HO.is_hole(it)]
        if not holes:
            return
        res = self._hole_dialog(HO.spec_of(holes[0]), tr('Trous ({0})').format(len(holes)))
        if res is None:
            return
        self.push_undo()
        out = self._replace_in_layers(holes, {id(h): [HO.updated(h, res[0])] for h in holes})
        self.canvas.invalidate()
        self.canvas.select(out)
        self._on_doc_changed()
