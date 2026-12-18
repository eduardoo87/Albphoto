"""Automatic, face-aware, fold-aware collage layout.

Search space: guillotine layouts (nested side-by-side / stacked splits) that keep the photos in
chronological reading order. Each candidate is scored on cropping loss, faces cut by the crop, faces on
folds / trim edges, size balance (hero photos bigger), tiny cells and low resolution. The best few
candidates are polished with an exact, per-cell crop search that slides every crop away from fold lines."""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

from .safety import page_lines, box_conflict
from .sizes import IN

CROP_W, FACE_CUT, LINE_CRIT, LINE_WARN = 3.0, 14.0, 9.0, 1.2
BAL_W, TINY_W, LOWRES_W, CROSS_FOLD_W = 2.0, 4.0, 2.0, 8.0
MIN_FACE_AREA = 0.0015


@dataclass
class Item:
    id: str
    w: int
    h: int
    faces: list           # (x, y, w, h, weight) normalised
    weight: float = 1.0

    @property
    def ar(self) -> float:
        return self.w / self.h


def make_items(photos: list[dict], weights: dict[str, float] | None = None) -> list[Item]:
    items = []
    for p in photos:
        faces = []
        for f in p.get("faces", []):
            a = f["w"] * f["h"]
            if a < MIN_FACE_AREA:
                continue
            faces.append((f["x"], f["y"], f["w"], f["h"], max(0.25, min(1.0, math.sqrt(a / 0.01)))))
        items.append(Item(p["id"], p["w"], p["h"], faces, (weights or {}).get(p["id"], 1.0)))
    return items


# ---------------------------------------------------------------- crops

def crop_size(ap: float, ac: float) -> tuple[float, float]:
    """Normalised size of the largest crop with cell aspect ``ac`` inside a photo of aspect ``ap``."""
    if ac < ap:
        return ac / ap, 1.0
    return 1.0, ap / ac


def _face_center(faces):
    tw = sum(f[4] * f[2] * f[3] for f in faces) or 1e-9
    cx = sum((f[0] + f[2] / 2) * f[4] * f[2] * f[3] for f in faces) / tw
    cy = sum((f[1] + f[3] / 2) * f[4] * f[2] * f[3] for f in faces) / tw
    return cx, cy


def quick_crop(item: Item, ac: float) -> tuple[float, float, float, float]:
    cw, ch = crop_size(item.ar, ac)
    if item.faces:
        fcx, fcy = _face_center(item.faces)
        x = fcx - cw / 2
        y = fcy + 0.1 * ch - ch / 2     # leave a little headroom: faces sit ~40% from the top
    else:
        x, y = (1 - cw) / 2, (1 - ch) / 2 - 0.04 * (1 - ch)   # slight top bias (heads, skies)
    return max(0.0, min(1 - cw, x)), max(0.0, min(1 - ch, y)), cw, ch


def _visible(face, crop) -> float:
    fx, fy, fw, fh = face[:4]
    cx, cy, cw, ch = crop
    ix = max(0.0, min(fx + fw, cx + cw) - max(fx, cx))
    iy = max(0.0, min(fy + fh, cy + ch) - max(fy, cy))
    return (ix * iy) / (fw * fh)


def _face_cost(item: Item, crop, rect, lines) -> float:
    """Cost of faces being cut by the crop, or sitting on fold/trim lines. rect = (x,y,w,h) mm of the cell."""
    if not item.faces:
        return 0.0
    cx, cy, cw, ch = crop
    x, y, w, h = rect
    cost = 0.0
    for f in item.faces:
        vis = _visible(f, crop)
        cost += FACE_CUT * f[4] * max(0.0, 1 - vis) ** 1.5
        if vis <= 0:
            continue
        fx0, fy0 = max(f[0], cx), max(f[1], cy)
        fx1, fy1 = min(f[0] + f[2], cx + cw), min(f[1] + f[3], cy + ch)
        box = (x + (fx0 - cx) / cw * w, y + (fy0 - cy) / ch * h, x + (fx1 - cx) / cw * w, y + (fy1 - cy) / ch * h)
        for ln in lines:
            hit = box_conflict(box, ln)
            if hit:
                cost += (LINE_CRIT if hit[0] == "critical" else LINE_WARN) * f[4]
    return cost


