import base64
import io
import shutil
import subprocess
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from albengine import arrange, infosheet, layout, profile, safety, server, sizes, suggest


def _fake(id_, w, h, faces_=()):
    return {"id": id_, "w": w, "h": h, "faces": [dict(zip("xywh", f)) for f in faces_], "path": "", "name": id_,
            "quality": .5, "megapixels": w * h / 1e6, "blurry": False, "eyes_closed": 0, "exposure": "ok"}


SHAPES = [(4000, 3000), (3000, 4000), (4000, 3000), (3000, 4000), (4000, 3000), (6000, 2000), (4000, 3000), (3000, 4000)]


def _photos(n, face=True):
    return [_fake(f"p{i}", *SHAPES[i % len(SHAPES)], [(0.4, 0.2, 0.2, 0.3)] if face and i % 2 == 0 else ()) for i in range(n)]


# ------------------------------------------------------------------ sizes

def test_photographer_favourite_large_formats_exist():
    ids = {s["id"]: s for s in sizes.SIZES}
    assert len(ids) == len(sizes.SIZES)                      # no duplicate ids
    for key, (w, h) in {"cm-30x60": (300, 600), "cm-60x90": (600, 900), "cm-50x75": (500, 750), "cm-70x100": (700, 1000),
                        "cm-40x50": (400, 500), "cm-30x90": (300, 900), "cm-100x150": (1000, 1500)}.items():
        assert (ids[key]["w_mm"], ids[key]["h_mm"]) == (w, h)
    assert ids["cm-60x90"]["group"].startswith("Large format")
    assert "in-24x36" in ids and "A1" in ids


def test_panorama_suggests_30x60():
    top = [s["size_id"] for s in sizes.suggest_sizes(9000, 4500, None, 150)[:3]]
    assert "cm-30x60" in top or "cm-60x120" in top or "cm-50x100" in top      # 2:1 photo -> 2:1 prints
    big = sizes.suggest_sizes(9000, 6000, None, 150)
    assert any(s["size_id"] == "cm-60x90" and s["dpi_ok"] for s in big)


# ------------------------------------------------------------------ layout suggestions

def _check_cells(page, cells, photos):
    x0, y0, x1, y1 = layout.content_rect(page)
    assert sorted(c["photo_id"] for c in cells) == sorted(p["id"] for p in photos)
    for c in cells:
        assert c["x"] >= x0 - 1e-6 and c["y"] >= y0 - 1e-6 and c["x"] + c["w"] <= x1 + 1e-6 and c["y"] + c["h"] <= y1 + 1e-6
        assert 0 <= c["crop"]["x"] and c["crop"]["x"] + c["crop"]["w"] <= 1 + 1e-6
        assert 0 <= c["crop"]["y"] and c["crop"]["y"] + c["crop"]["h"] <= 1 + 1e-6
    for i, a in enumerate(cells):
        for b in cells[i + 1:]:
            ox = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
            oy = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
            assert not (ox > 1e-6 and oy > 1e-6), "cells overlap"


@pytest.mark.parametrize("n", [1, 2, 3, 5, 8])
def test_suggestions_are_valid_and_varied(n):
    photos = _photos(n)
    page = arrange.make_page({**arrange.DEFAULT_SETTINGS}, 297, 210)
    r = suggest.suggest_layouts(page, photos, arrange.hero_weights(photos), limit=40)
    assert r["suggestions"] and r["total"] >= len(r["suggestions"])
    sigs = set()
    for s in r["suggestions"]:
        _check_cells(page, s["cells"], photos)
        sigs.add(tuple(sorted((c["photo_id"], round(c["x"]), round(c["y"]), round(c["w"]), round(c["h"])) for c in s["cells"])))
    assert len(sigs) == len(r["suggestions"])                 # every suggestion is genuinely different
    families = {s["family"] for s in r["suggestions"]}
    assert len(families) >= (4 if n >= 3 else 3)
    costs = [s["cost"] for s in r["suggestions"][:3]]
    assert all(c < 1e6 for c in costs)


def test_suggestions_paging_and_page_untouched():
    photos = _photos(5)
    page = arrange.make_page({**arrange.DEFAULT_SETTINGS}, 297, 210)
    layout.layout_page(page, photos)
    before = repr(page)
    a = suggest.suggest_layouts(page, photos, limit=6, offset=0)
    b = suggest.suggest_layouts(page, photos, limit=6, offset=6)
    assert repr(page) == before                                # suggestions never modify the page
    assert {s["id"] for s in a["suggestions"]}.isdisjoint({s["id"] for s in b["suggestions"]})


