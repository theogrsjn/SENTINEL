"""Ouverture des flux (MJPEG / HTTP, RTSP, fichier, webcam) et thread de capture avec reconnexion."""
from __future__ import annotations

import logging
import os
import platform
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2

from .latest_slot import LatestFrameSlot
from ..utils.timing import RateMeter

LOG = logging.getLogger("sentinel.capture")

# Options FFmpeg basse latence (lues par OpenCV à l'ouverture d'un flux)
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|fflags;nobuffer|flags;low_delay")


@dataclass
class SourceSpec:
    url: str
    name: str
    kind: str = "flux"        # "flux", "fichier", "webcam"

    @staticmethod
    def from_url(url: str, name: str = "") -> "SourceSpec":
        url = url.strip().strip('"')
        if url.isdigit():
            kind = "webcam"
        elif Path(url).expanduser().is_file():
            kind = "fichier"
        else:
            kind = "flux"
        if not name:
            if kind == "webcam":
                name = f"Webcam {url}"
            elif kind == "fichier":
                name = Path(url).stem
            else:
                hote = url.split("//")[-1].split("/")[0]
                name = hote or url[:30]
        return SourceSpec(url=url, name=name, kind=kind)

    @property
    def type_label(self) -> str:
        if self.kind == "flux":
            u = self.url.lower()
            if u.startswith("rtsp"):
                return "RTSP"
            if "mjpg" in u or "mjpeg" in u:
                return "MJPEG"
            return "HTTP"
        return {"fichier": "Fichier", "webcam": "Webcam"}[self.kind]


