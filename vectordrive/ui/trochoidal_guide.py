"""Le tutoriel de l'usinage trochoïdal : dans le guide (F1) et dans une fenêtre à côté du formulaire. Ses dessins sont
faits par le calcul lui-même (`cam.trochoidal`) : ils montrent ce que la machine fera. Son exemple est un dessin
fabriqué (`ressources/exemples/trochoidal.vdz`), ouvert comme un dessin neuf."""
from __future__ import annotations

import html
import math
import pathlib

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QTextCursor, QTextDocument
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QTextBrowser, QVBoxLayout

from ..i18n import tr

EXAMPLE = pathlib.Path(__file__).resolve().parents[1] / 'ressources' / 'exemples' / 'trochoidal.vdz'
#: préfixe des liens et des dessins du tutoriel
LINK = 'tuto:'
#: taille des dessins (pixels, à l'échelle 1) et finesse
SIZE, FINE = (280, 150), 2
#: les dessins
NAMES = frozenset({'boucle', 'engagement', 'exemple', 'geometries', 'largeur', 'pas', 'forme', 'copeau', 'entree',
                   'finition', 'angles', 'pontets', 'auto', 'curseur'})


def title() -> str:
    return tr('Tutoriel : usinage trochoïdal')


def chapters() -> list:
    """[(titre, [(nom, texte, dessin ou '', lien ou '')])] : tout le tutoriel."""
    return [
        (tr('À quoi ça sert'), [
            (tr('Le principe'), tr('Au lieu d’enfoncer tout son diamètre dans la matière, l’outil avance en petites '
                                   'boucles. Chaque boucle n’enlève qu’un mince croissant, puis l’outil revient sans '
                                   'couper.'),
             'boucle', ''),
            (tr('Ce qu’on y gagne'), tr('L’effort reste faible et régulier, les copeaux sortent, l’outil refroidit '
                                        'pendant le retour. On peut donc descendre profond en une passe, avec toute '
                                        'l’arête.'), '', ''),
            (tr('L’engagement'), tr('C’est la part du tour de l’outil qui touche la matière, en degrés. Une rainure '
                                    'pleine fait 180°. Le trochoïdal la tient sous la valeur choisie, angles compris, '
                                    'dès que l’outil est au fond.'),
             'engagement', '')]),
        (tr('Quand s’en servir, et quand non'), [
            (tr('Oui'), tr('Rainure profonde (plus d’un diamètre), matière dure ou qui colle, outil long ou fragile, '
                           'détourage d’une plaque épaisse, poche profonde.'), '', ''),
            (tr('Non'), tr('Gravure ou poche peu profonde (moins d’un demi-diamètre) : une poche ordinaire va plus '
                           'vite. Rainure de la largeur de l’outil : impossible, il lui faut de la place pour '
                           'tourner.'), '', ''),
            (tr('La machine'), tr('Elle change de sens sans arrêt : une machine lente à accélérer n’atteindra pas '
                                  'l’avance demandée. Le programme est aussi plus long qu’un détourage '
                                  'ordinaire.'), '', '')]),
        (tr('Trois clics : le mode automatique'), [
            (tr('1. La forme'), tr('Choisir le contour de la poche, avec ses îlots, puis Créer un parcours › '
                                   'Trochoïdal. La poche peut avoir n’importe quelle forme.'), '', ''),
            (tr('2. La fraise et la profondeur'), tr('Une fraise droite, plus petite que les passages à vider. Sa '
                                                     'longueur utile, ses dents, sa broche et son avance viennent de '
                                                     'sa fiche.'), '', ''),
            (tr('3. OK'), tr('Le reste est calculé : des boucles larges où il y a de la place, étroites dans les bras, '
                             'les passes, les avances, puis une passe de finition le long du bord.'), 'auto', ''),
            (tr('Ce qui est trop étroit'), tr('L’outil n’y va pas : le calcul le dit, avec la surface et l’endroit, et '
                                              'le montre sur le dessin. À reprendre avec une fraise plus petite.'),
             '', '')]),
        (tr('Le curseur Agressivité'), [
            (tr('Prudent, courant, poussé'), tr('Un seul curseur règle ensemble l’avance par boucle, la profondeur par '
                                                'passe, l’avance et le ralentissement dans les angles. Au milieu : '
                                                'courant.'), 'curseur', ''),
            (tr('Prudent (0 %)'), tr('ae 5 % du diamètre, ap la moitié de la longueur utile, copeau aux 8 dixièmes de '
                                     'celui de la fiche, retour à la vitesse de coupe.'), '', ''),
            (tr('Courant (50 %)'), tr('ae 10 %, ap toute la longueur utile, copeau de la fiche, retour 1,5 fois plus '
                                      'vite.'), '', ''),
            (tr('Poussé (100 %)'), tr('ae 15 %, ap toute la longueur utile, copeau de la fiche, retour 2 fois plus '
                                      'vite, sans ralentir dans les angles.'), '', ''),
            (tr('Par matière'), tr('Ces ae et ap sont les valeurs d’origine, les mêmes pour toutes les matières. Le '
                                   'bouton Tableau… du formulaire les change, matière par matière, d’après vos essais. '
                                   'La matière du dessin est prise d’office. Une opération enregistrée garde ses '
                                   'valeurs tant que vous ne reprenez pas le tableau.'), '', ''),
            (tr('L’avance'), tr('Un petit engagement amincit le copeau. L’avance de la fiche est donc relevée, jusqu’à '
                                '2 fois ; le formulaire montre le calcul.'), '', ''),
            (tr('Ses bornes'), tr('Jamais plus que la longueur utile, le copeau de la fiche, ou 2 fois son avance. '
                                  'Avec une fraise longue (plus de 4 fois son diamètre) ou fine (moins de 2 mm), le '
                                  'haut du curseur est tenu, et le formulaire le dit.'), '', ''),
            (tr('Changer ae ou ap'), tr('Écrire la valeur voulue : elle reste, le curseur règle les autres. Le bouton '
                                        'Auto la rend au calcul.'), '', ''),
            (tr('À vérifier'), tr('Ce sont des points de départ, pas une table de coupe. Suivez le fabricant de '
                                  'l’outil, essayez à vide, puis dans une chute.'), '', '')]),
        (tr('Pas à pas, sur l’exemple'), [
            (tr('1. Ouvrir l’exemple'), tr('Une plaque fabriquée de 120 × 80 × 10 mm, une fraise de 6 mm, trois '
                                           'opérations : une poche en automatique, une rainure et un détourage à '
                                           'pontets en manuel.'), 'exemple', 'exemple'),
            (tr('2. Ouvrir la poche'), tr('Double clic sur l’opération. Bouger le curseur : le dessin et les valeurs '
                                          'suivent.'), '', ''),
            (tr('3. Lire le résultat'), tr('Sous les réglages : l’engagement, les passes, les avances, le copeau, le '
                                           'débit de matière, le temps. Une ligne rouge dit ce qui ne va pas.'),
             '', ''),
            (tr('4. Calculer et regarder'), tr('OK, puis Simuler : les boucles, l’entrée et la fin se voient dans la '
                                               'matière.'), '', ''),
            (tr('5. Essayer le mode manuel'), tr('Réglage › Manuel ouvre tous les réglages. Ses boutons Prudent, '
                                                 'Courant et Poussé remplissent les champs, à retoucher ensuite.'),
             '', ''),
            (tr('6. Essai à vide'), tr('Toujours un premier passage au-dessus de la pièce, puis un essai dans une '
                                       'chute.'), '', '')]),
        (tr('Chaque réglage'), [
            (tr('Usiner'), tr('Une poche, une rainure le long d’un tracé ouvert ou fermé, ou un détourage autour ou '
                              'dans un contour.'), 'geometries', ''),
            (tr('Largeur de la rainure'), tr('Plus large que l’outil. Une rainure large tourne rond et se vide bien ; '
                                             'une rainure étroite va plus vite. 1,5 fois le diamètre d’office.'),
             'largeur', ''),
            (tr('Avance par boucle (ae)'), tr('Le pas entre deux boucles, en % du diamètre, en mm ou par l’angle '
                                              'd’engagement. L’un calcule l’autre. Un petit pas ménage l’outil.'),
             'pas', ''),
            (tr('Profondeur par passe (ap)'), tr('D’office, toute la longueur utile de l’outil. C’est là que le '
                                                 'trochoïdal gagne du temps.'), '', ''),
            (tr('Forme de la boucle'), tr('En D, le retour est tout droit : plus court. En cercle, il finit le tour : '
                                          'plus doux.'), 'forme', ''),
            (tr('Avance et relevage du retour'), tr('Pendant le retour l’outil ne coupe pas : il peut aller plus vite, '
                                                    'et se soulever un peu pour ne pas frotter le fond.'), '', ''),
            (tr('Épaisseur de copeau'), tr('Un petit engagement amincit le copeau : l’outil frotte au lieu de couper. '
                                           'Donner le copeau voulu (catalogue du fabricant) : une avance corrigée est '
                                           'proposée. Elle n’est écrite que si vous la prenez.'), 'copeau', ''),
            (tr('Entrée'), tr('En hélice ou en rampe si l’outil coupe en bout. Dans un trou déjà percé, ou par '
                              'l’extérieur de la plaque, sinon. Pendant une hélice ou une rampe l’outil coupe tout '
                              'autour, sur une faible hauteur : la pente la règle.'), 'entree', ''),
            (tr('Avalant ou opposition'), tr('En avalant, le copeau commence épais et finit mince : le choix '
                                             'courant.'), '', ''),
            (tr('Surépaisseur et finition'), tr('La surépaisseur reste à la fin. Les passes de finition, elles, '
                                                'longent le bord pour l’amener à la cote et effacer les vagues des '
                                                'boucles.'), 'finition', ''),
            (tr('Dans les angles'), tr('Là où une boucle entière n’entre pas, l’outil en fait de plus petites jusqu’au '
                                       'fond du coin. Un pas plus court et une avance plus lente y sont possibles.'),
             'angles', ''),
            (tr('Pontets'), tr('Sous leur hauteur, la rainure s’arrête de chaque côté du pontet, et l’outil redescend '
                               'en hélice de l’autre côté.'), 'pontets', '')]),
        (tr('Erreurs courantes'), [
            (tr('« Rainure trop étroite »'), tr('L’outil n’a pas la place de tourner : rainure plus large, outil plus '
                                                'petit, ou moins de surépaisseur.'), '', ''),
            (tr('L’outil siffle ou chauffe'), tr('Copeau trop mince : augmenter l’avance (voir le copeau visé), pas la '
                                                 'broche.'), '', ''),
            (tr('L’outil vibre'), tr('Réduire la profondeur par passe, puis le pas. Vérifier la sortie de '
                                     'l’outil.'), '', ''),
            (tr('Des endroits non vidés'), tr('La poche y est plus étroite que l’outil. Reprendre avec un outil plus '
                                              'petit.'), '', ''),
            (tr('La machine saccade'), tr('Boucle en cercle, avance plus basse, ou rainure plus large.'), '', ''),
            (tr('Programme très long'), tr('Un pas plus grand réduit le nombre de boucles : monter le curseur, ou '
                                           'ae.'), '', '')]),
    ]


