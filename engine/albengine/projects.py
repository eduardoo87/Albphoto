"""Project library: the list of albums shown on the landing page. Projects are plain ``.albphoto`` JSON files."""
from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

from .arrange import DEFAULT_SETTINGS

EXT = ".albphoto"


def projects_dir() -> Path:
    d = Path(os.environ.get("ALB_PROJECTS") or (Path.home() / "Albphoto Projects"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _recent_file() -> Path:
    return projects_dir() / ".recent.json"


def _recents() -> list[str]:
    try:
        return json.loads(_recent_file().read_text())
    except Exception:
        return []


def touch_recent(path: str | Path) -> None:
    path = str(Path(path).resolve())
    if Path(path).parent.resolve() == projects_dir().resolve():
        return                      # library folder is always listed
    items = [p for p in _recents() if p != path][:49]
    _recent_file().write_text(json.dumps([path] + items))


def _summary(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text())
    except Exception:
        return None
    pages = data.get("pages", [])
    photos = data.get("photos", [])
    cover = None
    for pg in pages:
        if pg.get("cells"):
            cover = pg["cells"][0]["photo_id"]
            break
    if cover is None and photos:
        cover = photos[0]["id"]
    st = path.stat()
    return {"path": str(path), "name": data.get("name") or path.stem, "photos": len(photos), "pages": len(pages),
            "mode": (data.get("settings") or {}).get("mode"), "modified": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
            "cover": cover, "in_library": path.parent.resolve() == projects_dir().resolve()}


def list_projects() -> list[dict]:
    paths = {p.resolve() for p in projects_dir().glob(f"*{EXT}")}
    paths |= {Path(p) for p in _recents() if Path(p).exists()}
    out = [s for s in (_summary(p) for p in paths) if s]
    out.sort(key=lambda s: s["modified"], reverse=True)
    return out


def _unique(name: str) -> Path:
    stem = re.sub(r"[^\w .\-]+", "_", name).strip(" ._") or "Untitled album"
    p = projects_dir() / f"{stem}{EXT}"
    n = 2
    while p.exists():
        p = projects_dir() / f"{stem} {n}{EXT}"
        n += 1
    return p


def blank(name: str) -> dict:
    return {"name": name, "photos": [], "events": [], "pages": [], "settings": dict(DEFAULT_SETTINGS),
            "customer": "", "notes": "", "created": datetime.now().isoformat(timespec="seconds")}


def create(name: str) -> tuple[Path, dict]:
    name = (name or "Untitled album").strip()[:120] or "Untitled album"
    path = _unique(name)
    proj = blank(name)
    proj["path"] = str(path)
    path.write_text(json.dumps(proj, indent=1))
    return path, proj


def _check(path: str) -> Path:
    p = Path(path).expanduser()
    if p.suffix != EXT or not p.is_file():
        raise FileNotFoundError("not a project file")
    return p


def rename(path: str, name: str) -> dict:
    p = _check(path)
    data = json.loads(p.read_text())
    data["name"] = name.strip()[:120] or data.get("name", "Untitled album")
    p.write_text(json.dumps(data, indent=1))
    return _summary(p)


def duplicate(path: str) -> dict:
    p = _check(path)
    data = json.loads(p.read_text())
    data["name"] = f"{data.get('name', p.stem)} copy"
    q = _unique(data["name"])
    data["path"] = str(q)
    data["created"] = datetime.now().isoformat(timespec="seconds")
    q.write_text(json.dumps(data, indent=1))
    return _summary(q)


def delete(path: str) -> None:
    """Removes the project file only; the photos on disk are never touched."""
    p = _check(path)
    trash = projects_dir() / ".trash"
    trash.mkdir(exist_ok=True)
    shutil.move(str(p), str(trash / f"{datetime.now():%Y%m%d-%H%M%S}-{p.name}"))   # recoverable
    _recent_file().write_text(json.dumps([r for r in _recents() if r != str(p.resolve())]))
