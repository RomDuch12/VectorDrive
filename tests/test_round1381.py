"""Round « reps » (demande du 15/12 : « eps importé manque un cadre + 1ere lettre ») : import EPS — le premier tracé
peint après un détourage est gardé ; abrégés lus dans le prologue ; tracé en cours gardé par gsave / grestore et jamais
gravé deux fois ; rectangles, arcs, matrices retenues ; données d'image sautées ; ce qui est ignoré est dit.
Tous les fichiers sont fabriqués ici. Les tracés sont comparés point par point, dans leur sens."""
import math
import os
import pathlib
import tempfile
import time
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'reps.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'

from vectordrive.io import postscript, registry  # noqa: E402

PT = 25.4 / 72
HEAD = b'%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 200 200\n%%EndComments\n%%BeginProlog\n%%EndProlog\n'
PAGE = '0 0 mo 0 200 li 200 200 li 200 0 li cp '
A = '10 10 mo 20 10 li 15 30 li 10 10 li cp '              # une « lettre »
B = '30 10 mo 40 10 li 35 30 li 30 10 li cp '
BOX = '5 5 moveto 50 5 lineto 50 40 lineto 5 40 lineto closepath '
TRI = '5 5 moveto 50 5 lineto 50 40 lineto '               # ouvert
# les mêmes tracés tels qu'on les attend : points dans l'ordre, puis « Z » si le contour est fermé
A_ = ((10, 10), (20, 10), (15, 30), (10, 10), 'Z')
B_ = ((30, 10), (40, 10), (35, 30), (30, 10), 'Z')
BOX_ = ((5, 5), (50, 5), (50, 40), (5, 40), (5, 5), 'Z')
TRI_ = ((5, 5), (50, 5), (50, 40))
TRIZ = TRI_ + ((5, 5), 'Z')
LAST, LAST_ = ' 60 60 moveto 80 85 lineto stroke ', ((60, 60), (80, 85))


def prolog(*defs):
    return HEAD.replace(b'%%EndProlog', '\n'.join(defs).encode('latin-1') + b'\n%%EndProlog')


def read(body, head=HEAD):
    raw = body if isinstance(body, bytes) else body.encode('latin-1')
    return postscript.read_bytes(head + raw + b'\n%%EOF\n')


def points(c):
    """Les points d'un contour, en points arrondis, dans leur ordre ; « Z » : fermé."""
    ends = [c.segments[0].p0] + [s.p2 if hasattr(s, 'w') else s.p1 if not hasattr(s, 'p3') else s.p3
                                 for s in c.segments]
    return tuple((round(x / PT, 2), round(y / PT, 2)) for x, y in ends) + (('Z',) if c.closed else ())


def flat(items):
    """[contours de chaque objet]."""
    return [[points(c) for c in it.path.contours] for it in items]


def drawn(body, head=HEAD):
    return flat(read(body, head)[0])


