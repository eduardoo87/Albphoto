"""Print / paper / photobook size catalogue and print maths. Everything internal is millimetres."""
from __future__ import annotations

IN = 25.4


def _i(w: float, h: float) -> tuple[float, float]:
    return round(w * IN, 2), round(h * IN, 2)


def _entry(id_: str, label: str, group: str, w: float, h: float) -> dict:
    return {"id": id_, "label": label, "group": group, "w_mm": w, "h_mm": h}


def _build() -> list[dict]:
    out: list[dict] = []
    for w, h in [(3.5, 5), (4, 6), (5, 7), (6, 8), (8, 10), (8, 12), (10, 13), (11, 14), (12, 16), (16, 20), (20, 24)]:
        mw, mh = _i(w, h)
        out.append(_entry(f"in-{w:g}x{h:g}", f'{w:g}×{h:g}"', "Photo prints (inch)", mw, mh))
    for w, h in [(9, 13), (10, 15), (13, 18), (15, 21), (20, 30), (30, 40), (30, 45), (40, 60)]:
        out.append(_entry(f"cm-{w}x{h}", f"{w}×{h} cm", "Photo prints (metric)", w * 10.0, h * 10.0))
    # Large format / wall art – the sizes photographers sell most (metric cm, plus the usual US/UK inch sizes)
    for w, h in [(20, 20), (30, 30), (40, 40), (50, 50), (60, 60), (80, 80), (100, 100),
                 (30, 60), (30, 90), (40, 50), (40, 80), (45, 60), (50, 70), (50, 75), (50, 100), (60, 80), (60, 90),
                 (60, 120), (70, 100), (75, 100), (80, 120), (90, 120), (100, 150), (120, 180)]:
        out.append(_entry(f"cm-{w}x{h}", f"{w}×{h} cm", "Large format (cm)", w * 10.0, h * 10.0))
    for w, h in [(16, 24), (18, 24), (20, 30), (24, 30), (24, 36), (30, 40), (30, 45), (36, 48)]:
        mw, mh = _i(w, h)
        out.append(_entry(f"in-{w}x{h}", f'{w}×{h}"', "Large format (inch)", mw, mh))
    for w, h in [(10, 30), (12, 36), (12, 48)]:
        mw, mh = _i(w, h)
        out.append(_entry(f"in-{w}x{h}", f'Panorama {w}×{h}"', "Large format (inch)", mw, mh))
    # drop duplicates that already exist in the standard groups (e.g. cm-30x40, cm-40x60, in-16x20)
    seen, uniq = set(), []
    for e in out:
        key = (e["id"])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(e)
    out = uniq
    out += [
        _entry("A6", "A6", "Paper", 105, 148),
        _entry("A5", "A5", "Paper", 148, 210),
        _entry("A4", "A4", "Paper", 210, 297),
        _entry("A3", "A3", "Paper", 297, 420),
        _entry("A2", "A2", "Paper", 420, 594),
        _entry("A1", "A1", "Paper", 594, 841),
        _entry("A0", "A0", "Paper", 841, 1189),
        _entry("B2", "B2", "Paper", 500, 707),
        _entry("B1", "B1", "Paper", 707, 1000),
        _entry("letter", "US Letter", "Paper", *_i(8.5, 11)),
        _entry("legal", "US Legal", "Paper", *_i(8.5, 14)),
        _entry("tabloid", "Tabloid 11×17", "Paper", *_i(11, 17)),
    ]
    for s in (6, 8, 10, 12, 14):
        mw, mh = _i(s, s)
        out.append(_entry(f"book-sq-{s}", f'Photobook square {s}×{s}"', "Photobook page", mw, mh))
    for w, h in [(8, 10), (8.5, 11), (11, 8.5), (7, 9)]:
        mw, mh = _i(w, h)
        out.append(_entry(f"book-{w:g}x{h:g}", f'Photobook {w:g}×{h:g}"', "Photobook page", mw, mh))
    out.append(_entry("book-a4", "Photobook A4", "Photobook page", 210, 297))
    out.append(_entry("book-a5", "Photobook A5", "Photobook page", 148, 210))
    return out


SIZES: list[dict] = _build()
_BY_ID = {s["id"]: s for s in SIZES}


def get_size(size_id: str) -> dict:
    if size_id not in _BY_ID:
        raise KeyError(f"unknown size {size_id!r}")
    return _BY_ID[size_id]


def oriented(w_mm: float, h_mm: float, orientation: str) -> tuple[float, float]:
    """Catalogue sizes are stored portrait (w<=h unless explicitly landscape). Orientation swaps as needed."""
    lo, hi = sorted((w_mm, h_mm))
    if orientation == "landscape":
        return hi, lo
    if orientation == "portrait":
        return lo, hi
    return w_mm, h_mm


def mm_to_px(mm: float, dpi: float) -> int:
    return max(1, round(mm / IN * dpi))


def px_to_dpi(px: float, mm: float) -> float:
    return px / (mm / IN)


def suggest_sizes(photo_w: int, photo_h: int, candidates: list[str] | None = None, min_dpi: float = 200.0) -> list[dict]:
    """Rank print sizes for one photo: little cropping, enough resolution, bigger is better."""
    ap = photo_w / photo_h
    out = []
    for s in SIZES:
        if s["group"] not in ("Photo prints (inch)", "Photo prints (metric)", "Paper", "Large format (cm)", "Large format (inch)"):
            continue
        if candidates is not None and s["id"] not in candidates:
            continue
        lo, hi = sorted((s["w_mm"], s["h_mm"]))
        w_mm, h_mm = (hi, lo) if ap >= 1 else (lo, hi)
        ac = w_mm / h_mm
        crop_loss = 1 - min(ap, ac) / max(ap, ac)
        dpi = min(photo_w / (w_mm / IN), photo_h / (h_mm / IN))
        area = (w_mm * h_mm) / 1e4
        ok = dpi >= min_dpi
        # score: resolution ok is mandatory-ish, crop loss hurts, size mildly helps.
        # below the dpi floor the score only improves as the print gets *smaller* (higher effective dpi)
        score = (min(area, 6) * 0.25 if ok else -10 + dpi / min_dpi * 8) - crop_loss * 4
        out.append({
            "size_id": s["id"], "label": s["label"], "w_mm": w_mm, "h_mm": h_mm,
            "orientation": "landscape" if ap >= 1 else "portrait",
            "crop_loss": round(crop_loss, 3), "effective_dpi": round(dpi, 1),
            "dpi_ok": ok, "score": round(score, 3),
        })
    out.sort(key=lambda d: -d["score"])
    return out
