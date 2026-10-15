"""Tests de la phase 2 — à écrire par le TESTEUR (SF1.3 : testeur T), sans lire l'implémentation.

Ces tests ne doivent pas avoir besoin du GPU ni de vrais modèles : testez les fonctions de formatage
avec des valeurs fabriquées.
"""
import pytest

A_ECRIRE = pytest.mark.skip(reason="à écrire par le testeur")


@A_ECRIRE
def test_ligne_mot_a_dix_champs():
    """Une ligne MOT produite contient exactement 10 champs séparés par des virgules."""


@A_ECRIRE
def test_indice_image_commence_a_un():
    """L'image d'indice 0 en interne est écrite avec le numéro 1 dans le fichier."""


@A_ECRIRE
def test_conversion_coins_vers_largeur_hauteur():
    """Une boîte (x1, y1, x2, y2) connue donne les bons (x, y, largeur, hauteur), pas le centre."""


@A_ECRIRE
def test_boite_en_pixels_pas_normalisee():
    """Les valeurs écrites sont en pixels, pas comprises entre 0 et 1."""
