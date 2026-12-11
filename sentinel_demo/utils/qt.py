"""Conversions image numpy ↔ Qt."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtGui import QImage, QPixmap


def to_qimage(bgr: np.ndarray) -> QImage:
    """Copie indépendante (utilisable depuis n'importe quel thread)."""
    img = np.ascontiguousarray(bgr)
    h, w = img.shape[:2]
    if img.ndim == 2:
        return QImage(img.data, w, h, w, QImage.Format.Format_Grayscale8).copy()
    return QImage(img.data, w, h, 3 * w, QImage.Format.Format_BGR888).copy()


def thumb_of(path: str | Path) -> Path:
    p = Path(path)
    return p.with_name(p.stem + "_t.jpg")


_cache: dict[str, QPixmap] = {}


def pixmap(path: str | Path | None, height: int = 0, version: str = "") -> QPixmap | None:
    """Pixmap mis en cache (à appeler depuis le thread de l'interface)."""
    if not path:
        return None
    key = f"{path}|{height}|{version}"
    pm = _cache.get(key)
    if pm is None:
        pm = QPixmap(str(path))
        if pm.isNull():
            return None
        if height and pm.height() != height:
            pm = pm.scaledToHeight(height)
        if len(_cache) > 3000:
            _cache.clear()
        _cache[key] = pm
    return pm


def forget(path: str | Path) -> None:
    for k in [k for k in _cache if k.startswith(f"{path}|")]:
        del _cache[k]
