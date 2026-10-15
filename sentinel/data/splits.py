"""Découpage train / val / test.

RÈGLE D'OR : découper par SÉQUENCE (ou par caméra), jamais image par image.
POURQUOI : deux images consécutives d'une vidéo sont quasi identiques ; si l'une est en train et l'autre en test,
la mAP est artificiellement excellente (fuite de données) et ne dit rien du comportement réel.

Pour le Re-ID (VeRi-776, AIC Track 2) : utiliser les découpages OFFICIELS (train / requêtes / galerie),
ne pas en inventer.

Les fichiers produits vont dans splits/ et sont VERSIONNÉS dans git : ce sont eux qui garantissent que tout le
monde évalue sur exactement les mêmes données.
"""
from pathlib import Path


def make_sequence_split(sequences: list[str], val_ratio: float, test_ratio: float, seed: int) -> dict[str, list[str]]:
    """Répartit des NOMS DE SÉQUENCES en {"train": [...], "val": [...], "test": [...]}.

    Doit être déterministe pour une graine donnée, et ne jamais mettre une même séquence dans deux ensembles.
    """
    raise NotImplementedError


def save_split(split: dict[str, list[str]], out_dir: Path) -> None:
    """Écrit train.txt, val.txt, test.txt (un nom par ligne) dans out_dir."""
    raise NotImplementedError


def load_split(split_dir: Path) -> dict[str, list[str]]:
    """Relit les fichiers écrits par save_split."""
    raise NotImplementedError
