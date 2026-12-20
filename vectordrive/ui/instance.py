"""Une seule fenêtre de VectorDrive par session Windows : un nouveau
lancement (double-clic sur un dessin, raccourci…) passe son fichier à la
fenêtre déjà ouverte, qui l'ouvre dans un onglet et passe devant ; le
nouveau processus s'arrête aussitôt. `--nouvelle-fenetre` : une fenêtre à
part. `VECTORDRIVE_INSTANCE` : autre nom de canal (essais)."""
from __future__ import annotations

import getpass
import os
import re

from PySide6.QtNetwork import QLocalServer, QLocalSocket


def channel() -> str:
    if os.environ.get('VECTORDRIVE_INSTANCE'):
        return os.environ['VECTORDRIVE_INSTANCE']
    try:
        user = getpass.getuser()
    except Exception:                                    # pragma: no cover - compte sans nom
        user = 'utilisateur'
    return 'VectorDrive-' + re.sub(r'[^A-Za-z0-9_.-]', '_', user)


#: préfixe d'un fichier pour le traitement par lots (au lieu de l'ouvrir)
LOTS = 'lots\t'


def forward(path: str, timeout_ms: int = 400, kind: str = '', more=()) -> bool:
    """Passe `path` (vide : seulement montrer la fenêtre) à la fenêtre déjà
    ouverte ; False s'il n'y en a pas, ou si elle s'est fermée sans l'avoir pris (19/12 : coupé sans accusé ; un
    accusé seulement lent garde la connexion, le fichier est à elle). `kind='lots'` : au traitement par lots.
    `more` : d'autres fichiers du même lancement (13/12), passés de même."""
    s = QLocalSocket()
    s.connectToServer(channel())
    if not s.waitForConnected(timeout_ms):
        return False
    paths = [path] + [p for p in more if p]
    data = b''
    for p in paths:
        line = (os.path.abspath(p) if p else '')
        if kind == 'lots':
            line = LOTS + line
        data += line.encode('utf-8') + b'\n'
    s.write(data)
    s.flush()
    s.waitForBytesWritten(2000)
    got = b''                                            # un accusé par fichier, une fois le fichier ouvert (13/12) :
    while got.count(b'\n') < len(paths) and s.waitForReadyRead(5000):    # une pièce jointe que la messagerie
        got += bytes(s.readAll())                        # efface ensuite est déjà lue
    cut = not got and s.state() == QLocalSocket.LocalSocketState.UnconnectedState
    s.disconnectFromServer()
    return not cut


def forward_lots(paths, wait_s: float = 0.0) -> bool:
    """Passe les fichiers au traitement par lots de la fenêtre ouverte ; en
    attend une `wait_s` secondes (une autre fenêtre est en train de démarrer :
    l'explorateur lance une commande par fichier sélectionné)."""
    import time
    end = time.monotonic() + wait_s
    while True:
        if forward(paths[0], kind='lots'):
            for p in paths[1:]:
                forward(p, kind='lots')
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.2)


def starting_lock():
    """Verrou « une fenêtre démarre » (QLockFile pris), ou None s'il est déjà
    pris par un autre lancement."""
    import tempfile
    from PySide6.QtCore import QLockFile
    lock = QLockFile(os.path.join(tempfile.gettempdir(), channel() + '.demarrage.lock'))
    lock.setStaleLockTime(60_000)
    return lock if lock.tryLock(0) else None


def taken() -> bool:
    """Une fenêtre de VectorDrive (n'importe quelle version) tient le canal — cherché sans rien lui envoyer
    (`app_update.answers`)."""
    from ..app_update import answers
    return answers(channel())


def forward_allowed(new_window: bool, lots, adopting: bool) -> bool:
    """Ce lancement passe son fichier à la fenêtre déjà ouverte (`forward`) : ni fenêtre à part, ni traitement par
    lots (il a son propre chemin), ni reprise d'une ancienne version en attente (`portable.launch_adopting` : la
    fenêtre ouverte est peut-être l'ancienne, et rien ne serait proposé)."""
    return not new_window and not lots and not adopting


def forward_waiting(path: str, wait_s: float = 30.0, step_s: float = 0.25, more=()) -> bool:
    """`forward`, en attendant jusqu'à `wait_s` secondes que la fenêtre d'un autre lancement écoute (elle démarre
    après la question de la reprise, `portable.WAITED`)."""
    import time
    end = time.monotonic() + wait_s
    while True:
        if forward(path, more=more):
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(step_s)


