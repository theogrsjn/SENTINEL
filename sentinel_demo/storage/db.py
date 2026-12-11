"""Base SQLite (mode WAL) : sessions, sources, véhicules (identités globales), passages, événements, mesures."""
from __future__ import annotations

import json
import shutil
import sqlite3
import threading
import time
from pathlib import Path

import numpy as np

for _t in (np.float16, np.float32, np.float64):
    sqlite3.register_adapter(_t, float)
for _t in (np.int8, np.int16, np.int32, np.int64, np.uint8, np.uint16, np.uint32, np.uint64):
    sqlite3.register_adapter(_t, int)
sqlite3.register_adapter(np.bool_, bool)

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(id INTEGER PRIMARY KEY AUTOINCREMENT, debut REAL, fin REAL, pack_version TEXT,
    modele TEXT, appareil TEXT, parametres_json TEXT);
CREATE TABLE IF NOT EXISTS sources(id INTEGER PRIMARY KEY AUTOINCREMENT, session_id INTEGER, nom TEXT, url TEXT,
    type TEXT, largeur INTEGER, hauteur INTEGER, fps_source REAL, debut REAL);
CREATE TABLE IF NOT EXISTS vehicules(id_global INTEGER PRIMARY KEY, premiere_vue REAL, derniere_vue REAL,
    nb_passages INTEGER, couleur TEXT, vecteur BLOB, poids REAL, photo_ref TEXT, sources_json TEXT);
CREATE TABLE IF NOT EXISTS passages(id TEXT PRIMARY KEY, id_global INTEGER, session_id INTEGER, source_id INTEGER,
    source_nom TEXT, piste_id TEXT, entree REAL, sortie REAL, duree_s REAL, sens TEXT, vitesse_px_s REAL,
    vitesse_kmh REAL, couleur TEXT, conf_max REAL, nb_images INTEGER, photo_principale TEXT, vignette TEXT,
    photos_json TEXT, trajectoire_json TEXT, lignes_json TEXT, etat TEXT, deja_vu_json TEXT, similarite REAL,
    largeur_image INTEGER, hauteur_image INTEGER);
