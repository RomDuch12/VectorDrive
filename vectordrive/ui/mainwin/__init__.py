"""Méthodes de la fenêtre principale (`ui/main_window.MainWindow`) rangées par sujet : une classe mixin
par module, `MainWindow` hérite de toutes (`MIXINS`, avant `QMainWindow`). Découpe faite par l'outil
`split_mw.py` : texte des méthodes inchangé. Une méthode nouvelle peut aller dans `main_window.py` ou
dans le module de son sujet. Tout le texte de la fenêtre, pour un essai : `tests._source.window_source()`.

- `commands` : commandes : lancement et suivi, raccourcis, mode simple ou expert, assistant IA et agent
- `actions` : construction des actions (toutes les commandes de la fenêtre)
- `build` : construction du ruban, des panneaux ancrés et de la barre d’état ; colonnes
- `status` : barre d’état, sélection, mise en forme des textes, propriétés, liens, temps de travail
- `layers` : plans de travail, règles, liste et onglets des calques
- `window` : fenêtre : thème, plein écran, géométrie retenue
- `mode3d` : 3D : panneau 3D, pièce STEP, FAO 3D, passage 2D / 3D
- `ribbon_custom` : onglets à soi, boutons du ruban, dispositions TypeEdit, favoris
- `settings` : modèles, traitements par lot, paramètres et réglages exportés, options (F10)
- `editing` : déplacer, dupliquer, sélectionner, outils de dessin, transformer
- `cam` : FAO : fenêtre Programme, machines, panneaux des plugins, programmes CN, reprise, feuille de réglage
- `snap` : pas des flèches, guides, accrochage
- `undo` : annuler et refaire, historique des volumes
- `tabs` : onglets de documents : nouveau, fermer, rouvrir, épingler, renommer
- `files` : ouvrir, récents, polices manquantes, enregistrement automatique, import, session
- `export` : enregistrer, exporter, BAT, mails, imprimer, brut, logos
- `bat` : le BAT ouvert dans son onglet, les autres restant libres
- `update` : aide, nouveautés, À propos, mises à jour de l’application
- `clipboard` : presse-papiers, supprimer, grouper, zoom, alignement sur la plaque
- `forms` : formes paramétrées, F2, réglages des outils
- `dims` : cotes
- `cleanup` : couteau, flèches, graduations, nettoyage, arcs, lissage, emporte-pièce
- `text` : textes : variables, arcs, styles, espacement, casse, orthographe, rechercher et remplacer
- `shapes` : motifs, tangentes, combiner, répartir, tracé d’image, figer, comparer, isoler
- `arrange` : affichage, origine, bascules, couleurs, miroir, cadre englobant, palettes, aligner
- `library` : bibliothèque de symboles
- `contours` : opérations sur les contours : construire, booléens, décaler, intersections, traits, nœuds, découpe
- `text_layout` : saisie de texte, texte sur courbe et sur arc, texte dans une forme, colonnes, tableaux
- `scripts` : scripts, esquisses, polices dessinées, repères de coupe, image, souris
- `images` : images du dessin : sous les contours, comparer en filaire, verrou, calage
- `effects` : objets paramétrés : cadrans, hachures, tampons, enveloppes, courbures, ombres, trous
- `nesting` : copies multiples, remplissage de la plaque, marqueterie, imbrication, chutes
- `relief` : TypeArt et reliefs, galbe, sculpture
- `solids` : volumes : primitives, transformations, coupes, analyses
- `solids_features` : volumes : coques, arêtes et faces, filetages, plasturgie, tôlerie, extrusions
- `cad` : commandes CAO : attaques, déformation, export STL, gribouillage, points, centre de masse
- `plate` : plaques codées, codes-barres, doublons, chaînage, plaque et pièce 3D qui la suit
"""
from .commands import CommandsMixin
from .actions import ActionsMixin
from .build import BuildMixin
from .status import StatusMixin
from .layers import LayersMixin
from .window import WindowMixin
from .mode3d import Mode3dMixin
from .ribbon_custom import RibbonCustomMixin
from .settings import SettingsMixin
from .editing import EditingMixin
from .cam import CamMixin
from .snap import SnapMixin
from .undo import UndoMixin
from .tabs import TabsMixin
from .files import FilesMixin
from .export import ExportMixin
from .bat import BatMixin
from .update import UpdateMixin
from .clipboard import ClipboardMixin
from .forms import FormsMixin
from .dims import DimsMixin
from .cleanup import CleanupMixin
from .text import TextMixin
from .shapes import ShapesMixin
from .arrange import ArrangeMixin
from .library import LibraryMixin
from .contours import ContoursMixin
from .text_layout import TextLayoutMixin
from .scripts import ScriptsMixin
from .images import ImagesMixin
from .effects import EffectsMixin
from .nesting import NestingMixin
from .relief import ReliefMixin
from .solids import SolidsMixin
from .solids_features import SolidsFeaturesMixin
from .cad import CadMixin
from .plate import PlateMixin

#: les classes dont hérite `MainWindow`, dans cet ordre
MIXINS = (
    CommandsMixin,
    ActionsMixin,
    BuildMixin,
    StatusMixin,
    LayersMixin,
    WindowMixin,
    Mode3dMixin,
    RibbonCustomMixin,
    SettingsMixin,
    EditingMixin,
    CamMixin,
    SnapMixin,
    UndoMixin,
    TabsMixin,
    FilesMixin,
    ExportMixin,
    BatMixin,
    UpdateMixin,
    ClipboardMixin,
    FormsMixin,
    DimsMixin,
    CleanupMixin,
    TextMixin,
    ShapesMixin,
    ArrangeMixin,
    LibraryMixin,
    ContoursMixin,
    TextLayoutMixin,
    ScriptsMixin,
    ImagesMixin,
    EffectsMixin,
    NestingMixin,
    ReliefMixin,
    SolidsMixin,
    SolidsFeaturesMixin,
    CadMixin,
    PlateMixin,
)
