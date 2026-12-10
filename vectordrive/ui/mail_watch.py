"""Suivi discret du dossier des téléchargements (09/12 : « Mails boite propre à chaque technicien (roundcube) avec
utilisation de outlook ou thunderbird ») : dans le webmail Roundcube, « Télécharger (.eml) » enregistre le message dans
les Téléchargements ; quand un nouveau .eml y arrive, la barre d'état propose « BAT depuis ce mail ? » avec un bouton
« Relire… » — rien n'est lu, créé ni ouvert d'office, et un clic sur × fait disparaître la proposition.

Facultatif et éteint d'office (F10 › BAT : « Proposer un BAT pour chaque .eml téléchargé », dossier réglable ; vide :
le dossier Téléchargements de Windows). Seuls les .eml arrivés après la mise en route sont proposés ; un fichier dont
la taille change encore (téléchargement en cours) attend le passage suivant. Aucune connexion, aucun compte : le
navigateur du technicien fait le téléchargement.
"""
from __future__ import annotations

import os
import pathlib
import time

from PySide6.QtCore import QFileSystemWatcher, QObject, QStandardPaths, QTimer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QToolButton, QWidget

from ..i18n import tr

OPT_ON, OPT_DIR = 'bat/mail_suivi', 'bat/mail_dossier'
SETTLE_MS = 1500                                     # attente après un changement du dossier (fichier qui s'écrit)
MAX_WAIT = 600                                       # s : un .eml resté vide ou changeant est mis de côté


def downloads_dir() -> str:
    """Le dossier Téléchargements de Windows (là où il est, même déplacé), sinon `~/Downloads`."""
    d = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
    return d or str(pathlib.Path.home() / 'Downloads')


def emls(folder) -> dict:
    """{nom : taille} de tous les .eml du dossier (sans sous-dossiers) ; dossier hors d'atteinte : {}. Seul le suffixe
    est regardé avant de lire la taille (que Windows donne avec la liste du dossier) : aucune borne d'entrées qui
    ferait manquer un .eml neuf ou reproposer un ancien."""
    out = {}
    try:
        with os.scandir(folder) as it:
            for e in it:
                if e.name.lower().endswith('.eml') and e.is_file(follow_symlinks=False):
                    out[e.name] = e.stat(follow_symlinks=False).st_size
    except OSError:
        pass
    return out


class MailWatch(QObject):
    """Le suivi d'un dossier : `check()` propose chaque .eml arrivé depuis la mise en route, une fois sa taille
    stable ; `bar` : la proposition montrée dans la barre d'état (None sinon)."""

    def __init__(self, win, folder: str):
        super().__init__(win)
        self.win, self.folder = win, str(folder)
        self.known = set(emls(self.folder))              # déjà là : jamais proposés
        self.sizes, self.since, self.dropped, self.bar, self.path = {}, {}, {}, None, ''
        self.clock = time.monotonic                      # remplaçable dans les essais
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(SETTLE_MS)
        self.timer.timeout.connect(lambda: self.check())
        self.watcher = QFileSystemWatcher([self.folder], self)
        self.watcher.directoryChanged.connect(lambda _p='': self.timer.start())

    def check(self) -> list:
        """Les .eml proposés à ce passage (le dernier est montré) ; ceux qui s'écrivent encore : au suivant. Un .eml
        resté vide ou changeant pendant `MAX_WAIT` secondes est mis de côté (plus de passages minutés) et réexaminé dès
        que sa taille change : un long téléchargement (Firefox remplit un « .part » puis le renomme) n'est pas perdu.
        Un nom disparu du dossier est oublié : téléchargé à nouveau, il est reproposé."""
        new, waiting = [], False
        now = emls(self.folder)
        self.known &= set(now)
        for gone in [n for n in self.sizes if n not in now]:    # disparus (renommés, effacés) : oubliés
            self.sizes.pop(gone, None)
            self.since.pop(gone, None)
        for gone in [n for n in self.dropped if n not in now]:
            self.dropped.pop(gone, None)
        t = self.clock()
        for name, size in sorted(now.items()):
            if name in self.known:
                continue
            if name in self.dropped:
                if self.dropped[name] == size:
                    continue                             # mis de côté, inchangé
                del self.dropped[name]                   # sa taille a changé : regardé à nouveau
                self.since[name] = t
            if size <= 0 or self.sizes.get(name) != size:
                start = self.since.setdefault(name, t)
                if t - start >= MAX_WAIT:
                    self.dropped[name] = size            # mis de côté jusqu'au prochain changement de taille
                    self.sizes.pop(name, None)
                    self.since.pop(name, None)
                    continue
                self.sizes[name] = size
                waiting = True
                continue
            self.known.add(name)
            self.sizes.pop(name, None)
            self.since.pop(name, None)
            new.append(str(pathlib.Path(self.folder) / name))
        if new:
            self.propose(new[-1], len(new) - 1)
        if waiting:
            self.timer.start()
        return new


    def propose(self, path: str, more: int = 0) -> None:
        """« BAT depuis ce mail ? » dans la barre d'état, avec « Relire… » et × ; rien d'autre."""
        self.dismiss()
        self.path = path
        bar = QWidget()
        bar.setObjectName('mailWatchBar')
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        text = tr('BAT depuis ce mail ? {0}').format(pathlib.Path(path).name)
        if more:
            text += ' ' + tr('(+{0} autre(s) dans le dossier)').format(more)
        label = QLabel(text)
        label.setToolTip(path)
        row.addWidget(label)
        go = QToolButton()
        go.setText(tr('Relire…'))
        go.setToolTip(tr('La fenêtre « BAT depuis un mail » pour ce message (rien n’est créé sans votre accord)'))
        go.clicked.connect(lambda _=False: self.open())
        row.addWidget(go)
        close = QToolButton()
        close.setText('×')
        close.setToolTip(tr('Ignorer ce message'))
        close.clicked.connect(lambda _=False: self.dismiss())
        row.addWidget(close)
        self.bar, self.go_button, self.close_button = bar, go, close
        self.win.statusBar().addPermanentWidget(bar)    # pas masquée par showMessage

    def open(self) -> None:
        path = self.path
        self.dismiss()
        if path and pathlib.Path(path).is_file():
            self.win.bat_from_mail(path)

    def dismiss(self) -> None:
        if self.bar is not None:
            self.win.statusBar().removeWidget(self.bar)
            self.bar.deleteLater()
            self.bar = None

    def stop(self) -> None:
        self.timer.stop()
        self.watcher.removePaths(self.watcher.directories())
        self.dismiss()
        self.deleteLater()


def sync(win) -> MailWatch | None:
    """Le suivi mis en route, déplacé ou arrêté d'après F10 (`OPT_ON`, `OPT_DIR`) ; rend celui qui tourne."""
    from .options import value
    on = bool(value(win.settings, OPT_ON))
    folder = str(value(win.settings, OPT_DIR) or '').strip() or downloads_dir()
    cur = getattr(win, '_mail_watch', None)
    if cur is not None and (not on or os.path.normcase(cur.folder) != os.path.normcase(folder)):
        cur.stop()
        cur = None
    if cur is None and on and os.path.isdir(folder):
        cur = MailWatch(win, folder)
    win._mail_watch = cur
    return cur
