import random
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
HERE = Path(__file__).parent


def make_photo(path: Path, w: int, h: int, when: datetime | None, seed: int = 0, blur: float = 0.0, orientation: int | None = None):
    rng = np.random.default_rng(seed)
    base = rng.integers(0, 255, (h // 8 + 1, w // 8 + 1, 3), dtype=np.uint8)
    im = Image.fromarray(base).resize((w, h), Image.BICUBIC)
    d = ImageDraw.Draw(im)
    for _ in range(25):
        x, y = rng.integers(0, w), rng.integers(0, h)
        r = int(rng.integers(10, max(12, min(w, h) // 4)))
        d.ellipse((x - r, y - r, x + r, y + r), fill=tuple(int(v) for v in rng.integers(0, 255, 3)))
    if blur:
        im = im.filter(ImageFilter.GaussianBlur(blur))
    exif = Image.Exif()
    if when:
        sub = exif.get_ifd(0x8769)
        sub[36867] = when.strftime("%Y:%m:%d %H:%M:%S")
        sub[36868] = when.strftime("%Y:%m:%d %H:%M:%S")
    exif[271], exif[272] = "TestCam", "Model X"
    if orientation:
        exif[274] = orientation
    im.save(path, "JPEG", quality=92, exif=exif)


@pytest.fixture(scope="session")
def lib(tmp_path_factory):
    """A small 'trip': 3 events over 2 days, a burst of near-duplicates, one blurry shot, mixed orientations."""
    d = tmp_path_factory.mktemp("photos")
    t0 = datetime(2024, 6, 14, 9, 0, 0)
    spec = []
    # event 1: morning hike (7 photos, a burst of 3 near-identical)
    for i in range(4):
        spec.append((t0 + timedelta(minutes=7 * i), (1600, 1200) if i % 2 == 0 else (1200, 1600), i, 0))
    burst_seed = 99
    for i in range(3):
        spec.append((t0 + timedelta(minutes=40, seconds=5 * i), (1600, 1200), burst_seed, 0))
    # event 2: same day, evening dinner (after 6h gap)
    t1 = datetime(2024, 6, 14, 19, 30, 0)
    for i in range(5):
        spec.append((t1 + timedelta(minutes=4 * i), (1500, 1000), 200 + i, 0))
    # event 3: next day, one blurry
    t2 = datetime(2024, 6, 15, 11, 0, 0)
    for i in range(4):
        spec.append((t2 + timedelta(minutes=9 * i), (1200, 1200), 300 + i, 6.0 if i == 2 else 0))
    paths = []
    for n, (when, (w, h), seed, blur) in enumerate(spec):
        p = d / f"IMG_{n:03d}.jpg"
        make_photo(p, w, h, when, seed, blur)
        paths.append(p)
    # a photo with no EXIF at all, named with a date
    p = d / "IMG_20240615_150000.jpg"
    make_photo(p, 1200, 800, None, 777)
    paths.append(p)
    # real face photo
    if (HERE / "face_sample.jpg").exists():      # not committed (image licence) – drop any portrait here to enable face tests
        shutil.copy(HERE / "face_sample.jpg", d / "face.jpg")
    return d


@pytest.fixture(autouse=True)
def _private_config(tmp_path, monkeypatch):
    """Never touch the real photographer profile / config folder while testing."""
    monkeypatch.setenv("ALB_CONFIG", str(tmp_path / "config"))
    monkeypatch.setenv("ALB_PROJECTS", str(tmp_path / "projects"))
