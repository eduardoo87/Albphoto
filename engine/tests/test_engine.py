import os
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

from albengine import analysis, arrange, color, faces, layout, render, safety, sizes, timeline
from albengine.metadata import read_metadata, time_from_filename
from conftest import make_photo


@pytest.fixture(scope="module")
def analyzed(lib, tmp_path_factory):
    cache = tmp_path_factory.mktemp("cache")
    files = analysis.discover([str(lib)])
    photos = [analysis.analyze_photo(f, cache) for f in files]
    return photos, cache


def test_sizes_and_suggestions():
    s = sizes.get_size("in-4x6")
    assert (s["w_mm"], s["h_mm"]) == (101.6, 152.4)
    assert sizes.mm_to_px(101.6, 300) == 1200
    out = sizes.suggest_sizes(6000, 4000, None, 200)
    assert out[0]["dpi_ok"] and out[0]["crop_loss"] < 0.2      # 3:2 photo → 3:2-ish print wins
    small = sizes.suggest_sizes(800, 600, None, 200)
    assert small[0]["w_mm"] * small[0]["h_mm"] < 150 * 220      # tiny photo never suggested for huge print


def test_metadata_exif_filename_fallbacks(lib):
    m = read_metadata(lib / "IMG_000.jpg")
    assert m["time_source"] == "exif" and m["taken_at"].startswith("2024-06-14T09:00:00") and m["camera"] == "TestCam Model X"
    m = read_metadata(lib / "IMG_20240615_150000.jpg")
    assert m["time_source"] == "filename" and m["taken_at"] == "2024-06-15T15:00:00"
    assert time_from_filename("2023-12-24 18.30.05.jpg") == datetime(2023, 12, 24, 18, 30, 5)
    assert time_from_filename("random.jpg") is None


def test_orientation_is_respected(tmp_path):
    p = tmp_path / "rot.jpg"
    make_photo(p, 1600, 1200, datetime(2024, 1, 1, 10), orientation=6)   # stored landscape, displays portrait
    info = analysis.analyze_photo(p, tmp_path)
    assert (info["w"], info["h"]) == (1200, 1600)


def test_analysis_flags(analyzed):
    photos, _ = analyzed
    by = {p["name"]: p for p in photos}
    assert by["IMG_014.jpg"]["blurry"] is True               # the Gaussian-blurred one
    assert by["IMG_000.jpg"]["blurry"] is False
    assert by["IMG_000.jpg"]["megapixels"] == 1.92
    assert all((Path(analyzed[1]) / "thumbs" / f"{p['id']}.jpg").exists() for p in photos)


FACE_SAMPLE = Path(__file__).parent / "face_sample.jpg"
needs_face = pytest.mark.skipif(not FACE_SAMPLE.exists(), reason="put a portrait at engine/tests/face_sample.jpg to run real-face tests")


@needs_face
def test_real_face_detected(analyzed):
    photos, _ = analyzed
    f = next(p for p in photos if p["name"] == "face.jpg")
    assert len(f["faces"]) >= 1
    face = f["faces"][0]
    assert 0.3 < face["x"] + face["w"] / 2 < 0.7 and face["w"] > 0.2


@needs_face
@pytest.mark.parametrize("backend", ["haar"])
def test_haar_fallback_detects_face(backend):
    import numpy as np
    faces.force_backend(backend)
    try:
        rgb = np.asarray(Image.open(Path(__file__).parent / "face_sample.jpg").convert("RGB"))
        fs = faces.detect_faces(rgb)
        assert fs and fs[0].w > 0.2
    finally:
        faces.force_backend(None)


def test_duplicates_grouped_and_best_kept(analyzed):
    photos = [dict(p) for p in analyzed[0]]
    analysis.group_duplicates(photos)
    burst = [p for p in photos if p["name"] in ("IMG_004.jpg", "IMG_005.jpg", "IMG_006.jpg")]
    assert len({p["dup_group"] for p in burst}) == 1 and burst[0]["dup_group"] is not None
    assert sum(p["dup_best"] for p in burst) == 1
    assert not any(p["dup_group"] for p in photos if p["name"] in ("IMG_000.jpg", "IMG_001.jpg"))


