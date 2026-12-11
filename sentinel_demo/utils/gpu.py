"""Matériel : liste des appareils de calcul (cartes graphiques, processeur) et mesures (GPU via pynvml, CPU via
psutil). Tout est optionnel : sans pynvml ni psutil, les mesures sont simplement absentes."""
from __future__ import annotations

import os
import platform
import time

_nvml = None
_handles: dict[int, object] = {}
_cpu_name: str | None = None


# ---------------------------------------------------------------------------------------------------- processeur
def cpu_name() -> str:
    """Nom commercial du processeur (« Intel Core i7-12700H »…), lu une seule fois."""
    global _cpu_name
    if _cpu_name is None:
        nom = ""
        if platform.system() == "Windows":
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                    nom = str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
            except OSError:
                nom = ""
        elif platform.system() == "Linux":
            try:
                with open("/proc/cpuinfo", encoding="utf-8") as f:
                    nom = next((l.split(":", 1)[1].strip() for l in f if l.startswith("model name")), "")
            except OSError:
                nom = ""
        _cpu_name = " ".join((nom or platform.processor() or platform.machine() or "Processeur").split())
    return _cpu_name


def cpu_threads() -> int:
    return os.cpu_count() or 1


def device_index(device: str) -> int:
    """« cuda:1 » -> 1 ; « cuda » -> 0."""
    try:
        return int(device.split(":")[1]) if ":" in device else 0
    except ValueError:
        return 0


# ---------------------------------------------------------------------------------------------------- appareils
def list_devices() -> list[dict]:
    """Appareils proposés à l'utilisateur, cartes graphiques d'abord :
    {"id": "cuda:0", "kind": "gpu", "name": "NVIDIA GeForce RTX 4070", "detail": "12 Go · CUDA 8.9", "mem_go": 12.0}
    puis {"id": "cpu", "kind": "cpu", "name": <processeur>, "detail": "16 threads"}."""
    out: list[dict] = []
    try:
        import torch
        if torch.cuda.is_available():
            for i in range(torch.cuda.device_count()):
                p = torch.cuda.get_device_properties(i)
                mem = p.total_memory / 1024 ** 3
                out.append({"id": f"cuda:{i}", "kind": "gpu", "name": p.name, "mem_go": mem,
                            "detail": f"{mem:.0f} Go · capacité CUDA {p.major}.{p.minor}"})
        elif getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            out.append({"id": "mps", "kind": "gpu", "name": "Apple (MPS)", "mem_go": 0.0, "detail": "mémoire partagée"})
    except Exception:                                        # noqa: BLE001 - PyTorch absent ou pilote cassé
        pass
    out.append({"id": "cpu", "kind": "cpu", "name": cpu_name(), "mem_go": 0.0, "detail": f"{cpu_threads()} threads"})
    return out


def device_name(device: str) -> str:
    try:
        import torch
        if device.startswith("cuda") and torch.cuda.is_available():
            return torch.cuda.get_device_name(device_index(device))
        if device == "mps":
            return "Apple GPU (MPS)"
    except Exception:
        pass
    return cpu_name()


def gpu_status() -> tuple[bool, str, str]:
    """(GPU utilisable par PyTorch ?, description de la première carte, explication si non utilisable)."""
    import shutil
    try:
        import torch
    except Exception as e:                                   # noqa: BLE001
        return False, "", f"PyTorch introuvable ({e})."
    try:
        if torch.cuda.is_available():
            p = torch.cuda.get_device_properties(0)
            return True, f"{p.name} · {p.total_memory / 1024 ** 3:.0f} Go", ""
        if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            return True, "Apple (MPS)", ""
    except Exception as e:                                   # noqa: BLE001
        return False, "", f"Carte graphique inaccessible : {e}"
    if shutil.which("nvidia-smi"):
        return False, "", (f"Carte NVIDIA détectée, mais PyTorch est installé sans CUDA (torch {torch.__version__}). "
                           "Lancez le logiciel depuis l'environnement .venv, ou installez PyTorch CUDA "
                           "(Python 3.10 à 3.12).")
    return False, "", "Aucune carte graphique NVIDIA détectée : l'analyse tournera sur le processeur."


# ---------------------------------------------------------------------------------------------------- mesures
def _handle(index: int):
    """Poignée NVML de la carte n° index (même numérotation que CUDA : CUDA_DEVICE_ORDER=PCI_BUS_ID, voir app.py)."""
    global _nvml
    if _nvml is False:
        return None
    if _nvml is None:
        try:
            import pynvml
            pynvml.nvmlInit()
            _nvml = pynvml
        except Exception:
            _nvml = False
            return None
    if index not in _handles:
        try:
            _handles[index] = _nvml.nvmlDeviceGetHandleByIndex(index)
        except Exception:
            _handles[index] = None
    return _handles[index]


