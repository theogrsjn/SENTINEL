"""Génération du fichier data.yaml attendu par Ultralytics.

Ce fichier indique où sont les images d'entraînement et de validation et le nom des classes.
POURQUOI le générer par code et non à la main : il doit se déduire de configs/data.yaml et de splits/,
sinon un chemin ou un split modifié à la main ne laisse aucune trace.
"""
from pathlib import Path


def make_data_yaml(processed_dir: Path, split: dict[str, list[str]], class_names: list[str], out_path: Path) -> Path:
    """Écrit le data.yaml et renvoie son chemin.

    Point d'attention : Ultralytics accepte des dossiers OU des fichiers .txt listant des images.
    Choisissez la méthode qui permet d'exprimer un découpage PAR SÉQUENCE.
    """
    raise NotImplementedError
