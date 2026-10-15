# Phase 2 — Détection et suivi (baseline)

## Objectif
1. Mesurer plusieurs détecteurs (YOLO26 n / s / m et RT-DETR) **dans les mêmes conditions** et en tirer une courbe
   **précision / latence**.
2. Brancher un tracker sur la sortie du meilleur détecteur et mesurer la qualité du suivi.

C'est le cœur de la problématique du projet : *quel niveau de complexité apporte le meilleur compromis entre
précision et temps réel ?* Le but n'est pas d'avoir « le plus gros mAP » mais de **justifier un choix avec des chiffres**.

Responsables (voir `00-demarrage.md`) : détection véhicules SF1.1 = J (testeur T) ; détection personnes SF1.2 = F
(testeur V) ; suivi SF1.3 = LU (testeur T).

## 1. Détection

### 1.1 Commencer par mesurer le modèle pré-entraîné, sans entraîner
Les modèles COCO détectent déjà personnes et voitures. Évaluez-les **tels quels** sur votre split de validation
avant tout entraînement.
**Pourquoi** : le fine-tuning ne se justifie que s'il apporte un gain **mesuré** sur votre domaine (vue plongeante,
basse résolution, nuit). Sans cette référence, vous ne saurez pas si votre entraînement a servi à quelque chose.

### 1.2 Entraîner ensuite (fine-tuning)
Avec Ultralytics, repérez dans la documentation :
- `YOLO("yolo26s.pt")` puis `model.train(...)` pour l'entraînement ;
- `model.val(...)` pour l'évaluation : il donne mAP@50, mAP@50:95, précision, rappel, et **les valeurs par classe** ;
- `RTDETR(...)` pour le détecteur Transformer.
Il faut aussi un petit fichier `data.yaml` (chemins train / val, noms des classes) que **votre code doit générer**
à partir de `configs/data.yaml` et des `splits/` (`sentinel/detection/dataset_yaml.py`).

À fixer dans `configs/detection.yaml` et **ne plus toucher entre deux modèles comparés** : graine, nombre d'époques,
taille de lot, résolution, augmentations.
**Pourquoi** : si deux modèles diffèrent par autre chose que leur taille, la comparaison ne prouve rien.

Pièges concrets (RTX 3060, 12 Go, Windows) :
- Mémoire GPU : réduire la taille de lot plutôt que la résolution quand la mémoire sature.
- Windows : le chargement des données en parallèle (`workers`) peut bloquer ou planter ; commencer avec une
  valeur faible (0 ou 2) et augmenter ensuite.
- Sauvegarder la config exacte et la graine avec chaque entraînement (dossier `runs/`, ignoré par git).

### 1.3 Les expériences à mener (une variable à la fois)
| Expérience | Ce qui varie | À mesurer |
|---|---|---|
| E1 | taille : n / s / m | mAP@50, mAP@50:95, latence |
| E2 | résolution d'entrée : 320 / 640 / 960 / 1280 | mAP (notamment petits objets), latence |
| E3 | architecture : YOLO26 vs RT-DETR | mAP, latence |
Repères officiels à 640 px, GPU T4 + TensorRT : YOLO26n / s / m = 40,9 / 48,6 / 53,1 mAP@50:95 et 1,7 / 2,5 / 4,7 ms.
**Ce sont des repères, pas vos résultats** : le but est de les re-mesurer sur votre matériel et vos données.

