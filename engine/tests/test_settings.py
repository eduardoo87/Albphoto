import pytest
from fastapi.testclient import TestClient

from albengine import projects, server, settings


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("ALB_PROJECTS", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    return TestClient(server.app)


def test_default_is_a_plain_home_folder_not_documents(client, tmp_path):
    v = client.get("/api/settings").json()
    assert v["source"] == "default" and v["projects_dir"] == str(tmp_path / "home" / "Albphoto Projects")
    assert "Documents" not in v["projects_dir"] and v["synced"] is None


def test_existing_projects_in_the_old_documents_folder_are_kept(client, tmp_path, monkeypatch):
    legacy = tmp_path / "OneDrive" / "Documents" / "Albphoto Projects"
    legacy.mkdir(parents=True)
    (legacy / "Wedding.albphoto").write_text("{}")
    monkeypatch.setenv("ALB_LEGACY_PROJECTS", str(legacy))
    v = client.get("/api/settings").json()
    assert v["source"] == "legacy" and v["synced"] == "OneDrive" and v["count"] == 1      # nothing vanishes, but the user is told
    # an empty legacy folder is ignored
    (legacy / "Wedding.albphoto").unlink()
    assert client.get("/api/settings").json()["source"] == "default"


def test_change_folder_and_move_projects(client, tmp_path, monkeypatch):
    legacy = tmp_path / "OneDrive" / "Documents" / "Albphoto Projects"
    legacy.mkdir(parents=True)
    for n in ("A", "B"):
        (legacy / f"{n}.albphoto").write_text("{}")
    monkeypatch.setenv("ALB_LEGACY_PROJECTS", str(legacy))
    target = tmp_path / "local" / "Albums"
    (tmp_path / "local").mkdir()
    (tmp_path / "local" / "Albums").mkdir()
    (target / "B.albphoto").write_text("{\"keep\": true}")                  # a clash: must never be overwritten
    r = client.post("/api/settings/projects-dir", json={"path": str(target), "move": True}).json()
    assert r["projects_dir"] == str(target) and r["source"] == "custom" and r["synced"] is None
    assert r["moved"] == 1 and r["skipped"] == ["B.albphoto"]
    assert (target / "A.albphoto").exists() and (legacy / "B.albphoto").exists() and (target / "B.albphoto").read_text() == "{\"keep\": true}"
    # the library (and new projects) now use the new folder
    assert client.get("/api/projects").json()["dir"] == str(target)
    p = client.post("/api/projects/new", json={"name": "Fresh"}).json()["path"]
    assert p.startswith(str(target))
    # persisted in settings.json
    assert settings.load()["projects_dir"] == str(target)


def test_change_without_moving_and_back_to_default(client, tmp_path):
    a = tmp_path / "a"
    r = client.post("/api/settings/projects-dir", json={"path": str(a), "move": False}).json()
    assert r["projects_dir"] == str(a) and a.is_dir()
    r = client.post("/api/settings/projects-dir", json={"path": None, "move": False}).json()
    assert r["projects_dir"] == str(tmp_path / "home" / "Albphoto Projects")


def test_unwritable_folder_is_rejected_and_nothing_changes(client, tmp_path):
    blocker = tmp_path / "file.txt"
    blocker.write_text("x")
    before = client.get("/api/settings").json()["projects_dir"]
    r = client.post("/api/settings/projects-dir", json={"path": str(blocker / "sub")})
    assert r.status_code == 400 and "Cannot save projects" in r.json()["detail"]
    assert client.get("/api/settings").json()["projects_dir"] == before


def test_missing_custom_folder_falls_back_instead_of_crashing(client, tmp_path, monkeypatch):
    settings.save({"projects_dir": str(tmp_path / "file-in-the-way" / "x")})
    (tmp_path / "file-in-the-way").write_text("not a dir")
    assert client.get("/api/projects").status_code == 200
    assert client.get("/api/settings").json()["source"] == "default"


def test_sync_detection():
    for p, name in (("C:\\Users\\a\\OneDrive\\Pictures\\x", "OneDrive"), ("/Users/a/Library/Mobile Documents/com~apple~CloudDocs/x", "iCloud Drive"),
                    ("/home/a/Dropbox/albums", "Dropbox"), ("D:\\Google Drive\\x", "Google Drive")):
        assert settings.synced_service(p) == name
    assert settings.synced_service("C:\\Users\\a\\Albphoto Projects") is None


def test_project_list_rebuilds_a_cover_thumbnail_lost_from_the_cache(client, tmp_path, monkeypatch):
    import json
    from PIL import Image
    cache = tmp_path / "cache"
    monkeypatch.setattr(server, "CACHE_DIR", cache)
    img = tmp_path / "a.jpg"
    Image.new("RGB", (400, 300), (120, 90, 60)).save(img)
    from albengine import analysis
    info = analysis.analyze_photo(img, cache, detect_faces=False)
    pid = info["id"]
    d = tmp_path / "proj"; d.mkdir()
    monkeypatch.setenv("ALB_PROJECTS", str(d))
    (d / "x.albphoto").write_text(json.dumps({"name": "X", "photos": [{"id": pid, "path": str(img)}], "pages": []}))
    (cache / "thumbs" / f"{pid}.jpg").unlink()                      # e.g. cache cleared / new install
    r = client.get("/api/projects").json()["projects"][0]
    assert r["cover"] == pid and "cover_path" not in r
    assert (cache / "thumbs" / f"{pid}.jpg").exists()
    assert client.get(f"/thumb/{pid}.jpg").status_code == 200
