"""Chronométrage par étape (p50 / p95) et mesure de cadence."""
from __future__ import annotations

import threading
import time
from collections import deque

import numpy as np


class StageTimer:
    """Garde les N dernières durées (ms) de chaque étape du pipeline."""

    def __init__(self, n: int = 300):
        self._n = n
        self._data: dict[str, deque] = {}
        self._lock = threading.Lock()

    def add(self, stage: str, ms: float) -> None:
        with self._lock:
            self._data.setdefault(stage, deque(maxlen=self._n)).append(float(ms))

    def summary(self) -> dict[str, tuple[float, float]]:
        with self._lock:
            out = {}
            for k, v in self._data.items():
                if v:
                    a = np.fromiter(v, float)
                    out[k] = (float(np.percentile(a, 50)), float(np.percentile(a, 95)))
            return out

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


class RateMeter:
    """Cadence (événements par seconde) sur une fenêtre glissante."""

    def __init__(self, window_s: float = 2.0):
        self._w = window_s
        self._t: deque = deque()
        self._lock = threading.Lock()

    def tick(self, t: float | None = None) -> None:
        t = time.monotonic() if t is None else t
        with self._lock:
            self._t.append(t)
            while self._t and t - self._t[0] > self._w:
                self._t.popleft()

    @property
    def rate(self) -> float:
        with self._lock:
            if len(self._t) < 2:
                return 0.0
            now = time.monotonic()
            if now - self._t[-1] > self._w:
                return 0.0
            duree = self._t[-1] - self._t[0]
            return (len(self._t) - 1) / duree if duree > 0 else 0.0
