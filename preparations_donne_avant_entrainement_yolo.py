from ultralytics import YOLO
from pathlib import Path
import cv2, numpy as np, yaml


chemin_datasets= Path(r"Z:\SentinelVision\datasets")
dossier_sortie  = Path(r"C:\yolo_data\sentinel") #En local sur PC. Lire milliers de petites images sur le réseau ->très lent.

#on def un premier dictionnaire pour accéder aux datasets et à leurs paramètres via leur nom. Plus explicite que de passer par des listes (vu qu'on passerait par la position)
acces_dataset = {
    "MOT17":    (chemin_datasets / "MOT17" / "train",    0, 5),
    "MOT20":    (chemin_datasets / "MOT20" / "train",    0, 5),
    "CityFlow": (chemin_datasets / "CityFlow" / "train", 1, 10),
}

#on def deuxième dictionnaire pour les classes en suivant la même logique que pour le premier dictionnaire. 
classe = {0: "personne", 1: "vehicule"}


#model = YOLO("yolo26s.pt") (pas besoin de charger le modèle ici, on le fera dans le script d'entraînement, mais je le laisse ici pour info)

#fonction qui va permettre de lister les datasets et les séquences disponibles dans le dossier "datasets" et de les afficher à l'utilisateur.
def lister_sequences(): 

    sequences=[]
    for nom_dataset in acces_dataset :
        info_dataset = acces_dataset[nom_dataset]
        for fichier_gt in sorted (info_dataset[0].rglob("gt/gt.txt")):
            dossier_sequence = fichier_gt.parent.parent
            if nom_dataset == "MOT17" and not dossier_sequence.name.endswith("SDP") : 
                continue
            if nom_dataset == "CityFlow":
                nom_sequence = f"{nom_dataset}_{dossier_sequence.parent.name}_{dossier_sequence.name}"
            else:
                nom_sequence = f"{nom_dataset}_{dossier_sequence.name}"

            sequences.append({ #ajoute un dictionnaire pour chaque séquence avec les informations nécessaires et le range dans la liste sequences.
                "nom_dataset": nom_dataset,
                "nom_sequence": nom_sequence,
                "dossier_sequence": dossier_sequence,
                "fichier_gt": fichier_gt,
                "classe" :info_dataset[1],
                "une_image_sur": info_dataset[2]
            })
    return sequences

def separer_train_val_test(sequences): 
    proportions = {"train": 0.6, "val": 0.2, "test": 0.2}
    sequences_par_classe = {}
    for sequence in sequences:
        nombre_annotations = len(lire_gt(sequence["fichier_gt"], sequence["nom_dataset"]))
        sequences_par_classe.setdefault(sequence["classe"], []).append((sequence, nombre_annotations))

    sequences_par_split = {split: [] for split in proportions}
    for sequences_classe in sequences_par_classe.values():
        sequences_classe.sort(key=lambda element: (-element[1], element[0]["nom_sequence"]))
        total_annotations = sum(nombre for _, nombre in sequences_classe)
        annotations_cible = {
            split: total_annotations * proportion
            for split, proportion in proportions.items()
        }
        annotations_par_split = {split: 0 for split in proportions}

        for index, (sequence, nombre_annotations) in enumerate(sequences_classe):
            splits_vides = [
                split for split in proportions
                if not any(seq["classe"] == sequence["classe"] for seq in sequences_par_split[split])
            ]
            sequences_restantes = len(sequences_classe) - index
            splits_candidats = splits_vides if sequences_restantes == len(splits_vides) else list(proportions)

            def cout_ajout(split):
                cible = max(annotations_cible[split], 1)
                avant = annotations_par_split[split]
                apres = avant + nombre_annotations
                return ((apres - cible) / cible) ** 2 - ((avant - cible) / cible) ** 2

            meilleur_split = min(splits_candidats, key=cout_ajout)
            sequences_par_split[meilleur_split].append(sequence)
            annotations_par_split[meilleur_split] += nombre_annotations

    return sequences_par_split

