"""Layout suggestions: many *different* ways to arrange the photos already on a page.

Auto-arrange picks the single lowest-cost layout. Here we generate a whole catalogue of layout families
(grids, justified rows / columns, hero + supporting photos, filmstrips, gallery mattes, tree "mosaics" and - for
spreads - across-the-spread and page-by-page splits), score every one with the same face / fold / crop /
resolution maths as the automatic layout, and return a varied, ranked shortlist. Nothing here changes the
page: the caller applies the chosen ``cells`` itself."""
from __future__ import annotations

import copy
import math
import time

from . import layout as L
from .safety import analyze_page, page_lines, summarize

Rect = tuple[float, float, float, float]          # x0, y0, x1, y1 in mm
Slots = list[tuple[int, Rect]]                    # (item index, rect)


# ------------------------------------------------------------------ geometry helpers

def _split(rect: Rect, count: int, axis: str, gap: float, weights: list[float] | None = None) -> list[Rect]:
    """Cut a rect into ``count`` strips. axis 'h' = side by side, 'v' = stacked. Optional proportional weights."""
    x0, y0, x1, y1 = rect
    if count <= 0:
        return []
    w = weights or [1.0] * count
    tot = sum(w) or 1.0
    span = (x1 - x0 if axis == "h" else y1 - y0) - gap * (count - 1)
    out, pos = [], x0 if axis == "h" else y0
    for k in range(count):
        size = span * w[k] / tot
        out.append((pos, y0, pos + size, y1) if axis == "h" else (x0, pos, x1, pos + size))
        pos += size + gap
    return out


def _grid(n: int, rect: Rect, gap: float, cols: int) -> list[Rect]:
    rows = math.ceil(n / cols)
    out: list[Rect] = []
    for r, rr in enumerate(_split(rect, rows, "v", gap)):
        k = cols if r < rows - 1 else n - cols * (rows - 1)
        out += _split(rr, k, "h", gap)
    return out


def _chunks(n: int, parts: int) -> list[tuple[int, int]]:
    q, r = divmod(n, parts)
    out, i = [], 0
    for c in range(parts):
        s = q + (1 if c < r else 0)
        out.append((i, i + s))
        i += s
    return out


def _rows(items: list[L.Item], rect: Rect, gap: float, parts: int) -> list[Rect]:
    """Justified rows: each row is as tall as its photos' shared aspect needs, so little is cropped."""
    chunks = _chunks(len(items), parts)
    heights = [1.0 / sum(items[i].ar for i in range(a, b)) for a, b in chunks]
    out: list[Rect] = []
    for (a, b), rr in zip(chunks, _split(rect, parts, "v", gap, heights)):
        out += _split(rr, b - a, "h", gap, [items[i].ar for i in range(a, b)])
    return out


def _cols(items: list[L.Item], rect: Rect, gap: float, parts: int) -> list[Rect]:
    chunks = _chunks(len(items), parts)
    widths = [1.0 / sum(1.0 / items[i].ar for i in range(a, b)) for a, b in chunks]
    out: list[Rect] = []
    for (a, b), cr in zip(chunks, _split(rect, parts, "h", gap, widths)):
        out += _split(cr, b - a, "v", gap, [1.0 / items[i].ar for i in range(a, b)])
    return out


def _best_cols(n: int, rect: Rect, gap: float, target_ar: float) -> int:
    best, best_d = 1, 1e9
    w, h = rect[2] - rect[0], rect[3] - rect[1]
    for cols in range(1, n + 1):
        rows = math.ceil(n / cols)
        if cols * rows - n >= cols:           # would leave a whole empty row
            continue
        ca = ((w - gap * (cols - 1)) / cols) / max(1e-6, (h - gap * (rows - 1)) / rows)
        d = abs(math.log(max(ca, 1e-6) / target_ar)) + 0.04 * (cols * rows - n)
        if d < best_d:
            best, best_d = cols, d
    return best


# ------------------------------------------------------------------ candidate generation