def best_crop(item: Item, rect, lines, samples: int = 31) -> tuple[tuple[float, float, float, float], float]:
    """Exact crop search along the free axis. Returns (crop, face-cost)."""
    x, y, w, h = rect
    cw, ch = crop_size(item.ar, w / h)
    base = quick_crop(item, w / h)
    free_x, free_y = 1 - cw, 1 - ch
    if free_x < 1e-6 and free_y < 1e-6:
        c = (0.0, 0.0, cw, ch)
        return c, _face_cost(item, c, rect, lines)
    cands = []
    if free_x >= 1e-6:
        pos = [free_x * i / (samples - 1) for i in range(samples)]
        for f in item.faces:
            pos += [f[0] - 0.02, f[0] + f[2] + 0.02 - cw]
        cands = [(max(0.0, min(free_x, p)), base[1], cw, ch) for p in pos]
        pref = base[0]
        span = free_x
        idx = 0
    else:
        pos = [free_y * i / (samples - 1) for i in range(samples)]
        for f in item.faces:
            pos += [f[1] - 0.03, f[1] + f[3] + 0.03 - ch]
        cands = [(base[0], max(0.0, min(free_y, p)), cw, ch) for p in pos]
        pref = base[1]
        span = free_y
        idx = 1
    best, best_cost = base, float("inf")
    for c in cands:
        cost = _face_cost(item, c, rect, lines) + 0.4 * abs(c[idx] - pref) / max(span, 1e-6)
        if cost < best_cost - 1e-9:
            best, best_cost = c, cost
    return best, _face_cost(item, best, rect, lines)


# ---------------------------------------------------------------- trees

def _node(op, l, r, al, ar_):
    if op == "H":
        a = al + ar_
    else:
        a = 1.0 / (1.0 / al + 1.0 / ar_)
    return (op, l, r, a)


def _enumerate(aspects: list[float]):
    memo: dict = {}

    def trees(i, j):
        if (i, j) in memo:
            return memo[(i, j)]
        if i == j:
            res = [(i, aspects[i])]
        else:
            res = []
            for k in range(i, j):
                for lt, la in trees(i, k):
                    for rt, ra in trees(k + 1, j):
                        for op in ("H", "V"):
                            n = _node(op, lt, rt, la, ra)
                            res.append((n, n[3]))
        memo[(i, j)] = res
        return res

    return trees(0, len(aspects) - 1)


def _random_trees(aspects: list[float], count: int, seed: int = 7):
    rng = random.Random(seed)

    def build(i, j):
        if i == j:
            return i, aspects[i]
        k = rng.randint(i, j - 1)
        lt, la = build(i, k)
        rt, ra = build(k + 1, j)
        n = _node(rng.choice("HV"), lt, rt, la, ra)
        return n, n[3]

    seen, out = set(), []
    for _ in range(count * 2):
        t, a = build(0, len(aspects) - 1)
        key = repr(t)
        if key not in seen:
            seen.add(key)
            out.append((t, a))
        if len(out) >= count:
            break
    return out


def _asp(node, aspects):
    return aspects[node] if isinstance(node, int) else node[3]


def _solve(node, x, y, w, h, gap, aspects, out):
    if isinstance(node, int):
        out.append((node, x, y, w, h))
        return
    op, l, r, _ = node
    al, ar_ = _asp(l, aspects), _asp(r, aspects)
    if op == "H":
        wl = (w - gap) * al / (al + ar_)
        _solve(l, x, y, wl, h, gap, aspects, out)
        _solve(r, x + wl + gap, y, w - wl - gap, h, gap, aspects, out)
    else:
        ht = (h - gap) * ar_ / (al + ar_)       # share of 1/a
        # heights proportional to 1/aspect: top share = (1/al)/((1/al)+(1/ar)) = ar/(al+ar)
        _solve(l, x, y, w, ht, gap, aspects, out)
        _solve(r, x, y + ht + gap, w, h - ht - gap, gap, aspects, out)


# ---------------------------------------------------------------- scoring

