"""Contrôleur central : modèles, sources, Re-ID, historique, événements, mesures. Fait le lien avec l'interface
par des signaux Qt (émis depuis n'importe quel thread, reçus dans le thread de l'interface)."""
from __future__ import annotations

import json
import logging
import threading
import time
from collections import deque
from dataclasses import fields
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal

from .analytics import render
from .analytics.vehicles import Event, TrackState
from .analytics.watch import Watchlist
from .analytics.alerts import AlertStore
from .analytics.zones import SourceZones, ZoneStore
from .capture.source import CaptureThread, SourceSpec
from .config import RELOAD_DETECTOR, RELOAD_REID, RELOAD_SOURCE_MODELS, RESET_TRACKERS, Settings
from .inference.detector import Detector, configure_torch, resolve_device, resolve_reid_device
from .inference.pipeline import AnalysisWorker, Recorder, SourceRuntime
from .inference.reid import Gallery, Identity, ReIDModel
from .inference.scheduler import DetectionScheduler
from .inference.tracking import ClassTracker, tracker_type_of
from .pack import Pack
from .storage.db import Database
from .storage.writer import Writer, save_jpeg
from .utils.gpu import device_name, gpu_stats
from .utils.qt import thumb_of, to_qimage

LOG = logging.getLogger("sentinel.core")


def _np_default(o):
    """Convertit les scalaires / tableaux numpy pour json."""
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(f"{type(o).__name__} non sérialisable")


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=_np_default)


WATCH_MARGE = 0.10   # mise en relief par l'apparence : seuil = seuil d'association de la classe + 0,10
ALERTES = {"intrusion", "stationnement", "maraudage", "affluence", "retour_vehicule", "flux_perdu", "objet_suivi",
           "personnalisee"}


class ReIDWorker(threading.Thread):
    """Calcule les vecteurs d'apparence hors du thread d'analyse. Deux files bornées : les demandes provisoires
    (pendant la présence) peuvent être abandonnées si la file est pleine, les clôtures sont prioritaires."""

    def __init__(self, core: "SentinelCore"):
        super().__init__(daemon=True, name="reid")
        self.core = core
        self.cond = threading.Condition()
        self.prov: deque = deque(maxlen=32)
        self.close: deque = deque(maxlen=1000)
        self._stop_evt = threading.Event()
        self.abandonnees = 0

    def submit_provisional(self, item) -> None:
        with self.cond:
            if len(self.prov) == self.prov.maxlen:
                self.abandonnees += 1
            self.prov.append(item)
            self.cond.notify()

    def submit_close(self, item) -> None:
        with self.cond:
            self.close.append(item)
            self.cond.notify()

    def stop(self) -> None:
        self._stop_evt.set()
        with self.cond:
            self.cond.notify_all()

    def run(self) -> None:
        while True:
            with self.cond:
                self.cond.wait_for(lambda: self.close or self.prov or self._stop_evt.is_set(), 1.0)
                if self.close:
                    kind, item = "close", self.close.popleft()
                elif self.prov and not self._stop_evt.is_set():
                    kind, item = "prov", self.prov.popleft()
                elif self._stop_evt.is_set():
                    return
                else:
                    continue
            try:
                if kind == "close":
                    vec = None
                    m, _g = self.core.reid_for(item.get("cls", 1))
                    if m is not None and item.get("cls", 1) == 0 and len(self.close) > 150:
                        # foule sur une machine lente : les personnes passent sans identité plutôt que de retarder
                        # les véhicules (et la liste des personnes) de plusieurs minutes
                        m = None
                        self.abandonnees += 1
                    if m is not None and item["crops"]:
                        vec = m.embed_mean(item["crops"], item["weights"])
                    self.core.finalize(item, vec)
                else:
                    self.core.provisional_match(*item)
            except Exception:
                LOG.exception("Erreur Re-ID")
                if kind == "close":
                    try:
                        self.core.finalize(item, None)
                    except Exception:
                        LOG.exception("Identité non attribuée")


class ReplayFrame:
    """Une image de la mémoire de relecture : JPEG de l'image BRUTE (sans aucun dessin) + superpositions à la même
    échelle. Les boîtes ne sont dessinées qu'à l'affichage : on peut relire avec ou sans boîtes, avec ou sans mise en
    relief, et retrouver dans la mémoire les moments où un objet était visible."""
    __slots__ = ("jpeg", "items", "size", "zones", "line_counts", "nbytes")

    def __init__(self, jpeg: bytes, items: list[dict], size: tuple[int, int], zones, line_counts: dict):
        self.jpeg, self.items, self.size, self.zones, self.line_counts = jpeg, items, size, zones, line_counts
        self.nbytes = len(jpeg) + 160 * len(items)

    def decode(self) -> np.ndarray | None:
        return cv2.imdecode(np.frombuffer(self.jpeg, np.uint8), cv2.IMREAD_COLOR)


def _compact(it: dict) -> dict:
    """Superposition réduite à ce qui sert à la relecture (moins de mémoire)."""
    return {"label": it["label"], "cls": it["cls"], "box": tuple(float(v) for v in it["box"]),
            "conf": float(it.get("conf", 0.0)), "confirmed": it.get("confirmed", True), "extra": it.get("extra", ""),
            "couleur": it.get("couleur", ""), "trail": it.get("trail") or [], "gid": it.get("gid"),
            "uid": it.get("uid")}


class ReplayEncoder:
    """Thread qui prépare les images de la mémoire de relecture (réduction à 960 px + JPEG de l'image brute).

    Auparavant fait dans le thread d'analyse, ce travail lui prenait plusieurs millisecondes par image.
    On ne garde que la dernière image en attente par source : si l'encodeur prend du retard, la relecture a
    simplement un peu moins d'images, l'analyse n'est jamais ralentie."""

    LARGEUR = 960

    def __init__(self, core: "SentinelCore"):
        self.core = core
        self.cond = threading.Condition()
        self.jobs: dict[int, tuple] = {}
        self._last: dict[int, float] = {}
        self._stop = False
        self.t = threading.Thread(target=self._run, name="relecture", daemon=True)
        self.t.start()

    def submit(self, sid: int, wall: float, frame: np.ndarray, items, zones, line_counts) -> None:
        fps = int(self.core.settings.replay_fps or 0)
        if fps > 0:                                 # au-delà de N images/s, la relecture n'est pas plus utile
            if wall - self._last.get(sid, 0.0) < 0.95 / fps:
                return
            self._last[sid] = wall
        with self.cond:
            self.jobs[sid] = (wall, frame, items, zones, {k: {s: list(c) for s, c in v.items()}
                                                          for k, v in (line_counts or {}).items()})
            self.cond.notify()

    def close(self) -> None:
        with self.cond:
            self._stop = True
            self.cond.notify()
        self.t.join(2)

    def _run(self) -> None:
        while True:
            with self.cond:
                self.cond.wait_for(lambda: self.jobs or self._stop, 0.5)
                if self._stop:
                    return
                if not self.jobs:
                    continue
                sid, job = self.jobs.popitem()
            try:
                self._encode(sid, *job)
            except Exception:
                LOG.exception("Image de relecture (source %d)", sid)

    def _encode(self, sid, wall, frame, items, zones, line_counts) -> None:
        img, items, _ = render.fit(frame, [_compact(it) for it in items], self.LARGEUR, 10 ** 6)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 75])
        if ok:
            h, w = img.shape[:2]
            self.core.replay_frame.emit(sid, float(wall), ReplayFrame(buf.tobytes(), items, (w, h), zones, line_counts))


class ViewImage:
    """Image prête pour une vue vidéo : la partie de l'image complète qu'elle montre (région 0..1, None = toute
    l'image), la taille de l'image complète, et la vignette de la mini-carte quand on zoome."""
    __slots__ = ("image", "region", "full", "thumb")

    def __init__(self, image, region, full: tuple[int, int], thumb=None):
        self.image, self.region, self.full, self.thumb = image, region, full, thumb


