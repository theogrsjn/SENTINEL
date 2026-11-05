import random
from pathlib import Path
import cv2
import matplotlib.pyplot as plt

DST = Path("C:/dev/SENTINEL/sentinel_pseudo")
split = "val"
N = 100
random.seed(0)

def lire(label):
    return [l for l in label.read_text().splitlines() if l.strip()]

def afficher(chemin, lignes, titre, vue=None):
    img = cv2.cvtColor(cv2.imread(str(chemin)), cv2.COLOR_BGR2RGB)
    h, w = img.shape[:2]
    for l in lignes:
        _, xc, yc, bw, bh = map(float, l.split())
        cv2.rectangle(img, (int((xc-bw/2)*w), int((yc-bh/2)*h)),
                      (int((xc+bw/2)*w), int((yc+bh/2)*h)), (0, 255, 0), 2)
    plt.clf()
    ax = plt.gca()
    ax.imshow(img)
    ax.set_xticks(range(0, w + 1, 100)); ax.set_xticks(range(0, w + 1, 25), minor=True)
    ax.set_yticks(range(0, h + 1, 100)); ax.set_yticks(range(0, h + 1, 25), minor=True)
    ax.grid(which="major", color="yellow", alpha=0.7, linewidth=0.8)
    ax.grid(which="minor", color="white", alpha=0.3, linewidth=0.4)
    ax.tick_params(labeltop=True, labelright=True, labelsize=7)
    if vue:
        ax.set_xlim(vue[0], vue[2]); ax.set_ylim(vue[3], vue[1])
    ax.set_title(titre)
    plt.tight_layout(); plt.draw(); plt.pause(0.1)
    return w, h

def main():
    images = sorted((DST / "images" / split).glob("CityFlow_*.jpg"))
    echantillon = random.sample(images, N)
    plt.ion(); plt.figure(figsize=(20, 11))
    k, vue = 0, None
    while k < N:
        chemin = echantillon[k]
        label = DST / "labels" / split / f"{chemin.stem}.txt"
        lignes = lire(label)
        titre = f"{k+1}/{N}  {chemin.name}"
        w, h = afficher(chemin, lignes, titre, vue)
        while True:
            s = input("x1 y1 x2 y2 | v x1 y1 x2 y2 = zoom | v = dézoom | l | d N | z | p | Entrée | q : ").strip()
            if s == "":
                k += 1; vue = None; break
            if s == "p":
                k = max(0, k - 1); vue = None; break
            if s == "q":
                return
            if s == "l":
                for i, l in enumerate(lignes):
                    print(i, l)
                continue
            if s.startswith("v"):
                p = s.split()[1:]
                vue = tuple(map(float, p)) if len(p) == 4 else None
                afficher(chemin, lignes, titre, vue)
                continue
            if s.startswith("d "):
                del lignes[int(s.split()[1])]
            elif s == "z":
                lignes = lignes[:-1]
            else:
                x1, y1, x2, y2 = map(float, s.split())
                lignes.append(f"1 {(x1+x2)/2/w:.6f} {(y1+y2)/2/h:.6f} {(x2-x1)/w:.6f} {(y2-y1)/h:.6f}")
            label.write_text("\n".join(lignes))
            afficher(chemin, lignes, titre, vue)

main()