class Clipping(unittest.TestCase):

    def test_first_letter_after_a_clip_is_kept(self):
        # l'écriture d'Illustrator 9 et plus : chaque bloc détoure, puis peint sans newpath
        for clip in ('clp', 'eclp', 'clp_npth', 'eoclp_npth'):
            with self.subTest(clip=clip):
                got = drawn(f'gsave np gsave {PAGE}{clip} [1 0 0 1 0 0 ]ct gsave {PAGE}{clip} '
                            f'false sop 0 0 0 1 cmyk {A}f {B}f grestore '
                            f'gsave {PAGE}{clip} {A}f grestore grestore grestore')
                self.assertEqual(got, [[A_], [B_], [A_]])

    def test_first_frame_line_after_a_clip_is_kept(self):
        got = drawn(f'gsave {PAGE}clp 0 lw 1 lc [] 0 dsh 5 5 mo 5 190 li false sop @ 5 190 mo 190 190 li @ grestore')
        self.assertEqual(got, [[((5, 5), (5, 190))], [((5, 190), (190, 190))]])

    def test_clip_abbreviations_are_read_in_the_prologue(self):
        rect = '0 0 200 200 re '
        re_def = '/re {4 2 roll moveto 1 index 0 rlineto 0 exch rlineto neg 0 rlineto closepath} def'
        for w in ('/W {clip newpath} def', '/W {clip newpath} bind def', '/cut {clip newpath} def /W {cut} def',
                  '/W {clip n_p} def /n_p /newpath load def', '/np2{newpath}bdf /cn{eoclip np2}def /W/cn ldf'):
            with self.subTest(w=w):
                # `W` qui vide le tracé (Poppler) : le rectangle de page ne se soude pas à la première lettre
                self.assertEqual(drawn(f'{rect}W {A}f {B}f', prolog(re_def, w)), [[A_], [B_]])
        # `W` qui le garde (Cairo) : W n jette, W puis peinture dessine
        cairo = prolog(re_def, '/W {clip} bind def', '/n {newpath} bind def', '/f {fill} bind def')
        self.assertEqual(drawn(f'{rect}W n {A}f {BOX}W f', cairo), [[A_], [BOX_]])
        # une définition qu'on ne sait pas réduire laisse à l'abrégé son sens habituel
        hard = prolog('/W {dup type /x eq {clip} {pop} ifelse} def')
        self.assertEqual(drawn(f'{rect}W n {A}f', hard), [[A_]])

    def test_paint_abbreviations_are_read_in_the_prologue(self):
        head = prolog('/cl {closepath} def', '/ce {closepath eofill} def', '/TR {2 setlinewidth stroke} def',
                      '/FS {gsave fill grestore stroke} def',
                      '/PS {currentdict /w known {stroke} {newpath} ifelse} def',
                      '/T {grestore} def', '/e {concat gsave dup} def')
        self.assertEqual(drawn(f'{TRI}cl TR {TRI}ce {TRI}FS {TRI}PS', head), [[TRIZ], [TRIZ], [TRIZ], [TRI_]])
        # un grestore dont le gsave est dans une procédure non exécutée n'est pas pris
        self.assertEqual(drawn(f'gsave 100 0 translate T {LAST}', head), [[((160, 60), (180, 85))]])

    def test_a_path_both_clipped_and_painted_is_drawn_once(self):
        for tail in ('clip stroke', 'eoclip fill', 'W f', 'W* f*', 'clip gsave fill grestore stroke',
                     'gsave clip newpath 1 1 moveto grestore stroke', 'gsave clip grestore stroke'):
            with self.subTest(tail=tail):
                self.assertEqual(drawn(BOX + tail), [[BOX_]])

    def test_a_clip_alone_is_never_drawn(self):
        dot = ((1, 1), (3, 1), (3, 3), (1, 3), (1, 1), 'Z')
        for clip in ('5 5 45 35 rectclip', '5 5 45 35 re W n', BOX + 'clip newpath', BOX + 'gsave W n grestore n',
                     BOX + 'clip gsave newpath grestore n',
                     BOX + 'clip 6 6 moveto 7 7 lineto gsave newpath grestore n', '5 5 45 35 re clp', '5 5 45 35 re n'):
            with self.subTest(clip=clip):
                self.assertEqual(drawn('1 1 2 2 rectfill ' + clip + LAST), [[dot], [LAST_]])
                self.assertEqual(drawn('1 1 2 2 rectfill ' + clip), [[dot]])

    def test_a_clip_before_a_moved_drawing_leaves_it_in_place(self):
        there = tuple((p[0] + 100, p[1] + 50) if p != 'Z' else p for p in A_)
        self.assertEqual(drawn(f'gsave {PAGE}clp [1 0 0 1 100 50 ]ct {A}f {A}f grestore {A}f'),
                         [[there], [there], [A_]])


