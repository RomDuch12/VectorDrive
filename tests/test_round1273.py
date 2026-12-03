"""Round rfen2 (suite du round 1272, relecture de `ElidedButton`, le bouton « Rapides » élidé du pied de la fenêtre
Programme) : la largeur souhaitée identique quel que soit le texte montré (le libellé mesuré comme Qt le mesure, aussi
quand l'avance d'un texte diffère d'un pixel de sa largeur, avances fractionnaires à 125 ou 150 %) ; la place du
libellé : la largeur moins la marge du style ; police changée : élidé de nouveau ; nom accessible : le libellé
entier."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('VECTORDRIVE_SETTINGS', os.path.join(tempfile.mkdtemp(), 'rfen2.ini'))
os.environ.setdefault('VECTORDRIVE_SESSION', tempfile.mkdtemp())
os.environ['VECTORDRIVE_NO_TYPEEDIT'] = '1'
os.environ.setdefault('VECTORDRIVE_KEYS_MEMORY', '1')

import tests  # noqa: E402,F401  (dossiers du poste redirigés)

from PySide6.QtCore import QSize, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionToolButton, QToolButton  # noqa: E402

FULL = 'Rapides'
BEFORE_HINT = 'avant : la largeur souhaitée bougeait selon le texte montré (avances ≠ largeurs mesurées par Qt)'


def pump(n=2):
    for _ in range(n):
        QApplication.processEvents()


class Skewed:
    """Les mesures d'une police à avances fractionnaires : l'avance d'un texte de longueur impaire dépasse d'un pixel
    la largeur que Qt mesure (`size`) ; le reste comme la vraie police."""

    def __init__(self, fm):
        self.fm = fm

    def horizontalAdvance(self, text, *a):              # noqa: N802 (API Qt)
        return self.fm.horizontalAdvance(text, *a) + len(text) % 2

    def __getattr__(self, name):
        return getattr(self.fm, name)


class Button(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def button(self):
        from vectordrive.ui import program_window as PW
        b = PW.ElidedButton(FULL)
        b.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        b.show()                                        # (montré : les redimensionnements arrivent)
        self.addCleanup(b.deleteLater)
        self.addCleanup(b.hide)
        return b

    def sweep(self, b, widths):
        """Les largeurs souhaitées et les textes montrés, le bouton passé par chaque largeur de `widths`."""
        hints, texts = [], []
        for w in widths:
            b.resize(w, b.height())
            pump()
            hints.append(b.sizeHint().width())
            texts.append(b.text())
        return hints, texts

    def test_hint_same_whatever_the_text(self):
        """Du plus serré au plus large, puis de retour : la largeur souhaitée ne change pas (au moins trois textes
        montrés : « R… », élidé plus long, entier)."""
        b = self.button()
        hint = b.sizeHint().width()
        widths = list(range(4, hint + 24, 3)) + list(range(hint + 24, 4, -5))
        hints, texts = self.sweep(b, widths)
        self.assertGreaterEqual(len(set(texts)), 3, texts)
        self.assertIn('R…', texts)
        self.assertIn(FULL, texts)
        self.assertEqual(set(hints), {hint}, BEFORE_HINT)

    def test_hint_same_with_fractional_advances(self):
        """Une police dont l'avance diffère d'un pixel de la largeur que Qt mesure : la largeur souhaitée ne bouge
        toujours pas d'un pixel selon le texte montré, sur toutes les largeurs."""
        from vectordrive.ui import program_window as PW
        with mock.patch.object(PW.ElidedButton, 'fontMetrics', lambda self: Skewed(QToolButton.fontMetrics(self))):
            b = self.button()
            hint = b.sizeHint().width()
            hints, texts = self.sweep(b, list(range(4, hint + 24, 2)))
        self.assertGreaterEqual(len(set(texts)), 3, texts)
        self.assertEqual(set(hints), {hint}, BEFORE_HINT)

    def test_room_is_width_less_style_margin(self):
        """Le libellé entier dès que la largeur vaut la marge du style plus sa largeur ; un pixel de moins : élidé."""
        b = self.button()
        opt = QStyleOptionToolButton()
        b.initStyleOption(opt)
        chrome = b.style().sizeFromContents(QStyle.ContentsType.CT_ToolButton, opt, QSize(0, 0), b).width()
        self.assertEqual(b.chrome(), chrome if chrome > 0 else 8)
        need = b.chrome() + b.fontMetrics().size(Qt.TextFlag.TextShowMnemonic, FULL).width()
        b.resize(need, b.height())
        pump()
        self.assertEqual(b.text(), FULL)
        b.resize(need - 1, b.height())
        pump()
        self.assertTrue(b.text().endswith('…'), b.text())

    def test_font_change_elides_again(self):
        """La largeur juste pour le libellé entier, la police agrandie : élidé de nouveau ; rendue : entier."""
        b = self.button()
        b.resize(b.sizeHint().width(), b.height())
        pump()
        self.assertEqual(b.text(), FULL)
        small = b.font()
        big = b.font()
        big.setPointSizeF(max(small.pointSizeF(), 6.0) * 2)
        b.setFont(big)
        pump()
        self.assertTrue(b.text().endswith('…'), f'avant : la police changée, le libellé restait entier ({b.text()})')
        b.setFont(small)
        pump()
        self.assertEqual(b.text(), FULL)

    def test_accessible_name_is_the_full_label(self):
        """Élidé, le bouton garde « Rapides » comme nom accessible."""
        b = self.button()
        b.resize(4, b.height())
        pump()
        self.assertEqual(b.text(), 'R…')
        self.assertEqual(b.accessibleName(), FULL, 'avant : pas de nom accessible')


if __name__ == '__main__':
    unittest.main()
