import os
import shutil
from collections import defaultdict
from pathlib import Path

import numpy as np
import yaml
from tqdm import tqdm
from ultralytics import YOLO
import gdown

import zipfile
import gdown

# ----------------------------------------------------------------------------
# PARAMÈTRES
# ----------------------------------------------------------------------------
ZIP = Path("C:/dev/SENTINEL/yolo_data.zip")
DATA_DIR = Path("C:/dev/SENTINEL/dataset")

# Téléchargement + dézippage seulement s'ils n'ont pas déjà été faits
if not ZIP.exists():
    gdown.download(id="1r3clV7vmkJLXE2b_GQMvGvjz5wkM1YtV", output=str(ZIP))
if not DATA_DIR.exists():
    with zipfile.ZipFile(ZIP) as z:
        z.extractall(DATA_DIR)

SRC = DATA_DIR / "yolo_data" / "sentinel"             # dataset actuel (jamais modifié)
DST = Path("C:/dev/SENTINEL/sentinel_pseudo")         # nouveau dataset complété             # nouveau dataset complété (HORS de /content/dataset, qui est supprimé par la cellule unzip)

SPLITS = ["train", "val", "test"]
SPLITS_A_COMPLETER = ["train", "val", "test"]         # mets ["train"] pour garder val/test d'origine

CONF = 0.5            # confiance minimale d'une détection COCO pour l'ajouter
IMGSZ = 960
IOU_MAX = 0.4         # on n'ajoute pas une boîte qui recoupe une boîte existante (IoU)
INCLUS_MAX = 0.7      # ... ni une boîte presque entièrement contenue dans une boîte existante
TAILLE_MIN_PX = 12    # ... ni une boîte trop petite (largeur ou hauteur en pixels)

# classes COCO -> nos classes (0 = personne, 1 = véhicule). Moto/vélo volontairement exclus (ambigus).
COCO_VERS_NOTRE_CLASSE = {0: 0, 2: 1, 5: 1, 7: 1}     # person, car, bus, truck
A_COMPLETER = {"MOT": {1}, "CityFlow": {0, 1}}
NOMS_CLASSES = {0: "personne", 1: "vehicule"}


# ----------------------------------------------------------------------------
# OUTILS
# ----------------------------------------------------------------------------
def lire_labels(chemin):
    """Retourne (lignes brutes, boîtes xyxy normalisées) d'un fichier label YOLO."""
    lignes = []
    if chemin.exists():
        lignes = [l for l in chemin.read_text().splitlines() if l.strip()]
    if not lignes:
        return [], np.zeros((0, 4))
    a = np.array([[float(v) for v in l.split()[1:5]] for l in lignes])
    xyxy = np.c_[a[:, 0] - a[:, 2] / 2, a[:, 1] - a[:, 3] / 2,
                 a[:, 0] + a[:, 2] / 2, a[:, 1] + a[:, 3] / 2]
    return lignes, xyxy


def recouvrement(boite, autres):
    """IoU, et part de `boite` contenue dans chaque boîte de `autres`."""
    ix1 = np.maximum(boite[0], autres[:, 0])
    iy1 = np.maximum(boite[1], autres[:, 1])
    ix2 = np.minimum(boite[2], autres[:, 2])
    iy2 = np.minimum(boite[3], autres[:, 3])
    inter = np.clip(ix2 - ix1, 0, None) * np.clip(iy2 - iy1, 0, None)
    aire_b = (boite[2] - boite[0]) * (boite[3] - boite[1])
    aire_a = (autres[:, 2] - autres[:, 0]) * (autres[:, 3] - autres[:, 1])
    iou = inter / (aire_b + aire_a - inter + 1e-9)
    inclus = inter / (aire_b + 1e-9)
    return iou, inclus


