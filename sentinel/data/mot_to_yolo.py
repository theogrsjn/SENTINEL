"""Conversion d'annotations MOT (MOT17, MOT20, vérité terrain CityFlow) vers le format YOLO.

Responsable : voir docs/guide/00-demarrage.md (SF4.2 / SF3.1).

FORMAT SOURCE (MOT) : une ligne par objet et par image dans gt/gt.txt ;
  numéro d'image, identifiant, x, y, largeur, hauteur (pixels), puis des champs de confiance / classe / visibilité.
  -> OUVREZ UN FICHIER À LA MAIN avant de coder. Pour CityFlow, vérifiez le format exact sur vos fichiers.

FORMAT CIBLE (YOLO) : un fichier .txt par image, une ligne par objet : "classe cx cy w h",
  coordonnées du CENTRE et tailles NORMALISÉES entre 0 et 1 par la taille de l'image.

POURQUOI : Ultralytics s'entraîne directement sur ce format. Une conversion fausse donne un modèle faux
sans la moindre erreur visible.
"""
from pathlib import Path


def read_image_size(seq_dir: Path) -> tuple[int, int]:
    """Lit (largeur, hauteur) dans seqinfo.ini. Ne jamais les deviner.

    Rappel : le fichier seqinfo.ini des séquences MOT contient imWidth et imHeight.
    """
    raise NotImplementedError


def mot_box_to_yolo(x: float, y: float, w: float, h: float, img_w: int, img_h: int) -> tuple[float, float, float, float]:
    """Convertit une boîte MOT (coin haut-gauche, pixels) en (cx, cy, w, h) normalisés.

    Points d'attention :
    - le résultat doit rester dans [0, 1] : que faire d'une boîte qui dépasse de l'image ? (la recadrer ? l'ignorer ?)
    - une boîte de largeur ou hauteur nulle doit être écartée.
    """
    raise NotImplementedError


def convert_sequence(seq_dir: Path, out_dir: Path, class_map: dict[int, int]) -> int:
    """Convertit toute une séquence : écrit un .txt par image dans out_dir et renvoie le nombre d'objets écrits.

    À décider (dans configs/data.yaml) :
    - quelles classes MOT garder et vers quel numéro YOLO (class_map) ;
    - que faire des annotations marquées « ignorées » ou très occultées.
    Pensez à écrire un fichier .txt VIDE pour une image sans objet (c'est un exemple négatif valide).
    """
    raise NotImplementedError
