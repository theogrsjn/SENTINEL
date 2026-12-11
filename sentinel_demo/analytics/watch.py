"""Mise en relief : liste des personnes et véhicules suivis.

Un objet suivi est toujours dessiné avec un cadre épais de sa couleur et son nom, quels que soient les réglages
d'affichage (boîtes masquées, textes masqués…), en direct comme en relecture, et dans les vidéos enregistrées.

Identification :
- `uids` : identifiants des pistes (un par passage devant une caméra ; pour un véhicule, c'est aussi l'identifiant
  du passage dans la base) ;
- `gid` : identité globale donnée par la ré-identification. Elle suit l'objet d'une caméra à l'autre et d'un
  passage au suivant : un objet suivi est donc remis en relief dès qu'il réapparaît. Véhicules et personnes ont
  chacun leur numérotation (V#3 et P#3 sont deux objets différents) : les identités sont indexées par (classe, gid).
  Sans modèle Re-ID des personnes dans le paquet, une personne suivie l'est le temps de sa piste.
- `vecteur` : apparence propre de l'objet suivi, enregistrée avec la liste. Elle n'est apprise que sur ses pistes
  **sûres** (`ancres` : celles choisies par l'utilisateur et leurs suites au tour suivant d'une vidéo en boucle),
  jamais sur une piste rattachée par ressemblance : sinon une erreur déplace l'apparence vers un autre objet, qui en
  attire d'autres (emballement). Chaque nouvelle piste lui est comparée : un objet qui lui ressemble assez (seuil d'association de sa classe)
  est remis en relief, même des heures plus tard, après un redémarrage du logiciel ou quand le catalogue des
  identités ne le contient plus (les numéros de personnes repartent de 1 à chaque lancement).

La liste est enregistrée dans `mise_en_relief.json` (dossier des données).
"""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

LOG = logging.getLogger("sentinel.watch")

# couleurs de mise en relief (BGR), choisies pour ressortir sur la vidéo et se distinguer des boîtes normales
PALETTE = [(255, 0, 255), (0, 255, 255), (255, 255, 0), (0, 140, 255), (80, 80, 255), (120, 255, 120),
           (255, 120, 40), (200, 120, 255)]
NOMS_COULEURS = ["Magenta", "Jaune", "Cyan", "Orange", "Rouge", "Vert", "Bleu", "Lilas"]


@dataclass
class WatchEntry:
    key: str
    cls: int                                   # 0 personne, 1 véhicule
    name: str
    color: tuple
    uids: set = field(default_factory=set)
    gid: int | None = None
    source: str = ""
    label: str = ""
    added: float = 0.0
    last_seen: float = 0.0
    last_source: str = ""
    vector: np.ndarray | None = None           # apparence (Re-ID, normalisée L2) apprise sur ses pistes sûres
    vector_weight: float = 0.0
    anchors: set = field(default_factory=set)  # pistes sûres (choisies par l'utilisateur, suites en boucle)

    def to_json(self) -> dict:
        return {"key": self.key, "cls": self.cls, "name": self.name, "color": list(self.color),
                "uids": sorted(self.uids)[-200:], "gid": self.gid, "source": self.source, "label": self.label,
                "added": self.added, "last_seen": self.last_seen, "last_source": self.last_source,
                "vecteur": [round(float(v), 5) for v in self.vector] if self.vector is not None else None,
                "poids_vecteur": self.vector_weight, "ancres": sorted(self.anchors)[-200:]}

    @classmethod
    def from_json(cls, d: dict) -> "WatchEntry":
        e = cls(d["key"], int(d.get("cls", 1)), d.get("name", ""), tuple(d.get("color", PALETTE[0])),
                set(d.get("uids", [])), d.get("gid"), d.get("source", ""), d.get("label", ""),
                float(d.get("added", 0)), float(d.get("last_seen", 0)), d.get("last_source", ""))
        e.anchors = set(d.get("ancres", []))
        # ancien format (apparence apprise aussi sur les pistes rattachées par ressemblance) : apparence oubliée,
        # elle sera réapprise sur des pistes sûres
        if d.get("vecteur") and "ancres" in d:
            v = np.asarray(d["vecteur"], np.float32)
            n = float(np.linalg.norm(v))
            if n > 0:
                e.vector, e.vector_weight = v / n, float(d.get("poids_vecteur", 1.0) or 1.0)
        return e