class SavedPath(unittest.TestCase):

    def test_grestore_gives_the_path_back(self):
        # le détourage et ce qu'il contient, puis le cadre tracé
        self.assertEqual(drawn(f'{BOX}gsave clip newpath {LAST}grestore stroke'), [[LAST_], [BOX_]])
        # ce que le bloc ajoute au tracé ne reste pas dehors
        self.assertEqual(drawn(f'{TRI}gsave 70 70 lineto 1 1 moveto 2 2 lineto grestore stroke'), [[TRI_]])
        self.assertEqual(drawn(f'{TRI}gsave gsave newpath grestore 70 70 lineto grestore stroke'), [[TRI_]])

    def test_grestore_gives_the_colour_back(self):
        items, _ = read(f'1 0 0 setrgbcolor gsave 0 0 1 setrgbcolor {BOX}b* grestore {TRI}stroke '
                        f'0 1 0 0 K 0 0 1 0 k {A}B* {B}f*')
        self.assertEqual([it.extra['_color'] for it in items], ['#0000ff', '#ff0000', '#ff00ff', '#ffff00'])

    def test_fill_and_stroke_of_the_same_path_make_one_shape(self):
        for tail, want in (('gsave fill grestore stroke', TRIZ), ('gsave stroke grestore fill', TRIZ),
                           ('gsave stroke grestore closepath stroke', TRIZ), ('gsave stroke grestore b*', TRIZ),
                           ('gsave fill grestore closepath stroke', TRIZ), ('gsave fill grestore closepath fill', TRIZ),
                           ('closepath gsave fill grestore fill', TRIZ), ('gsave stroke grestore stroke', TRI_),
                           ('gsave stroke grestore 5 90 lineto stroke', TRI_ + ((5, 90),))):
            with self.subTest(tail=tail):
                self.assertEqual(drawn(TRI + tail), [[want]])
        # deux surfaces de tours différents restent deux formes
        self.assertEqual(drawn(TRI + 'gsave fill grestore 5 90 lineto fill'),
                         [[TRIZ], [TRI_ + ((5, 90), (5, 5), 'Z')]])

    def test_only_what_is_added_to_a_painted_path_is_drawn(self):
        self.assertEqual(drawn(f'{BOX}gsave fill grestore 60 60 moveto 80 85 lineto stroke'), [[BOX_], [LAST_]])
        self.assertEqual(drawn(f'{TRI}gsave fill grestore 70 70 lineto stroke'), [[TRIZ], [((50, 40), (70, 70))]])
        # ReportLab : le secteur rempli, puis tiré avec son dernier côté écrit à l'arrondi près
        wedge = ('50 50 20 0 90 arc gsave 50 50 lineto fill grestore 50 50 lineto 70.0001 50 lineto closepath stroke')
        self.assertEqual(drawn(wedge), [[((70, 50), (50, 70), (50, 50), (70, 50), 'Z')]])
        # un abrégé de trait inconnu ne vide pas le tracé : chaque forme reste écrite une fois
        n = 300
        body = ''.join(f'{i} 0 moveto {i + 1} 0 lineto {i} 1 lineto closepath gsave fill grestore Trait\n'
                       for i in range(n))
        self.assertEqual([len(s) for s in drawn(body)], [1] * n)

    def test_the_closing_side_of_a_shorter_path_is_added(self):
        side = [((50, 40), (5, 5))]
        for more, first in (('5 90 lineto fill', TRI_ + ((5, 90), (5, 5), 'Z')),
                            ('5 90 lineto stroke', TRI_ + ((5, 90),)),
                            ('5 90 lineto 5 5 lineto stroke', TRI_ + ((5, 90), (5, 5), 'Z')),
                            ('5 90 lineto 9 9 lineto fill', TRI_ + ((5, 90), (9, 9), (5, 5), 'Z'))):
            with self.subTest(more=more):
                self.assertEqual(drawn(f'{TRI}gsave {more} grestore closepath stroke'), [[first], side])
        # le côté est déjà dans la forme gardée : rien à ajouter, dans un sens ou dans l'autre
        for more in (((5, 5), (9, 90)), ((5, 5), (9, 90), (20, 99)), ((9, 90), (5, 5), (50, 40))):
            with self.subTest(more=more):
                to = ''.join(f'{x} {y} lineto ' for x, y in more)
                self.assertEqual(drawn(f'{TRI}gsave {to}stroke grestore closepath stroke'), [[TRI_ + more]])
        self.assertEqual(drawn(f'{TRI}gsave fill grestore gsave 5 5 lineto 9 90 lineto stroke grestore stroke'),
                         [[TRIZ], [((5, 5), (9, 90))]])

    def test_two_ends_of_the_same_path_are_both_drawn(self):
        self.assertEqual(drawn(f'{TRI}gsave 5 90 lineto fill grestore 90 90 lineto stroke'),
                         [[TRI_ + ((5, 90), (5, 5), 'Z')], [((50, 40), (90, 90))]])
        self.assertEqual(drawn(f'{TRI}gsave 5 90 lineto stroke grestore 90 90 lineto gsave stroke grestore stroke'),
                         [[TRI_ + ((5, 90),)], [((50, 40), (90, 90))]])
        # prolongé trois fois : chaque trait une fois
        self.assertEqual(drawn(f'{TRI}gsave fill grestore 70 70 lineto gsave stroke grestore 80 70 lineto stroke'),
                         [[TRIZ], [((50, 40), (70, 70))], [((70, 70), (80, 70))]])

    def test_both_open_contours_are_closed_by_a_later_fill(self):
        got = drawn(f'{TRI}60 60 moveto 80 60 lineto 80 80 lineto gsave stroke grestore fill')
        self.assertEqual(got, [[TRIZ, ((60, 60), (80, 60), (80, 80), (60, 60), 'Z')]])

    def test_save_and_grestoreall(self):
        self.assertEqual(drawn(f'save gsave 100 0 translate gsave {TRI} restore {LAST}'), [[LAST_]])
        self.assertEqual(drawn(f'gsave 7 7 translate gsave 100 0 translate grestoreall {LAST}'), [[LAST_]])


