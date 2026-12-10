"""Accueil du premier lancement, apporté par un plugin (demande du 07/12) : un point d'extension neutre.

Un plugin déclare son accueil par `api.add_welcome(key, label, show, version=1)` (`plugins.Api`) ; `show(window)`
montre sa fenêtre (quelques choix pour commencer) et rend ce que l'utilisateur a décidé :

- `DONE` (« fait ») : choix appliqués — plus proposé, sauf version plus récente de l'accueil ;
- `LATER` (« plus_tard ») : reproposé au lancement suivant, une fois (`LATER_MAX`), puis tenu pour vu ; la fenêtre
  fermée par sa croix (ou une réponse inconnue) compte comme « Plus tard » ;
- `NEVER` (« jamais ») : « Ne plus demander » — plus jamais proposé de lui-même, même à une version suivante.

Le cœur choisit le moment : `schedule`, appelé par `VectorDrive.py` à un lancement ordinaire (ni `--nouvelle-fenetre`,
ni script, ni fichier ou lots en argument : sinon au lancement suivant), une fois la fenêtre principale montrée, la
session rouverte et la question des dessins récupérés posée — une fenêtre modale encore ouverte, il attend qu'elle
se ferme (`offer`). Un seul accueil par lancement : jamais deux fenêtres d'affilée ; un second plugin attend le
lancement suivant. Jamais sans écran (plateforme Qt `offscreen` ou
`minimal` : essais, `--autotest`), ni avec `VECTORDRIVE_NO_WELCOME=1` ; une fenêtre principale créée par un essai ne
l'appelle pas. Ce qui a été vu est retenu dans les réglages du profil : `accueil/<clé>` (version vue, ou « jamais »),
`accueil/<clé>_plus_tard` (« Plus tard » comptés). Un profil d'une version qui n'avait pas l'accueil n'a pas ces
réglages : l'accueil lui est proposé une fois, comme à un premier lancement.

F10 › Général : « Relancer l’accueil » pour chaque accueil déclaré (`options_buttons`) ; le clic valide les options
(comme OK) puis rouvre l'accueil (`rerun`) — leurs champs ne réécrivent donc jamais ce que l'accueil vient de choisir.

Les choix d'un accueil sont des options du cœur déjà dans F10 : `apply_choices` les écrit et les met en œuvre comme le
fait OK de F10 (aucun réglage parallèle) ; `snapshot` puis `restore` défont un aperçu immédiat (thème, ruban) quand
l'utilisateur renonce.
"""
from __future__ import annotations

import os

from ..i18n import tr

DONE, LATER, NEVER = 'fait', 'plus_tard', 'jamais'
OUTCOMES = (DONE, LATER, NEVER)
#: « Plus tard » : l'accueil est reproposé autant de fois, puis tenu pour vu
LATER_MAX = 1
ENV_OFF = 'VECTORDRIVE_NO_WELCOME'
#: plateformes Qt sans écran : aucun accueil (essais, `--autotest`)
HEADLESS = ('offscreen', 'minimal')
#: attente après le lancement, puis entre deux regards quand une fenêtre modale est ouverte (ms), et regards au plus
DELAY_MS, RETRY_MS, RETRIES = 1200, 1000, 120
#: le jeu de raccourcis (F10 › Raccourcis) : un choix possible d'un accueil, hors des options de `options.SPEC`
SHORTCUTS_KEY = 'raccourcis/jeu'
#: natures d'options qu'un accueil peut régler (valeur simple, contrôlée)
KINDS = ('bool', 'int', 'float', 'choice', 'theme', 'text')
#: propriété de la fenêtre : un accueil déjà montré à ce lancement
SHOWN = 'vd_welcome_shown'


def state_key(key: str) -> str:
    return f'accueil/{key}'


def later_key(key: str) -> str:
    return f'accueil/{key}_plus_tard'


def specs() -> list:
    """Les accueils déclarés par les plugins (`plugins.WelcomeSpec`), dans l'ordre de chargement."""
    from ..plugins import REGISTRY
    return list(REGISTRY.welcomes)


def find(key: str):
    return next((s for s in specs() if s.key == str(key)), None)


def _int(v, default: int = 0) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def is_pending(settings, spec) -> bool:
    """L'accueil est-il à proposer : jamais vu (premier lancement, ou profil d'une version sans lui), ou vu dans une
    version plus ancienne ; jamais après « Ne plus demander »."""
    seen = str(settings.value(state_key(spec.key), '') or '')
    if seen == NEVER:
        return False
    return _int(seen, 0) < int(spec.version)


def pending(settings) -> list:
    return [s for s in specs() if is_pending(settings, s)]


