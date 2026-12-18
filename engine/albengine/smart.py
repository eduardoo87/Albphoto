"""The optional *smart model* (CLIP image encoder, 89 MB, MIT licence) that lets Auto selection understand what a photo
shows: kiss, first dance, rings, cake, bouquet, décor, scenery - plus junk shots, a rough "looks good" score and which
face belongs to the bride / groom.

It is not bundled: the user downloads it once (Auto selection offers a button) and it then runs fully offline through
OpenCV. The *text* side (what "a wedding cake" looks like to the model) is precomputed in models/clip_concepts.json by
tools/make_concepts.py, so no text model or tokenizer ships. Everything degrades gracefully when it is not installed."""
from __future__ import annotations

import hashlib
import json
import threading
import urllib.request
from pathlib import Path
from typing import Callable

import cv2
import numpy as np
from PIL import Image

from . import profile

_REV = "https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/6b7c523703ae26e39be4b03774966f8571c7f523/onnx/"
MODEL = {                           # the image half: what is in each photo
    "id": "clip-vit-base-patch32",
    "file": "clip_vit_b32_vision_int8.onnx",
    # pinned revision, so the checksum below always matches
    "url": _REV + "vision_model_quantized.onnx",
    "sha256": "583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299",
    "bytes": 89117001,
    "license": "MIT (OpenAI CLIP; ONNX export by Xenova)",
}
TEXT_MODEL = {                      # the text half: understands what the user types in a shot list
    "id": "clip-vit-base-patch32-text",
    "file": "clip_vit_b32_text_int8.onnx",
    "url": _REV + "text_model_quantized.onnx",
    "sha256": "73baab855d406190da9faa498cfedf65f15cf309f4cc7385b7b032e6d08e5c3a",
    "bytes": 64504507,
    "license": "MIT (OpenAI CLIP; ONNX export by Xenova)",
}
CONCEPTS = Path(__file__).parent / "models" / "clip_concepts.json"
_MEAN = np.array([0.48145466, 0.4578275, 0.40821073], dtype="float32")
_STD = np.array([0.26862954, 0.26130258, 0.27577711], dtype="float32")
SCALE = 100.0                      # CLIP's learned temperature

# moments worth keeping in a story (vs. plain people shots, scenery and objects)
KEY_MOMENTS = {"kiss", "first_dance", "ceremony", "rings", "aisle", "cake", "toast", "confetti", "bouquet", "getting_ready", "couple"}
DETAIL_LABELS = {"rings", "cake", "bouquet", "dress", "decor", "venue", "food", "scenery"}
NOT_A_TAG = {"plain", "hands", "clothes", "animals", "sport", "street"}   # "decoy" labels that exist only so look-alikes do not win (a watch is not a ring)
MIN_TAG_P = 0.40                   # a label is only trusted above this probability ...
PLAIN_MARGIN = 1.3                 # ... and when it beats the generic "people" label by this factor

_lock = threading.Lock()
_net = None
_tnet = None
_tvec: dict[str, np.ndarray] = {}
_concepts = None


def models_dir() -> Path:
    d = profile.config_dir() / "models"
    d.mkdir(parents=True, exist_ok=True)
    return d


def model_path() -> Path:
    return models_dir() / MODEL["file"]


def text_path() -> Path:
    return models_dir() / TEXT_MODEL["file"]


def _ok(p: Path, spec: dict) -> bool:
    return p.exists() and p.stat().st_size == spec["bytes"]


def installed() -> bool:
    return _ok(model_path(), MODEL) and CONCEPTS.exists()


def text_installed() -> bool:
    return installed() and _ok(text_path(), TEXT_MODEL)


def status() -> dict:
    return {"installed": installed(), "text_installed": text_installed(), "id": MODEL["id"], "mb": round(MODEL["bytes"] / 1e6),
            "text_mb": round(TEXT_MODEL["bytes"] / 1e6), "license": MODEL["license"], "path": str(model_path())}


def missing_parts(text: bool = True) -> list[tuple[str, dict]]:
    """The pieces still to download, as [(kind, spec)]. `text=False` skips the text half."""
    parts = [("vision", MODEL), ("text", TEXT_MODEL)] if text else [("vision", MODEL)]
    return [(k, sp) for k, sp in parts if not _ok(model_path() if k == "vision" else text_path(), sp)]


