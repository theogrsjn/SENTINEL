"""Emplacement « dernière image » : la capture y dépose chaque image, l'analyse prend toujours la plus récente.

Une image déposée puis remplacée avant d'avoir été prise par l'analyse est **éjectée** (comptée dans `dropped`) :
aucune file d'attente, donc aucun retard qui s'accumule, quelle que soit la vitesse du PC.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass

import numpy as np


@dataclass
class FramePacket:
    seq: int
    frame: np.ndarray
    t_capture: float      # time.monotonic() à la réception
    wall: float           # heure murale (time.time())
    boucle: int = 0       # fichier lu en boucle : numéro du tour (change quand la vidéo repart du début)
    pos: int = 0          # fichier : numéro de l'image dans la vidéo (1 = première) ; 0 = flux en direct


class LatestFrameSlot:
    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._packet: FramePacket | None = None
        self._taken_seq = 0
        self.produced = 0
        self.consumed = 0
        self.dropped = 0

    def put(self, frame: np.ndarray, t_capture: float, wall: float, boucle: int = 0, pos: int = 0) -> int:
        with self._cond:
            if self._packet is not None and self._packet.seq != self._taken_seq:
                self.dropped += 1                      # l'image précédente n'a jamais été analysée
            seq = (self._packet.seq if self._packet else 0) + 1
            self._packet = FramePacket(seq, frame, t_capture, wall, boucle, pos)
            self.produced += 1
            self._cond.notify_all()
            return seq

    def add_skipped(self, n: int) -> None:
        """Images sautées avant même d'atteindre l'emplacement (lecture de fichier en temps réel)."""
        with self._cond:
            self.dropped += n
            self.produced += n

    def get_newer(self, last_seq: int, timeout: float = 0.5) -> FramePacket | None:
        """Attend une image plus récente que `last_seq` et la marque comme prise."""
        with self._cond:
            if not self._cond.wait_for(lambda: self._packet is not None and self._packet.seq > last_seq, timeout):
                return None
            p = self._packet
            self._taken_seq = p.seq
            self.consumed += 1
            return p

    def peek(self) -> FramePacket | None:
        """Dernière image sans la marquer comme prise (affichage fluide)."""
        with self._cond:
            return self._packet

    def wait_taken(self, seq: int, timeout: float = 0.5) -> bool:
        """Mode « toutes les images » : attendre que l'analyse ait pris l'image `seq`."""
        with self._cond:
            return self._cond.wait_for(lambda: self._taken_seq >= seq, timeout)

    def notify(self) -> None:
        with self._cond:
            self._cond.notify_all()

    @property
    def drop_ratio(self) -> float:
        return self.dropped / self.produced if self.produced else 0.0

    def reset_counters(self) -> None:
        with self._cond:
            self.produced = self.consumed = self.dropped = 0