#: canal libéré mais pas pris (`serve` rend None) : autant de nouvelles tentatives, une par intervalle
SERVE_TRIES = 20


def serve_when_free(win, probe=None, every_ms: int = 3000):
    """Le canal est tenu par une autre fenêtre (l'ancienne version, encore ouverte pendant la reprise, demande du
    27/11) : jamais deux fenêtres dessus — il est pris par `win` dès qu'il est libre (`probe`, d'office `taken`,
    toutes les `every_ms` ms) ; libre mais pas pris (`serve` rend None) : retenté, `SERVE_TRIES` fois au plus. Rend
    la minuterie."""
    from PySide6.QtCore import QTimer
    timer = QTimer(win)
    timer.setInterval(every_ms)
    failed = [0]

    def tick():
        if getattr(win, '_closing', False) or getattr(win, '_instance_server', None) is not None:
            timer.stop()
            return
        try:
            busy = bool((probe or taken)())
        except Exception:                                # noqa: BLE001 — pas de réponse sûre : on attend
            return
        if busy:
            return
        win._instance_server = serve(win)
        if win._instance_server is not None:
            timer.stop()
            return
        failed[0] += 1
        if failed[0] >= SERVE_TRIES:                     # rien de plus à espérer : cette fenêtre reste seule
            timer.stop()
    timer.timeout.connect(tick)
    timer.start()
    win._instance_timer = timer
    return timer


def serve(win) -> QLocalServer | None:
    """Écoute les lancements suivants : chaque fichier reçu s'ouvre dans un
    onglet de `win`, qui passe au premier plan."""
    server = QLocalServer(win)
    if not server.listen(channel()):
        QLocalServer.removeServer(channel())             # canal laissé par une fenêtre arrêtée brutalement
        if not server.listen(channel()):
            return None

    def accept():
        while server.hasPendingConnections():
            sock = server.nextPendingConnection()
            sock.setProperty('vd_buffer', b'')
            sock.readyRead.connect(lambda s=sock: _read(win, s))
            sock.disconnected.connect(lambda s=sock: (_read(win, s), s.deleteLater()))
            _read(win, sock)                             # message déjà arrivé (lancement rapide)
    server.newConnection.connect(accept)
    return server


def hang_up(server) -> None:
    """La fenêtre se ferme : le canal est libre, et un lancement qui attendait son accusé est coupé (`forward` rend
    faux, il ouvre sa fenêtre)."""
    server.close()
    for sock in server.findChildren(QLocalSocket):
        if not sock.property('vd_acked'):                # (accusé parti : couper l'effacerait s'il n'est pas encore lu)
            sock.abort()


def _ack(sock) -> None:
    """Accusé d'une ligne : le lanceur peut s'arrêter."""
    try:
        sock.setProperty('vd_acked', True)
        sock.write(b'ok\n')
        sock.flush()
    except RuntimeError:                                 # prise déjà détruite (lanceur parti)
        pass


def _read(win, sock) -> None:
    try:
        data = bytes(sock.readAll())
    except RuntimeError:                                 # prise déjà détruite
        return
    if not data or getattr(win, '_closing', False) is True:      # fenêtre fermée : pas d'accusé pour rien
        return
    buf = bytes(sock.property('vd_buffer') or b'') + data
    *lines, rest = buf.split(b'\n')
    sock.setProperty('vd_buffer', rest)
    receive, files = getattr(win, 'receive_files', None), []
    for line in lines:
        raw = line.decode('utf-8', 'replace')
        path = raw.strip()
        if raw.startswith(LOTS) or not path:
            _ack(sock)
        if raw.startswith(LOTS):                         # clic droit « Traitement par lots… »
            if raw[len(LOTS):].strip():
                win.batch_add([raw[len(LOTS):].strip()])
        elif path and receive is not None:
            files.append(path)
        elif path:                                       # (fenêtre sans `receive_files` : l'accusé une fois ouvert)
            try:
                opener = getattr(win, 'open_received', None)
                opener([path]) if opener is not None else win.open_path(path)
            finally:
                _ack(sock)
        if win.isMinimized():
            win.showNormal()
        win.raise_()
        win.activateWindow()
    if files:                                            # (13/12) une pièce jointe, qu'une messagerie efface ensuite,
        try:                                             # est copiée avant l'accusé (`io.received`) ; l'ouverture, et
            receive(files)                               # la question des versions, viennent après : le lanceur
        finally:                                         # n'attend pas l'utilisateur (19/12)
            for _ in files:
                _ack(sock)