# --- dessins, faits par le calcul ----------------------------------------------------------------------
_MOVES: dict = {}


def _moves(key: str, contours, D: float = 6.0, **settings) -> list:
    """Le parcours d'un petit exemple (gardé) : [(genre, points)]."""
    if key in _MOVES:
        return _MOVES[key]
    from ..cam import model, strategies, trochoidal
    from ..core.document import Document, Shape
    from ..core.geom import Path
    doc = Document()
    items = []
    for cs in contours:
        sh = Shape(path=Path(cs))
        doc.add(sh)
        items.append(sh.id)
    tool = model.CamTool(name='F', kind='fraise', diameter=D, cut_length=20.0, feed=1000.0, plunge=200.0,
                         spindle=10000.0)
    setup = model.CamSetup()
    setup.tools = [tool]
    settings.setdefault('troch_mode', 'manuel')
    op = model.Operation(kind='trochoidal', tool_id=tool.id, items=items, depth=6.0, troch_return=2000.0, **settings)
    setup.operations = [op]
    back, (out, prev) = trochoidal.settings(op, tool).back, ([], None)
    for m in strategies.compute(doc, setup, op).moves:
        if prev is not None and m.kind not in ('rapid', 'plunge') and m.z < 0:
            pts = [(prev.x, prev.y)] + ([q[:2] for q in model.arc_points((prev.x, prev.y, prev.z), m, 0.03)] if m.is_arc
                                        else [(m.x, m.y)])
            rate = float(m.fin) if isinstance(m.fin, model.Rate) else 0
            kind = 'retour' if abs(rate - back) < 1e-6 else 'entree' if 0 < rate <= 200 else 'coupe'
            out.append(('fin' if m.fin is True else kind, pts, m.z))
        prev = m
    _MOVES[key] = out
    return out