#fonction qui permet de lire les fichiers gt.txt et de garder uniquement les annotations qui nous intéressent (confiance=1 et classe=1 pour les datasets MOT). On ne 
#garde pas les annotations avec une confiance de 0 car elles sont considérées comme bruitées par les annotateurs eux-mêmes.
#YOLO ne peut pas lire les fichiers gt.txt directement, il faut donc les convertir en fichiers txt au format YOLO.
def lire_gt(fichier_gt,nom_dataset) : 

    annotations=np.loadtxt(fichier_gt, delimiter=',',ndmin=2) #ndmin=2 pour forcer le retour d'un tableau 2D même si une seule ligne est présente.
    annotations_a_garder = annotations  # par défaut (CityFlow) on garde tout
    if nom_dataset.startswith("MOT") : 
        colonne_conf=annotations[:,6] #colonne 6 correspond à la colonne de confiance pour les datasets MOT
        colonne_classe=annotations[:,7] #colonne 7 correspond à la colonne de classe pour les datasets MOT
        annotations_a_garder=annotations[(colonne_conf==1) & (colonne_classe==1)]
    return annotations_a_garder

#fonction qui va permettre de trier les boites image par image car YOLO travaille image par image et non pas sur l'ensemble de la séquence. On va donc créer un dictionnaire avec pour chaque image, la liste des boites qui lui correspondent.
def trier_boites_par_image(annotations_a_garder) :

    boites_par_image={}
    for numero_image in np.unique(annotations_a_garder[:,0]) : #pr chaque numero d image qui existe
        boites_de_cette_image = annotations_a_garder[annotations_a_garder[:, 0] == numero_image] #je prends les lignes qui portent ce numéro
        boites_par_image[int(numero_image)] = boites_de_cette_image #je les range dans le dictionnaire
    return boites_par_image

#fonction qui va permettre de convertir les coordonnées des boites du format MOT (x,y,w,h) au format YOLO (x_center, y_center, w, h) et de normaliser les coordonnées par rapport à la taille de l'image.
def convertir_boites_format_yolo(boites, classe, largeur_image, hauteur_image) :

    boites_yolo=[]
    for boite in boites :  #une boite = une ligne d'une tableau np
        gauche, haut, largeur, hauteur =boite[2], boite[3], boite[4], boite[5]
        # On coupe la boîte pour qu'elle ne dépasse pas de l'image (YOLO accepte pas les boîtes qui dépassent de l'image)
        x_min = max(gauche, 0)
        y_min = max(haut, 0)
        x_max = min(gauche + largeur, largeur_image)
        y_max = min(haut + hauteur, hauteur_image)
 
        # On ignore les boîtes minuscules (moins de 2 pixels)
        if (x_max - x_min) < 2 or (y_max - y_min) < 2:
            continue

        #normalisation pour YOLO
        x_center = (x_min + x_max) / 2 / largeur_image
        y_center = (y_min + y_max) / 2 / hauteur_image
        largeur_norm = (x_max - x_min) / largeur_image
        hauteur_norm = (y_max - y_min) / hauteur_image
        
        boites_yolo.append(f"{classe} {x_center:.6f} {y_center:.6f} {largeur_norm:.6f} {hauteur_norm:.6f}")
    return boites_yolo


#tt ce qu'on a fait avant sert à préparer les données pour YOLO pr qu'il puisse les lire. Mais comme YOLO est un autre modèle, il faut maintenant sauvegarder les images
#et les labels (ce qui correspond aux boites au format YOLO) dans le dossier de sortie pr que YOLO puisse y accéder. YOLO a besoin de deux choses : l'image en jpg et le
#label en txt. 
#On va donc créer une fonction qui va permettre de sauvegarder les images et les labels dans le dossier de sortie. On va créer un sous-dossier pour chaque
#split (train, val, test) et on va sauvegarder les images et les labels dans ces sous-dossiers.
def sauvegarder_image_et_labels(split, nom_fichier, image, boite_format_yolo):
    chemin_image = dossier_sortie / "images" / split / f"{nom_fichier}.jpg"
    chemin_label = dossier_sortie / "labels" / split / f"{nom_fichier}.txt"
    cv2.imwrite(str(chemin_image), image)
    chemin_label.write_text("\n".join(boite_format_yolo))