### 1.4 Mesurer la latence correctement
Fichier : `sentinel/detection/benchmark.py` (s'appuie sur `sentinel/utils/timing.py`).
- Warm-up avant de mesurer, puis **p50 et p95** (pas la moyenne).
- Séparer prétraitement / inférence / post-traitement. Ultralytics fournit déjà ces trois durées dans chaque
  résultat (c'est ce que `test.py` affiche avec `r.speed`).
- Même GPU, même taille de lot (1 en temps réel), même précision numérique pour tous les modèles.
**Pourquoi** : la contrainte du projet est « moins de 100 ms par image ». Une mesure bruitée ou sans warm-up ne permet
pas de savoir si elle est tenue.

### 1.5 Regarder les résultats par classe
Le point faible annoncé de YOLO26s : les **petits véhicules**. Regardez la mAP **par classe** et par taille de boîte,
pas seulement la mAP globale.

## 2. Suivi multi-objets

### 2.1 Ce qu'il faut comprendre
Un tracker prend les détections image par image et leur attribue un **identifiant stable** dans le temps.
- **ByteTrack** : mouvement + recouvrement des boîtes (IoU), sans modèle d'apparence. Rapide : c'est votre référence.
- **BoT-SORT** : ajoute la compensation du mouvement de la caméra et, en option, l'apparence. Plus robuste aux
  occlusions, plus lent : c'est votre cible.

Dans Ultralytics, ils s'utilisent via `model.track(..., tracker="bytetrack.yaml" | "botsort.yaml")` (déjà essayé dans
`test.py`). Lisez les fichiers de configuration des trackers : leurs seuils (`track_high_thresh`, `track_low_thresh`,
`new_track_thresh`, `track_buffer`, `match_thresh`) pilotent directement le nombre de changements d'identité.

### 2.2 Évaluer avec TrackEval (MOTA, IDF1, HOTA)
Les métriques ne se calculent pas à la main : utilisez **TrackEval**. Il attend vos résultats **au format MOT
Challenge**, un fichier par séquence, une ligne par objet suivi :
`image, identifiant, x, y, largeur, hauteur, confiance, -1, -1, -1`.
Votre code doit donc **écrire ce fichier** (`sentinel/tracking/run_tracker.py`).
Pièges : les numéros d'image commencent à **1** (pas 0) ; la boîte est donnée par son coin haut-gauche en pixels (et
non en valeurs normalisées).

### 2.3 Comparer équitablement
- **Même détecteur** pour tous les trackers.
- Évaluer sur les séquences de **validation** uniquement (celles de `splits/`).
- Vous utilisez **votre propre détecteur** : vos chiffres ne sont **pas comparables** à ceux publiés dans les articles
  (qui utilisent d'autres détections). Ne comparez que vos propres lignes entre elles.
- MOT17 comporte des caméras en mouvement, d'où le gain attendu de BoT-SORT ; en caméra fixe (votre cas réel) il peut
  être plus faible. Notez-le dans vos conclusions.
- MOT20 sert à tester la robustesse en scène dense.

À mesurer : HOTA, IDF1, MOTA, **nombre de changements d'identité**, FPS (pipeline complet : détection + suivi).

## 3. Quoi coder
| Fichier | Rôle |
|---|---|
| `sentinel/detection/dataset_yaml.py` | générer le `data.yaml` d'Ultralytics depuis la config et les splits |
| `sentinel/detection/train.py` | lancer un entraînement depuis une config |
| `sentinel/detection/evaluate.py` | évaluer un modèle et renvoyer les métriques globales et par classe |
| `sentinel/detection/benchmark.py` | mesurer la latence (p50 / p95, par étage) |
| `sentinel/tracking/run_tracker.py` | exécuter un tracker et écrire les fichiers au format MOT |
| `sentinel/tracking/evaluate.py` | appeler TrackEval et récupérer HOTA / IDF1 / MOTA |
Les scripts `scripts/03_…` à `06_…` ne font qu'appeler ces fonctions. Chaque résultat est ajouté au CSV
(`sentinel/eval/results.py`).

## 4. Critères de fin de phase
- [ ] Modèles pré-entraînés évalués (référence sans fine-tuning).
- [ ] E1, E2, E3 faits, résultats dans `experiments/results/`.
- [ ] Courbe mAP / latence tracée ; détecteur retenu et **justifié**.
- [ ] ByteTrack et BoT-SORT comparés avec HOTA / IDF1 / MOTA.
- [ ] Tests du format de sortie des trackers qui passent.
- [ ] Constats rédigés (qu'est-ce qui a surpris ? ce que le fine-tuning a changé ou non).
