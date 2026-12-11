"""Thread unique d'écriture (base + images) : les threads d'analyse ne bloquent jamais sur le disque."""
from __future__ import annotations

import logging
import queue
import threading
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

LOG = logging.getLogger("sentinel.writer")


def save_jpeg(path: Path, img: np.ndarray, quality: int = 90, thumb: Path | None = None, thumb_h: int = 160) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if thumb is not None:
        h, w = img.shape[:2]
        th = min(thumb_h, h)
        t = cv2.resize(img, (max(1, int(w * th / max(h, 1))), th), interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(thumb), t, [cv2.IMWRITE_JPEG_QUALITY, 85])


class Writer(threading.Thread):
    def __init__(self, db, maxsize: int = 5000):
        super().__init__(daemon=True, name="ecriture")
        self.db = db
        self.q: queue.Queue = queue.Queue(maxsize=maxsize)
        self.perdus = 0

    def submit(self, fn: Callable, *args, **kw) -> None:
        try:
            self.q.put_nowait((fn, args, kw))
        except queue.Full:
            self.perdus += 1
            if self.perdus % 100 == 1:
                LOG.warning("File d'écriture pleine : %d écritures abandonnées", self.perdus)

    def run(self) -> None:
        """Traite la file par rafales : les requêtes consécutives de la base sont validées ensemble (un seul
        commit). Avant et après toute autre tâche (fichier, signal vers l'interface…), ce qui est en attente est
        validé : l'interface ne lit jamais une ligne pas encore écrite."""
        db = self.db
        fin = False
        while not fin:
            lot = [self.q.get()]
            while len(lot) < 500:
                try:
                    lot.append(self.q.get_nowait())
                except queue.Empty:
                    break
            db.defer_commits(True)
            try:
                for item in lot:
                    if item is None:
                        fin = True
                        break
                    fn, args, kw = item
                    base = getattr(fn, "__self__", None) is db
                    if not base:
                        db.commit()
                    try:
                        fn(*args, **kw)
                    except Exception:
                        LOG.exception("Erreur d'écriture")
                    if not base:
                        db.commit()
            finally:
                try:
                    db.defer_commits(False)
                except Exception:
                    LOG.exception("Validation des écritures")

    def stop(self, timeout: float = 10.0) -> None:
        self.q.put(None)
        self.join(timeout)

    @property
    def pending(self) -> int:
        return self.q.qsize()
