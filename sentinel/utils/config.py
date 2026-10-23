"""Chargement des fichiers de configuration YAML.

À FAIRE (à écrire vous-mêmes) :
- load_config(name) : lit configs/<name>.yaml et renvoie un dict.
- surcharger data_root par la variable d'environnement SENTINEL_DATA si elle existe.

POURQUOI : aucun chemin ni hyperparamètre ne doit être écrit « en dur » dans le code.
Chaque expérience doit pouvoir être relancée à l'identique à partir de sa config.
"""


def load_config(name: str) -> dict:
    raise NotImplementedError
