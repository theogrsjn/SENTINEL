"""Vidéo lue en boucle : continuité des objets d'un tour au suivant.

Quand la vidéo repart du début, le tracker est réinitialisé et chaque objet reçoit une nouvelle piste. Pour un
fichier, on sait pourtant exactement où il est : au même numéro d'image que lors du tour précédent, à la même place.
Chaque piste d'un nouveau tour est donc rattachée à la piste du tour précédent qui occupait la même boîte au même
instant de la vidéo (recouvrement des boîtes), sans dépendre de la ré-identification. Le logiciel s'en sert pour
garder la mise en relief d'un objet suivi d'un tour à l'autre.
"""
from __future__ import annotations

import numpy as np

IOU_MIN = 0.4          # recouvrement minimal entre la boîte du nouveau tour et celle du tour précédent
TOLERANCE = 3          # écart toléré en numéro d'image (images sautées en lecture temps réel)
ESSAIS_MAX = 20        # images analysées avant d'abandonner pour une piste sans correspondant
MAX_POSITIONS = 20000  # images mémorisées par tour (au-delà : plus de mémoire, vidéos longues)


def _iou(b: np.ndarray, boxes: np.ndarray) -> np.ndarray:
    x1 = np.maximum(b[0], boxes[:, 0])
    y1 = np.maximum(b[1], boxes[:, 1])
    x2 = np.minimum(b[2], boxes[:, 2])
    y2 = np.minimum(b[3], boxes[:, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    aire = (b[2] - b[0]) * (b[3] - b[1]) + (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1]) - inter
    return inter / np.maximum(aire, 1e-6)


class LoopMemory:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.cur: dict[int, tuple[list, list, np.ndarray]] = {}    # image -> (uids, classes, boîtes xyxy)
        self.prev: dict[int, tuple[list, list, np.ndarray]] = {}
        self.done: dict[str, str | None] = {}                     # piste du tour actuel -> piste du tour précédent
        self.essais: dict[str, int] = {}

    def new_tour(self) -> None:
        """La vidéo repart du début : le tour qui s'achève devient la référence."""
        self.prev, self.cur = self.cur, {}
        self.done.clear()
        self.essais.clear()

    def observe(self, pos: int, items: list[dict]) -> list[tuple[dict, str]]:
        """Enregistre les objets de l'image `pos` (numéro dans le fichier) et renvoie les nouvelles correspondances
        (objet du tour actuel, uid de la même piste au tour précédent)."""
        if pos <= 0:
            return []
        objets = [it for it in items if it.get("confirmed") and it.get("uid") and it.get("box") is not None]
        if objets and len(self.cur) < MAX_POSITIONS:
            self.cur[pos] = ([it["uid"] for it in objets], [int(it.get("cls", 1)) for it in objets],
                             np.array([np.asarray(it["box"], np.float32)[:4] for it in objets], np.float32))
        if not self.prev:
            return []
        voisins = [self.prev[p] for p in range(pos - TOLERANCE, pos + TOLERANCE + 1) if p in self.prev]
        liens = []
        for it in objets:
            uid = it["uid"]
            if uid in self.done:
                continue
            b, cls = np.asarray(it["box"], np.float32)[:4], int(it.get("cls", 1))
            meilleur, iou_max = None, IOU_MIN
            for uids, classes, boxes in voisins:
                ious = _iou(b, boxes)
                for k in np.argsort(-ious)[:3]:
                    if classes[k] == cls and ious[k] >= iou_max:
                        meilleur, iou_max = uids[k], float(ious[k])
                        break
            if meilleur is not None:
                self.done[uid] = meilleur
                liens.append((it, meilleur))
            else:
                self.essais[uid] = self.essais.get(uid, 0) + 1
                if self.essais[uid] >= ESSAIS_MAX:
                    self.done[uid] = None
        return liens
