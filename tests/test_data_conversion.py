"""Tests de la phase 1 — à écrire par le TESTEUR, sans lire l'implémentation (voir les docstrings).

Chaque test ci-dessous décrit le comportement attendu. Retirez le marqueur `skip` quand vous l'écrivez.
Astuce : fabriquez de petites données fictives dans un dossier temporaire (fixture tmp_path de pytest),
sans dépendre des vrais datasets ni du GPU.
"""
import pytest

A_ECRIRE = pytest.mark.skip(reason="à écrire par le testeur")


@A_ECRIRE
def test_boite_conversion_connue():
    """Une boîte dont on connaît le résultat à la main (ex. image 1000x500) donne les bons (cx, cy, w, h)."""


@A_ECRIRE
def test_valeurs_normalisees():
    """Toutes les valeurs produites sont comprises entre 0 et 1, y compris pour une boîte qui dépasse de l'image."""


@A_ECRIRE
def test_boite_de_taille_nulle_ecartee():
    """Une boîte de largeur ou de hauteur nulle n'apparaît pas dans les fichiers produits."""


@A_ECRIRE
def test_un_fichier_par_image():
    """Après conversion d'une séquence, il y a autant de .txt que d'images (vide si aucun objet)."""


@A_ECRIRE
def test_split_sans_fuite():
    """Aucune séquence n'apparaît dans deux ensembles (train, val, test) à la fois."""


@A_ECRIRE
def test_split_deterministe():
    """Deux appels avec la même graine donnent exactement le même découpage."""
