"""Fichiers distants : le serveur de fichiers Sentinel (dossier serveur_fichiers/, image Docker nginx) met à disposition
l'application, le paquet de modèles et les vidéos de démo ; ils sont téléchargés à la demande dans C:\\SentinelVision.

Le serveur publie un index.json (écrit par serveur_fichiers/publier.py) :
    {"application": {"version", "fichier", "taille", "sha256"},
     "paquet": {"nom", "fichier", "taille", "sha256"},
     "fichiers": {"demos/…/c006.mp4": {"taille", "sha256"}, …}}
Bibliothèque standard seulement (aussi utilisée par le lanceur, qui doit rester léger)."""
from __future__ import annotations

import hashlib
import json
import os
import ssl
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

SERVEUR_DEFAUT = "https://sentinnel.corextension.fr"
AGENT = "SentinelVision"


def serveur(reglage: str = "") -> str:
    """Adresse du serveur : variable SENTINEL_SERVEUR, sinon réglage du logiciel, sinon l'adresse par défaut."""
    return (os.environ.get("SENTINEL_SERVEUR") or reglage or SERVEUR_DEFAUT).rstrip("/")


def url_de(base: str, rel: str) -> str:
    return base.rstrip("/") + "/" + urllib.request.pathname2url(rel.replace("\\", "/")).lstrip("/")


def _ouvrir(url: str, timeout: float, debut: int = 0):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, **({"Range": f"bytes={debut}-"} if debut else {})})
    return urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context())


def lire_index(base: str, timeout: float = 5.0) -> dict | None:
    """index.json du serveur, ou None si le serveur est injoignable (le logiciel continue alors hors ligne)."""
    try:
        with _ouvrir(url_de(base, "index.json") + f"?t={int(time.time())}", timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError, urllib.error.URLError):
        return None


def sha256_fichier(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


class TelechargementAnnule(Exception):
    pass


def telecharger(url: str, dest: Path, sha256: str = "", taille: int = 0,
                progres: Callable[[int, int], None] | None = None,
                annule: Callable[[], bool] | None = None, timeout: float = 30.0) -> Path:
    """Télécharge url vers dest. Reprend un téléchargement interrompu (fichier .part + requête Range), vérifie la taille
    et l'empreinte sha256 si elles sont connues, puis renomme : dest n'existe jamais à moitié écrit."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if sha256:   # adresse propre à chaque version du fichier : un cache (Cloudflare…) ne peut pas servir l'ancienne
        url += ("&" if "?" in url else "?") + f"v={sha256[:16]}"
    part = dest.with_name(dest.name + ".part")
    deja = part.stat().st_size if part.exists() else 0
    if taille and deja > taille:
        part.unlink()
        deja = 0
    for essai in range(3):
        try:
            with _ouvrir(url, timeout, deja) as r:
                if deja and r.status != 206:           # le serveur ignore la reprise : on repart de zéro
                    deja = 0
                total = taille or (deja + int(r.headers.get("Content-Length") or 0))
                with open(part, "ab" if deja else "wb") as f:
                    fait = deja
                    while True:
                        if annule and annule():
                            raise TelechargementAnnule()
                        bloc = r.read(1 << 20)
                        if not bloc:
                            break
                        f.write(bloc)
                        fait += len(bloc)
                        if progres:
                            progres(fait, total)
            break
        except TelechargementAnnule:
            raise
        except (OSError, urllib.error.URLError):
            if essai == 2:
                raise
            time.sleep(2 * (essai + 1))
            deja = part.stat().st_size if part.exists() else 0
    recu = part.stat().st_size
    if taille and recu != taille:
        if recu > taille or deja:        # fichier du serveur différent de l'index (ou reprise sur une ancienne version)
            part.unlink(missing_ok=True)  # le prochain essai repart de zéro
        if recu > taille:
            raise OSError(f"{dest.name} : le serveur sert {recu} octets alors que son index.json en annonce {taille}. "
                          "Le fichier publié ne correspond pas à l'index : recopier donnees/demos/ sur le serveur "
                          "en écrasant les fichiers existants.")
        raise OSError(f"téléchargement incomplet : {dest.name} ({recu} octets sur {taille}), réessayer")
    if sha256 and sha256_fichier(part) != sha256:
        part.unlink(missing_ok=True)
        raise OSError(f"empreinte sha256 différente : {dest.name} (fichier corrompu, réessayer)")
    os.replace(part, dest)
    return dest


def racine_defaut() -> Path:
    """Dossier de travail : C:\\SentinelVision (racine du disque système) ; variable SENTINEL_RACINE pour un autre
    dossier ; repli dans %LOCALAPPDATA% si la racine n'est pas inscriptible."""
    if os.environ.get("SENTINEL_RACINE"):
        return Path(os.environ["SENTINEL_RACINE"])
    if os.name == "nt":
        p = Path((os.environ.get("SystemDrive") or "C:") + "\\") / "SentinelVision"
    else:
        p = Path.home() / "SentinelVision"
    try:
        p.mkdir(parents=True, exist_ok=True)
        test = p / ".ecriture"
        test.write_text("ok", encoding="utf-8")
        test.unlink()
        return p
    except OSError:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        return Path(base) / "SentinelVision"
