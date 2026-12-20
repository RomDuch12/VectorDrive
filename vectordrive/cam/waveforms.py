"""Formes d'onde de la source laser (JPT M7, MOPA à fibre) : les couples F-T (demande du 15/12).

La table est une donnée, `ressources/laser/jpt_m7_formes-onde.json`, écrite telle quelle par TauDrive (même auteur)
d'après le manuel du fabricant — sa référence est dans le fichier (`reference()`) ; rien n'en est recopié ici.

Sur une source MOPA, la durée d'impulsion T et la fréquence F vont ensemble :

* la source ne connaît que **seize durées** ; une autre (50, 120 ns) n'est pas une forme d'onde ;
* la fréquence de la table est une **coupure, un plancher** : au-dessus, toute la puissance réglée ; au-dessous, la
  puissance baisse comme F ÷ coupure. Ce n'est pas un maximum ;
* à partir de 80 ns, la source bride F à 400 kHz (`max_khz` du fichier en tient compte) ;
* énergie d'un tir (µJ) = puissance de la source (W) × P % ÷ 100 ÷ max(F, coupure) × 1000, sans dépasser
  l'énergie maximale de la source.

Une valeur hors de la table est dite (`diagnose`), jamais corrigée.
"""
from __future__ import annotations

import functools
import json
import math
import pathlib
from dataclasses import dataclass

#: la table, écrite par TauDrive (`outils/exporter_formes_onde.py`)
DATA = pathlib.Path(__file__).resolve().parent.parent / 'ressources' / 'laser' / 'jpt_m7_formes-onde.json'
FORMAT = 'taudrive-formes-onde'
#: sources de la table : clé → (puissance en W, champ de sa coupure) ; le manuel donne les deux modèles, 30 et 20 W
SOURCES = {'30': (30.0, 'coupure_khz'), '20': (20.0, 'coupure_20w_khz')}
#: réglage : la source du poste (clé de `SOURCES`)
SETTING = 'fao/laser_source'
#: fréquences rondes proposées au-dessus de la coupure (kHz)
ROUND_KHZ = (30, 40, 50, 60, 80, 100, 125, 150, 200, 250, 300, 400, 500, 600, 800, 1000, 1500, 2000, 3000, 4000)


@dataclass(frozen=True)
class Wave:
    """Une forme d'onde : la durée T (ns), la coupure F de la source choisie, la fréquence maximale utile et celle du
    manuel (kHz)."""
    pulse: int
    cutoff: float
    top: float
    manual_top: float

    @property
    def couple(self) -> str:
        """« F-T » à la coupure, comme l'atelier l'écrit : « 80-100 »."""
        return couple(self.cutoff, self.pulse)


def couple(frequency: float, pulse: float) -> str:
    return f'{frequency:g}-{pulse:g}'


@functools.lru_cache(maxsize=1)
def data() -> dict:
    """Le fichier de la table ; illisible ou d'un autre format : une table vide (plus rien n'est proposé)."""
    try:
        d = json.loads(DATA.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) and d.get('format') == FORMAT else {}


def reference() -> str:
    """D'où vient la table : le manuel du fabricant."""
    return str(data().get('reference') or '')


def source_key(settings=None) -> str:
    """La source du poste (`SETTING`) ; 30 W d'office."""
    k = str(settings.value(SETTING, '30') if settings is not None else '30')
    return k if k in SOURCES else '30'


@functools.lru_cache(maxsize=4)
def waves(source: str = '30') -> tuple:
    """Les formes d'onde de la source, de la plus courte durée à la plus longue."""
    field = SOURCES.get(source, SOURCES['30'])[1]
    try:
        out = [Wave(int(w['impulsion_ns']), float(w[field]), float(w['max_khz']), float(w['max_manuel_khz']))
               for w in data().get('formes_onde') or []]
    except (KeyError, TypeError, ValueError):
        return ()
    return tuple(sorted(out, key=lambda w: w.pulse))