class Matrix(unittest.TestCase):

    def test_matrix_changed_inside_a_path(self):
        self.assertEqual(drawn('10 10 moveto 100 0 translate 0 10 lineto stroke'), [[((10, 10), (100, 10))]])
        # closepath revient au départ, là où il a été posé ; la suite repart de ce point
        self.assertEqual(drawn('10 10 moveto 100 0 translate 2 2 scale 0 10 lineto 10 10 lineto closepath stroke'),
                         [[((10, 10), (100, 20), (120, 20), (10, 10), 'Z')]])
        self.assertEqual(drawn('10 10 moveto 20 10 lineto 2 2 scale 10 10 lineto closepath 5 0 rlineto stroke'),
                         [[((10, 10), (20, 10), (20, 20), (10, 10), 'Z'), ((10, 10), (20, 10))]])

    def test_kept_matrix_is_given_back(self):
        ellipse = 'matrix currentmatrix 100 100 translate 30 20 scale 0 0 1 0 360 arc setmatrix '
        want = ((130, 100), (100, 120), (70, 100), (100, 80), (130, 100), 'Z')
        self.assertEqual(drawn(ellipse + 'stroke ' + LAST), [[want], [LAST_]])
        # rempli avec un trait jusqu'au centre, puis tiré seul (ReportLab) : le cercle seul
        self.assertEqual(drawn(ellipse + 'gsave 100 100 lineto eofill grestore stroke' + LAST), [[want], [LAST_]])
        # la même, gardée sous un nom et rendue deux fois
        self.assertEqual(drawn('/m0 matrix currentmatrix def 9 9 scale m0 setmatrix' + LAST
                               + '3 3 scale m0 setmatrix' + LAST), [[LAST_], [LAST_]])


class Operators(unittest.TestCase):

    def test_rectangles(self):
        def r(x, y, w, h):
            return ((x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y), 'Z')
        self.assertEqual(drawn('1 2 3 4 rectfill 10 20 30 -5 rectstroke 5 5 10 12 re f 7 7 1 2 re S'),
                         [[r(1, 2, 3, 4)], [r(10, 20, 30, -5)], [r(5, 5, 10, 12)], [r(7, 7, 1, 2)]])
        self.assertEqual(drawn('[1 2 3 4 20 20 5 6] rectfill 1 2 3 4 [1 0 0 1 0 0] rectstroke'),
                         [[r(1, 2, 3, 4), r(20, 20, 5, 6)], [r(1, 2, 3, 4)]])
        # un tableau pris par une procédure, ou suivi d'autres nombres, n'est pas la matrice du rectangle
        head = prolog('/myct {dup 0 get pop pop} def')
        self.assertEqual(drawn('[1 0 0 1 0 0] myct 1 2 3 4 rectstroke', head), [[r(1, 2, 3, 4)]])
        self.assertEqual(drawn('[1 0 0 1 0 0] 1 2 3 4 rectstroke [1 2 3 4 5 6 7 8] 1 2 3 4 rectfill'),
                         [[r(1, 2, 3, 4)], [r(1, 2, 3, 4)]])
        # rectfill peint à part : le tracé en cours reste
        self.assertEqual(drawn('0 0 moveto 1 2 3 4 rectfill 9 9 lineto stroke'), [[r(1, 2, 3, 4)], [((0, 0), (9, 9))]])

    def test_arcs_turn_the_right_way(self):
        e, n, w, s = (70, 50), (50, 70), (30, 50), (50, 30)
        for arc, want in (('0 360 arc', (e, n, w, s, e, 'Z')), ('360 0 arcn', (e, s, w, n, e, 'Z')),
                          ('0 90 arc', (e, n)), ('90 0 arcn', (n, e)), ('0 -90 arc', (e, n, w, s)),
                          ('0 90 arcn', (e, s, w, n)), ('-90 90 arc', (s, e, n)), ('90 450 arc', (n, w, s, e, n, 'Z'))):
            with self.subTest(arc=arc):
                items, _ = read(f'newpath 50 50 20 {arc} stroke')
                self.assertEqual(flat(items), [[want]])
                for seg in items[0].path.contours[0].segments:         # un vrai arc : tous ses points au rayon
                    x, y = seg.point(0.5)
                    self.assertAlmostEqual(math.hypot(x / PT - 50, y / PT - 50), 20, places=6)
        # plus d'un tour : un tour au moins, et la bonne fin
        self.assertEqual(drawn('newpath 50 50 20 0 450 arc stroke')[0][0][-1], n)
        self.assertEqual(len(drawn('newpath 50 50 20 0 450 arc stroke')[0][0]), 6)
        # relié au point courant, même quand l'arc est nul
        self.assertEqual(drawn('0 0 moveto 50 50 20 0 90 arc fill'), [[((0, 0), e, n, (0, 0), 'Z')]])
        self.assertEqual(drawn('0 0 moveto 50 50 20 0 0 arc stroke'), [[((0, 0), e)]])

    def test_numbers_out_of_range_are_ignored(self):
        for body in ('nan inf moveto 1e999 5 lineto stroke', '0 0 1 -1e308 1e308 arc stroke', '0 0 1 inf 90 arc stroke'):
            with self.subTest(body=body):
                self.assertEqual(drawn(body + LAST), [[LAST_]])

    def test_star_and_closing_paint_operators(self):
        for op, want in (('f*', TRIZ), ('B*', TRIZ), ('b*', TRIZ), ('b', TRIZ), ('s', TRIZ), ('S', TRI_)):
            with self.subTest(op=op):
                self.assertEqual(drawn(f'{TRI}{op}{LAST}'), [[want], [LAST_]])
        line = '0 0 moveto 9 9 lineto '
        self.assertEqual([drawn(line + op)[0][0][-1] for op in ('b*', 's', 'S')], ['Z', 'Z', (9, 9)])


