"""App settings (small JSON next to the photographer profile). Today: where project files live."""
from __future__ import annotations

import json
import os
from pathlib import Path

from .profile import config_dir

# folders that a cloud service mirrors; project files are small but live-synced autosaves can conflict between computers
SYNC_MARKERS = {"onedrive": "OneDrive", "icloud": "iCloud Drive", "mobile documents": "iCloud Drive", "dropbox": "Dropbox",
                "google drive": "Google Drive", "googledrive": "Google Drive", "box sync": "Box", "pcloud": "pCloud", "megasync": "MEGA"}


def _file() -> Path:
    return config_dir() / "settings.json"


def load() -> dict:
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save(patch: dict) -> dict:
    cur = {**load(), **patch}
    cur = {k: v for k, v in cur.items() if v is not None}
    tmp = _file().with_suffix(".tmp")
    tmp.write_text(json.dumps(cur, indent=2), encoding="utf-8")
    tmp.replace(_file())
    return cur


def synced_service(path: str | os.PathLike) -> str | None:
    low = str(path).replace("\\", "/").lower()
    for marker, name in SYNC_MARKERS.items():
        if marker in low:
            return name
    return None
