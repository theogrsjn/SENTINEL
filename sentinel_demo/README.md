# Sentinel Vision — logiciel de démonstration

Poste de vidéosurveillance intelligente (ECE ING4, #PPE27-P-3422). On colle l'adresse d'un flux vidéo et le logiciel
détecte et suit en direct les **personnes** et les **véhicules**. Il tient aussi un **historique des véhicules** (photos,
heures, sens, couleur, vitesse, « déjà vu ») et affiche les **modèles** utilisés avec leurs résultats.

Tous les modèles viennent du paquet `sentinel_demo_pack_<date>.zip`, produit par le notebook Colab
`07_paquet_demo.ipynb` :

| Élément | Origine |
|---|---|
| Détecteur YOLO26 | notebook 03 |
| Configurations de tracker | notebook 04 |
| Ré-identification véhicules (ResNet50) | notebook 05 |
| Mesures multi-caméras | notebook 06 |

## Installation (Windows, une seule fois)

```powershell
cd C:\Users\Theo\Desktop\GitHub\SENTINEL
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu124
pip install -r sentinel_demo\requirements.txt
```

Sans carte graphique NVIDIA, installez simplement `pip install torch torchvision`. Au premier lancement, le logiciel
proposera le modèle léger en 640 px.

Si le paquet indique une autre version d'Ultralytics (avertissement au démarrage, bloc Détails des modèles), installez cette
version : `pip install ultralytics==<version>`.

## Lancement en une commande (recommandé)

```powershell
powershell -ExecutionPolicy Bypass -File .\sentinel_demo\lancer.ps1
```

Ou double-clic sur `sentinel_demo\Sentinel Vision.bat` : la console se ferme dès que le logiciel démarre. `Sentinel Vision (console).bat` la garde ouverte, pour voir les messages en cas de problème. Au premier lancement, le script :
1. trouve Python 3.12 (l'installe avec winget s'il manque) ;
2. crée l'environnement `sentinel_demo\.venv` ;
3. installe PyTorch CUDA si une carte NVIDIA est présente (sinon la version CPU), les dépendances et la version
   d'Ultralytics indiquée dans le paquet ;
4. lance le logiciel.

Les fois suivantes, il vérifie rapidement l'environnement et lance directement. Il réinstalle seul si
`requirements.txt` ou le paquet changent. Options : `-Reinstaller`, `-InstallSeule`, `-Cpu`. Les autres arguments
sont transmis au logiciel, par exemple `lancer.ps1 --url http://...`.

## Lancement manuel

Les commandes se lancent depuis le dossier **parent** de `sentinel_demo` :

```powershell
python -m sentinel_demo
python -m sentinel_demo --pack "C:\chemin\sentinel_demo_pack_20261127.zip"
python -m sentinel_demo --url http://109.236.111.203:80/mjpg/video.mjpg
```

**Emplacement du paquet.** Placez le zip `sentinel_demo_pack_<date>.zip` directement dans le dossier `sentinel_demo`
(à côté de `app.py`). C'est le seul endroit où il est cherché ; s'il y en a plusieurs, le plus récent est utilisé.
L'option `--pack` force un autre fichier. Si aucun paquet n'est trouvé, le logiciel demande de le choisir.
Le zip est décompressé une seule fois, dans le dossier de données (`packs`). Il est ignoré par git (trop lourd).

**Réinitialisation d'usine.** Paramètres → Données → « Réinitialisation d'usine… » efface tout : historique,
photos, captures, extraits exportés, enregistrements, objets mis en relief, mémoire de relecture, zones, paramètres,
disposition des blocs et journaux. Le logiciel est ensuite fermé et repart à neuf au lancement suivant. Seul le paquet
de modèles décompressé est conservé.

**Effacer les données.** Paramètres → Données → « Effacer les données… » efface, au choix et sans fermer le logiciel :
l'historique (passages, photos, événements, mesures, catalogue des véhicules, compteurs, cartes de densité), la liste
des objets mis en relief, la mémoire de relecture, et les fichiers (captures, extraits, vidéos). Les paramètres et
les zones sont conservés ; les sources continuent de tourner et les véhicules présents restent listés.

| Option | Effet |
|---|---|
| `--pack` | paquet à utiliser |
| `--url` | source lancée au démarrage |
| `--data` | dossier des données |
| `--reset` | paramètres par défaut |

### Écran de démarrage

Avant le chargement du détecteur, l'écran de chargement propose trois choix, de haut en bas :

1. **Où calculer** : une carte par appareil détecté (chaque carte graphique NVIDIA avec sa mémoire, puis le processeur
   avec son nom et son nombre de threads). En dessous, la **ré-identification** peut rester sur la même carte ou passer
   sur le processeur pour laisser toute la carte graphique à YOLO.
2. **Profil** : Rapide / Équilibré / Précis / Maximal (yolo26s / m / l / x ; Maximal seulement si le paquet le contient), avec le modèle, la résolution et le score de chacun. Modifier un réglage
   avancé passe en « Personnalisé ».
3. **Réglages avancés** (repliés) : détecteur, résolution, FP16, lots GPU, chevauchement, mode et rafraîchissement de
   l'affichage, réduction des images 4K, décodage matériel.

Une ligne de résumé dit ce qui va être chargé. « Ne plus afficher » se réactive dans Paramètres → Matériel et performances.

## Utilisation

### Organisation de la fenêtre

| Zone | Contenu |
|---|---|
| **Barre de menus** | Fichier, Source, Affichage, Outils, Aide ; **Paramètres** ouvre directement la fenêtre des réglages (tous les onglets) |
| **Zone centrale** | page d'accueil tant qu'aucune source n'est ouverte, puis la mosaïque vidéo |
| **Barre de lecture** (sous la vidéo) | retour arrière dans les images déjà analysées de la source sélectionnée |
| **Blocs** | les outils, déplaçables librement |

**Vue de base au démarrage** : une colonne à gauche avec trois blocs empilés.

| Bloc | Contenu |
|---|---|
| **Sources** | sources affichées, état (en direct, connexion, erreur, pause), images/s, éjection ; clic droit pour les actions |
| **Modèles en cours** | détecteur, tracker et Re-ID chargés ; historique sur 10 min (latences, débit, Re-ID, objets suivis) ; p50, p95 et moyenne de la session par étape |
| **Performances** | chiffres clés et courbes (images/s, latence, éjection, GPU, CPU) ; s'adapte à la largeur du bloc |

Les autres blocs s'ouvrent depuis le menu **Outils** (raccourcis Alt+1…9) :
- tous dans la colonne de droite, en onglets : Temps réel, Historique, Événements, Personnes, Véhicules,
  Détails des modèles, Journal.

**Personnes** et **Véhicules** : chiffres clés, carte de densité (bouton **Réinitialiser**), liste compacte des derniers
vus (bouton ⤢ pour les grandes vignettes, double-clic pour le détail).

**Barre de lecture.** Les dernières images analysées sont gardées en mémoire : 5 min par défaut, réglable
dans Paramètres → Affichage, au plus 120 Mo par source. La vidéo est gardée **brute** et les boîtes **à part** : rien
n'est incrusté, on choisit à la relecture ce qu'on veut voir. Commandes :

| Commande | Effet |
|---|---|
| **PAUSE** (gros bouton rouge, à gauche) | arrête l'analyse des modèles et fige la vidéo de toutes les sources ; **REPRENDRE** relance |
| ⏪ / ⏩ | reculer / avancer de 10 s |
| ❚❚ / ▶ | figer l'affichage / relire |
| curseur | aller à un instant |
| ×0,25 … ×8 | vitesse de relecture |
| ● Direct | revenir au direct |
| ▭ Boîtes | relecture avec ou sans boîtes, textes, trajectoires et zones |
| ★ Relief | relecture avec ou sans la mise en relief des objets suivis |

L'analyse continue toujours en direct pendant la relecture. Un badge orange « Relecture » s'affiche sur la vue.

### Fiche d'un objet et mise en relief

**Cliquez sur une personne ou un véhicule** dans la vidéo, en direct ou en relecture : le curseur devient une main
au-dessus d'un objet. Autres accès : **Source → Personnes et véhicules visibles / mise en relief…** (liste de tout ce
qui est visible maintenant, double-clic sur une ligne), ou simple clic dans les listes des blocs Personnes, Véhicules
et Temps réel (même fiche pour une personne et pour un véhicule). Sa fiche s'ouvre :