def record(settings, spec, outcome: str) -> None:
    """Retient la décision `outcome` pour l'accueil `spec` (voir l'en-tête du module)."""
    sk, lk = state_key(spec.key), later_key(spec.key)
    if outcome == NEVER:
        settings.setValue(sk, NEVER)
        settings.remove(lk)
    elif outcome == LATER:
        n = _int(settings.value(lk, 0), 0) + 1
        if n > LATER_MAX:                                # reproposé une fois : tenu pour vu
            settings.setValue(sk, str(spec.version))
            settings.remove(lk)
        else:
            settings.setValue(lk, n)
    else:
        settings.setValue(sk, str(spec.version))
        settings.remove(lk)
    settings.sync()


def blocked() -> str:
    """La raison de ne montrer aucun accueil (vide : rien ne l'empêche) : variable `VECTORDRIVE_NO_WELCOME=1`, pas
    d'application Qt, plateforme sans écran (essais, `--autotest`)."""
    if os.environ.get(ENV_OFF, '') == '1':
        return ENV_OFF
    from PySide6.QtGui import QGuiApplication
    if QGuiApplication.instance() is None:
        return 'sans application'
    if QGuiApplication.platformName() in HEADLESS:
        return 'sans écran'
    return ''


def schedule(window, delay_ms: int = DELAY_MS) -> bool:
    """Lancement ordinaire (`VectorDrive.py`) : l'accueil en attente proposé une fois tout montré. Rend vrai s'il est
    prévu ; faux sans écran, avec `VECTORDRIVE_NO_WELCOME=1` ou sans accueil en attente (rien n'est montré)."""
    if blocked() or not pending(window.settings):
        return False
    _later(window, int(delay_ms), lambda: offer(window))
    return True


def _later(window, ms: int, fn) -> None:
    """`fn()` dans `ms` millisecondes, tant que la fenêtre est là."""
    from PySide6.QtCore import QTimer
    QTimer.singleShot(ms, window, fn)


def _modal():
    """La fenêtre modale ouverte (dessins récupérés, question d'une reprise…), ou None."""
    from PySide6.QtWidgets import QApplication
    return QApplication.activeModalWidget()


def offer(window, tries: int = RETRIES) -> str:
    """Le premier accueil en attente, un seul par lancement ; une fenêtre modale ouverte (dessins récupérés,
    question d'une reprise…) : regardé de nouveau dans une seconde, `tries` fois au plus. Rend la clé de l'accueil
    montré, '' sinon. Ne regarde pas la plateforme : `schedule` le fait."""
    if window.property(SHOWN):
        return ''
    todo = pending(window.settings)
    if not todo:
        return ''
    if _modal() is not None:
        if tries > 0:
            _later(window, RETRY_MS, lambda: offer(window, tries - 1))
        return ''
    window.setProperty(SHOWN, True)
    run(window, todo[0])
    return todo[0].key


def run(window, spec, again: bool = False) -> str:
    """Montre l'accueil `spec` et retient la décision ; la rend. `again` : relancé depuis F10 — « Plus tard » n'y
    change rien. Une erreur du plugin : dite dans la barre d'état, comptée comme « Plus tard »."""
    try:
        outcome = spec.show(window)
    except Exception as ex:                              # noqa: BLE001 — un plugin ne casse jamais la fenêtre
        window.statusBar().showMessage(tr('Plugin : {0}').format(ex), 10000)
        from .. import journal
        journal.record(type(ex), ex, ex.__traceback__, 'accueil ' + str(spec.key))     # ne lève jamais
        outcome = LATER
    if outcome not in OUTCOMES:                          # fenêtre fermée par sa croix
        outcome = LATER
    if not (again and outcome == LATER):
        record(window.settings, spec, outcome)
    return outcome


def rerun(window, key: str) -> str:
    """« Relancer l’accueil » (F10) : l'accueil `key` montré de nouveau, quel que soit ce qui a été retenu."""
    spec = find(key)
    return run(window, spec, again=True) if spec is not None else ''


def options_buttons(dlg, form, parent) -> list:
    """F10 › Général : « Relancer l’accueil » pour chaque accueil déclaré (aucun : rien). Rend les boutons."""
    from PySide6.QtWidgets import QPushButton
    out = []
    todo = specs()
    if parent is None or not hasattr(parent, 'statusBar'):
        return out
    for spec in todo:
        text = tr('Relancer l’accueil') if len(todo) == 1 else tr('Relancer l’accueil : {0}').format(tr(spec.label))
        b = QPushButton(text)
        b.setObjectName(f'welcomeButton_{spec.key}')
        b.setToolTip(tr('Rouvre la fenêtre d’accueil du premier lancement ({0}) ; les options sont d’abord validées, '
                        'comme par OK').format(tr(spec.label)))
        b.clicked.connect(lambda _=False, k=spec.key: rerun_from(dlg, parent, k))
        form.addRow(b)
        out.append(b)
    return out


