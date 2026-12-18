"""Capture-time / GPS / camera metadata, with graceful fallbacks when EXIF is missing."""
from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path

from PIL import Image

try:  # HEIC / HEIF support is optional
    import pillow_heif

    pillow_heif.register_heif_opener()
except Exception:  # pragma: no cover
    pass

EXIF_IFD = 0x8769
GPS_IFD = 0x8825
_FNAME_RE = re.compile(
    r"(?<!\d)((?:19|20)\d{2})[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])"
    r"(?:[-_. T]?([01]\d|2[0-3])[-_.:]?([0-5]\d)[-_.:]?([0-5]\d))?(?!\d)"
)


def _parse_dt(value: str | bytes | None, sub: str | None = None) -> datetime | None:
    if not value:
        return None
    if isinstance(value, bytes):
        value = value.decode(errors="ignore")
    value = value.strip().strip("\x00")
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y:%m:%d %H:%M"):
        try:
            dt = datetime.strptime(value, fmt)
            break
        except ValueError:
            dt = None
    if dt is None or dt.year < 1990:
        return None
    if sub:
        digits = re.sub(r"\D", "", str(sub))[:6]
        if digits:
            dt = dt.replace(microsecond=int(digits.ljust(6, "0")))
    return dt


def _gps_to_deg(vals, ref) -> float | None:
    try:
        d, m, s = (float(v) for v in vals)
        deg = d + m / 60 + s / 3600
        return -deg if str(ref).upper() in ("S", "W") else deg
    except Exception:
        return None


def time_from_filename(name: str) -> datetime | None:
    m = _FNAME_RE.search(name)
    if not m:
        return None
    y, mo, d, hh, mi, ss = m.groups()
    try:
        return datetime(int(y), int(mo), int(d), int(hh or 12), int(mi or 0), int(ss or 0))
    except ValueError:
        return None


def read_metadata(path: str | os.PathLike, img: Image.Image | None = None) -> dict:
    """Returns {taken_at, time_source, gps, camera, orientation, tz_offset}. taken_at is naive local ISO text."""
    path = Path(path)
    own = img is None
    if own:
        img = Image.open(path)
    try:
        exif = img.getexif()
        ifd = {}
        gps = None
        try:
            ifd = exif.get_ifd(EXIF_IFD) or {}
        except Exception:
            ifd = {}
        dt = _parse_dt(ifd.get(36867), ifd.get(37521))  # DateTimeOriginal + SubSecTimeOriginal
        source = "exif"
        if dt is None:
            dt = _parse_dt(ifd.get(36868), ifd.get(37522))  # DateTimeDigitized
        if dt is None:
            dt = _parse_dt(exif.get(306))  # DateTime (modified; weakest EXIF source)
        if dt is None:
            dt = time_from_filename(path.name)
            source = "filename"
        if dt is None:
            dt = datetime.fromtimestamp(path.stat().st_mtime)
            source = "file"
        try:
            g = exif.get_ifd(GPS_IFD)
            if g and 2 in g and 4 in g:
                lat = _gps_to_deg(g[2], g.get(1, "N"))
                lon = _gps_to_deg(g[4], g.get(3, "E"))
                if lat is not None and lon is not None and not (lat == 0 and lon == 0):
                    gps = {"lat": round(lat, 6), "lon": round(lon, 6)}
        except Exception:
            gps = None
        make = str(exif.get(271, "") or "").strip().strip("\x00")
        model = str(exif.get(272, "") or "").strip().strip("\x00")
        camera = (model if model.startswith(make) else f"{make} {model}").strip() or None
        return {
            "taken_at": dt.isoformat(timespec="milliseconds") if dt.microsecond else dt.isoformat(),
            "time_source": source,
            "gps": gps,
            "camera": camera,
            "orientation": int(exif.get(274, 1) or 1),
            "tz_offset": (str(ifd.get(36881)) if ifd.get(36881) else None),
        }
    finally:
        if own:
            img.close()
