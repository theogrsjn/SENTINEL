# 🛰️ Sentinel Vision

> **Système intelligent de détection de situations anormales sur flux vidéo de surveillance**
> Projet pluridisciplinaire en équipe — Vision par ordinateur · Deep Learning · MLOps

---

## Sommaire

1. [Contexte](#1-contexte)
2. [Problématique](#2-problématique)
3. [Objectifs](#3-objectifs)
4. [Vue d'ensemble du système](#4-vue-densemble-du-système)
5. [Cahier des charges par phase](#5-cahier-des-charges-par-phase)
6. [Datasets](#6-datasets)
7. [Protocole d'évaluation](#7-protocole-dévaluation)
8. [Plan d'expériences](#8-plan-dexpériences)
9. [Points d'attention et risques](#9-points-dattention-et-risques)
10. [Organisation de l'équipe](#10-organisation-de-léquipe)
11. [Planning prévisionnel](#11-planning-prévisionnel)
12. [Structure du dépôt](#12-structure-du-dépôt)
13. [Stack technique](#13-stack-technique)
14. [Éthique et cadre légal](#14-éthique-et-cadre-légal)
15. [Questions ouvertes](#15-questions-ouvertes)
16. [Références](#16-références)

---

## 1. Contexte

Les systèmes de vidéosurveillance produisent des volumes de données massifs et continus. Leur analyse repose encore largement sur l'attention humaine d'opérateurs de sécurité : une ressource coûteuse, soumise à la fatigue, et donc peu fiable sur de longues périodes.

Automatiser la détection de situations potentiellement graves est un enjeu majeur de sécurité publique et industrielle :

- 🚗 **réapparition d'un même véhicule suspect** sur une ou plusieurs caméras ;
- 🚧 **franchissement répété d'un périmètre** ;
- 👥 **pic d'affluence anormal** dans une zone.

Le défi scientifique est **double** :

| Enjeu | Pourquoi |
|---|---|
| **Précision élevée** | Minimiser les faux positifs qui saturent les opérateurs et décrédibilisent le système. |
| **Latence faible** | Permettre une réaction en temps quasi réel. |

La métrique de référence du domaine est la **mAP** (*mean Average Precision*), qui intègre précision et rappel sur différents seuils de confiance.

**Pré-requis :** Python / PyTorch · YOLOv8 · DeepSORT / ByteTrack · métriques mAP / MOT
**Difficulté :** modérée

---

## 2. Problématique

> **Comment concevoir un pipeline de vision par ordinateur capable de détecter automatiquement des événements anormaux sur des flux vidéo de surveillance multi-caméras (réidentification de véhicules, pics d'affluence) en maximisant la mAP tout en restant opérationnel en temps réel, et comment arbitrer les compromis entre précision, rappel, vitesse d'inférence et complexité de déploiement ?**

Elle se décompose en trois sous-questions :

1. **Concevoir** — Quelle architecture de bout en bout, et quel modèle pour chaque brique (détection, tracking, Re-ID, densité, anomalies) ?
2. **Maximiser** — Quels leviers (données, augmentation, taille de modèle, résolution, ensembles) améliorent la mAP, et de combien ?
3. **Arbitrer** — Où se situe le **front de Pareto précision / latence**, et quel point de fonctionnement retenir pour un usage opérationnel ?

---

## 3. Objectifs

Concevoir et évaluer rigoureusement un système complet d'analyse vidéo intelligente couvrant :

- l'**ingénierie des données** (sélection, annotation, augmentation) ;
- la **détection et le tracking** multi-objets (véhicules, piétons) ;
- la **réidentification de véhicules** multi-caméras (Re-ID) ;
- le **comptage et l'estimation de densité** de foule, avec détection de pics ;
- l'**optimisation de l'inférence** (ONNX Runtime / TensorRT) ;
- une **interface de supervision** temps réel avec système d'alerte.

**Cible de performance :** < 100 ms par frame sur GPU.

---

## 4. Vue d'ensemble du système

Le projet regroupe **deux sous-systèmes d'analyse** qui partagent une infrastructure commune.

```
                        Flux vidéo (N caméras)
                                 │
              ┌──────────────────┴──────────────────┐
              ▼                                     ▼
   ┌─────────────────────┐              ┌─────────────────────┐
   │ A. VÉHICULES        │              │ B. FOULE            │
   │                     │              │                     │
   │ Détecteur           │              │ Modèle de densité   │
   │ (YOLO / RT-DETR)    │              │ (CSRNet / BL)       │
   │        │            │              │        │ toutes les │
   │        ▼            │              │        ▼ N secondes │
   │ Tracker             │              │ Série temporelle    │
   │ (ByteTrack/BoT-SORT)│              │ de comptage / zone  │
   │        │ tracklets  │              │        │            │
   │        ▼            │              │        ▼            │
   │ Encodeur Re-ID      │              │ Détecteur anomalie  │
   │ (OSNet / ResNet50)  │              │ (Z-score / CUSUM /  │
   │        │ embedding  │              │  Prophet / LSTM)    │
   │        ▼            │              │        │            │
   │ Index FAISS +       │              │        ▼            │
   │ règle de fréquence  │              │ Seuil dynamique     │
   └────────┬────────────┘              └────────┬────────────┘
            │  ALERTE véhicule                   │  ALERTE affluence
            └──────────────────┬─────────────────┘
                               ▼
              Bus d'événements (logs, images, CSV)
                               ▼
                 Tableau de bord de supervision
```

| | **A. Véhicules suspects** | **B. Pics d'affluence** |
|---|---|---|
| Question métier | « Ce véhicule est-il déjà passé plusieurs fois ? » | « L'affluence de cette zone est-elle anormale ? » |
| Métriques | mAP détection, MOTA / IDF1 / HOTA, Rank-1 / mAP Re-ID | MAE / MSE, précision / rappel des alertes |

**Socle commun :** optimisation de l'inférence, gestion des alertes, tableau de bord, protocole d'évaluation.

---

## 5. Cahier des charges par phase

### Phase 1 — Données, annotation et benchmarking

- **Recenser et sélectionner** les datasets publics de référence (voir [§6](#6-datasets)).
- **Annoter finement** d'éventuelles données propriétaires avec **CVAT** ou **Label Studio** : boîtes englobantes, identifiants de véhicules, zones d'intérêt.
- **Définir le protocole d'évaluation dès le départ** (voir [§7](#7-protocole-dévaluation)) :
  - mAP@50 et mAP@50:95 pour la détection ;
  - MOTA et IDF1 pour le tracking ;
  - MAE et MSE pour l'estimation de densité.

**Livrables :** inventaire des datasets (licences, tailles, splits), scripts de conversion de formats, document de protocole figé.

---

### Phase 2 — Détection et tracking d'objets (baseline)

- **Détection** des véhicules et des piétons : fine-tuning de **YOLOv8** ou **RT-DETR** sur les données annotées.
- **Association temporelle** : intégrer un tracker multi-objets pour garder des identités cohérentes d'une frame à l'autre.
  - *Classiques* : **DeepSORT**, **ByteTrack** (association apparence + IoU).
  - *Modernes* : **BoT-SORT**, **StrongSORT** (plus robustes aux occlusions).
- **Analyse des compromis** : plusieurs configurations (modèle nano vs large, différentes résolutions d'entrée) avec mesure du rapport **mAP / FPS** sur GPU.

**Livrables :** baselines reproductibles, tableau comparatif détecteurs × trackers, premières courbes mAP / latence.

---

### Phase 3 — Réidentification de véhicules multi-caméras (Re-ID)

**Problème central :** un même véhicule repasse dans le champ d'une ou plusieurs caméras à des instants différents. Il doit être reconnu malgré les changements de point de vue, d'éclairage et de distance.

**Extraction de descripteurs (embeddings)**
- Backbone **CNN** ou **Vision Transformer** pré-entraîné (ResNet50, OSNet, ViT).
- Fine-tuning sur **VeRi-776** ou **CityFlow** avec une perte métrique (**Triplet Loss** ou **ArcFace**).
- Sortie : un vecteur compact par détection de véhicule.

**Stratégie de comparaison**
- Base d'embeddings indexée (**FAISS** ou **ScaNN**) pour la recherche de similarité en temps réel.
- **Distance cosinus** entre l'embedding courant et les embeddings mémorisés.
- **Alerte** lorsqu'un véhicule déjà enregistré est réidentifié au-delà d'un seuil de fréquence configurable (ex. **3 passages en moins de 30 minutes**).

**Métriques :** Rank-1 Accuracy, mAP Re-ID (distincte de la mAP de détection).

**Livrables :** modèle Re-ID entraîné, module d'indexation, moteur de règles d'alerte, évaluation intra et inter-domaine.

---

### Phase 4 — Estimation de densité et pics d'affluence

**Problème :** la détection individuelle (YOLO) sature et perd en précision dès que la foule devient dense et que les occlusions se multiplient. Les méthodes par **carte de densité** sont nettement supérieures dans ces conditions.

**Estimation de carte de densité**
- Modèles encodeur-décodeur spécialisés : **CSRNet**, **MCNN**, **BL** (*Bayesian Loss*).
- Le modèle produit une carte de densité continue ; **la somme de la carte donne le nombre total de personnes** dans la zone.

**Détection des pics d'affluence**
- Série temporelle du comptage (une mesure toutes les N secondes).
- Détecteur d'anomalie : **Z-score glissant**, **CUSUM**, ou modèle de prévision (**Prophet** / **LSTM**).
- **Seuil d'alerte dynamique**, adapté à l'heure de la journée et au jour de la semaine.

**Livrables :** modèle de densité évalué, comparaison détection vs densité selon le niveau de foule, module d'anomalies avec seuils adaptatifs.

---

### Phase 5 — Optimisation des performances et arbitrage mAP / latence

**Axes d'optimisation à étudier systématiquement :**

| Axe d'optimisation | Gain attendu | Coût |
|---|---|---|
| Quantification INT8 (TensorRT) | ×2 à ×4 en vitesse | Légère perte de mAP (< 1–2 %) |
| Augmentation de données (Mosaic, MixUp) | +2 à +5 mAP | Temps d'entraînement |
| Modèle plus grand (YOLOv8-L vs nano) | +5 à +15 mAP | Latence ×3 à ×5 |
| Résolution d'entrée plus haute | +3 à +8 mAP | Latence quadratique |
| Ensemble de modèles | +2 à +4 mAP | Coût de calcul ×N |

- **Courbes précision-rappel par classe** pour repérer les catégories faibles et **ajuster les seuils de confiance classe par classe**.
- **Pipeline d'inférence optimisé** (ONNX Runtime ou TensorRT) pour vérifier la faisabilité d'un traitement proche du temps réel : **< 100 ms par frame sur GPU**.

**Livrables :** front de Pareto mAP / latence, profilage par étage du pipeline, modèles exportés (ONNX, TensorRT FP16 / INT8).

---

### Phase 6 — Interface de supervision et système d'alerte

**Tableau de bord web temps réel** (Streamlit ou Grafana) affichant :
- 🎥 le flux vidéo annoté (détections actives, identifiants de tracking) ;
- 📈 la courbe d'affluence par zone avec les alertes déclenchées ;
- 🚗 l'historique des véhicules réidentifiés (photos et horodatages).

**Système d'alerte configurable :**
- seuils et types d'événements paramétrables ;
- export des logs en **CSV** et des **images de détection**.

**Livrables :** application de démonstration, fichier de configuration des alertes, exports.

---

## 6. Datasets

### Véhicules

| Dataset | Contenu | Usage | Accès |
|---|---|---|---|
| **VeRi-776** | ~50 000 images, 776 véhicules, 20 caméras | Entraînement / évaluation Re-ID | Sur demande aux auteurs |
| **CityFlow** (AIC City Challenge) | Vidéos multi-caméras, multi-intersections | Re-ID et tracking multi-caméras | Inscription au challenge |
| **UA-DETRAC** | Vidéos de trafic annotées | Détection et tracking de véhicules | Public |

### Foules et piétons

| Dataset | Contenu | Usage | Accès |
|---|---|---|---|
| **ShanghaiTech** (A/B) | Images de foule annotées par points | Estimation de densité | Public |
| **UCF-QNRF** | ~1 500 images très denses | Estimation de densité | Public |
| **JHU-CROWD++** | ~4 300 images, conditions variées (météo, éclairage) | Estimation de densité | Public |
| **MOT17 / MOT20** | Séquences vidéo de piétons (MOT20 : très dense) | Tracking multi-objets | Public |
| **Mall / FDST** | Vidéos de foule avec comptage | Séries temporelles de comptage | Public |

> ⚠️ **Faire les demandes d'accès (CityFlow / AIC, VeRi-776) dès la première semaine** : les délais peuvent atteindre plusieurs semaines.

---

## 7. Protocole d'évaluation

### Métriques par brique

| Brique | Métriques | Outil |
|---|---|---|
| Détection | **mAP@50**, **mAP@50:95**, précision / rappel par classe | `ultralytics`, `pycocotools` |
| Tracking | **MOTA**, **IDF1**, **HOTA**, nombre d'ID switches | `TrackEval` |
| Re-ID | **Rank-1**, **Rank-5**, **mAP Re-ID** | `torchreid` / scripts maison |
| Densité | **MAE**, **MSE** (RMSE) | scripts maison |
| Anomalies | précision / rappel des alertes, délai de détection | scripts maison |
| Performance | latence **p50 / p95** par étage, FPS, mémoire GPU | profilage |

> **mAP de détection ≠ mAP Re-ID.** La première mesure la qualité des boîtes (IoU), la seconde la qualité du classement d'une galerie d'identités.

### Métriques au niveau événement

L'objectif opérationnel étant de **ne pas saturer les opérateurs**, le système est aussi évalué au niveau des **alertes** :

- **précision et rappel des alertes** (événements réels vs alertes levées) ;
- **fausses alertes par heure** de vidéo ;
- **délai de détection** (temps entre le début réel de l'événement et l'alerte).

### Bonnes pratiques de mesure

- Splits train / val / test **figés et versionnés** ; aucun réglage d'hyperparamètre sur le test.
- Latence mesurée **après warm-up**, en séparant prétraitement / inférence / post-traitement.
- Rapporter **p50 et p95** plutôt qu'une moyenne ; préciser matériel, batch size, précision numérique.
- Graines aléatoires fixées ; configurations de chaque expérience sauvegardées.

---

## 8. Plan d'expériences

| # | Expérience | Variable étudiée | Mesures |
|---|---|---|---|
| E1 | Taille du modèle | n / s / m / l / x | mAP@50, mAP@50:95, latence |
| E2 | Résolution d'entrée | 320 / 640 / 960 / 1280 | mAP (dont petits objets), latence |
| E3 | Augmentation | aucune / Mosaic / Mosaic + MixUp | mAP, temps d'entraînement |
| E4 | Précision numérique | FP32 / FP16 / INT8 | mAP par classe, FPS |
| E5 | Architecture de détection | YOLOv8 / YOLO récent / RT-DETR | mAP, latence |
| E6 | Tracker | DeepSORT / ByteTrack / BoT-SORT / StrongSORT | MOTA, IDF1, HOTA, ID switches, FPS |
| E7 | Re-ID | Triplet vs ArcFace, backbone, intra vs inter-domaine | Rank-1, mAP Re-ID |
| E8 | Comptage | YOLO vs CSRNet vs BL selon la densité réelle | MAE, MSE |
| E9 | Détection d'anomalies | Z-score / CUSUM / Prophet / LSTM | précision / rappel des alertes, délai, fausses alertes par heure |
| E10 | Seuils de confiance | seuil global vs seuils par classe | F1 par classe |
| E11 | Ensemble de modèles | 1 vs N modèles (WBF) | mAP, coût de calcul |
| E12 | Système complet | nombre de caméras simultanées | latence de bout en bout, débit |

**Résultat central attendu :** le **front de Pareto mAP / latence** (E1 à E5, E11) et la justification du point de fonctionnement retenu.

---

## 9. Points d'attention et risques

### Données
- **Aucun dataset ne couvre les deux sous-systèmes** : chacun est évalué sur ses propres données.
- **ShanghaiTech, UCF-QNRF et JHU-CROWD++ sont des images fixes** : ils servent au comptage, pas aux séries temporelles. Pour la phase 4, utiliser des vidéos (Mall, FDST, MOT20) et/ou des **séries simulées** avec saisonnalité heure / jour et pics injectés. C'est la seule façon réaliste d'évaluer des seuils adaptatifs sur plusieurs semaines.
- **MOT17 / MOT20 ne contiennent que des piétons** : pour les véhicules, utiliser UA-DETRAC ou les séquences AIC.

### Détection et tracking
- Les modèles pré-entraînés sur COCO détectent déjà voitures et piétons : **le fine-tuning doit être justifié par un gain mesuré** sur le domaine cible (vue plongeante, nuit, etc.).
- YOLOv8 sert de baseline ; les versions plus récentes d'Ultralytics et RT-DETR fournissent des points de comparaison.

### Re-ID
- **Raisonner par tracklet, pas par frame** : un embedding par frame ferait compter un véhicule arrêté comme des centaines de « passages ». On agrège les embeddings d'un track et on définit un *passage* comme un tracklet terminé.
- **Écart de domaine** (VeRi-776 → CityFlow) : à mesurer explicitement.
- **Seuil cosinus** : à calibrer sur validation (courbe ROC), pas à fixer arbitrairement.
- Pour quelques milliers d'embeddings, un index FAISS exact (`IndexFlatIP`) suffit ; les index approximatifs (IVF, HNSW) ne se justifient qu'à grande échelle.

### Foule
- Identifier le **point de bascule** entre comptage par détection (faible densité) et carte de densité (forte densité).
- Commencer par des détecteurs d'anomalie **simples et explicables** (Z-score, CUSUM) avant Prophet / LSTM.

### Performance
- Les < 100 ms sont faciles à tenir pour la **détection seule** ; le vrai défi est la **latence de bout en bout** (détection + tracking + Re-ID de N objets + densité) sur **plusieurs flux**.
- La quantification INT8 exige un **jeu de calibration** et une vérification de la mAP **par classe**.

### Projet

| Risque | Impact | Mitigation |
|---|---|---|
| Accès tardif aux datasets sous licence | Élevé | Demandes en semaine 1 ; démarrer sur UA-DETRAC / MOT |
| Ressources GPU limitées | Élevé | Modèles légers, précision mixte, créneaux planifiés |
| Intégration tardive des briques | Moyen | Interfaces définies tôt ; intégration continue dès la mi-projet |
| Sur-ingénierie du dashboard | Moyen | Dashboard minimal viable ; priorité aux résultats expérimentaux |

---

## 10. Organisation de l'équipe

| Rôle | Responsabilités |
|---|---|
| **Données & évaluation** | Datasets, licences, formats, protocole, scripts de métriques, séries simulées |
| **Détection, tracking & optimisation** | E1–E6, E10–E11, export ONNX / TensorRT, profilage |
| **Re-ID véhicules** | Entraînement, FAISS, règles de passage, calibration du seuil |
| **Foule & anomalies** | Modèles de densité, séries temporelles, seuils dynamiques |
| **Intégration & supervision** | Architecture, bus d'alertes, dashboard, exports, démonstration, volet éthique / RGPD |

---

## 11. Planning prévisionnel

| Étape | Contenu | Jalon |
|---|---|---|
| **1** | Cadrage, demandes de datasets, protocole figé, dépôt structuré | Protocole validé |
| **2** | Baselines sans fine-tuning de chaque brique | Premiers chiffres de référence |
| **3** | Fine-tuning et expériences (détection, tracking, Re-ID, densité) | Tableaux comparatifs |
| **4** | Optimisation (ONNX / TensorRT, INT8) et intégration du pipeline | Front de Pareto, pipeline de bout en bout |
| **5** | Détection d'anomalies, alertes, dashboard | Démonstrateur fonctionnel |
| **6** | Évaluation au niveau événement, rapport, soutenance | Livraison finale |

---

## 12. Structure du dépôt

Structure en place (phases 0 à 3). Les modules des phases 4 à 6 (`crowd/`, `optimization/`, `pipeline/`, `dashboard/`) seront ajoutés dans `sentinel/` au moment voulu. Le détail et les consignes de chaque phase sont dans [docs/guide](docs/guide/README.md).

```
SENTINEL/
├── configs/              # Paramètres : chemins, données, détection, suivi, Re-ID
├── sentinel/             # Code de l'équipe
│   ├── data/             # Conversion et découpage des datasets (phase 1)
│   ├── detection/        # Entraînement et évaluation des détecteurs (phase 2)
│   ├── tracking/         # Suivi multi-objets (phase 2)
│   ├── reid/             # Embeddings, index FAISS, règle de passages (phase 3)
│   ├── eval/             # Métriques et protocole commun
│   └── utils/            # Config, graine, chronométrage
├── scripts/              # Points d'entrée en ligne de commande
├── splits/               # Listes train / val / test (versionnées)
├── experiments/          # Résultats (CSV versionnés, poids ignorés)
├── notebooks/            # Explorations
├── tests/                # Tests unitaires
├── docs/                 # Guides et rapports
└── README.md
```

---

## 13. Stack technique

| Domaine | Outils |
|---|---|
| Langage & DL | Python, PyTorch |
| Détection | Ultralytics YOLO (v8 et versions récentes), RT-DETR |
| Tracking | ByteTrack, BoT-SORT, DeepSORT, StrongSORT, BoxMOT |
| Re-ID | torchreid (OSNet, ResNet50), timm (ViT), FAISS / ScaNN |
| Densité | CSRNet, MCNN, Bayesian Loss |
| Séries temporelles | NumPy / pandas, statsmodels, Prophet, PyTorch (LSTM) |
| Annotation | CVAT, Label Studio |
| Évaluation | pycocotools, TrackEval |
| Optimisation | ONNX, ONNX Runtime, TensorRT |
| Supervision | Streamlit (ou Grafana) |
| Suivi d'expériences | TensorBoard / Weights & Biases / MLflow |

---

## 14. Éthique et cadre légal

La vidéosurveillance automatisée touche directement aux libertés individuelles. Le projet doit aborder :

- **RGPD** : minimisation des données, durée de conservation des embeddings et des images, finalité explicite.
- **AI Act (UE)** : classification des systèmes d'identification et de surveillance, obligations associées.
- **Recommandations de la CNIL** sur les caméras « augmentées ».
- **Périmètre** : Re-ID **par apparence** du véhicule, sans lecture de plaques (LAPI) ni reconnaissance faciale.
- **Biais et robustesse** : performance selon l'éclairage, la météo, le type de véhicule.
- **Humain dans la boucle** : le système **assiste** l'opérateur, il ne décide pas à sa place.

---

## 15. Questions ouvertes

- [ ] Existe-t-il un **dataset propriétaire** à annoter, ou le projet repose-t-il uniquement sur des données publiques ?
- [ ] Quel **matériel GPU** est disponible (conditionne TensorRT et la notion de temps réel) ?
- [ ] Les deux sous-systèmes doivent-ils fonctionner **sur un même flux** lors de la démonstration ?
- [ ] Les **données simulées** sont-elles acceptées pour évaluer les seuils saisonniers ?
- [ ] Le volet **éthique / juridique** fait-il partie de l'évaluation ?

---

## 16. Références

**Détection**
- Jocher et al., *Ultralytics YOLOv8*, 2023.
- Zhao et al., *DETRs Beat YOLOs on Real-time Object Detection* (RT-DETR), CVPR 2024.

**Tracking**
- Wojke et al., *Simple Online and Realtime Tracking with a Deep Association Metric* (DeepSORT), ICIP 2017.
- Zhang et al., *ByteTrack: Multi-Object Tracking by Associating Every Detection Box*, ECCV 2022.
- Aharon et al., *BoT-SORT: Robust Associations Multi-Pedestrian Tracking*, 2022.
- Du et al., *StrongSORT: Make DeepSORT Great Again*, IEEE TMM 2023.
- Luiten et al., *HOTA: A Higher Order Metric for Evaluating Multi-Object Tracking*, IJCV 2021.

**Re-ID**
- Liu et al., *A Deep Learning-Based Approach to Progressive Vehicle Re-identification* (VeRi-776), ECCV 2016.
- Tang et al., *CityFlow: A City-Scale Benchmark for Multi-Target Multi-Camera Vehicle Tracking and Re-Identification*, CVPR 2019.
- Zhou et al., *Omni-Scale Feature Learning for Person Re-Identification* (OSNet), ICCV 2019.
- Hermans et al., *In Defense of the Triplet Loss for Person Re-Identification*, 2017.
- Deng et al., *ArcFace: Additive Angular Margin Loss for Deep Face Recognition*, CVPR 2019.
- Johnson et al., *Billion-scale similarity search with GPUs* (FAISS), 2017.

**Foule**
- Zhang et al., *Single-Image Crowd Counting via Multi-Column CNN* (MCNN, ShanghaiTech), CVPR 2016.
- Li et al., *CSRNet: Dilated Convolutional Neural Networks for Understanding the Highly Congested Scenes*, CVPR 2018.
- Ma et al., *Bayesian Loss for Crowd Count Estimation with Point Supervision*, ICCV 2019.
- Idrees et al., *Composition Loss for Counting, Density Map Estimation and Localization in Dense Crowds* (UCF-QNRF), ECCV 2018.
- Sindagi et al., *JHU-CROWD++: Large-Scale Crowd Counting Dataset and a Benchmark Method*, TPAMI 2020.

**Séries temporelles**
- Page, *Continuous Inspection Schemes* (CUSUM), Biometrika 1954.
- Taylor & Letham, *Forecasting at Scale* (Prophet), 2018.