def _hero_pick(items: list[L.Item], scores: list[float], slot_ar: float) -> int:
    """Best photo for the hero slot: top score; near-ties (within 0.15) are decided by aspect fit with the slot."""
    top = max(scores)
    near = [i for i in range(len(items)) if scores[i] >= top - 0.15]
    return min(near, key=lambda i: abs(math.log(items[i].ar / slot_ar)))


def _hero_candidates(items, scores, rect: Rect, gap: float, tag: str):
    n = len(items)
    if n < 2:
        return
    x0, y0, x1, y1 = rect
    W, H = x1 - x0, y1 - y0
    guess = max(range(n), key=lambda i: scores[i])
    for side in ("left", "right", "top", "bottom"):
        horiz = side in ("left", "right")
        for fk, frac_mode in (("", "natural"), ("big", 0.70), ("half", 0.5)):
            if n == 2 and fk:
                continue
            if frac_mode == "natural":
                a = items[guess].ar
                frac = (a * H / W) if horiz else (W / a / H)
                frac = max(0.38, min(0.72, frac))
            else:
                frac = float(frac_mode)
            hs = ((W if horiz else H) - gap) * frac
            if side == "left":
                hero_r, rest_r = (x0, y0, x0 + hs, y1), (x0 + hs + gap, y0, x1, y1)
            elif side == "right":
                hero_r, rest_r = (x1 - hs, y0, x1, y1), (x0, y0, x1 - hs - gap, y1)
            elif side == "top":
                hero_r, rest_r = (x0, y0, x1, y0 + hs), (x0, y0 + hs + gap, x1, y1)
            else:
                hero_r, rest_r = (x0, y1 - hs, x1, y1), (x0, y0, x1, y1 - hs - gap)
            hero = _hero_pick(items, scores, (hero_r[2] - hero_r[0]) / (hero_r[3] - hero_r[1]))
            rest_idx = [i for i in range(n) if i != hero]
            modes = ["strip"] + (["grid"] if n - 1 >= 4 else [])
            for mode in modes:
                if mode == "strip":
                    rects = _split(rest_r, n - 1, "v" if horiz else "h", gap)
                else:
                    mean_ar = sum(items[i].ar for i in rest_idx) / len(rest_idx)
                    rects = _grid(n - 1, rest_r, gap, _best_cols(n - 1, rest_r, gap, mean_ar))
                slots = [(hero, hero_r)] + list(zip(rest_idx, rects))
                name = {"": "", "big": " · large", "half": " · half"}[fk]
                label = f"Hero {side}{name}" + (" + grid" if mode == "grid" else "")
                fam = f"hero-{side}"
                if fk == "big" and mode == "strip" and n - 1 >= 2 and side in ("top", "bottom", "left"):
                    label, fam = f"Hero {side} + filmstrip", "filmstrip"
                yield fam, f"{tag}{label}", slots


def _region_candidates(items, scores, rect: Rect, gap: float, tag: str = "", trees: bool = True,
                       lines=None, wh=None, cfg=None, fold_xs=()):
    n = len(items)
    x0, y0, x1, y1 = rect
    W, H = x1 - x0, y1 - y0
    if n == 0:
        return
    if n == 1:
        yield "full", f"{tag}Full", [(0, rect)]
        a = items[0].ar
        for pct, name in ((0.07, "Light mat"), (0.14, "Gallery mat"), (0.22, "Wide mat")):
            m = min(W, H) * pct
            inner = (x0 + m, y0 + m, x1 - m, y1 - m)
            yield "mat", f"{tag}{name}", [(0, inner)]
            iw, ih = inner[2] - inner[0], inner[3] - inner[1]      # same mat, photo uncropped at its own aspect
            fw, fh = (ih * a, ih) if iw / ih > a else (iw, iw / a)
            cx, cy = (inner[0] + inner[2]) / 2, (inner[1] + inner[3]) / 2
            yield "mat-nocrop", f"{tag}{name} · uncropped", [(0, (cx - fw / 2, cy - fh / 2, cx + fw / 2, cy + fh / 2))]
        m = min(W, H) * 0.08                                       # classic "print and sign" margin
        yield "mat-bottom", f"{tag}Signature margin", [(0, (x0 + m, y0 + m, x1 - m, y1 - m * 3.2))]
        return

    seen = set()
    for cols in range(1, n + 1):
        rows = math.ceil(n / cols)
        if cols * rows - n >= cols or (cols, rows) in seen:
            continue
        seen.add((cols, rows))
        label = "Side by side" if (n == 2 and cols == 2) else "Stacked" if (n == 2 and cols == 1) else f"Grid {cols}×{rows}"
        yield "grid", f"{tag}{label}", list(enumerate(_grid(n, rect, gap, cols)))
    for parts in range(1, min(n, 6) + 1):
        yield "rows", f"{tag}{'Justified rows (%d)' % parts if parts > 1 else 'Single row'}", list(enumerate(_rows(items, rect, gap, parts)))
        if parts > 1:
            yield "columns", f"{tag}Justified columns ({parts})", list(enumerate(_cols(items, rect, gap, parts)))
    yield "columns", f"{tag}Single column", list(enumerate(_cols(items, rect, gap, 1)))
    yield from _hero_candidates(items, scores, rect, gap, tag)
    if trees and lines is not None:
        for k, slots in enumerate(_top_trees(items, rect, gap, lines, wh, cfg, fold_xs, 3 if n <= 8 else 2)):
            yield "mosaic", f"{tag}Mosaic {'ABC'[k]}", slots


