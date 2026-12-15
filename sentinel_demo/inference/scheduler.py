"""Ordonnanceur de détection : un seul thread parle à la carte graphique.

Chaque source dépose sa demande (image, détecteur, seuil) ; le thread regroupe les demandes en attente qui utilisent
le même détecteur et les mêmes réglages en **un seul lot** (`batch_max` images au plus), lance un passage du modèle,
puis rend à chaque source ses détections. Avec plusieurs caméras, la carte graphique traite donc 4, 8… images d'un
coup au lieu de les enchaîner une par une, et les threads des sources restent libres pour le suivi et l'analytique
(processeur) pendant ce temps.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque

import numpy as np

LOG = logging.getLogger("sentinel.scheduler")


class DetectionJob:
    __slots__ = ("detector", "frame", "conf", "classes", "done", "result", "error", "t_submit", "t_start", "t_end",
                 "prep", "prep_ms")

    def __init__(self, detector, frame: np.ndarray, conf: float, classes: list[int]):
        self.detector, self.frame, self.conf, self.classes = detector, frame, conf, tuple(classes)
        self.prep, self.prep_ms = None, 0.0            # image déjà préparée par le thread de la source
        self.done = threading.Event()
        self.result = None
        self.error: BaseException | None = None
        self.t_submit = time.perf_counter()
        self.t_start = self.t_end = 0.0

    def key(self) -> tuple:
        return id(self.detector), round(float(self.conf), 4), self.classes

    def wait(self, timeout: float | None = None):
        """Détections (DetArray, durées) ; relance l'erreur du modèle le cas échéant."""
        if not self.done.wait(timeout):
            raise TimeoutError("détection trop longue")
        if self.error is not None:
            raise self.error
        return self.result

    @property
    def queue_ms(self) -> float:
        return max(0.0, (self.t_start - self.t_submit) * 1000)


class DetectionScheduler:
    def __init__(self, batch_max_fn):
        self._batch_max = batch_max_fn            # lu à chaque lot : réglable à chaud
        self._jobs: deque[DetectionJob] = deque()
        self._cond = threading.Condition()
        self._stop = False
        self.lots = 0
        self.images = 0
        self.t = threading.Thread(target=self._run, name="detection-gpu", daemon=True)
        self.t.start()

    def submit(self, detector, frame: np.ndarray, conf: float, classes: list[int]) -> DetectionJob:
        job = DetectionJob(detector, frame, conf, classes)
        # préparation de l'image (processeur) ICI, dans le thread de la source, avant d'entrer dans la file : le
        # thread de la carte graphique n'a plus qu'à envoyer l'image et lancer le réseau
        prep = getattr(detector, "prepare", None)
        if prep is not None:
            t = time.perf_counter()
            try:
                job.prep = prep(frame)
            except Exception:                              # noqa: BLE001 - le détecteur préparera lui-même
                job.prep = None
            job.prep_ms = (time.perf_counter() - t) * 1000
        with self._cond:
            if self._stop:
                job.error = RuntimeError("ordonnanceur arrêté")
                job.done.set()
                return job
            self._jobs.append(job)
            self._cond.notify()
        return job

    @property
    def mean_batch(self) -> float:
        return self.images / self.lots if self.lots else 0.0

    def close(self) -> None:
        with self._cond:
            self._stop = True
            restants = list(self._jobs)
            self._jobs.clear()
            self._cond.notify_all()
        for j in restants:
            j.error = RuntimeError("ordonnanceur arrêté")
            j.done.set()
        self.t.join(3)

    def _next_batch(self) -> list[DetectionJob]:
        with self._cond:
            self._cond.wait_for(lambda: self._jobs or self._stop, 0.5)
            if self._stop or not self._jobs:
                return []
            n = max(1, int(self._batch_max() or 1))
            premier = self._jobs.popleft()
            lot, garder = [premier], deque()
            while self._jobs and len(lot) < n:
                j = self._jobs.popleft()
                (lot if j.key() == premier.key() else garder).append(j)
            garder.extend(self._jobs)
            self._jobs = garder
            return lot

    def _run(self) -> None:
        while True:
            lot = self._next_batch()
            if not lot:
                if self._stop:
                    return
                continue
            t0 = time.perf_counter()
            for j in lot:
                j.t_start = t0
            try:
                det = lot[0].detector
                res = det.predict_batch([j.frame for j in lot], lot[0].conf, list(lot[0].classes),
                                        [j.prep for j in lot])
                for j, r in zip(lot, res):
                    if j.prep is not None and isinstance(r[1], dict):   # durée de préparation : comptée à part
                        r[1]["pretraitement"] = r[1].get("pretraitement", 0.0) + j.prep_ms
                    j.result = r
            except BaseException as e:                     # noqa: BLE001 - rendu à chaque source
                if len(lot) > 1:
                    LOG.warning("Lot de %d images refusé (%s) : traitement image par image", len(lot), e)
                    for j in lot:
                        try:
                            j.result = j.detector.predict(j.frame, j.conf, list(j.classes))
                        except BaseException as e2:        # noqa: BLE001
                            j.error = e2
                else:
                    for j in lot:
                        j.error = e
            t1 = time.perf_counter()
            self.lots += 1
            self.images += len(lot)
            for j in lot:
                j.t_end = t1
                j.frame = j.prep = None                    # libère les images au plus tôt
                j.done.set()
