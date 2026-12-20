"""Round « rassist2 » (suite du round 1409) : une fenêtre montrée quand l'assistant commence un outil et détruite
pendant (une bulle d'aide qui disparaît, un avis de la FAO remplacé). Avant, à chaque minuteur d'un calcul : « Internal
C++ object already deleted » dans le journal et la barre d'état, et les protections de `agent.windows.NoWindow` ne
jouaient plus."""
import sys
import time
import unittest
from unittest import mock

from tests import test_round1409 as R

from PySide6.QtCore import QEventLoop, QPoint, QRect, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QLineEdit, QMessageBox, QPushButton, QToolTip, QVBoxLayout
from shiboken6 import isValid


class DestroyedDuringATool(R.Base):
    def setUp(self):
        super().setUp()
        self.errors = []                                                    # ce que le journal écrirait
        hook = mock.patch.object(sys, 'excepthook', lambda _t, v, _tb: self.errors.append(str(v)[-120:]))
        hook.start()
        self.addCleanup(hook.stop)
        self.addCleanup(QToolTip.hideText)

    def tip(self):
        """La bulle d'aide d'un bouton, à l'écran."""
        R.spin(0.1)                                                         # (activer une fenêtre la ferait partir)
        QToolTip.showText(QPoint(40, 40), 'Aide du bouton', None, QRect(), 60000)
        return next(x for x in R.app.topLevelWidgets() if x.metaObject().className() == 'QTipLabel' and x.isVisible())

    def compute(self, gone, acts=(), seconds=0.9, first=None):
        """Une commande de l'assistant qui calcule, l'application dans sa boucle d'événements comme en vrai ; `gone` :
        la fenêtre qui doit être détruite pendant."""
        from vectordrive.ui import progress
        got = {}

        def cmd():
            if first is not None:
                first()
            self.hand = R.Hand(acts)
            progress.run(self.w, 'Essai', lambda: time.sleep(seconds))
            got['gone'] = not isValid(gone)
        self.command('essai_calcul', cmd)
        _out, err = self.threaded('run_command', {'key': 'essai_calcul'})
        self.assertEqual((err, got), ('', {'gone': True}))

    def in_the_loop(self, fn):
        """`fn()` dans la boucle de l'application (niveau 1), pas au niveau 0 des essais."""
        loop, box = QEventLoop(), {}

        def go():
            try:
                fn()
            except BaseException as ex:                                     # noqa: BLE001 — rendue à l'essai
                box['error'] = ex
            loop.quit()
        QTimer.singleShot(0, go)
        loop.exec()
        if 'error' in box:
            raise box['error']

    def test_a_tooltip_goes_during_a_calculation(self):
        """Le cas d'un utilisateur : la bulle d'un bouton disparaît d'elle-même pendant un calcul de l'assistant ;
        aucune erreur, et un minuteur de l'application attend toujours la fin du calcul."""
        from vectordrive.ui import progress
        rings = []
        t = QTimer(self.w)
        t.timeout.connect(lambda: rings.append(progress.busy()))

        def scene():
            tip = self.tip()
            t.start(60)
            self.compute(tip, [QToolTip.hideText])                          # partie 0,3 s après
        self.in_the_loop(scene)
        self.assertEqual(self.errors, [])
        self.assertNotIn(True, rings, 'il a sonné au milieu du calcul')
        rings.clear()
        R.spin(0.2)
        t.stop()
        self.assertIn(False, rings, 'il a repris')

    def test_a_notice_replaced_by_the_tool(self):
        """Un avis non modal resté ouvert, fermé et détruit par l'outil (l'essai 1345, sans boucle d'application)."""
        b = QMessageBox(QMessageBox.Icon.Warning, 'Chutes à risque', 'À vérifier.', QMessageBox.StandardButton.Ok,
                        self.w)
        b.setModal(False)
        b.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        b.show()
        R.spin(0.05)
        self.compute(b, first=b.close, seconds=0.3)
        self.assertEqual(self.errors, [])

    def test_typed_under_the_bar(self):
        """L'utilisateur tape dans son devis, une bulle disparaît : la barre du calcul ne bloque pas sa fenêtre, rien
        n'est perdu."""
        from vectordrive.ui import progress
        form, seen = {}, {}
        none, left = Qt.KeyboardModifier.NoModifier, Qt.MouseButton.LeftButton

        def quote():
            d = form['d'] = QDialog(self.w)
            lay = QVBoxLayout(d)
            form['a'], form['b'], ok = QLineEdit(d), QLineEdit(d), QPushButton('OK', d)
            for x in (form['a'], form['b'], ok):
                lay.addWidget(x)
            QTimer.singleShot(0, lambda: (d.activateWindow(), form['a'].setFocus()))
            return d.exec()

        def inside():
            h, tip = form['d'].windowHandle(), self.tip()

            def key(k):
                return lambda: QTest.keyClick((R.app.activeWindow() or form['d']).windowHandle(), k)
            # (la bulle est détruite 0,3 s après `hideText`, la barre paraît à 0,35 s : celle-ci est retardée)
            with mock.patch.object(progress, 'SHOW_MS', 600):
                self.compute(tip, [QToolTip.hideText, key('1'), key('2')] + [lambda: None] * 15 + [
                    lambda: seen.update(bar=len(progress._DIALOGS)), key('0'),
                    lambda: QTest.mouseClick(h, left, none, form['b'].geometry().center()), key('7')], 1.6)
            self.assertEqual(self.hand.acts, [])
            R.spin()
            seen.update(a=form['a'].text(), b=form['b'].text())
        self.during(quote, inside)
        self.assertEqual(seen, {'bar': 1, 'a': '120', 'b': '7'})
        self.assertEqual(self.errors, [])


if __name__ == '__main__':
    unittest.main()