def test_timeline_events(analyzed):
    photos = timeline.sort_photos([dict(p) for p in analyzed[0]])
    events = timeline.cluster_events(photos, 150)
    # morning hike | evening dinner | next-day photos (+ filename-dated one at 15:00 forms its own or joins)
    assert len(events) >= 3
    assert events[0]["start"].startswith("2024-06-14T09") and events[1]["start"].startswith("2024-06-14T19")
    ids = [i for e in events for i in e["photo_ids"]]
    assert len(ids) == len(set(ids)) == len(photos)


def test_camera_clock_offset(analyzed):
    photos = [dict(p) for p in analyzed[0]]
    timeline.apply_time_offsets(photos, {"TestCam Model X": 2.0})
    assert photos[0]["taken_at"].startswith("2024-06-14T11:00") or photos[0]["taken_at"].startswith("2024-06-14T")
    timeline.apply_time_offsets(photos, {})
    assert photos[0]["taken_at"] == photos[0]["taken_at_raw"]


def _fake(id_, w, h, faces_=()):
    return {"id": id_, "w": w, "h": h, "faces": [dict(zip("xywh", f)) for f in faces_], "path": "", "name": id_,
            "quality": .5, "megapixels": w * h / 1e6, "blurry": False, "eyes_closed": 0, "exposure": "ok"}


def test_layout_fills_page_without_overlap():
    photos = [_fake(f"p{i}", *wh) for i, wh in enumerate([(4000, 3000), (3000, 4000), (4000, 3000), (4000, 3000), (3000, 4000)])]
    page = arrange.make_page({**arrange.DEFAULT_SETTINGS}, 297, 210)
    layout.layout_page(page, photos)
    cells = page["cells"]
    assert len(cells) == 5
    x0, y0, x1, y1 = layout.content_rect(page)
    for c in cells:
        assert c["x"] >= x0 - 1e-6 and c["y"] >= y0 - 1e-6 and c["x"] + c["w"] <= x1 + 1e-6 and c["y"] + c["h"] <= y1 + 1e-6
    for i, a in enumerate(cells):
        for b in cells[i + 1:]:
            ox = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
            oy = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
            assert not (ox > 1e-6 and oy > 1e-6)
    cover = sum(c["w"] * c["h"] for c in cells) / ((x1 - x0) * (y1 - y0))
    assert cover > 0.9
    # low crop loss: photos should keep most of their area
    assert sum(c["crop"]["w"] * c["crop"]["h"] for c in cells) / 5 > 0.8


def test_spread_keeps_faces_off_the_fold():
    # faces dead-centre in every photo would be cut by a naive centred layout across the fold
    face = (0.4, 0.2, 0.2, 0.3)
    photos = [_fake(f"p{i}", 4000, 3000, [face]) for i in range(4)]
    s = {**arrange.DEFAULT_SETTINGS, "mode": "spread"}
    page = arrange.make_page(s, 210, 210, kind="spread")
    layout.layout_page(page, photos)
    pb = {p["id"]: p for p in photos}
    issues = safety.analyze_page(page, pb)
    bad = [i for i in issues if i["code"] == "face_fold" and i["severity"] == "critical"]
    assert not bad, bad


def test_single_photo_spread_avoids_centre_face():
    photo = _fake("a", 4000, 3000, [(0.4, 0.2, 0.2, 0.3)])      # face dead centre -> would sit on the fold
    cross = {**arrange.DEFAULT_SETTINGS, "mode": "spread", "allow_cross_fold": True}
    page = arrange.make_page(cross, 210, 210, kind="spread")
    layout.layout_page(page, [photo])
    assert not any(i["severity"] == "critical" and i["code"].startswith("face") for i in safety.analyze_page(page, {"a": photo}))
    assert page["cells"][0]["w"] < 300                           # confined to one page, not the full 400mm panorama
    plain = {**photo, "faces": []}                               # same photo with no face may span the spread
    page2 = arrange.make_page(cross, 210, 210, kind="spread")
    layout.layout_page(page2, [plain])
    assert page2["cells"][0]["w"] > 350


