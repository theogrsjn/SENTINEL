# Phase 3 — Ré-identification de véhicules (Re-ID)

## Objectif
Reconnaître qu'**un même véhicule repasse**, à un autre moment ou devant une autre caméra, **à partir de son
apparence seule** (pas de plaque, pas de visage), puis déclencher une alerte s'il repasse trop souvent
(exemple du sujet : 3 passages en moins de 30 minutes).

C'est la brique la plus différenciante du projet : la détection existe clé en main, pas la ré-identification
sans plaque dans un pipeline temps réel.

Responsables (voir `00-demarrage.md`) : embeddings SF1.4 = J (testeur V) ; reconnaissance parmi les véhicules
mémorisés SF1.5 = T (testeur V). Le SF1.9 (« réapparition anormale ») et SF1.11 (alerte) viendront ensuite.

**Pour le démarrage de la phase 3** (objectif de la prochaine réunion) : sections 1 à 4 et le prototype d'index
de la section 6. Les sections 5, 7 et 8 sont la suite de la phase.

## 1. Comprendre l'idée
- Un **embedding** est un vecteur (une liste de nombres, par exemple 512) qui résume l'apparence d'un véhicule.
  Deux photos du même véhicule donnent des vecteurs proches, deux véhicules différents des vecteurs éloignés.
- On mesure la proximité par la **similarité cosinus**. Astuce : si l'on **normalise** chaque vecteur (longueur 1),
  la similarité cosinus devient un simple produit scalaire. C'est ce que fait un index FAISS « produit scalaire ».
- Le réseau est entraîné pour que cette propriété soit vraie : avec une perte **d'identification** (classer chaque
  véhicule d'entraînement) et/ou une perte **métrique** (Triplet Loss : rapprocher deux vues du même véhicule,
  éloigner un autre véhicule).

