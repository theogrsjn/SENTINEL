"""Journal des résultats : UNE LIGNE PAR MESURE dans un CSV de experiments/results/.

POURQUOI : un chiffre qui n'existe que dans une conversation est perdu. Ces CSV alimenteront le front de Pareto
mAP / latence (phase 5) et les tableaux du rapport. Ils sont versionnés dans git.

Colonnes minimales suggérées : date, phase, modèle, config (résumé), dataset, split, métrique, valeur,
matériel, précision numérique, graine.
"""
from pathlib import Path


def append_result(csv_path: Path, row: dict) -> None:
    """Ajoute une ligne au CSV (en créant l'en-tête au premier appel).

    Piège : si on ajoute plus tard une colonne, les anciennes lignes ne doivent pas casser le fichier.
    """
    raise NotImplementedError
