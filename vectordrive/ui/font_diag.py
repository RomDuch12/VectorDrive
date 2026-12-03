"""Les fichiers de polices que VectorDrive ne lit pas (demande du 01/12 : « Fonts il m'en manque ») : ceux des dossiers
de polices du système, du dossier des polices ajoutées et ceux que déclare Windows (`core.fonts.unread`) — .fon bitmap
(polices d'écran), formats non lus, fichiers abîmés, métriques PostScript sans leur police, polices déclarées dont le
fichier manque —, rangés par raison, pour qu'un manque se voie. Ouverte depuis la liste des polices."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QVBoxLayout

from ..i18n import tr

#: ordre des raisons dans la fenêtre
ORDER = ('absent', 'abime', 'metriques', 'inconnu', 'bitmap')


def reason_label(code: str) -> str:
    """Le titre d'une raison de `core.fonts.UNREAD`."""
    return {'bitmap': tr('Polices bitmap .fon (polices d’écran, sans tracé à graver)'),
            'inconnu': tr('Format non lu par VectorDrive'),
            'abime': tr('Fichiers abîmés ou illisibles'),
            'metriques': tr('Métriques PostScript (.pfm, .afm) sans leur police (.pfb, .pfa)'),
            'absent': tr('Déclarées à Windows, fichier introuvable')}.get(code, code)


def report(entries) -> str:
    """Le texte de la fenêtre : par raison, son titre et son nombre, puis les fichiers (et la précision)."""
    groups: dict = {}
    for path, code, detail in entries:
        groups.setdefault(code, []).append((str(path), str(detail or '')))
    lines = []
    for code in sorted(groups, key=lambda c: (ORDER.index(c) if c in ORDER else len(ORDER), c)):
        items = sorted(groups[code], key=lambda e: e[0].lower())
        lines.append(tr('{0} : {1}').format(reason_label(code), len(items)))
        for path, detail in items:
            lines.append(f'    {path}' + (f'  ({detail})' if detail else ''))
        lines.append('')
    return '\n'.join(lines).rstrip()


def summary(entries) -> str:
    """Une ligne : combien de fichiers ne sont pas lus (rien : texte vide)."""
    n = len(entries)
    return tr('{0} fichier(s) de polices non lus…').format(n) if n else ''


class UnreadFontsDialog(QDialog):
    """La liste des fichiers de polices non lus, en texte (sélectionnable, copiable)."""

    def __init__(self, entries, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('Fichiers de polices non lus'))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        lay = QVBoxLayout(self)
        head = QLabel(tr('Ces fichiers des dossiers de polices ne sont pas lus par VectorDrive (TrueType, OpenType, '
                         'PostScript Type 1, .fon à traits et SVG le sont) :'), self)
        head.setWordWrap(True)
        lay.addWidget(head)
        self.text = QPlainTextEdit(self)
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.text.setPlainText(report(entries) or tr('Aucun : tous les fichiers de polices sont lus.'))
        lay.addWidget(self.text, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        copy = bb.addButton(tr('Copier'), QDialogButtonBox.ButtonRole.ActionRole)
        copy.clicked.connect(lambda _=False: QApplication.clipboard().setText(self.text.toPlainText()))
        bb.rejected.connect(self.close)
        lay.addWidget(bb)
        self.resize(760, 480)


def show_unread(parent=None, entries=None, show: bool = True) -> UnreadFontsDialog:
    """La fenêtre des fichiers non lus (`entries`, sinon ceux du dernier inventaire), sans bloquer ; `show` faux :
    construite seulement (essais)."""
    if entries is None:
        from ..core import fonts
        entries = fonts.unread()
    dlg = UnreadFontsDialog(entries, parent)
    if show:
        dlg.show()
        dlg.raise_()
    return dlg