def _top_trees(items, rect, gap, lines, wh, cfg, fold_xs, k) -> list[Slots]:
    """The k best *distinct* guillotine layouts (same search as auto-arrange, but several are kept)."""
    x0, y0, x1, y1 = rect
    W, H = x1 - x0, y1 - y0
    aspects = [i.ar for i in items]
    cands = L._enumerate(aspects) if len(items) <= 5 else L._random_trees(aspects, cfg.get("max_trees", 300))
    scored = []
    for tree, _ in cands:
        rects: list = []
        L._solve(tree, x0, y0, W, H, gap, aspects, rects)
        scored.append((L._quick_cost(rects, items, lines) + L._extra_cost(rects, items, wh, cfg, fold_xs), rects))
    scored.sort(key=lambda s: s[0])
    out: list[Slots] = []
    sigs: list[dict] = []
    for _, rects in scored:
        sig = {i: ((x - x0 + w / 2) / W, (y - y0 + h / 2) / H, w / W, h / H) for (i, x, y, w, h) in rects}
        if any(sum(sum(abs(a - b) for a, b in zip(sig[i], s[i])) for i in sig) / len(sig) < 0.35 for s in sigs):
            continue
        sigs.append(sig)
        out.append([(i, (x, y, x + w, y + h)) for (i, x, y, w, h) in rects])
        if len(out) >= k:
            break
    return out


# ------------------------------------------------------------------ scoring + selection

def _score(slots: Slots, items, lines, wh, cfg, fold_xs):
    rects, cells, cost = [], [], 0.0
    for (i, (xa, ya, xb, yb)) in slots:
        w, h = xb - xa, yb - ya
        if w < 5 or h < 5:
            return None, 1e9
        it = items[i]
        rects.append((i, xa, ya, w, h))
        crop, fcost = L.best_crop(it, (xa, ya, w, h), lines, samples=21)
        cost += L.CROP_W * it.weight * (1 - crop[2] * crop[3]) + fcost
        cells.append({"photo_id": it.id, "x": xa, "y": ya, "w": w, "h": h,
                      "crop": {"x": crop[0], "y": crop[1], "w": crop[2], "h": crop[3]}, "fit": "cover"})
    cost += L._extra_cost(rects, items, wh, cfg, fold_xs)
    return cells, cost


def _signature(cells, pw, ph):
    return sorted((c["photo_id"], round(c["x"] / pw * 25), round(c["y"] / ph * 25),
                   round(c["w"] / pw * 25), round(c["h"] / ph * 25)) for c in cells)


