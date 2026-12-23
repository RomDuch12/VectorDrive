"""Montrer un fichier produit (programme machine, parcours…) dans
l'explorateur du système : dossier ouvert, fichier sélectionné quand le
système le permet."""
from __future__ import annotations

import pathlib
import subprocess
import sys

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QMessageBox, QWidget

from ..i18n import tr


def reveal(path) -> bool:
    """Ouvre le dossier de `path` (un fichier ou un dossier) ; sous Windows
    et macOS le fichier y est sélectionné. Rend False si rien n'existe."""
    from ..core import netguard                          # un partage (15/12) : 0,8 s au plus par question ; sans
    p = pathlib.Path(path)                               # réponse (« je ne sais pas »), l'explorateur — un autre
    if sys.platform == 'win32' and netguard.exists(p, default=netguard.UNKNOWN) is netguard.UNKNOWN:   # programme,
        subprocess.Popen(f'explorer /select,"{p}"')      # qui attend lui-même le serveur — montre le chemin demandé
        return True
    if not netguard.exists(p):
        p = p.parent
        if not netguard.exists(p):
            return False
    is_file = netguard.isfile(p)
    if is_file and sys.platform == 'win32':
        subprocess.Popen(f'explorer /select,"{p}"')
        return True
    if is_file and sys.platform == 'darwin':
        subprocess.Popen(['open', '-R', str(p)])
        return True
    folder = p if netguard.isdir(p) else p.parent
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


#: F10 › BAT : ce qui s'ouvre une fois un PDF écrit (demande du 15/12), et ses trois valeurs
AFTER_PDF = 'bat/after_pdf'
AFTER_MODES = ('ouvrir', 'dossier', 'rien')


def launch(path) -> bool:
    """`path` ouvert par le programme que le système lui associe ; faux si aucun ne l'a pris. Le seul endroit où un PDF
    produit est ouvert : les essais la remplacent (hors écran, rien n'est lancé)."""
    if QGuiApplication.platformName() == 'offscreen':
        return True
    return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))))


def launch_apart(path) -> bool:
    """`launch` sans attendre le fichier : un partage ne répond pas, un autre programme l'attendra à notre place."""
    if QGuiApplication.platformName() == 'offscreen':
        return True
    if sys.platform == 'win32':
        subprocess.Popen(f'explorer "{path}"')
    else:
        subprocess.Popen(['open' if sys.platform == 'darwin' else 'xdg-open', str(path)])
    return True


def keep_folder_choice(settings) -> None:
    """La case « Ouvrir le dossier du PDF » cochée avant le 15/12 devient le choix « dossier » de F10 (une seule fois :
    l'ancien réglage est retiré) ; un choix déjà fait dans F10 reste."""
    old = settings.value('bat/open_folder')
    if old is None:
        return
    if old in (True, 'true') and settings.value(AFTER_PDF) is None:
        settings.setValue(AFTER_PDF, 'dossier')
    settings.remove('bat/open_folder')


def after_pdf(path, settings=None, mode: str = '') -> str:
    """Un PDF vient d'être écrit (BAT, devis, plugin) : l'ouvrir, montrer son dossier ou ne rien faire, selon `mode`
    ou, sans lui, selon F10 › BAT (`settings`) ; d'office : l'ouvrir. Rend ce qui a été fait ('ouvrir', 'dossier'), ''
    (rien à faire) ou 'echec' : fichier absent, aucun programme… — jamais d'exception : le PDF, lui, est écrit."""
    if mode not in AFTER_MODES and settings is not None:
        from .options import value
        mode = value(settings, AFTER_PDF)
    if mode == 'rien' or not path:
        return ''
    from ..core import netguard
    try:
        there = netguard.isfile(path, default=netguard.UNKNOWN)
        if there is not netguard.UNKNOWN and not there:
            return 'echec'
        if mode == 'dossier':
            return 'dossier' if reveal(path) else 'echec'
        return 'ouvrir' if (launch_apart if there is netguard.UNKNOWN else launch)(path) else 'echec'
    except Exception:                                    # noqa: BLE001 — ouvrir n'est qu'un confort
        return 'echec'


def done_message(parent: QWidget | None, title: str, text: str, path) -> QMessageBox | None:
    """Message de fin (non bloquant) avec un bouton « Ouvrir le dossier »
    qui montre `path`. Rend la boîte (déjà affichée) ; None : la fenêtre d'écriture ouverte le montre elle-même
    (`ui.write_window`)."""
    from .progress import HOSTS
    if HOSTS:
        HOSTS[-1].report(title, text, path)
        return None
    box = QMessageBox(QMessageBox.Icon.Information, title, text, QMessageBox.StandardButton.Ok, parent)
    b = box.addButton(tr('Ouvrir le dossier'), QMessageBox.ButtonRole.ActionRole)
    b.setToolTip(str(path))
    b.clicked.connect(lambda: reveal(path))          # puis la boîte se ferme, comme pour tout bouton
    box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    box.setObjectName('done_message')
    box.open()
    return box