| Partie | Contenu |
|---|---|
| En-tête | photo actuelle (découpée en direct), **caméra où il est visible maintenant**, ou « plus vu depuis 3 min 12 s — dernière fois sur … » |
| Chiffres | dernière vue, **temps filmé au total**, première vue, apparitions, caméras ; couleur, sens et vitesse pour un véhicule |
| Apparitions | chaque passage devant une caméra (début, fin, durée) ; double-clic pour le relire |
| Extraits | relecture des moments où il était visible, enchaînés ; boîtes : **seulement cet objet**, **toutes** ou **aucune** ; avec ou sans **mise en relief** ; vitesse ; export **MP4** (extrait affiché ou tous à la suite) |

**☆ Mettre en relief** ajoute l'objet à la liste des objets suivis, avec un nom et une couleur. Il est alors **toujours
encadré** (cadre épais à coins renforcés, nom au-dessus), même si les boîtes ou les textes sont masqués : en direct, en
relecture, dans les captures et les vidéos enregistrées. Un **véhicule** suivi est retrouvé d'une caméra à l'autre et
d'un passage au suivant (ré-identification) : il est remis en relief dès qu'il réapparaît (sans alerte), même des
heures plus tard ou après un redémarrage, grâce à son apparence mémorisée avec la liste. Une **personne** l'est aussi
si le paquet contient la Re-ID des personnes (notebook 05b) ; sinon elle est suivie le temps de sa piste. Dans une
vidéo lue en boucle, un objet suivi reste en relief d'un tour à l'autre dans tous les cas.

