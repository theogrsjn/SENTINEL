"""Tests unitaires sans modèle ni caméra : python -m pytest sentinel_demo/tests"""
import json
import threading
import time

import numpy as np
import pytest

from sentinel_demo.analytics.colors import dominant_color
from sentinel_demo.analytics.zones import SourceZones, Line, Zone, ZoneStore, segment_crossing, point_in_poly, to_px
from sentinel_demo.capture.latest_slot import LatestFrameSlot
from sentinel_demo.storage.db import Database
from sentinel_demo.pack import Pack, PackError


def _img(v=0):
    return np.full((4, 4, 3), v, np.uint8)


# ------------------------------------------------------------ dernière image
def test_slot_drops_unconsumed_frames():
    s = LatestFrameSlot()
    for i in range(5):
        s.put(_img(i), time.monotonic(), time.time())
    p = s.get_newer(0, timeout=0.1)
    assert p.seq == 5 and int(p.frame[0, 0, 0]) == 4
    assert s.dropped == 4 and s.produced == 5


def test_slot_no_drop_when_consumer_keeps_up():
    s = LatestFrameSlot()
    last = 0
    for i in range(10):
        s.put(_img(i), time.monotonic(), time.time())
        last = s.get_newer(last, timeout=0.1).seq
    assert s.dropped == 0 and s.consumed == 10


def test_slot_timeout_returns_none():
    s = LatestFrameSlot()
    assert s.get_newer(0, timeout=0.05) is None


def test_slot_threaded_consumer_always_newest():
    s = LatestFrameSlot()
    vus = []

    def consommateur():
        last = 0
        while last < 200:
            p = s.get_newer(last, 0.5)
            if p is None:
                break
            vus.append(p.seq)
            last = p.seq
            time.sleep(0.002)      # analyse plus lente que la capture
    t = threading.Thread(target=consommateur)
    t.start()
    for i in range(200):
        s.put(_img(), time.monotonic(), time.time())
    t.join(5)
    assert vus == sorted(vus) and vus[-1] == 200
    assert s.dropped == 200 - len(vus)


# ------------------------------------------------------------ couleurs
@pytest.mark.parametrize("bgr,nom", [((30, 30, 220), "rouge"), ((240, 240, 240), "blanc"), ((15, 15, 15), "noir"),
                                     ((200, 110, 30), "bleu")])
def test_dominant_color(bgr, nom):
    crop = np.zeros((80, 120, 3), np.uint8)
    crop[:] = bgr
    assert dominant_color(crop)[0] == nom


def test_dominant_color_tiny_crop():
    assert dominant_color(np.zeros((3, 3, 3), np.uint8))[0] == "inconnue"


# ------------------------------------------------------------ zones
def test_segment_crossing_both_directions():
    a, b = (0, 5), (10, 5)
    assert segment_crossing((5, 0), (5, 10), a, b) != 0
    assert segment_crossing((5, 0), (5, 10), a, b) == -segment_crossing((5, 10), (5, 0), a, b)
    assert segment_crossing((5, 0), (5, 4), a, b) == 0
    assert segment_crossing((20, 0), (20, 10), a, b) == 0


def test_point_in_poly():
    poly = to_px([(0, 0), (1, 0), (1, 1), (0, 1)], 100, 100)
    assert point_in_poly((50, 50), poly) and not point_in_poly((150, 50), poly)


def test_zones_roundtrip(tmp_path):
    z = SourceZones([Line("L1", (0.1, 0.5), (0.9, 0.5))], [Zone("Z", [(0, 0), (1, 0), (1, 1)], "stationnement", 45)], 0.02)
    st = ZoneStore(tmp_path / "zones.json")
    st.set("http://x", z)
    z2 = ZoneStore(tmp_path / "zones.json").get("http://x")
    assert z2.lines[0].name == "L1" and z2.zones[0].kind == "stationnement" and z2.zones[0].seuil == 45
    assert z2.m_per_px == pytest.approx(0.02)


# ------------------------------------------------------------ base
def test_db_passages_and_filters(tmp_path):
    db = Database(tmp_path / "t.db")
    s = db.new_session("v", "m", "cpu", {})
    now = time.time()
    for i, (gid, coul) in enumerate([(1, "rouge"), (1, "rouge"), (2, "bleu")]):
        db.insert_passage({"id": f"p{i}", "id_global": gid, "session_id": s, "source_id": 1, "source_nom": "cam",
                           "piste_id": f"V{i}", "entree": now + i, "couleur": coul, "etat": "termine"})
    assert len(db.query_passages()) == 3
    assert len(db.query_passages(couleur="bleu")) == 1
    assert {r["id_global"] for r in db.query_passages(plusieurs=True)} == {1}
    assert db.query_passages(texte="V2")[0]["id"] == "p2"
    assert db.query_passages()[0]["id"] == "p2"                 # plus récent d'abord
    assert db.max_gid() == 2
    vec = np.random.rand(8).astype(np.float32)
    db.upsert_vehicle(1, now, now, 2, "rouge", vec, 1.0, "", [])
    assert np.allclose(db.vehicle_vector(1), vec)
    eid = db.insert_event({"session_id": s, "horodatage": now, "type": "intrusion"})
    db.ack_events([eid])
    assert db.events(non_acquittes=True) == []


# ------------------------------------------------------------ paquet
def test_pack_missing_manifest(tmp_path):
    with pytest.raises(PackError):
        Pack(tmp_path)


def test_pack_minimal(tmp_path):
    (tmp_path / "modeles").mkdir()
    (tmp_path / "modeles" / "d.pt").write_bytes(b"x")
    (tmp_path / "trackers").mkdir()
    (tmp_path / "trackers" / "p.yaml").write_text("tracker_type: botsort\n")
    m = {"version_paquet": "test", "detecteur_par_defaut": "run1",
         "detecteurs": [{"run": "run1", "role": "principal", "architecture": "yolo26m", "imgsz": 1280,
                         "fichier": {"chemin": "modeles/d.pt", "sha256": ""}, "seuils_conf": {"personne": 0.3}}],
         "trackers": {"retenu": "botsort", "configs": {"retenu_personne": "trackers/p.yaml", "retenu_vehicule": "trackers/p.yaml"}}}
    (tmp_path / "manifest.json").write_text(json.dumps(m))
    p = Pack(tmp_path)
    assert p.detector().run == "run1" and p.version == "test"
    assert p.tracker_path("retenu", "vehicule").name == "p.yaml"
    assert p.verify() == []
    assert p.reid_path is None
