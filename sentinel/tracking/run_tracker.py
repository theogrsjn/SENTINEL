"""Exécution d'un tracker sur une séquence et écriture au format MOT Challenge.

FORMAT DE SORTIE attendu par TrackEval, un fichier .txt par séquence, une ligne par objet suivi :
    image, identifiant, x, y, largeur, hauteur, confiance, -1, -1, -1
PIÈGES : les numéros d'image commencent à 1 (pas 0) ; x et y sont le coin HAUT-GAUCHE en pixels,
pas des valeurs normalisées ni le centre.

À FAIRE : run_tracking(...) qui lance le tracker (Ultralytics : model.track avec bytetrack ou botsort,
persist=True pour garder les identités entre images) et écrit ce fichier.

POURQUOI un fichier : c'est le seul moyen de calculer MOTA / IDF1 / HOTA avec TrackEval, et de pouvoir recalculer
les métriques plus tard sans refaire tourner le modèle.
"""
from pathlib import Path


def run_tracking(weights: str | Path, tracker: str, seq_dir: Path, out_txt: Path, classes: list[int]) -> None:
    raise NotImplementedError


def write_mot_line(frame_idx_from_0: int, track_id: int, x1: float, y1: float, x2: float, y2: float, conf: float) -> str:
    """Formate UNE ligne MOT à partir d'une boîte (x1, y1, x2, y2) : attention à la conversion
    en (x, y, largeur, hauteur) et au décalage de l'indice d'image."""
    raise NotImplementedError
