"""Lecture et validation du paquet de modèles (sentinel_demo_pack, produit par le notebook Colab 07)."""
from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path


class PackError(Exception):
    """Paquet absent, incomplet ou illisible."""


@dataclass
class DetectorInfo:
    run: str
    role: str
    architecture: str
    imgsz: int
    path: Path
    sha256: str = ""
    size_mb: float = 0.0
    conf: dict = field(default_factory=dict)          # {"personne": 0.27, "vehicule": 0.54}
    metrics: dict = field(default_factory=dict)
    latency: dict = field(default_factory=dict)
    onnx: Path | None = None

    @property
    def label(self) -> str:
        role = ROLES_NOMS.get(self.role, self.role)
        return f"{self.architecture} {self.imgsz} px ({role})"


# rôles des détecteurs dans manifest.json : les profils du démarrage (paquets récents), puis les anciens rôles.
# Rapide / Équilibré / Précis sont obligatoires ; Maximal (yolo26x) est facultatif (paquets à 3 modèles encore lus).
ROLES_PROFILS = ("rapide", "equilibre", "precis", "maximal")
ROLES_OBLIGATOIRES = ("rapide", "equilibre", "precis")
ROLES_NOMS = {"rapide": "Rapide", "equilibre": "Équilibré", "precis": "Précis", "maximal": "Maximal",
              "principal": "principal", "leger": "léger"}


CACHE_SHA = ".empreintes.json"     # empreintes déjà calculées (taille + date) : évite de relire ~200 Mo à chaque lancement


def _sha_cached(path: Path, cache: dict) -> str:
    st = path.stat()
    cle = path.name
    c = cache.get(cle)
    if c and c[0] == st.st_size and c[1] == st.st_mtime_ns:
        return c[2]
    h = sha256_of(path)
    cache[cle] = [st.st_size, st.st_mtime_ns, h]
    return h


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