def remove(text_only: bool = False) -> None:
    global _net, _tnet, _tvec
    with _lock:
        _net, _tnet, _tvec = (_net if text_only else None), None, {}
    files = [text_path()] if text_only else [model_path(), text_path()]
    for p in files:
        p.unlink(missing_ok=True)
        p.with_suffix(".part").unlink(missing_ok=True)


def download(progress: Callable[[int, int], None] | None = None, cancel: Callable[[], bool] | None = None,
             text: bool = True) -> list[Path]:
    """Downloads whatever is missing (resumable) to <config>/models, verifies each SHA-256, then moves it into place.
    progress(done_bytes, total_bytes) covers all pieces together. Raises InterruptedError on cancel."""
    todo = missing_parts(text)
    total = sum(sp["bytes"] for _, sp in todo)
    base, out = 0, []
    for kind, spec in todo:
        dest = model_path() if kind == "vision" else text_path()
        out.append(_fetch(spec, dest, (lambda have, b=base: progress(b + have, total)) if progress else None, cancel))
        base += spec["bytes"]
    return out


def _fetch(spec: dict, dest: Path, progress, cancel) -> Path:
    part = dest.with_suffix(".part")
    have = part.stat().st_size if part.exists() else 0
    if have > spec["bytes"]:
        part.unlink()
        have = 0
    req = urllib.request.Request(spec["url"], headers={"User-Agent": "Albphoto", **({"Range": f"bytes={have}-"} if have else {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        if have and r.status != 206:                     # server ignored the Range header: start over
            have = 0
        with open(part, "ab" if have else "wb") as f:
            while True:
                if cancel and cancel():
                    raise InterruptedError("cancelled")
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                have += len(chunk)
                if progress:
                    progress(have)
    h = hashlib.sha256()
    with open(part, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    if h.hexdigest() != spec["sha256"]:
        part.unlink(missing_ok=True)
        raise ValueError("the downloaded file is damaged (checksum mismatch) - please try again")
    part.replace(dest)
    return dest


def _get_net():
    """ONNX Runtime when available (exact, and handles the model's dynamic shapes on every OpenCV version), else OpenCV's own
    ONNX reader (works on OpenCV >= 5 only - the Intel-Mac wheel is still 4.x)."""
    global _net
    if _net is None:
        try:
            import onnxruntime as ort

            so = ort.SessionOptions()
            so.log_severity_level = 3
            sess = ort.InferenceSession(str(model_path()), so, providers=["CPUExecutionProvider"])
            _net = ("ort", sess, sess.get_inputs()[0].name)
        except ImportError:
            _net = ("cv", cv2.dnn.readNetFromONNX(str(model_path())), None)
    return _net


def concepts() -> dict:
    global _concepts
    if _concepts is None:
        d = json.loads(CONCEPTS.read_text())
        d["_M"] = np.array([m["emb"] for m in d["moment"]], dtype="float32")
        d["_ids"] = [m["id"] for m in d["moment"]]
        d["_junk"] = {k: np.array(v, dtype="float32") for k, v in d["junk"].items()}
        d["_aes"] = {k: np.array(v, dtype="float32") for k, v in d["aesthetic"].items()}
        d["_role"] = {k: np.array(v, dtype="float32") for k, v in d["role"].items()}
        _concepts = d
    return _concepts


def embed(img: Image.Image) -> np.ndarray:
    """512 numbers describing the picture (L2-normalised). Standard CLIP preprocessing: short side 224, centre crop."""
    im = img.convert("RGB")
    w, h = im.size
    s = 224 / min(w, h)
    im = im.resize((max(224, round(w * s)), max(224, round(h * s))), Image.BICUBIC)
    w, h = im.size
    l, t = (w - 224) // 2, (h - 224) // 2
    a = (np.asarray(im.crop((l, t, l + 224, t + 224)), dtype="float32") / 255 - _MEAN) / _STD
    x = np.ascontiguousarray(a.transpose(2, 0, 1)[None])
    with _lock:                                           # one inference at a time (OpenCV nets are not thread-safe); each one is multi-threaded
        kind, net, name = _get_net()
        if kind == "ort":
            v = net.run(None, {name: x})[0].astype("float32").ravel()
        else:
            net.setInput(x)
            v = net.forward().astype("float32").ravel()
    return v / (float(np.linalg.norm(v)) or 1.0)


def embed_cached(pid: str, thumb: Path, cache_dir: Path) -> np.ndarray:
    f = Path(cache_dir) / "clip" / f"{pid}.npy"
    if f.exists():
        try:
            v = np.load(f).astype("float32")
            if v.shape == (512,):
                return v
        except (OSError, ValueError):
            pass
    with Image.open(thumb) as im:
        v = embed(im)
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_name(f.stem + ".tmp.npy")
        np.save(tmp, v.astype("float16"))
        tmp.replace(f)
    except OSError:
        pass
    return v


def _sig(x: float) -> float:
    return float(1 / (1 + np.exp(-x)))


def describe(e: np.ndarray) -> dict:
    """What the picture shows -> {top, top_p, moments{id: p}, junk 0..1, aesthetic 0..1}. `top` is None when nothing is clear."""
    c = concepts()
    s = SCALE * (c["_M"] @ e)
    p = np.exp(s - s.max())
    p /= p.sum()
    ids = c["_ids"]
    pm = {ids[i]: round(float(p[i]), 3) for i in range(len(ids))}
    plain = pm.get("plain", 0.0)
    order = sorted(((v, k) for k, v in pm.items()), reverse=True)
    top, top_p = None, 0.0
    if order and order[0][1] not in NOT_A_TAG and order[0][0] >= MIN_TAG_P and order[0][0] >= plain * PLAIN_MARGIN:
        top_p, top = order[0]
    good, bad = float((c["_junk"]["good"] @ e).max()), float((c["_junk"]["bad"] @ e).max())
    ag, ab = float((c["_aes"]["good"] @ e).max()), float((c["_aes"]["bad"] @ e).max())
    return {"top": top, "top_p": round(top_p, 3), "moments": pm, "junk": round(_sig(SCALE * (bad - good)), 3),
            "aesthetic": round(_sig(60 * (ag - ab)), 3)}


def role_scores(e: np.ndarray) -> dict:
    """How much a body/face crop looks like a bride / groom / guest / child (cosine x 100, higher = more)."""
    return {k: float((v @ e).max() * 100) for k, v in concepts()["_role"].items()}


def pick_couple(people: list[dict]) -> dict:
    """people: [{id, photos, scores: [role_scores per crop]}] (most photographed first) -> {bride: id|None, groom: id|None}.
    The bride is the person who looks most like a bride *compared with looking like a guest*; the groom the same for 'groom'."""
    best = {}
    for p in people:
        if not p.get("scores"):
            continue
        avg = {k: float(np.mean([s[k] for s in p["scores"]])) for k in p["scores"][0]}
        p["_avg"] = avg
    cand = [p for p in people if "_avg" in p]
    out = {"bride": None, "groom": None}
    if not cand:
        return out
    b = max(cand, key=lambda p: p["_avg"]["bride"] - max(p["_avg"]["guest"], p["_avg"]["groom"]))
    if b["_avg"]["bride"] - max(b["_avg"]["guest"], b["_avg"]["groom"]) > 0.3:
        out["bride"] = b["id"]
    rest = [p for p in cand if p["id"] != out["bride"]]
    if rest:
        g = max(rest, key=lambda p: p["_avg"]["groom"] - max(p["_avg"]["guest"], p["_avg"]["bride"]))
        if g["_avg"]["groom"] - max(g["_avg"]["guest"], g["_avg"]["bride"]) > 0.3:
            out["groom"] = g["id"]
    return out


def text_embed(text: str) -> np.ndarray:
    """512 numbers describing what a sentence asks for, in the same space as photo embeddings (needs the text half)."""
    global _tnet
    key = " ".join(text.lower().split())
    if key in _tvec:
        return _tvec[key]
    from . import cliptok
    ids = np.array([cliptok.encode(key)], dtype=np.int64)
    with _lock:
        if _tnet is None:
            import onnxruntime as ort

            so = ort.SessionOptions()
            so.log_severity_level = 3
            _tnet = ort.InferenceSession(str(text_path()), so, providers=["CPUExecutionProvider"])
        v = _tnet.run(None, {"input_ids": ids})[0][0].astype("float32")
    v = v / (float(np.linalg.norm(v)) or 1.0)
    _tvec[key] = v
    return v
