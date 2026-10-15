# Guide de l'équipe — phases 0 à 3

Ce dossier explique **quoi faire et pourquoi** pour chaque phase. Le code est écrit par l'équipe :
les modules du dossier `sentinel/` ne contiennent que des squelettes (docstrings + `NotImplementedError`)
qui décrivent ce qu'il faut écrire et les pièges à éviter.

| Phase | Guide | Branche git | Contenu |
|---|---|---|---|
| 0 | [00-demarrage.md](00-demarrage.md) | `phase-0` | environnement, conventions, structure, répartition |
| 1 | `01-phase1-donnees.md` | `phase-1` | datasets, conversion, splits, protocole d'évaluation |
| 2 | `02-phase2-detection-tracking.md` | `phase-2` | détection, suivi, benchmark mAP / latence |
| 3 | `03-phase3-reid.md` | `phase-3` | Re-ID véhicules, FAISS, règle de passages |

Les phases 4 (densité de foule), 5 (optimisation) et 6 (supervision) viendront ensuite, avec le même principe.

Source de vérité du projet : les rapports « État de l'art global », « État de l'art composants »,
« Architecture fonctionnelle » et « Architecture technique ». En cas de doute, c'est eux qui font foi.