def _poly(pts, closed: bool = True):
    from ..core.geom import polyline
    return polyline([(float(x), float(y)) for x, y in pts], closed)


def _draw_moves(p, box: QRectF, moves, shapes, colors, D: float = 6.0, slot: bool = True, keep=None,
                pad: float = 1.0) -> None:
    """Le parcours `moves` dans `box` : la matière, ce qu'il dégage, les formes du dessin, les boucles."""
    xs = [q[0] for _k, pts, _z in moves for q in pts]
    ys = [q[1] for _k, pts, _z in moves for q in pts]
    m = D / 2 + pad
    x0, x1, y0, y1 = min(xs) - m, max(xs) + m, min(ys) - m, max(ys) + m
    k = min(box.width() / (x1 - x0), box.height() / (y1 - y0))
    ox, oy = box.center().x() - k * (x0 + x1) / 2, box.center().y() + k * (y0 + y1) / 2

    def at(q):
        return QPointF(ox + k * q[0], oy - k * q[1])

    def path(pts):
        w = QPainterPath(at(pts[0]))
        for q in pts[1:]:
            w.lineTo(at(q))
        return w
    p.fillRect(box, QColor(colors['matter']))
    pen = QPen(QColor(colors['free']), D * k)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setBrush(Qt.BrushStyle.NoBrush)
    low = min(z for _k, _p2, z in moves)
    for _kind, pts, z in moves:
        if z <= low + 1e-6 or keep is None:
            p.setPen(pen)
            p.drawPath(path(pts))
    for kind, pts, z in moves:
        if keep is not None and z > low + 1e-6:
            continue
        p.setPen(QPen(QColor({'coupe': colors['cut'], 'retour': colors['back'], 'entree': colors['ink'],
                              'fin': colors['hot']}[kind]), 2.0 if kind == 'fin' else 1.0))
        p.drawPath(path(pts))
    p.setPen(QPen(QColor(colors['ink']), 2))
    for pts in shapes:
        p.drawPath(path(pts))


