"""Couleur dominante d'un véhicule → nom en français."""
from __future__ import annotations

import cv2
import numpy as np

# couleur d'affichage (BGR) de chaque nom
SWATCH = {
    "blanc": (245, 245, 245), "argent": (192, 192, 192), "gris": (128, 128, 128), "noir": (25, 25, 25),
    "rouge": (40, 40, 210), "bordeaux": (40, 20, 120), "orange": (30, 140, 255), "marron": (30, 70, 120),
    "jaune": (40, 220, 240), "beige": (150, 200, 220), "vert": (60, 170, 60), "bleu": (200, 110, 30),
    "bleu foncé": (110, 40, 10), "violet": (160, 60, 130), "inconnue": (90, 90, 90),
}


def name_from_hsv(h: float, s: float, v: float) -> str:
    """h en [0,180), s et v en [0,255] (convention OpenCV)."""
    if v < 50:
        return "noir"
    if s < 45:
        if v > 200:
            return "blanc"
        if v > 140:
            return "argent"
        return "gris"
    if h < 9 or h >= 170:
        return "bordeaux" if v < 110 else "rouge"
    if h < 21:
        return "marron" if v < 140 else "orange"
    if h < 34:
        return "beige" if s < 110 else "jaune"
    if h < 85:
        return "vert"
    if h < 130:
        return "bleu foncé" if v < 100 else "bleu"
    return "violet"


def dominant_color(crop: np.ndarray) -> tuple[str, tuple[int, int, int]]:
    """Zone centrale de la carrosserie, k-means (k = 3) en HSV, plus grand groupe → nom."""
    if crop is None or crop.size == 0 or min(crop.shape[:2]) < 8:
        return "inconnue", SWATCH["inconnue"]
    h, w = crop.shape[:2]
    zone = crop[int(h * 0.3):int(h * 0.8), int(w * 0.15):int(w * 0.85)]   # évite toit / vitres / route
    if zone.size == 0:
        zone = crop
    petit = cv2.resize(zone, (48, 32), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(petit, cv2.COLOR_BGR2HSV).reshape(-1, 3).astype(np.float32)
    # la teinte est circulaire : coordonnées (cos, sin) pondérées par la saturation
    ang = hsv[:, 0] * (2 * np.pi / 180)
    feats = np.stack([np.cos(ang) * hsv[:, 1], np.sin(ang) * hsv[:, 1], hsv[:, 2]], 1).astype(np.float32)
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.0)
    try:
        _, labels, _ = cv2.kmeans(feats, 3, None, crit, 2, cv2.KMEANS_PP_CENTERS)
    except cv2.error:
        labels = np.zeros((len(feats), 1), np.int32)
    labels = labels.reshape(-1)
    k = int(np.bincount(labels).argmax())
    groupe = hsv[labels == k]
    a = np.arctan2(np.mean(np.sin(groupe[:, 0] * np.pi / 90)), np.mean(np.cos(groupe[:, 0] * np.pi / 90)))
    hue = (a * 90 / np.pi) % 180
    nom = name_from_hsv(hue, float(np.median(groupe[:, 1])), float(np.median(groupe[:, 2])))
    return nom, SWATCH[nom]
