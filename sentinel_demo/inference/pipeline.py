"""Thread d'analyse d'une source : dernière image → détection → tracking → analytique → publication.

Aucune file d'images : le thread prend toujours la plus récente image disponible ; celles arrivées pendant le
traitement et déjà remplacées sont éjectées par `LatestFrameSlot`.
"""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

import cv2
import numpy as np

from ..analytics import render
from ..analytics.loop_memory import LoopMemory
from ..analytics.motion import OverlayTimeline
from ..analytics.vehicles import TrackManager, TrackObs
from ..analytics.zones import SourceZones, point_in_poly
from ..capture.latest_slot import LatestFrameSlot
from ..capture.source import CaptureThread, SourceSpec
from ..utils.timing import RateMeter, StageTimer

LOG = logging.getLogger("sentinel.pipeline")


class Recorder:
    """Enregistrement mp4 de la vidéo annotée, découpé en fichiers de N minutes."""

    def __init__(self, folder: Path, name: str, fps: float, split_min: int):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.name = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)
        self.fps = max(1.0, min(float(fps or 10), 60.0))
        self.split_s = max(1, split_min) * 60
        self.writer = None
        self.t0 = 0.0
        self.size = None
        self.files: list[Path] = []
        self.lock = threading.Lock()

    def write(self, img: np.ndarray) -> None:
        with self.lock:
            h, w = img.shape[:2]
            if self.writer is None or time.time() - self.t0 > self.split_s or self.size != (w, h):
                self._open(w, h)
            self.writer.write(img)

    def _open(self, w: int, h: int) -> None:
        if self.writer is not None:
            self.writer.release()
        p = self.folder / f"{self.name}_{time.strftime('%Y%m%d_%H%M%S')}.mp4"
        self.writer = cv2.VideoWriter(str(p), cv2.VideoWriter_fourcc(*"mp4v"), self.fps, (w, h))
        self.t0, self.size = time.time(), (w, h)
        self.files.append(p)
        LOG.info("Enregistrement : %s", p)

    def close(self) -> None:
        with self.lock:
            if self.writer is not None:
                self.writer.release()
                self.writer = None


class SourceRuntime:
    """Tout ce qui concerne une source : capture, analyse, état, mesures, superpositions."""

    def __init__(self, sid: int, spec: SourceSpec, settings, conf_thresholds: dict[int, float]):
        self.sid = sid
        self.spec = spec
        self.slot = LatestFrameSlot()
        self.capture: CaptureThread | None = None
        self.worker: AnalysisWorker | None = None
        self.manager = TrackManager(sid, spec.name, settings, conf_thresholds)
        self.trackers: dict = {}
        self.need_tracker_reset = True
        self.boucle = 0                          # tour de lecture (fichier en boucle) des images analysées
        self.loop = LoopMemory()                 # continuité des objets d'un tour de la vidéo au suivant
        self.paused = False
        self.timer = StageTimer()
        self.analysis_rate = RateMeter(3.0)
        self.last_overlay: list = []
        self.timeline = OverlayTimeline()          # alignement boîtes / vidéo fluide
        self.last_hud: dict = {}
        self.last_annotated = None               # dernière image de vue (ViewImage) en mode « images analysées »
        self.recorder: Recorder | None = None
        self.state, self.state_msg = "connexion", ""
        self.background_saved = False
        self.detector = None                     # détecteur propre (si modèle non partagé)
        self.det_run: str | None = None          # run du détecteur utilisé (mode « un modèle par caméra »)
        self.errors = 0
        self._prev_counts = (0, 0)

    @property
    def zones(self) -> SourceZones:
        return self.manager.zones

    def drop_delta(self) -> float:
        """Part d'images éjectées depuis le dernier appel."""
        p, d = self.slot.produced, self.slot.dropped
        p0, d0 = self._prev_counts
        self._prev_counts = (p, d)
        return (d - d0) / (p - p0) if p > p0 else 0.0