def _extra_cost(rects, items, page_wh, cfg, fold_xs) -> float:
    """Balance + tiny cells + low-res + photos straddling a fold."""
    total_area = sum(r[3] * r[4] for r in rects) or 1.0
    total_w = sum(items[r[0]].weight for r in rects)
    bal = 0.0
    tiny = 0.0
    low = 0.0
    cross = 0.0
    min_short = cfg.get("min_cell_frac", 0.16) * min(page_wh)
    for (i, x, y, w, h) in rects:
        it = items[i]
        bal += (w * h / total_area - it.weight / total_w) ** 2
        short = min(w, h)
        if short < min_short:
            tiny += (min_short - short) / min_short
        cw, _ = crop_size(it.ar, w / h)
        dpi = (cw * it.w) / (w / IN)
        md = cfg.get("min_dpi", 150.0)
        if dpi < md:
            low += 1 - dpi / md
        for fx in fold_xs:
            if x + 1e-6 < fx < x + w - 1e-6:
                cross += 1
    cross_w = CROSS_FOLD_W if not cfg.get("allow_cross_fold") else 0.3
    return BAL_W * bal * len(rects) + TINY_W * tiny + LOWRES_W * low + cross_w * cross


def _quick_cost(rects, items, lines) -> float:
    c = 0.0
    for (i, x, y, w, h) in rects:
        it = items[i]
        crop = quick_crop(it, w / h)
        lost = 1 - crop[2] * crop[3]
        c += CROP_W * it.weight * lost + _face_cost(it, crop, (x, y, w, h), lines)
    return c


def best_layout(items: list[Item], rect, gap: float, lines, page_wh, cfg, fold_xs=()):
    """rect = (x0, y0, x1, y1). Returns (cells, cost). Cells are dicts in page mm."""
    x0, y0, x1, y1 = rect
    w, h = x1 - x0, y1 - y0
    n = len(items)
    if n == 0:
        return [], 0.0
    aspects = [it.ar for it in items]
    if n == 1:
        cands = [(0, aspects[0])]
    elif n <= 5:
        cands = _enumerate(aspects)
    else:
        cands = _random_trees(aspects, cfg.get("max_trees", 700))

    scored = []
    for tree, _ in cands:
        rects: list = []
        _solve(tree, x0, y0, w, h, gap, aspects, rects)
        scored.append((_quick_cost(rects, items, lines) + _extra_cost(rects, items, page_wh, cfg, fold_xs), rects))
    scored.sort(key=lambda s: s[0])

    best_cells, best_cost = None, float("inf")
    for _, rects in scored[:10]:
        cost = _extra_cost(rects, items, page_wh, cfg, fold_xs)
        cells = []
        for (i, x, y, cw_, ch_) in rects:
            crop, fcost = best_crop(items[i], (x, y, cw_, ch_), lines)
            cost += CROP_W * items[i].weight * (1 - crop[2] * crop[3]) + fcost
            cells.append({"photo_id": items[i].id, "x": x, "y": y, "w": cw_, "h": ch_,
                          "crop": {"x": crop[0], "y": crop[1], "w": crop[2], "h": crop[3]}, "fit": "cover"})
        if cost < best_cost:
            best_cells, best_cost = cells, cost
    # reading order = chronological order of photos
    pos = {it.id: k for k, it in enumerate(items)}
    best_cells.sort(key=lambda c: (round(c["y"] / max(h, 1) * 4), c["x"]))
    return best_cells, best_cost


# ---------------------------------------------------------------- pages

def content_rect(page: dict) -> tuple[float, float, float, float]:
    W, H, b = page["width_mm"], page["height_mm"], page.get("bleed_mm", 0.0)
    if page.get("full_bleed"):
        return -b, -b, W + b, H + b
    m = page["margin"]
    return m["l"], m["t"], W - m["r"], H - m["b"]


