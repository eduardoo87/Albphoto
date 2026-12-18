import random
import time
from datetime import datetime, timedelta

import numpy as np
import pytest
from fastapi.testclient import TestClient

from albengine import faceid, selector, server

from test_features import _wait


def _info(i, when, *, faces=(), people=(), quality=0.6, smile=0.5, blurry=False, eyes=0, exposure="ok", seed=None):
    rnd = random.Random(i if seed is None else seed)
    return {"id": f"s{i}", "name": f"IMG_{i:04d}.jpg", "taken_at": when.isoformat(), "w": 4000, "h": 3000, "quality": quality,
            "faces": [dict(zip("xywh", f)) for f in faces], "people": list(people), "smile": smile if faces else None,
            "blurry": blurry, "eyes_closed": eyes, "exposure": exposure, "phash": f"{rnd.getrandbits(64):016x}",
            "gps": None}


def _wedding(n=200):
    """A fake wedding day: ceremony + party; the couple (p1, p2) in a third of the photos, groups, details, junk."""
    rnd = random.Random(1)
    t0 = datetime(2025, 6, 14, 11, 0)
    out = []
    for i in range(n):
        when = t0 + timedelta(minutes=i * 3 + rnd.randint(0, 2))
        r = rnd.random()
        q = rnd.uniform(0.4, 0.9)
        if r < 0.3:
            out.append(_info(i, when, faces=[(0.4, 0.2, 0.15, 0.2), (0.6, 0.2, 0.15, 0.2)], people=["p1", "p2"], quality=q))
        elif r < 0.45:
            out.append(_info(i, when, faces=[(0.1 + 0.15 * k, 0.3, 0.1, 0.14) for k in range(6)], people=["p3"], quality=q))
        elif r < 0.6:
            out.append(_info(i, when, quality=q))                           # detail
        elif r < 0.65:
            out.append(_info(i, when, faces=[(0.4, 0.2, 0.15, 0.2)], people=["p1"], quality=q, blurry=True))
        else:
            out.append(_info(i, when, faces=[(0.4, 0.2, 0.15, 0.2)], people=["p4"], quality=q))
    return out


def test_styles_listed_with_options():
    s = {x["id"]: x for x in selector.styles_public()}
    assert {"wedding", "event", "portraits", "scenery"} <= set(s)
    keys = [o["key"] for o in s["wedding"]["options"]]
    assert "groups" in keys and "details" in keys and "featured" in keys


@pytest.mark.parametrize("n", [10, 20, 30, 40])
def test_choose_count_and_timeline(n):
    items = _wedding()
    res = selector.choose(items, "wedding", {}, n, ["p1", "p2"])
    sel = res["selected"]
    assert len(sel) == n and len({s["id"] for s in sel}) == n
    byid = {p["id"]: p for p in items}
    assert not any(byid[s["id"]]["blurry"] for s in sel)
    times = sorted(datetime.fromisoformat(byid[s["id"]]["taken_at"]) for s in sel)
    span = datetime.fromisoformat(items[-1]["taken_at"]) - datetime.fromisoformat(items[0]["taken_at"])
    assert times[-1] - times[0] > span * 0.8                               # whole day is covered
    featured = sum("featured" in s["tags"] for s in sel)
    assert featured >= n * 0.4                                            # couple gets the lion's share


def test_group_and_detail_options():
    items = _wedding()
    byid = {p["id"]: p for p in items}
    no_groups = selector.choose(items, "wedding", {"groups": False}, 30, ["p1", "p2"])["selected"]
    assert not any(len(byid[s["id"]]["faces"]) >= 3 for s in no_groups)
    with_groups = selector.choose(items, "wedding", {"groups": True}, 30, ["p1", "p2"])["selected"]
    assert any("group" in s["tags"] for s in with_groups)
    assert sum("group" in s["tags"] for s in with_groups) <= 30 * 0.3
    no_details = selector.choose(items, "wedding", {"details": False}, 30, ["p1", "p2"])["selected"]
    assert not any(not byid[s["id"]]["faces"] for s in no_details)
    details = selector.choose(items, "wedding", {"details": True}, 30, ["p1", "p2"])["selected"]
    assert any("detail" in s["tags"] for s in details)


def test_portraits_only_chosen_people_and_few_candidates():
    items = _wedding(60)
    byid = {p["id"]: p for p in items}
    res = selector.choose(items, "portraits", {}, 40, ["p3"])
    assert all("p3" in byid[s["id"]]["people"] for s in res["selected"])
    assert len(res["selected"]) < 40 and res["notes"]                         # honest about running out


