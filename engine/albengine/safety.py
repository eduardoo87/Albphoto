"""Fold / cut / trim safety: which faces are split or endangered by a fold, gutter, cut line or trim edge,
plus resolution and quality warnings for a page. All geometry in millimetres, trim-box origin top-left."""
from __future__ import annotations

from .sizes import IN


def page_lines(page: dict) -> list[dict]:
    W, H = page["width_mm"], page["height_mm"]
    lines = []
    for f in page.get("folds", []):
        lines.append({"kind": f.get("kind", "fold"), "orient": f["orient"], "pos": f["pos_mm"],
                      "band": f.get("safety_mm", 8.0), "label": f.get("label") or f.get("kind", "fold")})
    ts = page.get("trim_safety_mm", 3.0)
    lines += [
        {"kind": "trim", "orient": "v", "pos": 0.0, "band": ts, "inside": +1, "label": "left trim edge"},
        {"kind": "trim", "orient": "v", "pos": W, "band": ts, "inside": -1, "label": "right trim edge"},
        {"kind": "trim", "orient": "h", "pos": 0.0, "band": ts, "inside": +1, "label": "top trim edge"},
        {"kind": "trim", "orient": "h", "pos": H, "band": ts, "inside": -1, "label": "bottom trim edge"},
    ]
    return lines


def box_conflict(box: tuple[float, float, float, float], line: dict) -> tuple[str, float] | None:
    """box = (x0,y0,x1,y1) mm. Returns (severity, distance_mm) or None."""
    a, b = (box[0], box[2]) if line["orient"] == "v" else (box[1], box[3])
    pos, band = line["pos"], line["band"]
    if line["kind"] == "trim":
        if line["inside"] > 0:      # page content lies at coordinates > pos
            if a < pos:
                return ("critical", 0.0)
            if a < pos + band:
                return ("warning", a - pos)
        else:
            if b > pos:
                return ("critical", 0.0)
            if b > pos - band:
                return ("warning", pos - b)
        return None
    if a < pos < b:
        return ("critical", 0.0)
    if a < pos + band and b > pos - band:
        return ("warning", min(abs(a - pos), abs(b - pos)))
    return None


def cell_mapping(cell: dict, photo: dict) -> tuple[float, float, float, float]:
    """Where the full normalised image [0,1]^2 lands on the page: (ox, oy, sx, sy) in mm."""
    if cell.get("fit") == "contain":
        s = min(cell["w"] / photo["w"], cell["h"] / photo["h"])
        iw, ih = photo["w"] * s, photo["h"] * s
        return cell["x"] + (cell["w"] - iw) / 2, cell["y"] + (cell["h"] - ih) / 2, iw, ih
    c = cell["crop"]
    sx, sy = cell["w"] / c["w"], cell["h"] / c["h"]
    return cell["x"] - c["x"] * sx, cell["y"] - c["y"] * sy, sx, sy


def visible_crop(cell: dict) -> tuple[float, float, float, float]:
    if cell.get("fit") == "contain":
        return 0.0, 0.0, 1.0, 1.0
    c = cell["crop"]
    return c["x"], c["y"], c["x"] + c["w"], c["y"] + c["h"]


def face_box_mm(cell: dict, photo: dict, face: dict) -> tuple[tuple[float, float, float, float], float]:
    """Visible part of the face in page mm, and the visible fraction (0..1)."""
    ox, oy, sx, sy = cell_mapping(cell, photo)
    vx0, vy0, vx1, vy1 = visible_crop(cell)
    fx0, fy0, fx1, fy1 = face["x"], face["y"], face["x"] + face["w"], face["y"] + face["h"]
    ix0, iy0, ix1, iy1 = max(fx0, vx0), max(fy0, vy0), min(fx1, vx1), min(fy1, vy1)
    if ix1 <= ix0 or iy1 <= iy0:
        return (0, 0, 0, 0), 0.0
    frac = ((ix1 - ix0) * (iy1 - iy0)) / max(1e-9, face["w"] * face["h"])
    return (ox + ix0 * sx, oy + iy0 * sy, ox + ix1 * sx, oy + iy1 * sy), frac


