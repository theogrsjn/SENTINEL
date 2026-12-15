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


class Association:
    """Options d'association lues dans le manifeste (`reid.association`, `reid_personnes.association`), choisies par
    le notebook 06 (véhicules) ou 05b (personnes) seulement si elles améliorent le résultat sur le scénario de
    réglage. Toutes sont désactivées quand le paquet ne les contient pas (anciens paquets) :
      - centrage par caméra : la moyenne des vecteurs d'une caméra (éclairage, point de vue, fond) est retirée avant
        la comparaison ; elle est apprise en direct, source par source ;
      - expansion de la requête (alpha-QE) : le vecteur cherché est enrichi par ses plus proches identités connues,
        puis la recherche est refaite (approximation en ligne du re-ranking) ;
      - temps de trajet appris sans étiquettes : les écarts de temps entre deux caméras sont relevés sur les
        reconnaissances sûres ; une fois connus, un candidat hors de la fenêtre habituelle est pénalisé."""

    def __init__(self, d: dict | None, seuil: float):
        d = d or {}
        self.centrage = bool(d.get("centrage_camera", False))
        self.centrage_n_min = max(2, int(d.get("centrage_n_min", 10)))
        self.qe_k = max(0, int(d.get("expansion_k", 0)))
        self.qe_alpha = float(d.get("expansion_alpha", 3.0))
        p = d.get("prior_temps") or {}
        self.prior = bool(p.get("actif", False))
        self.penalite = float(p.get("penalite", 0.10))
        self.marge_forte = float(p.get("marge_forte", 0.15))
        self.trajet_n_min = max(2, int(p.get("n_min", 5)))
        q = p.get("quantiles") or [0.1, 0.9]
        self.q_bas, self.q_haut = float(q[0]), float(q[1])
        self.marge_min_s = float(p.get("marge_min_s", 5.0))
        # seuil des comparaisons sans centrage (source dont la moyenne n'est pas encore apprise)
        self.seuil_sans_options = d.get("seuil_sans_options")

    @property
    def actif(self) -> bool:
        return self.centrage or self.qe_k > 0 or self.prior

    def resume(self) -> str:
        if not self.actif:
            return "aucune"
        parts = []
        if self.centrage:
            parts.append("centrage par caméra")
        if self.qe_k:
            parts.append(f"expansion de requête (k={self.qe_k})")
        if self.prior:
            parts.append("temps de trajet appris")
        return ", ".join(parts)


def _norm(v: np.ndarray) -> np.ndarray | None:
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-9 else None


