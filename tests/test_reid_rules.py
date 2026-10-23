"""Tests de la règle « N passages en T minutes » — à écrire par le TESTEUR (SF1.5 : testeur V).

Ils n'ont besoin ni de GPU ni de vidéo : seulement de listes d'horodatages en secondes.
Les cas ci-dessous décrivent le comportement attendu ; les ambiguïtés (le passage en cours compte-t-il ?)
doivent être levées en lisant la docstring de sentinel/reid/rules.py ou en demandant au responsable.
"""
import pytest

A_ECRIRE = pytest.mark.skip(reason="à écrire par le testeur")


@A_ECRIRE
def test_trois_passages_en_vingt_minutes_declenche():
    """Trois passages sur 20 minutes avec une règle « 3 en 30 minutes » : alerte."""


@A_ECRIRE
def test_trois_passages_en_quarante_minutes_ne_declenche_pas():
    """Trois passages étalés sur 40 minutes avec la même règle : pas d'alerte."""


@A_ECRIRE
def test_deux_passages_ne_declenchent_pas():
    """Moins de passages que le minimum demandé : pas d'alerte."""


@A_ECRIRE
def test_passages_en_desordre():
    """La même liste mélangée donne le même résultat."""


@A_ECRIRE
def test_liste_vide():
    """Aucun passage : pas d'alerte, et pas d'exception."""
