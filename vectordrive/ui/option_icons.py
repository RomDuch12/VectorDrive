"""Icônes de la fenêtre des options (F10) : les choix courts montrés en boutons et les plugins (demande du 15/12 :
« organiser graphiquement, avec boutons icones et couleurs du thèmes »).

Dessinées comme celles de `ui/icons.py`, avec ses aides et sa palette tirée du thème, et rangées dans sa table `ICONS`
(noms « opt_… ») : `icons.icon('opt_portrait')`. Les icônes des pages et des cartes sont celles du ruban."""
from __future__ import annotations

from .icons import _FIN, _W, ICONS, _d, _dot, _feuille, _fleche, _l, _o, _plume, _r, _st


def _portrait(p):
    _feuille(p, 15, 5, 34, 54, 11, lignes=(26, 35, 44))


def _paysage(p):
    _feuille(p, 5, 14, 54, 36, 11, lignes=(28, 37))


def _selon_dessin(p):
    _feuille(p, 6, 6, 28, 42, 9, 'shade')
    _feuille(p, 20, 27, 40, 30, 9)
    _fleche(p, 41, 8, 53, 20, w=4)


def _lignes(pas, n):
    """Des lignes de texte, plus ou moins serrées (densité) ; la densité aérée montre en plus son écart (une flèche
    à deux pointes entre ses lignes, à droite) : sinon trop proche de la compacte en petit (contrôle du 17/12)."""
    ecart = pas >= 16

    def draw(p):
        _st(p, 'paper')
        _r(p, 6, 6, 52, 52, 5)
        haut = 32 - pas * (n - 1) / 2
        fin = 38 if ecart else 49
        for i in range(n):
            _dot(p, 16, haut + i * pas, 2.6, 'accent' if i == 0 else 'blue')
            _plume(p, 'ink', _FIN + 0.6)
            _l(p, 24, haut + i * pas, fin, haut + i * pas)
        if ecart:
            _fleche(p, 48, haut + 1, 48, haut + (n - 1) * pas - 1, 'accent', 3.6, double=True)
    return draw


def _carre(cote):
    """Une icône de ruban, petite, normale ou grande, sur sa case."""
    def draw(p):
        _st(p, 'shade', 'grey', _FIN)
        _r(p, 5, 5, 54, 54, 6)
        _st(p, 'blue_f')
        a = 32 - cote / 2
        _r(p, a, a, cote, cote, 3)
    return draw


def _origine(coin):
    """La plaque et son origine : au centre (une mire) ou au coin bas-gauche (les axes le long des bords) ; sinon
    les deux se ressemblent trop en petit (contrôle du 17/12)."""
    def draw(p):
        _st(p, 'gold_f')
        _r(p, 9, 13, 46, 38, 4)
        if coin:
            _fleche(p, 9, 51, 52, 51, 'accent', _W)
            _fleche(p, 9, 51, 9, 10, 'accent', _W)
            _dot(p, 9, 51, 5.4, 'accent')
            return
        _st(p, None, 'accent', _FIN + 0.6)
        _o(p, 32, 32, 11)
        _plume(p, 'accent', _W)
        _l(p, 24, 32, 45, 32)
        _l(p, 32, 40, 32, 19)
        _dot(p, 32, 32, 4.4, 'accent')
    return draw


def _place(coin):
    """Le dessin sur la feuille : centré ou en bas à gauche."""
    def draw(p):
        _feuille(p, 11, 4, 42, 56, 11)
        _st(p, 'blue_f', 'blue', _FIN)
        x, y = (16, 38) if coin else (23, 25)
        _r(p, x, y, 18, 16, 2)
    return draw


def _details(p):
    _st(p, 'paper')
    _r(p, 6, 8, 52, 48, 4)
    for i, y in enumerate((20, 32, 44)):
        _st(p, 'gold_f' if i == 0 else 'blue_f', 'ink', 2)
        _r(p, 12, y - 4, 8, 8, 1)
        _plume(p, 'grey', 3)
        _l(p, 26, y, 39, y)
        _l(p, 45, y, 52, y)


