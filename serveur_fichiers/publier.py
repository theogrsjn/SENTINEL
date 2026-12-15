"""Prépare le dossier servi par le serveur de fichiers Sentinel (donnees/) et son index.json.

    python serveur_fichiers/publier.py                       # derniers paquet et application trouvés
    python serveur_fichiers/publier.py --paquet chemin.zip --application chemin.zip

Ce que fait le script :
  - paquet de modèles (zip du notebook 07) : copié SANS ses vidéos de démo dans donnees/paquets/ ; les vidéos vont
    dans donnees/demos/… (même chemin relatif que dans le paquet) et sont téléchargées à la demande par le logiciel ;
  - application (zip du dossier dist/SentinelVision, fait par construire_exe.ps1) : copiée dans donnees/application/ ;
  - lanceur (dist/SentinelVision.exe) : copié dans donnees/lanceur/ avec sa version (VERSION_LANCEUR de lanceur.py) ;
    les lanceurs déjà distribués se remplacent tout seuls par cette version au prochain démarrage ;
  - index.json : versions, tailles et empreintes sha256 de tout ce qui est publié (lu par le lanceur et le logiciel).
Ensuite : copier le dossier donnees/ sur le serveur (ou le monter dans le conteneur, voir docker-compose.yml).
Bibliothèque standard seulement."""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import re
import shutil
import zipfile
from pathlib import Path

ICI = Path(__file__).resolve().parent
DEPOT = ICI.parent
LOGICIEL = DEPOT / "sentinel_demo"


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def fiche(p: Path, donnees: Path) -> dict:
    return {"fichier": p.relative_to(donnees).as_posix(), "taille": p.stat().st_size, "sha256": sha256(p)}


def version_logiciel() -> str:
    txt = (LOGICIEL / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', txt)
    return m.group(1) if m else "0"


def version_lanceur() -> str:
    txt = (LOGICIEL / "lanceur" / "lanceur.py").read_text(encoding="utf-8")
    m = re.search(r'^VERSION_LANCEUR\s*=\s*"([^"]+)"', txt, re.M)
    return m.group(1) if m else "0"


def publier_lanceur(src: Path, donnees: Path, version: str) -> dict:
    dest = donnees / "lanceur" / f"SentinelVision_lanceur_{version}.exe"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    for ancien in dest.parent.glob("SentinelVision_lanceur_*.exe"):
        if ancien != dest:
            ancien.unlink()
    print(f"lanceur {version} : {dest.stat().st_size / 1e6:.0f} Mo")
    return {"version": version, **fiche(dest, donnees)}


def plus_recent(dossier: Path, motif: str) -> Path | None:
    c = sorted(dossier.glob(motif), key=lambda p: p.stat().st_mtime) if dossier.is_dir() else []
    return c[-1] if c else None


def publier_paquet(zip_src: Path, donnees: Path) -> dict:
    """Copie allégée du paquet (sans demos/) + vidéos de démo à part, au même chemin relatif."""
    nom = zip_src.stem
    dest = donnees / "paquets" / f"{nom}.zip"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_src) as z:
        noms = z.namelist()
        manif = min((n for n in noms if n.endswith("manifest.json")), key=len)
        prefixe = manif[: -len("manifest.json")]                     # dossier racine du paquet dans le zip
        n_demos = 0
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_STORED, allowZip64=True) as zo:
            for info in z.infolist():
                rel = info.filename[len(prefixe):] if info.filename.startswith(prefixe) else info.filename
                if rel.startswith("demos/"):
                    if not info.is_dir():
                        cible = donnees / rel
                        cible.parent.mkdir(parents=True, exist_ok=True)
                        if not (cible.is_file() and cible.stat().st_size == info.file_size):
                            with z.open(info) as fs, open(cible, "wb") as fd:
                                shutil.copyfileobj(fs, fd, 1 << 20)
                        n_demos += 1
                    continue
                with z.open(info) as fs:
                    zo.writestr(info, fs.read()) if info.file_size < (64 << 20) else _copier_gros(zo, info, fs)
    print(f"paquet {nom} : {dest.stat().st_size / 1e6:.0f} Mo sans les vidéos ; {n_demos} vidéo(s) de démo à part")
    return {"nom": nom, **fiche(dest, donnees)}