**Numéros affichés.** `V57` / `P203` est le numéro de piste du tracker : il change à chaque nouvelle piste (objet
perdu puis retrouvé, autre caméra, vidéo qui repart du début). Dès que la ré-identification reconnaît l'objet, c'est
son **identité globale** qui s'affiche (`V#12`, `P#4`), avec toujours la même couleur. Quand une vidéo lue en boucle
repart du début, les pistes du tour précédent sont clôturées : les mêmes personnes et véhicules reprennent leur
numéro global au tour suivant (personnes : seulement avec la Re-ID des personnes).

Le bloc **Objets et mise en relief** (menu Outils) liste les objets visibles maintenant et les objets suivis, où ils sont en ce moment et depuis quand on ne les a
plus vus ; double-clic pour la fiche. La liste est gardée dans `mise_en_relief.json`.

L'analyse continue pendant la lecture d'un extrait : tant que l'objet est encore filmé, l'extrait **s'allonge** au fur
et à mesure (mention « ● s'allonge »). Arrivée à la fin, la lecture attend la suite et reste calée sur le direct
(« ● direct ») ; le bouton **● Direct** y amène tout de suite. Si l'objet quitte le champ puis réapparaît (véhicule
retrouvé par la Re-ID), la lecture enchaîne sur le nouvel extrait.

Les extraits viennent de la mémoire de relecture : les apparitions plus anciennes restent listées, sans vidéo.
Pour garder plus longtemps, augmentez « Retour arrière gardé en mémoire » (Paramètres → Affichage).

**Placer les blocs.** Glissez la barre de titre d'un bloc vers :
- un bord de la fenêtre (colonne gauche, droite ou bas) ;
- un autre bloc, pour les mettre en onglets ;
- l'extérieur de la fenêtre, pour le détacher (bouton ⧉).

Le bouton ✕ masque le bloc. **Outils → Disposition** propose plusieurs vues :
- vue de base ;
- surveillance ;
- analyse ;
- vidéo seule ;
- « Ma disposition » (à enregistrer soi-même) ;
- verrouillage.

La disposition est retrouvée au lancement suivant.

### Menu Démo : scènes multi-caméras et vidéos de test

Le menu **Démo** (barre du haut) ouvre en un clic des vidéos fournies par le paquet (dossier `demos/`, produit par le notebook 07) :

| Type | Contenu | Pour montrer |
|---|---|---|
| Multi-caméras | CityFlow S02 (4 caméras réelles), Synthehicle Town05 de jour et de nuit (6 caméras de synthèse), Wildtrack (7 caméras, foule) | le même véhicule retrouvé d'une caméra à l'autre (Re-ID) |
| Vidéos seules | MOT20-02 (foule dense), MOT17-11 (caméra mobile), DanceTrack (personnes qui se ressemblent) | la détection et le suivi dans des cas difficiles |