def _vignettes(p):
    for i, (x, y) in enumerate(((7, 7), (35, 7), (7, 35), (35, 35))):
        _st(p, ('gold_f', 'blue_f', 'green_f', 'accent_f')[i], 'ink', _FIN)
        _r(p, x, y, 22, 22, 3)


def _debutant(p):
    _st(p, 'green_f')
    _o(p, 32, 32, 25)
    _plume(p, 'ink', 4.4)
    _l(p, 20, 33, 29, 42, 45, 23)


def _avance(p):
    for x, y, c in ((16, 40, 'blue_f'), (32, 22, 'accent_f'), (48, 34, 'gold_f')):
        _plume(p, 'grey', 4)
        _l(p, x, 9, x, 55)
        _st(p, c)
        _o(p, x, y, 7)


def _plugin(p):
    """Une pièce de puzzle : ce qui s'ajoute au cœur."""
    _st(p, 'blue_f')
    _d(p, 'M', 10, 20, 'L', 23, 20, 'C', 17, 5, 41, 5, 35, 20, 'L', 48, 20, 'L', 48, 32, 'C', 62, 26, 62, 50, 48, 44,
       'L', 48, 57, 'L', 10, 57, 'L', 10, 45, 'C', 23, 50, 23, 27, 10, 32, 'Z')


def _plugin_erreur(p):
    """La pièce de puzzle et une pastille rouge : le plugin n'a pas été chargé (erreur, ou refus)."""
    _plugin(p)
    _dot(p, 48, 16, 13, 'red')
    _plume(p, 'paper', 5)
    _l(p, 48, 9, 48, 17)
    _dot(p, 48, 23, 2.6, 'paper')


def _interrupteur(p):
    _st(p, 'green_f')
    _r(p, 5, 18, 54, 28, 14)
    _st(p, 'paper')
    _o(p, 45, 32, 10)


ICONS.update({'opt_portrait': _portrait, 'opt_paysage': _paysage, 'opt_selon_dessin': _selon_dessin,
              'opt_compacte': _lignes(9, 5), 'opt_normale': _lignes(13, 4), 'opt_aeree': _lignes(18, 3),
              'opt_petites': _carre(16), 'opt_normales': _carre(27), 'opt_grandes': _carre(40),
              'opt_origine_centre': _origine(0), 'opt_origine_coin': _origine(1),
              'opt_place_centre': _place(False), 'opt_place_coin': _place(True),
              'opt_details': _details, 'opt_vignettes': _vignettes, 'opt_debutant': _debutant,
              'opt_avance': _avance, 'opt_plugin': _plugin, 'opt_plugin_erreur': _plugin_erreur, 'opt_interrupteur': _interrupteur})

#: l'icône d'un plugin qui n'en donne pas
PLUGIN = 'opt_plugin'
#: celle d'un plugin en erreur ou refusé, quelle que soit la sienne
PLUGIN_ERROR = 'opt_plugin_erreur'

#: les boutons d'un choix court : réglage → l'icône de chacune de ses valeurs (une valeur ajoutée : sans icône)
CHOICE_ICONS = {
    'vue/densite': {'compacte': 'opt_compacte', 'normale': 'opt_normale', 'aeree': 'opt_aeree'},
    'vue/ruban_icones': {'petites': 'opt_petites', 'normales': 'opt_normales', 'grandes': 'opt_grandes'},
    'plaque/origine': {'centre': 'opt_origine_centre', 'coin': 'opt_origine_coin'},
    'navigateur/vue': {'details': 'opt_details', 'vignettes': 'opt_vignettes'},
    'bat/orientation': {'portrait': 'opt_portrait', 'paysage': 'opt_paysage', 'auto': 'opt_selon_dessin'},
    'impression/orientation': {'portrait': 'opt_portrait', 'paysage': 'opt_paysage', 'auto': 'opt_selon_dessin'},
    'impression/position': {'centre': 'opt_place_centre', 'coin': 'opt_place_coin'},
    'assistant/mode': {'debutant': 'opt_debutant', 'avance': 'opt_avance'},
}
