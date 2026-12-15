"""Détecteur YOLO (Ultralytics) partagé entre les sources."""
from __future__ import annotations

import logging
import threading
import time

import cv2
import numpy as np

from ..pack import DetectorInfo

LOG = logging.getLogger("sentinel.detector")


def resolve_device(pref: str) -> str:
    try:
        import torch
    except ImportError:
        return "cpu"
    if pref and pref != "auto":
        if pref.startswith("cuda"):
            if not torch.cuda.is_available():
                LOG.warning("CUDA demandé mais indisponible : bascule sur CPU")
                return "cpu"
            i = int(pref.split(":")[1]) if ":" in pref and pref.split(":")[1].isdigit() else 0
            if i >= torch.cuda.device_count():
                LOG.warning("Carte %s absente : cuda:0 utilisée", pref)
                return "cuda:0"
            return f"cuda:{i}"
        if pref == "mps" and not (getattr(torch.backends, "mps", None) and torch.backends.mps.is_available()):
            return "cpu"
        return pref
    if torch.cuda.is_available():
        return "cuda:0"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def resolve_reid_device(pref: str, detector_device: str) -> str:
    """Appareil de la Re-ID : « auto » = celui de la détection ; MPS non géré par TorchScript ici -> CPU."""
    dev = detector_device if not pref or pref == "auto" else resolve_device(pref)
    return "cpu" if dev == "mps" else dev


def configure_torch(cpu_threads: int, cudnn_benchmark: bool) -> None:
    """Threads du processeur pour PyTorch et réglage cuDNN (appelable à chaud)."""
    try:
        import torch
    except ImportError:
        return
    n = int(cpu_threads or 0)
    if n <= 0:
        import os
        n = max(1, (os.cpu_count() or 2) - 1)      # un cœur laissé à l'interface et à la capture
    try:
        torch.set_num_threads(n)
    except RuntimeError:
        pass
    try:
        torch.backends.cudnn.benchmark = bool(cudnn_benchmark)
    except Exception:
        pass


class DetArray:
    """Détections au format attendu par les trackers Ultralytics (attributs conf, xywh, cls)."""

    def __init__(self, xyxy: np.ndarray, conf: np.ndarray, cls: np.ndarray):
        self.xyxy = np.asarray(xyxy, np.float32).reshape(-1, 4)
        self.conf = np.asarray(conf, np.float32).reshape(-1)
        self.cls = np.asarray(cls, np.float32).reshape(-1)
        xy = self.xyxy
        self.xywh = np.stack([(xy[:, 0] + xy[:, 2]) / 2, (xy[:, 1] + xy[:, 3]) / 2,
                              xy[:, 2] - xy[:, 0], xy[:, 3] - xy[:, 1]], axis=1) if len(xy) else np.zeros((0, 4), np.float32)

    def __len__(self) -> int:
        return len(self.conf)

    def __getitem__(self, idx) -> "DetArray":
        return DetArray(self.xyxy[idx], self.conf[idx], self.cls[idx])


def _letterbox_plan(h0: int, w0: int, imgsz: int, stride: int, auto: bool):
    """Mêmes calculs que LetterBox d'Ultralytics (centrée, fond 114) : taille réduite et bordures."""
    r = min(imgsz / h0, imgsz / w0)
    nw, nh = int(round(w0 * r)), int(round(h0 * r))
    dw, dh = imgsz - nw, imgsz - nh
    if auto:                                          # inférence rectangulaire : bordure minimale (multiple du pas)
        dw, dh = dw % stride, dh % stride
    dw, dh = dw / 2, dh / 2
    top, bottom = int(round(dh - 0.1)), int(round(dh + 0.1))
    left, right = int(round(dw - 0.1)), int(round(dw + 0.1))
    return nw, nh, top, bottom, left, right, nh + top + bottom, nw + left + right