class LiveRenderer:
    """Dessin des vidéos affichées (modes fluides), HORS du thread de l'interface.

    L'interface indique ~30 fois par seconde quelles sources sont visibles et à quelle taille (`set_targets`), puis
    reprend la dernière image prête (`take`). Le redimensionnement, le dessin des boîtes et la conversion en QImage
    se font dans `render_threads` threads (OpenCV libère le GIL : ils tournent vraiment en parallèle). L'interface ne
    fait plus que coller des images : elle reste fluide même avec 9 ou 16 vidéos."""

    def __init__(self, core: "SentinelCore"):
        self.core = core
        self.cond = threading.Condition()
        self.targets: dict[int, tuple] = {}      # sid -> (largeur, hauteur, région zoomée 0..1)
        self.out: dict[int, object] = {}
        self._n = 0
        self._stop = False
        self.threads: list[threading.Thread] = []
        self.set_threads(core.settings.render_threads)

    def set_threads(self, n: int) -> None:
        n = max(1, min(int(n or 1), 8))
        with self.cond:
            self._n = n
            self.cond.notify_all()
        vivants = [t for t in self.threads if t.is_alive()]
        for i in range(len(vivants), n):
            t = threading.Thread(target=self._run, args=(i,), name=f"rendu-{i}", daemon=True)
            vivants.append(t)
            t.start()
        self.threads = vivants

    def set_targets(self, targets: dict[int, tuple]) -> None:
        if targets == self.targets:                # rien de nouveau : pas de réveil des threads (30 fois/s)
            return
        with self.cond:
            self.targets = dict(targets)
            for sid in [s for s in self.out if s not in targets]:
                del self.out[sid]
            self.cond.notify_all()

    def take(self, sid: int):
        with self.cond:
            return self.out.pop(sid, None)

    def close(self) -> None:
        with self.cond:
            self._stop = True
            self.cond.notify_all()
        for t in self.threads:
            t.join(1)

    def _run(self, idx: int) -> None:
        while True:
            with self.cond:
                self.cond.wait_for(lambda: self._stop or idx >= self._n or self.targets, 0.5)
                if self._stop or idx >= self._n:
                    return
                n = self._n
                # répartition fixe par numéro de source : une source n'est jamais dessinée par deux threads à la fois
                mes = [(sid, wh) for sid, wh in sorted(self.targets.items()) if sid % n == idx]
            t0 = time.perf_counter()
            for sid, (w, h, region) in mes:
                try:
                    img = self.core.render_live(sid, w, h, region)
                except Exception:
                    LOG.exception("Rendu de la source %d", sid)
                    img = None
                if img is not None:
                    with self.cond:
                        if sid in self.targets:
                            self.out[sid] = img
            periode = 1.0 / max(5, min(int(self.core.settings.display_fps or 30), 120))
            reste = periode - (time.perf_counter() - t0)
            if reste > 0:
                time.sleep(reste)


