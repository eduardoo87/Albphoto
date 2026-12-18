"""Photographer profile - stored ONLY on this computer (a JSON file + the logo image in the app's config folder).

Nothing here is ever sent anywhere. Every field is optional; leaving them empty never blocks the app."""
from __future__ import annotations

import base64
import binascii
import io
import json
import os
from pathlib import Path

from PIL import Image

# languages the exported album-info PDF can be written in (the app itself stays English)
LANGUAGES = {"en": "English", "ro": "Română", "de": "Deutsch", "fr": "Français", "es": "Español", "it": "Italiano",
             "pt": "Português", "nl": "Nederlands"}
TEXT_FIELDS = ("name", "website", "email", "facebook", "instagram", "phone")
MAX_LEN = 200
LOGO_MAX_PX = 600


def config_dir() -> Path:
    d = Path(os.environ.get("ALB_CONFIG") or (Path.home() / ".albphoto"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _file() -> Path:
    return config_dir() / "profile.json"


def logo_path() -> Path | None:
    p = config_dir() / "logo.png"
    return p if p.exists() else None


def _defaults() -> dict:
    return {**{k: "" for k in TEXT_FIELDS}, "language": "en", "onboarded": False}


def load() -> dict:
    prof = _defaults()
    try:
        data = json.loads(_file().read_text())
        for k in (*TEXT_FIELDS, "language", "onboarded"):
            if k in data:
                prof[k] = data[k]
    except Exception:
        pass
    if prof["language"] not in LANGUAGES:
        prof["language"] = "en"
    return prof


def logo_data_url(max_px: int = 160) -> str | None:
    """Small PNG data-URL for the toolbar / form preview."""
    p = logo_path()
    if not p:
        return None
    try:
        with Image.open(p) as src:          # close the file promptly: Windows cannot delete a file that is still open
            im = src.convert("RGBA")
        im.thumbnail((max_px, max_px), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "PNG", optimize=True)
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return None


def public() -> dict:
    return {**load(), "logo": logo_data_url(), "languages": LANGUAGES, "config_dir": str(config_dir())}


def _decode_image(data_url: str) -> Image.Image:
    b64 = data_url.split(",", 1)[1] if data_url.startswith("data:") else data_url
    try:
        raw = base64.b64decode(b64, validate=False)
        im = Image.open(io.BytesIO(raw))
        im.load()
    except (binascii.Error, OSError, ValueError) as e:
        raise ValueError(f"That file is not a usable image ({e})") from e
    return im


def save(patch: dict) -> dict:
    prof = load()
    for k in TEXT_FIELDS:
        if k in patch:
            prof[k] = str(patch[k] or "").strip()[:MAX_LEN]
    if "language" in patch and patch["language"] in LANGUAGES:
        prof["language"] = patch["language"]
    if patch.get("remove_logo"):
        p = logo_path()
        if p:
            p.unlink()
    if patch.get("logo"):
        im = _decode_image(patch["logo"]).convert("RGBA")
        im.thumbnail((LOGO_MAX_PX, LOGO_MAX_PX), Image.LANCZOS)
        im.save(config_dir() / "logo.png", "PNG", optimize=True)
    if "onboarded" in patch:
        prof["onboarded"] = bool(patch["onboarded"])
    tmp = _file().with_suffix(".tmp")
    tmp.write_text(json.dumps(prof, indent=1, ensure_ascii=False))
    tmp.replace(_file())
    return public()
