"""Alignement des boîtes sur la vidéo affichée à ~30 i/s alors que l'analyse tourne à quelques images/s.

Deux modes d'affichage fluides :

- « synchro » (recommandé) : la vidéo est affichée avec un léger retard (≈ latence d'analyse + intervalle entre
  deux analyses, plafonné à 1,5 s). Pour chaque image affichée, on connaît les analyses juste avant et juste après :
  les boîtes sont interpolées entre les deux → elles collent aux objets et glissent sans saut.
- « fluide » : la vidéo est en direct (aucun retard). Les boîtes de la dernière analyse sont projetées à l'instant
  de l'image affichée grâce à la vitesse de chaque piste, puis lissées pour éviter les sauts quand une nouvelle
  analyse arrive. Plus réactif, mais une prédiction peut se tromper lors d'un changement brusque de direction.
"""
from __future__ import annotations

import threading
import time
from collections import deque

import numpy as np

RETARD_MAX = 1.5           # s : retard maximal de la vidéo en mode synchro
PROJECTION_MAX = 0.6       # s : au-delà, on ne projette plus une boîte (trop incertain)
LISSAGE_TAU = 0.08         # s : constante de temps du lissage en mode fluide


class OverlayTimeline:
    """Historique des superpositions (par instant de capture) et des images reçues, pour une source."""

    def __init__(self):
        self.lock = threading.Lock()
        self.version = 0                              # +1 à chaque analyse (sert à éviter les rendus inutiles)
        self.snaps: deque = deque(maxlen=16)          # (t_capture, {label: item})
        self.frames: deque = deque(maxlen=48)         # (t_capture, seq, frame)
        self.vel: dict[str, np.ndarray] = {}          # label -> vitesse (px/s) des 4 coins
        self.delay = 0.5                              # retard mesuré analyse (s), lissé
        self.interval = 0.3                           # intervalle entre analyses (s), lissé
        self._shown: dict[str, np.ndarray] = {}       # mode fluide : boîtes affichées (lissées)
        self._shown_t = 0.0
        self._last_seq = -1

    # ------------------------------------------------------------ alimentation
    def add_overlay(self, t_capture: float, items: list[dict]) -> None:
        """Appelé par le thread d'analyse à chaque image analysée."""
        now = time.monotonic()
        cur = {it["label"]: it for it in items}
        with self.lock:
            if self.snaps:
                t0, prev = self.snaps[-1]
                dt = t_capture - t0
                if dt > 1e-3:
                    self.interval += 0.2 * (min(dt, 2.0) - self.interval)
                    for lab, it in cur.items():
                        if lab in prev:
                            v = (np.asarray(it["box"], float) - np.asarray(prev[lab]["box"], float)) / dt
                            old = self.vel.get(lab)
                            self.vel[lab] = v if old is None else 0.5 * old + 0.5 * v
                    for lab in [k for k in self.vel if k not in cur]:
                        del self.vel[lab]
            self.delay += 0.2 * (min(now - t_capture, 3.0) - self.delay)
            self.snaps.append((t_capture, cur))
            self.version += 1

    def add_frame(self, pkt) -> None:
        """Appelé par l'interface (≈30 fois/s) avec la dernière image reçue."""
        if pkt is None or pkt.seq == self._last_seq:
            return
        self._last_seq = pkt.seq
        self.frames.append((pkt.t_capture, pkt.seq, pkt.frame))

    def target_delay(self) -> float:
        return min(RETARD_MAX, self.delay + self.interval + 0.05)

    # ------------------------------------------------------------ mode synchro
    def synced(self, now: float | None = None):
        """(image, t_capture, superpositions interpolées, retard) pour l'instant now - retard."""
        now = time.monotonic() if now is None else now
        t_d = now - self.target_delay()
        if not self.frames:
            return None
        frame, t_f = None, None
        for t, _seq, fr in self.frames:              # image la plus récente capturée avant t_d
            if t <= t_d:
                frame, t_f = fr, t
            else:
                break
        if frame is None:                             # pas encore assez d'historique : la plus ancienne
            t_f, _seq, frame = self.frames[0]
        while len(self.frames) > 2 and self.frames[1][0] <= t_d:
            self.frames.popleft()
        return frame, t_f, self.items_at(t_f), now - t_f

    def items_at(self, t: float) -> list[dict]:
        """Boîtes interpolées entre les deux analyses qui encadrent t (ou projetées après la dernière)."""
        with self.lock:
            snaps = list(self.snaps)
            vel = dict(self.vel)
        if not snaps:
            return []
        avant = next((s for s in reversed(snaps) if s[0] <= t), None)
        apres = next((s for s in snaps if s[0] > t), None)
        if avant is None:
            return list(apres[1].values())
        t0, s0 = avant
        if apres is None:
            return self._project(s0, vel, t - t0)
        t1, s1 = apres
        a = (t - t0) / max(t1 - t0, 1e-6)
        out = []
        for lab, it in s0.items():
            if lab in s1:
                b0 = np.asarray(it["box"], float)
                b1 = np.asarray(s1[lab]["box"], float)
                out.append({**(s1[lab] if a > 0.5 else it), "box": tuple(b0 + a * (b1 - b0))})
            elif a < 0.5:                             # objet qui disparaît : gardé jusqu'à mi-chemin
                out.append(it)
        for lab, it in s1.items():
            if lab not in s0 and a >= 0.5:          # objet qui apparaît : montré à partir de mi-chemin
                out.append(it)
        return out

    @staticmethod
    def _project(snap: dict, vel: dict, dt: float) -> list[dict]:
        dt = max(0.0, min(dt, PROJECTION_MAX))
        out = []
        for lab, it in snap.items():
            v = vel.get(lab)
            if v is None or dt == 0:
                out.append(it)
            else:
                out.append({**it, "box": tuple(np.asarray(it["box"], float) + v * dt)})
        return out

    # ------------------------------------------------------------ mode fluide (direct)
    def predicted(self, t_frame: float, now: float | None = None) -> list[dict]:
        """Boîtes projetées à l'instant de l'image en direct, lissées dans le temps."""
        now = time.monotonic() if now is None else now
        with self.lock:
            if not self.snaps:
                return []
            t0, snap = self.snaps[-1]
            vel = dict(self.vel)
        cibles = self._project(snap, vel, t_frame - t0)
        dt = now - self._shown_t if self._shown_t else 1.0
        self._shown_t = now
        k = min(1.0, dt / LISSAGE_TAU)
        out, vus = [], set()
        for it in cibles:
            lab = it["label"]
            cible = np.asarray(it["box"], float)
            prev = self._shown.get(lab)
            if prev is None or np.abs(cible - prev).max() > 0.5 * max(cible[2] - cible[0], cible[3] - cible[1], 1):
                box = cible                           # nouvel objet ou grand écart : pas de glissement
            else:
                box = prev + k * (cible - prev)
            self._shown[lab] = box
            vus.add(lab)
            out.append({**it, "box": tuple(box)})
        for lab in [x for x in self._shown if x not in vus]:
            del self._shown[lab]
        return out