# ---------------------------------------------------------------------------------------------------- Windows
class _MoteursWindows:
    """Utilisation des moteurs du GPU vue par Windows (compteurs « GPU Engine », ceux du Gestionnaire des tâches),
    lue dans un thread à part (la lecture de ces compteurs prend quelques dizaines de ms).

    Le Gestionnaire des tâches affiche par défaut le moteur **3D** : un calcul CUDA (détection, Re-ID) n'y apparaît
    presque pas, d'où un GPU qui semble peu utilisé. Ici on relève, pour la carte utilisée par ce processus :
    « 3d » (ce que montre le Gestionnaire par défaut) et « calcul » (moteurs Cuda / Compute, ce que fait le logiciel).
    """

    MOTIF = None

    def __init__(self):
        import ctypes
        import re
        import threading
        from ctypes import wintypes
        self._ct, self._wt = ctypes, wintypes
        self.MOTIF = re.compile(r"pid_(\d+)_luid_(0x[0-9A-Fa-f]+_0x[0-9A-Fa-f]+)_phys_(\d+)_eng_(\d+)_engtype_(.*)$")
        self._pdh = ctypes.WinDLL("pdh")

        class Valeur(ctypes.Structure):
            _fields_ = [("CStatus", wintypes.DWORD), ("doubleValue", ctypes.c_double)]

        class Element(ctypes.Structure):
            _fields_ = [("szName", wintypes.LPWSTR), ("FmtValue", Valeur)]

        self._Element = Element
        self._q, self._c = wintypes.HANDLE(), wintypes.HANDLE()
        if self._pdh.PdhOpenQueryW(None, None, ctypes.byref(self._q)) != 0:
            raise OSError("PdhOpenQuery")
        if self._pdh.PdhAddEnglishCounterW(self._q, "\\GPU Engine(*)\\Utilization Percentage", None,
                                           ctypes.byref(self._c)) != 0:
            raise OSError("compteurs GPU Engine indisponibles")
        self._pdh.PdhCollectQueryData(self._q)
        self.pid = os.getpid()
        self.luid: str | None = None
        self.mesure: dict = {}
        self._stop = threading.Event()
        threading.Thread(target=self._boucle, name="mesure-gpu-windows", daemon=True).start()

    def _lire(self) -> list[tuple[str, float]]:
        ct, wt = self._ct, self._wt
        if self._pdh.PdhCollectQueryData(self._q) != 0:
            return []
        fmt = 0x00000200 | 0x00008000                      # PDH_FMT_DOUBLE | PDH_FMT_NOCAP100
        taille, n = wt.DWORD(0), wt.DWORD(0)
        self._pdh.PdhGetFormattedCounterArrayW(self._c, fmt, ct.byref(taille), ct.byref(n), None)
        if not taille.value:
            return []
        buf = (ct.c_byte * taille.value)()
        if self._pdh.PdhGetFormattedCounterArrayW(self._c, fmt, ct.byref(taille), ct.byref(n), buf) != 0:
            return []
        el = ct.cast(buf, ct.POINTER(self._Element))
        return [(el[i].szName or "", el[i].FmtValue.doubleValue) for i in range(n.value)
                if el[i].FmtValue.CStatus in (0, 1)]

    @staticmethod
    def _calcul(engtype: str) -> bool:
        t = engtype.lower()
        return t.startswith("cuda") or t.startswith("compute")

    def _echantillon(self) -> None:
        moteurs: dict[tuple, float] = {}                   # (luid, phys, eng, type) -> somme sur les processus
        a_nous: dict[str, float] = {}                      # luid -> calcul de ce processus (max des moteurs)
        nos_luids: dict[str, int] = {}
        for nom, v in self._lire():
            m = self.MOTIF.search(nom)
            if not m:
                continue
            pid, luid, phys, eng, typ = int(m.group(1)), m.group(2), m.group(3), m.group(4), m.group(5)
            cle = (luid, phys, eng, typ)
            moteurs[cle] = moteurs.get(cle, 0.0) + v
            if pid == self.pid and self._calcul(typ):
                a_nous[luid] = max(a_nous.get(luid, 0.0), v)
                nos_luids[luid] = nos_luids.get(luid, 0) + (2 if "cuda" in typ.lower() else 1)
        if self.luid is None or self.luid not in nos_luids:
            # carte de ce processus : celle où il a des moteurs de calcul (« Cuda » = NVIDIA en priorité)
            if nos_luids:
                self.luid = max(nos_luids, key=lambda l: (nos_luids[l], a_nous.get(l, 0.0)))
        if self.luid is None:
            self.mesure = {}
            return
        trois_d = [v for (l, _, _, t), v in moteurs.items() if l == self.luid and t.lower() == "3d"]
        calcul = [v for (l, _, _, t), v in moteurs.items() if l == self.luid and self._calcul(t)]
        self.mesure = {"win_3d": min(max(trois_d, default=0.0), 100.0),
                       "win_calcul": min(max(calcul, default=0.0), 100.0),
                       "win_calcul_sentinel": min(a_nous.get(self.luid, 0.0), 100.0)}

    def _boucle(self) -> None:
        while not self._stop.wait(1.0):
            try:
                self._echantillon()
            except Exception:                              # noqa: BLE001 - mesure facultative
                self.mesure = {}