Une scène multi-caméras ouvre toutes ses vues ensemble, dans une mosaïque de la bonne taille, et démarre les vidéos au même instant. La reconnaissance d'une caméra à l'autre est réglée dans **Paramètres** (« Reconnaître un véhicule d'une caméra à l'autre », activée par défaut). Si le paquet n'a pas de démos (paquet ancien), le menu l'indique : relancer le notebook 07.

Les vidéos viennent de jeux de données de recherche (licences dans l'onglet **Détails des modèles**, section du paquet) : usage non commercial.

### Sources

1. **Source → Ajouter une source…** (Ctrl+L), le bouton **+ Ajouter** du bloc Sources ou la page d'accueil. Types acceptés :

   | Source | Exemple |
   |---|---|
   | MJPEG / HTTP | `http://…/video.mjpg` |
   | RTSP | `rtsp://…` |
   | Fichier vidéo | **Fichier → Ouvrir une vidéo…** |
   | Webcam | son numéro : `0`, `1`… |

2. Jusqu'à **16 sources** en même temps, affichées en mosaïque. La taille de la matrice se choisit dans **Affichage → Mosaïque** : 1×1, 1×2, 2×2, 2×3, 3×3, 3×4 ou 4×4. « Ajuster au nombre de sources » prend la plus petite matrice qui convient, et la matrice s'agrandit seule quand une source n'y tient plus. Une source hors de la matrice reste analysée. Commandes de la vue :

   | Geste | Action |
   |---|---|
   | Double-clic | agrandit une vue |
   | Molette (ou + / − après un clic sur la vue) | zoom jusqu'à ×10, vers le point sous la souris |
   | Glisser | déplacer l'image zoomée |
   | Mini-carte (en haut à droite, pendant le zoom) | toute l'image avec ses objets et le cadre de la partie affichée ; clic ou glisser pour s'y déplacer, double-clic pour revenir à la vue entière (touche 0) |

   En direct, la partie zoomée est **redessinée en pleine résolution** à la taille de l'écran : l'image reste nette,
   les textes gardent leur taille et les objets grossissent. Un objet trop petit à l'écran (plus grand côté sous
   « Objets plus petits que… », 40 px par défaut, Paramètres → Affichage) n'a que son **contour**, sans numéro,
   confiance ni trajectoire, quels que soient les réglages ; en zoomant, il grossit et retrouve l'affichage choisi.
   Les objets mis en relief sont toujours affichés en entier. En relecture, le zoom agrandit l'image mémorisée
   (960 px de large).

3. **Source → Zones et calibration…** : chaque élément est enregistré par adresse de source.

   | Outil | Usage |
   |---|---|
   | Lignes de comptage | passages A→B / B→A |
   | Zones d'alerte | interdite, stationnement, maraudage, affluence |
   | Zone utile (ROI) | hors de cette zone, rien n'est analysé |
   | Calibration | 2 clics sur une distance connue → vitesses en km/h |