class AnalysisWorker(threading.Thread):
    """Analyse d'une source, en deux temps qui se chevauchent :

    1. `_start` : la dernière image est confiée à l'ordonnanceur de détection (carte graphique, en lot avec les
       autres sources) ;
    2. `_finish` : quand les détections reviennent, suivi, analytique, Re-ID et images de relecture (processeur).

    Avec `pipeline_overlap`, la détection de l'image suivante est lancée AVANT de traiter l'image courante : la carte
    graphique et le processeur travaillent en même temps au lieu de s'attendre.
    """

    def __init__(self, core, rt: SourceRuntime):
        super().__init__(daemon=True, name=f"analyse-{rt.spec.name}")
        self.core = core
        self.rt = rt
        self._stop_evt = threading.Event()
        self._derniere = 0.0

    def stop(self) -> None:
        self._stop_evt.set()
        self.rt.slot.notify()

    def _trop_tot(self) -> float:
        """Attente imposée par « Analyses par seconde max » (0 si aucune)."""
        m = self.core.settings.max_fps_analyse
        return max(0.0, self._derniere + 1.0 / m - time.monotonic()) if m > 0 else 0.0

    def _start(self, pkt):
        core, rt = self.core, self.rt
        self._derniere = time.monotonic()
        t0 = time.perf_counter()
        job = core.scheduler.submit(core.detector_for(rt), pkt.frame, core.conf_detection_for(rt),
                                    core.active_classes())
        return pkt, job, time.monotonic(), t0

    def run(self) -> None:
        rt, s = self.rt, self.core.settings
        last_seq = 0
        en_cours = None                                  # (pkt, job, m0, t0) dont la détection est lancée
        while not self._stop_evt.is_set():
            if rt.paused:
                if en_cours is not None:
                    self._safe_finish(en_cours)
                    en_cours = None
                self._stop_evt.wait(0.1)
                continue
            if en_cours is None:
                pkt = rt.slot.get_newer(last_seq, 0.3)
                if pkt is None:
                    continue
                last_seq = pkt.seq
                attente = self._trop_tot()
                if attente > 0:
                    self._stop_evt.wait(attente)
                    continue                            # entre-temps une image plus récente est arrivée
                en_cours = self._start(pkt)
                continue
            suivant = None
            if s.pipeline_overlap and self._trop_tot() == 0:
                pkt = rt.slot.get_newer(last_seq, 0)    # sans attendre : seulement si une image est déjà là
                if pkt is not None:
                    last_seq = pkt.seq
                    suivant = self._start(pkt)
            self._safe_finish(en_cours)
            en_cours = suivant
        if en_cours is not None:
            try:
                en_cours[1].wait(2)
            except Exception:
                pass
        LOG.info("Analyse arrêtée : %s", rt.spec.name)

    def _safe_finish(self, item) -> None:
        rt = self.rt
        try:
            self._finish(*item)
            rt.errors = 0
        except Exception:
            rt.errors += 1
            if rt.errors in (1, 10) or rt.errors % 100 == 0:
                LOG.exception("Erreur d'analyse sur %s (%d)", rt.spec.name, rt.errors)
            self._stop_evt.wait(min(0.05 * rt.errors, 1.0))

    def _finish(self, pkt, job, m0, t0) -> None:
        core, rt, s = self.core, self.rt, self.core.settings
        frame = pkt.frame
        H, W = frame.shape[:2]
        if pkt.boucle != rt.boucle:
            # la vidéo est repartie du début : sans cela, le tracker relierait les dernières positions aux
            # premières (faux rapprochements) et garderait des pistes fantômes pendant sa mémoire. Les pistes du
            # tour précédent sont clôturées tout de suite : leur identité (Re-ID) est connue avant le nouveau tour.
            rt.boucle = pkt.boucle
            rt.need_tracker_reset = True
            rt.loop.new_tour()
        if rt.need_tracker_reset:
            core.build_trackers(rt)
        classes = core.active_classes()
        dets, speed = job.wait(30)
        t1 = time.perf_counter()

        rois = rt.zones.roi_polygons(W, H)
        if rois and len(dets):
            garder = np.array([any(point_in_poly(((b[0] + b[2]) / 2, b[3]), p) for p in rois) for b in dets.xyxy], bool)
            dets = dets[garder]

        fps = rt.analysis_rate.rate or (rt.capture.fps if rt.capture else 10.0) or 10.0
        obs: list[TrackObs] = []
        for cls, trk in list(rt.trackers.items()):
            if cls not in classes:
                continue
            trk.set_rate(fps)
            tr = trk.update(dets[dets.cls == cls], frame)
            for row in tr:
                obs.append(TrackObs(int(row[4]), cls, row[:4].astype(np.float32).copy(), float(row[5])))
        t2 = time.perf_counter()

        mono = time.monotonic()
        out = rt.manager.update(obs, frame, pkt.wall, mono)
        core.handle_output(rt, out, frame)
        t3 = time.perf_counter()

        rt.analysis_rate.tick()
        personnes, vehicules = rt.manager.counts_present(mono)
        rt.last_overlay = rt.manager.overlay(mono, pkt.wall)
        rt.timeline.add_overlay(pkt.t_capture, rt.last_overlay)
        if pkt.pos:
            # vidéo en boucle : chaque nouvelle piste est rattachée à la même piste du tour précédent (même image,
            # même place) ; un objet mis en relief le reste donc d'un tour à l'autre, même sans Re-ID
            for it, ancien in rt.loop.observe(pkt.pos, rt.last_overlay):
                e = core.watch.link_uid(ancien, it["uid"])
                if e is not None:
                    core.watch_reappeared(rt, e, pkt.wall, it.get("label", ""))
        rt.last_hud = {"fps_source": rt.capture.fps if rt.capture else 0.0, "fps_analyse": rt.analysis_rate.rate,
                       "latence_ms": (time.monotonic() - pkt.t_capture) * 1000, "drop": rt.slot.drop_ratio,
                       "personnes": personnes, "vehicules": vehicules}
        if not rt.background_saved:
            core.save_background(rt, frame)
        annot = None
        if rt.recorder is not None:                  # enregistrement : dessin en pleine résolution
            annot = render.draw(frame, rt.last_overlay, rt.zones, s, None, rt.manager.compteurs(),
                                focus=core.watch.style)
            rec = annot
            if s.show_hud:                           # bandeau d'infos incrusté seulement dans l'enregistrement
                rec = annot.copy()
                render.draw_hud(rec, rt.last_hud)
            rt.recorder.write(rec)
        if s.display_mode == "analysee":
            # affichage : dessin seulement si la vue est à l'écran, directement à la taille de la vue
            # (partie zoomée seulement, à la taille de l'écran : petits objets en contour seul, cf. render.draw)
            taille = core.view_sizes.get(rt.sid)
            if taille is not None:
                w, h, region = taille
                vue = core.view_image(frame, rt.last_overlay, rt, w, h, region)
                rt.last_annotated = vue
                if s.display_mode == "analysee":
                    core.frame_ready.emit(rt.sid, vue)
        if s.timeshift_s > 0:
            # relecture : image BRUTE (JPEG) + superpositions à part, dans un thread à part. Les boîtes sont
            # dessinées seulement à la relecture : on peut relire avec ou sans boîtes, avec ou sans mise en relief.
            core.replay.submit(rt.sid, pkt.wall, frame, rt.last_overlay, rt.zones, rt.manager.compteurs())
        t4 = time.perf_counter()

        tm = rt.timer
        tm.add("attente_gpu", job.queue_ms)
        tm.add("lot_gpu", float(speed.get("lot", 1)))
        tm.add("pretraitement", speed["pretraitement"])
        tm.add("inference", speed["inference"])
        tm.add("post_traitement", speed["post_traitement"])
        det_ms = max(0.0, ((job.t_end or t1) - t0) * 1000)      # dépôt -> détections prêtes (attente du lot comprise)
        tm.add("detection_total", det_ms)
        tm.add("tracking", (t2 - t1) * 1000)
        tm.add("analytique", (t3 - t2) * 1000)
        tm.add("rendu", (t4 - t3) * 1000)
        tm.add("traitement_total", det_ms + (t4 - t1) * 1000)     # sans le chevauchement avec l'image précédente
        tm.add("attente_capture", (m0 - pkt.t_capture) * 1000)
        tm.add("bout_en_bout", (time.monotonic() - pkt.t_capture) * 1000)