class Pack:
    def __init__(self, root: Path):
        self.root = Path(root)
        mf = self.root / "manifest.json"
        if not mf.is_file():
            raise PackError(f"manifest.json introuvable dans {self.root}")
        try:
            self.manifest: dict = json.loads(mf.read_text(encoding="utf-8"))
        except ValueError as e:
            raise PackError(f"manifest.json illisible : {e}") from e
        self.detectors: list[DetectorInfo] = []
        for d in self.manifest.get("detecteurs", []):
            fichier = d.get("fichier", {})
            onnx = d.get("fichier_onnx", {}).get("chemin")
            self.detectors.append(DetectorInfo(
                run=d.get("run", "?"), role=d.get("role", "?"), architecture=d.get("architecture", "yolo"),
                imgsz=int(d.get("imgsz", 960)), path=self.root / fichier.get("chemin", ""),
                sha256=fichier.get("sha256", ""), size_mb=float(fichier.get("taille_mo", 0) or 0),
                conf=d.get("seuils_conf", {}) or {}, metrics=d.get("metriques_test", {}) or {},
                latency=d.get("latence_ms", {}) or {}, onnx=self.root / onnx if onnx else None))
        if not self.detectors:
            raise PackError("Aucun détecteur décrit dans manifest.json")
        for d in self.detectors:
            if not d.path.is_file():
                raise PackError(f"Fichier du détecteur manquant : {d.path}")

    # ------------------------------------------------------------------ infos
    @property
    def version(self) -> str:
        return str(self.manifest.get("version_paquet", "?"))

    @property
    def classes(self) -> dict[int, str]:
        return {int(k): v for k, v in self.manifest.get("classes", {"0": "personne", "1": "vehicule"}).items()}

    def detector(self, run: str = "") -> DetectorInfo:
        """Le détecteur demandé ; à défaut (run inconnu, ex. réglage d'un ancien paquet), celui par défaut du paquet."""
        defaut = self.manifest.get("detecteur_par_defaut", "")
        for voulu in (run, defaut):
            for d in self.detectors:
                if voulu and d.run == voulu:
                    return d
        return self.detectors[0]

    def profile_detectors(self) -> dict[str, DetectorInfo]:
        """{"rapide": s, "equilibre": m, "precis": l[, "maximal": x]} si le paquet décrit au moins les trois rôles
        obligatoires, sinon {}."""
        par_role = {d.role: d for d in self.detectors if d.role in ROLES_PROFILS}
        if not all(r in par_role for r in ROLES_OBLIGATOIRES):
            return {}
        return {r: par_role[r] for r in ROLES_PROFILS if r in par_role}

    def detector_by_role(self, role: str) -> DetectorInfo | None:
        return next((d for d in self.detectors if d.role == role), None)

    @property
    def trackers(self) -> dict:
        return self.manifest.get("trackers", {})

    def tracker_names(self) -> list[str]:
        """Trackers au choix, le meilleur (« retenu » au notebook 04) en premier.

        Paquet récent : toutes les variantes évaluées au notebook 04 (section « variantes » du manifeste, une config
        par classe). Ancien paquet : la config retenue + les configs standards d'Ultralytics."""
        var = self.trackers.get("variantes")
        if var:
            return ["retenu"] + [k for k in var if k != "retenu"]
        noms = ["retenu"]
        for k in self.trackers.get("configs", {}):
            if not k.startswith("retenu_"):
                noms.append(k)
        return noms

    @property
    def default_tracker(self) -> str:
        return str(self.trackers.get("par_defaut", "retenu"))

    def tracker_info(self, name: str) -> dict:
        """Description d'une variante : nom lisible, scores, compensation de mouvement, Re-ID interne."""
        return dict(self.trackers.get("variantes", {}).get(name, {}))

    def tracker_label(self, name: str) -> str:
        """Texte des listes de choix : « TrackTrack sans GMC réglé — meilleur (HOTA 70,3) »."""
        info = self.tracker_info(name)
        if not info:
            return "Retenu par l'évaluation (notebook 04)" if name == "retenu" else name
        txt = info.get("nom", name)
        hota = info.get("hota_val")
        if name == "retenu":
            txt += " — meilleur"
        if hota is not None:
            txt += f" (HOTA val. {float(hota):.1f})".replace(".", ",")
        if info.get("reid_interne"):
            txt += " · Re-ID interne non utilisée ici"
        return txt

    def tracker_path(self, name: str, cls_name: str) -> Path:
        configs = self.trackers.get("configs", {})
        rel = configs.get(f"retenu_{cls_name}") if name == "retenu" else (configs.get(f"{name}_{cls_name}")
                                                                          or configs.get(name))
        if not rel:
            rel = configs.get(f"retenu_{cls_name}") or next(iter(configs.values()), None)
        if not rel:
            raise PackError("Aucune configuration de tracker dans le paquet")
        p = self.root / rel
        if not p.is_file():
            raise PackError(f"Configuration de tracker manquante : {p}")
        return p

    @property
    def conf_detection(self) -> float:
        return float(self.trackers.get("conf_detection", 0.1))

    @property
    def inference(self) -> dict:
        return self.manifest.get("parametres_inference", {})

    @property
    def reid(self) -> dict:
        return self.manifest.get("reid", {}) or {}

    @property
    def reid_path(self) -> Path | None:
        rel = self.reid.get("fichier", {}).get("chemin")
        p = self.root / rel if rel else None
        return p if p and p.is_file() else None

    @property
    def reid_threshold(self) -> float:
        return float(self.reid.get("seuil_association") or 0.5)

    @property
    def reid_association(self) -> dict:
        """Options d'association choisies par le notebook 06 (absentes des anciens paquets : toutes désactivées)."""
        return self.reid.get("association", {}) or {}

    # Re-ID des personnes (notebook 05b) : facultative, les anciens paquets n'en ont pas
    @property
    def reid_person(self) -> dict:
        return self.manifest.get("reid_personnes", {}) or {}

    @property
    def reid_person_path(self) -> Path | None:
        rel = self.reid_person.get("fichier", {}).get("chemin")
        p = self.root / rel if rel else None
        return p if p and p.is_file() else None

    @property
    def reid_person_threshold(self) -> float:
        return float(self.reid_person.get("seuil_association") or 0.6)

    @property
    def reid_person_association(self) -> dict:
        """Options d'association choisies par le notebook 05b (absentes des anciens paquets)."""
        return self.reid_person.get("association", {}) or {}

    @property
    def samples(self) -> list[dict]:
        out = []
        for e in self.manifest.get("exemples", []):
            p = self.root / e.get("chemin", "")
            if p.is_file():
                out.append({"path": p, "description": e.get("description", p.name), "fps": e.get("fps")})
        return out

    @property
    def demos(self) -> list[dict]:
        """Scènes de démonstration (menu Démo) : {id, titre, categorie, description, videos: [{path, chemin, camera,
        present}], a_telecharger}. Les vidéos peuvent être absentes du disque : un paquet publié sur le serveur de
        fichiers est allégé de ses vidéos, téléchargées à la demande (même chemin relatif sur le serveur)."""
        from .demos_extra import DEMOS_SUPPLEMENTAIRES
        out = []
        ids = {d.get("id") for d in self.manifest.get("demos", [])}
        extra = [d for d in DEMOS_SUPPLEMENTAIRES if d.get("id") not in ids]    # démos ajoutées hors du paquet
        for d in list(self.manifest.get("demos", [])) + extra:
            vids = []
            for v in d.get("videos", []):
                if not v.get("chemin"):
                    continue
                p = self.root / v["chemin"]
                vids.append({**v, "path": p, "present": p.is_file()})
            if vids:
                out.append({**d, "videos": vids, "a_telecharger": [v for v in vids if not v["present"]]})
        return out

    @property
    def reports(self) -> dict[str, Path]:
        return {k: self.root / v for k, v in self.manifest.get("rapports", {}).items() if (self.root / v).is_file()}

    # ------------------------------------------------------------- contrôles
    def verify(self) -> list[str]:
        """Contrôle des empreintes sha256. Renvoie la liste des problèmes (vide si tout va bien)."""
        problemes = []
        fichier_cache = self.root / CACHE_SHA
        try:
            cache = json.loads(fichier_cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache = {}
        avant = json.dumps(cache, sort_keys=True)
        a_verifier = [(d.path, d.sha256) for d in self.detectors]
        for reid_f in (self.reid.get("fichier", {}), self.reid_person.get("fichier", {})):
            if reid_f.get("chemin"):
                a_verifier.append((self.root / reid_f["chemin"], reid_f.get("sha256", "")))
        for p, attendu in a_verifier:
            if not p.is_file():
                problemes.append(f"Fichier manquant : {p.name}")
            elif attendu and _sha_cached(p, cache) != attendu:
                problemes.append(f"Empreinte sha256 différente (fichier modifié ou corrompu) : {p.name}")
        if json.dumps(cache, sort_keys=True) != avant:
            try:
                fichier_cache.write_text(json.dumps(cache), encoding="utf-8")
            except OSError:
                pass
        return problemes

    def version_warning(self) -> str | None:
        attendu = self.manifest.get("environnement_creation", {}).get("ultralytics")
        try:                                       # version lue dans les métadonnées : pas d'import (lent) d'Ultralytics
            from importlib.metadata import PackageNotFoundError, version
            installe = version("ultralytics")
        except PackageNotFoundError:
            return "Ultralytics n'est pas installé (pip install -r requirements.txt)."
        except Exception:                          # exe sans métadonnées : on se rabat sur l'import
            try:
                import ultralytics
                installe = ultralytics.__version__
            except ImportError:
                return "Ultralytics n'est pas installé (pip install -r requirements.txt)."
        if attendu and installe != attendu:
            return (f"Le paquet a été créé avec Ultralytics {attendu}, version installée : {installe}. "
                    f"En cas d'erreur : pip install ultralytics=={attendu}")
        return None


def open_pack(path: str | Path, dossier_paquets: Path) -> Pack:
    """Ouvre un dossier de paquet ou un zip (décompressé une fois dans dossier_paquets, C:\\SentinelVision\\paquets)."""
    path = Path(path)
    if not path.exists():
        raise PackError(f"Paquet introuvable : {path}")
    if path.is_file() and path.suffix.lower() == ".zip":
        dest = dossier_paquets / path.stem
        if not (dest / ".complet").exists():
            if dest.exists():
                shutil.rmtree(dest)
            dest.mkdir(parents=True)
            with zipfile.ZipFile(path) as z:
                z.extractall(dest)
            (dest / ".complet").touch()
        path = dest
    racine = _find_root(path)
    if racine is None:
        raise PackError(f"manifest.json introuvable dans {path}")
    return Pack(racine)


def _find_root(path: Path) -> Path | None:
    if (path / "manifest.json").is_file():
        return path
    for p in sorted(path.glob("*/manifest.json")) + sorted(path.glob("*/*/manifest.json")):
        return p.parent
    return None


def find_pack(*dossiers: Path) -> Path | None:
    """Cherche un paquet (dossier ou zip) dans quelques dossiers usuels ; le plus récent l'emporte."""
    candidats = []
    for d in dossiers:
        if not d or not Path(d).is_dir():
            continue
        d = Path(d)
        candidats += [p for p in d.glob("sentinel_demo_pack*") if p.is_dir() or p.suffix.lower() == ".zip"]
        candidats += [p.parent for p in d.glob("packs/*/manifest.json")]
        candidats += [p.parent for p in d.glob("packs/*/*/manifest.json")]
        candidats += [p.parent for p in d.glob("*/manifest.json") if p.parent.name.startswith("sentinel_demo_pack")]
    candidats = [c for c in candidats if c.exists()]
    return max(candidats, key=lambda p: p.stat().st_mtime) if candidats else None