## 2. D'abord la référence, sans entraîner
1. Charger **OSNet** pré-entraîné (bibliothèque torchreid, voir `requirements.txt`).
2. Extraire les embeddings de VeRi-776 **sans fine-tuning**.
3. Évaluer (section 3).
**Pourquoi** : vous obtenez une ligne de départ. Ensuite, chaque amélioration (entraînement, perte, résolution
d'image) se mesure par rapport à elle.

Consigne de travail : écrivez vous-mêmes l'extraction des embeddings et **l'évaluation** (Rank-1, mAP) : c'est
court, instructif, et une erreur d'évaluation fausserait toute la phase. Vous pouvez en revanche vous appuyer sur
torchreid pour **définir le modèle** (et éventuellement son moteur d'entraînement : à vous de choisir entre gagner
du temps et comprendre la boucle d'entraînement).

## 3. Évaluer correctement (Rank-1 et mAP Re-ID)
Fichier : `sentinel/reid/metrics.py`.
- On sépare le dataset en **requêtes** (query) et **galerie** (gallery), selon les **découpages officiels**.
- Pour chaque requête, on classe toute la galerie par similarité décroissante.
- **Rank-1** : la part des requêtes dont le premier résultat est le bon véhicule.
- **mAP Re-ID** : la précision moyenne du classement (tient compte de toutes les bonnes images de la galerie).
- **Piège classique** : dans le protocole standard, on **retire de la galerie** les images du même véhicule vues par
  **la même caméra** que la requête (sinon la tâche devient trop facile). Vérifiez ce point dans la description
  de VeRi-776 et appliquez-le.
- **Piège** : cette mAP n'a **rien à voir** avec la mAP de détection. Ne les mettez jamais dans le même tableau.

Repères de vos rapports sur VeRi-776 : ResNet50 = 76,4 mAP / 95,2 Rank-1 ; TransReID = 80,6 / 97,0. Les auteurs
d'OSNet ne publient **aucun score sur véhicules** : mesurer OSNet est votre contribution expérimentale, à situer
entre ces deux repères.

## 4. Entraîner (fine-tuning)
Fichier : `sentinel/reid/embedder.py` + configuration dans `configs/reid.yaml`.
- Entraîner sur le **train** de VeRi-776 (576 identités), évaluer sur requêtes et galerie.
- Comparer : perte d'identification seule, Triplet Loss, les deux ensemble.
- Mesurer le **transfert entre domaines** : modèle entraîné sur VeRi-776, testé sur CityFlow. Le résultat sera
  probablement bien plus bas : c'est l'**écart de domaine**, un constat important pour la suite.
- Une seule variable à la fois, graine fixée, tout dans `experiments/results/`.

## 5. Du détecteur à l'embedding (suite de la phase)
Le détecteur et le suivi (phase 2) fournissent des boîtes avec un identifiant de piste. Le Re-ID ne doit pas
tourner n'importe comment :
- **Filtrer les détections** : confiance suffisante, boîte assez grande, véhicule non coupé par le bord de l'image.
  *Pourquoi* : un recadrage minuscule ou tronqué donne un embedding de mauvaise qualité et pollue la mémoire.
  C'est aussi la décision d'architecture « détection et Re-ID découplés » : ne calculer que ce qui est utile.
- **Un embedding par piste, pas par image** : moyenner (puis re-normaliser) les embeddings de quelques bonnes images
  de la piste, ou garder les K meilleures.
  *Pourquoi* : un véhicule arrêté 10 secondes à 30 images par seconde serait sinon compté comme 300 passages.

## 6. La mémoire des véhicules : index de similarité
Fichier : `sentinel/reid/index.py`.
- Utiliser **FAISS** en recherche **exacte** (index « produit scalaire », vecteurs normalisés).
  *Pourquoi* : avec quelques milliers de véhicules, l'exact suffit et reste simple ; les index approchés (IVF,
  HNSW) ne se justifient qu'à très grande échelle, et on peut y passer plus tard sans réécrire le code.
- **FAISS ne stocke que les vecteurs.** Tout le reste (caméra, horodatage, identifiant de piste, chemin de l'image)
  doit être conservé à côté, dans une structure alignée sur l'ordre d'insertion (plus tard : PostgreSQL).
- Opérations à écrire : ajouter un vecteur avec ses métadonnées ; chercher les K plus proches d'un vecteur.

## 7. Décider : est-ce le même véhicule ? (suite de la phase)
Fichier : `sentinel/reid/calibration.py`.
- On compare l'embedding d'une piste terminée à la mémoire. Au-dessus d'un **seuil de similarité**, c'est un
  véhicule connu ; sinon, c'est un nouveau véhicule.
- **Ce seuil n'est pas universel** : il se calibre sur un jeu de validation (courbe ROC : taux de bonnes
  ré-identifications contre taux de fausses ré-identifications) en choisissant un taux de fausse identification
  acceptable. *Pourquoi* : un seuil trop bas crée de fausses alertes (objectif central du projet : ne pas saturer
  l'opérateur) ; un seuil trop haut manque des véhicules.

## 8. La règle de passages et l'alerte (suite de la phase)
Fichier : `sentinel/reid/rules.py`.
- Un **passage** = une **piste terminée** (le véhicule a quitté le champ depuis un certain délai).
- Règle : alerte si un même véhicule a au moins N passages sur une fenêtre de T minutes (valeurs dans
  `configs/reid.yaml`, exemple du sujet : 3 passages en 30 minutes).
- **Écrivez cette règle comme une fonction pure** : elle reçoit une liste d'horodatages et renvoie vrai ou faux, sans
  lire l'horloge du système. *Pourquoi* : elle se teste alors facilement avec de fausses dates, sans GPU ni vidéo
  (voir `tests/test_reid_rules.py`).

## 9. Confidentialité
Le Re-ID se fait **par apparence**, sans lecture de plaque ni reconnaissance faciale. Si vous enregistrez des
recadrages de véhicules (pour l'affichage des alertes), prévoyez de **flouter les plaques** (service SF5.4).

## 10. Quoi coder
| Fichier | Rôle |
|---|---|
| `sentinel/reid/embedder.py` | construire le modèle, extraire les embeddings de recadrages |
| `sentinel/reid/metrics.py` | Rank-1 et mAP Re-ID avec exclusion même caméra |
| `sentinel/reid/index.py` | mémoire des embeddings (FAISS exact) + métadonnées |
| `sentinel/reid/tracklets.py` | un embedding par piste, notion de passage |
| `sentinel/reid/calibration.py` | choix du seuil de similarité |
| `sentinel/reid/rules.py` | règle « N passages en T minutes » |

## 11. Critères de fin de phase
- [ ] Référence OSNet pré-entraîné évaluée sur VeRi-776 (Rank-1, mAP).
- [ ] Fine-tuning comparé (identification / Triplet) ; transfert VeRi → CityFlow mesuré.
- [ ] Index FAISS fonctionnel avec métadonnées.
- [ ] Un embedding par piste, notion de passage définie.
- [ ] Seuil calibré par courbe ROC ; règle « N passages en T minutes » testée.
- [ ] Tous les résultats dans `experiments/results/`, tests qui passent.