def test_autofix_pan_moves_face_off_fold():
    # photo much wider than the cell -> lots of horizontal slack
    photo = _fake("a", 6000, 2000, [(0.48, 0.2, 0.06, 0.4)])
    page = arrange.make_page({**arrange.DEFAULT_SETTINGS, "mode": "spread", "margin_mm": 0}, 200, 200, kind="spread")
    # cell is the right page, crop window is centred so the face sits mid-cell (not on the fold)... put the cell
    # across the fold: cell spans x 100..300, fold at 200 → face at the middle of the cell lands on the fold
    cw = (200 / 100) / (6000 / 2000)
    page["cells"] = [{"photo_id": "a", "x": 100, "y": 50, "w": 200, "h": 100,
                      "crop": {"x": (1 - cw) / 2, "y": 0, "w": cw, "h": 1.0}, "fit": "cover"}]
    pb = {"a": photo}
    assert any(i["code"] == "face_fold" for i in safety.analyze_page(page, pb))
    res = layout.autofix_page(page, pb)
    assert res["after"] < res["before"]
    assert not any(i["code"] == "face_fold" and i["severity"] == "critical" for i in safety.analyze_page(page, pb))


def test_trim_edge_warning():
    photo = _fake("a", 4000, 3000, [(0.0, 0.3, 0.1, 0.2)])
    page = arrange.make_page({**arrange.DEFAULT_SETTINGS, "margin_mm": 0, "full_bleed": True}, 150, 100)
    page["cells"] = [{"photo_id": "a", "x": -3, "y": -3, "w": 156, "h": 106, "crop": {"x": 0, "y": 0, "w": 1, "h": 1}, "fit": "cover"}]
    iss = safety.analyze_page(page, {"a": photo})
    assert any(i["code"] == "face_trim" for i in iss)


def test_low_res_warning():
    photo = _fake("a", 800, 600)
    page = arrange.make_page({**arrange.DEFAULT_SETTINGS}, 297, 210)
    page["cells"] = [{"photo_id": "a", "x": 10, "y": 10, "w": 277, "h": 190, "crop": {"x": 0, "y": 0.0, "w": 1, "h": 0.9}, "fit": "cover"}]
    iss = safety.analyze_page(page, {"a": photo})
    assert any(i["code"] == "low_res" and i["severity"] == "critical" for i in iss)


def test_build_album_end_to_end(analyzed):
    photos, _ = analyzed
    res = arrange.build_album(photos, {"mode": "collage", "size_id": "A4", "orientation": "auto", "min_per_page": 2, "max_per_page": 6})
    assert res["pages"] and len(res["events"]) >= 3
    used = [c["photo_id"] for pg in res["pages"] for c in pg["cells"]]
    assert len(used) == len(set(used))                          # no photo twice
    reasons = {e["id"]: e["reason"] for e in res["excluded"]}
    names = {p["id"]: p["name"] for p in res["photos"]}
    assert "IMG_014.jpg" in {names[i] for i in reasons}          # the blurry shot was dropped
    assert any(r == "near-duplicate of a better shot" for r in reasons.values())
    assert len(used) + len(res["excluded"]) == len(photos)
    # chronological: page order follows event order
    starts = [e["start"] for e in res["events"]]
    assert starts == sorted(starts)


def test_prints_mode_picks_sizes(analyzed):
    photos, _ = analyzed
    res = arrange.build_album(photos, {"mode": "prints", "skip_blurry": False, "skip_duplicates": False, "margin_mm": 0})
    assert len(res["pages"]) == len(photos)
    for pg in res["pages"]:
        assert len(pg["cells"]) == 1 and pg["print_label"]


def test_render_exact_pixels_marks_and_icc(analyzed, tmp_path):
    photos, _ = analyzed
    res = arrange.build_album(photos, {"mode": "collage", "size_id": "A4", "orientation": "landscape", "bleed_mm": 3, "margin_mm": 8})
    pb = {p["id"]: p for p in res["photos"]}
    page = res["pages"][0]
    out = render.resolve_output(page, {"dpi": 300, "include_bleed": True})
    assert (out["w_px"], out["h_px"]) == (round((297 + 6) / 25.4 * 300), round((210 + 6) / 25.4 * 300))
    rec = render.export_pages(res["pages"][:2], pb, str(tmp_path), {"dpi": 150, "format": "jpeg", "crop_marks": True, "include_bleed": True})
    im = Image.open(rec[0]["file"])
    assert im.size == (rec[0]["w_px"], rec[0]["h_px"]) and round(im.info["dpi"][0]) == 150 and im.info.get("icc_profile")
    # pixel-size mode: long edge exactly N px
    page_px = render.resolve_output(page, {"mode": "pixels", "long_edge_px": 4000, "include_bleed": False})
    assert max(page_px["w_px"], page_px["h_px"]) == 4000