class Images(unittest.TestCase):
    """Des données d'image portent des accolades, des parenthèses et des lettres d'opérateurs."""

    A85 = 'f[[s(n%\n<@5)fS\n~>\n'
    DIC = '<< /ImageType 1 /DataSource currentfile /ASCII85Decode filter >> '
    PIC = '2 2 8 [2 0 0 2 0 0] {currentfile s readstring pop} '
    BIN = bytes(range(128, 256)) + b'{(f S\n5 m {{' + bytes(range(1, 32)) + b'\xff'
    NOTE = '1 image(s) matricielle(s) ignorée(s)'

    def check(self, body, head=HEAD, report=None):
        if isinstance(body, str):
            body = body.encode('latin-1')
        items, got = read(A.encode() + b'f\n' + body + LAST.encode(), head)
        self.assertEqual(flat(items), [[A_], [LAST_]])
        self.assertEqual(got, report or [self.NOTE])

    def test_base_85_after_the_image(self):
        self.check(self.DIC + 'image\n' + self.A85)
        self.check('{' + self.DIC + 'image} exec\n' + self.A85)
        self.check(self.DIC + 'image\n[[((%\n~\n>')                     # « ~> » coupé
        # Cairo et Inkscape : filtre défini avant, loin ; abrégé du prologue
        head = prolog('/cairo_image { image cairo_flush } def')
        self.check('/src currentfile /ASCII85Decode filter def\n%' + 'x' * 5000 + '\n'
                   '<< /ImageType 1 /DataSource src >>\ncairo_image\n ' + self.A85, head)

    def test_an_image_held_in_the_program_hides_nothing(self):
        # ASCII85Decode cité sans données dans le fichier : rien à sauter jusqu'au « ~> » d'une autre image
        body = PAGE + 'clp /d (x) /ASCII85Decode filter def ' + self.PIC + 'image\n'
        body += BOX + 'fill\n' + self.DIC + 'image\nabc~>'
        self.assertEqual(drawn(body), [[BOX_]])

    def test_announced_data(self):
        data = self.BIN.decode('latin-1')
        for body in (f'%%BeginData: 40 Hex Bytes\n{self.DIC}image\n{self.A85}%%EndData\n',
                     f'%%BeginData: 9 Binary Bytes\n{self.PIC}image\n{data}\n%%EndData\n',
                     f'%%BeginBinary: {len(self.BIN) + 11}\ndoNimage\n{data}\n%%EndBinary\n',       # Photoshop
                     f'%%BeginBinary: {len(self.BIN) + 10}\nbeginimage\n{data}%%EndBinary\n',
                     f'%%BeginData: 9 Bytes\n{self.PIC}}}image\n{data}\n%%EndData\n'.replace('} }', '}'),
                     f'{self.PIC}image\n%%BeginData: {len(self.BIN)} Binary Bytes\n{data}\n%%EndData\n',
                     f'{self.PIC}image\n%%BeginBinary: {len(self.BIN)}\n{data}'):      # marque de fin absente
            with self.subTest(body=body[:60]):
                self.check(body)
        # un bloc qui dessine avant son image, et un bloc sans image : le dessin est lu
        self.assertEqual(drawn(f'%%BeginData: 9 ASCII Lines\n{BOX}fill {self.PIC}image\n{data}\n%%EndData\n'), [[BOX_]])
        self.assertEqual(drawn(f'%%BeginData: 1 ASCII Lines\n{BOX}fill\n%%EndData\n'), [[BOX_]])
        # la marque de fin du premier bloc manque : celle du suivant n'est pas la sienne
        one = f'%%BeginBinary: {len(self.BIN)}\n{data}\n'
        self.assertEqual(drawn(f'{self.PIC}image\n{one}{BOX}fill\n{self.PIC}image\n{one}%%EndBinary\n'), [[BOX_]])

    def test_hexadecimal_and_inline_data(self):
        self.check(self.PIC + 'image\n' + '00fff0a1b2c3d4e5\n' * 3 + '>\n')
        self.check(self.PIC + 'image\n' + '00fff0a1b2c3d4e5\n' * 3)
        self.check('q 1 0 0 1 0 0 cm\nBI\n/W 2\n/H 2\n/F[/A85]\nID\n' + self.A85 + 'EI Q\n')

    def test_inline_data_with_or_without_their_end(self):
        head = b'BI\n/W 10 /H 10\nID '
        self.check(head + b'{((f \x00 EI 12 {{ \x01\nEI\nQ\n')           # « EI » par hasard dans les données
        lost = ['données d’image non reconnues : un tracé écrit après l’image a pu être perdu, à comparer avec l’original',
                self.NOTE]
        self.check(head + b'abc{\n', report=lost)

    def test_a_far_end_mark_does_not_hide_the_drawing(self):
        # la marque de fin du bloc est à la fin du fichier : le dessin qui la précède est lu, et c'est dit
        body = f'%%BeginData: 5 Hex Bytes\n{self.PIC}image\nff00\n{A}f\n' + '% x\n' * 30 + f'{B}f\n%%EndData\n' + LAST
        items, report = read(body)
        self.assertEqual(flat(items), [[A_], [B_], [LAST_]])
        self.assertEqual([r[:21] for r in report], ['données d’image non r', self.NOTE[:21]])

    def test_only_base_85_is_skipped_to_its_end(self):
        # des données binaires, des accolades, des mots : pas de la base 85, même s'il en vient ensuite
        next_ = f'\ngrestore\n{A}f\n{self.DIC}image\nabc~>\n'
        for data in (self.BIN, b'{{{((%f', b'$d 1 pop', b'$d (a\nb) pop', b'%' + self.BIN):
            with self.subTest(data=data[:9]):
                items, report = read(self.PIC.encode() + b'image\n' + data + next_.encode() + LAST.encode())
                self.assertEqual(flat(items), [[A_], [LAST_]])
                self.assertEqual([r[:21] for r in report], ['données d’image non r', '2 image(s) matriciell'])
        # du dessin écrit avec les seuls caractères de la base 85 : ses espaces le trahissent
        self.assertEqual(drawn(f'{self.PIC}image\n$d 1 pop\ngrestore\n{A}f\n(z~>) pop' + LAST), [[A_], [LAST_]])

    def test_unannounced_data_are_told(self):
        report = read(self.PIC.encode() + b'image\n' + self.BIN + b'\n' + LAST.encode())
        self.assertEqual(flat(report[0]), [[LAST_]])
        self.assertEqual([r[:21] for r in report[1]], ['données d’image non r', self.NOTE[:21]])
        # rien de lisible après : c'est dit aussi
        items, report = read(self.PIC.encode() + b'image\n' + self.BIN * 3, HEAD)
        self.assertEqual((items, len(report)), ([], 2))


