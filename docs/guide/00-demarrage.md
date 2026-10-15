# Phase 0 — Démarrage

## Objectif
Que chaque membre ait le même environnement, les mêmes conventions et sache où écrire son code.

## 1. Environnement
- **Python 3.12** (fichier `.python-version`), dans un environnement virtuel `.venv` (déjà ignoré par git).
- **PyTorch avec CUDA** à installer *avant* `requirements.txt`, avec la commande donnée sur pytorch.org
  pour votre version de CUDA. Vérification : `torch.cuda.is_available()` doit renvoyer `True` (GPU RTX 3060).
- Ensuite : `pip install -r requirements.txt`.
- Vérifier la chaîne complète avec `test.py` (YOLO26s + ByteTrack sur MOT20) : c'est votre premier test de fumée.

**Pourquoi** : sans CUDA, tout tourne sur CPU et toutes les mesures de latence du projet sont fausses.

## 2. Conventions de travail
- **Une branche par phase** (`phase-0`, `phase-1`, …) et, si besoin, une sous-branche par personne
  (`phase-2/detection-julien`). On fusionne dans `main` seulement quand la phase est validée en équipe.
- **Aucun chemin ni hyperparamètre en dur** : tout passe par `configs/*.yaml` (voir `sentinel/utils/config.py`).
  *Pourquoi* : `test.py` contient aujourd'hui un chemin `Z:/...` écrit en dur ; il ne marche que sur une machine.
- **Graine fixée** (`seed: 42`) pour toutes les expériences.
- **Jamais de dataset ni de poids dans git** (`data/`, `*.pt`, `runs/` sont ignorés). Les datasets sont sur le
  disque partagé (`configs/paths.yaml`). En revanche, les **listes de split** (`splits/`) et les **CSV de
  résultats** (`experiments/results/`) sont versionnés : ce sont eux qui rendent les résultats reproductibles.
- **Tout résultat = une ligne dans un CSV** (modèle, config, dataset, métrique, date), jamais seulement un
  chiffre dans un message. C'est ce qui alimentera le front de Pareto mAP / latence de la phase 5.

## 3. Structure du dépôt
```
configs/        paramètres (chemins, données, détection, suivi, Re-ID)
sentinel/       code de l'équipe
  data/         conversion et découpage des datasets          (phase 1)
  detection/    entraînement et évaluation des détecteurs      (phase 2)
  tracking/     suivi multi-objets                              (phase 2)
  reid/         embeddings, index FAISS, règle de passages      (phase 3)
  eval/         métriques et protocole commun                   (phases 1 à 3)
  utils/        config, graine, chronométrage
scripts/        points d'entrée en ligne de commande (un script = une étape)
splits/         listes train / val / test (versionnées)
experiments/    résultats (CSV versionnés, poids ignorés)
notebooks/      explorations, jamais de logique réutilisable dedans
tests/          tests unitaires (chaque SF a un testeur différent du responsable)
docs/           guides et rapports
```
**Règle** : la logique vit dans `sentinel/`, les `scripts/` ne font qu'appeler cette logique. Les notebooks
servent à regarder, pas à produire.

## 4. Qui fait quoi (d'après l'architecture fonctionnelle)
Initiales : T Théo, J Julien, V Virgile, F Flavien, LU Lucas, LO Loane.

| Module | Service fonctionnel | Responsable | Testeur |
|---|---|---|---|
| `data/` (import des datasets) | SF4.2 | F | V |
| `data/` (dataset annoté) | SF3.1 | J | V |
| `detection/` véhicules | SF1.1 | J | T |
| `detection/` personnes | SF1.2 | F | V |
| `tracking/` | SF1.3 | LU | T |
| `reid/` embeddings | SF1.4 | J | V |
| `reid/` reconnaissance (FAISS + règle) | SF1.5 | T | V |

Le testeur écrit les tests de `tests/` correspondants **sans lire** l'implémentation : il teste le comportement
décrit dans la docstring.

## 5. Définition de « phase terminée »
1. Le code de la phase s'exécute de bout en bout depuis un script.
2. Les résultats sont dans `experiments/results/*.csv`.
3. Les tests de la phase passent (`pytest`).
4. Le guide de la phase est à jour (ce qui a changé, ce qu'on a appris).
5. Un autre membre a relu la branche → fusion dans `main`.
