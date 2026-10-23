"""Tests des métriques Re-ID et de l'index — à écrire par le TESTEUR (SF1.4 / SF1.5 : testeur V).

Fabriquez de très petits exemples dont vous connaissez le résultat À LA MAIN (3 requêtes, 5 images en galerie,
vecteurs de dimension 2 ou 3). Pas de GPU, pas de vrais datasets.
"""
import pytest

A_ECRIRE = pytest.mark.skip(reason="à écrire par le testeur")


@A_ECRIRE
def test_rank1_parfait():
    """Si le plus proche voisin de chaque requête est toujours le bon véhicule, Rank-1 = 1.0 et mAP = 1.0."""


@A_ECRIRE
def test_exclusion_meme_camera():
    """Une image du même véhicule vue par la même caméra que la requête ne compte pas dans la galerie."""


@A_ECRIRE
def test_map_connue():
    """Un classement dont la précision moyenne se calcule à la main donne la bonne mAP."""


@A_ECRIRE
def test_index_retrouve_le_plus_proche():
    """Après ajout de quelques vecteurs normalisés, la recherche renvoie en premier le vecteur identique à la requête."""


@A_ECRIRE
def test_index_vide():
    """Chercher dans un index vide ne plante pas et renvoie une liste vide."""


@A_ECRIRE
def test_agregation_de_piste_normalisee():
    """Le vecteur agrégé d'une piste est de longueur 1."""