def wave(pulse: float, source: str = '30') -> Wave | None:
    """La forme d'onde de cette durée ; None : la source n'en a pas (jamais « la plus proche »)."""
    return next((w for w in waves(source) if w.pulse == pulse), None)


def power_share(frequency: float, w: Wave) -> float:
    """La part de la puissance réglée que la source donne (0 à 1) : toute à partir de la coupure, F ÷ coupure
    au-dessous."""
    return min(1.0, max(0.0, frequency) / w.cutoff) if w.cutoff > 0 else 1.0


def pulse_energy_uj(frequency: float, w: Wave, power: float = 100.0, source: str = '30') -> float:
    """Énergie d'un tir (µJ), par la formule de la table ; `power` en %."""
    watts = SOURCES.get(source, SOURCES['30'])[0]
    return watts * power / 100.0 / max(frequency, w.cutoff) * 1000.0


def shot_text(frequency: float, w: Wave, power: float = 100.0, source: str = '30') -> str:
    """L'énergie d'un tir, écrite : celle de la formule, sans dépasser ce que la source donne (`energie_max_mj`) — et
    c'est dit."""
    from ..i18n import tr
    uj = pulse_energy_uj(frequency, w, power, source)
    try:
        top = float((data().get('source') or {}).get('energie_max_mj') or 0) * 1000.0
    except (TypeError, ValueError):
        top = 0.0
    return tr('{0} (le plus que donne la source)').format(energy_text(top)) if 0 < top < uj else energy_text(uj)


def proposals(pulse: float, source: str = '30') -> list:
    """Les fréquences proposées pour cette durée (kHz) : la coupure (le plus d'énergie par tir), des valeurs rondes
    au-dessus, la plus haute que la source tient. Durée hors de la table : aucune."""
    w = wave(pulse, source)
    if w is None:
        return []
    return [w.cutoff] + [float(f) for f in ROUND_KHZ if w.cutoff < f < w.top] + ([w.top] if w.top > w.cutoff else [])


def energy_text(uj: float) -> str:
    """« 150 µJ », « 23,1 µJ » : trois chiffres."""
    if uj <= 0 or not math.isfinite(uj):
        return '0 µJ'
    return f'{float(f"{uj:.3g}"):g} µJ'.replace('.', ',')


def diagnose(frequency: float, pulse: float, power: float = 100.0, source: str = '30') -> tuple[str, str]:
    """Ce que la source fera de ce couple : (niveau, phrase) — '' : couple pas réglé (ou table absente) ; 'ok' ;
    'avis' : sous la coupure ; 'alarme' : durée qui n'est pas une forme d'onde, fréquence que la source ne tient
    pas. `power` en % (0 : pas réglée, l'énergie n'est pas dite). Rien n'est corrigé."""
    from ..i18n import tr
    table = waves(source)
    if not table:
        return '', ''
    if pulse <= 0:
        return '', tr('Durée d’impulsion non réglée')
    w = wave(pulse, source)
    if w is None:
        return 'alarme', tr('{0} ns : pas une forme d’onde de la source, qui ne connaît que {1} ns').format(
            f'{pulse:g}', ', '.join(str(x.pulse) for x in table))
    if frequency <= 0:
        return '', tr('Fréquence non réglée')
    if frequency > w.top:
        text = tr('À {0} ns, la source s’arrête à {1} kHz').format(w.pulse, f'{w.top:g}')
        if w.top < w.manual_top:
            text += ' ' + tr('(impulsions longues bridées)')
        return 'alarme', text
    shot = tr('{0} par tir').format(shot_text(frequency, w, power, source)) if power > 0 else ''
    if frequency < w.cutoff:
        text = tr('Sous la coupure ({0} kHz à {1} ns) : la source ne donne que {2} % de la puissance réglée').format(
            f'{w.cutoff:g}', w.pulse, f'{100 * power_share(frequency, w):.0f}')
        return 'avis', f'{text} ; {shot}' if shot else text
    text = tr('Toute la puissance réglée')
    return 'ok', f'{text} ; {shot}' if shot else text