class Report(unittest.TestCase):

    def test_live_text_is_told(self):
        cases = {'/Helvetica findfont 12 scalefont setfont 10 10 moveto (Essai) show ( ) show': 1,
                 '10 10 mo (Essai)sh (Un)[3 4 ]xsh': 2,
                 '10 10 moveto (Essai) false charpath stroke': 1,
                 '10 10 moveto (Essai) 10 0 rmoveto show': 1,
                 '10 10 moveto /A glyphshow': 1,
                 '0 To 1 0 0 1 10 10 0 Tp (Es) Tx (sai) Tx TO': 1}       # objet texte d'Illustrator ≤ 8
        for body, n in cases.items():
            with self.subTest(body=body):
                items, report = read(body + LAST)
                self.assertEqual(flat(items), [[LAST_]])
                self.assertEqual(len(report), 1)
                self.assertTrue(report[0].startswith(f'{n} texte'), report[0])
        ai = prolog('/Tx {dup stringwidth pop pop show} def /TO {grestore} def')    # son prologue défini comme il l'est
        self.assertEqual(read('0 To (Es) Tx (sai) Tx TO (Seul) Tx', ai)[1][0][:7], '2 texte')
        cairo = prolog('/TJ {{show} forall} def /Tj {show currentpoint} def')
        items, report = read('[(Es)-3(sai)]TJ (x)Tj' + LAST, cairo)
        self.assertEqual((flat(items), report[0][:7]), ([[LAST_]], '2 texte'))
        self.assertEqual(read(LAST + '(titre) sh_ /Titre (x) def 1 sh')[1], [])       # rien d'ignoré : rien de dit

    def test_a_drawing_made_by_a_procedure_is_told(self):
        items, report = read('/marque {gsave newpath translate 0 0 moveto 3 3 lineto stroke grestore} bind def '
                             '5 5 marque 8 8 marque' + LAST)
        self.assertEqual(flat(items), [[LAST_]])
        self.assertEqual(len(report), 1)
        self.assertTrue(report[0].startswith('2 tracé(s)'), report)
        # le message d'erreur d'un prologue, sous condition : rien à dire
        head = prolog('/err {_e length 0 ne {gsave 0 0 moveto 3 3 lineto stroke grestore} if} def')
        self.assertEqual(read(LAST + 'err', head)[1], [])

    def test_paint_under_a_condition_is_not_a_paint(self):
        head = prolog('/sc1 {/flag false def flag {gsave stroke grestore} if setgray} def',
                      '/DoClip {dbg {gsave stroke grestore} if clip newpath} def',
                      '/Either {dbg {gsave stroke grestore} {} ifelse clip newpath} def',
                      '/PF {usefill {fill} if} def', '/Twice {stroke} def /Twice {clip newpath} def')
        for tail in ('0.5 sc1 clip newpath', 'DoClip', 'Either', 'Twice', 'PF newpath'):
            with self.subTest(tail=tail):
                items, report = read(f'{BOX}{tail} {A}f', head)
                self.assertEqual(flat(items), [[A_]])
                self.assertEqual([r[:10] for r in report], ['1 tracé(s)'])          # le cadre était peut-être à peindre
        self.assertEqual(read(f'{BOX}PF stroke' + LAST, head)[1], [])                # peint ensuite : rien à dire
        self.assertEqual(drawn(f'{BOX}PF stroke' + LAST, head), [[BOX_], [LAST_]])
        self.assertEqual(read('10 10 moveto PF newpath' + LAST, head)[1], [])        # rien n'était tracé

    def test_a_procedure_that_clips_and_empties(self):
        for w in ('/W {strokepath clip newpath} def', '/W {clip} def /W {clip newpath} def',
                  'true {/W {clip newpath} def} {/W {clip} def} ifelse', '/W {clip q0 {newpath} if} def',
                  '/W {q0 {clip newpath} {eoclip newpath} ifelse} def', '/W {{clip} exec newpath} def'):
            for name in ('W', 'Ws'):
                with self.subTest(w=w, name=name):
                    items, report = read(f'{BOX}{name} {A}f', prolog(w.replace('/W ', f'/{name} ')))
                    self.assertEqual((flat(items), report), ([[A_]], []))
                    # peint juste après : le tracé jeté manque peut-être, c'est dit
                    self.assertEqual(len(read(f'{BOX}{name} f', prolog(w.replace('/W ', f'/{name} ')))[1]), 1)

        # peint dans les deux branches, puis détoure : peint à coup sûr
        head = prolog('/FC {q0 {fill} {eofill} ifelse clip newpath} def')
        self.assertEqual(drawn(f'{BOX}FC {A}f', head), [[BOX_], [A_]])

    def test_a_path_made_by_a_procedure_is_told(self):
        head = prolog('/circ {0 360 arc} def', '/bx {4 2 roll moveto dup 0 exch rlineto closepath} def',
                      '/mv {exch pop dup moveto} def')
        for body, n in (('50 50 20 circ stroke', 1), ('50 50 20 circ gsave fill grestore stroke', 1),
                        ('1 2 3 4 bx stroke 1 2 3 4 bx fill', 2), ('50 50 20 circ newpath', 0),
                        ('50 50 20 circ clip newpath', 0), ('5 5 mv 9 9 lineto stroke', 1), ('5 5 mv', 0),
                        ('gsave 50 50 20 circ grestore', 0),
                        ('1 1 3 {0 moveto 9 9 lineto stroke} for', 1), ('3 {9 9 lineto} repeat stroke', 1)):
            with self.subTest(body=body):
                items, report = read(body + LAST, head)
                self.assertIn([LAST_], flat(items))
                self.assertEqual([r.split()[0] for r in report], [str(n)] * bool(n))

    def test_a_message_reached_in_a_ring_is_not_a_drawing(self):
        head = prolog('/err {_e length 0 ne {note} if} def', '/note {0 0 moveto 3 3 lineto paint} def',
                      '/paint {{stroke} stopped {err} if} def')
        self.assertEqual(read(LAST + 'err', head)[1], [])
        self.assertEqual(read(LAST + 'note', head)[1][0][:2], '1 ')

    def test_braces_in_nested_strings(self):
        self.assertEqual(drawn('10 10 moveto (a { (b (c)) d) show' + LAST), [[LAST_]])
        self.assertEqual(drawn(f'{BOX}cut {A}f', prolog('/e (a (b) { ) def /cut {clip newpath} def')), [[A_]])

    def test_document_carries_the_report(self):
        for ext in ('.eps', '.ai'):
            with self.subTest(ext=ext):
                f = pathlib.Path(tempfile.mkdtemp()) / ('essai' + ext)
                f.write_bytes(HEAD + f'gsave {PAGE}clp {A}f (Essai)sh << /ShadingType 2 >> shfill grestore\n'.encode())
                doc = registry.open_document(f)
                self.assertEqual(flat(doc.layers[0].items), [[A_]])
                self.assertEqual([r.split(' ', 1)[1][:7] for r in doc.report], ['texte(s', 'dégradé'])