La fiche du véhicule (double-clic dans l'historique ou les derniers véhicules) regroupe :
- les photos ;
- la trajectoire ;
- tous les passages du même véhicule ;
- les véhicules ressemblants.

Raccourcis (liste complète : **Aide → Raccourcis clavier**) :

| Touche | Action |
|---|---|
| Ctrl+L | ajouter une source |
| Ctrl+O | ouvrir une vidéo |
| Espace | pause |
| Ctrl+S | capture |
| Ctrl+R | enregistrer |
| Ctrl+F | rechercher dans l'historique |
| Ctrl+M | une vue / dernière matrice choisie |
| Ctrl+1…9 | vue |
| Alt+1…9 | blocs |
| Ctrl+, | paramètres |
| F11 | plein écran |
| Échap | sortir |

## Fonctionnement « dernière image »

Le logiciel n'accumule jamais de retard, grâce à deux threads par source :

1. Un thread de **capture** lit le flux en continu et dépose chaque image dans un emplacement unique.
2. Un thread d'**analyse** (détection, suivi, historique) prend toujours la **plus récente**.

Une image arrivée pendant l'analyse de la précédente est donc remplacée : elle est **éjectée**. Le taux d'éjection est
affiché dans les blocs Sources et Performances.

La ré-identification et l'écriture sur disque tournent dans leurs propres threads, pour ne jamais ralentir l'analyse.

### Répartition carte graphique / processeur

```
capture (1 thread / source, réduit la 4K dès la réception)
   │ dernière image
   ▼
analyse (1 thread / source) ──► ordonnanceur de détection (1 thread) ──► YOLO sur la carte graphique
   │   pendant que la carte détecte l'image N+1,          regroupe les images de toutes les sources
   │   le processeur suit l'image N (TrackTrack, zones,   en un seul passage (« lots GPU »)
   │   événements)                                        
   ├──► Re-ID (thread, carte graphique ou processeur au choix)
   └──► écriture SQLite (thread)
dessin des vidéos affichées (N threads, hors interface) ──► interface (récupère les images prêtes)
```

| Réglage (Paramètres → Matériel et performances) | Effet |
|---|---|
| Détection sur | carte graphique précise (`cuda:0`, `cuda:1`…) ou processeur |
| Ré-identification sur | même appareil, processeur, ou une autre carte graphique |
| FP16 | demi-précision sur carte graphique (≈ 2× plus rapide) |
| Lots GPU | nombre max d'images (de sources différentes) détectées en un seul passage |
| Chevauchement | détection de l'image suivante pendant le suivi de la courante (+1 image de latence au plus) |
| Inférence directe | images préparées et sortie du modèle YOLO26 lue sans la surcouche Ultralytics ; comparée à Ultralytics sur les premières images, abandonnée automatiquement au moindre écart (état affiché dans ce même onglet) |
| Images/s gardées pour la relecture | 15 par défaut : assez pour relire et pour les extraits, moins de compression et de mémoire |
| Optimisation cuDNN | choisit les noyaux les plus rapides (premières images un peu plus lentes) |
| Threads processeur | threads PyTorch pour le calcul sur processeur (0 = tous sauf un) |
| Analyses par seconde max | limite par source, laisse de la marge aux autres |
| Réduire les images plus larges que | réduction dès la capture (1920 px par défaut) |
| Décodage matériel | décodage vidéo par la carte graphique si le pilote le permet |
| Rafraîchissement de l'affichage | images/s de la mosaïque (15 / 30 / 60) |
| Threads de dessin | threads qui dessinent les vidéos affichées |

La barre d'état indique l'occupation de la carte graphique et du processeur, et la taille moyenne des lots GPU.

Aucun calcul pour ce qui n'est pas à l'écran : vues hors mosaïque, fenêtre réduite et page d'accueil ne sont pas
dessinées ; en mode « images analysées », le dessin est fait à la taille de la vue ; les blocs masqués (historique,
personnes, véhicules, détails des modèles, temps réel) ne se mettent à jour qu'à leur réapparition. Les écritures en
base sont validées par rafales.

Trois modes d'affichage, au choix dans Affichage → Mode d'affichage :

| Mode | Ce qui est affiché |
|---|---|
| **Fluide synchronisé** (recommandé) | vidéo fluide (~30 i/s) retardée de la durée de l'analyse (≈ 0,3 à 1,5 s, indiqué dans le bandeau) ; les boîtes sont interpolées entre les deux analyses qui encadrent chaque image, donc collées aux objets |
| **Fluide en direct** | vidéo sans retard ; les boîtes de la dernière analyse sont projetées selon la vitesse de chaque objet, puis lissées (peut se tromper lors d'un changement brusque de direction) |
| **Images analysées seulement** | seulement les images analysées : boîtes exactes mais vidéo saccadée quand l'analyse est lente |

Pourquoi : l'analyse tourne à quelques images/s (surtout sans carte graphique). Afficher la vidéo en direct avec les
boîtes de la dernière analyse donne des boîtes en retard qui « sautent » à chaque nouvelle analyse.

## Données

Tout est stocké dans `%LOCALAPPDATA%\SentinelDemo`. Le dossier est modifiable dans Paramètres → Données.

| Élément | Emplacement |
|---|---|
| Base SQLite | `sentinel.db` |
| Photos des passages | `media/<jour>/` (`*_t.jpg` = vignettes) |
| Captures | `captures/` |
| Vidéos | `enregistrements/` |
| Configuration des zones | `zones.json` |
| Paramètres | `settings.json` |
| Journaux | `logs/` |

Les données plus anciennes que la durée de conservation (7 jours par défaut) sont supprimées au démarrage.

Confidentialité :
- Les personnes ne sont ré-identifiées que si le paquet contient le modèle du notebook 05b, et seulement par
  l'apparence globale (vêtements, silhouette), sans reconnaissance faciale. Le catalogue des personnes reste en mémoire le
  temps de la session : rien n'est écrit dans la base. Paramètres → Ré-identification permet de le désactiver.
- Leurs vignettes ne sont pas floutées : les vidéos de démonstration sont déjà anonymisées.
- L'option « Flouter les personnes » floute aussi l'affichage et les enregistrements.

La ré-identification des véhicules se fait par l'apparence, sans lecture de plaque.

### Options d'association de la Re-ID (paquet)

Le paquet peut activer trois options, choisies par le notebook 06 (véhicules) ou 05b (personnes) seulement si elles
améliorent le résultat sur le scénario de réglage. Elles sont lues dans le manifeste (`reid.association`,
`reid_personnes.association`) ; un paquet qui ne les contient pas fonctionne comme avant.

| Option | Effet dans le logiciel |
|---|---|
| Centrage par caméra | la moyenne des vecteurs de chaque source (apprise en direct, à partir de 10 passages) est retirée avant la comparaison ; tant qu'une source n'est pas apprise, la comparaison se fait sans centrage, avec le seuil `seuil_sans_options` |
| Expansion de requête | le passage cherché est enrichi par ses k identités les plus proches, puis comparé de nouveau |
| Temps de trajet appris | les écarts de temps entre deux sources sont relevés sur les reconnaissances sûres ; une fois 5 écarts connus, un candidat hors de la fenêtre habituelle est pénalisé |

Les vecteurs du catalogue restent bruts : une base remplie par une version précédente reste utilisable. Les options
actives sont affichées dans l'onglet Modèles et dans le journal au démarrage.

### Mettre à jour sans reconstruire le lanceur

| Changement | À refaire | Mise à jour chez l'utilisateur |
|---|---|---|
| Modèles, seuils, options d'association (notebooks 03 à 07) | publier le nouveau paquet (`publier.py --paquet …`) | automatique : le logiciel télécharge le paquet le plus récent au démarrage |
| Code du logiciel (`sentinel_demo/`) | augmenter `__version__`, `construire_exe.ps1 -Publier` | automatique : le lanceur installe la nouvelle version au lancement suivant |
| Lanceur (`lanceur/`) | `construire_exe.ps1 -Lanceur`, redistribuer l'exe | manuelle (rare) |

## Tests

```powershell
python -m pytest sentinel_demo\tests -q
```

Ils vérifient la logique « dernière image », les couleurs, les franchissements de ligne, les zones, la base et la
lecture du paquet. Aucun modèle n'est nécessaire.

## Organisation du code

| Fichier | Rôle |
|---|---|
| `app.py`, `__main__.py` | démarrage (paquet, GPU, écran de chargement) |
| `config.py` | paramètres (JSON) |
| `pack.py` | lecture et contrôle du paquet (manifest, sha256) |
| `core.py` | contrôleur central : sources, Re-ID, historique, événements, mesures, signaux Qt |
| `capture/` | emplacement « dernière image », thread de capture avec reconnexion |
| `inference/` | détecteur YOLO, trackers Ultralytics par classe, Re-ID et catalogue, thread d'analyse |
| `analytics/` | pistes, passages, événements, zones et lignes, couleur dominante, dessin des superpositions |
| `storage/` | base SQLite (WAL) et thread d'écriture |
| `ui/` | fenêtre principale (menus, blocs, dispositions), écran de chargement, page d'accueil, vues vidéo, blocs, fiches, paramètres, éditeur de zones |
| `tests/` | tests unitaires |

## Problèmes fréquents

| Problème | Solution |
|---|---|
| « Connexion… » ne passe jamais à « En direct » | Vérifiez l'adresse dans un navigateur ou VLC. Certains flux MJPEG demandent `http://…:80/…` explicitement. |
| Peu d'images/s | Profil Rapide, ou modèle léger / résolution plus faible. Vérifiez que la carte graphique est utilisée (barre d'état), que FP16 et le chevauchement sont activés (Paramètres → Matériel et performances). |
| Interface qui rame avec beaucoup de sources | Baissez le rafraîchissement de l'affichage (15 i/s) ou augmentez les threads de dessin. |
| `CUDA out of memory` | Gardez « Un seul modèle pour toutes les sources » activé, baissez la résolution ou prenez le modèle léger. |
| Erreur au chargement du détecteur | Installez la version d'Ultralytics indiquée par le paquet. |
