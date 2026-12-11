# -*- mode: python ; coding: utf-8 -*-
# Lanceur : UN SEUL fichier SentinelVision.exe (quelques Mo, onefile), le seul à distribuer.
# Construction : construire_exe.ps1 -Lanceur (ne pas lancer pyinstaller à la main).
import os

ICI = SPECPATH                                            # ...\sentinel_demo\lanceur
RACINE = os.path.abspath(os.path.join(ICI, "..", ".."))   # dossier parent de sentinel_demo
icone = os.path.join(ICI, "..", "exe", "sentinel.ico")

a = Analysis(
    [os.path.join(ICI, "lanceur.py")],
    pathex=[RACINE],
    hiddenimports=["sentinel_demo.utils.distant"],
    # le lanceur ne fait que télécharger et démarrer l'application : rien de lourd
    excludes=["torch", "torchvision", "ultralytics", "cv2", "numpy", "PySide6", "scipy", "PIL", "matplotlib",
              "pandas", "sentinel_demo.ui", "sentinel_demo.core", "sentinel_demo.inference"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="SentinelVision",
    console=False,
    icon=icone if os.path.exists(icone) else None,
    upx=False,
    runtime_tmpdir=None,
)