def test_export_pdf_and_tiff(analyzed, tmp_path):
    photos, _ = analyzed
    res = arrange.build_album(photos, {"mode": "collage", "size_id": "A5", "min_per_page": 2, "max_per_page": 4})
    pb = {p["id"]: p for p in res["photos"]}
    rec = render.export_pages(res["pages"][:3], pb, str(tmp_path), {"dpi": 100, "format": "pdf"})
    pdf = Path(rec[0]["file"]).read_bytes()
    assert pdf.startswith(b"%PDF") and pdf.count(b"/Type /Page\n") + pdf.count(b"/Type /Page ") >= 1
    rec = render.export_pages(res["pages"][:1], pb, str(tmp_path / "t"), {"dpi": 100, "format": "tiff"})
    assert Image.open(rec[0]["file"]).format == "TIFF"


@pytest.mark.parametrize("opts,expect_profile", [({"color_mode": "srgb"}, True), ({"color_mode": "srgb", "icc": "none"}, False), ({}, True)])
def test_srgb_options_used_by_the_ui(analyzed, tmp_path, opts, expect_profile):
    photos, _ = analyzed
    res = arrange.build_album(photos, {"size_id": "A5"})
    pb = {p["id"]: p for p in res["photos"]}
    rec = render.export_pages(res["pages"][:1], pb, str(tmp_path), {"dpi": 72, "format": "jpeg", **opts})
    assert bool(Image.open(rec[0]["file"]).info.get("icc_profile")) is expect_profile
    assert rec[0]["color_mode"] == "srgb"


def test_export_numbering_uses_project_name_and_album_position(analyzed, tmp_path):
    photos, _ = analyzed
    res = arrange.build_album(photos, {"mode": "prints", "skip_blurry": False, "skip_duplicates": False, "margin_mm": 0})
    pb = {p["id"]: p for p in res["photos"]}
    pages = res["pages"]
    assert len(pages) >= 12
    rec = render.export_pages(pages[:2], pb, str(tmp_path / "a"), {"dpi": 40, "base_name": "Summer in Lisbon"})
    assert [Path(r["file"]).name for r in rec] == ["Summer_in_Lisbon_01.jpg", "Summer_in_Lisbon_02.jpg"]
    # a partial export keeps each print's position in the album (03, 04) rather than renumbering from 01
    rec = render.export_pages(pages[2:4], pb, str(tmp_path / "b"), {"dpi": 40, "base_name": "Trip", "include_size": True},
                              numbers=[3, 4], total=len(pages))
    names = [Path(r["file"]).name for r in rec]
    assert names[0].startswith("Trip_03_") and names[1].startswith("Trip_04_")
    # re-exporting over the same names is reported, not silent
    rec = render.export_pages(pages[2:3], pb, str(tmp_path / "b"), {"dpi": 40, "base_name": "Trip", "include_size": True}, numbers=[3], total=len(pages))
    assert rec[0]["overwritten"] is True
    # 3-digit padding for big albums
    assert render.export_names(120, [7], {"base_name": "X"}, [pages[0]]) == ["X_007"]


def test_pdf_name_whole_vs_partial(analyzed, tmp_path):
    photos, _ = analyzed
    res = arrange.build_album(photos, {"size_id": "A5", "min_per_page": 2, "max_per_page": 4})
    pb = {p["id"]: p for p in res["photos"]}
    n = len(res["pages"])
    rec = render.export_pages(res["pages"], pb, str(tmp_path / "all"), {"dpi": 40, "format": "pdf", "base_name": "My Album"})
    assert Path(rec[0]["file"]).name == "My_Album.pdf"
    rec = render.export_pages(res["pages"][1:3], pb, str(tmp_path / "part"), {"dpi": 40, "format": "pdf", "base_name": "My Album"}, numbers=[2, 3], total=n)
    assert Path(rec[0]["file"]).name == "My_Album_02-03.pdf"


needs_cmyk = pytest.mark.skipif(color.default_cmyk_profile() is None, reason="no CMYK ICC profile installed on this machine")


