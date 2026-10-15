"""Benchmark de latence des détecteurs.

À FAIRE : benchmark_detector(weights, images, imgsz, n_warmup, n_runs) -> dict avec p50 et p95 pour
le prétraitement, l'inférence et le post-traitement, séparément (Ultralytics expose déjà ces trois durées
par résultat), plus le total et le FPS déduit.

POURQUOI : la contrainte du projet est « moins de 100 ms par image ». Il faut donc une mesure fiable :
warm-up, synchronisation GPU, p50 et p95, même GPU et même taille de lot (1) pour tous les modèles.
Reprenez sentinel/utils/timing.py.
"""
from pathlib import Path


def benchmark_detector(weights: str | Path, images: list[Path], imgsz: int, n_warmup: int, n_runs: int) -> dict:
    raise NotImplementedError