def effective_dpi(cell: dict, photo: dict) -> float:
    if cell.get("fit") == "contain":
        s = min(cell["w"] / photo["w"], cell["h"] / photo["h"])
        return IN / s if s > 0 else 0
    c = cell["crop"]
    return (c["w"] * photo["w"]) / (cell["w"] / IN)


def analyze_page(page: dict, photos_by_id: dict[str, dict], min_dpi: float = 150.0, warn_dpi: float = 240.0,
                 min_face_area: float = 0.0015) -> list[dict]:
    issues: list[dict] = []
    lines = page_lines(page)

    def add(sev, code, idx, pid, msg, box=None, fix=None, dist=None):
        issues.append({"severity": sev, "code": code, "cell": idx, "photo_id": pid, "message": msg,
                       "box_mm": [round(v, 2) for v in box] if box else None, "fix": fix,
                       "distance_mm": None if dist is None else round(dist, 2)})

    for idx, cell in enumerate(page.get("cells", [])):
        photo = photos_by_id.get(cell["photo_id"])
        if photo is None:
            add("critical", "missing_photo", idx, cell["photo_id"], "Photo is missing from the project")
            continue
        name = photo["name"]
        for fi, face in enumerate(photo.get("faces", [])):
            if face["w"] * face["h"] < min_face_area:
                continue
            box, frac = face_box_mm(cell, photo, face)
            if frac < 0.999:
                sev = "critical" if frac < 0.75 else "warning"
                add(sev, "face_cropped", idx, photo["id"],
                    f"{name}: a face is {'mostly cut off' if frac < 0.75 else 'partly cropped'} by this crop ({frac:.0%} visible)",
                    box if frac > 0 else None, "pan_crop")
            if frac <= 0:
                continue
            for line in lines:
                hit = box_conflict(box, line)
                if not hit:
                    continue
                sev, dist = hit
                what = {"fold": "fold", "cut": "cut line", "trim": "trim edge"}.get(line["kind"], line["kind"])
                if sev == "critical":
                    msg = f"{name}: a face is {'cut by the ' + what if line['kind'] != 'trim' else 'cropped by the ' + line['label']}"
                else:
                    msg = f"{name}: a face is only {dist:.1f} mm from the {what if line['kind'] != 'trim' else line['label']}"
                add(sev, f"face_{line['kind']}", idx, photo["id"], msg, box, "pan_crop", dist)
        dpi = effective_dpi(cell, photo)
        if dpi < min_dpi:
            add("critical", "low_res", idx, photo["id"],
                f"{name}: only {dpi:.0f} dpi at this size (min {min_dpi:.0f}) – will look pixelated", None, "shrink", dpi)
        elif dpi < warn_dpi:
            add("warning", "low_res", idx, photo["id"], f"{name}: {dpi:.0f} dpi at this size (ideal ≥ {warn_dpi:.0f})",
                None, None, dpi)
        if photo.get("blurry"):
            add("warning", "blurry", idx, photo["id"], f"{name}: looks soft / out of focus", None, "swap")
        if photo.get("eyes_closed"):
            add("warning", "eyes_closed", idx, photo["id"], f"{name}: someone has their eyes closed", None, "swap")
        if photo.get("exposure") in ("dark", "bright"):
            add("info", "exposure", idx, photo["id"], f"{name}: looks {'under' if photo['exposure'] == 'dark' else 'over'}exposed")
        for f in page.get("folds", []):
            if f["orient"] == "v" and cell["x"] < f["pos_mm"] < cell["x"] + cell["w"]:
                add("info", "crosses_fold", idx, photo["id"], f"{name} spans the fold – a strip near the fold may be lost in the binding")
            if f["orient"] == "h" and cell["y"] < f["pos_mm"] < cell["y"] + cell["h"]:
                add("info", "crosses_fold", idx, photo["id"], f"{name} spans the fold")
    order = {"critical": 0, "warning": 1, "info": 2}
    issues.sort(key=lambda i: order[i["severity"]])
    return issues


def summarize(issues: list[dict]) -> dict:
    return {s: sum(1 for i in issues if i["severity"] == s) for s in ("critical", "warning", "info")}