def _circle(cx, cy, r):
    return [(cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))) for a in range(0, 361, 6)]


def picture(name: str, colors: dict | None = None) -> QImage:
    """Le dessin `name` du tutoriel."""
    from ..core.geom import circle
    from . import trochoidal_form as F
    c = {'matter': '#ced4da', 'free': '#ffffff', 'ink': F.INK, 'cut': F.CUT, 'back': F.BACK, 'hot': F.HOT,
         **(colors or {})}
    w, h = SIZE
    img = QImage(w * FINE, h * FINE, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(c['free']))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(FINE, FINE)
    font = p.font()
    font.setPixelSize(12)
    p.setFont(font)
    box = QRectF(4, 4, w - 8, h - 8)
    left, right = QRectF(4, 4, w / 2 - 6, h - 24), QRectF(w / 2 + 2, 4, w / 2 - 6, h - 24)

    def label(area, text):
        p.setPen(QColor(c['ink']))
        p.drawText(QRectF(area.left(), h - 19, area.width(), 16), Qt.AlignmentFlag.AlignCenter, text)

    def loop(area, D=6.0, width=10.0, step=0.9, shape='d'):
        from ..cam.trochoidal import angle_of
        a = angle_of(step, (width - D) / 2, D / 2)
        F.draw_loop(p, area, D, width, step, a, shape)
        return a
    line = [(0, 0), (16, 0)]
    if name in ('boucle', 'engagement'):
        a = loop(QRectF(4, 4, w - 8, h - 24))
        label(box, tr('engagement {0}°').format(round(a)) if name == 'engagement' else
              tr('orange : coupe, vert : retour'))
    elif name == 'largeur':
        loop(left, width=8.0)
        loop(right, width=12.0)
        label(left, tr('1,3 × Ø'))
        label(right, tr('2 × Ø'))
    elif name == 'curseur':
        third = (w - 8) / 3
        for i, (step, text) in enumerate(((0.3, tr('prudent')), (0.6, tr('courant')), (0.9, tr('poussé')))):
            area = QRectF(4 + i * third, 4, third - 4, h - 24)
            loop(area, width=12.0, step=step)
            label(area, text)
    elif name == 'auto':
        pts = [(0, 0), (11, 0), (11, 2.6), (22, 2.6), (22, 8), (11, 8), (11, 10.6), (0, 10.6)]
        _draw_moves(p, QRectF(4, 4, w - 8, h - 24), _moves('auto', [[_poly(pts)]], 4.0, troch_geom='poche',
                                                           troch_mode='auto', troch_pct=20.0), [pts + pts[:1]], c, 4.0)
        label(box, tr('larges où il y a de la place, étroites dans le bras'))
    elif name == 'pas':
        label(left, tr('5 % : {0}°').format(round(loop(left, step=0.3))))
        label(right, tr('20 % : {0}°').format(round(loop(right, step=1.2))))
    elif name == 'forme':
        loop(left, step=1.0)
        loop(right, step=1.0, shape='cercle')
        label(left, tr('en D'))
        label(right, tr('cercle'))
    elif name == 'copeau':                               # le copeau : épais à l'entrée, mince à la sortie
        for area, deg, text in ((left, 90, tr('90° : copeau entier')), (right, 35, tr('35° : copeau aminci'))):
            r, x, y = 42.0, area.center().x() - 12, area.center().y() + 22
            p.setPen(QPen(QColor(c['ink']), 1.2))
            p.drawEllipse(QPointF(x, y), r, r)
            chip = QPainterPath()
            pts = [math.radians(v) for v in range(0, deg + 1, 3)]
            outer = [QPointF(x + (r + 11 * math.sin(v)) * math.cos(v), y - (r + 11 * math.sin(v)) * math.sin(v))
                     for v in pts]
            inner = [QPointF(x + r * math.cos(v), y - r * math.sin(v)) for v in pts]
            chip.moveTo(inner[0])
            for q in outer + inner[::-1]:
                chip.lineTo(q)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c['hot']))
            p.drawPath(chip)
            p.setBrush(Qt.BrushStyle.NoBrush)
            label(area, text)
    elif name == 'geometries':
        third = (w - 8) / 3
        L = [(0, 0), (18, 0)]
        square = [(0, 0), (16, 0), (16, 12), (0, 12), (0, 0)]
        for i, (key, text, shape, kw) in enumerate((
                ('g1', tr('rainure'), L, {'troch_geom': 'rainure', 'troch_slot': 7.0}),
                ('g2', tr('détourage'), square, {'troch_geom': 'detourage', 'troch_slot': 6.0}),
                ('g3', tr('poche'), square, {'troch_geom': 'poche'}))):
            area = QRectF(4 + i * third, 4, third - 4, h - 24)
            moves = _moves(key, [[_poly(shape if i == 0 else shape[:-1], i > 0)]], 4.0, troch_pct=16.0, **kw)
            p.save()
            p.setClipRect(area)
            _draw_moves(p, area, moves, [shape], c, 4.0)
            p.restore()
            label(area, text)
    elif name == 'entree':
        for area, key, text, kw in ((left, 'e1', tr('hélice'), {}),
                                    (right, 'e2', tr('rampe'), {'troch_entry': 'rampe'})):
            moves = _moves(key, [[_poly(line, False)]], troch_slot=10.0, troch_pct=14.0, troch_entry_angle=8.0, **kw)
            p.save()
            p.setClipRect(area)
            _draw_moves(p, area, moves, [], c)
            p.restore()
            label(area, text)
    elif name == 'finition':
        pts = [(0, 0), (22, 0)]
        _draw_moves(p, QRectF(4, 4, w - 8, h - 24),
                    _moves('fin', [[_poly(pts, False)]], troch_slot=11.0, troch_pct=12.0, troch_fin_n=1,
                           troch_fin_e=0.4), [], c)
        label(box, tr('rouge : la passe de finition'))
    elif name == 'angles':
        pts = [(0, 0), (20, 0), (20, 14), (0, 14)]
        _draw_moves(p, QRectF(4, 4, w - 8, h - 24),
                    _moves('ang', [[_poly(pts)]], 5.0, troch_geom='detourage', side='interieur',
                           troch_slot=8.0, troch_pct=12.0),
                    [pts + pts[:1]], c, 5.0, pad=3.0)
        label(box, tr('des boucles de plus en plus petites dans les coins'))
    elif name == 'pontets':
        pts = [(0, 0), (26, 0), (26, 14), (0, 14)]
        _draw_moves(p, QRectF(4, 4, w - 8, h - 24),
                    _moves('pon', [[_poly(pts)]], 4.0, troch_geom='detourage', troch_slot=6.0, troch_pct=14.0, tabs=2,
                           tab_width=3.0, tab_height=2.0), [pts + pts[:1]], c, 4.0, keep=True)
        label(box, tr('sous la hauteur des pontets'))
    elif name == 'exemple':
        pts = [(0, 0), (30, 0), (30, 18), (0, 18)]
        _draw_moves(p, QRectF(4, 4, w - 8, h - 24),
                    _moves('exe', [[_poly(pts), circle((15.0, 9.0), 3.0)]], 4.0, troch_geom='poche', troch_pct=14.0),
                    [pts + pts[:1], _circle(15, 9, 3)], c, 4.0)
        label(box, tr('une poche et son îlot'))
    p.end()
    img.setDevicePixelRatio(FINE)
    return img