def test_duplicates_collapse_to_best_frame():
    t0 = datetime(2025, 1, 1, 10)
    burst = [_info(i, t0 + timedelta(seconds=2 * i), faces=[(0.4, 0.2, 0.15, 0.2)], quality=0.5 + i / 100, seed=7) for i in range(5)]
    others = [_info(100 + i, t0 + timedelta(minutes=10 * (i + 1)), faces=[(0.4, 0.2, 0.15, 0.2)], seed=500 + i) for i in range(6)]
    res = selector.choose(burst + others, "event", {}, 10, [])
    assert sum(s["id"].startswith("s") and int(s["id"][1:]) < 5 for s in res["selected"]) == 1


def test_cluster_groups_same_person():
    rng = np.random.default_rng(0)
    base = {k: rng.normal(size=128) for k in "ab"}
    faces = []
    for who, n in (("a", 6), ("b", 3)):
        for i in range(n):
            v = base[who] + rng.normal(scale=0.05, size=128)
            faces.append((f"{who}{i}", {"x": 0, "y": 0, "w": 0.2, "h": 0.2, "score": 0.9, "emb": (v / np.linalg.norm(v)).astype("float32")}))
    people = faceid.cluster(faces)
    assert [len(p["photos"]) for p in people] == [6, 3] and people[0]["id"] == "p1"


# ------------------------------------------------------------------------------------------------------- API
@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "CACHE_DIR", tmp_path / "cache")
    server.SCANS.clear()
    return TestClient(server.app)


def _scan(client, folder):
    r = client.post("/api/selector/scan", json={"folder": str(folder)})
    assert r.status_code == 200
    j = _wait(client, r.json()["job"])
    assert j["status"] == "done"
    return j["result"]


def test_scan_lists_files_by_time_with_day_ruler(client, lib):
    res = _scan(client, lib)
    times = [i["taken_at"] for i in res["items"]]
    assert times == sorted(times) and len(times) >= 17
    assert [d["day"] for d in res["days"]][:2] == ["Fri 14 Jun 2024", "Sat 15 Jun 2024"]
    assert sum(d["count"] for d in res["days"]) == len(times)
    assert all(i["name"] and i["bytes"] > 0 and i["w"] > 0 for i in res["items"])


def test_scan_rejects_non_folder(client, tmp_path):
    assert client.post("/api/selector/scan", json={"folder": str(tmp_path / "nope")}).status_code == 400


def test_previews_only_for_scanned_files(client, lib):
    res = _scan(client, lib)
    sid, pid = res["scan_id"], res["items"][0]["id"]
    for kind in ("t", "p"):
        r = client.get(f"/api/selector/{sid}/img/{pid}/{kind}.jpg")
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and len(r.content) > 500
    assert client.get(f"/api/selector/{sid}/img/{pid}/x.jpg").status_code == 404
    assert client.get(f"/api/selector/{sid}/img/deadbeef/t.jpg").status_code == 404
    assert client.get(f"/api/selector/nope/img/{pid}/t.jpg").status_code == 404
    assert client.get(f"/api/selector/{sid}/img/..%2f..%2fetc%2fpasswd/t.jpg").status_code == 404


def test_auto_flow_analyse_then_select(client, lib):
    res = _scan(client, lib)
    sid = res["scan_id"]
    assert client.post(f"/api/selector/{sid}/select", json={"style": "event", "count": 10}).status_code == 409
    r = client.post(f"/api/selector/{sid}/analyze", json={})
    j = _wait(client, r.json()["job"], timeout=120)
    assert j["status"] == "done" and j["result"]["analysed"] == len(res["items"])
    sel = client.post(f"/api/selector/{sid}/select", json={"style": "scenery", "count": 10}).json()
    assert len(sel["selected"]) == 10
    ids = {i["id"] for i in res["items"]}
    assert all(s["id"] in ids for s in sel["selected"])
    # second pass is served from the caches
    j2 = _wait(client, client.post(f"/api/selector/{sid}/analyze", json={}).json()["job"], timeout=60)
    assert j2["cached"] == len(res["items"])


def test_analyse_can_be_cancelled(client, lib):
    sid = _scan(client, lib)["scan_id"]
    job = client.post(f"/api/selector/{sid}/analyze", json={}).json()["job"]
    client.post(f"/api/jobs/{job}/cancel")
    j = _wait(client, job, timeout=60)
    assert j["status"] in ("cancelled", "done")
