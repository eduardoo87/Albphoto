"""Album builder: photos -> timeline -> events -> pages (collage / spreads / single prints)."""
from __future__ import annotations

import copy
import math
import uuid

from . import layout, timeline
from .analysis import group_duplicates
from .sizes import get_size, oriented, suggest_sizes

DEFAULT_SETTINGS = {
    "mode": "collage",              # collage | spread | prints
    "size_id": "A4",
    "orientation": "auto",          # auto | portrait | landscape
    "margin_mm": 10.0,
    "gutter_mm": 4.0,
    "bleed_mm": 3.0,
    "full_bleed": False,
    "bg": "#ffffff",
    "border_mm": 0.0,
    "border_color": "#ffffff",
    "radius_mm": 0.0,
    "min_per_page": 3,
    "max_per_page": 6,
    "new_page_per_event": True,
    "merge_small_events": True,
    "min_event_gap_minutes": 150.0,
    "skip_duplicates": True,
    "skip_blurry": True,
    "skip_eyes_closed": False,
    "allow_cross_fold": False,
    "fold_safety_mm": 8.0,
    "trim_safety_mm": 3.0,
    "inner_margin_mm": 0.0,
    "min_dpi": 150.0,
    "print_sizes": ["in-4x6", "in-5x7", "in-8x10", "in-8x12", "cm-10x15", "cm-15x21", "cm-20x30"],
    "prints_fit": "cover",          # cover | contain
    "camera_offsets_hours": {},
}


def new_id(prefix: str = "pg") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def exclusion_reason(p: dict, s: dict) -> str | None:
    if p.get("excluded") is True:
        return "excluded by you"
    if p.get("excluded") is False:
        return None
    if s["skip_duplicates"] and p.get("dup_group") and not p.get("dup_best"):
        return "near-duplicate of a better shot"
    if s["skip_blurry"] and p.get("blurry"):
        return "blurry"
    if s["skip_eyes_closed"] and p.get("eyes_closed"):
        return "eyes closed"
    return None


def make_page(s: dict, w_mm: float, h_mm: float, *, kind: str = "page", title: str = "", event_id: str | None = None) -> dict:
    fold_w = w_mm * 2 if kind == "spread" else w_mm
    m = float(s["margin_mm"])
    page = {
        "id": new_id(), "kind": kind, "size_id": s["size_id"], "title": title, "event_id": event_id,
        "width_mm": fold_w, "height_mm": h_mm,
        "bleed_mm": float(s["bleed_mm"]), "full_bleed": bool(s["full_bleed"]),
        "margin": {"t": m, "r": m, "b": m, "l": m},
        "gutter_mm": float(s["gutter_mm"]),
        "bg": s["bg"], "border_mm": float(s["border_mm"]), "border_color": s["border_color"],
        "radius_mm": float(s["radius_mm"]),
        "trim_safety_mm": float(s["trim_safety_mm"]),
        "min_dpi": float(s["min_dpi"]), "allow_cross_fold": bool(s["allow_cross_fold"]),
        "inner_margin_mm": float(s["inner_margin_mm"]),
        "folds": [], "cells": [], "caption": "", "overrides": {},
    }
    if kind == "spread":
        page["folds"].append({"orient": "v", "pos_mm": w_mm, "safety_mm": float(s["fold_safety_mm"]), "kind": "fold",
                              "label": "fold / gutter"})
    return page


def pick_orientation(s: dict, photos: list[dict], size: dict) -> tuple[float, float]:
    base_w, base_h = size["w_mm"], size["h_mm"]
    o = s["orientation"]
    if o == "auto":
        if s["mode"] == "spread":
            return oriented(base_w, base_h, "portrait") if base_w > base_h and False else (base_w, base_h)
        land = sum(1 for p in photos if p["w"] >= p["h"])
        o = "landscape" if land * 2 >= len(photos) else "portrait"
    return oriented(base_w, base_h, o)