class Bounds(unittest.TestCase):
    """Un fichier piégé, venu d'un inconnu, ne doit pas geler l'application. Chaque cas prend bien moins d'une seconde ;
    sans sa borne, il en prendrait plusieurs dizaines, ou toute la mémoire."""

    LIMIT = 8.0                                          # secondes de calcul, marge large pour un poste chargé

    def timed(self, body, head=HEAD, want=None, partial=False):
        t = time.process_time()
        items, report = read(body + LAST.encode(), head)
        self.assertLess(time.process_time() - t, self.LIMIT)
        if want is not None:
            self.assertEqual(len(items), want)
            self.assertEqual(flat(items[-1:]), [[LAST_]])
        self.assertEqual(any('trop complexe' in r for r in report), partial)
        return report

    def test_a_repeated_character(self):
        for s in (b'<', b'(', b'%', b' ', b'7', b'~', b'~ ', b'<~', b'\\(', b'( \\( ', b'(()', b'{}', b'}', b'/', b'\\'):
            with self.subTest(s=s):
                self.timed(s * (300_000 // len(s)) + b'\n', want=1)
                image = b'10 10 8 [1 0 0 1 0 0] {x} image\n$\n' + s * (300_000 // len(s)) + b'\n'
                self.timed(image, want=1)
        self.timed(b'{' * 300_000)
        self.timed(b'', prolog('/a ' + '<' * 300_000 + '\n'), want=1)
        self.timed(b'a ', prolog('/a {' + '7' * 300_000 + 'x} def'), want=1)

    def test_abbreviations_that_double(self):
        head = prolog('/a0 {closepath} def', *(f'/a{i} {{a{i - 1} a{i - 1}}} def' for i in range(1, 61)))
        self.timed(LAST.encode() + b'a60 ', head, want=2, partial=True)
        self.timed(LAST.encode() + b'a3 ', head, want=2)             # la borne n'a pas servi : rien à dire

    def test_deep_procedures_called_many_times(self):
        chain = prolog(*(f'/a{i} {{a{i + 1} pop dup {{stroke}} if moveto}} def' for i in range(1500)))
        self.timed(b'a0\n' * 60_000, chain, want=1, partial=True)
        chain = prolog(*(f'/a{i} {{a{i + 1} pop dup}} def' for i in range(5_000)))
        self.timed(b' '.join(b'a%d' % i for i in range(5_000)) + b' ', chain, want=1, partial=True)
        self.timed(b'a1400 ' * 10, prolog('/a{' * 20_000 + '}' * 20_000), want=1)

    def test_images_that_search_far(self):
        one = b'10 10 8 [1 0 0 1 0 0] {<ff>} image\n$d-1 pop\n' + LAST.encode() + b' ' * 200
        self.timed(one * 15_000, want=15_001)
        one = b'%%BeginData: 5 Hex Bytes\n[1 0 0 1 0 0] {x} image\nff00\n' + LAST.encode() + b' ' * 2000
        self.timed(one * 1_500 + b'%%EndData\n', want=1_501)
        self.timed(b'%%BeginData: 999999 ASCII Lines\n' * 20_000, want=1)
        sizes = b''.join(b'%%%%BeginData: %d Hex Bytes\n' % (300_000 - 60 * i) for i in range(3_000))
        self.timed(sizes + b' ' * 1_000_000 + b'%%EndData\n', want=1)

    def test_a_long_path_kept_by_every_gsave(self):
        path = b'0 0 moveto ' + b'1 1 lineto 2 2 lineto ' * 10_000
        self.timed(path + b'gsave grestore ' * 60_000 + b'newpath ', want=1)          # gsave seul ne recopie rien
        self.timed(b'0 0 moveto 9 9 lineto stroke ' + path + b'gsave 3 3 lineto grestore ' * 60_000, partial=True)
        # la borne arrête la lecture : le dessin déjà lu est gardé
        items, _ = read(LAST.encode() + path + b'gsave 3 3 lineto grestore ' * 60_000)
        self.assertEqual(flat(items), [[LAST_]])


if __name__ == '__main__':
    unittest.main()
