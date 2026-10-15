"""Évaluation d'un détecteur sur un split donné.

À FAIRE : evaluate_detector(weights, data_yaml, split, imgsz) -> dict contenant au minimum
mAP@50, mAP@50:95, précision, rappel (globaux ET par classe).

POURQUOI par classe : le point faible attendu de YOLO26s est le petit véhicule ; une bonne mAP globale peut
cacher une classe qui s'effondre. Une classe faible se règle ensuite par un seuil de confiance propre à la classe.
Évaluez aussi le modèle PRÉ-ENTRAÎNÉ sans fine-tuning : c'est votre ligne de référence.
"""
from pathlib import Path


def evaluate_detector(weights: str | Path, data_yaml: Path, split: str, imgsz: int) -> dict:
    raise NotImplementedError
