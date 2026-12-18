"""Face detection (all local). MediaPipe FaceLandmarker when available (faces + blink + smile),
otherwise a bundled OpenCV Haar cascade. Boxes are normalised to the *oriented* image (0..1)."""
from __future__ import annotations

import atexit
import threading
from dataclasses import dataclass, asdict
from pathlib import Path

import numpy as np

MODELS = Path(__file__).parent / "models"
DETECT_MAX_SIDE = 1280


@dataclass
class Face:
    x: float
    y: float
    w: float
    h: float
    score: float = 1.0
    blink: float | None = None  # 0 open .. 1 closed
    smile: float | None = None

    def to_dict(self) -> dict:
        return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in asdict(self).items()}


def _expand(x0, y0, x1, y1, left=0.1, right=0.1, up=0.25, down=0.05):
    w, h = x1 - x0, y1 - y0
    x0, x1 = x0 - w * left, x1 + w * right
    y0, y1 = y0 - h * up, y1 + h * down
    return max(0.0, x0), max(0.0, y0), min(1.0, x1), min(1.0, y1)


class HaarBackend:
    name = "opencv-haar"

    def __init__(self) -> None:
        import cv2

        self.cv2 = cv2
        self.cascade = cv2.CascadeClassifier(str(MODELS / "haarcascade_frontalface_default.xml"))
        if self.cascade.empty():
            raise RuntimeError("could not load Haar cascade")

    def detect(self, rgb: np.ndarray) -> list[Face]:
        cv2 = self.cv2
        h, w = rgb.shape[:2]
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        gray = cv2.equalizeHist(gray)
        min_side = max(24, int(min(h, w) * 0.04))
        boxes = self.cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=6, minSize=(min_side, min_side))
        out = []
        for (x, y, bw, bh) in boxes:
            x0, y0, x1, y1 = _expand(x / w, y / h, (x + bw) / w, (y + bh) / h, 0.05, 0.05, 0.2, 0.05)
            out.append(Face(x0, y0, x1 - x0, y1 - y0, 0.8))
        return out

    def close(self) -> None:
        pass


class MediaPipeBackend:
    name = "mediapipe"

    def __init__(self) -> None:
        import mediapipe as mp
        from mediapipe.tasks import python as mpp
        from mediapipe.tasks.python import vision

        self.mp = mp
        opts = vision.FaceLandmarkerOptions(
            base_options=mpp.BaseOptions(model_asset_path=str(MODELS / "face_landmarker.task")),
            output_face_blendshapes=True,
            num_faces=30,
            min_face_detection_confidence=0.45,
            min_face_presence_confidence=0.45,
        )
        self.lm = vision.FaceLandmarker.create_from_options(opts)

    def detect(self, rgb: np.ndarray) -> list[Face]:
        mp = self.mp
        res = self.lm.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb)))
        out = []
        for i, pts in enumerate(res.face_landmarks):
            xs = [p.x for p in pts]
            ys = [p.y for p in pts]
            x0, y0, x1, y1 = _expand(min(xs), min(ys), max(xs), max(ys), 0.12, 0.12, 0.3, 0.06)
            blink = smile = None
            if res.face_blendshapes and i < len(res.face_blendshapes):
                bs = {c.category_name: c.score for c in res.face_blendshapes[i]}
                if "eyeBlinkLeft" in bs and "eyeBlinkRight" in bs:
                    blink = float((bs["eyeBlinkLeft"] + bs["eyeBlinkRight"]) / 2)
                if "mouthSmileLeft" in bs and "mouthSmileRight" in bs:
                    smile = float((bs["mouthSmileLeft"] + bs["mouthSmileRight"]) / 2)
            out.append(Face(x0, y0, x1 - x0, y1 - y0, 0.95, blink, smile))
        return out

    def close(self) -> None:
        try:
            self.lm.close()
        except Exception:
            pass


_local = threading.local()
_registry: list = []
_reg_lock = threading.Lock()
_forced: str | None = None  # "haar" | "mediapipe" | None (auto)


def force_backend(name: str | None) -> None:
    global _forced
    _forced = name
    _local.__dict__.clear()


def _make_backend():
    if _forced != "haar":
        try:
            b = MediaPipeBackend()
            with _reg_lock:
                _registry.append(b)
            return b
        except Exception:
            if _forced == "mediapipe":
                raise
    b = HaarBackend()
    with _reg_lock:
        _registry.append(b)
    return b


def get_backend():
    b = getattr(_local, "backend", None)
    if b is None:
        b = _make_backend()
        _local.backend = b
    return b


def detect_faces(rgb: np.ndarray) -> list[Face]:
    """rgb: HxWx3 uint8 (already EXIF-oriented). Downscales internally for speed."""
    import cv2

    h, w = rgb.shape[:2]
    s = DETECT_MAX_SIDE / max(h, w)
    if s < 1:
        rgb = cv2.resize(rgb, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    faces = get_backend().detect(rgb)
    faces.sort(key=lambda f: -(f.w * f.h))
    return faces


_warm = {"done": False, "backend": None}


def warm() -> None:
    """Import MediaPipe and load the face model once so the first import of a folder is not slow."""
    try:
        _warm["backend"] = _make_backend().name
    except Exception as e:
        _warm["backend"] = f"unavailable: {e}"
    finally:
        _warm["done"] = True


def is_warm() -> bool:
    return _warm["done"]


def warm_backend_name() -> str | None:
    return _warm["backend"]


@atexit.register
def _close_all() -> None:
    for b in _registry:
        b.close()
    _registry.clear()