def ref_key(ref: dict) -> str:
    """Clé stable d'un objet : l'identité globale pour un véhicule reconnu, sinon la piste."""
    if ref.get("gid") is not None:
        return f"{'v' if ref.get('cls', 1) == 1 else 'p'}{ref['gid']}"
    return f"u{ref.get('uid', '')}"


class Watchlist:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.entries: dict[str, WatchEntry] = {}
        self.version = 0                         # +1 à chaque modification (rendus en cache à refaire)
        self._by_uid: dict[str, WatchEntry] = {}
        self._by_gid: dict[tuple[int, int], WatchEntry] = {}     # (classe, gid) -> objet suivi
        self.load()

    # ------------------------------------------------------------------ accès rapide (threads de rendu)
    def _reindex(self) -> None:
        self._by_uid = {u: e for e in self.entries.values() for u in e.uids}
        self._by_gid = {(e.cls, e.gid): e for e in self.entries.values() if e.gid is not None}
        self.version += 1

    def lookup(self, item: dict) -> WatchEntry | None:
        e = self._by_uid.get(item.get("uid"))
        if e is None and item.get("gid") is not None:
            e = self._by_gid.get((int(item.get("cls", 1)), item["gid"]))
        return e

    def style(self, item: dict):
        """(couleur BGR, texte) pour le dessin, ou None si l'objet n'est pas suivi."""
        e = self.lookup(item)
        return (e.color, f"* {e.name}") if e is not None else None

    def by_gid(self, gid: int | None, cls: int = 1) -> WatchEntry | None:
        return self._by_gid.get((cls, gid)) if gid is not None else None

    def by_uid(self, uid: str | None) -> WatchEntry | None:
        return self._by_uid.get(uid) if uid else None

    def __len__(self) -> int:
        return len(self.entries)

    # ------------------------------------------------------------------ modifications
    def find(self, ref: dict) -> WatchEntry | None:
        e = self.by_gid(ref.get("gid"), int(ref.get("cls", 1)))
        if e is None:
            for u in ref.get("uids") or [ref.get("uid")]:
                e = self.by_uid(u)
                if e is not None:
                    break
        return e

    def next_color(self) -> tuple:
        pris = [e.color for e in self.entries.values()]
        return next((c for c in PALETTE if c not in pris), PALETTE[len(pris) % len(PALETTE)])

    def add(self, ref: dict, name: str = "", color: tuple | None = None) -> WatchEntry:
        with self.lock:
            e = self.find(ref)
            if e is None:
                n = sum(1 for x in self.entries.values() if x.cls == ref.get("cls")) + 1
                defaut = f"{'Véhicule' if ref.get('cls') == 1 else 'Personne'} {n}"
                e = WatchEntry(ref_key(ref), int(ref.get("cls", 1)), name or defaut, tuple(color or self.next_color()),
                               set(u for u in (ref.get("uids") or [ref.get("uid")]) if u), ref.get("gid"),
                               ref.get("source", ""), ref.get("label", ""), time.time())
                e.anchors = set(e.uids)
                self.entries[e.key] = e
            else:
                if name:
                    e.name = name
                if color:
                    e.color = tuple(color)
                nouveaux = set(u for u in (ref.get("uids") or [ref.get("uid")]) if u)
                e.uids |= nouveaux
                e.anchors |= nouveaux
                if e.gid is None and ref.get("gid") is not None:
                    e.gid = ref["gid"]
            self._reindex()
        self.save()
        return e

    def update(self, key: str, name: str | None = None, color: tuple | None = None) -> None:
        with self.lock:
            e = self.entries.get(key)
            if e is None:
                return
            if name is not None:
                e.name = name.strip() or e.name
            if color is not None:
                e.color = tuple(color)
            self._reindex()
        self.save()

    def remove(self, key: str) -> None:
        with self.lock:
            self.entries.pop(key, None)
            self._reindex()
        self.save()

    def clear(self) -> None:
        with self.lock:
            self.entries.clear()
            self._reindex()
        self.save()

    def forget_gids(self, cls: int) -> None:
        """Les identités d'une classe sont renumérotées (catalogue effacé) : les objets suivis ne gardent que leurs
        pistes, pour ne pas être rattachés par erreur au nouvel objet qui recevra le même numéro."""
        with self.lock:
            for e in self.entries.values():
                if e.cls == cls:
                    e.gid = None
            self._reindex()
        self.save()

    def link(self, uid: str | None = None, gid: int | None = None, cls: int = 1) -> WatchEntry | None:
        """Rattache une nouvelle piste (uid) ou une identité (gid, de la classe cls) à l'objet suivi correspondant.
        Renvoie l'entrée si la piste est NOUVELLE pour cet objet (réapparition), sinon None."""
        with self.lock:
            e = self._by_uid.get(uid) if uid else None
            if e is None and gid is not None:
                e = self._by_gid.get((cls, gid))
            if e is None:
                return None
            nouveau = bool(uid) and uid not in e.uids
            if uid:
                e.uids.add(uid)
            # identité globale adoptée seulement depuis une piste sûre : une piste rattachée par erreur donnerait à
            # l'objet suivi le numéro d'un autre, et toutes les pistes de cet autre seraient mises en relief
            if gid is not None and e.gid is None and (not uid or uid in e.anchors):
                e.gid = gid
            self._reindex()
        if nouveau:
            self.save()
        return e if nouveau else None

    def link_uid(self, old_uid: str, new_uid: str) -> WatchEntry | None:
        """Nouvelle piste du même objet que `old_uid` (vidéo qui reboucle : même image, même place). Renvoie l'entrée
        si `old_uid` était suivi et que la piste est nouvelle pour lui, sinon None."""
        with self.lock:
            e = self._by_uid.get(old_uid)
            if e is None or new_uid in e.uids:
                return None
            e.uids.add(new_uid)
            if old_uid in e.anchors:              # même objet, certain (même image, même place) : piste sûre
                e.anchors.add(new_uid)
            self._reindex()
        self.save()
        return e

    def attach(self, e: WatchEntry, uid: str) -> bool:
        """Rattache une piste à un objet suivi (ressemblance). True si elle était nouvelle pour lui."""
        with self.lock:
            if not uid or uid in e.uids or self.entries.get(e.key) is not e:
                return False
            e.uids.add(uid)
            self._reindex()
        self.save()
        return True

    def learn(self, e: WatchEntry, vec: np.ndarray | None, weight: float = 1.0, uid: str | None = None,
              save: bool = True) -> None:
        """Complète l'apparence de l'objet suivi avec un passage de plus (moyenne pondérée, poids plafonné pour
        que les passages récents comptent : vêtements, éclairage). Seulement depuis une piste sûre (`uid` dans les
        ancres) ; uid None = apparence de départ donnée à la mise en relief."""
        if vec is None or (uid is not None and uid not in e.anchors):
            return
        v = np.asarray(vec, np.float32)
        n = float(np.linalg.norm(v))
        if n <= 0:
            return
        v, weight = v / n, max(float(weight), 1e-3)
        with self.lock:
            if e.vector is None:
                e.vector, e.vector_weight = v, weight
            else:
                w0 = min(e.vector_weight, 20.0 * weight)
                m = e.vector * w0 + v * weight
                e.vector = m / max(float(np.linalg.norm(m)), 1e-9)
                e.vector_weight = w0 + weight
        if save:
            self.save()

    def match_vector(self, vec: np.ndarray | None, cls: int, threshold: float,
                     exclude: set | None = None) -> tuple[WatchEntry | None, float]:
        """Objet suivi de cette classe dont l'apparence ressemble le plus à `vec` (cosinus ≥ seuil), sinon None.
        `exclude` : clés des objets suivis déjà présents ailleurs dans l'image (un objet n'est pas à deux endroits)."""
        if vec is None:
            return None, 0.0
        v = np.asarray(vec, np.float32)
        v = v / max(float(np.linalg.norm(v)), 1e-9)
        meilleur, sim_max = None, -1.0
        with self.lock:
            for e in self.entries.values():
                if e.cls != cls or e.vector is None or e.vector.shape != v.shape or (exclude and e.key in exclude):
                    continue
                s = float(e.vector @ v)
                if s > sim_max:
                    meilleur, sim_max = e, s
        return (meilleur, sim_max) if meilleur is not None and sim_max >= threshold else (None, sim_max)

    def seen(self, e: WatchEntry, wall: float, source: str) -> None:
        e.last_seen, e.last_source = max(e.last_seen, wall), source

    # ------------------------------------------------------------------ fichier
    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.entries = {d["key"]: WatchEntry.from_json(d) for d in data.get("objets", [])}
        except (OSError, ValueError, KeyError):
            self.entries = {}
        self._reindex()

    def save(self) -> None:
        try:
            with self.lock:
                data = {"objets": [e.to_json() for e in self.entries.values()]}
            self.path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            LOG.exception("Enregistrement de la liste de mise en relief")