def test_spread_suggestions_keep_faces_off_the_fold():
    photos = [_fake(f"p{i}", 4000, 3000, [(0.4, 0.2, 0.2, 0.3)]) for i in range(4)]
    page = arrange.make_page({**arrange.DEFAULT_SETTINGS, "mode": "spread"}, 210, 210, kind="spread")
    r = suggest.suggest_layouts(page, photos, limit=10)
    pb = {p["id"]: p for p in photos}
    best = r["suggestions"][0]
    assert best["summary"]["critical"] == 0
    probe = {**page, "cells": best["cells"]}
    assert not [i for i in safety.analyze_page(probe, pb) if i["severity"] == "critical"]
    assert any(s["label"].startswith("Page by page") for s in r["suggestions"])
    assert any(s["label"].startswith("Across spread") for s in r["suggestions"])
    # layouts that put a face on the fold must be flagged, not hidden
    bad = [s for s in suggest.suggest_layouts(page, photos, limit=200)["suggestions"] if s["summary"]["critical"]]
    assert all(s["cost"] >= best["cost"] for s in bad)


def test_single_photo_offers_mats_and_uncropped():
    photos = _photos(1, face=False)
    page = arrange.make_page({**arrange.DEFAULT_SETTINGS}, 297, 210)
    labels = [s["label"] for s in suggest.suggest_layouts(page, photos, limit=20)["suggestions"]]
    assert "Full" in labels and any("mat" in l.lower() for l in labels) and any("uncropped" in l for l in labels)


# ------------------------------------------------------------------ profile

def _png_data_url(w=300, h=120, color=(200, 30, 30, 255)):
    buf = io.BytesIO()
    Image.new("RGBA", (w, h), color).save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def test_profile_defaults_are_empty_and_optional():
    p = profile.public()
    assert p["onboarded"] is False and p["name"] == "" and p["logo"] is None and p["language"] == "en"
    assert set(p["languages"]) == set(infosheet.T)


def test_profile_save_load_logo_and_clamp(tmp_path):
    p = profile.save({"name": "  Eva Lens ", "email": "eva@example.com", "instagram": "eva", "language": "de", "phone": "x" * 500,
                      "logo": _png_data_url(2000, 800), "onboarded": True})
    assert p["name"] == "Eva Lens" and p["language"] == "de" and len(p["phone"]) == profile.MAX_LEN and p["onboarded"]
    assert p["logo"].startswith("data:image/png;base64,")
    with Image.open(profile.logo_path()) as saved:
        assert max(saved.size) <= profile.LOGO_MAX_PX
    assert profile.load()["email"] == "eva@example.com"                      # persisted to disk
    assert profile.save({"language": "xx"})["language"] == "de"             # unknown language ignored
    assert profile.save({"remove_logo": True})["logo"] is None and profile.logo_path() is None
    with pytest.raises(ValueError):
        profile.save({"logo": "data:image/png;base64,AAAA"})


def test_profile_lives_only_in_the_config_folder(tmp_path):
    profile.save({"name": "Local Only", "logo": _png_data_url()})
    files = {f.name for f in profile.config_dir().iterdir()}
    assert files == {"profile.json", "logo.png"}


# ------------------------------------------------------------------ album info PDF

def _pages():
    out = []
    for sid, w, h, kind in [("cm-30x60", 600, 300, "page")] * 3 + [("A4", 297, 210, "page")] * 2 + [("cm-60x90", 900, 600, "page")]:
        p = arrange.make_page({**arrange.DEFAULT_SETTINGS, "size_id": sid}, w, h, kind=kind)
        out.append(p)
    return out


def test_size_groups_and_ranges():
    g = infosheet.size_groups(_pages(), [1, 2, 3, 4, 5, 6])
    assert [(x["label"], x["count"], x["numbers"]) for x in g] == [("30×60 cm", 3, [1, 2, 3]), ("A4", 2, [4, 5]), ("60×90 cm", 1, [6])]
    assert infosheet._ranges([1, 2, 3, 4, 7, 9, 10]) == "1–4, 7, 9, 10"
    assert infosheet._ranges([5]) == "5"


def _pdf_text(path):
    return subprocess.run(["pdftotext", "-enc", "UTF-8", "-layout", str(path), "-"], capture_output=True, encoding="utf-8", errors="replace").stdout


def _count_pages(path):
    return open(path, "rb").read().count(b"/Type /Page\n") or open(path, "rb").read().count(b"/Type /Page")


