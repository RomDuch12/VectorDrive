"""numpy chargé à son premier emploi, pas au lancement.

    from .numpy_tard import np                  au lieu de « import numpy as np », en tête d'un module que la fenêtre
                                                principale importe

Le lancement ne calcule rien avec numpy, dont le chargement prend 0,1 à 0,2 s : la fenêtre s'ouvre sans l'attendre et
`charge()` le fait aussitôt après, dans un fil à part (VectorDrive.py). Un calcul lancé avant la fin attend le verrou
d'import de Python, comme pour n'importe quel module. Chaque nom lu une fois est gardé dans `np` : le suivant est une
lecture d'attribut ordinaire.
"""
from __future__ import annotations


class _Numpy:
    """Le module numpy, vu de loin : `np.x` est `numpy.x`."""

    def __getattr__(self, name: str):
        import numpy
        got = getattr(numpy, name)
        self.__dict__[name] = got
        return got

    def __dir__(self):
        import numpy
        return dir(numpy)


np = _Numpy()


def charge() -> None:
    """Charge numpy (en tâche de fond après l'ouverture de la fenêtre)."""
    import numpy  # noqa: F401