#appelle fonctions dans l'ordre sur datasets de MOT17 et MOT20pour convertir les séquences en images et labels YOLO. 
def convertir_sequence_avec_images(sequence, split, boites_par_image):
    # MOT17 / MOT20 : les images sont déjà extraites dans le dossier img1
    dossier_images = sequence["dossier_sequence"] / "img1"
    for numero_image, boites in boites_par_image.items():
        if numero_image % sequence["une_image_sur"] != 0:
            continue  # on saute les images pour éviter les quasi-doublons
        image = cv2.imread(str(dossier_images / f"{numero_image:06d}.jpg"))
        if image is None:  # image introuvable
            continue
        hauteur_image, largeur_image = image.shape[:2]
        boites_yolo = convertir_boites_format_yolo(boites, sequence["classe"], largeur_image, hauteur_image)
        if boites_yolo:  # on ne sauvegarde pas une image sans boîte
            nom_fichier = f"{sequence['nom_sequence']}_{numero_image:06d}"
            sauvegarder_image_et_labels(split, nom_fichier, image, boites_yolo)

#appelle fonctions dans l'ordre sur datasets de CityFlow pour convertir les séquences en images et labels YOLO.
def convertir_sequence_video(sequence, split, boites_par_image):
    # CityFlow : une seule vidéo .avi, on la lit image par image
    video = cv2.VideoCapture(str(sequence["dossier_sequence"] / "vdo.avi"))
    numero_image = 0
    while True:
        lecture_ok, image = video.read()
        if not lecture_ok:  # fin de la vidéo
            break
        numero_image += 1  # le gt.txt commence à l'image 1
        if numero_image % sequence["une_image_sur"] != 0:
            continue
        if numero_image not in boites_par_image:  # aucune boîte pour cette image
            continue
        hauteur_image, largeur_image = image.shape[:2]
        boites_yolo = convertir_boites_format_yolo(boites_par_image[numero_image], sequence["classe"], largeur_image, hauteur_image)
        if boites_yolo:
            nom_fichier = f"{sequence['nom_sequence']}_{numero_image:06d}"
            sauvegarder_image_et_labels(split, nom_fichier, image, boites_yolo)
    video.release()

#fonction principale qui lit le gt.txt, trie les boîtes par image, puis choisit la bonne méthode selon le dataset
def convertir_sequence(sequence, split):
    
    annotations_a_garder = lire_gt(sequence["fichier_gt"], sequence["nom_dataset"])
    boites_par_image = trier_boites_par_image(annotations_a_garder)
    if (sequence["dossier_sequence"] / "img1").exists():
        convertir_sequence_avec_images(sequence, split, boites_par_image)
    elif (sequence["dossier_sequence"] / "vdo.avi").exists():
        convertir_sequence_video(sequence, split, boites_par_image)
    print(split, sequence["nom_sequence"], "Ok")

#il faut mtn créer le fichier data.yaml qui va permettre à YOLO de savoir où se trouvent les images et les labels (les données)

def creer_fichier_yaml():
    data_yaml = {
        "path": str(dossier_sortie),
        "train": "images/train",
        "val": "images/val",
        "test": "images/test",
        "names" : classe
    }
    with open(dossier_sortie / "data.yaml", "w") as fichier : 
        yaml.safe_dump(data_yaml, fichier, sort_keys=False)


#PROGRAMME PRINCIPAL, LE MAIN :

def main() : 

    sequences = lister_sequences()
    print(len(sequences), "séquences trouvées")
 
    sequences_par_split = separer_train_val_test(sequences)
 
    for split, sequences_du_split in sequences_par_split.items():
        (dossier_sortie / "images" / split).mkdir(parents=True, exist_ok=True)
        (dossier_sortie / "labels" / split).mkdir(parents=True, exist_ok=True)
 
        for sequence in sequences_du_split:
            convertir_sequence(sequence, split)
 
    creer_fichier_yaml()
    print("Terminé :", dossier_sortie)
 
 
if __name__ == "__main__":
    main()
    