def even_chunks(seq: list, min_pp: int, max_pp: int) -> list[list]:
    n = len(seq)
    if n <= max_pp:
        return [seq]
    target = (min_pp + max_pp) / 2
    k = max(math.ceil(n / max_pp), min(n // max(min_pp, 1) or 1, round(n / target)))
    q, r = divmod(n, k)
    out, i = [], 0
    for c in range(k):
        size = q + (1 if c < r else 0)
        out.append(seq[i:i + size])
        i += size
    return out


def hero_weights(chunk: list[dict]) -> dict[str, float]:
    weights = {p["id"]: (0.7 if p.get("blurry") else 1.0) for p in chunk}
    if len(chunk) >= 3:
        def score(p):
            return p["quality"] + (0.12 if p["faces"] else 0) + min(0.1, p["megapixels"] / 100)
        hero = max(chunk, key=score)
        weights[hero["id"]] = 2.0
    return weights


def build_album(photos: list[dict], settings: dict | None = None) -> dict:
    """Returns {settings, photos(annotated), events, pages, excluded}. Photos are annotated in place copies."""
    s = {**DEFAULT_SETTINGS, **(settings or {})}
    photos = copy.deepcopy(photos)
    if s.get("camera_offsets_hours"):
        timeline.apply_time_offsets(photos, s["camera_offsets_hours"])
    group_duplicates(photos)
    photos = timeline.sort_photos(photos)
    by_id = {p["id"]: p for p in photos}

    excluded, keep = [], []
    for p in photos:
        r = exclusion_reason(p, s)
        p["auto_excluded"] = r
        if r:
            excluded.append({"id": p["id"], "reason": r})
        else:
            keep.append(p)

    events = timeline.cluster_events(keep, s["min_event_gap_minutes"])
    size = get_size(s["size_id"])
    pages: list[dict] = []

    if s["mode"] == "prints":
        for p in keep:
            cands = suggest_sizes(p["w"], p["h"], s["print_sizes"], s["min_dpi"])
            pick = cands[0] if cands else None
            if pick is None:
                continue
            ev = next((e["id"] for e in events if p["id"] in e["photo_ids"]), None)
            page = make_page({**s, "size_id": pick["size_id"]}, pick["w_mm"], pick["h_mm"], title=pick["label"], event_id=ev)
            page["print_label"] = pick["label"]
            layout.layout_page(page, [p])
            if s["prints_fit"] == "contain":
                c = page["cells"][0]
                c["fit"] = "contain"
            pages.append(page)
    else:
        kind = "spread" if s["mode"] == "spread" else "page"
        groups = [(e["title"], e["id"], [by_id[i] for i in e["photo_ids"]]) for e in events]
        if s["merge_small_events"]:
            merged, bucket = [], None
            for title, eid, ps in groups:
                if bucket is None:
                    bucket = [title, eid, list(ps)]
                else:
                    bucket[2] += ps
                    bucket[0] = f"{bucket[0]} + {title}" if len(bucket[0]) < 60 else bucket[0]
                if len(bucket[2]) >= s["min_per_page"]:
                    merged.append(tuple(bucket))
                    bucket = None
            if bucket is not None:
                if merged and len(bucket[2]) < s["min_per_page"]:
                    t, e, ps = merged[-1]
                    merged[-1] = (t, e, ps + bucket[2])
                else:
                    merged.append(tuple(bucket))
            groups = merged
        for title, eid, ps in groups:
            chunks = even_chunks(ps, s["min_per_page"], s["max_per_page"])
            for ci, chunk in enumerate(chunks):
                w_mm, h_mm = pick_orientation(s, chunk, size)
                t = title if len(chunks) == 1 else f"{title} ({ci + 1}/{len(chunks)})"
                page = make_page(s, w_mm, h_mm, kind=kind, title=t, event_id=eid)
                layout.layout_page(page, chunk, hero_weights(chunk))
                pages.append(page)

    return {"settings": s, "photos": photos, "events": events, "pages": pages, "excluded": excluded}
