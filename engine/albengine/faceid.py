"""Face *identity* (who is who), fully local: YuNet finds faces + 5 landmarks, SFace turns each aligned face into a
128-number fingerprint. Both are small ONNX models run through OpenCV (YuNet: MIT, SFace: Apache-2.0).
Used by the Selector's Auto mode to find the bride / groom / the people who matter most in a shoot."""
from __future__ import annotations

import threading
from pathlib import Path

import cv2
import numpy as np

MODELS = Path(__file__).parent / "models"
YUNET = MODELS / "face_detection_yunet_2023mar.onnx"
SFACE = MODELS / "face_recognition_sface_2021dec.onnx"
MIN_FACE_PX = 36          # smaller faces give unreliable fingerprints (measured on the 720 px working copy)
SAME_PERSON = 0.42        # cosine similarity above which two fingerprints are treated as one person (SFace paper: 0.363)

_local = threading.local()


def available() -> bool:
    return YUNET.exists() and SFACE.exists() and hasattr(cv2, "FaceDetectorYN") and hasattr(cv2, "FaceRecognizerSF")


def _models():
    m = getattr(_local, "m", None)
    if m is None:       # OpenCV's detector keeps per-call state, so every worker thread gets its own pair
        det = cv2.FaceDetectorYN.create(str(YUNET), "", (320, 320), 0.8, 0.3, 100)
        rec = cv2.FaceRecognizerSF.create(str(SFACE), "")
        m = _local.m = (det, rec)
    return m


def fingerprints(rgb: np.ndarray) -> list[dict]:
    """[{x,y,w,h (0..1 of the image), score, emb: float32[128] (L2-normalised)}] for every usable face."""
    det, rec = _models()
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    h, w = bgr.shape[:2]
    det.setInputSize((w, h))
    _, found = det.detect(bgr)
    out = []
    if found is None:
        return out
    for row in found:
        bw, bh = float(row[2]), float(row[3])
        if min(bw, bh) < MIN_FACE_PX:
            continue
        aligned = rec.alignCrop(bgr, row)
        emb = rec.feature(aligned).astype(np.float32).ravel()
        n = float(np.linalg.norm(emb)) or 1.0
        out.append({"x": float(row[0]) / w, "y": float(row[1]) / h, "w": bw / w, "h": bh / h,
                    "score": float(row[-1]), "emb": emb / n})
    return out


def cluster(faces: list[tuple[str, dict]], threshold: float = SAME_PERSON) -> list[dict]:
    """faces: [(photo_id, face)] -> people [{id, photos: set(photo_id), faces: [(photo_id, face)], centroid}] biggest first.
    Greedy by face size (big, clear faces form the clusters; small ones join them), then near clusters are merged."""
    order = sorted(faces, key=lambda pf: -(pf[1]["w"] * pf[1]["h"]) * pf[1]["score"])
    people: list[dict] = []
    for pid, f in order:
        best, best_s = None, threshold
        for p in people:
            s = float(p["centroid"] @ f["emb"])
            if s >= best_s:
                best, best_s = p, s
        if best is None:
            people.append({"members": [(pid, f)], "centroid": f["emb"].copy(), "sum": f["emb"].copy()})
        else:
            best["members"].append((pid, f))
            best["sum"] = best["sum"] + f["emb"]
            n = float(np.linalg.norm(best["sum"])) or 1.0
            best["centroid"] = best["sum"] / n
    merged = True
    while merged:                                   # tidy up: clusters that drifted next to each other are the same person
        merged = False
        for i in range(len(people)):
            for j in range(i + 1, len(people)):
                if float(people[i]["centroid"] @ people[j]["centroid"]) >= threshold + 0.06:
                    people[i]["members"] += people[j]["members"]
                    people[i]["sum"] = people[i]["sum"] + people[j]["sum"]
                    people[i]["centroid"] = people[i]["sum"] / (float(np.linalg.norm(people[i]["sum"])) or 1.0)
                    del people[j]
                    merged = True
                    break
            if merged:
                break
    out = []
    for p in people:
        photos = {pid for pid, _ in p["members"]}
        out.append({"photos": photos, "faces": p["members"], "centroid": p["centroid"]})
    out.sort(key=lambda p: (-len(p["photos"]), -sum(f["w"] * f["h"] for _, f in p["faces"])))
    for n, p in enumerate(out, start=1):
        p["id"] = f"p{n}"
    return out