_win = None


def _moteurs_windows() -> dict:
    global _win
    if _win is False or platform.system() != "Windows":
        return {}
    if _win is None:
        try:
            _win = _MoteursWindows()
        except Exception:                                  # noqa: BLE001 - compteurs absents : mesure ignorée
            _win = False
            return {}
    return dict(_win.mesure)


_derniere_proc = 0
_dernier_nvml: dict[int, tuple[float, dict]] = {}


def _part_processus(h) -> float | None:
    """Part du GPU (multiprocesseurs) utilisée par CE processus, selon NVML ; None si non pris en charge
    (fréquent sous Windows en mode WDDM)."""
    global _derniere_proc
    if _derniere_proc is False:
        return None
    try:
        echantillons = _nvml.nvmlDeviceGetProcessUtilization(h, _derniere_proc)
    except Exception as e:                                 # noqa: BLE001
        introuvable = getattr(_nvml, "NVMLError_NotFound", None)
        if introuvable is not None and isinstance(e, introuvable):
            return 0.0                                     # aucun échantillon depuis la dernière lecture : rien n'a tourné
        _derniere_proc = False                             # non pris en charge par ce pilote : on n'insiste pas
        return None
    pid = os.getpid()
    vals = [e.smUtil for e in echantillons if e.pid == pid]
    if echantillons:
        _derniere_proc = max(e.timeStamp for e in echantillons)
    return float(max(vals)) if vals else 0.0


def gpu_stats(device: str = "cuda:0") -> dict:
    """Mesures du GPU et du processeur.

    - ``gpu_util`` : utilisation **CUDA** selon le pilote NVIDIA (NVML, la même valeur que ``nvidia-smi``) : part du
      temps pendant laquelle au moins un calcul tourne sur la carte. C'est la vraie charge du logiciel.
    - ``gpu_util_sentinel`` : part due à ce processus (si le pilote la fournit).
    - ``win_3d`` / ``win_calcul`` : vue de Windows (Gestionnaire des tâches) : moteur 3D (affiché par défaut) et
      moteurs de calcul (Cuda / Compute).
    """
    out = {}
    if device.startswith("cuda"):
        h = _handle(device_index(device))
        if h is not None:
            i = device_index(device)
            try:
                u = _nvml.nvmlDeviceGetUtilizationRates(h)
                m = _nvml.nvmlDeviceGetMemoryInfo(h)
                out = {"gpu_util": float(u.gpu), "gpu_mem_used_mo": m.used / 1e6, "gpu_mem_total_mo": m.total / 1e6}
                _dernier_nvml[i] = (time.monotonic(), dict(out))
            except Exception:
                # certains pilotes (portables, carte en économie d'énergie) refusent une lecture sur deux :
                # on garde la dernière valeur lue pendant quelques secondes plutôt que d'afficher « n/d »
                t, d = _dernier_nvml.get(i, (0.0, {}))
                if time.monotonic() - t < 5.0:
                    out = dict(d)
            part = _part_processus(h)
            if part is not None:
                out["gpu_util_sentinel"] = part
        out.update(_moteurs_windows())
        if "gpu_util" not in out and "win_calcul" in out:    # pas de NVML : la vue de Windows en secours
            out["gpu_util"] = out["win_calcul"]
            out["gpu_util_source"] = "windows"
        try:
            import torch
            if torch.cuda.is_available():
                i = device_index(device)
                out.setdefault("gpu_mem_used_mo", torch.cuda.memory_reserved(i) / 1e6)
                out["torch_mem_mo"] = torch.cuda.memory_allocated(i) / 1e6
        except Exception:
            pass
    try:
        import psutil
        out["cpu_util"] = float(psutil.cpu_percent(interval=None))
        out["ram_util"] = float(psutil.virtual_memory().percent)
    except Exception:
        pass
    return out