class Pages(QTextBrowser):
    """Une page qui fait les dessins du tutoriel au moment où ils paraissent (F1 s'ouvre sans les attendre)."""

    def loadResource(self, kind, url):                   # noqa: N802 — API Qt
        name = url.toString()
        if name.startswith(LINK) and name[len(LINK):] in NAMES:
            name = name[len(LINK):]
            if name in _PICTURES or name in QUICK:
                return _kept(name)
            waiting = self.__dict__.setdefault('_waiting', [])
            if name not in waiting:                      # à faire : la page d'abord, puis un dessin à la fois
                waiting.append(name)
                QTimer.singleShot(60, self, self.draw_next)
            blank = QImage(*SIZE, QImage.Format.Format_ARGB32_Premultiplied)
            blank.fill(Qt.GlobalColor.transparent)
            return blank
        return super().loadResource(kind, url)

    def draw_next(self) -> None:
        """Un dessin de plus, mis à sa place dans la page."""
        waiting = self.__dict__.get('_waiting')
        if not waiting:
            return
        name = waiting.pop(0)
        doc = self.document()
        doc.addResource(QTextDocument.ResourceType.ImageResource, QUrl(LINK + name), _kept(name))
        doc.markContentsDirty(0, doc.characterCount())
        self.viewport().update()
        if waiting:
            QTimer.singleShot(60, self, self.draw_next)

    def setHtml(self, text: str) -> None:                # noqa: N802 — API Qt
        super().setHtml(text)
        self.fit()

    def resizeEvent(self, ev) -> None:                   # noqa: N802 — API Qt
        super().resizeEvent(ev)
        self.fit()

    def fit(self) -> None:
        """Les dessins rétrécis à la largeur de la page (colonne étroite)."""
        doc = self.document()
        wide = min(SIZE[0], max(60, self.viewport().width() - 4 * int(doc.documentMargin()) - 2))
        if getattr(self, '_wide', None) == (wide, doc.characterCount()):
            return
        self._wide = (wide, doc.characterCount())
        found, block = [], doc.begin()
        while block.isValid():
            if '\ufffc' in block.text():
                it = block.begin()
                while not it.atEnd():
                    f = it.fragment()
                    if f.charFormat().isImageFormat():
                        found.append((f.position(), f.length(), f.charFormat().toImageFormat()))
                    it += 1
            block = block.next()
        cur = QTextCursor(doc)
        for at, n, form in found:
            if form.name().startswith(LINK) and form.width() != wide:
                form.setWidth(wide)
                form.setHeight(wide * SIZE[1] / SIZE[0])
                cur.setPosition(at)
                cur.setPosition(at + n, QTextCursor.MoveMode.KeepAnchor)
                cur.setCharFormat(form)


