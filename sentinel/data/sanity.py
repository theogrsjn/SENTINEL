"""Vérification visuelle et statistique d'un dataset converti.

POURQUOI : c'est la seule façon de repérer une erreur de conversion avant d'avoir gaspillé des heures de GPU.
À faire systématiquement après chaque conversion.
"""
from pathlib import Path


def draw_random_samples(images_dir: Path, labels_dir: Path, out_dir: Path, n: int = 20, seed: int = 42) -> None:
    """Dessine les boîtes sur n images tirées au hasard et les enregistre dans out_dir.

    Regardez-les vraiment : boîtes décalées, inversées ou hors sujet = erreur de conversion.
    """
    raise NotImplementedError


def dataset_stats(labels_dir: Path) -> dict:
    """Renvoie des statistiques de contrôle :
    - nombre d'images et nombre d'images sans objet ;
    - nombre d'objets par classe ;
    - nombre de boîtes invalides (valeurs hors [0, 1], largeur ou hauteur nulle) ;
    - distribution des tailles de boîtes (les petits objets sont le point faible annoncé de YOLO26s).
    """
    raise NotImplementedError