class CaptureThread(threading.Thread):
    """Lit la source en continu, à son propre rythme, et dépose chaque image dans l'emplacement « dernière image »."""

    def __init__(self, spec: SourceSpec, slot: LatestFrameSlot, settings, on_state: Callable[[str, str], None]):
        super().__init__(daemon=True, name=f"capture-{spec.name}")
        self.spec = spec
        self.slot = slot
        self.settings = settings
        self.on_state = on_state
        self._stop_evt = threading.Event()
        self.rate = RateMeter(2.0)
        self.width = self.height = 0
        self.nominal_fps = 0.0
        self.state = "connexion"
        self.wait_each_frame = False      # mode « toutes les images » (fichiers)
        self.boucle = 0                   # fichier lu en boucle : +1 à chaque retour au début

    # ----------------------------------------------------------------- outils
    def stop(self) -> None:
        self._stop_evt.set()
        self.slot.notify()

    def _set_state(self, state: str, msg: str = "") -> None:
        if state != self.state or msg:
            self.state = state
            try:
                self.on_state(state, msg)
            except Exception:
                LOG.exception("callback d'état")

    def _hw_params(self) -> list[int]:
        """Décodage par la carte graphique (D3D11 / VAAPI / CUDA selon le système) si demandé et disponible."""
        if not getattr(self.settings, "hw_decode", False):
            return []
        try:
            return [cv2.CAP_PROP_HW_ACCELERATION, cv2.VIDEO_ACCELERATION_ANY]
        except AttributeError:                       # OpenCV trop ancien
            return []

    def _open(self) -> cv2.VideoCapture | None:
        s = self.spec
        timeout_ms = int(self.settings.timeout_s * 1000)
        hw = self._hw_params()
        if s.kind == "webcam":
            backend = cv2.CAP_DSHOW if platform.system() == "Windows" else cv2.CAP_ANY
            cap = cv2.VideoCapture(int(s.url), backend)
        elif s.kind == "fichier":
            cap = None
            if hw:
                try:
                    cap = cv2.VideoCapture(str(Path(s.url).expanduser()), cv2.CAP_FFMPEG, hw)
                except (TypeError, cv2.error):
                    cap = None
                if cap is not None and not cap.isOpened():
                    cap = None
            if cap is None:
                cap = cv2.VideoCapture(str(Path(s.url).expanduser()))
        else:
            try:
                cap = cv2.VideoCapture(s.url, cv2.CAP_FFMPEG, [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, timeout_ms,
                                                               cv2.CAP_PROP_READ_TIMEOUT_MSEC, timeout_ms] + hw)
            except (TypeError, cv2.error):
                cap = cv2.VideoCapture(s.url, cv2.CAP_FFMPEG)
        if cap is None or not cap.isOpened():
            return None
        try:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        except cv2.error:
            pass
        self.nominal_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if not (0 < self.nominal_fps < 240):
            self.nominal_fps = 0.0
        return cap

    def _sleep(self, s: float) -> bool:
        return self._stop_evt.wait(s)

    # ------------------------------------------------------------------ boucle
    def run(self) -> None:
        attente = 1.0
        while not self._stop_evt.is_set():
            self._set_state("connexion", f"Connexion à {self.spec.url}")
            cap = self._open()
            if cap is None:
                if not self.settings.reconnect:
                    self._set_state("erreur", "Source injoignable")
                    return
                self._set_state("reconnexion", f"Source injoignable, nouvel essai dans {attente:.0f} s")
                if self._sleep(attente):
                    break
                attente = min(attente * 2, 30.0)
                continue
            attente = 1.0
            try:
                fin = self._read_loop(cap)
            finally:
                cap.release()
            if self._stop_evt.is_set():
                break
            if fin == "eof":
                if self.spec.kind == "fichier" and self.settings.file_loop:
                    # l'analyse le voit sur les images suivantes : elle clôt les pistes du tour précédent au lieu
                    # de relier la fin de la vidéo à son début (saut d'image)
                    self.boucle += 1
                    continue
                self._set_state("termine", "Fin de la vidéo")
                return
            if not self.settings.reconnect:
                self._set_state("erreur", "Flux interrompu")
                return
            self._set_state("reconnexion", f"Flux interrompu, reconnexion dans {attente:.0f} s")
            if self._sleep(attente):
                break
            attente = min(attente * 2, 30.0)
        self._set_state("arrete", "")

    def _read_loop(self, cap: cv2.VideoCapture) -> str:
        fichier = self.spec.kind == "fichier"
        temps_reel = fichier and self.settings.file_realtime
        fps = self.nominal_fps or 25.0
        t0, idx = time.monotonic(), 0
        echecs = 0
        premier = True
        while not self._stop_evt.is_set():
            if temps_reel:
                # la vidéo avance au rythme de l'horloge : les images en retard sont sautées (= éjectées)
                cible = int((time.monotonic() - t0) * fps)
                sautees = 0
                while idx < cible - 1:
                    if not cap.grab():
                        return "eof"
                    idx += 1
                    sautees += 1
                if sautees:
                    self.slot.add_skipped(sautees)
                attente = t0 + idx / fps - time.monotonic()
                if attente > 0 and self._sleep(attente):
                    return "stop"
            ok, frame = cap.read()
            if not ok or frame is None:
                if fichier:
                    return "eof"
                echecs += 1
                if echecs >= 3:
                    return "perdu"
                continue
            echecs = 0
            idx += 1
            now = time.monotonic()
            if premier:
                self.height, self.width = frame.shape[:2]        # résolution d'origine (affichée)
                self._set_state("en_cours", f"{self.width}x{self.height}")
                premier = False
            # images trop larges (4K…) réduites tout de suite : détection, dessin, relecture et mémoire en profitent
            lmax = int(getattr(self.settings, "max_frame_width", 0) or 0)
            if lmax and frame.shape[1] > lmax:
                h = int(round(frame.shape[0] * lmax / frame.shape[1]))
                frame = cv2.resize(frame, (lmax, h - h % 2), interpolation=cv2.INTER_AREA)
            self.rate.tick(now)
            seq = self.slot.put(frame, now, time.time(), self.boucle, idx if fichier else 0)
            if fichier and not temps_reel:
                while not self._stop_evt.is_set() and not self.slot.wait_taken(seq, 0.5):
                    pass
        return "stop"

    @property
    def fps(self) -> float:
        return self.rate.rate