def _copier_gros(zo: zipfile.ZipFile, info: zipfile.ZipInfo, fs) -> None:
    with zo.open(zipfile.ZipInfo(info.filename, info.date_time), "w", force_zip64=True) as fd:
        shutil.copyfileobj(fs, fd, 1 << 20)


def publier_application(src: Path, donnees: Path, version: str) -> dict:
    dest = donnees / "application" / f"SentinelVision_{version}.zip"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():                                   # dossier dist/SentinelVision : zippé ici
        print(f"compression de {src} (plusieurs Go, quelques minutes)…")
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as zo:
            for p in sorted(src.rglob("*")):
                if p.is_file():
                    zo.write(p, p.relative_to(src).as_posix())
    elif src.resolve() != dest.resolve():
        shutil.copy2(src, dest)
    for ancien in dest.parent.glob("SentinelVision_*.zip"):
        if ancien != dest:
            ancien.unlink()
    print(f"application {version} : {dest.stat().st_size / 1e9:.2f} Go")
    return {"version": version, **fiche(dest, donnees)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--paquet", help="zip du paquet (défaut : le plus récent sentinel_demo_pack*.zip de sentinel_demo/)")
    ap.add_argument("--application", help="zip ou dossier de l'application (défaut : sentinel_demo/dist/SentinelVision)")
    ap.add_argument("--lanceur", help="exe du lanceur (défaut : sentinel_demo/dist/SentinelVision.exe)")
    ap.add_argument("--version", help="version de l'application (défaut : __version__ de sentinel_demo)")
    ap.add_argument("--donnees", default=str(ICI / "donnees"), help="dossier servi par nginx")
    ap.add_argument("--garder-anciens", action="store_true", help="ne pas supprimer les anciens paquets publiés")
    a = ap.parse_args()

    donnees = Path(a.donnees)
    donnees.mkdir(parents=True, exist_ok=True)
    idx_path = donnees / "index.json"
    index = json.loads(idx_path.read_text(encoding="utf-8")) if idx_path.is_file() else {}

    paquet = Path(a.paquet) if a.paquet else plus_recent(LOGICIEL, "sentinel_demo_pack*.zip")
    if paquet and paquet.is_file():
        index["paquet"] = publier_paquet(paquet, donnees)
        if not a.garder_anciens:
            for ancien in (donnees / "paquets").glob("*.zip"):
                if ancien.stem != index["paquet"]["nom"]:
                    ancien.unlink()
    else:
        print("aucun paquet à publier (--paquet)")

    appli = Path(a.application) if a.application else LOGICIEL / "dist" / "SentinelVision"
    if appli.exists():
        index["application"] = publier_application(appli, donnees, a.version or version_logiciel())
    else:
        print(f"aucune application à publier ({appli} absent : lancer construire_exe.ps1)")

    lanceur = Path(a.lanceur) if a.lanceur else LOGICIEL / "dist" / "SentinelVision.exe"
    if lanceur.is_file():
        index["lanceur"] = publier_lanceur(lanceur, donnees, version_lanceur())
    else:
        print(f"aucun lanceur à publier ({lanceur} absent : construire_exe.ps1 -Lanceur)")

    index["fichiers"] = {p.relative_to(donnees).as_posix(): {"taille": p.stat().st_size, "sha256": sha256(p)}
                         for p in sorted((donnees / "demos").rglob("*")) if p.is_file()}
    index["genere"] = datetime.datetime.now().isoformat(timespec="seconds")
    idx_path.write_text(json.dumps(index, indent=1, ensure_ascii=False), encoding="utf-8")
    total = sum(p.stat().st_size for p in donnees.rglob("*") if p.is_file())
    print(f"index.json écrit : {len(index['fichiers'])} vidéo(s) de démo ; {total / 1e9:.2f} Go à servir dans {donnees}")


if __name__ == "__main__":
    main()