@pytest.mark.parametrize("lang", sorted(infosheet.T))
def test_info_pdf_every_language(tmp_path, lang):
    out = tmp_path / f"info_{lang}.pdf"
    logo = tmp_path / "logo.png"
    Image.new("RGBA", (400, 160), (20, 40, 90, 255)).save(logo)
    prof = {"name": "Ștefan Ionescu", "email": "a@b.ro", "website": "example.com", "facebook": "studio", "instagram": "studio", "phone": "+40 7"}
    infosheet.build_info_pdf(str(out), album="Nuntă – Sinaia", customer="Ana & Mihai", notes="Lustre paper", pages=_pages(),
                             numbers=[1, 2, 3, 4, 5, 6], files=[f"f_{i}.tif" for i in range(6)],
                             specs={"dpi": 300, "w_px": 100, "h_px": 100, "color_mode": "cmyk", "profile": "FOGRA39", "format": "tiff",
                                    "include_bleed": True, "bleed_mm": 3, "crop_marks": False},
                             profile=prof, logo_file=str(logo), language=lang)
    assert out.read_bytes()[:5] == b"%PDF-"
    if shutil.which("pdftotext"):
        txt = _pdf_text(out)
        assert infosheet.T[lang]["title"] in txt and infosheet.T[lang]["summary"] in txt
        assert "Ana & Mihai" in txt and "30×60 cm" in txt and "60×90 cm" in txt and "Ștefan Ionescu" in txt and "Nuntă" in txt


def test_info_pdf_respects_field_choices_and_missing_profile(tmp_path):
    kw = dict(album="Trip", customer="Secret Customer", notes="private note", pages=_pages(), numbers=[1, 2, 3, 4, 5, 6],
              files=["a.jpg"], profile={"name": "Eva", "phone": "123", "email": "e@x.com"})
    full, slim, bare = tmp_path / "full.pdf", tmp_path / "slim.pdf", tmp_path / "bare.pdf"
    infosheet.build_info_pdf(str(full), **kw)
    infosheet.build_info_pdf(str(slim), include={"customer": False, "notes": False, "phone": False, "files": False, "count": False}, **kw)
    infosheet.build_info_pdf(str(bare), album="Trip", pages=_pages(), numbers=[1, 2, 3, 4, 5, 6])        # no profile at all must work
    assert bare.stat().st_size > 1000
    if shutil.which("pdftotext"):
        a, b = _pdf_text(full), _pdf_text(slim)
        assert "Secret Customer" in a and "private note" in a and "123" in a and "a.jpg" in a
        assert "Secret Customer" not in b and "private note" not in b and "123" not in b and "a.jpg" not in b
        assert "Eva" in b and "e@x.com" in b and "Prints" not in b


# ------------------------------------------------------------------ API

@pytest.fixture()
def client(tmp_path):
    server.CACHE_DIR = tmp_path / "cache"
    server.CACHE_DIR.mkdir()
    return TestClient(server.app)


def _wait(client, job, timeout=60):
    t = time.time()
    while time.time() - t < timeout:
        j = client.get(f"/api/jobs/{job}").json()
        if j["status"] not in ("running", "cancelling"):
            return j
        time.sleep(0.1)
    raise TimeoutError


def test_profile_api_roundtrip(client):
    assert client.get("/api/profile").json()["onboarded"] is False
    r = client.post("/api/profile", json={"name": "Eva", "language": "ro", "logo": _png_data_url(), "onboarded": True}).json()
    assert r["name"] == "Eva" and r["language"] == "ro" and r["logo"]
    assert client.get("/api/profile").json()["name"] == "Eva"
    bad = client.post("/api/profile", json={"logo": "data:image/png;base64,####"})
    assert bad.status_code == 400
    # skipping: an empty profile that is merely marked as done
    client.post("/api/profile", json={"name": "", "remove_logo": True, "onboarded": True})
    assert client.get("/api/profile").json()["onboarded"] is True


def test_suggest_endpoint(client):
    photos = _photos(4)
    page = arrange.make_page({**arrange.DEFAULT_SETTINGS}, 297, 210)
    layout.layout_page(page, photos)
    r = client.post("/api/page/suggest", json={"page": page, "photos": photos, "limit": 8}).json()
    assert len(r["suggestions"]) == 8 and r["total"] > 8
    assert {"id", "label", "cells", "summary"} <= set(r["suggestions"][0])