CREATE TABLE IF NOT EXISTS personnes_stats(source_id INTEGER, horodatage REAL, presentes INTEGER, entrees INTEGER);
CREATE TABLE IF NOT EXISTS evenements(id INTEGER PRIMARY KEY AUTOINCREMENT, session_id INTEGER, source_id INTEGER,
    source_nom TEXT, horodatage REAL, type TEXT, regle TEXT, objet_type TEXT, objet_id TEXT, details_json TEXT,
    capture TEXT, acquitte INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS mesures(source_id INTEGER, horodatage REAL, fps_source REAL, fps_analyse REAL,
    latence_p50 REAL, latence_p95 REAL, ejectees REAL, gpu_util REAL, gpu_mem REAL);
CREATE INDEX IF NOT EXISTS i_pass_entree ON passages(entree);
CREATE INDEX IF NOT EXISTS i_pass_gid ON passages(id_global);
CREATE INDEX IF NOT EXISTS i_evt_h ON evenements(horodatage);
CREATE INDEX IF NOT EXISTS i_mes_h ON mesures(horodatage);
"""


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._all: list[sqlite3.Connection] = []
        self._all_lock = threading.Lock()
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    @property
    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            # une connexion par thread ; check_same_thread=False seulement pour pouvoir toutes les fermer à la fin
            c = sqlite3.connect(str(self.path), timeout=15, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            self._local.conn = c
            with self._all_lock:
                self._all.append(c)
        return c

    def close_all(self) -> None:
        """Ferme toutes les connexions (avant suppression du fichier)."""
        with self._all_lock:
            conns, self._all = self._all, []
        for c in conns:
            try:
                c.close()
            except Exception:
                pass
        self._local = threading.local()

    def execute(self, sql: str, params=()) -> sqlite3.Cursor:
        cur = self.conn.execute(sql, params)
        self._commit()
        return cur

    # ----------------------------------------------------------------- écritures groupées (thread d'écriture)
    def defer_commits(self, on: bool) -> None:
        """Pendant une rafale d'écritures, une seule validation (commit) au lieu d'une par requête : bien moins
        d'accès disque quand beaucoup d'objets passent. Désactiver valide ce qui est en attente."""
        self._local.defer = on
        if not on:
            self.commit()

    def commit(self) -> None:
        if self.conn.in_transaction:
            self.conn.commit()

    def _commit(self) -> None:
        if not getattr(self._local, "defer", False):
            self.conn.commit()

    def rows(self, sql: str, params=()) -> list[dict]:
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    # ----------------------------------------------------------------- écriture
    def new_session(self, pack_version: str, modele: str, appareil: str, params: dict) -> int:
        return self.execute("INSERT INTO sessions(debut, pack_version, modele, appareil, parametres_json) VALUES(?,?,?,?,?)",
                            (time.time(), pack_version, modele, appareil, json.dumps(params, ensure_ascii=False))).lastrowid

    def end_session(self, sid: int) -> None:
        self.execute("UPDATE sessions SET fin=? WHERE id=?", (time.time(), sid))

    def new_source(self, session_id: int, nom: str, url: str, kind: str) -> int:
        return self.execute("INSERT INTO sources(session_id, nom, url, type, debut) VALUES(?,?,?,?,?)",
                            (session_id, nom, url, kind, time.time())).lastrowid

    def update_source(self, sid: int, **kw) -> None:
        if kw:
            self.execute(f"UPDATE sources SET {', '.join(f'{k}=?' for k in kw)} WHERE id=?", (*kw.values(), sid))

    def insert_passage(self, row: dict) -> None:
        cols = ", ".join(row)
        self.execute(f"INSERT OR REPLACE INTO passages({cols}) VALUES({', '.join('?' * len(row))})", tuple(row.values()))

    def update_passage(self, pid: str, **kw) -> None:
        if kw:
            self.execute(f"UPDATE passages SET {', '.join(f'{k}=?' for k in kw)} WHERE id=?", (*kw.values(), pid))

    def upsert_vehicle(self, gid: int, premiere: float, derniere: float, nb: int, couleur: str,
                       vecteur: np.ndarray | None, poids: float, photo: str, sources: list) -> None:
        blob = vecteur.astype(np.float32).tobytes() if vecteur is not None else None
        self.execute("""INSERT INTO vehicules(id_global, premiere_vue, derniere_vue, nb_passages, couleur, vecteur, poids,
                        photo_ref, sources_json) VALUES(?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(id_global) DO UPDATE SET derniere_vue=excluded.derniere_vue,
                        nb_passages=excluded.nb_passages, vecteur=excluded.vecteur, poids=excluded.poids,
                        sources_json=excluded.sources_json, couleur=COALESCE(vehicules.couleur, excluded.couleur),
                        photo_ref=COALESCE(vehicules.photo_ref, excluded.photo_ref)""",
                     (gid, premiere, derniere, nb, couleur, blob, poids, photo, json.dumps(sources, ensure_ascii=False, default=lambda o: o.item())))

    def insert_event(self, row: dict) -> int:
        cols = ", ".join(row)
        return self.execute(f"INSERT INTO evenements({cols}) VALUES({', '.join('?' * len(row))})", tuple(row.values())).lastrowid

    def ack_events(self, ids: list[int]) -> None:
        self.conn.executemany("UPDATE evenements SET acquitte=1 WHERE id=?", [(i,) for i in ids])
        self._commit()

    def insert_metrics(self, rows: list[tuple]) -> None:
        self.conn.executemany("INSERT INTO mesures VALUES(?,?,?,?,?,?,?,?,?)", rows)
        self._commit()

    def insert_person_stats(self, rows: list[tuple]) -> None:
        self.conn.executemany("INSERT INTO personnes_stats VALUES(?,?,?,?)", rows)
        self._commit()

    # ------------------------------------------------------------------ lecture
    def query_passages(self, texte: str = "", couleur: str = "", source: str = "", debut: float | None = None,
                       fin: float | None = None, plusieurs: bool = False, presents: bool = False,
                       limite: int = 1000) -> list[dict]:
        where, p = ["1=1"], []
        if texte:
            where.append("(CAST(id_global AS TEXT) LIKE ? OR piste_id LIKE ? OR couleur LIKE ? OR source_nom LIKE ? OR sens LIKE ?)")
            p += [f"%{texte}%"] * 5
        if couleur:
            where.append("couleur = ?"); p.append(couleur)
        if source:
            where.append("source_nom = ?"); p.append(source)
        if debut:
            where.append("entree >= ?"); p.append(debut)
        if fin:
            where.append("entree <= ?"); p.append(fin)
        if plusieurs:
            where.append("id_global IN (SELECT id_global FROM passages GROUP BY id_global HAVING COUNT(*) > 1)")
        if presents:
            where.append("etat = 'present'")
        sql = f"""SELECT p.*, (SELECT COUNT(*) FROM passages q WHERE q.id_global = p.id_global AND p.id_global IS NOT NULL)
                  AS nb_passages FROM passages p WHERE {' AND '.join(where)} ORDER BY entree DESC LIMIT ?"""
        return self.rows(sql, (*p, limite))

    def passage(self, pid: str) -> dict | None:
        r = self.rows("SELECT * FROM passages WHERE id=?", (pid,))
        return r[0] if r else None

    def passages_of(self, gid: int) -> list[dict]:
        return self.rows("SELECT * FROM passages WHERE id_global=? ORDER BY entree", (gid,))

    def distinct(self, col: str, table: str = "passages") -> list[str]:
        return [r[col] for r in self.rows(f"SELECT DISTINCT {col} FROM {table} WHERE {col} IS NOT NULL ORDER BY {col}")]

    def events(self, limite: int = 500, kind: str = "", non_acquittes: bool = False) -> list[dict]:
        where, p = ["1=1"], []
        if kind:
            where.append("type=?"); p.append(kind)
        if non_acquittes:
            where.append("acquitte=0")
        return self.rows(f"SELECT * FROM evenements WHERE {' AND '.join(where)} ORDER BY horodatage DESC LIMIT ?", (*p, limite))

    def vehicle(self, gid: int) -> dict | None:
        r = self.rows("SELECT * FROM vehicules WHERE id_global=?", (gid,))
        return r[0] if r else None

    def vehicle_vector(self, gid: int) -> np.ndarray | None:
        v = self.vehicle(gid)
        return np.frombuffer(v["vecteur"], np.float32).copy() if v and v["vecteur"] else None

    def load_identities(self, since: float) -> list[dict]:
        return self.rows("SELECT * FROM vehicules WHERE derniere_vue >= ?", (since,))

    def max_gid(self) -> int:
        r = self.conn.execute("SELECT MAX(id_global) FROM vehicules").fetchone()[0]
        r2 = self.conn.execute("SELECT MAX(id_global) FROM passages").fetchone()[0]
        return int(max(r or 0, r2 or 0))

    def vehicles_per_minute(self, since: float) -> list[tuple[float, int]]:
        return [(r["m"] * 60.0, r["n"]) for r in self.rows(
            "SELECT CAST(entree / 60 AS INTEGER) AS m, COUNT(*) AS n FROM passages WHERE entree >= ? GROUP BY m ORDER BY m", (since,))]

    # ------------------------------------------------------------------- purge
    def purge(self, days: int, media_dir: Path) -> int:
        limite = time.time() - days * 86400
        n = self.conn.execute("SELECT COUNT(*) FROM passages WHERE entree < ?", (limite,)).fetchone()[0]
        for t, col in (("passages", "entree"), ("evenements", "horodatage"), ("mesures", "horodatage"),
                       ("personnes_stats", "horodatage"), ("vehicules", "derniere_vue")):
            self.conn.execute(f"DELETE FROM {t} WHERE {col} < ?", (limite,))
        self.conn.commit()
        jour_limite = time.strftime("%Y-%m-%d", time.localtime(limite))
        if media_dir.is_dir():
            for d in media_dir.iterdir():
                if d.is_dir() and d.name < jour_limite:
                    shutil.rmtree(d, ignore_errors=True)
        return int(n)

    def purge_all(self, media_dir: Path) -> None:
        for t in ("passages", "evenements", "mesures", "personnes_stats", "vehicules"):
            self.conn.execute(f"DELETE FROM {t}")
        self.conn.commit()
        self.conn.execute("VACUUM")
        if media_dir.is_dir():
            shutil.rmtree(media_dir, ignore_errors=True)
        media_dir.mkdir(parents=True, exist_ok=True)