def rerun_from(dlg, parent, key: str) -> bool:
    """Le bouton de F10 : les options validées (OK) puis, la fenêtre fermée, l'accueil rouvert. Options refusées
    (dossier de travail incomplet) : rien. Rend vrai si l'accueil est prévu."""
    dlg.accept()
    res = dlg.result()
    if getattr(res, 'value', res) != 1:                  # OK refusé : les options restent ouvertes
        return False
    _later(parent, 0, lambda: rerun(parent, key))
    return True


# --- choix d'un accueil : les options de F10 ---------------------------------------------------------------------

def _clean(key: str, v):
    """La valeur `v` de l'option `key`, contrôlée comme F10 la donnerait ; ValueError sinon."""
    from . import options as O
    if key == SHORTCUTS_KEY:
        from . import shortcuts as SC
        if str(v) not in SC.schemes():
            raise ValueError(f'{key} : jeu inconnu {v!r}')
        return str(v)
    o = O.BY_KEY.get(key)
    if o is None or o.kind not in KINDS:
        raise ValueError(f'{key} : pas une option réglable par un accueil')
    if o.kind == 'bool':
        return v in (True, 'true', 1, '1')
    if o.kind in ('int', 'float'):
        x = float(v)
        x = min(max(x, float(o.lo)), float(o.hi))
        return int(round(x)) if o.kind == 'int' else x
    v = '' if v is None else str(v)
    if o.kind == 'choice' and v not in [c for c, _l in o.choices]:
        raise ValueError(f'{key} : choix inconnu {v!r}')
    if o.kind == 'theme':
        from . import themes as T
        if not (v in T.all_themes() or (v == 'systeme' and o.extra.get('systeme'))):
            raise ValueError(f'{key} : thème inconnu {v!r}')
    return v


def _current(settings, key: str):
    from . import options as O
    if key == SHORTCUTS_KEY:
        from . import shortcuts as SC
        return SC.load(settings)[0]
    return O.value(settings, key)


def _apply(window, changed: list, before: dict) -> None:
    """Met en œuvre les options `changed` comme OK de F10 (`MainWindow.options_dialog`)."""
    from . import options as O
    st = window.settings
    window.apply_options()
    if {k: O.value(st, k) for k in O.APPEARANCE} != before:
        window.set_theme(O.value(st, 'vue/theme'))       # thème, ruban, icônes et libellés refaits
    if SHORTCUTS_KEY in changed:
        window._apply_shortcuts()
    window.canvas.update()
    st.sync()


def apply_choices(window, values: dict) -> list:
    """Écrit et met en œuvre les choix d'un accueil : `values` = {clé d'option de F10 (`options.BY_KEY`, natures
    simples) ou « raccourcis/jeu » : valeur}. Tout est contrôlé avant la première écriture (clé inconnue, choix hors
    liste : ValueError, rien n'est écrit) ; une valeur égale à celle en vigueur n'est pas écrite (elle continue de
    suivre la valeur d'office) — sauf « vue/theme » : une option d'Apparence changée refait le thème comme F10
    (`MainWindow.set_theme`), qui enregistre le thème en vigueur. Rend les clés changées."""
    from . import options as O
    st = window.settings
    clean = {k: _clean(k, v) for k, v in dict(values).items()}
    before = {k: O.value(st, k) for k in O.APPEARANCE}
    changed = []
    for key, v in clean.items():
        if _current(st, key) == v:
            continue
        if key == SHORTCUTS_KEY:
            from . import shortcuts as SC
            _scheme, te, custom = SC.load(st)
            SC.save(st, v, te, custom)                   # touches propres et jeu TypeEdit lu gardés
        else:
            st.setValue(key, v)
        changed.append(key)
    if changed:
        _apply(window, changed, before)
    return changed


def snapshot(settings, keys) -> dict:
    """Les réglages `keys` tels qu'enregistrés (None : pas enregistré — la valeur d'office joue), pour `restore`."""
    return {k: settings.value(k, None) for k in keys}


def restore(window, snap: dict) -> list:
    """Remet les réglages de `snapshot` (un réglage qui n'était pas enregistré est retiré) et les met en œuvre.
    `MainWindow.set_theme`, appelé quand une option d'Apparence change, enregistre « vue/theme » : s'il n'était pas
    enregistré dans `snap`, il est retiré de nouveau ensuite (même thème en vigueur, la valeur d'office). Rend les clés
    changées."""
    from . import options as O
    st = window.settings
    before = {k: O.value(st, k) for k in O.APPEARANCE}
    changed = [k for k, v in snap.items() if st.value(k, None) != v]
    for k in changed:
        if snap[k] is None:
            st.remove(k)
        else:
            st.setValue(k, snap[k])
    if changed:
        _apply(window, changed, before)
        for k, v in snap.items():                        # réécrit par `set_theme` : rendu à la valeur d'office
            if v is None and st.value(k, None) is not None:
                st.remove(k)
        st.sync()
    return changed