def completer_image(resultat, boites_existantes, classes_a_completer):
    """Retourne les lignes YOLO à AJOUTER pour cette image."""
    if len(resultat.boxes) == 0:
        return []
    h, w = resultat.orig_shape
    conf = resultat.boxes.conf.cpu().numpy()
    cls = resultat.boxes.cls.cpu().numpy().astype(int)
    xyxyn = resultat.boxes.xyxyn.cpu().numpy()

    boites = boites_existantes.copy()
    ajouts = []
    for i in np.argsort(-conf):                      # les plus sûres d'abord
        notre_classe = COCO_VERS_NOTRE_CLASSE.get(cls[i])
        if notre_classe is None or notre_classe not in classes_a_completer:
            continue
        b = xyxyn[i]
        if (b[2] - b[0]) * w < TAILLE_MIN_PX or (b[3] - b[1]) * h < TAILLE_MIN_PX:
            continue
        if len(boites):
            iou, inclus = recouvrement(b, boites)
            if iou.max() > IOU_MAX or inclus.max() > INCLUS_MAX:
                continue                              # déjà annotée (ou doublon d'un ajout)
        boites = np.vstack([boites, b])
        xc, yc = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        ajouts.append(f"{notre_classe} {xc:.6f} {yc:.6f} {b[2] - b[0]:.6f} {b[3] - b[1]:.6f}")
    return ajouts


def lier_ou_copier(src, dst):
    """Lien physique (aucun espace disque en plus), sinon copie."""
    if dst.exists():
        return
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


# ----------------------------------------------------------------------------
# PROGRAMME PRINCIPAL
# ----------------------------------------------------------------------------
def main():
    if DST.exists():
        raise SystemExit(f"{DST} existe déjà : supprime-le (!rm -rf) ou change DST.")

    model = YOLO("yolo26s.pt")                        # COCO d'origine : pas de biais de nos labels incomplets
    stats = defaultdict(int)

    for split in SPLITS:
        dossier_img = DST / "images" / split
        dossier_lab = DST / "labels" / split
        dossier_img.mkdir(parents=True, exist_ok=True)
        dossier_lab.mkdir(parents=True, exist_ok=True)

        images = sorted((SRC / "images" / split).glob("*.jpg"))
        for img in images:
            lier_ou_copier(img, dossier_img / img.name)

        if split not in SPLITS_A_COMPLETER:           # split laissé tel quel
            for img in images:
                shutil.copy2(SRC / "labels" / split / f"{img.stem}.txt", dossier_lab / f"{img.stem}.txt")
            continue

        resultats = model.predict(
            source=str(SRC / "images" / split), stream=True, conf=CONF, imgsz=IMGSZ,
            classes=list(COCO_VERS_NOTRE_CLASSE), batch=16, verbose=False,
        )
        for r in tqdm(resultats, total=len(images), desc=split):
            img = Path(r.path)
            lignes, boites = lire_labels(SRC / "labels" / split / f"{img.stem}.txt")
            dataset = "MOT" if img.name.startswith("MOT") else "CityFlow"
            ajouts = completer_image(r, boites, A_COMPLETER[dataset])

            stats[(split, dataset, "images")] += 1
            stats[(split, dataset, "origine")] += len(lignes)
            for l in ajouts:
                stats[(split, dataset, int(l.split()[0]))] += 1
            (dossier_lab / f"{img.stem}.txt").write_text("\n".join(lignes + ajouts))

    with open(DST / "data.yaml", "w") as f:
        yaml.safe_dump({"path": str(DST), "train": "images/train", "val": "images/val",
                        "test": "images/test", "names": NOMS_CLASSES}, f, sort_keys=False)

    print(f"\n{'split':<7}{'dataset':<10}{'images':>8}{'annot. origine':>16}{'+ personnes':>13}{'+ véhicules':>13}")
    for split in SPLITS_A_COMPLETER:
        for dataset in ("MOT", "CityFlow"):
            if stats[(split, dataset, "images")]:
                print(f"{split:<7}{dataset:<10}{stats[(split, dataset, 'images')]:>8}"
                      f"{stats[(split, dataset, 'origine')]:>16}"
                      f"{stats[(split, dataset, 0)]:>13}{stats[(split, dataset, 1)]:>13}")
    print("\nTerminé. data.yaml :", DST / "data.yaml")


main()


