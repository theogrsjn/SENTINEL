"""Extraction d'embeddings de véhicules (SF1.4).

À FAIRE :
- build_embedder(cfg) : construit le modèle (OSNet via torchreid) en mode évaluation, sur GPU si disponible.
- extract_embeddings(model, image_paths, batch_size) : renvoie un tableau (N, dim) d'embeddings NORMALISÉS (longueur 1).

POURQUOI normaliser ici : la similarité cosinus devient alors un produit scalaire, ce qu'utilise l'index FAISS.
Oublier la normalisation est l'erreur la plus fréquente et ne produit aucune erreur visible, juste de mauvais résultats.

POINTS D'ATTENTION :
- mode évaluation (pas de dropout, normalisation de lot figée) et pas de calcul de gradient ;
- prétraitement identique à celui de l'entraînement (taille, moyenne et écart-type de normalisation) ;
- traiter par lots pour ne pas saturer la mémoire du GPU.
"""
from pathlib import Path


def build_embedder(cfg: dict):
    raise NotImplementedError


def extract_embeddings(model, image_paths: list[Path], batch_size: int = 64):
    raise NotImplementedError