def test_export_writes_info_pdf_only_when_asked(client, tmp_path):
    img = tmp_path / "p.jpg"
    Image.new("RGB", (1200, 800), (90, 140, 200)).save(img)
    photo = {**_fake("p0", 1200, 800), "path": str(img)}
    pages = []
    for _ in range(2):
        pg = arrange.make_page({**arrange.DEFAULT_SETTINGS}, 297, 210)
        layout.layout_page(pg, [photo])
        pages.append(pg)
    out = tmp_path / "out"
    base = {"pages": pages, "photos": [photo], "out_dir": str(out), "options": {"dpi": 72, "format": "jpeg", "base_name": "Trip"}}
    j = _wait(client, client.post("/api/export", json=base).json()["job"])
    assert j["status"] == "done" and "info_pdf" not in j["result"]
    assert not list(out.glob("*album-info*"))
    info = {"enabled": True, "album": "Trip", "customer": "Ana", "notes": "hello", "created": "2026-01-05T10:00:00", "include": {"files": False}}
    j = _wait(client, client.post("/api/export", json={**base, "info": info}).json()["job"])
    assert j["status"] == "done", j
    pdf = out / "Trip_album-info.pdf"
    assert j["result"]["info_pdf"] == str(pdf) and pdf.read_bytes()[:5] == b"%PDF-"
    assert len(list(out.glob("Trip_0*.jpg"))) == 2
    if shutil.which("pdftotext"):
        txt = _pdf_text(pdf)
        assert "Ana" in txt and "5 January 2026" in txt and "A4" in txt and "Trip_01.jpg" not in txt


# ------------------------------------------------------------------ long-running jobs: progress, cancel, cache

def _make_jpegs(d, n):
    d.mkdir(exist_ok=True)
    for i in range(n):
        Image.new("RGB", (400, 300), (i * 9 % 255, 80, 120)).save(d / f"j{i:02d}.jpg")
    return d


def test_import_is_cached_on_second_run(client, tmp_path):
    lib = _make_jpegs(tmp_path / "lib", 6)
    first = _wait(client, client.post("/api/import", json={"paths": [str(lib)]}).json()["job"])
    assert first["status"] == "done" and first["cached"] == 0 and len(first["result"]["photos"]) == 6
    second = _wait(client, client.post("/api/import", json={"paths": [str(lib)]}).json()["job"])
    assert second["status"] == "done" and second["cached"] == 6        # nothing re-analysed
    assert {p["id"] for p in second["result"]["photos"]} == {p["id"] for p in first["result"]["photos"]}
    assert all(p["faces"] == q["faces"] for p, q in zip(sorted(first["result"]["photos"], key=lambda p: p["id"]), sorted(second["result"]["photos"], key=lambda p: p["id"])))


def test_import_can_be_cancelled_and_keeps_partial_results(client, tmp_path, monkeypatch):
    from albengine import analysis
    lib = _make_jpegs(tmp_path / "lib", 40)
    real = analysis.analyze_cached

    def slow(path, cache):
        time.sleep(0.15)
        return real(path, cache)

    monkeypatch.setattr(analysis, "analyze_cached", slow)
    job = client.post("/api/import", json={"paths": [str(lib)]}).json()["job"]
    time.sleep(0.5)
    r = client.post(f"/api/jobs/{job}/cancel").json()
    assert r["status"] in ("cancelling", "cancelled")
    j = _wait(client, job, timeout=30)
    assert j["status"] == "cancelled"
    n = len(j["result"]["photos"])
    assert 0 < n < 40, n                                                # some finished, the rest were skipped
    assert j["done"] == j["total"] == 40
    assert client.post("/api/jobs/nope/cancel").status_code == 404


def test_export_can_be_cancelled(client, tmp_path, monkeypatch):
    from albengine import render
    img = tmp_path / "p.jpg"
    Image.new("RGB", (800, 600), (90, 140, 200)).save(img)
    photo = {**_fake("p0", 800, 600), "path": str(img)}
    pages = []
    for _ in range(12):
        pg = arrange.make_page({**arrange.DEFAULT_SETTINGS}, 297, 210)
        layout.layout_page(pg, [photo])
        pages.append(pg)
    real = render.render_page

    def slow(*a, **k):
        time.sleep(0.2)
        return real(*a, **k)

    monkeypatch.setattr(render, "render_page", slow)
    out = tmp_path / "out"
    job = client.post("/api/export", json={"pages": pages, "photos": [photo], "out_dir": str(out), "options": {"dpi": 72, "base_name": "T"}}).json()["job"]
    time.sleep(0.7)
    client.post(f"/api/jobs/{job}/cancel")
    j = _wait(client, job, timeout=30)
    assert j["status"] == "cancelled" and "cancelled after" in j["errors"][0]["error"]
    written = list(out.glob("T_*.jpg"))
    assert 0 < len(written) < 12
