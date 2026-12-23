"""Mots de l'écran, entiers ou abrégés (réponse du 22/12 : « dans F10 on peut cocher le mode abréviation (désactivé par
défaut) sinon en toute lettre »). Le code écrit toujours le mot entier ; `label(texte traduit)` le rend tel quel, ou
abrégé d'après `WORDS` si « Mots abrégés » (F10) est coché. Pour l'écran seulement : boutons du ruban, formulaires,
titres de listes — jamais un texte de fichier (programme, devis, BAT), un nom enregistré, un menu ni un message."""
from __future__ import annotations

import re
import weakref

from .. import i18n

KEY = 'vue/mots_abreges'
#: langue → (mot entier, mot abrégé) ; en minuscule dans le libellé, l'abrégé aussi
WORDS = {
    'fr': (('Opérations', 'Opés'), ('Opération', 'Opé'), ('Surépaisseurs', 'Surép.'), ('Surépaisseur', 'Surép.'),
           ('Z de sécurité', 'Z sûr'), ('Post-processeur', 'Post'), ('Post-traitement', 'Post'),
           ('Post-traiter', 'Post'), ('Programmes', 'Progs'), ('Programme', 'Prog'), ('Passe en Z', 'Passe Z'),
           ('Profondeurs', 'Prof.'), ('Profondeur', 'Prof.'), ('Références', 'Réf.'), ('Référence', 'Réf.'),
           ('Quantité', 'Qté'), ('Bibliothèque', 'Bibli'), ('Maximale', 'Max.'), ('Maximal', 'Max.'),
           ('Maximum', 'Max.'), ('Minimale', 'Min.'), ('Minimal', 'Min.'), ('Minimum', 'Min.'),
           ('objets)', 'obj.)'), ('objet)', 'obj.)')),
    'en': (('Operations', 'Ops'), ('Operation', 'Op'), ('Stock allowance', 'Allow.'), ('Allowance', 'Allow.'),
           ('Post-processor', 'Post'), ('Post-processing', 'Post'), ('Post-process', 'Post'), ('Programs', 'Progs'),
           ('Program', 'Prog'), ('References', 'Ref.'), ('Reference', 'Ref.'), ('Quantity', 'Qty'),
           ('Library', 'Lib.'), ('Maximum', 'Max.'), ('Minimum', 'Min.'), ('objects)', 'obj.)'), ('object)', 'obj.)')),
}
_short = False
_followers: list = []


def _rule(pairs) -> tuple:
    """(motif, {mot entier : abrégé}) d'une langue, capitale et minuscule comprises, mots entiers seulement."""
    table = {}
    for full, brief in pairs:
        table[full] = brief
        table[full[0].lower() + full[1:]] = brief[0].lower() + brief[1:]
    return re.compile(r'(?<![\w-])(?:' + '|'.join(map(re.escape, table)) + r')(?![\w-])'), table


_RULES = {lang: _rule(pairs) for lang, pairs in WORDS.items()}


def label(text: str) -> str:
    """Le libellé (déjà traduit) à montrer : entier, ou ses mots abrégés si l'utilisateur l'a choisi."""
    if not _short or i18n.language() not in _RULES:
        return text
    pattern, table = _RULES[i18n.language()]
    return pattern.sub(lambda m: table[m.group()], text)


def follow(owner, apply) -> None:
    """`apply(owner)` pose les libellés de `owner` : appelée tout de suite, puis à chaque changement du réglage."""
    apply(owner)
    _followers.append((weakref.ref(owner), apply))


def set_short(on: bool) -> None:
    """Le mode abréviation (F10). S'il change, les libellés suivis (`follow`) sont refaits."""
    global _short
    if bool(on) == _short:
        return
    _short = bool(on)
    kept = []
    for ref, apply in _followers:
        owner = ref()
        try:
            if owner is not None:
                apply(owner)
                kept.append((ref, apply))
        except RuntimeError:                             # fenêtre détruite entre-temps
            pass
    _followers[:] = kept
