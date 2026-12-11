"""Bloc « Performances » : chiffres clés et courbes en direct. S'adapte à la largeur (colonne étroite ou grand bloc)."""
from __future__ import annotations

from collections import deque

from PySide6.QtWidgets import QComboBox, QGridLayout, QVBoxLayout, QWidget

from .charts import LineChart
from .widgets import MiniStat

FENETRE = 300          # secondes affichées
TIP_GPU = ("Utilisation CUDA de la carte graphique (pilote NVIDIA, même mesure que nvidia-smi) : part du temps "
           "pendant laquelle un calcul tourne. Le Gestionnaire des tâches de Windows affiche par défaut le moteur "
           "« 3D », où la détection et la Re-ID n'apparaissent presque pas.")
LARGE = 760            # au-delà : cartes sur une ligne, courbes en 2 colonnes


class _Plot:
    def __init__(self, titre: str, unite: str):
        self.titre, self.unite = titre, unite
        self.w = LineChart()

    def set(self, key, name: str, xs, ys) -> None:
        self.w.set(key, name, xs, ys)

    def prune(self, keep) -> None:
        self.w.prune(keep)


class PerfTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)
        self.cards_grid = QGridLayout()
        self.cards_grid.setSpacing(4)
        self.c_fps = MiniStat("Analysées / s", tooltip="Images analysées par seconde, toutes sources")
        self.c_lat = MiniStat("Latence p50", tooltip="Capture → affichage, médiane, source la plus lente")
        self.c_drop = MiniStat("Éjectées", tooltip="Part des images remplacées par une plus récente avant "
                                                   "analyse (voulu : le retard ne s'accumule pas)")
        self.c_gpu = MiniStat("GPU · CUDA", tooltip=TIP_GPU)
        self.c_cpu = MiniStat("CPU / RAM")
        self.c_file = MiniStat("Files", tooltip="Écritures disque en attente · demandes de ré-identification")
        self.cards = [self.c_fps, self.c_lat, self.c_drop, self.c_gpu, self.c_cpu, self.c_file]
        lay.addLayout(self.cards_grid)
        self.t0 = None
        self.hist: dict = {}
        self.sys = {k: deque(maxlen=FENETRE) for k in ("t", "gpu", "gpu3d", "cpu", "mem")}
        self._wide = None
        self.choix = QComboBox()
        for k, t in (("fps", "Images par seconde"), ("lat", "Latence capture → affichage"), ("drop", "Images éjectées"),
                     ("sys", "Système (GPU, CPU)"), ("tout", "Toutes les courbes")):
            self.choix.addItem(t, k)
        self.choix.setObjectName("compact")
        self.choix.currentIndexChanged.connect(self._relayout_plots)
        lay.addWidget(self.choix)
        self.plots = {"fps": _Plot("Images par seconde", "i/s"), "lat": _Plot("Latence capture → affichage (p50)", "ms"),
                      "drop": _Plot("Images éjectées", "%"), "sys": _Plot("Système", "%")}
        self.plot_grid = QGridLayout()
        lay.addLayout(self.plot_grid)
        lay.addStretch(1)
        self._relayout()

    # ---------------------------------------------------------------- mise en page adaptative
    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if (self.width() >= LARGE) != self._wide:
            self._relayout()

    def _relayout(self) -> None:
        self._wide = self.width() >= LARGE
        cols = len(self.cards) if self._wide else 3
        for c in self.cards:
            self.cards_grid.removeWidget(c)
        for i, c in enumerate(self.cards):
            self.cards_grid.addWidget(c, i // cols, i % cols)
        self._relayout_plots()

    def _relayout_plots(self) -> None:
        if self.plots is None:
            return
        for p in self.plots.values():
            self.plot_grid.removeWidget(p.w)
            p.w.hide()
        k = self.choix.currentData()
        montrees = list(self.plots) if k == "tout" else [k]
        cols = 2 if self._wide and len(montrees) > 1 else 1
        for i, n in enumerate(montrees):
            self.plot_grid.addWidget(self.plots[n].w, i // cols, i % cols)
            self.plots[n].w.show()

    # ---------------------------------------------------------------- données
    def update_metrics(self, data: dict) -> None:
        t = data["t"]
        if self.t0 is None:
            self.t0 = t
        x = t - self.t0
        srcs = data["sources"]
        g = data["gpu"]
        self.c_fps.set(f"{sum(m['fps_analyse'] for m in srcs.values()):.1f}")
        lats = [m["latences"].get("bout_en_bout", (0, 0))[0] or 0 for m in srcs.values()]
        self.c_lat.set(f"{max(lats):.0f} ms" if lats else "—", "#d29922" if lats and max(lats) > 500 else None)
        drop = max((m["drop"] for m in srcs.values()), default=None)
        self.c_drop.set(f"{100 * drop:.0f} %" if drop is not None else "—", "#d29922" if drop and drop > 0.5 else None)
        if "gpu_util" in g:
            mem = f" · {g.get('gpu_mem_used_mo', 0) / 1024:.1f}/{g.get('gpu_mem_total_mo', 0) / 1024:.0f} G" if g.get("gpu_mem_total_mo") else ""
            self.c_gpu.set(f"{g['gpu_util']:.0f} %{mem}", "#d29922" if g["gpu_util"] >= 95 else None)
        else:
            self.c_gpu.set("n/d")
        self.c_gpu.setToolTip(self._detail_gpu(g))
        self.c_cpu.set(f"{g.get('cpu_util', 0):.0f} / {g.get('ram_util', 0):.0f} %")
        self.c_file.set(f"{data['ecritures_en_attente']} · {data['reid_file']}")
        for sid, m in srcs.items():
            h = self.hist.setdefault(sid, {k: deque(maxlen=FENETRE) for k in ("t", "src", "ana", "lat", "drop")})
            h["t"].append(x)
            h["src"].append(m["fps_source"])
            h["ana"].append(m["fps_analyse"])
            h["lat"].append(m["latences"].get("bout_en_bout", (0, 0))[0] or 0)
            h["drop"].append(100 * m["drop"])
        for sid in [s for s in self.hist if s not in srcs]:
            del self.hist[sid]
        self.sys["t"].append(x)
        self.sys["gpu"].append(g.get("gpu_util", 0))
        self.sys["gpu3d"].append(g.get("win_3d", 0))
        self.sys["cpu"].append(g.get("cpu_util", 0))
        self.sys["mem"].append(100 * g["gpu_mem_used_mo"] / g["gpu_mem_total_mo"] if g.get("gpu_mem_total_mo") else 0)
        if self.plots is None or not self.isVisible():
            return
        for sid, h in self.hist.items():
            nom = srcs[sid]["nom"]
            self.plots["fps"].set((sid, "src"), f"{nom} reçues", h["t"], h["src"])
            self.plots["fps"].set((sid, "ana"), f"{nom} analysées", h["t"], h["ana"])
            self.plots["lat"].set(sid, nom, h["t"], h["lat"])
            self.plots["drop"].set(sid, nom, h["t"], h["drop"])
        vivants = set(self.hist)
        self.plots["fps"].prune({(s, k) for s in vivants for k in ("src", "ana")})
        self.plots["lat"].prune(vivants)
        self.plots["drop"].prune(vivants)
        self.plots["sys"].set("gpu", "GPU CUDA", self.sys["t"], self.sys["gpu"])
        if "win_3d" in g:
            self.plots["sys"].set("gpu3d", "GPU 3D (Gestionnaire des tâches)", self.sys["t"], self.sys["gpu3d"])
        self.plots["sys"].set("mem", "Mémoire GPU", self.sys["t"], self.sys["mem"])
        self.plots["sys"].set("cpu", "CPU", self.sys["t"], self.sys["cpu"])

    @staticmethod
    def _detail_gpu(g: dict) -> str:
        lignes = [TIP_GPU, ""]
        if "gpu_util" in g:
            src = "compteurs Windows (NVML indisponible)" if g.get("gpu_util_source") == "windows" else "NVML / nvidia-smi"
            lignes.append(f"CUDA, toute la carte : {g['gpu_util']:.0f} %  ({src})")
        if "gpu_util_sentinel" in g:
            lignes.append(f"dont Sentinel Vision : {g['gpu_util_sentinel']:.0f} %")
        if "win_calcul" in g:
            lignes.append(f"Windows, moteurs de calcul (Cuda / Compute) : {g['win_calcul']:.0f} %"
                          + (f"  · Sentinel : {g['win_calcul_sentinel']:.0f} %" if "win_calcul_sentinel" in g else ""))
        if "win_3d" in g:
            lignes.append(f"Windows, moteur 3D (vue par défaut du Gestionnaire) : {g['win_3d']:.0f} %")
        if g.get("gpu_mem_total_mo"):
            lignes.append(f"Mémoire : {g.get('gpu_mem_used_mo', 0) / 1024:.1f} / {g['gpu_mem_total_mo'] / 1024:.1f} Go"
                          + (f"  (PyTorch : {g['torch_mem_mo'] / 1024:.1f} Go)" if g.get("torch_mem_mo") else ""))
        return "\n".join(lignes)