_PICTURES: dict = {}
#: les dessins sans parcours à calculer : faits tout de suite
QUICK = frozenset({'boucle', 'engagement', 'curseur', 'largeur', 'pas', 'forme', 'copeau'})


def _kept(name: str) -> QImage:
    if name not in _PICTURES:
        _PICTURES[name] = picture(name)
    return _PICTURES[name]


def row_html(name: str, text: str, pic: str, link: str, colors: tuple) -> str:
    """Une ligne du tutoriel ; `colors` : (texte, lien, texte atténué)."""
    _ink, blue, soft = colors[:3]
    e = html.escape
    out = (f'<p style="margin-top:5px; margin-bottom:3px"><b>{e(name)}</b><br><span '
           f'style="color:{soft}">{e(text)}</span>')
    if link:
        out += (f'<br><a href="{LINK}{link}" style="color:{blue}">{e(tr("Ouvrir l’exemple"))}</a>')
    if pic:
        out += f'<br><img src="{LINK}{pic}" width="{SIZE[0]}" height="{SIZE[1]}">'
    return out + '</p>'


# --- l'exemple --------------------------------------------------------------------------------------------
def open_example(win) -> bool:
    """L'exemple ouvert comme un dessin neuf (jamais enregistré par-dessus celui du logiciel)."""
    from ..io import native
    win._open_in_tab(native.read(EXAMPLE), None)
    win.statusBar().showMessage(tr('Exemple ouvert dans un nouvel onglet : FAO › Calculer, puis Simuler'), 8000)
    return True


