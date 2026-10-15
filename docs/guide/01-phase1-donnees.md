# Phase 1 — Données, annotation et benchmarking

## Objectif
Avoir des jeux de données **propres, convertis, découpés une fois pour toutes**, et un **protocole d'évaluation figé**.
Tout le reste du projet (détection, suivi, Re-ID) se mesure sur ce socle : si les données ou les splits
changent après coup, tous les résultats deviennent incomparables.

Responsables (voir `00-demarrage.md`) : import des datasets SF4.2 = F (testeur V) ; dataset annoté SF3.1 = J (testeur V).

## 1. Demander les accès — à faire en premier
- **CityFlow / AIC City Challenge** : inscription et acceptation de licence sur aicitychallenge.org.
- **VeRi-776** : disponible sur demande aux auteurs.
- **MOT17, MOT20** : téléchargement direct sur motchallenge.net.

**Pourquoi** : les délais de réponse sont imprévisibles (jusqu'à plusieurs semaines) et tout le Re-ID en dépend.
Pendant l'attente, travaillez sur MOT17 / MOT20, déjà disponibles.

Pour les phases 0 à 3, vous n'avez pas besoin de JHU-CROWD++, UCF-QNRF ni d'AIC Track 4 : ils servent aux phases suivantes.

## 2. Ce que contiennent les datasets (chiffres de vos rapports)
| Dataset | Contenu | Servira à |
|---|---|---|
| CityFlow | 46 caméras, 16 intersections, 313 931 boîtes, 880 identités, ≥ 960p, ~10 FPS | détection véhicules, Re-ID |
| VeRi-776 | 49 357 images, 776 identités, 20 caméras. Train : 576 id / 37 778 img. Test : 200 id / 11 579 img. Requêtes : 1 678 | entraînement et évaluation Re-ID |
| AIC-City Track 2 | 85 058 images de véhicules. Train : 440 id / 52 717 img. Test : 440 autres id / 31 238 img | benchmark Re-ID |
| MOT17 | 7 séquences de piétons | benchmark de suivi |
| MOT20 | 8 séquences très denses (jusqu'à 246 piétons par image) | suivi en scène dense |

**Piège MOT17** : chaque séquence existe en 3 versions (DPM, FRCNN, SDP) qui partagent **les mêmes images et la même
vérité terrain** (seules les détections publiques diffèrent). Ne gardez qu'une version pour ne pas compter les
images trois fois.

## 3. Quoi coder (dans `sentinel/data/`)

### 3.1 Conversion des annotations → format YOLO
Fichier : `sentinel/data/mot_to_yolo.py`.
- Le format MOT stocke une ligne par objet et par image : numéro d'image, identifiant, boîte (x, y, largeur,
  hauteur en pixels), puis des champs de confiance / classe / visibilité.
- Le format YOLO attend un fichier `.txt` **par image**, avec une ligne par objet : `classe cx cy w h`, valeurs
  **normalisées entre 0 et 1** par la taille de l'image.
- La taille de l'image se lit dans `seqinfo.ini` (MOT) — ne la devinez pas.
- Ouvrez d'abord un fichier de vérité terrain à la main : le format exact de CityFlow doit être **vérifié**
  sur vos fichiers, pas supposé.

**Pourquoi** : Ultralytics (YOLO26 et RT-DETR) s'entraîne directement sur ce format. Une conversion fausse
(boîtes décalées, classes inversées) donne un modèle faux sans aucune erreur visible.

À décider ensemble et à écrire dans `configs/data.yaml` :
- **Quelles classes** : piétons (MOT) et véhicules. Les classes COCO sont `person` = 0, `car` = 2, `bus` = 5,
  `truck` = 7 ; votre `test.py` utilise `classes=[0, 2]`. Fusionner voiture / bus / camion en une seule classe
  « véhicule » ou non : à trancher, et à justifier.
- **Que faire des annotations marquées « ignorées » ou très occultées** (champs de confiance et visibilité de MOT).

### 3.2 Découpage train / val / test
Fichier : `sentinel/data/splits.py`.
- Découper **par séquence ou par caméra**, jamais image par image.
- Écrire le résultat dans `splits/*.txt` (une ligne par séquence ou par image) et **versionner ces fichiers**.
- Pour le Re-ID (VeRi-776, AIC Track 2), **utiliser les découpages officiels** (train / requêtes / galerie).

**Pourquoi** : deux images consécutives d'une vidéo sont presque identiques. Si l'une est en train et l'autre
en test, la mAP est artificiellement excellente (fuite de données) et ne reflète rien du comportement réel.

### 3.3 Vérification visuelle
Fichier : `sentinel/data/sanity.py`.
- Dessiner les boîtes sur une vingtaine d'images tirées au hasard et les regarder.
- Compter les images sans objet, les boîtes hors image ou de taille nulle, le nombre d'objets par classe.

**Pourquoi** : c'est la seule façon de détecter une erreur de conversion avant d'avoir gaspillé des heures de GPU.

## 4. Protocole d'évaluation — à figer maintenant
D'après l'architecture technique :

| Fonction | Métriques |
|---|---|
| Détection | mAP@50, mAP@50:95, précision / rappel par classe, FPS, latence par image |
| Suivi | MOTA, IDF1, HOTA, changements d'identité, FPS |
| Re-ID | Rank-1, mAP Re-ID, distance cosinus |

À écrire noir sur blanc (dans `configs/data.yaml` ou un court document) : seuils de confiance utilisés pour
l'évaluation, résolution d'entrée, matériel et précision numérique de référence.
Et un point important : **la mAP de détection et la mAP Re-ID n'ont rien à voir** (boîtes contre classement
d'une galerie d'identités) — ne jamais les mélanger dans un même tableau.

Fichier : `sentinel/eval/results.py` — une fonction qui ajoute **une ligne** à un CSV dans `experiments/results/`.

## 5. Annotation (CVAT / Label Studio) — optionnel
Utile seulement si vous avez **vos propres vidéos** (vraies caméras ou vidéos générées par IA, voir la visio
du 8 octobre). Annoter 100 à 200 images suffit pour mesurer l'**écart de domaine** entre les datasets publics et
votre cas réel. N'y consacrez du temps qu'une fois le reste en place.

## 6. Tests (testeur, sans lire l'implémentation)
Voir `tests/test_data_conversion.py` : conversion d'une boîte, bornes entre 0 et 1, un fichier par image,
absence de fuite entre train et test.

## 7. Critères de fin de phase
- [ ] Accès demandés (CityFlow, VeRi-776, AIC Track 2) et état noté.
- [ ] MOT17 et MOT20 convertis en YOLO, vérifiés visuellement.
- [ ] `splits/` versionné, découpage par séquence.
- [ ] Protocole d'évaluation écrit et figé.
- [ ] Format de la vérité terrain de CityFlow identifié et documenté.
- [ ] Tests de conversion qui passent.