class Gallery:
    """Catalogue des véhicules (identités globales), partagé entre toutes les sources.

    Les vecteurs des identités restent BRUTS (moyenne pondérée des passages, comme avant) : les options
    d'association (classe Association) s'appliquent au moment de la comparaison. Une base remplie par une version
    précédente reste donc utilisable, et les moyennes par caméra peuvent évoluer sans recalculer le catalogue."""

    MAX_ECARTS = 200          # écarts de temps gardés par paire de caméras
    MAX_N_MOYENNE = 500       # au-delà, la moyenne d'une caméra devient glissante (s'adapte jour / nuit)

    def __init__(self, threshold: float, cross_source: bool, retention_h: float, next_gid: int = 1,
                 association: dict | None = None):
        self.threshold = threshold
        self.cross_source = cross_source
        self.retention_s = retention_h * 3600
        self.ids: dict[int, Identity] = {}
        self._next = next_gid
        self.lock = threading.Lock()
        self.assoc = Association(association, threshold)
        self._moy: dict[int, np.ndarray] = {}           # source -> moyenne des vecteurs bruts de ses passages
        self._n: dict[int, int] = {}
        self._ecarts: dict[tuple[int, int], list[float]] = {}   # (source précédente, source) -> écarts (s)
        self._fenetres: dict[tuple[int, int], tuple[float, float]] = {}

    def set_association(self, association: dict | None) -> None:
        with self.lock:
            self.assoc = Association(association, self.threshold)

    @property
    def seuil_brut(self) -> float:
        """Seuil des comparaisons sur vecteurs bruts (sans centrage) : mise en relief, sources pas encore apprises."""
        if self.assoc.centrage and self.assoc.seuil_sans_options is not None:
            return float(self.assoc.seuil_sans_options)
        return self.threshold

    def load(self, identities: list[Identity]) -> None:
        with self.lock:
            for i in identities:
                self.ids[i.gid] = i
                self._next = max(self._next, i.gid + 1)
                # amorce des moyennes par caméra : une identité vue par une seule source est un échantillon de
                # cette source (évite de repartir de zéro à chaque lancement)
                srcs = {s[0] for s in i.sightings}
                if self.assoc.centrage and i.vector is not None and len(srcs) == 1:
                    self._apprendre_source(i.vector, next(iter(srcs)))

    def new_gid(self) -> int:
        with self.lock:
            g = self._next
            self._next += 1
            return g

    @staticmethod
    def _chevauche(a0, a1, b0, b1) -> bool:
        return min(a1, b1) - max(a0, b0) > 0.5

    # ------------------------------------------------------------ centrage par caméra
    def _apprendre_source(self, vec: np.ndarray, sid: int) -> None:
        n = self._n.get(sid, 0) + 1
        self._n[sid] = n
        m = self._moy.get(sid)
        self._moy[sid] = vec.astype(np.float32).copy() if m is None else m + (vec - m) / min(n, self.MAX_N_MOYENNE)

    def _mu(self, sid: int) -> np.ndarray | None:
        return self._moy.get(sid) if self._n.get(sid, 0) >= self.assoc.centrage_n_min else None

    def _mu_ident(self, ident: Identity) -> np.ndarray | None:
        """Moyenne des caméras où l'identité a été vue (son vecteur brut est la moyenne de ses passages)."""
        mus = []
        for s in ident.sightings:
            m = self._mu(s[0])
            if m is None:
                return None
            mus.append(m)
        return np.mean(mus, axis=0) if mus else None

    # ------------------------------------------------------------ temps de trajet
    def _fenetre(self, cle: tuple[int, int]) -> tuple[float, float] | None:
        if cle in self._fenetres:
            return self._fenetres[cle]
        e = self._ecarts.get(cle)
        if not e or len(e) < self.assoc.trajet_n_min:
            return None
        lo, hi = np.quantile(e, [self.assoc.q_bas, self.assoc.q_haut])
        marge = max(self.assoc.marge_min_s, 0.5 * float(hi - lo))
        f = (float(lo) - marge, float(hi) + marge)
        self._fenetres[cle] = f
        return f

    @staticmethod
    def _precedent(ident: Identity, source_id: int, start: float) -> tuple | None:
        """Dernier passage de l'identité sur une AUTRE source, terminé avant (ou peu après) le début de celui-ci."""
        avant = [s for s in ident.sightings if s[0] != source_id and s[2] <= start]
        return max(avant, key=lambda s: s[3]) if avant else None

    def _penalite_temps(self, ident: Identity, source_id: int, start: float) -> float:
        if not self.assoc.prior:
            return 0.0
        prec = self._precedent(ident, source_id, start)
        if prec is None:
            return 0.0
        f = self._fenetre((prec[0], source_id))
        if f is None:
            return 0.0
        ecart = start - prec[3]
        return self.assoc.penalite if (ecart < f[0] or ecart > f[1]) else 0.0

    def _noter_trajet(self, ident: Identity, source_id: int, start: float) -> None:
        prec = self._precedent(ident, source_id, start)
        if prec is None:
            return
        cle = (prec[0], source_id)
        e = self._ecarts.setdefault(cle, [])
        e.append(start - prec[3])
        if len(e) > self.MAX_ECARTS:
            del e[0]
        self._fenetres.pop(cle, None)

    def fenetres_trajet(self) -> dict[tuple[int, int], tuple[float, float, int]]:
        """Fenêtres apprises (pour l'affichage) : (source précédente, source) -> (min s, max s, échantillons)."""
        with self.lock:
            out = {}
            for cle, e in self._ecarts.items():
                f = self._fenetre(cle)
                if f is not None:
                    out[cle] = (f[0], f[1], len(e))
            return out

    # ------------------------------------------------------------ recherche
    def match(self, vec: np.ndarray | None, source_id: int, start: float, end: float,
              exclude: set[int] | None = None) -> tuple[Identity | None, float]:
        ident, sim, _marge = self.match_detail(vec, source_id, start, end, exclude)
        return ident, sim

    def match_detail(self, vec: np.ndarray | None, source_id: int, start: float, end: float,
                     exclude: set[int] | None = None) -> tuple[Identity | None, float, float]:
        """(identité retenue ou None, similarité, marge au-dessus du seuil). Les candidats sont classés par marge :
        une comparaison centrée et une comparaison brute n'ont pas le même seuil."""
        if vec is None:
            return None, 0.0, -1.0
        a = self.assoc
        with self.lock:
            mu_q = self._mu(source_id) if a.centrage else None
            q_c = _norm(vec - mu_q) if mu_q is not None else None
            cands = []                   # (identité, espace, vecteur comparé, seuil)
            for ident in self.ids.values():
                if ident.vector is None or (exclude and ident.gid in exclude):
                    continue
                if not self.cross_source and not any(s[0] == source_id for s in ident.sightings):
                    continue
                # contrainte : deux passages simultanés sur la même source ne sont pas le même véhicule
                if any(s[0] == source_id and self._chevauche(start, end, s[2], s[3]) for s in ident.sightings):
                    continue
                g_c = None
                if q_c is not None:
                    mu_g = self._mu_ident(ident)
                    g_c = _norm(ident.vector - mu_g) if mu_g is not None else None
                if g_c is not None:
                    cands.append((ident, "c", g_c, self.threshold))
                else:
                    cands.append((ident, "b", ident.vector, self.seuil_brut))
            if not cands:
                return None, -1.0, -1.0
            requetes = {"c": q_c, "b": vec}
            sims = np.array([float(g @ requetes[e]) for _i, e, g, _s in cands], np.float32)
            if a.qe_k > 0:
                # expansion : chaque espace a sa requête enrichie par ses k meilleurs candidats, puis on recompare
                for esp in ("c", "b"):
                    idx = [k for k, c in enumerate(cands) if c[1] == esp]
                    if not idx or requetes[esp] is None:
                        continue
                    top = sorted(idx, key=lambda k: -sims[k])[: a.qe_k]
                    q = requetes[esp] + sum(max(float(sims[k]), 0.0) ** a.qe_alpha * cands[k][2] for k in top)
                    q = _norm(q)
                    if q is not None:
                        for k in idx:
                            sims[k] = float(cands[k][2] @ q)
            meilleur, sim_max, marge_max = None, -1.0, -9.0
            for k, (ident, _e, _g, seuil) in enumerate(cands):
                marge = float(sims[k]) - seuil - self._penalite_temps(ident, source_id, start)
                if marge > marge_max:
                    meilleur, sim_max, marge_max = ident, float(sims[k]), marge
            if meilleur is not None and marge_max >= 0:
                return meilleur, sim_max, marge_max
            return None, sim_max, marge_max

    def add_or_update(self, vec: np.ndarray | None, weight: float, source_id: int, source_name: str,
                      start: float, end: float, couleur: str, photo: str, ident: Identity | None = None,
                      marge: float | None = None) -> Identity:
        """Ajoute un passage terminé. `marge` : marge de la reconnaissance (match_detail) ; une reconnaissance sûre
        sert à apprendre le temps de trajet entre les deux caméras."""
        with self.lock:
            if vec is not None and self.assoc.centrage:
                self._apprendre_source(vec, source_id)
            if ident is not None and self.assoc.prior and marge is not None and marge >= self.assoc.marge_forte:
                self._noter_trajet(ident, source_id, start)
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
