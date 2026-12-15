"""Lignes de comptage, zones (polygones), masque de zone utile (ROI) et calibration, par source."""
from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path

import cv2
import numpy as np

ZONE_KINDS = {
    "interdite": "Zone interdite (alerte à l'entrée)",
    "stationnement": "Stationnement surveillé (alerte si véhicule arrêté > seuil)",
    "maraudage": "Maraudage (alerte si personne présente > seuil)",
    "affluence": "Affluence (alerte si plus de N personnes)",
    "comptage": "Zone de comptage (statistiques seulement)",
    "roi": "Zone utile : rien n'est analysé en dehors",
}
# nom court (éditeur), unité du seuil (None = pas de seuil), seuil par défaut, classes concernées par défaut
ZONE_INFOS = {
    "interdite":     ("Interdite", None, 0.0, [0, 1]),
    "stationnement": ("Stationnement", "s", 60.0, [1]),
    "maraudage":     ("Maraudage", "s", 30.0, [0]),
    "affluence":     ("Affluence", "personnes", 10.0, [0]),
    "comptage":      ("Comptage", None, 0.0, [0, 1]),
    "roi":           ("Zone utile", None, 0.0, [0, 1]),
}
SENS_LIGNE = {"deux": "Les deux sens", "AB": "A → B seulement", "BA": "B → A seulement"}


@dataclass
class Line:
    name: str
    p1: tuple[float, float]           # coordonnées normalisées (0-1)
    p2: tuple[float, float]
    color: tuple[int, int, int] = (0, 200, 255)
    active: bool = True               # désactivée : ni comptage, ni affichage, ni événement
    classes: list[int] = field(default_factory=lambda: [0, 1])   # 0 personnes, 1 véhicules
    sens: str = "deux"                # sens comptés : "deux", "AB", "BA"
    evenement: bool = True            # un événement « Franchissement » à chaque passage (sinon : comptage seul)


@dataclass
class Zone:
    name: str
    points: list[tuple[float, float]]  # coordonnées normalisées
    kind: str = "interdite"
    seuil: float = 30.0                # secondes (stationnement / maraudage) ou nombre (affluence)
    classes: list[int] = field(default_factory=lambda: [0, 1])
    active: bool = True                # désactivée : ignorée par l'analyse et non dessinée


@dataclass
class SourceZones:
    lines: list[Line] = field(default_factory=list)
    zones: list[Zone] = field(default_factory=list)
    m_per_px: float = 0.0              # calibration (0 = pas de vitesse en km/h)

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "SourceZones":
        return SourceZones(
            lines=[Line(l["name"], tuple(l["p1"]), tuple(l["p2"]), tuple(l.get("color", (0, 200, 255))),
                        bool(l.get("active", True)), list(l.get("classes", [0, 1])),
                        l.get("sens", "deux") if l.get("sens") in SENS_LIGNE else "deux",
                        bool(l.get("evenement", True))) for l in d.get("lines", [])],
            zones=[Zone(z["name"], [tuple(p) for p in z["points"]], z.get("kind", "interdite"), float(z.get("seuil", 30)),
                        list(z.get("classes", [0, 1])), bool(z.get("active", True))) for z in d.get("zones", [])],
            m_per_px=float(d.get("m_per_px", 0.0)))

    def roi_polygons(self, w: int, h: int) -> list[np.ndarray]:
        return [to_px(z.points, w, h) for z in self.zones if z.kind == "roi" and z.active and len(z.points) >= 3]


def to_px(points, w: int, h: int) -> np.ndarray:
    return np.array([[p[0] * w, p[1] * h] for p in points], np.float32)


def point_in_poly(pt: tuple[float, float], poly_px: np.ndarray) -> bool:
    return cv2.pointPolygonTest(poly_px.reshape(-1, 1, 2), (float(pt[0]), float(pt[1])), False) >= 0


def _cross(o, a, b) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def segment_crossing(prev, cur, a, b) -> int:
    """0 si le déplacement prev→cur ne coupe pas le segment [a, b] ; +1 / -1 selon le sens du franchissement."""
    d1, d2 = _cross(a, b, prev), _cross(a, b, cur)
    d3, d4 = _cross(prev, cur, a), _cross(prev, cur, b)
    if ((d1 > 0) != (d2 > 0)) and d1 != 0 and d2 != 0 and ((d3 > 0) != (d4 > 0)):
        return 1 if d2 > 0 else -1
    return 0


class ZoneStore:
    """Zones de chaque source, sauvegardées dans zones.json (clé = adresse de la source)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        try:
            self._data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._data = {}

    def get(self, key: str) -> SourceZones:
        with self._lock:
            return SourceZones.from_dict(self._data.get(key, {}))

    def set(self, key: str, zones: SourceZones) -> None:
        with self._lock:
            self._data[key] = zones.to_dict()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8")
