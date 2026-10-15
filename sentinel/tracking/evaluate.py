"""Évaluation du suivi avec TrackEval.

À FAIRE : evaluate_tracking(gt_dir, results_dir, sequences) -> dict avec HOTA, IDF1, MOTA et nombre de
changements d'identité. Installation : voir requirements.txt (dépôt GitHub TrackEval).

POURQUOI TrackEval : c'est l'implémentation de référence ; les métriques MOT se calculent mal à la main
(appariement optimal des identités sur toute la séquence).

RAPPEL : vous évaluez avec VOTRE détecteur, donc vos chiffres ne sont pas comparables à ceux des articles.
Comparez uniquement vos propres lignes entre elles (même détecteur, mêmes séquences de validation).
"""
from pathlib import Path


def evaluate_tracking(gt_dir: Path, results_dir: Path, sequences: list[str]) -> dict:
    raise NotImplementedError