class Detector:
    """Détecteur YOLO.

    Deux chemins d'inférence :
    - **direct** (par défaut) : réduction + bordure (OpenCV), envoi en uint8 sur la carte graphique, conversion et
      normalisation sur la carte, passage du réseau, puis lecture directe de la sortie des modèles YOLO26 (sans NMS :
      ils donnent déjà au plus 300 boîtes x1 y1 x2 y2 score classe). On évite toute la surcouche Ultralytics
      (préparation de la source, objets Results, rappels…), soit plusieurs ms par image ;
    - **Ultralytics** (`model.predict`) : référence. Le chemin direct est comparé à elle sur les premières images
      réelles ; au moindre écart il est abandonné automatiquement (journal).
    """

    VERIFS = 3                                         # lots comparés au chemin Ultralytics avant de lui faire confiance

    def __init__(self, info: DetectorInfo, imgsz: int, device: str, fp16: bool, iou: float, max_det: int,
                 direct: bool = True):
        from ultralytics import YOLO
        self.info = info
        self.imgsz = int(imgsz or info.imgsz)
        self.device = resolve_device(device)
        self.iou = iou
        self.max_det = max_det
        self.lock = threading.Lock()
        t = time.perf_counter()
        self.model = YOLO(str(info.path))
        # demi-précision : "quantize" remplace "half" dans les versions récentes d'Ultralytics
        self._prec: dict = {"quantize": "fp16"} if fp16 and self.device not in ("cpu",) else {}
        self.names = getattr(self.model, "names", {0: "personne", 1: "vehicule"})
        self._net = None                               # réseau pour le chemin direct (celui préparé par Ultralytics)
        self._verifs = 0
        self.direct_state = "désactivée"
        self.warmup()
        if direct:
            self._prepare_direct()
        LOG.info("Détecteur %s chargé sur %s en %.1f s (imgsz %d, précision %s, inférence directe : %s)", info.run,
                 self.device, time.perf_counter() - t, self.imgsz, self.precision_label, self.direct_state)

    # ------------------------------------------------------------------ chemin direct
    def _prepare_direct(self) -> None:
        try:
            import torch
            ab = getattr(getattr(self.model, "predictor", None), "model", None)   # AutoBackend après le préchauffage
            net = getattr(ab, "model", None)
            if not isinstance(net, torch.nn.Module):
                self.direct_state = "indisponible (format du modèle)"
                return
            s = getattr(ab, "stride", 32)
            self._stride = int(s.max()) if torch.is_tensor(s) else int(s or 32)
            p = next(net.parameters())
            self._torch, self._dev, self._dtype = torch, p.device, p.dtype
            self._net = net.eval()
            dummy = np.zeros((self.imgsz, self.imgsz, 3), np.uint8)
            out = self._forward([dummy])[0]
            if not (out.ndim == 3 and out.shape[-1] == 6 and out.shape[1] <= 1000):
                self._net = None
                self.direct_state = f"indisponible (sortie {tuple(out.shape)} : modèle avec NMS)"
                return
            self.direct_state = "en vérification"
        except Exception as e:                         # noqa: BLE001 - le chemin Ultralytics reste disponible
            self._net = None
            self.direct_state = f"indisponible ({e})"

    @staticmethod
    def _letterbox(f: np.ndarray, pl) -> np.ndarray:
        h0, w0 = f.shape[:2]
        nw, nh, top, bottom, left, right, _H, _W = pl
        im = f if (nw, nh) == (w0, h0) else cv2.resize(f, (nw, nh), interpolation=cv2.INTER_LINEAR)
        if top or bottom or left or right:
            im = cv2.copyMakeBorder(im, top, bottom, left, right, cv2.BORDER_CONSTANT, value=(114, 114, 114))
        return im

    def prepare(self, frame: np.ndarray):
        """Préparation de l'image (réduction + bordure) faite par le PROCESSEUR, dans le thread de la source qui
        dépose l'image, hors du verrou du détecteur : pendant ce temps la carte graphique traite le lot précédent,
        et plusieurs caméras préparent leurs images en parallèle (OpenCV libère le GIL). None si le chemin direct
        n'est pas disponible (le détecteur préparera alors lui-même)."""
        if self._net is None:
            return None
        h0, w0 = frame.shape[:2]
        pl = _letterbox_plan(h0, w0, self.imgsz, self._stride, auto=True)
        return self._letterbox(frame, pl), (h0, w0, pl)

    def _forward(self, frames: list[np.ndarray], preps: list | None = None):
        """(sortie brute du réseau, plans de bordure, durées ms). `preps` : images déjà préparées par `prepare`
        (utilisées si toutes les images du lot ont la même taille, cas où la préparation est identique)."""
        torch = self._torch
        t0 = time.perf_counter()
        same = len({f.shape for f in frames}) == 1
        if same and preps and len(preps) == len(frames) and all(p is not None for p in preps):
            lot = [p[0] for p in preps]
            plans = [p[1] for p in preps]
        else:
            plans, lot = [], []
            for f in frames:
                h0, w0 = f.shape[:2]
                pl = _letterbox_plan(h0, w0, self.imgsz, self._stride, auto=same)
                lot.append(self._letterbox(f, pl))
                plans.append((h0, w0, pl))             # tailles différentes : toutes au carré imgsz (auto=False)
        arr = lot[0][None] if len(lot) == 1 else np.stack(lot)          # une seule image : pas de copie
        x = torch.from_numpy(np.ascontiguousarray(arr))                 # uint8 : 4× moins à transférer
        if self._dev.type == "cuda":
            x = x.pin_memory().to(self._dev, non_blocking=True)
        else:
            x = x.to(self._dev)
        x = x.permute(0, 3, 1, 2).flip(1).to(self._dtype).div_(255.0)  # BGR -> RGB, 0..1, sur la carte
        t1 = time.perf_counter()
        with torch.inference_mode():
            out = self._net(x)
        if isinstance(out, (list, tuple)):
            out = out[0]
        if isinstance(out, dict):
            out = next(iter(out.values()))
        res = out.float().cpu().numpy()                # (B, 300, 6) : un seul petit transfert
        t2 = time.perf_counter()
        return res, plans, ((t1 - t0) * 1000, (t2 - t1) * 1000)

    def _direct(self, frames: list[np.ndarray], conf: float, classes: list[int],
                preps: list | None = None) -> list[tuple[DetArray, dict]]:
        out, plans, (pre, inf) = self._forward(frames, preps)
        t = time.perf_counter()
        res = []
        cls_ok = np.asarray(classes, np.float32) if classes else None
        for o, (h0, w0, pl) in zip(out, plans):
            _nw, _nh, top, _b, left, _r, H, W = pl
            o = o[o[:, 4] >= conf]
            if cls_ok is not None and len(o):
                o = o[np.isin(o[:, 5], cls_ok)]
            o = o[np.argsort(-o[:, 4])[: self.max_det]]
            # même remise à l'échelle qu'Ultralytics (scale_boxes)
            gain = min(H / h0, W / w0)
            px, py = round((W - w0 * gain) / 2 - 0.1), round((H - h0 * gain) / 2 - 0.1)
            b = o[:, :4].copy()
            b[:, [0, 2]] = np.clip((b[:, [0, 2]] - px) / gain, 0, w0)
            b[:, [1, 3]] = np.clip((b[:, [1, 3]] - py) / gain, 0, h0)
            res.append(DetArray(b, o[:, 4], o[:, 5]))
        post = (time.perf_counter() - t) * 1000
        n = max(1, len(frames))
        speed = {"pretraitement": pre / n, "inference": inf / n, "post_traitement": post / n, "lot": len(frames)}
        return [(d, dict(speed)) for d in res]

    @staticmethod
    def _same(a: DetArray, b: DetArray) -> bool:
        """Deux jeux de détections équivalents (nombre et position des boîtes les plus sûres)."""
        if abs(len(a) - len(b)) > max(2, 0.1 * max(len(a), len(b))):
            return False
        if not len(a) or not len(b):
            return len(a) == len(b)
        top = a.xyxy[np.argsort(-a.conf)[:10]]
        for box in top:
            x1 = np.maximum(box[0], b.xyxy[:, 0]); y1 = np.maximum(box[1], b.xyxy[:, 1])
            x2 = np.minimum(box[2], b.xyxy[:, 2]); y2 = np.minimum(box[3], b.xyxy[:, 3])
            inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
            union = (box[2] - box[0]) * (box[3] - box[1]) + (b.xyxy[:, 2] - b.xyxy[:, 0]) * (b.xyxy[:, 3] - b.xyxy[:, 1]) - inter
            if float((inter / np.maximum(union, 1e-6)).max()) < 0.9:
                return False
        return True

    @property
    def precision_label(self) -> str:
        if not self._prec:
            return "FP32"
        return "FP16"

    def warmup(self) -> None:
        dummy = np.zeros((self.imgsz, self.imgsz, 3), np.uint8)
        try:
            self.predict(dummy, 0.5, [0, 1])
        except Exception:
            LOG.exception("Échec du préchauffage du détecteur")
            raise

    def _call(self, frames, conf: float, classes: list[int]):
        kw = dict(imgsz=self.imgsz, conf=conf, iou=self.iou, max_det=self.max_det, device=self.device,
                  classes=classes or None, verbose=False, batch=len(frames) if isinstance(frames, list) else 1)
        try:
            return self.model.predict(frames, **kw, **self._prec)
        except Exception as e:
            if "quantize" in self._prec:
                LOG.info("Argument 'quantize' refusé (%s) : essai avec half=True", e)
                self._prec = {"half": True}
                try:
                    return self.model.predict(frames, **kw, **self._prec)
                except Exception:
                    LOG.warning("Demi-précision indisponible : FP32")
                    self._prec = {}
                    return self.model.predict(frames, **kw)
            raise

    def predict(self, frame: np.ndarray, conf: float, classes: list[int]) -> tuple[DetArray, dict]:
        """Renvoie les détections et les durées (ms) de prétraitement / inférence / post-traitement."""
        return self.predict_batch([frame], conf, classes)[0]

    def predict_batch(self, frames: list[np.ndarray], conf: float, classes: list[int],
                      preps: list | None = None) -> list[tuple[DetArray, dict]]:
        """Un seul passage du modèle pour plusieurs images (sources différentes) : la carte graphique traite le lot
        d'un coup au lieu d'une image après l'autre. Les durées renvoyées sont celles du lot, par image."""
        with self.lock:
            if self._net is not None:
                try:
                    direct = self._direct(frames, conf, classes, preps)
                except Exception as e:                 # noqa: BLE001
                    LOG.warning("Inférence directe impossible (%s) : retour au chemin Ultralytics", e)
                    self._net, self.direct_state = None, f"abandonnée ({e})"
                    direct = None
                if direct is not None and self._verifs >= self.VERIFS:
                    return direct
                if direct is not None:                 # vérification sur les premières images réelles
                    ref = self._ultra(frames, conf, classes)
                    if any(len(d) or len(r) for (d, _), (r, _) in zip(direct, ref)):
                        if all(self._same(r, d) for (d, _), (r, _) in zip(direct, ref)):
                            self._verifs += 1
                            if self._verifs >= self.VERIFS:
                                self.direct_state = "active (vérifiée)"
                                LOG.info("Inférence directe vérifiée sur %d lots : activée", self.VERIFS)
                        else:
                            self._net = None
                            self.direct_state = "abandonnée (écart avec Ultralytics)"
                            LOG.warning("Inférence directe : écart avec Ultralytics (%s contre %s boîtes) : "
                                        "chemin Ultralytics conservé", [len(d) for d, _ in direct],
                                        [len(r) for r, _ in ref])
                    return ref
            return self._ultra(frames, conf, classes)

    def _ultra(self, frames: list[np.ndarray], conf: float, classes: list[int]) -> list[tuple[DetArray, dict]]:
        """Chemin Ultralytics (model.predict)."""
        res = self._call(list(frames) if len(frames) > 1 else frames[0], conf, classes)
        out = []
        for r in res:
            b = r.boxes
            if b is None or len(b) == 0:
                det = DetArray(np.zeros((0, 4)), np.zeros(0), np.zeros(0))
            else:
                d = b.data.cpu().numpy()                 # un seul transfert GPU -> mémoire : x1 y1 x2 y2 conf cls
                det = DetArray(d[:, :4], d[:, 4], d[:, 5])
            speed = dict(getattr(r, "speed", {}) or {})
            out.append((det, {"pretraitement": speed.get("preprocess", 0.0), "inference": speed.get("inference", 0.0),
                              "post_traitement": speed.get("postprocess", 0.0), "lot": len(frames)}))
        return out
