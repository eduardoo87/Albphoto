"""Per-photo analysis: size, metadata, faces, sharpness, exposure, perceptual hash, quality score,
plus duplicate / burst grouping."""
from __future__ import annotations

import hashlib
import json
import math
import os
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from . import faces as faces_mod
from .metadata import read_metadata

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp", ".heic", ".heif"}
THUMB_SIDE = 720
BLUR_THRESHOLD = 35.0     # block-Laplacian variance (90th percentile) below which a photo is "soft"
EYES_CLOSED = 0.55
ANALYZER_VERSION = 1      # bump when the analysis changes, so cached results are recomputed


def photo_id(path: Path) -> str:
    st = path.stat()
    return hashlib.sha1(f"{path.resolve()}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:16]


def discover(paths: list[str], recursive: bool = True) -> list[Path]:
    found: list[Path] = []
    for raw in paths:
        p = Path(raw).expanduser()
        if p.is_dir():
            it = p.rglob("*") if recursive else p.glob("*")
            found += [f for f in it if f.is_file() and f.suffix.lower() in IMAGE_EXTS and not f.name.startswith(".")]
        elif p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            found.append(p)
    seen, out = set(), []
    for f in sorted(found):
        k = str(f.resolve())
        if k not in seen:
            seen.add(k)
            out.append(f)
    return out


def sharpness(gray: np.ndarray) -> float:
    """Focus anywhere counts (bokeh-friendly): 90th percentile of per-block Laplacian variance."""
    h, w = gray.shape
    gy, gx = 4, 4
    vals = []
    for i in range(gy):
        for j in range(gx):
            blk = gray[i * h // gy:(i + 1) * h // gy, j * w // gx:(j + 1) * w // gx]
            if blk.size:
                vals.append(float(cv2.Laplacian(blk, cv2.CV_64F).var()))
    return float(np.percentile(vals, 90))


def dhash(gray: np.ndarray) -> int:
    small = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    return int("".join("1" if b else "0" for b in bits), 2)


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def _load_oriented(path: Path, max_side: int | None = None) -> tuple[Image.Image, tuple[int, int]]:
    im = Image.open(path)
    full = im.size
    orient = int(im.getexif().get(274, 1) or 1)
    if orient in (5, 6, 7, 8):
        full = (full[1], full[0])
    if max_side and im.format == "JPEG":
        im.draft("RGB", (max_side, max_side))
    im = ImageOps.exif_transpose(im)
    return im.convert("RGB"), full


def analyze_photo(path: str | os.PathLike, cache_dir: str | os.PathLike, detect_faces: bool = True) -> dict:
    path = Path(path)
    cache_dir = Path(cache_dir)
    (cache_dir / "thumbs").mkdir(parents=True, exist_ok=True)
    pid = photo_id(path)
    meta = read_metadata(path)
    im, (w, h) = _load_oriented(path, max_side=1800)

    thumb = im.copy()
    thumb.thumbnail((THUMB_SIDE, THUMB_SIDE), Image.LANCZOS)
    thumb.save(cache_dir / "thumbs" / f"{pid}.jpg", quality=84)

    work = im.copy()
    work.thumbnail((1280, 1280), Image.LANCZOS)
    rgb = np.asarray(work)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)

    sharp = sharpness(gray)
    mean_l = float(gray.mean())
    clip_hi = float((gray >= 250).mean())
    clip_lo = float((gray <= 5).mean())
    exposure = "ok"
    if mean_l < 50 or clip_lo > 0.45:
        exposure = "dark"
    elif mean_l > 205 or clip_hi > 0.45:
        exposure = "bright"

    faces = [f.to_dict() for f in faces_mod.detect_faces(rgb)] if detect_faces else []
    closed = sum(1 for f in faces if f.get("blink") is not None and f["blink"] > EYES_CLOSED)
    smiles = [f["smile"] for f in faces if f.get("smile") is not None]

    info = {
        "id": pid,
        "path": str(path),
        "name": path.name,
        "w": w,
        "h": h,
        "megapixels": round(w * h / 1e6, 2),
        **meta,
        "faces": faces,
        "sharpness": round(sharp, 1),
        "blurry": sharp < BLUR_THRESHOLD,
        "exposure": exposure,
        "eyes_closed": closed,
        "smile": round(float(np.mean(smiles)), 3) if smiles else None,
        "phash": f"{dhash(gray):016x}",
        "detector": faces_mod.get_backend().name if detect_faces else None,
    }
    info["quality"] = quality_score(info)
    return info


def analyze_cached(path: str | os.PathLike, cache_dir: str | os.PathLike) -> tuple[dict, bool]:
    """analyze_photo, but results are remembered on disk (keyed by path+size+mtime), so a photo that was analysed
    before - in another project, or after the cache of a project was cleared - is instant. Returns (info, was_cached)."""
    path, cache_dir = Path(path), Path(cache_dir)
    pid = photo_id(path)
    entry = cache_dir / "analysis" / f"{pid}.json"
    thumb = cache_dir / "thumbs" / f"{pid}.jpg"
    if entry.exists() and thumb.exists():
        try:
            data = json.loads(entry.read_text())
            if data.get("_v") == ANALYZER_VERSION:
                data.pop("_v")
                data["path"], data["name"] = str(path), path.name       # the file may have moved with the same id inputs
                return data, True
        except (OSError, ValueError):
            pass
    info = analyze_photo(path, cache_dir)
    try:
        entry.parent.mkdir(parents=True, exist_ok=True)
        tmp = entry.with_suffix(".tmp")
        tmp.write_text(json.dumps({**info, "_v": ANALYZER_VERSION}))
        tmp.replace(entry)
    except OSError:
        pass                                                           # a full disk must not break importing
    return info, False


def quality_score(p: dict) -> float:
    sharp = min(1.0, math.log10(max(p["sharpness"], 1.0)) / math.log10(600))
    expo = 1.0 if p["exposure"] == "ok" else 0.45
    nfaces = len(p["faces"])
    eyes = 1.0 if not nfaces else 1.0 - p["eyes_closed"] / nfaces
    smile = p["smile"] if p["smile"] is not None else 0.3
    res = max(0.0, min(1.0, math.log2(max(p["megapixels"], 0.1) / 1.0) / 5))
    face_bonus = 0.05 if nfaces else 0.0
    q = 0.42 * sharp + 0.13 * expo + 0.2 * eyes + 0.1 * smile + 0.1 * res + face_bonus
    return round(q, 4)


def group_duplicates(photos: list[dict], max_hamming: int = 9, max_gap_s: float = 1800) -> None:
    """Marks near-duplicate / burst groups in place: dup_group, dup_best (bool), dup_of (id of best)."""
    for p in photos:
        p["dup_group"], p["dup_best"], p["dup_of"] = None, False, None
    order = sorted(range(len(photos)), key=lambda i: photos[i]["taken_at"])
    parent = list(range(len(photos)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    hashes = [int(p["phash"], 16) for p in photos]
    times = [datetime.fromisoformat(p["taken_at"]).timestamp() for p in photos]
    for a_pos, a in enumerate(order):
        for b in order[a_pos + 1:a_pos + 25]:
            if times[b] - times[a] > max_gap_s:
                break
            ra, rb = photos[a], photos[b]
            if abs(ra["w"] / ra["h"] - rb["w"] / rb["h"]) > 0.05:
                continue
            if hamming(hashes[a], hashes[b]) <= max_hamming:
                parent[find(a)] = find(b)
    groups: dict[int, list[int]] = {}
    for i in range(len(photos)):
        groups.setdefault(find(i), []).append(i)
    gid = 0
    for members in groups.values():
        if len(members) < 2:
            continue
        gid += 1
        best = max(members, key=lambda i: photos[i]["quality"])
        for i in members:
            photos[i]["dup_group"] = gid
            photos[i]["dup_best"] = i == best
            photos[i]["dup_of"] = None if i == best else photos[best]["id"]
