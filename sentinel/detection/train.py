"""Entraînement d'un détecteur à partir d'une configuration.

À FAIRE : train_detector(model_name, data_yaml, cfg) qui
- fixe la graine (sentinel.utils.seed),
- instancie le bon modèle (YOLO26 ou RT-DETR, voir la documentation Ultralytics),
- lance l'entraînement avec les paramètres de configs/detection.yaml,
- renvoie le chemin des meilleurs poids.

POURQUOI tout passer par la config : deux modèles comparés ne doivent différer que par la variable testée.
Sauvegardez la config exacte à côté des poids pour pouvoir refaire l'expérience.
"""
from pathlib import Path


def train_detector(model_name: str, data_yaml: Path, cfg: dict) -> Path:
    raise NotImplementedError
