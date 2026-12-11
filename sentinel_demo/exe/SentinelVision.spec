# -*- mode: python ; coding: utf-8 -*-
# Construction : sentinel_demo\construire_exe.ps1 (ne pas lancer pyinstaller à la main).
# Sortie en dossier (« onedir ») : démarrage rapide, contrairement à un exe unique qui se décompresserait
# (plusieurs Go avec PyTorch CUDA) à chaque lancement.
import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ICI = SPECPATH                                            # ...\sentinel_demo\exe
RACINE = os.path.abspath(os.path.join(ICI, "..", ".."))   # dossier parent de sentinel_demo (import du paquet)

datas = collect_data_files("ultralytics")                 # configurations YAML (trackers, modèles)
# Ultralytics lit les versions installées (importlib.metadata) : les métadonnées doivent suivre
for paquet in ("ultralytics", "torch", "torchvision", "numpy", "opencv-python", "pillow", "pyyaml", "scipy",
               "psutil", "lap", "PySide6", "requests"):
    try:
        datas += copy_metadata(paquet)
    except Exception:
        pass

hidden = ["lap", "scipy.optimize", "pynvml"]       # pynvml = paquet nvidia-ml-py
hidden += collect_submodules("ultralytics.trackers")
for m in ("analytics", "capture", "inference", "storage", "ui", "utils"):
    hidden += collect_submodules(f"sentinel_demo.{m}")

# torchvision récent : extension compilée « _C_stable.pyd » (NMS…) que les hooks PyInstaller ne connaissent pas
# encore ; chargée depuis le dossier du paquet torchvision → copiée au même endroit avec ses DLL.
import glob
import torchvision as _tv
binaries = [(p, "torchvision") for p in glob.glob(os.path.join(os.path.dirname(_tv.__file__), "*.pyd"))
            + glob.glob(os.path.join(os.path.dirname(_tv.__file__), "*.dll"))]

icone = os.path.join(ICI, "sentinel.ico")

a = Analysis(
    [os.path.join(ICI, "entree.py")],
    pathex=[RACINE],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    # pyqtgraph remplacé par ui/charts.py ; matplotlib / pandas / polars ne servent qu'aux graphiques d'entraînement
    # d'Ultralytics (jamais importés en inférence) : les exclure allège l'exe et accélère le démarrage
    excludes=["tkinter", "pytest", "IPython", "jupyter", "notebook", "tensorboard", "sentinel_demo.tests",
              "pyqtgraph", "matplotlib", "pandas", "polars", "seaborn", "torch.utils.tensorboard",
              "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
              "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.QtQuick3D", "PySide6.QtPdf"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SentinelVision",
    console=False,                                         # erreurs affichées dans l'écran de chargement + journal
    icon=icone if os.path.exists(icone) else None,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="SentinelVision", upx=False)