class TutorialWindow(QDialog):
    """Le tutoriel à côté du formulaire d'une opération."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(title())
        self.page = Pages(self)
        self.page.setOpenLinks(False)
        self.page.anchorClicked.connect(lambda url: self.follow(url.toString()))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        bb.rejected.connect(self.close)
        lay = QVBoxLayout(self)
        lay.addWidget(self.page, 1)
        lay.addWidget(bb)
        self.fill()
        self.resize(420, 640)
        area = self.screen().availableGeometry() if self.screen() is not None else None
        if area is not None:
            self.resize(min(420, area.width() - 40), min(640, area.height() - 60))
            self.move(area.right() - self.width() - 10, area.top() + 30)

    def fill(self) -> None:
        from .theme import current
        from .themes import mix
        c = current().colors
        colors = (c['text'], c['link'], mix(c['text'], c['base'], 0.3))
        out = [f'<h3>{html.escape(title())}</h3>']
        for head, rows in chapters():
            out.append(f'<h4>{html.escape(head)}</h4>')
            out += [row_html(*r, colors) for r in rows]
        self.page.setHtml(''.join(out))

    def follow(self, link: str) -> None:
        """L'exemple : le formulaire doit d'abord être fermé."""
        from PySide6.QtWidgets import QToolTip
        QToolTip.showText(self.cursor().pos(), tr('Fermer d’abord le formulaire, puis F1 › Tutoriel : usinage '
                                                  'trochoïdal'),
                          self.page)