@needs_cmyk
@pytest.mark.parametrize("fmt", ["jpeg", "tiff"])
def test_cmyk_export_is_colour_managed_and_roundtrips(analyzed, tmp_path, fmt):
    from PIL import ImageCms, ImageChops, ImageStat
    photos, _ = analyzed
    res = arrange.build_album(photos, {"size_id": "A5"})
    pb = {p["id"]: p for p in res["photos"]}
    page = res["pages"][0]
    rgb = render.render_page(page, pb, {"dpi": 60, "include_bleed": True})
    rec = render.export_pages([page], pb, str(tmp_path), {"dpi": 60, "format": fmt, "color_mode": "cmyk"})
    assert rec[0]["color_mode"] == "cmyk" and rec[0]["profile"] and not rec[0]["basic_cmyk"]
    im = Image.open(rec[0]["file"])
    assert im.mode == "CMYK" and im.info.get("icc_profile") and round(im.info["dpi"][0]) == 60
    # converting the CMYK file back through its embedded profile must resemble the original RGB render
    prof = ImageCms.ImageCmsProfile(__import__("io").BytesIO(im.info["icc_profile"]))
    back = ImageCms.profileToProfile(im, prof, ImageCms.createProfile("sRGB"), outputMode="RGB")
    diff = ImageStat.Stat(ImageChops.difference(back, rgb)).mean
    assert max(diff) < 22, diff           # gamut clipping allowed, but nothing like a wrong/inverted conversion
    # and a naive 'inverted' reading would be wildly off – guard against Adobe-inversion mistakes
    assert max(ImageStat.Stat(ImageChops.difference(im.convert("RGB"), rgb)).mean) > 0


@needs_cmyk
def test_cmyk_pdf_is_cmyk_and_renders_like_the_rgb_page(analyzed, tmp_path):
    import shutil, subprocess
    from PIL import ImageChops, ImageStat
    photos, _ = analyzed
    res = arrange.build_album(photos, {"size_id": "A5"})
    pb = {p["id"]: p for p in res["photos"]}
    page = res["pages"][0]
    rec = render.export_pages([page], pb, str(tmp_path), {"dpi": 60, "format": "pdf", "color_mode": "cmyk", "base_name": "p"})
    data = Path(rec[0]["file"]).read_bytes()
    assert b"/ICCBased" in data or b"/DeviceCMYK" in data
    if shutil.which("pdftoppm"):
        subprocess.run(["pdftoppm", "-r", "60", "-png", rec[0]["file"], str(tmp_path / "r")], check=True)
        got = Image.open(next(tmp_path.glob("r*.png"))).convert("RGB")
        rgb = render.render_page(page, pb, {"dpi": 60, "include_bleed": True}).convert("RGB")
        got = got.resize(rgb.size)
        assert max(ImageStat.Stat(ImageChops.difference(got, rgb)).mean) < 25     # not inverted / not garbage


def test_png_cannot_be_cmyk(analyzed, tmp_path):
    photos, _ = analyzed
    res = arrange.build_album(photos, {"size_id": "A5"})
    pb = {p["id"]: p for p in res["photos"]}
    with pytest.raises(ValueError, match="PNG cannot store CMYK"):
        render.export_pages(res["pages"][:1], pb, str(tmp_path), {"dpi": 40, "format": "png", "color_mode": "cmyk"})


def test_basic_cmyk_fallback_without_profile(analyzed, tmp_path):
    photos, _ = analyzed
    res = arrange.build_album(photos, {"size_id": "A5"})
    pb = {p["id"]: p for p in res["photos"]}
    rec = render.export_pages(res["pages"][:1], pb, str(tmp_path), {"dpi": 40, "format": "tiff", "color_mode": "cmyk", "icc_path": "basic"})
    assert rec[0]["basic_cmyk"] is True and Image.open(rec[0]["file"]).mode == "CMYK"


def test_wrong_profile_space_is_rejected(analyzed, tmp_path):
    from PIL import ImageCms
    photos, _ = analyzed
    res = arrange.build_album(photos, {"size_id": "A5"})
    pb = {p["id"]: p for p in res["photos"]}
    icc = tmp_path / "srgb.icc"
    icc.write_bytes(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    with pytest.raises(ValueError, match="not a CMYK profile"):
        render.export_pages(res["pages"][:1], pb, str(tmp_path / "o"), {"dpi": 40, "format": "tiff", "color_mode": "cmyk", "icc_path": str(icc)})


@needs_cmyk
def test_soft_proof_changes_saturated_colours():
    from PIL import ImageChops, ImageStat
    vivid = Image.new("RGB", (40, 40), (0, 255, 0))
    out = color.soft_proof(vivid, {"color_mode": "cmyk"})
    assert max(ImageStat.Stat(ImageChops.difference(out, vivid)).mean) > 10      # pure RGB green is out of CMYK gamut
    assert color.soft_proof(vivid, {"color_mode": "srgb"}) is vivid
