"""Trackers Ultralytics utilisés directement, avec la cadence d'analyse réellement mesurée.

Comme des images sont éjectées, l'intervalle entre deux images analysées varie : la mémoire d'une piste perdue
est donc exprimée en **secondes** et convertie en nombre d'images selon la cadence mesurée (`max_time_lost`).
"""
from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import yaml

from .detector import DetArray

LOG = logging.getLogger("sentinel.tracking")

try:
    from ultralytics.trackers.track import TRACKER_MAP
except Exception:                                   # anciennes versions
    from ultralytics.trackers import BOTSORT, BYTETracker
    TRACKER_MAP = {"bytetrack": BYTETracker, "botsort": BOTSORT}
try:
    from ultralytics.utils import IterableSimpleNamespace
except Exception:
    from types import SimpleNamespace as IterableSimpleNamespace


def tracker_type_of(path: Path) -> str:
    try:
        return str(yaml.safe_load(Path(path).read_text(encoding="utf-8")).get("tracker_type", "?"))
    except Exception:
        return "?"


class ClassTracker:
    """Un tracker pour une classe d'une source."""

    def __init__(self, cfg_path: Path, buffer_s: float, gmc: bool, fps: float = 10.0):
        cfg = yaml.safe_load(Path(cfg_path).read_text(encoding="utf-8")) or {}
        if "with_reid" in cfg:
            cfg["with_reid"] = False                 # la Re-ID est faite à part (modèle dédié aux véhicules)
        if "gmc_method" in cfg and not gmc:
            cfg["gmc_method"] = "none"
        self.cfg = cfg
        self.type = str(cfg.get("tracker_type", "bytetrack"))
        if self.type not in TRACKER_MAP:
            LOG.warning("Tracker %s indisponible dans cette version d'Ultralytics : bytetrack utilisé", self.type)
            self.type = "bytetrack"
            cfg["tracker_type"] = "bytetrack"
        if buffer_s is None or buffer_s < 0:
            # valeur réglée au notebook 04 : track_buffer est un nombre d'images, qu'Ultralytics interprète à 30 i/s
            # (max_time_lost = frame_rate / 30 x track_buffer, frame_rate = 30 dans model.track)
            buffer_s = float(cfg.get("track_buffer", 30)) / 30.0
        self.buffer_s = buffer_s
        self._fps = 0.0
        try:                                         # Ultralytics >= 8.4 : plus d'argument frame_rate
            self.tracker = TRACKER_MAP[self.type](args=IterableSimpleNamespace(**cfg))
        except TypeError:
            self.tracker = TRACKER_MAP[self.type](args=IterableSimpleNamespace(**cfg), frame_rate=30)
        self.set_rate(fps)

    def set_rate(self, fps: float) -> None:
        fps = max(float(fps), 0.5)
        if self._fps and abs(fps - self._fps) / self._fps < 0.15:
            return
        self._fps = fps
        n = max(1, int(round(self.buffer_s * fps)))
        for attr in ("max_time_lost", "max_frames_lost"):    # nom selon la version / le tracker
            if hasattr(self.tracker, attr):
                setattr(self.tracker, attr, n)

    def update(self, det: DetArray, frame: np.ndarray) -> np.ndarray:
        """Renvoie un tableau (N, >=7) : x1, y1, x2, y2, id, score, classe, [indice]."""
        try:
            out = self.tracker.update(det, frame)
        except TypeError:
            out = self.tracker.update(det)
        out = np.asarray(out, dtype=np.float32)
        if out.size == 0:
            return np.zeros((0, 8), np.float32)
        return out.reshape(len(out), -1)

    def reset(self) -> None:
        try:
            self.tracker.reset()
        except Exception:
            pass
