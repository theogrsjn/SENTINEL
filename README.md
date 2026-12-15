# Sentinel Vision

Détection et suivi en direct des **personnes** et des **véhicules** sur des flux de vidéosurveillance, avec
ré-identification d'un véhicule d'une caméra à l'autre et alertes pour l'opérateur.

Projet pluridisciplinaire ECE ING4, #PPE27-P-3422 — soutenance finale le 11 décembre 2026.
Équipe : Flavien, Julien, Loane, Lucas, Théo, Virgile.

## Le dépôt

```
notebooks/
  pipeline/        chaîne complète, à lancer dans l'ordre sur Google Colab (01 → 07)
  annotation/      ré-annotation du jeu D35 à la main, répartie entre les membres
  experiences/     essais d'entraînement et variantes comparées en cours de projet
sentinel_demo/     le logiciel SentinelVision 1.2.0 (Windows, PySide6) et son lanceur .exe
serveur_fichiers/  serveur nginx (Docker) qui met l'application, les modèles et les vidéos à disposition
```

## La chaîne, notebook par notebook

| Notebook | Rôle |
|---|---|
| `01_importer_datasets`, `01b_importer_nouveaux_datasets` | téléchargement des jeux publics (MOT17, MOT20, CityFlow, KITTI, BDD100K, DanceTrack, Synthehicle…) |
| `02_preparer_fusionner` | conversion au format YOLO, 2 classes (personne, véhicule), découpage par séquence et par caméra |
| `03_entrainement_yolo26s` | entraînement des détecteurs YOLO26 s / m / l / x en 1 280 px |
| `04_tracking` | comparaison des trackers (HOTA, IDF1) sur des séquences jamais vues ; TrackTrack retenu |
| `05_reid_vehicules`, `05b_reid_personnes` | ré-identification (ResNet-50) véhicules sur CityFlow, personnes sur Wildtrack |
| `06_mtmc_vehicules` | suivi multi-caméras des véhicules |
| `07_paquet_demo` | produit `sentinel_demo_pack_<date>.zip` : modèles, configurations, vidéos de démo |

Les notebooks d'`annotation/` ont servi à compléter les labels d'origine, incomplets (surtout les véhicules) :
c'est la ré-annotation qui a le plus fait progresser le détecteur (+0,17 de mAP50-95).

## Résultats principaux

Mesurés sur des données jamais vues à l'entraînement.

| Brique | Résultat |
|---|---|
| Détection, test de 1 229 images | mAP50-95 : s 0,566 · m 0,587 · **l 0,599** |
| Re-ID véhicules, caméras CityFlow jamais vues | Rank-1 54,7 % · mAP 37,7 |
| Re-ID personnes, Wildtrack (7 caméras) | Rank-1 68,4 % · mAP 37,9 |
| Multi-caméras véhicules | IDF1 23,5 (20,6 sans Re-ID) |
| Logiciel, RTX 4050 Laptop | latence p95 338 ms (rue) / 373 ms (gare) ; 1 h sans plantage |

## Utiliser le logiciel

**Utilisateur :** lancer `SentinelVision.exe` (le lanceur, environ 10 Mo). Il crée `C:\SentinelVision`, télécharge
l'application et les modèles depuis `https://sentinnel.corextension.fr`, puis démarre. Les vidéos de démo sont
téléchargées seulement quand on lance la démo.

**Développement :** voir [sentinel_demo/README.md](sentinel_demo/README.md). En résumé :

```powershell
powershell -ExecutionPolicy Bypass -File .\sentinel_demo\lancer.ps1
```

Ce script installe l'environnement (`sentinel_demo\.venv`, PyTorch CUDA si possible) au premier lancement, puis
démarre le logiciel.

**Construire et publier :**

```powershell
powershell -ExecutionPolicy Bypass -File .\sentinel_demo\construire_exe.ps1 -Publier
```

`-Lanceur` construit seulement le lanceur. Le déploiement du serveur est décrit dans
[serveur_fichiers/README.md](serveur_fichiers/README.md).

## Ce qui n'est pas versionné

Le paquet de modèles (`sentinel_demo_pack_*.zip`, environ 300 Mo), les exécutables construits (`sentinel_demo/dist/`)
et le contenu servi (`serveur_fichiers/donnees/`) sont produits par les notebooks et les scripts ci-dessus.
