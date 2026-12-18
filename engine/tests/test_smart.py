import hashlib
import http.server
import os
import shutil
import threading
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from albengine import selector, server, smart
from test_features import _wait
from test_selector import _info


@pytest.fixture
def fake_host(tmp_path, monkeypatch):
    """A tiny local web server standing in for Hugging Face: serves a 3 MB 'vision' and a 1 MB 'text' model with Range support."""
    blobs = {"/v.onnx": os.urandom(3_000_000), "/t.onnx": os.urandom(1_000_000)}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            data = blobs[self.path]
            start = 0
            rng = self.headers.get("Range")
            if rng:
                start = int(rng.split("=")[1].split("-")[0])
            self.send_response(206 if start else 200)
            self.send_header("Content-Length", str(len(data) - start))
            self.end_headers()
            self.wfile.write(data[start:])

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    for name, path in (("MODEL", "/v.onnx"), ("TEXT_MODEL", "/t.onnx")):
        monkeypatch.setattr(smart, name, {**getattr(smart, name), "bytes": len(blobs[path]), "sha256": hashlib.sha256(blobs[path]).hexdigest(),
                                         "url": f"http://127.0.0.1:{srv.server_port}{path}"})
    yield blobs
    srv.shutdown()


def test_download_verifies_and_installs(fake_host):
    assert not smart.installed() and not smart.text_installed()
    seen = []
    smart.download(progress=lambda h, t: seen.append((h, t)))
    assert smart.installed() and smart.text_installed()
    assert smart.model_path().read_bytes() == fake_host["/v.onnx"] and smart.text_path().read_bytes() == fake_host["/t.onnx"]
    assert seen[-1] == (4_000_000, 4_000_000)                              # one progress bar for both pieces


def test_download_can_skip_or_add_the_text_half(fake_host):
    smart.download(text=False)
    assert smart.installed() and not smart.text_installed()
    assert [k for k, _ in smart.missing_parts()] == ["text"]
    smart.download()
    assert smart.text_installed()
    smart.remove(text_only=True)
    assert smart.installed() and not smart.text_installed()


def test_download_resumes_a_partial_file(fake_host):
    smart.model_path().with_suffix(".part").write_bytes(fake_host["/v.onnx"][:1_000_000])
    smart.download()
    assert smart.model_path().read_bytes() == fake_host["/v.onnx"]


def test_download_rejects_a_damaged_file(fake_host, monkeypatch):
    monkeypatch.setattr(smart, "MODEL", {**smart.MODEL, "sha256": "0" * 64})
    with pytest.raises(ValueError):
        smart.download()
    assert not smart.model_path().exists() and not smart.model_path().with_suffix(".part").exists()


def test_download_can_be_cancelled(fake_host):
    with pytest.raises(InterruptedError):
        smart.download(cancel=lambda: True)
    assert not smart.installed()


def test_download_api_job(fake_host):
    c = TestClient(server.app)
    st = c.get("/api/smart/status").json()
    assert st["installed"] is False and st["text_installed"] is False
    r = c.post("/api/smart/download", json={"text": False}).json()
    j = _wait(c, r["job"])
    assert j["status"] == "done" and j["done"] == j["total"]
    assert c.get("/api/smart/status").json()["installed"] is True
    r = c.post("/api/smart/download", json={}).json()                         # only the text half is left
    assert _wait(c, r["job"])["status"] == "done" and c.get("/api/smart/status").json()["text_installed"] is True
    assert c.post("/api/smart/download", json={}).status_code == 409
    assert c.post("/api/smart/remove", json={"text_only": True}).json()["text_installed"] is False
    assert c.post("/api/smart/remove", json={}).json()["installed"] is False


def test_concepts_file_is_consistent():
    c = smart.concepts()
    assert c["_M"].shape[1] == 512 and len(c["_ids"]) >= 15
    assert np.allclose(np.linalg.norm(c["_M"], axis=1), 1, atol=1e-3)
    assert {"kiss", "rings", "cake", "first_dance", "plain"} <= set(c["_ids"])


def _sm(top=None, p=0.0, junk=0.1, aes=0.5):
    return {"top": top, "top_p": p, "moments": {}, "junk": junk, "aesthetic": aes}


def test_pick_couple_from_role_scores():
    def sc(bride, groom, guest):
        return [{"bride": bride, "groom": groom, "guest": guest, "child": 15}] * 3
    people = [{"id": "p1", "photos": 50, "scores": sc(24, 20, 21)},        # in a white dress
              {"id": "p2", "photos": 45, "scores": sc(19, 24, 22)},        # in a tux
              {"id": "p3", "photos": 20, "scores": sc(19, 21, 22)}]        # a guest
    assert smart.pick_couple(people) == {"bride": "p1", "groom": "p2"}
    assert smart.pick_couple([{"id": "p1", "photos": 9, "scores": sc(19, 20, 22)}]) == {"bride": None, "groom": None}
    assert smart.pick_couple([]) == {"bride": None, "groom": None}


def test_default_featured_prefers_recognised_couple():
    people = [{"id": "p1", "photos": 90, "role": None}, {"id": "p2", "photos": 60, "role": "groom"}, {"id": "p3", "photos": 40, "role": "bride"}]
    assert selector.default_featured("wedding", people) == ["p3", "p2"]
    assert selector.default_featured("wedding", [{"id": "p1", "photos": 9, "role": None}, {"id": "p2", "photos": 8, "role": None}]) == ["p1", "p2"]


def test_key_moments_are_preferred_and_junk_dropped():
    t0 = datetime(2025, 6, 14, 12)
    items = []
    for i in range(60):
        it = _info(i, t0 + timedelta(minutes=5 * i), faces=[(0.4, 0.2, 0.15, 0.2)], people=["p4"], quality=0.6, seed=1000 + i)
        it["smart"] = _sm()
        items.append(it)
    for i in (7, 23, 41):
        items[i]["smart"] = _sm("kiss", 0.8)
    items[10]["smart"] = _sm(junk=0.95)
    items[11]["smart"] = _sm(junk=0.95)
    on = selector.choose(items, "wedding", {"moments": True}, 10, [])["selected"]
    ids = {s["id"] for s in on}
    assert {"s7", "s23", "s41"} <= ids and "kiss" in next(s["tags"] for s in on if s["id"] == "s7")
    assert not ids & {"s10", "s11"}


def test_variety_limits_repeats_of_the_same_moment():
    t0 = datetime(2025, 6, 14, 12)
    items = []
    for i in range(40):
        it = _info(i, t0 + timedelta(minutes=3 * i), faces=[(0.4, 0.2, 0.15, 0.2)], quality=0.6, seed=2000 + i)
        it["smart"] = _sm("cake", 0.7) if i < 20 else _sm()
        items.append(it)
    res = selector.choose(items, "event", {"moments": False}, 10, [])["selected"]
    assert sum("cake" in s["tags"] for s in res) <= 6


@pytest.mark.skipif(not os.environ.get("ALB_TEST_CLIP"), reason="set ALB_TEST_CLIP to the vision_model_quantized.onnx to run against the real model")
def test_real_model_runs():
    from PIL import Image
    shutil.copy(os.environ["ALB_TEST_CLIP"], smart.model_path())
    assert smart.installed()
    e = smart.embed(Image.new("RGB", (640, 480), (0, 0, 0)))
    assert e.shape == (512,) and abs(float(np.linalg.norm(e)) - 1) < 1e-3
    d = smart.describe(e)
    assert d["junk"] > 0.5                                                       # a black frame is junk