class SentinelCore(QObject):
    frame_ready = Signal(int, object)          # sid, ViewImage
    source_state = Signal(int, str, str)       # sid, état, message
    sources_changed = Signal()
    passage_changed = Signal(str)
    vehicle_opened = Signal(dict)
    vehicle_closed = Signal(dict)
    event_added = Signal(dict)
    metrics_ready = Signal(dict)
    person_photo = Signal(dict)
    replay_frame = Signal(int, float, object)  # sid, horodatage, ReplayFrame (image brute + boîtes, retour arrière)
    models_changed = Signal()

    def __init__(self, settings: Settings, pack: Pack, data_dir: Path):
        super().__init__()
        self.settings = settings
        self.pack = pack
        self.data_dir = Path(data_dir)
        self.media = self.data_dir / "media"
        self.captures_dir = self.data_dir / "captures"
        self.records_dir = self.data_dir / "enregistrements"
        self.backgrounds = self.data_dir / "fonds"
        for d in (self.media, self.captures_dir, self.records_dir, self.backgrounds):
            d.mkdir(parents=True, exist_ok=True)
        self.db = Database(self.data_dir / "sentinel.db")
        self.writer = Writer(self.db)
        self.writer.start()
        self.zone_store = ZoneStore(self.data_dir / "zones.json")
        self.alert_store = AlertStore(self.data_dir / "alertes.json", settings)   # alertes par défaut et personnalisées
        self.watch = Watchlist(self.data_dir / "mise_en_relief.json")   # objets mis en relief
        # catalogue des personnes en mémoire seulement : ses numéros repartent de 1 à chaque lancement. Un objet
        # suivi garde ses anciens numéros de personne, il serait rattaché à tort au premier P#n venu : on les oublie
        # (il est retrouvé par son apparence, cf. Watchlist.match_vector).
        if any(e.cls == 0 and e.gid is not None for e in self.watch.entries.values()):
            self.watch.forget_gids(0)
        self.recent_persons: dict[str, dict] = {}                        # uid -> dernière piste terminée (fiches)
        self.sources: dict[int, SourceRuntime] = {}
        self.detector: Detector | None = None
        self.det_info = None
        # mode « un modèle par caméra » : détecteurs supplémentaires (un par run utilisé, partagé entre les sources
        # qui l'utilisent : le regroupement en lots se fait toujours par détecteur)
        self._det_cache: dict[str, Detector] = {}
        self._det_lock = threading.Lock()
        self.device = resolve_device(settings.device)
        self.reid_device = resolve_reid_device(settings.reid_device, self.device)
        self.reid_model: ReIDModel | None = None
        self.gallery = Gallery(self.reid_threshold, settings.reid_cross_source, settings.reid_retention_h,
                               association=pack.reid_association)
        # Re-ID des personnes (modèle à part, si le paquet en contient un) : catalogue en mémoire seulement
        # (les personnes n'ont pas de passages dans la base), numéros indépendants de ceux des véhicules
        self.reid_person_model: ReIDModel | None = None
        self.person_gallery = Gallery(pack.reid_person_threshold, settings.reid_cross_source, settings.reid_retention_h,
                                      association=pack.reid_person_association)
        self.reid_worker = ReIDWorker(self)
        self.replay = ReplayEncoder(self)          # images de relecture dessinées et compressées hors de l'analyse
        self.scheduler = DetectionScheduler(lambda: self.settings.batch_max)   # un seul thread parle au GPU
        self.renderer = LiveRenderer(self)         # dessin des vidéos affichées, hors de l'interface
        self.view_sizes: dict[int, tuple] = {}   # sources à l'écran : (largeur, hauteur, région zoomée 0..1)
        self.session_id = 0
        self.pack_problems: list[str] = []
        self.pack_warning: str | None = None
        self._tick_n = 0
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self.started_at = time.time()

    # ================================================================= chargement
    def load(self, progress=lambda msg, pct: None, work=None) -> None:
        """Préparation puis chargement des modèles (sans choix de démarrage)."""
        self.prepare(progress, work)
        self.load_models(progress, work)

    def prepare(self, progress=lambda msg, pct: None, work=None) -> None:
        """Étapes rapides, sans modèle : contrôle du paquet, purge, catalogue. Les choix de démarrage viennent
        ensuite, pour ne charger le détecteur qu'une seule fois, directement avec les bons réglages."""
        work = work or (lambda fn, _until: fn())
        progress("Vérification du paquet de modèles…", 12)

        def verif():
            self.pack_problems = self.pack.verify()
            self.pack_warning = self.pack.version_warning()
        work(verif, 16)
        for p in self.pack_problems:
            LOG.warning(p)
        progress("Purge des données anciennes…", 16)
        n = work(lambda: self.db.purge(self.settings.retention_days, self.media), 19)
        if n:
            LOG.info("%d passages de plus de %d jours supprimés", n, self.settings.retention_days)
        progress("Chargement du catalogue des véhicules…", 19)
        self._load_gallery()
        self.det_info = self.pack.detector(self.settings.detector_run)

    def load_models(self, progress=lambda msg, pct: None, work=None) -> None:
        """Détecteur et Re-ID chargés en parallèle (la Re-ID est prête avant la fin du préchauffage du détecteur)."""
        work = work or (lambda fn, _until: fn())
        self.device = resolve_device(self.settings.device)
        self.reid_device = resolve_reid_device(self.settings.reid_device, self.device)
        configure_torch(self.settings.cpu_threads, self.settings.cudnn_benchmark)
        progress("Chargement des modèles…", 25)
        t_reid = threading.Thread(target=self._load_reid, name="chargement-reid", daemon=True)
        t_reid.start()
        work(self._load_detector, 90)
        if t_reid.is_alive():
            progress("Chargement du modèle de ré-identification…", 90)
            work(t_reid.join, 95)
        self.session_id = self.db.new_session(self.pack.version, self.det_info.run, self.device_label,
                                              {f.name: getattr(self.settings, f.name) for f in fields(self.settings)
                                               if f.name != "recent_urls"})
        self.reid_worker.start()
        self._timer.start()
        progress("Prêt", 100)

    @property
    def device_label(self) -> str:
        txt = f"{self.device} — {device_name(self.device)}"
        if self.reid_device != self.device:
            txt += f" · Re-ID : {self.reid_device}"
        return txt

    def _load_detector(self) -> None:
        s = self.settings
        info = self.pack.detector(s.detector_run)
        self.device = resolve_device(s.device)
        det = Detector(info, s.imgsz or info.imgsz, self.device, s.fp16, s.iou, s.max_det, s.direct_inference)
        self.detector, self.det_info = det, info
        with self._det_lock:
            self._det_cache.clear()                # réglages communs changés : détecteurs propres rechargés à la demande
        for rt in self.sources.values():
            rt.detector = None
            rt.det_run = self.det_info_for(rt.spec.url).run
            rt.manager.thr = self.conf_thresholds(self.det_info_for(rt.spec.url))

    def _load_reid(self) -> None:
        self.reid_model = None
        self.reid_person_model = None
        p = self.pack.reid_path
        if p is None:
            LOG.warning("Pas de modèle Re-ID dans le paquet : pas de « déjà vu »")
        else:
            try:
                self.reid_model = ReIDModel(p, self.pack.reid, self.reid_device)
                LOG.info("Re-ID véhicules chargée : %s sur %s · options d'association : %s", p.name,
                         self.reid_device, self.gallery.assoc.resume())
            except Exception:
                LOG.exception("Impossible de charger la Re-ID des véhicules")
        p = self.pack.reid_person_path
        if p is None:
            LOG.info("Pas de Re-ID des personnes dans le paquet : une personne change de numéro à chaque passage")
            return
        try:
            self.reid_person_model = ReIDModel(p, self.pack.reid_person, self.reid_device)
            LOG.info("Re-ID personnes chargée : %s sur %s · options d'association : %s", p.name, self.reid_device,
                     self.person_gallery.assoc.resume())
        except Exception:
            LOG.exception("Impossible de charger la Re-ID des personnes")

    def reid_for(self, cls: int):
        """(modèle, catalogue) de ré-identification d'une classe, ou (None, catalogue) si désactivée."""
        s = self.settings
        if cls == 1:
            return (self.reid_model if s.reid_enabled else None), self.gallery
        return (self.reid_person_model if s.reid_enabled and s.reid_persons else None), self.person_gallery

    @property
    def person_reid_active(self) -> bool:
        return self.reid_for(0)[0] is not None

    def _load_gallery(self) -> None:
        since = time.time() - self.settings.reid_retention_h * 3600
        ids = []
        for r in self.db.load_identities(since):
            vec = np.frombuffer(r["vecteur"], np.float32).copy() if r["vecteur"] else None
            try:
                sight = [tuple(x) for x in json.loads(r["sources_json"] or "[]")]
            except ValueError:
                sight = []
            ids.append(Identity(r["id_global"], vec, float(r["poids"] or 1.0), r["premiere_vue"], r["derniere_vue"],
                                r["couleur"] or "", r["photo_ref"] or "", int(r["nb_passages"] or 0), sight))
        self.gallery.load(ids)
        self.gallery._next = max(self.gallery._next, self.db.max_gid() + 1)
        LOG.info("Catalogue : %d véhicules connus (dernières %.0f h)", len(ids), self.settings.reid_retention_h)

    # ================================================================= réglages
    def conf_thresholds(self, info=None) -> dict[int, float]:
        """Seuils de confirmation (paramètres, sinon ceux du détecteur : général ou propre à la caméra)."""
        info = info or self.det_info
        s, c = self.settings, (info.conf if info else {})
        return {0: s.conf_personne if s.conf_personne >= 0 else float(c.get("personne", 0.3)),
                1: s.conf_vehicule if s.conf_vehicule >= 0 else float(c.get("vehicule", 0.4))}

    @property
    def conf_detection(self) -> float:
        return min(self.pack.conf_detection, *self.conf_thresholds().values())

    def conf_detection_for(self, rt: SourceRuntime) -> float:
        return min(self.pack.conf_detection, *self.conf_thresholds(self.det_info_for(rt.spec.url)).values())

    @property
    def reid_threshold(self) -> float:
        return self.settings.reid_threshold if self.settings.reid_threshold >= 0 else self.pack.reid_threshold

    def active_classes(self) -> list[int]:
        c = []
        if self.settings.detect_personnes:
            c.append(0)
        if self.settings.detect_vehicules:
            c.append(1)
        return c

    # ----------------------------------------------------------------- modèle par caméra
    def det_info_for(self, url: str):
        """Détecteur d'une caméra : le général, sauf en mode « un modèle par caméra » si un autre lui est attribué."""
        s = self.settings
        if not s.per_source_models or self.det_info is None:
            return self.det_info
        run = (s.source_detectors or {}).get(url, "")
        if not run or run == self.det_info.run:
            return self.det_info
        info = self.pack.detector(run)
        return info if info.run == run else self.det_info     # run absent du paquet : modèle général

    def source_model_label(self, url: str) -> str:
        info = self.det_info_for(url)
        return info.label if info is not None else "—"

    def set_source_detector(self, url: str, run: str) -> None:
        """Attribue un détecteur à une caméra (run vide = modèle général) et active le mode si besoin."""
        new = self.settings.copy()
        d = dict(new.source_detectors or {})
        if run and (self.det_info is None or run != self.det_info.run):
            d[url] = run
            new.per_source_models = True
        else:
            d.pop(url, None)
        new.source_detectors = d
        self.apply_settings(new)

    def refresh_source_models(self) -> None:
        """Après un changement de réglage : seuils de chaque source alignés sur SON détecteur, trackers relancés pour
        les sources qui changent de modèle, détecteurs propres devenus inutiles libérés."""
        for rt in self.sources.values():
            info = self.det_info_for(rt.spec.url)
            if info is None:
                continue
            if getattr(rt, "det_run", None) not in (None, info.run):
                rt.need_tracker_reset = True
                LOG.info("%s : détecteur %s", rt.spec.name, info.label)
            rt.det_run = info.run
            rt.manager.thr = self.conf_thresholds(info)
        self._prune_det_cache()

    def _prune_det_cache(self) -> None:
        utiles = {getattr(rt, "det_run", None) for rt in self.sources.values()}
        with self._det_lock:
            for run in [r for r in self._det_cache if r not in utiles]:
                del self._det_cache[run]
                LOG.info("Détecteur %s libéré (plus utilisé par aucune caméra)", run)

    def detector_for(self, rt: SourceRuntime) -> Detector:
        if self.detector is None:
            return self.detector
        info = self.det_info_for(rt.spec.url)
        if info is not None and info.run != self.det_info.run:       # modèle propre à cette caméra
            det = self._det_cache.get(info.run)
            if det is None:
                with self._det_lock:
                    det = self._det_cache.get(info.run)
                    if det is None:
                        s = self.settings
                        LOG.info("Chargement du détecteur %s pour %s", info.label, rt.spec.name)
                        det = Detector(info, s.imgsz or info.imgsz, self.device, s.fp16, s.iou, s.max_det,
                                       s.direct_inference)
                        self._det_cache[info.run] = det
            return det
        if self.settings.shared_model:
            return self.detector
        if rt.detector is None:
            s, info = self.settings, self.det_info
            rt.detector = Detector(info, s.imgsz or info.imgsz, self.device, s.fp16, s.iou, s.max_det, s.direct_inference)
        return rt.detector

    def build_trackers(self, rt: SourceRuntime) -> None:
        """Appelé dans le thread d'analyse de la source."""
        for st in rt.manager.reset_tracks():
            self._close_track(rt, st)
        trackers = {}
        for cls, nom in ((0, "personne"), (1, "vehicule")):
            path = self.pack.tracker_path(self.settings.tracker, nom)
            # une variante évaluée AVEC compensation du mouvement de caméra la garde (sinon : option des paramètres)
            gmc = self.settings.gmc or bool(self.pack.tracker_info(self.settings.tracker).get("gmc"))
            trackers[cls] = ClassTracker(path, self.settings.track_buffer_s, gmc, rt.analysis_rate.rate or 10.0)
        rt.trackers = trackers
        # clôture des pistes perdues alignée sur la mémoire réelle du tracker (sinon une piste encore récupérable
        # serait close, puis rouverte sous un autre numéro)
        rt.manager.buffer_s = max((t.buffer_s for t in trackers.values()), default=2.0)
        rt.need_tracker_reset = False
        LOG.info("%s : trackers %s", rt.spec.name, {k: t.type for k, t in trackers.items()})

    def tracker_label(self) -> str:
        try:
            return tracker_type_of(self.pack.tracker_path(self.settings.tracker, "vehicule"))
        except Exception:
            return self.settings.tracker

    def apply_settings(self, new: Settings) -> set[str]:
        old = self.settings
        changes = {f.name for f in fields(Settings) if getattr(old, f.name) != getattr(new, f.name)}
        for f in fields(Settings):
            setattr(old, f.name, getattr(new, f.name))          # même objet partagé par les threads
        if changes & {"cpu_threads", "cudnn_benchmark"}:
            configure_torch(old.cpu_threads, old.cudnn_benchmark)
        if changes & RELOAD_DETECTOR:
            self._load_detector()
        if "render_threads" in changes:
            self.renderer.set_threads(old.render_threads)
        if changes & (RESET_TRACKERS | {"track_buffer_s"}):
            for rt in self.sources.values():
                rt.need_tracker_reset = True
        self.refresh_source_models()               # seuils par source (modèle général ou propre à la caméra)
        self.reid_device = resolve_reid_device(old.reid_device, self.device)
        if ("reid_enabled" in changes and old.reid_enabled and self.reid_model is None) or (
                changes & RELOAD_REID and self.reid_model is not None and self.reid_model.device != self.reid_device):
            self._load_reid()
        self.gallery.threshold = self.reid_threshold
        self.person_gallery.threshold = self.pack.reid_person_threshold     # seuil choisi par le notebook 05b
        for g in (self.gallery, self.person_gallery):
            g.cross_source = old.reid_cross_source
            g.retention_s = old.reid_retention_h * 3600
        old.save()
        self.models_changed.emit()
        LOG.info("Paramètres modifiés : %s", ", ".join(sorted(changes)) or "aucun")
        return changes

    # ================================================================= sources
    def start_source(self, url: str, name: str = "") -> int:
        spec = SourceSpec.from_url(url, name)
        sid = self.db.new_source(self.session_id, spec.name, spec.url, spec.kind)
        info = self.det_info_for(spec.url)
        rt = SourceRuntime(sid, spec, self.settings, self.conf_thresholds(info))
        rt.det_run = info.run if info is not None else None
        rt.manager.zones = self.zone_store.get(spec.url)
        rt.manager.set_alertes(self.alert_store.resolve(spec.url))

        def on_state(state: str, msg: str, rt=rt) -> None:
            ancien = rt.state
            rt.state, rt.state_msg = state, msg
            self.source_state.emit(rt.sid, state, msg)
            if state == "en_cours" and rt.capture is not None:
                self.writer.submit(self.db.update_source, rt.sid, largeur=rt.capture.width, hauteur=rt.capture.height,
                                   fps_source=rt.capture.nominal_fps)
                if ancien == "reconnexion":
                    perdu = getattr(rt, "flux_perdu_wall", 0.0)
                    d = {"coupure_s": round(time.time() - perdu)} if perdu else {}
                    self._event(rt, Event(rt.sid, rt.spec.name, time.time(), "flux_retabli", rt.spec.url, "—", "—", d))
            if state in ("reconnexion", "erreur") and ancien == "en_cours":
                rt.flux_perdu_wall = time.time()
                self._event(rt, Event(rt.sid, rt.spec.name, time.time(), "flux_perdu", rt.spec.url, "—", "—",
                                      {"message": msg or ("erreur" if state == "erreur" else "reconnexion en cours")}))

        rt.capture = CaptureThread(spec, rt.slot, self.settings, on_state)
        rt.worker = AnalysisWorker(self, rt)
        self.sources[sid] = rt
        rt.capture.start()
        rt.worker.start()
        if spec.kind != "webcam":
            self.settings.add_recent_url(spec.url)
            self.settings.save()
        LOG.info("Source %d démarrée : %s (%s)", sid, spec.name, spec.url)
        self.sources_changed.emit()
        return sid

    def stop_source(self, sid: int) -> None:
        rt = self.sources.pop(sid, None)
        if rt is None:
            return
        rt.capture.stop()
        rt.worker.stop()
        rt.capture.join(3)
        rt.worker.join(5)
        if rt.recorder:
            rt.recorder.close()
        for st in rt.manager.close_all():
            self._close_track(rt, st)
        self._prune_det_cache()
        LOG.info("Source %d arrêtée : %s", sid, rt.spec.name)
        self.sources_changed.emit()

    def set_paused(self, sid: int, paused: bool) -> None:
        if sid in self.sources:
            self.sources[sid].paused = paused
            self.sources_changed.emit()

    def rename_source(self, sid: int, name: str) -> None:
        rt = self.sources.get(sid)
        if rt and name:
            rt.spec.name = name
            rt.manager.source_name = name
            self.writer.submit(self.db.update_source, sid, nom=name)
            self.sources_changed.emit()

    def reload_alerts(self) -> None:
        """Éditeur des alertes enregistré : chaque source reprend ses réglages (généraux + propres à la caméra)."""
        for rt in self.sources.values():
            rt.manager.set_alertes(self.alert_store.resolve(rt.spec.url))
        LOG.info("Alertes mises à jour")

    def get_zones(self, sid: int) -> SourceZones:
        return self.sources[sid].manager.zones

    def set_zones(self, sid: int, zones: SourceZones) -> None:
        rt = self.sources[sid]
        rt.manager.zones = zones
        self.zone_store.set(rt.spec.url, zones)

    # ================================================================= images
    def publish_frame(self, sid: int, img: np.ndarray, wall: float | None = None) -> None:
        """Image complète déjà dessinée (mode « images analysées ») ; l'analyse utilise plutôt view_image()."""
        if self.settings.display_mode == "analysee":
            self.frame_ready.emit(sid, ViewImage(to_qimage(img), None, (img.shape[1], img.shape[0])))

    def latest_frame(self, sid: int) -> np.ndarray | None:
        rt = self.sources.get(sid)
        p = rt.slot.peek() if rt else None
        return p.frame if p else None

    def render_live(self, sid: int, max_w: int = 0, max_h: int = 0, region=None):
        """Modes fluides (appelé par l'interface ~30 fois/s).

        synchro : image légèrement retardée + boîtes interpolées entre les deux analyses qui l'encadrent ;
        fluide  : image en direct + boîtes projetées à l'instant de l'image (vitesse des pistes) et lissées.
        """
        rt = self.sources.get(sid)
        p = rt.slot.peek() if rt else None
        if p is None:
            return None
        tl = rt.timeline
        tl.add_frame(p)
        s = self.settings
        if s.display_mode == "synchro":
            r = tl.synced()
            if r is None:
                return None
            frame, t_f, items, retard = r
            rt.display_delay = retard              # affiché dans le bandeau d'infos
            cle_image = t_f
        else:
            frame, items = p.frame, tl.predicted(p.t_capture)
            rt.display_delay = 0.0
            cle_image = p.seq
        # rien n'a changé depuis le dernier rendu (même image, même analyse, même taille, mêmes options) : on garde
        # l'image affichée au lieu de tout redessiner (la boucle tourne à ~30 i/s, la source souvent à 10)
        sig = (s.display_mode, cle_image, tl.version, max_w, max_h, region, id(rt.zones), s.show_boxes, s.show_ids,
               s.show_conf, s.show_trails, s.show_zones, s.blur_persons, s.thickness, s.trail_s,
               s.labels_persons, s.labels_vehicles, s.show_colors, s.min_info_px, self.watch.version)
        if sig == getattr(rt, "_render_sig", None):
            return None
        rt._render_sig = sig
        rt.shown_items = (items, frame.shape[1], frame.shape[0])   # pour savoir sur quel objet on clique
        return self.view_image(frame, items, rt, max_w, max_h, region)

    def view_image(self, frame: np.ndarray, items: list[dict], rt: SourceRuntime, max_w: int, max_h: int, region):
        """Image d'une vue : la partie zoomée seulement, dessinée à la taille de l'écran ; plus, si l'on zoome, la
        vignette de l'image complète pour la mini-carte (rafraîchie ~3 fois/s, c'est assez pour se repérer)."""
        s = self.settings
        img = render.draw_fitted(frame, items, rt.zones, s, rt.manager.compteurs(), max_w, max_h,
                                 focus=self.watch.style, region=region)
        vign = None
        zoom = region is not None and tuple(region) != render.PLEIN
        if zoom:
            now = time.monotonic()
            if now - getattr(rt, "_thumb_t", 0.0) > 0.33 or getattr(rt, "_thumb", None) is None:
                rt._thumb, rt._thumb_t = to_qimage(render.thumbnail(frame, items)), now
            vign = rt._thumb
        return ViewImage(to_qimage(img), region if zoom else None, (frame.shape[1], frame.shape[0]), vign)

    def render_replay(self, entry: ReplayFrame, overlays: bool = True, highlight: bool = True, focus=None,
                      keep=None, zones: bool = True, small: bool = False) -> np.ndarray | None:
        """Image de relecture dessinée à la demande (BGR) : avec ou sans boîtes, avec ou sans mise en relief.
        small : petits objets en contour seul (affichage à l'écran ; pas pour un export)."""
        frame = entry.decode()
        if frame is None:
            return None
        if focus is None and highlight:
            focus = self.watch.style
        return render.draw(frame, entry.items, entry.zones if zones else None, self.settings, None, entry.line_counts,
                           focus=focus if highlight else None, overlays=overlays, keep=keep, small_rule=small)

    def render_replay_qimage(self, entry: ReplayFrame, overlays: bool = True, highlight: bool = True):
        img = self.render_replay(entry, overlays, highlight, small=True)
        return to_qimage(img) if img is not None else None

    # ================================================================= objets (clic, fiches, mise en relief)
    def displayed_items(self, sid: int) -> tuple[list[dict], int, int]:
        """Superpositions de l'image affichée en direct et taille de cette image."""
        rt = self.sources.get(sid)
        if rt is None:
            return [], 1, 1
        if self.settings.display_mode == "analysee":
            W, H = rt.manager.frame_size
            return list(rt.last_overlay), W or 1, H or 1
        return getattr(rt, "shown_items", ([], 1, 1))

    @staticmethod
    def hit_test(items: list[dict], W: int, H: int, nx: float, ny: float) -> dict | None:
        """Objet sous le point (coordonnées normalisées 0..1) : le plus petit cadre qui le contient (avec une marge)."""
        x, y = nx * W, ny * H
        best, best_a = None, 0.0
        for it in items:
            x1, y1, x2, y2 = (float(v) for v in it["box"])
            mx, my = max(4.0, 0.06 * (x2 - x1)), max(4.0, 0.06 * (y2 - y1))
            if x1 - mx <= x <= x2 + mx and y1 - my <= y <= y2 + my:
                a = (x2 - x1) * (y2 - y1) * (1.0 if it.get("confirmed", True) else 4.0)
                if best is None or a < best_a:
                    best, best_a = it, a
        return best

    def object_ref(self, sid: int, item: dict) -> dict:
        """Référence d'un objet cliqué (identifiants de pistes, identité globale, source)."""
        rt = self.sources.get(sid)
        ref = {"cls": int(item.get("cls", 1)), "uid": item.get("uid"), "uids": {item.get("uid")} - {None},
               "gid": item.get("gid"), "sid": sid, "label": item.get("label", ""),
               "source": rt.spec.name if rt else ""}
        return self.refresh_ref(ref)

    def ref_from_passage(self, pid: str) -> dict | None:
        r = self.db.passage(pid)
        if r is None:
            return None
        ref = {"cls": 1, "uid": pid, "uids": {pid}, "gid": r.get("id_global"), "sid": r.get("source_id"),
               "label": r.get("piste_id") or "", "source": r.get("source_nom") or ""}
        return self.refresh_ref(ref)

    def refresh_ref(self, ref: dict) -> dict:
        """Complète une référence : identité globale d'un véhicule (Re-ID) et tous ses passages."""
        e = self.watch.find(ref)
        if e is not None:
            ref["uids"] |= e.uids
            if ref.get("gid") is None and e.gid is not None:
                ref["gid"] = e.gid
        if ref["cls"] != 1:
            return self._refresh_person_ref(ref)
        if ref.get("gid") is None:
            for rt, st in self.tracks_of(ref):
                if st.gid is not None:
                    ref["gid"] = st.gid
            for u in list(ref["uids"]):
                r = self.db.passage(u)
                if r and r.get("id_global") is not None:
                    ref["gid"] = r["id_global"]
        if ref.get("gid") is not None:
            ref["uids"] |= {p["id"] for p in self.db.passages_of(ref["gid"])}
            # passages en cours déjà reconnus (Re-ID provisoire) sur d'autres caméras : leurs premières images,
            # d'avant la reconnaissance, sont ainsi retrouvées dans la mémoire de relecture
            ref["uids"] |= {st.uid for _rt, st in self.tracks_of(ref)}
        e = self.watch.find(ref)
        if e is not None:
            ref["uids"] |= e.uids
        return ref

    def _refresh_person_ref(self, ref: dict) -> dict:
        """Personne : avec la Re-ID des personnes, toutes ses pistes (passages précédents, autres caméras, tours
        précédents d'une vidéo en boucle) sont réunies par son identité globale."""
        if ref.get("gid") is None:
            for _rt, st in self.tracks_of(ref):
                if st.gid is not None:
                    ref["gid"] = st.gid
            for u in list(ref["uids"]):
                g = (self.recent_persons.get(u) or {}).get("gid")
                if g is not None:
                    ref["gid"] = g
        gid = ref.get("gid")
        if gid is not None:
            ref["uids"] |= {u for u, p in list(self.recent_persons.items()) if p.get("gid") == gid}
            ref["uids"] |= {st.uid for _rt, st in self.tracks_of(ref)}
            e = self.watch.find(ref)
            if e is not None:
                ref["uids"] |= e.uids
        return ref

    def tracks_of(self, ref: dict) -> list:
        """Pistes en cours (toutes sources) qui correspondent à l'objet."""
        out = []
        uids, gid = ref.get("uids") or set(), ref.get("gid")
        for rt in list(self.sources.values()):
            for st in list(rt.manager.states.values()):
                if st.cls == ref["cls"] and (st.uid in uids or (gid is not None and st.gid == gid)):
                    out.append((rt, st))
        return out

    def object_info(self, ref: dict) -> dict:
        """État d'un objet pour sa fiche : où il est visible, apparitions, temps filmé, photo."""
        now_m, now = time.monotonic(), time.time()
        visibles, apparitions, vus = [], [], set()
        for rt, st in self.tracks_of(ref):
            if not st.confirmed:
                continue
            present = now_m - st.last_mono < 1.0
            if present:
                visibles.append({"sid": rt.sid, "source": rt.spec.name, "label": st.label})
            apparitions.append({"source": rt.spec.name, "sid": rt.sid, "debut": st.first_wall,
                                "fin": None if present else st.last_wall, "dernier": st.last_wall,
                                "uid": st.uid, "label": st.label, "en_cours": True})
            vus.add(st.uid)
        photo, extra = "", {}
        if ref["cls"] == 1:
            rows = self.db.passages_of(ref["gid"]) if ref.get("gid") is not None else \
                [r for r in (self.db.passage(u) for u in ref["uids"]) if r]
            for r in rows:
                if r.get("photo_principale"):
                    photo = r["photo_principale"]
                if r["id"] in vus:
                    continue
                fin = r.get("sortie") or (r["entree"] + (r.get("duree_s") or 0))
                apparitions.append({"source": r.get("source_nom") or "", "sid": r.get("source_id"), "debut": r["entree"],
                                    "fin": fin, "dernier": fin, "uid": r["id"], "label": r.get("piste_id") or "",
                                    "en_cours": False})
            if rows:
                last = rows[-1]
                extra = {"couleur": last.get("couleur"), "sens": last.get("sens"),
                         "vitesse_kmh": last.get("vitesse_kmh"), "vitesse_px_s": last.get("vitesse_px_s"),
                         "similarite": last.get("similarite"), "passage_id": last["id"],
                         "nb_passages": len(rows)}
        else:
            for u in ref["uids"]:
                p = self.recent_persons.get(u)
                if p is None:
                    continue
                photo = p.get("photo") or photo
                if u not in vus:
                    apparitions.append({"source": p["source"], "sid": p["source_id"], "debut": p["entree"],
                                        "fin": p["entree"] + p["duree"], "dernier": p["entree"] + p["duree"],
                                        "uid": u, "label": p["label"], "en_cours": False})
        apparitions.sort(key=lambda a: a["debut"])
        total = sum(max(0.0, (a["fin"] or now) - a["debut"]) for a in apparitions)
        dernier = max((a["dernier"] for a in apparitions), default=0.0)
        if visibles:
            dernier = now
        return {"visibles": visibles, "apparitions": apparitions, "total_s": total, "dernier": dernier,
                "premier": apparitions[0]["debut"] if apparitions else 0.0,
                "sources": sorted({a["source"] for a in apparitions}), "photo": photo, **extra}

    def live_crop(self, ref: dict) -> np.ndarray | None:
        """Image actuelle de l'objet (découpée dans la dernière image de la caméra où il est visible)."""
        now_m = time.monotonic()
        for rt, st in self.tracks_of(ref):
            if st.box is None or now_m - st.last_mono > 1.0:
                continue
            p = rt.slot.peek()
            if p is None:
                continue
            H, W = p.frame.shape[:2]
            x1, y1, x2, y2 = (int(v) for v in st.box)
            mx, my = int(0.1 * (x2 - x1)), int(0.1 * (y2 - y1))
            x1, y1, x2, y2 = max(0, x1 - mx), max(0, y1 - my), min(W, x2 + mx), min(H, y2 + my)
            if x2 - x1 > 4 and y2 - y1 > 4:
                crop = p.frame[y1:y2, x1:x2].copy()
                if self.settings.blur_persons and st.cls == 0:
                    crop = cv2.GaussianBlur(crop, (max(9, (min(crop.shape[:2]) // 4) | 1),) * 2, 0)
                return crop
        return None

    def _watch_tick(self) -> None:
        """Dernière vue des objets suivis (pour la liste de mise en relief)."""
        if not len(self.watch):
            return
        now_m = time.monotonic()
        for rt in list(self.sources.values()):
            for st in list(rt.manager.states.values()):
                if st.confirmed and now_m - st.last_mono < 1.0:
                    e = self.watch.lookup({"uid": st.uid, "gid": st.gid, "cls": st.cls})
                    if e is not None:
                        self.watch.seen(e, st.last_wall, rt.spec.name)

    def _watch_by_appearance(self, rt: SourceRuntime | None, uid: str, cls: int, vec, wall: float, label: str,
                             learn: float | None = None) -> None:
        """Mise en relief par l'apparence : une piste qui ressemble à un objet suivi (même des heures plus tard) lui
        est rattachée. En fin de piste (`learn`), l'apparence d'un objet suivi est complétée par ce passage."""
        if vec is None or not len(self.watch):
            return
        e = self.watch.by_uid(uid)
        if e is None:
            # plus strict que l'association des numéros (fausse mise en relief très visible), et jamais un objet
            # suivi déjà présent sur cette caméra au même moment
            seuil = self.reid_for(cls)[1].seuil_brut + WATCH_MARGE      # vecteurs bruts (sans centrage)
            e, _sim = self.watch.match_vector(vec, cls, seuil, exclude=self._watched_present(rt, uid))
            if e is not None and self.watch.attach(e, uid) and rt is not None:
                self._watch_event(rt, e, wall, rt.spec.name, label, rt.sid)
        if e is not None and learn:
            self.watch.learn(e, vec, learn, uid=uid)     # seulement si la piste est sûre (cf. Watchlist.learn)

    def _live_others(self, rt: SourceRuntime | None, uid: str | None, max_age_s: float = 2.0) -> list:
        """Autres pistes confirmées visibles en ce moment sur la même source (autre objet, forcément)."""
        if rt is None:
            return []
        now_m = time.monotonic()
        return [st for st in list(rt.manager.states.values())
                if st.uid != uid and st.confirmed and now_m - st.last_mono < max_age_s]

    def _watched_present(self, rt: SourceRuntime | None, uid: str | None) -> set:
        keys = set()
        for st in self._live_others(rt, uid):
            e = self.watch.lookup({"uid": st.uid, "gid": st.gid, "cls": st.cls})
            if e is not None:
                keys.add(e.key)
        return keys

    def _gids_present(self, rt: SourceRuntime | None, uid: str | None, cls: int) -> set:
        """Identités globales déjà portées par une autre piste visible sur la même source : deux objets présents
        en même temps devant la même caméra ne sont pas le même (sinon, dans une foule, tout le monde finit
        rattaché à la même identité)."""
        return {st.gid for st in self._live_others(rt, uid) if st.cls == cls and st.gid is not None}

    def watch_add(self, ref: dict, name: str = "", color=None):
        """Mise en relief demandée depuis une fiche : l'apparence connue de l'objet (identité Re-ID) sert de départ ;
        sinon elle est apprise à la fin de sa piste en cours."""
        e = self.watch.add(ref, name, color)
        if e.vector is None and ref.get("gid") is not None:
            ident = (self.gallery if e.cls == 1 else self.person_gallery).ids.get(ref["gid"])
            vec = ident.vector if ident is not None else (self.db.vehicle_vector(ref["gid"]) if e.cls == 1 else None)
            if vec is not None:
                self.watch.learn(e, vec, float(getattr(ident, "weight", 1.0) or 1.0))
        return e

    def watch_reappeared(self, rt: SourceRuntime, e, wall: float, label: str) -> None:
        """Objet suivi retrouvé au tour suivant d'une vidéo en boucle (thread d'analyse)."""
        self.watch.seen(e, wall, rt.spec.name)
        self._watch_event(rt, e, wall, rt.spec.name, label, rt.sid)

    def _watch_event(self, rt: SourceRuntime | None, e, wall: float, source: str, label: str, sid: int) -> None:
        """Objet suivi retrouvé : seulement noté (dernière vue, liste de mise en relief). Plus d'alerte « objet
        suivi repéré » : elle revenait à chaque passage, à chaque tour d'une vidéo en boucle (trop d'alertes). Le
        type reste connu des listes pour les anciens événements de l'historique."""
        self.watch.seen(e, wall, source)

    def save_background(self, rt: SourceRuntime, frame: np.ndarray) -> None:
        rt.background_saved = True
        p = self.backgrounds / f"source_{rt.sid}.jpg"
        self.writer.submit(save_jpeg, p, frame.copy(), 85)

    def background_path(self, sid: int) -> Path:
        return self.backgrounds / f"source_{sid}.jpg"

    def snapshot(self, sid: int) -> Path | None:
        rt = self.sources.get(sid)
        if rt is None:
            return None
        p = rt.slot.peek()                          # toujours en pleine résolution (l'affichage est réduit à la vue)
        if p is None:
            return None
        img = render.draw(p.frame, rt.last_overlay, rt.zones, self.settings, None, rt.manager.compteurs(),
                          focus=self.watch.style)
        nom = "".join(c if c.isalnum() else "_" for c in rt.spec.name)
        path = self.captures_dir / f"{nom}_{time.strftime('%Y%m%d_%H%M%S')}.jpg"
        cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
        LOG.info("Capture : %s", path)
        return path

    def toggle_record(self, sid: int) -> bool:
        rt = self.sources.get(sid)
        if rt is None:
            return False
        if rt.recorder is not None:
            r, rt.recorder = rt.recorder, None
            r.close()
            return False
        rt.recorder = Recorder(self.records_dir, rt.spec.name, rt.analysis_rate.rate or 10, self.settings.record_split_min)
        return True

    # ================================================================= historique (thread d'analyse)
    def _day_dir(self) -> Path:
        d = self.media / time.strftime("%Y-%m-%d")
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _close_track(self, rt: SourceRuntime, st: TrackState) -> None:
        """Piste terminée hors du cours normal (vidéo qui reboucle, changement de tracker, source arrêtée)."""
        try:
            if st.cls == 1:
                self._close_vehicle(rt, st)
            else:
                self._person_photo(rt, st)
        except Exception:
            LOG.exception("Clôture de la piste %s", st.label)

    def handle_output(self, rt: SourceRuntime, out, frame: np.ndarray) -> None:
        for st in out.opened:
            self._open_vehicle(rt, st, frame)
        for st in out.photo_updated:
            self._update_photo(rt, st)
        for st in out.provisional:
            if self.reid_for(st.cls)[0] is None:
                continue
            crops = [c[1] for c in st.crops]
            poids = [float(np.sqrt(c[1].shape[0] * c[1].shape[1])) for c in st.crops]
            self.reid_worker.submit_provisional((rt, st, crops, poids))
        for st in out.closed:
            try:                                  # un passage mal clôturé ne doit pas bloquer l'analyse
                self._close_vehicle(rt, st)
            except Exception:
                LOG.exception("Clôture du passage %s", st.label)
        for ev in out.events:
            self._event(rt, ev)
        for st in out.persons_closed:
            self._person_photo(rt, st)
        for st in out.persons_opened:
            # annoncée dès sa confirmation (liste « Dernières personnes ») ; la ligne est complétée à sa sortie
            # (photo, durée, numéro P#n)
            self.person_photo.emit({"source": rt.spec.name, "source_id": rt.sid, "label": st.label,
                                    "entree": st.first_wall, "duree": 0.0, "vignette": "", "photo": "",
                                    "uid": st.uid, "present": True})

    def _photo_paths(self, st: TrackState, k: int = 0) -> tuple[Path, Path]:
        p = self._day_dir() / f"veh_{st.passage_id}_{k}.jpg"
        return p, thumb_of(p)

    def _summary(self, rt: SourceRuntime, st: TrackState, **extra) -> dict:
        p, t = self._photo_paths(st)
        return {"passage_id": st.passage_id, "source": rt.spec.name, "source_id": rt.sid, "label": st.label,
                "couleur": st.color[0] if st.color else "", "entree": st.first_wall, "sortie": st.last_wall,
                "photo": str(p) if self.settings.store_images else "", "vignette": str(t) if self.settings.store_images else "",
                **extra}

    def _open_vehicle(self, rt: SourceRuntime, st: TrackState, frame: np.ndarray) -> None:
        photo, vign = self._photo_paths(st)
        b = st.best
        if b is not None and self.settings.store_images:
            self.writer.submit(save_jpeg, photo, b[1].copy(), 90, vign)
            st.photo_score_saved, st.photo_saved_wall = b[0], st.last_wall
        H, W = frame.shape[:2]
        row = {"id": st.passage_id, "id_global": None, "session_id": self.session_id, "source_id": rt.sid,
               "source_nom": rt.spec.name, "piste_id": st.label, "entree": st.first_wall, "sortie": None,
               "duree_s": None, "sens": None, "vitesse_px_s": None, "vitesse_kmh": None,
               "couleur": st.color[0] if st.color else None, "conf_max": round(st.conf_max, 3), "nb_images": st.n,
               "photo_principale": str(photo) if b is not None and self.settings.store_images else None,
               "vignette": str(vign) if b is not None and self.settings.store_images else None,
               "photos_json": None, "trajectoire_json": None, "lignes_json": None, "etat": "present",
               "deja_vu_json": None, "similarite": None, "largeur_image": W, "hauteur_image": H}
        self.writer.submit(self.db.insert_passage, row)
        pid = st.passage_id
        self.writer.submit(lambda: self.passage_changed.emit(pid))
        self.vehicle_opened.emit(self._summary(rt, st))

    def _update_photo(self, rt: SourceRuntime, st: TrackState) -> None:
        b = st.best
        if b is None or not self.settings.store_images:
            return
        photo, vign = self._photo_paths(st)
        st.photo_score_saved, st.photo_saved_wall = b[0], st.last_wall
        self.writer.submit(save_jpeg, photo, b[1].copy(), 90, vign)
        self.writer.submit(self.db.update_passage, st.passage_id, conf_max=round(st.conf_max, 3), nb_images=st.n,
                           couleur=st.color[0] if st.color else None, photo_principale=str(photo), vignette=str(vign))
        pid = st.passage_id
        self.writer.submit(lambda: self.passage_changed.emit(pid))

    def _close_vehicle(self, rt: SourceRuntime, st: TrackState) -> None:
        if not st.passage_id:
            return
        s = self.settings
        crops = sorted(st.crops, key=lambda c: -c[0])[: max(1, s.reid_crops)]
        photos = []
        if s.store_images:
            for k, c in enumerate(crops):
                p, t = self._photo_paths(st, k)
                self.writer.submit(save_jpeg, p, c[1], 90, t)
                photos.append(str(p))
        traj = list(st.traj)
        pas = max(1, len(traj) // 200)
        traj_json = _dumps([[round(float(t[0]), 2), round(float(t[3]), 1), round(float(t[4]), 1)] for t in traj[::pas]])
        v = st.speed_px_s()
        kmh = round(v * rt.zones.m_per_px * 3.6, 1) if rt.zones.m_per_px > 0 and v > 0 else None
        maj = dict(sortie=st.last_wall, duree_s=round(st.duration, 1), sens=st.direction(), vitesse_px_s=round(v, 1),
                   vitesse_kmh=kmh, couleur=st.color[0] if st.color else None, conf_max=round(st.conf_max, 3),
                   nb_images=st.n, photos_json=_dumps(photos), trajectoire_json=traj_json,
                   lignes_json=_dumps([[n, sens, round(float(w), 1)] for n, sens, w in st.lines]),
                   etat="termine")
        if photos:
            maj["photo_principale"], maj["vignette"] = photos[0], str(thumb_of(photos[0]))
        self.writer.submit(self.db.update_passage, st.passage_id, **maj)
        item = {"cls": 1, "rt_sid": rt.sid, "source": rt.spec.name, "passage_id": st.passage_id, "label": st.label,
                "start": st.first_wall, "end": st.last_wall, "couleur": maj["couleur"] or "",
                "photo": photos[0] if photos else "", "crops": [c[1] for c in crops],
                "weights": [float(np.sqrt(c[1].shape[0] * c[1].shape[1])) for c in crops],
                "provisional_gid": st.gid, "sens": maj["sens"], "duree": maj["duree_s"]}
        if self.reid_model is not None and s.reid_enabled:
            self.reid_worker.submit_close(item)
        else:
            self.finalize_identity(item, None)

    # ================================================================= Re-ID (thread Re-ID)
    def provisional_match(self, rt: SourceRuntime, st: TrackState, crops: list, poids: list) -> None:
        """Identité provisoire pendant la présence (véhicule ou personne déjà vu) : l'objet reprend tout de suite
        son numéro global (V#n / P#n) au lieu d'attendre la fin de sa piste."""
        model, gallery = self.reid_for(st.cls)
        if model is None:
            return
        vec = model.embed_mean(crops, poids)
        self._watch_by_appearance(rt, st.uid, st.cls, vec, st.last_wall, st.label)
        if st.gid is not None:                     # nouvel essai : identité déjà trouvée entre-temps
            return
        ident, sim = gallery.match(vec, rt.sid, st.first_wall, time.time(),
                                   exclude=self._gids_present(rt, st.uid, st.cls))
        if ident is None:
            return
        st.gid = ident.gid
        e = self.watch.link(uid=st.uid, gid=ident.gid, cls=st.cls)   # objet suivi qui réapparaît : alerte
        if e is not None:
            self._watch_event(rt, e, st.last_wall, rt.spec.name, st.label, rt.sid)
        if st.cls != 1:
            return
        st.deja_vu = {"gid": ident.gid, "last_seen": ident.last_seen, "sim": round(sim, 3),
                      "sources": sorted({x[1] for x in ident.sightings}), "nb": ident.nb_passages}
        pid = st.passage_id
        self.writer.submit(self.db.update_passage, pid, deja_vu_json=_dumps(st.deja_vu),
                           similarite=round(sim, 3))
        self.writer.submit(lambda: self.passage_changed.emit(pid))

    def finalize(self, item: dict, vec: np.ndarray | None) -> None:
        if item.get("cls", 1) == 1:
            self.finalize_identity(item, vec)
        else:
            self.finalize_person(item, vec)

    def finalize_person(self, item: dict, vec: np.ndarray | None) -> None:
        """Fin d'une piste de personne : identité globale (catalogue des personnes, en mémoire), puis annonce dans
        la liste des dernières personnes avec ce numéro."""
        info = item["info"]
        if vec is not None:
            ident, _sim, marge = self.person_gallery.match_detail(
                vec, item["rt_sid"], item["start"], item["end"],
                exclude=self._gids_present(self.sources.get(item["rt_sid"]), info["uid"], 0))
            ident = self.person_gallery.add_or_update(vec, sum(item["weights"]) or 1.0, item["rt_sid"], item["source"],
                                                      item["start"], item["end"], "", info.get("photo", ""), ident,
                                                      marge=marge if ident is not None else None)
            info["gid"] = ident.gid
            e = self.watch.link(uid=info["uid"], gid=ident.gid, cls=0)
            if e is not None:
                self._watch_event(self.sources.get(item["rt_sid"]), e, item["end"], item["source"], info["label"],
                                  item["rt_sid"])
            self._watch_by_appearance(self.sources.get(item["rt_sid"]), info["uid"], 0, vec, item["end"], info["label"],
                                      learn=sum(item["weights"]) or 1.0)
        self.writer.submit(lambda: self.person_photo.emit(info))

    def finalize_identity(self, item: dict, vec: np.ndarray | None) -> None:
        ident, sim, marge = (self.gallery.match_detail(vec, item["rt_sid"], item["start"], item["end"],
                                                       exclude=self._gids_present(self.sources.get(item["rt_sid"]),
                                                                                  item["passage_id"], 1))
                             if vec is not None else (None, 0.0, -1.0))
        precedents = [{"source": x[1], "debut": x[2], "fin": x[3]} for x in ident.sightings] if ident else []
        ident = self.gallery.add_or_update(vec, sum(item["weights"]) or 1.0, item["rt_sid"], item["source"],
                                           item["start"], item["end"], item["couleur"], item["photo"], ident,
                                           marge=marge if precedents else None)
        deja = {"gid": ident.gid, "precedents": precedents[-10:], "sim": round(sim, 3), "nb": ident.nb_passages} if precedents else None
        pid = item["passage_id"]
        e = self.watch.link(uid=pid, gid=ident.gid, cls=1)
        if e is not None:                                  # réapparition pas encore signalée pendant le passage
            self._watch_event(self.sources.get(item["rt_sid"]), e, item["end"], item["source"], item["label"],
                              item["rt_sid"])
        self._watch_by_appearance(self.sources.get(item["rt_sid"]), pid, 1, vec, item["end"], item["label"],
                                  learn=sum(item["weights"]) or 1.0)
        self.writer.submit(self.db.update_passage, pid, id_global=ident.gid,
                           similarite=round(sim, 3) if precedents else None,
                           deja_vu_json=_dumps(deja) if deja else None)
        self.writer.submit(self.db.upsert_vehicle, ident.gid, ident.first_seen, ident.last_seen, ident.nb_passages,
                           ident.couleur, ident.vector, ident.weight, ident.photo, [list(x) for x in ident.sightings])
        resume = {"passage_id": pid, "gid": ident.gid, "source": item["source"], "label": item["label"],
                  "couleur": item["couleur"], "entree": item["start"], "sortie": item["end"], "photo": item["photo"],
                  "vignette": str(thumb_of(item["photo"])) if item["photo"] else "", "deja_vu": bool(precedents),
                  "sens": item.get("sens"), "duree": item.get("duree")}
        self.writer.submit(lambda: (self.passage_changed.emit(pid), self.vehicle_closed.emit(resume)))
        if precedents:
            dernier = precedents[-1]
            rt = self.sources.get(item["rt_sid"])
            ev = Event(item["rt_sid"], item["source"], item["end"], "retour_vehicule", f"véhicule #{ident.gid}",
                       "véhicule", item["label"], {"passages": ident.nb_passages, "similarite": round(sim, 3),
                                                   "precedent": time.strftime("%d/%m %H:%M", time.localtime(dernier["debut"])),
                                                   "source_precedente": dernier["source"]})
            self._event(rt, ev, capture=item["photo"])

    def similar_vehicles(self, gid: int, k: int = 12) -> list[tuple[Identity, float]]:
        vec = None
        ident = self.gallery.ids.get(gid)
        if ident is not None:
            vec = ident.vector
        if vec is None:
            vec = self.db.vehicle_vector(gid)
        return self.gallery.similar(vec, k, exclude=gid)

    # ================================================================= événements
    def _event(self, rt: SourceRuntime | None, ev: Event, capture: str = "") -> None:
        s = self.settings
        alerte = ev.kind in ALERTES
        if alerte and ev.kind != "personnalisee":
            # alertes par défaut : désactivées, gravité fixe, fenêtre et son selon l'éditeur des alertes
            cfg = (rt.manager.alertes if rt is not None else self.alert_store.resolve("")).reglage(ev.kind)
            if cfg and not cfg.get("active", True):
                return
            if cfg:
                ev.details = dict(ev.details)
                ev.details["popup"], ev.details["son"] = bool(cfg.get("popup", True)), bool(cfg.get("son", True))
                if int(cfg.get("gravite", 0) or 0):
                    ev.details["gravite"] = int(cfg["gravite"])
        if not capture and ev.frame is not None and alerte and s.snapshot_on_event and s.store_images and rt is not None:
            # capture dessinée en pleine résolution dans le thread d'écriture, pas dans celui de l'analyse : une
            # rafale d'alertes ne ralentit plus la vidéo. On fige ici ce qui peut changer à l'image suivante.
            p = self._day_dir() / f"evt_{int(ev.wall * 1000)}_{ev.source_id}.jpg"

            def capturer(frame=ev.frame, items=rt.last_overlay, zones=rt.zones, compteurs=rt.manager.compteurs(),
                         box=ev.box, p=p):
                img = render.draw(frame, items, zones, s, None, compteurs, focus=self.watch.style)
                if box:
                    x1, y1, x2, y2 = box
                    cv2.rectangle(img, (x1 - 4, y1 - 4), (x2 + 4, y2 + 4), (0, 0, 255), 3)
                save_jpeg(p, img, 85, thumb_of(p))
            self.writer.submit(capturer)
            capture = str(p)
        row = {"session_id": self.session_id, "source_id": ev.source_id, "source_nom": ev.source_name,
               "horodatage": ev.wall, "type": ev.kind, "regle": ev.rule, "objet_type": ev.obj_type, "objet_id": ev.obj_id,
               "details_json": _dumps(ev.details), "capture": capture or None}

        def inserer(row=row, alerte=alerte):
            eid = self.db.insert_event(row)
            self.event_added.emit({**row, "id": eid, "alerte": alerte, "acquitte": 0,
                                   "popup": ev.details.get("popup"), "son": ev.details.get("son")})
        self.writer.submit(inserer)

    def _person_photo(self, rt: SourceRuntime, st: TrackState) -> None:
        b = st.best
        info = {"source": rt.spec.name, "source_id": rt.sid, "label": st.label, "entree": st.first_wall,
                "duree": st.duration, "vignette": "", "photo": "", "uid": st.uid, "present": False}
        if st.gid is not None:
            info["gid"] = st.gid                  # identité provisoire déjà connue (Re-ID pendant la présence)
        if b is not None and self.settings.keep_person_photos and self.settings.store_images:
            img = b[1].copy()                     # pas de flou : les vidéos sources sont déjà anonymisées
            p = self._day_dir() / f"pers_{rt.sid}_{st.tid}_{int(st.first_wall)}.jpg"
            self.writer.submit(save_jpeg, p, img, 80, thumb_of(p))
            info["vignette"], info["photo"] = str(thumb_of(p)), str(p)
        self.recent_persons[st.uid] = info        # fiches : la piste reste consultable après sa fin
        if len(self.recent_persons) > 5000:
            for k in list(self.recent_persons)[:1000]:
                del self.recent_persons[k]
        if self.person_reid_active and st.crops:
            # identité définitive calculée par le thread Re-ID ; la personne est annoncée ensuite, avec son numéro
            crops = sorted(st.crops, key=lambda c: -c[0])[: max(1, self.settings.reid_crops)]
            self.reid_worker.submit_close({
                "cls": 0, "rt_sid": rt.sid, "source": rt.spec.name, "start": st.first_wall, "end": st.last_wall,
                "crops": [c[1] for c in crops], "weights": [float(np.sqrt(c[1].shape[0] * c[1].shape[1])) for c in crops],
                "info": info})
            return
        self.writer.submit(lambda: self.person_photo.emit(info))

    def ack_events(self, ids: list[int]) -> None:
        self.writer.submit(self.db.ack_events, ids)

    # ================================================================= mesures
    def _tick(self) -> None:
        now, mono = time.time(), time.monotonic()
        g = gpu_stats(self.device)
        data = {"t": now, "gpu": g, "sources": {}, "ecritures_en_attente": self.writer.pending,
                "lot_moyen": self.scheduler.mean_batch,
                "reid_file": len(self.reid_worker.prov) + len(self.reid_worker.close),
                "reid_abandonnees": self.reid_worker.abandonnees, "catalogue": len(self.gallery.ids),
                "catalogue_personnes": len(self.person_gallery.ids)}
        mesures, pstats = [], []
        p_reid = self.person_reid_active
        for sid, rt in list(self.sources.items()):
            rt.manager.person_reid = p_reid
            lat = rt.timer.summary()
            p, v = rt.manager.counts_present(mono)
            drop = rt.drop_delta()
            d = {"nom": rt.spec.name, "type": rt.spec.type_label, "url": rt.spec.url, "etat": rt.state,
                 "message": rt.state_msg, "pause": rt.paused, "fps_source": rt.capture.fps if rt.capture else 0.0,
                 "fps_analyse": rt.analysis_rate.rate, "drop": drop, "drop_total": rt.slot.drop_ratio,
                 "ejectees": rt.slot.dropped, "produites": rt.slot.produced, "latences": lat,
                 "personnes": p, "vehicules": v, "uniques": list(rt.manager.unique),
                 "lignes": {k: {s: list(c) for s, c in v2.items()} for k, v2 in rt.manager.line_counts.items()},
                 "zones": {k: {s: list(c) for s, c in v2.items()} for k, v2 in list(rt.manager.zone_counts.items())},
                 "duree_moy_personnes": float(np.mean(rt.manager.person_durations)) if rt.manager.person_durations else 0.0,
                 "duree_moy_vehicules": float(np.mean(rt.manager.vehicle_durations)) if rt.manager.vehicle_durations else 0.0,
                 "resolution": (rt.capture.width, rt.capture.height) if rt.capture else (0, 0),
                 "enregistrement": rt.recorder is not None, "trackers": {k: t.type for k, t in rt.trackers.items()},
                 "modele": self.source_model_label(rt.spec.url),
                 "modele_propre": getattr(rt, "det_run", None) not in (None, self.det_info.run if self.det_info else None)}
            data["sources"][sid] = d
            if self._tick_n % 5 == 0:
                b = lat.get("bout_en_bout", (0.0, 0.0))
                mesures.append((sid, now, d["fps_source"], d["fps_analyse"], b[0], b[1], drop,
                                g.get("gpu_util"), g.get("gpu_mem_used_mo")))
                pstats.append((sid, now, p, rt.manager.unique[0]))
        if mesures:
            self.writer.submit(self.db.insert_metrics, mesures)
            self.writer.submit(self.db.insert_person_stats, pstats)
        if self._tick_n % 3600 == 3599:
            self.gallery.prune()
        try:
            self._watch_tick()
        except Exception:
            LOG.exception("Mise en relief")
        self._tick_n += 1
        self.metrics_ready.emit(data)

    def heatmap(self, sid: int, kind: str = "pers") -> np.ndarray | None:
        rt = self.sources.get(sid)
        if rt is None:
            return None
        return (rt.manager.heat if kind == "pers" else rt.manager.heat_veh).copy()

    def reset_heatmap(self, sid: int, kind: str = "pers") -> None:
        rt = self.sources.get(sid)
        if rt is not None:
            (rt.manager.heat if kind == "pers" else rt.manager.heat_veh)[:] = 0

    def reset_compteurs(self, sid: int) -> None:
        """Remet à zéro les compteurs des lignes et des zones d'une source (outil « Zones et lignes »)."""
        rt = self.sources.get(sid)
        if rt is not None:
            rt.manager.reset_compteurs()

    def journal_passages(self, sid: int) -> list:
        """Passages horodatés des lignes et zones : [(wall, "ligne" | "zone", nom, sens, cls)]."""
        rt = self.sources.get(sid)
        if rt is None:
            return []
        try:
            return list(rt.manager.journal_passages)
        except RuntimeError:                       # modifiée pendant la copie : une autre fois
            return []

    # ================================================================= fin
    def purge_all(self) -> None:
        self.purge(history=True, watch=True, files=False)

    def purge(self, history: bool = True, watch: bool = True, files: bool = False) -> None:
        """Effacement des données (Paramètres → Données), les sources continuant de tourner.

        history : passages, photos, événements, mesures, catalogue des véhicules, compteurs et cartes de densité ;
                  les pistes en cours oublient leur identité et les véhicules présents sont réinscrits dans
                  l'historique vide (ils ne disparaissent pas des listes) ;
        watch   : liste des objets mis en relief ;
        files   : captures d'écran, extraits exportés et vidéos enregistrées (les enregistrements en cours sont
                  arrêtés)."""
        if watch:
            self.watch.clear()
        elif history:
            self.watch.forget_gids(0)                    # les numéros de personnes vont repartir de 1
        if history:
            for g in (self.gallery, self.person_gallery):
                with g.lock:
                    g.ids.clear()
            with self.person_gallery.lock:
                self.person_gallery._next = 1          # pas de base pour les personnes : numérotation reprise à 1
            self.recent_persons.clear()
            self.writer.submit(self.db.purge_all, self.media)
            for rt in list(self.sources.values()):
                m = rt.manager
                m.unique = [0, 0]
                m.reset_compteurs()
                m.person_durations.clear()
                m.vehicle_durations.clear()
                m.heat[:] = 0
                m.heat_veh[:] = 0
                p = rt.slot.peek()
                for st in list(m.states.values()):
                    st.gid, st.deja_vu, st.provisional_requested = None, None, False
                    st.provisional_tries, st.provisional_next = 0, 0.0
                    if st.confirmed and st.cls == 1 and st.passage_id and p is not None:
                        st.photo_score_saved = 0.0
                        try:
                            self._open_vehicle(rt, st, p.frame)       # réinscrit après l'effacement (file d'écriture)
                        except Exception:
                            LOG.exception("Réinscription du passage %s", st.label)
        if files:
            for rt in list(self.sources.values()):
                if rt.recorder is not None:
                    r, rt.recorder = rt.recorder, None
                    r.close()
            self.writer.submit(self._wipe_files)
        LOG.info("Données effacées : %s", ", ".join(n for n, on in (("historique", history), ("mise en relief", watch),
                                                                     ("fichiers", files)) if on) or "rien")

    def _wipe_files(self) -> None:
        import shutil
        for d in (self.captures_dir, self.records_dir):
            if d.is_dir():
                for p in d.iterdir():
                    try:
                        shutil.rmtree(p) if p.is_dir() else p.unlink()
                    except OSError:
                        LOG.warning("Impossible de supprimer %s", p)

    def shutdown(self) -> None:
        self._timer.stop()
        for sid in list(self.sources):
            try:
                self.stop_source(sid)
            except Exception:
                LOG.exception("Arrêt de la source %d", sid)
        self.reid_worker.stop()
        if self.reid_worker.ident is not None:      # pas démarré si l'on quitte depuis l'écran de chargement
            self.reid_worker.join(10)
        for nom, fermer in (("rendu", self.renderer.close), ("détection", self.scheduler.close)):
            try:
                fermer()
            except Exception:
                LOG.exception("Arrêt : %s", nom)
        try:
            self.replay.close()
        except Exception:
            LOG.exception("Arrêt de la relecture")
        if self.session_id:
            self.writer.submit(self.db.end_session, self.session_id)
        self.writer.stop()
        LOG.info("Arrêt terminé")