def layout_page(page: dict, photos: list[dict], weights: dict[str, float] | None = None, cfg: dict | None = None) -> dict:
    """Fills page['cells'] (in place) and returns the page."""
    cfg = dict(cfg or {})
    cfg.setdefault("min_dpi", page.get("min_dpi", 150.0))
    cfg.setdefault("allow_cross_fold", page.get("allow_cross_fold", False))
    items = make_items(photos, weights)
    lines = page_lines(page)
    wh = (page["width_mm"], page["height_mm"])
    gap = page.get("gutter_mm", 4.0)
    x0, y0, x1, y1 = content_rect(page)
    vfolds = [f["pos_mm"] for f in page.get("folds", []) if f["orient"] == "v"]

    if page.get("kind") == "spread" and vfolds and len(items) == 1:
        # one photo: full-spread panorama, or confined to a single page if a face would sit on the fold
        fx, inner = vfolds[0], page.get("inner_margin_mm", 0.0) / 2
        options = [best_layout(items, (x0, y0, x1, y1), gap, lines, wh, cfg, vfolds),
                   (lambda r: (r[0], r[1] + 1.5))(best_layout(items, (x0, y0, fx - inner, y1), gap, lines, wh, cfg, vfolds)),
                   (lambda r: (r[0], r[1] + 1.5))(best_layout(items, (fx + inner, y0, x1, y1), gap, lines, wh, cfg, vfolds))]
        cells = min(options, key=lambda o: o[1])[0]
    elif page.get("kind") == "spread" and vfolds and len(items) >= 2:
        fx = vfolds[0]
        inner = page.get("inner_margin_mm", 0.0) / 2
        options = [best_layout(items, (x0, y0, x1, y1), gap, lines, wh, cfg, vfolds)]
        n = len(items)
        for k in sorted({max(1, n // 2), min(n - 1, (n + 1) // 2), max(1, n // 2 - 1), min(n - 1, n // 2 + 1)}):
            if k < 1 or k > n - 1:
                continue
            lc, lcost = best_layout(items[:k], (x0, y0, fx - inner, y1), gap, lines, wh, cfg, vfolds)
            rc, rcost = best_layout(items[k:], (fx + inner, y0, x1, y1), gap, lines, wh, cfg, vfolds)
            balance_pen = abs(k - n / 2) * 0.4          # prefer an even split between the two pages
            options.append((lc + rc, lcost + rcost + balance_pen))
        cells = min(options, key=lambda o: o[1])[0]
    else:
        cells, _ = best_layout(items, (x0, y0, x1, y1), gap, lines, wh, cfg, vfolds)
    page["cells"] = cells
    return page


def refine_crops(page: dict, photos_by_id: dict[str, dict]) -> int:
    """Re-pan every cover-cell's crop to keep faces visible and off fold/trim lines. Returns #cells changed."""
    lines = page_lines(page)
    changed = 0
    for cell in page["cells"]:
        if cell.get("fit") == "contain" or cell.get("locked_crop"):
            continue
        p = photos_by_id.get(cell["photo_id"])
        if not p:
            continue
        item = make_items([p])[0]
        old = cell["crop"]
        # keep user's zoom: only slide, never change size
        crop, _ = best_crop(item, (cell["x"], cell["y"], cell["w"], cell["h"]), lines)
        if abs(crop[0] - old["x"]) > 1e-4 or abs(crop[1] - old["y"]) > 1e-4:
            cell["crop"] = {"x": crop[0], "y": crop[1], "w": crop[2], "h": crop[3]}
            changed += 1
    return changed


def _page_cost(page, photos_by_id) -> float:
    from .safety import analyze_page
    w = {"critical": 10, "warning": 2, "info": 0}
    return sum(w[i["severity"]] for i in analyze_page(page, photos_by_id))


def autofix_page(page: dict, photos_by_id: dict[str, dict]) -> dict:
    """1) slide crops, 2) try swapping photos between cells, 3) report what is left."""
    log = []
    before = _page_cost(page, photos_by_id)
    n = refine_crops(page, photos_by_id)
    if n:
        log.append(f"re-panned {n} crop(s)")
    cur = _page_cost(page, photos_by_id)
    cells = page["cells"]
    improved = True
    while improved and cur > 0 and len(cells) > 1:
        improved = False
        for i in range(len(cells)):
            for j in range(i + 1, len(cells)):
                a, b = cells[i], cells[j]
                if a.get("fit") == "contain" or b.get("fit") == "contain":
                    continue
                a["photo_id"], b["photo_id"] = b["photo_id"], a["photo_id"]
                old_crops = (a["crop"], b["crop"])
                for c in (a, b):
                    p = photos_by_id[c["photo_id"]]
                    cw, ch = crop_size(p["w"] / p["h"], c["w"] / c["h"])
                    c["crop"] = {"x": (1 - cw) / 2, "y": (1 - ch) / 2, "w": cw, "h": ch}
                refine_crops(page, photos_by_id)
                new = _page_cost(page, photos_by_id)
                if new + 1e-9 < cur:
                    cur, improved = new, True
                    log.append(f"swapped photos in cells {i + 1} and {j + 1}")
                else:
                    a["photo_id"], b["photo_id"] = b["photo_id"], a["photo_id"]
                    a["crop"], b["crop"] = old_crops
    return {"before": before, "after": cur, "actions": log}
