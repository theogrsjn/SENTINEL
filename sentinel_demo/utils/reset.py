"""Réinitialisation d'usine : suppression de toutes les données produites par le logiciel.

Seuls les éléments créés par Sentinel Vision sont supprimés (jamais le reste d'un dossier choisi par
l'utilisateur). Le paquet de modèles décompressé (dossier « packs ») est conservé : ce n'est pas une donnée
collectée, et il évite de redécompresser le zip au prochain lancement.
"""
from __future__ import annotations

import gc
import shutil
import time
from pathlib import Path

ELEMENTS = ["sentinel.db", "sentinel.db-wal", "sentinel.db-shm", "media", "captures", "enregistrements", "fonds",
            "logs", "zones.json", "settings.json", "mise_en_relief.json"]


def wipe(data_dirs: list[Path]) -> list[str]:
    """Supprime les données de chaque dossier ; renvoie la liste des éléments qui n'ont pas pu l'être."""
    gc.collect()                              # libère les derniers fichiers encore ouverts (Windows)
    erreurs: list[str] = []
    vus = set()
    for d in data_dirs:
        d = Path(d).resolve()
        if d in vus or not d.exists():
            continue
        vus.add(d)
        for nom in ELEMENTS:
            p = d / nom
            for essai in range(6):
                try:
                    if p.is_dir():
                        shutil.rmtree(p)
                    elif p.exists():
                        p.unlink()
                    break
                except FileNotFoundError:
                    break
                except OSError as e:
                    if essai == 5:
                        erreurs.append(f"{p} : {e}")
                    else:
                        time.sleep(0.3)
    return erreurs
