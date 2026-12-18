import time

import pytest
from fastapi.testclient import TestClient

from albengine import server


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    server.CACHE_DIR = tmp_path_factory.mktemp("cache")
    return TestClient(server.app)


def wait(client, job, timeout=60):
    t = time.time()
    while time.time() - t < timeout:
        j = client.get(f"/api/jobs/{job}").json()
        if j["status"] != "running":
            return j
        time.sleep(0.1)
    raise TimeoutError


def test_full_flow(client, lib, tmp_path):
    assert client.get("/api/health").json()["ok"]
    assert any(s["id"] == "A4" for s in client.get("/api/sizes").json())
    r = client.post("/api/import", json={"paths": [str(lib)]}).json()
    j = wait(client, r["job"])
    photos = j["result"]["photos"]
    assert j["status"] == "done" and len(photos) == r["total"] and not j["errors"]
    assert client.get(f"/thumb/{photos[0]['id']}.jpg").status_code == 200
    # re-import skips known photos
    again = client.post("/api/import", json={"paths": [str(lib)], "skip_ids": [p["id"] for p in photos]}).json()
    assert again["total"] == 0

    alb = client.post("/api/arrange", json={"photos": photos, "settings": {"mode": "spread", "size_id": "book-sq-8", "min_per_page": 3, "max_per_page": 8}}).json()
    assert alb["pages"] and alb["pages"][0]["kind"] == "spread" and alb["pages"][0]["folds"]
    pb_photos = alb["photos"]
    page = alb["pages"][0]
    ids = {c["photo_id"] for c in page["cells"]}
    pp = [p for p in pb_photos if p["id"] in ids]
    a = client.post("/api/page/analyze", json={"page": page, "photos": pp}).json()
    assert "summary" in a and a["output"]["w_px"] > 0 and a["lines"]

    fx = client.post("/api/page/autofix", json={"page": page, "photos": pp}).json()
    assert fx["fix"]["after"] <= fx["fix"]["before"]

    rs = client.post("/api/page/resize", json={"page": page, "photos": pp, "size_id": "A4"}).json()
    assert abs(rs["page"]["width_mm"] - 2 * 210) < 1 or abs(rs["page"]["width_mm"] - 2 * 297) < 1

    pv = client.post("/api/preview", json={"page": page, "photos": pp, "long_px": 600})
    assert pv.status_code == 200 and pv.headers["content-type"] == "image/jpeg"

    plan = client.post("/api/export/plan", json={"pages": alb["pages"], "options": {"dpi": 300}}).json()
    assert len(plan) == len(alb["pages"])

    e = client.post("/api/export", json={"pages": alb["pages"][:2], "photos": pb_photos, "out_dir": str(tmp_path / "out"),
                                         "options": {"dpi": 120, "format": "jpeg"}}).json()
    done = wait(client, e["job"])
    assert done["status"] == "done" and len(done["result"]["files"]) == 2

    proj = {"name": "t", "photos": photos, "pages": alb["pages"], "settings": alb["settings"]}
    p = str(tmp_path / "t.albphoto")
    assert client.post("/api/project/save", json={"path": p, "project": proj}).json()["ok"]
    loaded = client.post("/api/project/load", json={"path": p}).json()
    assert loaded["project"]["name"] == "t" and loaded["missing"] == []


def test_project_library_and_colour_profiles(client, tmp_path, monkeypatch):
    monkeypatch.setenv("ALB_PROJECTS", str(tmp_path / "lib"))
    assert client.get("/api/projects").json()["projects"] == []
    a = client.post("/api/projects/new", json={"name": "Summer in Lisbon"}).json()
    b = client.post("/api/projects/new", json={"name": "Summer in Lisbon"}).json()
    assert a["path"] != b["path"] and a["project"]["name"] == "Summer in Lisbon"
    lst = client.get("/api/projects").json()["projects"]
    assert {p["name"] for p in lst} == {"Summer in Lisbon"} and len(lst) == 2 and all(p["in_library"] for p in lst)
    r = client.post("/api/projects/rename", json={"path": a["path"], "name": "Portugal 2024"}).json()
    assert r["name"] == "Portugal 2024"
    d = client.post("/api/projects/duplicate", json={"path": a["path"]}).json()
    assert d["name"] == "Portugal 2024 copy" and len(client.get("/api/projects").json()["projects"]) == 3
    client.post("/api/projects/delete", json={"path": d["path"]})
    assert len(client.get("/api/projects").json()["projects"]) == 2
    assert (tmp_path / "lib" / ".trash").exists()           # deletion is recoverable
    # a project saved outside the library shows up via the recents list
    outside = tmp_path / "elsewhere" / "x.albphoto"
    client.post("/api/project/save", json={"path": str(outside), "project": {"name": "Elsewhere", "photos": [], "pages": []}})
    assert "Elsewhere" in {p["name"] for p in client.get("/api/projects").json()["projects"]}
    prof = client.get("/api/color/profiles").json()
    assert "profiles" in prof and "default_cmyk" in prof


def test_numbered_export_through_api(client, lib, tmp_path):
    photos = wait(client, client.post("/api/import", json={"paths": [str(lib)]}).json()["job"])["result"]["photos"]
    alb = client.post("/api/arrange", json={"photos": photos, "settings": {"mode": "prints", "margin_mm": 0, "skip_blurry": False, "skip_duplicates": False}}).json()
    e = client.post("/api/export", json={"pages": alb["pages"][4:6], "numbers": [5, 6], "total": len(alb["pages"]), "photos": alb["photos"],
                                         "out_dir": str(tmp_path / "o"), "options": {"dpi": 40, "base_name": "Our Album"}}).json()
    done = wait(client, e["job"])
    assert done["status"] == "done"
    from pathlib import Path
    assert sorted(p.name for p in (tmp_path / "o").iterdir()) == ["Our_Album_05.jpg", "Our_Album_06.jpg"]


def test_token_enforced(monkeypatch, lib):
    monkeypatch.setattr(server, "TOKEN", "s3cret")
    c = TestClient(server.app)
    assert c.get("/api/sizes").status_code == 403
    assert c.get("/api/sizes", headers={"x-alb-token": "s3cret"}).status_code == 200
    assert c.get("/api/sizes?t=s3cret").status_code == 200
