"""Ré-identification : modèle TorchScript + catalogue des objets déjà vus (un modèle et un catalogue pour les
véhicules, un autre pour les personnes si le paquet le contient)."""
from __future__ import annotations

import contextlib
import logging
import threading
import time
from dataclasses import dataclass, field

import cv2
import numpy as np

LOG = logging.getLogger("sentinel.reid")


class ReIDModel:
    def __init__(self, path, info: dict, device: str):
        import torch
        self.torch = torch
        self.device = device if device != "mps" else "cpu"
        self.model = torch.jit.load(str(path), map_location=self.device).eval()
        e = info.get("entree", {})
        self.hw = tuple(e.get("taille_hw", [256, 256]))
        self.mean = np.array(e.get("moyenne", [0.485, 0.456, 0.406]), np.float32)
        self.std = np.array(e.get("ecart_type", [0.229, 0.224, 0.225]), np.float32)
        self.flip = bool(info.get("sortie", {}).get("tta_flip_horizontal", True))
        self.dim = int(info.get("sortie", {}).get("dimension", 2048))
        self.lock = threading.Lock()

    def _prep(self, crops: list[np.ndarray]):
        h, w = self.hw
        lot = []
        for c in crops:
            # réduction avec filtrage (INTER_AREA) comme le Resize antialiasé de torchvision à l'entraînement : un
            # simple bilinéaire sur une grande imagette crée du crénelage et dégrade les vecteurs
            interp = cv2.INTER_AREA if c.shape[0] > h or c.shape[1] > w else cv2.INTER_LINEAR
            x = cv2.resize(c, (w, h), interpolation=interp)[:, :, ::-1].astype(np.float32) / 255.0
            lot.append((x - self.mean) / self.std)
        x = self.torch.from_numpy(np.stack(lot).transpose(0, 3, 1, 2).copy()).to(self.device)
        return x

    def embed(self, crops: list[np.ndarray]) -> np.ndarray:
        if not crops:
            return np.zeros((0, self.dim), np.float32)
        out = []
        torch = self.torch
        cuda = str(self.device).startswith("cuda")
        # demi-précision sur carte graphique (comme l'évaluation des notebooks) : ~2x plus rapide, même vecteur
        demi = torch.autocast("cuda", dtype=torch.float16) if cuda else contextlib.nullcontext()
        with self.lock, torch.no_grad(), demi:
            for i in range(0, len(crops), 32):
                x = self._prep(crops[i:i + 32])
                f = self.model(x)
                if self.flip:
                    f = f + self.model(torch.flip(x, dims=[3]))
                out.append(torch.nn.functional.normalize(f.float(), dim=1).cpu().numpy())
        return np.concatenate(out)

    def embed_mean(self, crops: list[np.ndarray], weights: list[float] | None = None) -> np.ndarray | None:
        if not crops:
            return None
        f = self.embed(crops)
        w = np.asarray(weights if weights is not None else np.ones(len(crops)), np.float32)
        v = (f * w[:, None]).sum(0)
        n = np.linalg.norm(v)
        return v / n if n > 0 else None


@dataclass
class Identity:
    gid: int
    vector: np.ndarray | None
    weight: float
    first_seen: float
    last_seen: float
    couleur: str = ""
    photo: str = ""
    nb_passages: int = 0
    sightings: list = field(default_factory=list)      # [(source_id, nom_source, debut, fin)]


class Gallery:
    """Catalogue des véhicules (identités globales), partagé entre toutes les sources."""

    def __init__(self, threshold: float, cross_source: bool, retention_h: float, next_gid: int = 1):
        self.threshold = threshold
        self.cross_source = cross_source
        self.retention_s = retention_h * 3600
        self.ids: dict[int, Identity] = {}
        self._next = next_gid
        self.lock = threading.Lock()

    def load(self, identities: list[Identity]) -> None:
        with self.lock:
            for i in identities:
                self.ids[i.gid] = i
                self._next = max(self._next, i.gid + 1)

    def new_gid(self) -> int:
        with self.lock:
            g = self._next
            self._next += 1
            return g

    @staticmethod
    def _chevauche(a0, a1, b0, b1) -> bool:
        return min(a1, b1) - max(a0, b0) > 0.5

    def match(self, vec: np.ndarray | None, source_id: int, start: float, end: float,
              exclude: set[int] | None = None) -> tuple[Identity | None, float]:
        if vec is None:
            return None, 0.0
        with self.lock:
            meilleur, sim_max = None, -1.0
            for ident in self.ids.values():
                if ident.vector is None or (exclude and ident.gid in exclude):
                    continue
                if not self.cross_source and not any(s[0] == source_id for s in ident.sightings):
                    continue
                # contrainte : deux passages simultanés sur la même source ne sont pas le même véhicule
                if any(s[0] == source_id and self._chevauche(start, end, s[2], s[3]) for s in ident.sightings):
                    continue
                sim = float(ident.vector @ vec)
                if sim > sim_max:
                    meilleur, sim_max = ident, sim
            if meilleur is not None and sim_max >= self.threshold:
                return meilleur, sim_max
            return None, sim_max

    def add_or_update(self, vec: np.ndarray | None, weight: float, source_id: int, source_name: str,
                      start: float, end: float, couleur: str, photo: str, ident: Identity | None = None) -> Identity:
        with self.lock:
            if ident is None:
                ident = Identity(gid=self._next, vector=vec, weight=weight, first_seen=start, last_seen=end,
                                 couleur=couleur, photo=photo)
                self._next += 1
                self.ids[ident.gid] = ident
            else:
                if vec is not None:
                    if ident.vector is None:
                        ident.vector = vec
                    else:
                        v = ident.vector * ident.weight + vec * weight
                        n = np.linalg.norm(v)
                        ident.vector = v / n if n > 0 else ident.vector
                ident.weight += weight
                ident.last_seen = max(ident.last_seen, end)
                if photo and not ident.photo:
                    ident.photo = photo
            ident.nb_passages += 1
            ident.sightings.append((source_id, source_name, start, end))
            return ident

    def similar(self, vec: np.ndarray | None, k: int = 10, exclude: int | None = None) -> list[tuple[Identity, float]]:
        if vec is None:
            return []
        with self.lock:
            out = [(i, float(i.vector @ vec)) for i in self.ids.values() if i.vector is not None and i.gid != exclude]
        return sorted(out, key=lambda t: -t[1])[:k]

    def prune(self, now: float | None = None) -> int:
        now = now or time.time()
        with self.lock:
            vieux = [g for g, i in self.ids.items() if now - i.last_seen > self.retention_s]
            for g in vieux:
                del self.ids[g]
        return len(vieux)