def suggest_layouts(page: dict, photos: list[dict], weights: dict[str, float] | None = None,
                    limit: int = 12, offset: int = 0, budget_s: float = 8.0) -> dict:
    """{"suggestions": [{id, label, family, cells, cost, summary}], "total": N}, best and most varied first."""
    t0 = time.time()
    cfg = {"min_dpi": page.get("min_dpi", 150.0), "allow_cross_fold": page.get("allow_cross_fold", False), "max_trees": 300}
    items = L.make_items(photos, weights)
    n = len(items)
    if n == 0:
        return {"suggestions": [], "total": 0}
    by_id = {p["id"]: p for p in photos}
    scores = [it.weight + 0.15 * by_id[it.id].get("quality", 0.5) + (0.1 if it.faces else 0.0) for it in items]
    lines = page_lines(page)
    wh = (page["width_mm"], page["height_mm"])
    gap = page.get("gutter_mm", 4.0)
    full = L.content_rect(page)
    vfolds = [f["pos_mm"] for f in page.get("folds", []) if f["orient"] == "v"]
    pw, ph = wh

    def region(its, sc, rect, tag="", trees=True):
        return _region_candidates(its, sc, rect, gap, tag, trees, lines, wh, cfg, vfolds)

    raw: list[tuple[str, str, Slots]] = []
    if page.get("kind") == "spread" and vfolds:
        fx, inner = vfolds[0], page.get("inner_margin_mm", 0.0) / 2
        x0, y0, x1, y1 = full
        left_r, right_r = (x0, y0, fx - inner, y1), (fx + inner, y0, x1, y1)
        if n == 1:
            for fam, lab, sl in region(items, scores, full, "Spread · ", False):
                raw.append((f"span-{fam}", lab, sl))
            for name, rect in (("Left page", left_r), ("Right page", right_r)):
                for fam, lab, sl in region(items, scores, rect, f"{name} · ", False):
                    raw.append((f"{name}-{fam}", lab, sl))
        else:
            for fam, lab, sl in region(items, scores, full, "Across spread · "):
                raw.append((f"span-{fam}", lab, sl))
            for k in sorted({n // 2, (n + 1) // 2} - {0, n}):
                li, ri = list(range(k)), list(range(k, n))
                lc = list(region([items[i] for i in li], [scores[i] for i in li], left_r, "", False))
                rc = list(region([items[i] for i in ri], [scores[i] for i in ri], right_r, "", False))
                right_by_fam: dict[str, list] = {}
                for fam, lab, sl in rc:
                    right_by_fam.setdefault(fam, []).append(sl)
                for fam, lab, sl in lc:
                    for sl2 in right_by_fam.get(fam, [])[:2]:
                        slots = [(li[i], r) for i, r in sl] + [(ri[i], r) for i, r in sl2]
                        raw.append((f"pages-{fam}", f"Page by page ({k}+{n - k}) · {lab}", slots))
    else:
        raw = list(region(items, scores, full))

    scored = []
    for fam, lab, slots in raw:
        if time.time() - t0 > budget_s:
            break
        cells, cost = _score(slots, items, lines, wh, cfg, vfolds)
        if cells is not None:
            scored.append({"family": fam, "label": lab, "cells": cells, "cost": cost})
    scored.sort(key=lambda s: s["cost"])

    uniq, sigs = [], set()                   # drop near-identical layouts
    for s in scored:
        sig = tuple(_signature(s["cells"], pw, ph))
        if sig not in sigs:
            sigs.add(sig)
            uniq.append(s)

    fams: dict[str, list[dict]] = {}         # round-robin over families -> varied shortlist, best first in each family
    for s in uniq:
        fams.setdefault(s["family"], []).append(s)
    order = sorted(fams, key=lambda f: fams[f][0]["cost"])
    ranked, rnd = [], 0
    while any(rnd < len(v) for v in fams.values()):
        ranked += [fams[f][rnd] for f in order if rnd < len(fams[f])]
        rnd += 1

    out = []
    for k, s in enumerate(ranked[offset: offset + limit]):
        probe = copy.deepcopy(page)
        probe["cells"] = s["cells"]
        issues = analyze_page(probe, by_id, min_dpi=page.get("min_dpi", 150.0))
        out.append({"id": f"{s['family']}:{offset + k}", "label": s["label"], "family": s["family"], "cells": s["cells"],
                    "cost": round(s["cost"], 3), "summary": summarize(issues)})
    return {"suggestions": out, "total": len(ranked)}
