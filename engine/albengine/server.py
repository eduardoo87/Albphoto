"""Local HTTP API the Electron UI talks to (127.0.0.1 only, optional token)."""
from __future__ import annotations

import io
import json
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response

from . import __version__, analysis, arrange, color, faceid, faces, infosheet, layout, profile, projects, render, safety, selector, settings, shotlist, sizes, smart, suggest

CACHE_DIR = Path(os.environ.get("ALB_CACHE", Path.home() / ".albphoto-cache"))
TOKEN = os.environ.get("ALB_TOKEN", "")

app = FastAPI(title="albphoto-engine", version=__version__)
# Only our own UI (Vite dev server, Electron's file:// origin = "null") may call the engine from a browser context.
app.add_middleware(CORSMiddleware, allow_origin_regex=r"^(null|https?://(localhost|127\.0\.0\.1)(:\d+)?)$",
                   allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def auth(request: Request, call_next):
    if TOKEN and request.method != "OPTIONS" and request.url.path != "/api/health":
        if request.headers.get("x-alb-token") != TOKEN and request.query_params.get("t") != TOKEN:
            return Response("forbidden", status_code=403)
    return await call_next(request)


JOBS: dict[str, dict] = {}
POOL = ThreadPoolExecutor(max_workers=max(2, min(8, (os.cpu_count() or 4) - 1)))


def _job(kind: str, total: int) -> dict:
    j = {"id": uuid.uuid4().hex[:10], "kind": kind, "status": "running", "done": 0, "total": total,
         "errors": [], "result": None, "started": time.time()}
    JOBS[j["id"]] = j
    return j


@app.on_event("startup")
def _warm_models():
    threading.Thread(target=faces.warm, daemon=True, name="warm-faces").start()


@app.get("/api/health")
def health():
    if not faces.is_warm():            # never block the splash: report "not warm yet"
        return {"ok": True, "version": __version__, "warm": False, "face_backend": None}
    return {"ok": True, "version": __version__, "warm": True, "face_backend": faces.warm_backend_name()}


@app.get("/api/sizes")
def get_sizes():
    return sizes.SIZES


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    j = JOBS.get(job_id)
    if not j:
        raise HTTPException(404, "no such job")
    return j


def _settle(job: dict) -> None:
    """Called under the job lock after every finished unit of work."""
    if job["done"] >= job["total"] and job["status"] in ("running", "cancelling"):
        job["status"] = "cancelled" if job["status"] == "cancelling" else "done"
        job["finished"] = time.time()


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    """Ask a running job to stop. Imports keep what was already analysed; exports keep the files already written."""
    j = JOBS.get(job_id)
    if not j:
        raise HTTPException(404, "no such job")
    if j["status"] == "running":
        j["cancel"] = True
        j["status"] = "cancelling"
    return {"id": j["id"], "status": j["status"]}


@app.post("/api/import")
def import_photos(body: dict):
    """body: {paths: [...files or folders], recursive: true, skip_ids: [...already imported ids]}"""
    files = analysis.discover(body.get("paths", []), body.get("recursive", True))
    skip = set(body.get("skip_ids", []))
    todo = []
    for f in files:
        try:
            if analysis.photo_id(f) not in skip:
                todo.append(f)
        except OSError:
            pass
    job = _job("import", len(todo))
    job.update({"result": {"photos": []}, "current": [], "cached": 0, "cancel": False})
    lock = threading.Lock()

    def work(f: Path):
        if job["cancel"]:                       # cancelled before we started: skip quickly
            with lock:
                job["done"] += 1
                _settle(job)
            return
        with lock:
            job["current"].append(f.name)
        try:
            info, was_cached = analysis.analyze_cached(f, CACHE_DIR)
            with lock:
                job["result"]["photos"].append(info)
                job["cached"] += was_cached
        except Exception as e:
            with lock:
                job["errors"].append({"file": str(f), "error": f"{type(e).__name__}: {e}"})
        finally:
            with lock:
                job["done"] += 1
                if f.name in job["current"]:
                    job["current"].remove(f.name)
                _settle(job)

    if not todo:
        job["status"] = "done"
    for f in todo:
        POOL.submit(work, f)
    return {"job": job["id"], "total": len(todo), "skipped": len(files) - len(todo)}


@app.get("/thumb/{pid}.jpg")
def thumb(pid: str):
    p = CACHE_DIR / "thumbs" / f"{pid}.jpg"
    if not p.exists() or not pid.isalnum():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


# ------------------------------------------------------------------------------------------------ smart model
@app.get("/api/smart/status")
def smart_status():
    return smart.status()


@app.post("/api/smart/download")
def smart_download(body: dict | None = None):
    """Downloads what is missing of the smart model (image half ~89 MB, text half ~64 MB). Resumable, cancellable, checksum-verified.
    body: {text: bool = true} - pass false to fetch only the image half."""
    want_text = (body or {}).get("text", True)
    todo = smart.missing_parts(want_text)
    if not todo:
        raise HTTPException(409, "already installed")
    total_mb = -(-sum(sp["bytes"] for _, sp in todo) // 1_000_000)
    job = _job("smart-download", total_mb)
    job.update({"cancel": False, "current": ["smart model (CLIP, MIT licence)"]})

    def run():
        try:
            smart.download(progress=lambda have, tot: job.__setitem__("done", min(total_mb, have // 1_000_000)),
                           cancel=lambda: job["cancel"], text=want_text)
            job["done"] = total_mb
            job["status"] = "done"
        except InterruptedError:
            job["status"] = "cancelled"
        except Exception as e:
            job["errors"].append({"error": f"{type(e).__name__}: {e}"})
            job["status"] = "error"
        job["finished"] = time.time()

    threading.Thread(target=run, daemon=True, name="smart-download").start()
    return {"job": job["id"], "total": total_mb}


@app.post("/api/smart/remove")
def smart_remove(body: dict | None = None):
    smart.remove(text_only=bool((body or {}).get("text_only")))
    return smart.status()


# ------------------------------------------------------------------------------------------------------ Selector
SCANS: dict[str, dict] = {}        # scan id -> {root, files{id: Path}, items[], analysis{id: info}, clusters[]}
MAX_SCANS = 4


def _scan(sid: str) -> dict:
    sc = SCANS.get(sid)
    if not sc:
        raise HTTPException(404, "unknown scan - open the folder again")
    return sc


@app.get("/api/selector/styles")
def selector_styles():
    return {"styles": selector.styles_public(), "counts": [10, 20, 30, 40], "people_ready": faceid.available(), "smart": smart.status()}


@app.post("/api/selector/scan")
def selector_scan(body: dict):
    """body: {folder, recursive}. Fast pass: file list + capture time + size (no analysis) -> job result {scan_id, items, days}."""
    root = Path(body.get("folder", "")).expanduser()
    if not root.is_dir():
        raise HTTPException(400, "not a folder")
    files = analysis.discover([str(root)], body.get("recursive", True))
    job = _job("scan", len(files))
    job.update({"cancel": False, "current": []})
    while len(SCANS) >= MAX_SCANS:
        SCANS.pop(next(iter(SCANS)))

    def run():
        items, paths = [], {}
        count_lock = threading.Lock()

        def one(f: Path):
            if job["cancel"]:
                return None
            try:
                return f, selector.scan_item(f, root)
            except Exception as e:
                job["errors"].append({"file": str(f), "error": f"{type(e).__name__}: {e}"})
                return None
            finally:
                with count_lock:
                    job["done"] += 1

        # reading headers is I/O-bound (slow disks, network or iCloud-backed folders): many threads hide the latency
        with ThreadPoolExecutor(max_workers=32) as ex:
            for r in ex.map(one, files):
                if r:
                    paths[r[1]["id"]] = r[0]
                    items.append(r[1])
        items.sort(key=lambda i: (i["taken_at"], i["name"]))
        sid = uuid.uuid4().hex[:10]
        SCANS[sid] = {"root": root, "files": paths, "items": items, "analysis": {}, "clusters": []}
        job["result"] = {"scan_id": sid, "folder": str(root), "items": items, "days": selector.groups_by_day(items)}
        job["status"] = "cancelled" if job["cancel"] else "done"
        job["finished"] = time.time()

    threading.Thread(target=run, daemon=True, name="scan").start()
    return {"job": job["id"], "total": len(files)}


@app.post("/api/selector/shotlist/parse")
def selector_shotlist_parse(body: dict):
    """body: {text}. Turns typed / pasted bullets or a sentence into shot-list rows; also returns the one-click presets."""
    return {"rows": shotlist.parse(body.get("text", "")), "presets": shotlist.presets_public(),
            "smart": smart.installed(), "text_ready": smart.text_installed()}


@app.get("/api/selector/{sid}/img/{pid}/{kind}.jpg")
def selector_img(sid: str, pid: str, kind: str):
    sc = _scan(sid)
    src = sc["files"].get(pid)                                  # only files this scan found can ever be read
    if src is None or kind not in selector.SIZES:
        raise HTTPException(404)
    try:
        out = selector.make_preview(src, CACHE_DIR, pid, kind)
    except Exception as e:
        raise HTTPException(422, f"cannot read {src.name}: {e}")
    return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


def _faceprints(pid: str, thumb: Path) -> list[dict]:
    """Face fingerprints of one photo, remembered on disk next to the analysis cache."""
    import numpy as np
    from PIL import Image
    entry = CACHE_DIR / "faceid" / f"{pid}.json"
    if entry.exists():
        try:
            return [{**f, "emb": np.asarray(f["emb"], dtype="float32")} for f in json.loads(entry.read_text())["faces"]]
        except (OSError, ValueError, KeyError):
            pass
    with Image.open(thumb) as im:
        found = faceid.fingerprints(np.asarray(im.convert("RGB")))
    try:
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text(json.dumps({"faces": [{**f, "emb": [round(float(x), 5) for x in f["emb"]]} for f in found]}))
    except OSError:
        pass
    return found


@app.post("/api/selector/{sid}/analyze")
def selector_analyze(sid: str, body: dict):
    """Analyse every photo of the scan (quality, faces, duplicates) and work out who is who. Slow on big folders -
    that is why it runs as a cancellable job; everything is cached, so the import afterwards is instant."""
    sc = _scan(sid)
    todo = list(sc["files"].items())
    job = _job("auto-analyze", len(todo))
    job.update({"cancel": False, "current": [], "cached": 0})
    lock = threading.Lock()
    prints: dict[str, list[dict]] = {}
    embs: dict[str, object] = {}
    use_ids = faceid.available()
    use_smart = bool(body.get("smart", True)) and smart.installed()

    def work(pid: str, f: Path):
        if job["cancel"]:
            with lock:
                job["done"] += 1
            return
        with lock:
            job["current"].append(f.name)
        try:
            info, was_cached = analysis.analyze_cached(f, CACHE_DIR)
            fp = _faceprints(pid, CACHE_DIR / "thumbs" / f"{pid}.jpg") if use_ids and info["faces"] else []
            if use_smart:
                e = smart.embed_cached(pid, CACHE_DIR / "thumbs" / f"{pid}.jpg", CACHE_DIR)
                info["smart"] = smart.describe(e)
                embs[pid] = e
            with lock:
                sc["analysis"][pid] = info
                prints[pid] = fp
                job["cached"] += was_cached
        except Exception as e:
            with lock:
                job["errors"].append({"file": str(f), "error": f"{type(e).__name__}: {e}"})
        finally:
            with lock:
                job["done"] += 1
                if f.name in job["current"]:
                    job["current"].remove(f.name)

    def run():
        sc["analysis"] = {}
        futs = [POOL.submit(work, pid, f) for pid, f in todo]
        for fu in futs:
            fu.result()
        if not job["cancel"]:
            job["current"] = ["working out who is who…"]
            sc["emb"] = embs
            _build_people(sc, sid, prints, use_smart)
        job["result"] = {"analysed": len(sc["analysis"]), "people": selector.people_summary(sc["clusters"], sc.get("roles")),
                         "people_ready": use_ids, "smart": use_smart}
        job["status"] = "cancelled" if job["cancel"] else "done"
        job["finished"] = time.time()

    threading.Thread(target=run, daemon=True, name="auto-analyze").start()
    return {"job": job["id"], "total": len(todo)}


def _build_people(sc: dict, sid: str, prints: dict[str, list[dict]], use_smart: bool = False) -> None:
    from PIL import Image
    allfaces = [(pid, f) for pid, fs in prints.items() for f in fs]
    sc["clusters"] = faceid.cluster(allfaces) if allfaces else []
    seen: dict[str, set] = {}
    for c in sc["clusters"]:
        for pid in c["photos"]:
            seen.setdefault(pid, set()).add(c["id"])
        pid, f = max(c["faces"], key=lambda m: m[1]["w"] * m[1]["h"] * m[1]["score"])
        try:
            with Image.open(CACHE_DIR / "thumbs" / f"{pid}.jpg") as im:
                W, H = im.size
                cx, cy, r = (f["x"] + f["w"] / 2) * W, (f["y"] + f["h"] / 2) * H, max(f["w"] * W, f["h"] * H) * 0.75
                crop = im.convert("RGB").crop((int(cx - r), int(cy - r), int(cx + r), int(cy + r))).resize((160, 160))
                dest = CACHE_DIR / "scan" / f"face_{sid}_{c['id']}.jpg"
                dest.parent.mkdir(parents=True, exist_ok=True)
                crop.save(dest, "JPEG", quality=85)
        except Exception:
            pass
    for pid, info in sc["analysis"].items():
        info["people"] = sorted(seen.get(pid, ()))
    sc["roles"] = {}
    if use_smart and sc["clusters"]:
        sc["roles"] = _find_couple(sc)


def _find_couple(sc: dict) -> dict:
    """Show the smart model each recurring person's face *and clothes* and ask who looks like a bride / a groom."""
    from PIL import Image
    people = []
    for c in sc["clusters"][:8]:
        if len(c["photos"]) < 2:
            continue
        scores = []
        for pid, f in sorted(c["faces"], key=lambda m: -m[1]["w"] * m[1]["h"] * m[1]["score"])[:4]:
            try:
                with Image.open(CACHE_DIR / "thumbs" / f"{pid}.jpg") as im:
                    W, H = im.size
                    box = (max(0, (f["x"] - 0.9 * f["w"]) * W), max(0, (f["y"] - 0.5 * f["h"]) * H),
                           min(W, (f["x"] + 1.9 * f["w"]) * W), min(H, (f["y"] + 4.5 * f["h"]) * H))
                    scores.append(smart.role_scores(smart.embed(im.convert("RGB").crop(tuple(int(v) for v in box)))))
            except Exception:
                continue
        people.append({"id": c["id"], "photos": len(c["photos"]), "scores": scores})
    found = smart.pick_couple(people)
    return {cid: role for role, cid in found.items() if cid}


@app.get("/api/selector/{sid}/face/{cid}.jpg")
def selector_face(sid: str, cid: str):
    _scan(sid)
    p = CACHE_DIR / "scan" / f"face_{sid}_{cid}.jpg"
    if not cid.isalnum() or not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


@app.post("/api/selector/{sid}/select")
def selector_select(sid: str, body: dict):
    """body: {style, options, count, featured: [person ids] | null}. Instant once the scan is analysed, so the
    options and the number can be played with."""
    sc = _scan(sid)
    style = body.get("style", "wedding")
    if style not in selector.STYLES:
        raise HTTPException(400, "unknown style")
    if not sc["analysis"]:
        raise HTTPException(409, "analyse the folder first")
    featured = body.get("featured")
    people = selector.people_summary(sc["clusters"], sc.get("roles"))
    if featured is None:
        featured = selector.default_featured(style, people)
    rows = [r for r in (body.get("shotlist") or []) if isinstance(r, dict) and r.get("text")]
    if rows:
        opts = {**selector.STYLES[style]["defaults"], **(body.get("options") or {})}
        res = shotlist.choose(list(sc["analysis"].values()), rows, int(body.get("count", 20)), opts, featured, sc.get("roles") or {}, sc.get("emb"))
        res["analysed"] = len(sc["analysis"])
    else:
        res = selector.choose(list(sc["analysis"].values()), style, body.get("options") or {}, int(body.get("count", 20)), featured)
    res.update({"featured": featured, "people": people})
    return res


@app.post("/api/arrange")
def arrange_album(body: dict):
    return arrange.build_album(body["photos"], body.get("settings"))


def _by_id(photos: list[dict]) -> dict:
    return {p["id"]: p for p in photos}


@app.post("/api/page/analyze")
def analyze_page(body: dict):
    page, pb = body["page"], _by_id(body["photos"])
    issues = safety.analyze_page(page, pb, min_dpi=page.get("min_dpi", 150.0))
    out = render.resolve_output(page, body.get("export", {"dpi": 300, "include_bleed": True}))
    return {"issues": issues, "summary": safety.summarize(issues), "output": out, "lines": safety.page_lines(page)}


@app.post("/api/page/autofix")
def autofix(body: dict):
    page, pb = body["page"], _by_id(body["photos"])
    res = layout.autofix_page(page, pb)
    issues = safety.analyze_page(page, pb, min_dpi=page.get("min_dpi", 150.0))
    return {"page": page, "fix": res, "issues": issues, "summary": safety.summarize(issues)}


@app.post("/api/page/relayout")
def relayout(body: dict):
    """Recompute the cells of one page (e.g. after the user changed size/margins/gutter), optionally with a new photo order."""
    page, pb = body["page"], _by_id(body["photos"])
    ids = body.get("photo_ids") or [c["photo_id"] for c in page["cells"]]
    chunk = [pb[i] for i in ids if i in pb]
    layout.layout_page(page, chunk, arrange.hero_weights(chunk))
    issues = safety.analyze_page(page, pb, min_dpi=page.get("min_dpi", 150.0))
    return {"page": page, "issues": issues, "summary": safety.summarize(issues)}


@app.post("/api/page/resize")
def resize_page(body: dict):
    """Change a page's print size / orientation and re-run the layout for the same photos."""
    page, pb = body["page"], _by_id(body["photos"])
    size = sizes.get_size(body["size_id"])
    w, h = sizes.oriented(size["w_mm"], size["h_mm"], body.get("orientation", "landscape" if page["width_mm"] >= page["height_mm"] else "portrait"))
    kind = page.get("kind", "page")
    page["size_id"] = size["id"]
    page["print_label"] = size["label"]
    page["width_mm"] = w * 2 if kind == "spread" else w
    page["height_mm"] = h
    if kind == "spread":
        for f in page["folds"]:
            if f["orient"] == "v":
                f["pos_mm"] = w
    ids = [c["photo_id"] for c in page["cells"]]
    chunk = [pb[i] for i in ids if i in pb]
    layout.layout_page(page, chunk, arrange.hero_weights(chunk))
    issues = safety.analyze_page(page, pb, min_dpi=page.get("min_dpi", 150.0))
    return {"page": page, "issues": issues, "summary": safety.summarize(issues)}


@app.post("/api/page/recrop")
def recrop(body: dict):
    """Reset the crop of the given cells (or all) to the largest window and re-centre it on faces / away from folds."""
    page, pb = body["page"], _by_id(body["photos"])
    which = body.get("cells")
    for i, c in enumerate(page["cells"]):
        if which is not None and i not in which:
            continue
        p = pb.get(c["photo_id"])
        if not p:
            continue
        cw, ch = layout.crop_size(p["w"] / p["h"], c["w"] / c["h"])
        c["crop"] = {"x": (1 - cw) / 2, "y": (1 - ch) / 2, "w": cw, "h": ch}
        if c.get("fit") != "contain":
            item = layout.make_items([p])[0]
            crop, _ = layout.best_crop(item, (c["x"], c["y"], c["w"], c["h"]), safety.page_lines(page))
            c["crop"] = {"x": crop[0], "y": crop[1], "w": crop[2], "h": crop[3]}
    issues = safety.analyze_page(page, pb, min_dpi=page.get("min_dpi", 150.0))
    return {"page": page, "issues": issues, "summary": safety.summarize(issues)}


@app.post("/api/page/suggest")
def suggest_layouts(body: dict):
    """A varied, ranked list of alternative layouts for the photos already on this page (nothing is changed)."""
    page, pb = body["page"], _by_id(body["photos"])
    ids = [c["photo_id"] for c in page["cells"]]
    chunk = [pb[i] for i in ids if i in pb]
    return suggest.suggest_layouts(page, chunk, arrange.hero_weights(chunk), limit=int(body.get("limit", 12)), offset=int(body.get("offset", 0)))


@app.get("/api/profile")
def get_profile():
    return profile.public()


@app.post("/api/profile")
def set_profile(body: dict):
    try:
        return profile.save(body)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/page/new")
def new_page(body: dict):
    """Create a page from the album settings and lay the given photos out on it."""
    s = {**arrange.DEFAULT_SETTINGS, **body.get("settings", {})}
    pb = _by_id(body["photos"])
    chunk = [pb[i] for i in body["photo_ids"] if i in pb]
    size = sizes.get_size(body.get("size_id") or s["size_id"])
    kind = "spread" if s["mode"] == "spread" else "page"
    w, h = arrange.pick_orientation(s, chunk, size) if chunk else (size["w_mm"], size["h_mm"])
    page = arrange.make_page({**s, "size_id": size["id"]}, w, h, kind=kind, title=body.get("title", "New page"))
    layout.layout_page(page, chunk, arrange.hero_weights(chunk))
    issues = safety.analyze_page(page, pb, min_dpi=page.get("min_dpi", 150.0))
    return {"page": page, "issues": issues, "summary": safety.summarize(issues)}


@app.post("/api/photo/suggest-sizes")
def suggest_print_sizes(body: dict):
    p = body["photo"]
    return sizes.suggest_sizes(p["w"], p["h"], body.get("candidates"), body.get("min_dpi", 200.0))


@app.post("/api/preview")
def preview(body: dict):
    page, pb = body["page"], _by_id(body["photos"])
    ex = body.get("export", {"include_bleed": False})
    img = render.render_page(page, pb, ex, preview_px=int(body.get("long_px", 1400)))
    if body.get("soft_proof"):
        img = color.soft_proof(img, ex)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return Response(buf.getvalue(), media_type="image/jpeg")


@app.post("/api/export")
def export(body: dict):
    pages, pb = body["pages"], _by_id(body["photos"])
    opts = body.get("options", {})
    job = _job("export", len(pages))
    job["cancel"] = False

    def run():
        try:
            def prog(n, total):
                job["done"] = n
            numbers = body.get("numbers")
            files = render.export_pages(pages, pb, body["out_dir"], opts, prog, numbers, body.get("total"), cancel=lambda: job.get("cancel"))
            job["result"] = {"files": files}
            info = body.get("info") or {}
            if info.get("enabled"):
                job["result"]["info_pdf"] = _write_info_sheet(info, pages, numbers or list(range(1, len(pages) + 1)), files, opts, body["out_dir"])
            job["status"] = "done"
        except render.Cancelled as e:
            job["status"] = "cancelled"
            job["errors"].append({"error": str(e)})
        except Exception as e:
            job["status"] = "error"
            job["errors"].append({"error": f"{type(e).__name__}: {e}"})

    POOL.submit(run)
    return {"job": job["id"], "total": len(pages)}


def _write_info_sheet(info: dict, pages: list[dict], numbers: list[int], files: list[dict], opts: dict, out_dir: str) -> str:
    from datetime import date, datetime
    prof = profile.load()
    try:
        created = datetime.fromisoformat(info["created"]).date() if info.get("created") else date.today()
    except ValueError:
        created = date.today()
    first = files[0] if files else {}
    specs = {"dpi": first.get("dpi"), "w_px": first.get("w_px"), "h_px": first.get("h_px"), "color_mode": first.get("color_mode"),
             "profile": first.get("profile") if not first.get("basic_cmyk") else None, "format": opts.get("format", "jpeg"),
             "include_bleed": bool(opts.get("include_bleed")), "bleed_mm": max((p.get("bleed_mm", 0) for p in pages), default=0),
             "crop_marks": bool(opts.get("crop_marks"))}
    names = [f["file"] for f in files if f.get("file")]
    names = list(dict.fromkeys(names))
    stem = render._safe(opts.get("base_name") or info.get("album") or "album")
    path = str(Path(out_dir) / f"{stem}_album-info.pdf")
    lg = profile.logo_path()
    return infosheet.build_info_pdf(path, album=info.get("album") or opts.get("base_name") or "", customer=info.get("customer", ""),
                                    notes=info.get("notes", ""), created=created, pages=pages, numbers=numbers, files=names, specs=specs,
                                    profile=prof, logo_file=str(lg) if lg else None, include=info.get("include"), language=prof["language"])


@app.post("/api/export/plan")
def export_plan(body: dict):
    """Pixel sizes / dpi per page for the chosen options, without rendering."""
    opts = body.get("options", {})
    return [{"page_id": p["id"], **render.resolve_output(p, opts)} for p in body["pages"]]


@app.post("/api/project/save")
def save_project(body: dict):
    path = Path(body["path"]).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(body["project"], indent=1))
    tmp.replace(path)
    projects.touch_recent(path)
    return {"ok": True, "path": str(path)}


@app.get("/api/color/profiles")
def color_profiles():
    return {"profiles": color.discover_profiles(), "default_cmyk": color.default_cmyk_profile()}


def _settings_view() -> dict:
    d, source = projects.resolve_dir()
    return {"projects_dir": str(d), "default_dir": str(projects.default_dir()), "source": source,
            "synced": settings.synced_service(d), "count": len(list(d.glob(f"*{projects.EXT}"))) if d.is_dir() else 0,
            "cache_dir": str(CACHE_DIR)}


@app.get("/api/settings")
def get_settings():
    return _settings_view()


@app.post("/api/settings/projects-dir")
def set_projects_dir(body: dict):
    """body: {path: str | null (null = back to the default), move: bool}. Checks the folder is writable first; optionally
    moves the existing project files there (never overwriting, never touching photos)."""
    old = projects.projects_dir()
    raw = body.get("path")
    new = projects.default_dir() if not raw else Path(str(raw)).expanduser()
    try:
        new.mkdir(parents=True, exist_ok=True)
        probe = new / f".albphoto-write-test-{uuid.uuid4().hex[:6]}"
        probe.write_text("ok")
        probe.unlink()
    except OSError as e:
        raise HTTPException(400, f"Cannot save projects in that folder ({e.strerror or e}). Choose another one.")
    moved = {"moved": 0, "skipped": []}
    if body.get("move", True):
        moved = projects.move_projects(old, new)
    settings.save({"projects_dir": str(new)})      # always explicit, so "default" also wins over an old Documents folder
    return {**_settings_view(), **moved}


@app.get("/api/projects")
def list_projects():
    items = projects.list_projects()
    for it in items:                       # a cover whose thumbnail is not in the cache (cache cleared, new install…) is rebuilt now
        cp = it.pop("cover_path", None)
        if it.get("cover") and cp and not (CACHE_DIR / "thumbs" / f"{it['cover']}.jpg").exists() and Path(cp).exists():
            try:
                analysis.analyze_photo(cp, CACHE_DIR, detect_faces=False)
            except Exception:
                pass
    return {"dir": str(projects.projects_dir()), "projects": items}


@app.post("/api/projects/new")
def new_project(body: dict):
    path, proj = projects.create(body.get("name", ""))
    return {"path": str(path), "project": proj}


@app.post("/api/projects/rename")
def rename_project(body: dict):
    return projects.rename(body["path"], body["name"])


@app.post("/api/projects/duplicate")
def duplicate_project(body: dict):
    return projects.duplicate(body["path"])


@app.post("/api/projects/delete")
def delete_project(body: dict):
    projects.delete(body["path"])
    return {"ok": True}


@app.post("/api/project/load")
def load_project(body: dict):
    path = Path(body["path"]).expanduser()
    if not path.exists():
        raise HTTPException(404, "project file not found")
    proj = json.loads(path.read_text())
    projects.touch_recent(path)
    missing = [p["id"] for p in proj.get("photos", []) if not Path(p["path"]).exists()]
    # regenerate thumbnails that were lost from the cache
    for p in proj.get("photos", []):
        if p["id"] not in missing and not (CACHE_DIR / "thumbs" / f"{p['id']}.jpg").exists():
            try:
                analysis.analyze_photo(p["path"], CACHE_DIR, detect_faces=False)
            except Exception:
                missing.append(p["id"])
    return {"project": proj, "missing": missing}


def _selftest() -> int:
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        pg = arrange.make_page({**arrange.DEFAULT_SETTINGS}, 297, 210)
        out = infosheet.build_info_pdf(str(Path(d) / "t.pdf"), album="Ștefan – Nuntă", customer="Ana", pages=[pg], numbers=[1],
                                       profile={"name": "Ș Photography", "language": "ro"}, language="ro")
        ok = Path(out).read_bytes()[:5] == b"%PDF-"
    import numpy as np                                   # the face-identity models must be bundled and loadable too
    ok = ok and smart.CONCEPTS.exists() and smart.concepts()["_M"].shape[1] == 512
    ok = ok and faceid.available() and faceid.fingerprints(np.zeros((240, 240, 3), dtype="uint8")) == []
    if ok and os.environ.get("ALB_SELFTEST_DOWNLOAD"):   # CI: prove the smart model downloads and runs inside the frozen app
        from PIL import Image
        with tempfile.TemporaryDirectory() as cfg:
            os.environ["ALB_CONFIG"] = cfg
            smart.download()
            d = smart.describe(smart.embed(Image.new("RGB", (320, 240), (0, 0, 0))))
            t = smart.text_embed("a bride and groom dancing")                 # the text half + the bundled tokenizer
            ok = smart.text_installed() and d["junk"] > 0.5 and t.shape == (512,)
            print("smart model:", "ok" if ok else "FAILED", d["junk"])
    print("selftest:", "ok" if ok else "FAILED")
    return 0 if ok else 1


def main() -> None:
    import argparse

    import uvicorn

    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--cache", default=None)
    ap.add_argument("--selftest", action="store_true", help="check that bundled fonts / PDF writer work, then exit (used by CI on the frozen build)")
    args = ap.parse_args()
    if args.selftest:
        raise SystemExit(_selftest())
    if args.cache:
        global CACHE_DIR
        CACHE_DIR = Path(args.cache)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
