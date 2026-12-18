"""The Selector: look through a whole folder and pick the photos worth importing.
 - scan(): fast file list with capture time (no analysis), for the manual viewer + Lightroom-style timeline
 - previews: quick JPEG thumbnails / screen-size previews cached on disk
 - choose(): the automatic pick (styles + options + count) from analysed photos
Nothing here leaves the machine."""
from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps

from . import analysis, faceid, smart, timeline
from .metadata import read_metadata

SIZES = {"t": 260, "p": 1800}          # t = grid / film-strip thumbnail, p = full-screen preview (long side, px)
SIG_FACE = 0.004                        # a face covering < 0.4% of the frame is "background", not a subject

# ---------------------------------------------------------------------------------------------------------- scanning


def scan_item(f: Path, root: Path) -> dict:
    with Image.open(f) as im:
        w, h = im.size
        meta = read_metadata(f, im)
    if meta["orientation"] in (5, 6, 7, 8):
        w, h = h, w
    try:
        rel = str(f.relative_to(root))
    except ValueError:
        rel = f.name
    return {"id": analysis.photo_id(f), "path": str(f), "name": f.name, "rel": rel.replace("\\", "/"), "taken_at": meta["taken_at"],
            "time_source": meta["time_source"], "w": w, "h": h, "bytes": f.stat().st_size}


def preview_path(cache_dir: Path, pid: str, kind: str) -> Path:
    return cache_dir / "scan" / f"{pid}_{kind}.jpg"


def make_preview(src: Path, cache_dir: Path, pid: str, kind: str) -> Path:
    out = preview_path(cache_dir, pid, kind)
    if out.exists():
        return out
    side = SIZES[kind]
    out.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as im:
        if im.format == "JPEG":
            im.draft("RGB", (side, side))            # decode at 1/2, 1/4 or 1/8 size: 10-20x faster for big files
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((side, side), Image.LANCZOS if kind == "p" else Image.BILINEAR)
        tmp = out.with_suffix(f".{id(im)}.tmp")
        im.save(tmp, "JPEG", quality=82 if kind == "p" else 78)
    tmp.replace(out)
    return out


def groups_by_day(items: list[dict]) -> list[dict]:
    """The timeline ruler: [{day: 'Sat 14 Jun 2025', start: index, count}] for items sorted by capture time."""
    out: list[dict] = []
    for i, it in enumerate(items):
        d = datetime.fromisoformat(it["taken_at"])
        label = d.strftime("%a %d %b %Y")
        if not out or out[-1]["day"] != label:
            out.append({"day": label, "start": i, "count": 0})
        out[-1]["count"] += 1
    return out


# --------------------------------------------------------------------------------------------------------- styles

COMMON = {
    "groups": "Include group photos",
    "details": "Include detail shots (photos without people: rings, flowers, décor, food, landscapes)",
    "moments": "Include key moments (kiss, first dance, ceremony, rings, cake… – needs the smart model)",
    "featured": "Prioritise the chosen people",
    "smiles": "Prefer smiling, eyes-open moments",
    "skip_poor": "Skip blurry, eyes-closed and badly exposed shots",
    "spread": "Spread the picks over the whole timeline",
}

STYLES: dict[str, dict] = {
    "wedding": {
        "label": "Wedding", "icon": "💍", "people": "Bride & groom",
        "blurb": "Finds the couple (the two most photographed people) and builds the story of the day around them.",
        "labels": {**COMMON, "groups": "Include group photos (family, friends, wedding party)",
                   "details": "Include detail shots (rings, flowers, décor, cake – photos without people)",
                   "featured": "Prioritise the bride & groom"},
        "defaults": {"groups": True, "details": True, "moments": True, "featured": True, "smiles": True, "skip_poor": True, "spread": True},
        "share": 0.55, "group_cap": 0.22, "detail_share": 0.16, "default_people": 2,
    },
    "event": {
        "label": "Party / event", "icon": "🎉", "people": "Guests of honour",
        "blurb": "Best moments of a party, birthday or family gathering, evenly through the evening.",
        "labels": {**COMMON, "featured": "Prioritise the guests of honour"},
        "defaults": {"groups": True, "details": True, "moments": True, "featured": False, "smiles": True, "skip_poor": True, "spread": True},
        "share": 0.4, "group_cap": 0.3, "detail_share": 0.1, "default_people": 1,
    },
    "portraits": {
        "label": "Portraits of chosen people", "icon": "🧑", "people": "People to include",
        "blurb": "Only photos of the people you tick after the scan. Great for a family or a single person.",
        "labels": {**COMMON, "groups": "Include group photos that contain them", "details": "Include a few detail shots"},
        "defaults": {"groups": True, "details": False, "moments": False, "featured": True, "smiles": True, "skip_poor": True, "spread": True},
        "share": 1.0, "group_cap": 0.3, "detail_share": 0.0, "default_people": 1, "only_featured": True,
    },
    "scenery": {
        "label": "Travel & scenery", "icon": "🏞️", "people": "People",
        "blurb": "Best-looking, varied shots over the trip: places first, people when they add to the story.",
        "labels": {**COMMON, "groups": "Include photos with several people", "details": "Prefer places and landscapes"},
        "defaults": {"groups": True, "details": True, "moments": False, "featured": False, "smiles": False, "skip_poor": True, "spread": True},
        "share": 0.25, "group_cap": 0.15, "detail_share": 0.6, "default_people": 0,
    },
}


def styles_public() -> list[dict]:
    return [{"id": k, "label": v["label"], "icon": v["icon"], "blurb": v["blurb"], "people": v["people"],
             "options": [{"key": o, "label": v["labels"][o], "default": v["defaults"][o]} for o in COMMON],
             "needs_people": bool(v["default_people"]) or v.get("only_featured", False)}
            for k, v in STYLES.items()]


# ---------------------------------------------------------------------------------------------------- the picker


def _significant(p: dict) -> int:
    return sum(1 for f in p.get("faces", []) if f["w"] * f["h"] >= SIG_FACE)


def default_featured(style: str, people: list[dict]) -> list[str]:
    """Wedding: the bride and groom when the smart model recognised them, otherwise the two most photographed people."""
    if style == "wedding":
        couple = [p["id"] for r in ("bride", "groom") for p in people if p.get("role") == r]
        if couple:
            return couple
    n = STYLES[style]["default_people"]
    return [p["id"] for p in people[:n]]


def choose(items: list[dict], style: str, options: dict, count: int, featured: list[str]) -> dict:
    """items: analysed photos (analysis.analyze_photo output) plus 'people': [cluster ids seen in the photo].
    Returns {selected: [{id, tags, score}], notes: [...], pool: N}."""
    st = STYLES[style]
    opt = {**st["defaults"], **(options or {})}
    feat = set(featured or [])
    notes: list[str] = []
    items = [dict(p) for p in items]
    analysis.group_duplicates(items)
    items.sort(key=lambda p: (p["taken_at"], p["name"]))

    pool = []
    for p in items:
        n_sig = _significant(p)
        p["_n"] = n_sig
        p["_feat"] = bool(feat & set(p.get("people", [])))
        if p.get("dup_group") is not None and not p.get("dup_best"):
            continue                                              # near-duplicate / burst: only the best frame competes
        sm = p.get("smart")
        if opt["skip_poor"] and (p["blurry"] or p["exposure"] != "ok" or p["eyes_closed"] > 0 or (sm and sm["junk"] >= 0.85)):
            continue
        if st.get("only_featured") and feat and not p["_feat"]:
            continue
        if n_sig == 0:
            p["_cat"] = "detail"
            if not opt["details"]:
                continue
        elif p["_feat"]:
            p["_cat"] = "featured_group" if n_sig >= 3 else "featured"
            if p["_cat"] == "featured_group" and not opt["groups"]:
                continue
        elif n_sig >= 3:
            p["_cat"] = "group"
            if not opt["groups"]:
                continue
        else:
            p["_cat"] = "other"
        pool.append(p)

    count = max(1, int(count))
    if len(pool) <= count:
        if len(pool) < count:
            notes.append(f"Only {len(pool)} photos passed the filters, so fewer than {count} were selected.")
        chosen = pool
    else:
        chosen = _greedy(pool, count, st, opt, feat)
    tags = []
    for p in sorted(chosen, key=lambda p: (p["taken_at"], p["name"])):
        t = []
        if p["_feat"]:
            t.append("featured")
        if p["_cat"] in ("group", "featured_group"):
            t.append("group")
        if p["_cat"] == "detail":
            t.append("detail")
        if p.get("smile") and p["smile"] > 0.5 and p["_n"]:
            t.append("smile")
        lab = (p.get("smart") or {}).get("top")
        if lab:
            t.append(lab)
        tags.append({"id": p["id"], "tags": t, "score": round(p.get("_score", p.get("quality", 0)), 3)})
    return {"selected": tags, "notes": notes, "pool": len(pool), "analysed": len(items)}


def _greedy(pool: list[dict], count: int, st: dict, opt: dict, feat: set[str]) -> list[dict]:
    times = [datetime.fromisoformat(p["taken_at"]).timestamp() for p in pool]
    hashes = [int(p["phash"], 16) for p in pool]
    span = max(times[-1] - times[0], 1.0)
    ideal = span / count
    want = {"featured": 0, "detail": 0}
    if feat and opt["featured"]:
        want["featured"] = round(count * st["share"])
    if opt["details"]:
        want["detail"] = round(count * st["detail_share"])
    group_cap = round(count * st["group_cap"]) if opt["groups"] else 0
    base = []
    for p in pool:
        q = p["quality"]
        if opt["smiles"] and p["_n"]:
            q += 0.12 * (p.get("smile") or 0.0)
        if p["_n"]:
            big = max(f["w"] * f["h"] for f in p["faces"])
            q += min(0.08, math.sqrt(big) * 0.25)                  # a subject you can actually see
        sm = p.get("smart")
        if sm:                                                     # what the smart model sees
            q += 0.12 * (sm["aesthetic"] - 0.5) * 2 - 0.4 * sm["junk"]
            if opt.get("moments") and sm["top"] in smart.KEY_MOMENTS:
                q += 0.2 + 0.2 * sm["top_p"]
        base.append(q)

    have = {"featured": 0, "detail": 0, "group": 0}
    labels: dict[str, int] = {}
    picked: list[int] = []
    free = set(range(len(pool)))
    while len(picked) < count and free:
        best, best_v = None, -1e9
        for i in free:
            p = pool[i]
            cat = p["_cat"]
            v = base[i]
            is_feat = cat in ("featured", "featured_group")
            if is_feat and want["featured"]:
                v += 0.35 if have["featured"] < want["featured"] else 0.0
            elif feat and opt["featured"] and have["featured"] < want["featured"] and not is_feat:
                v -= 0.12                                          # leave room for the people who matter
            if cat == "detail" and want["detail"]:
                v += 0.3 if have["detail"] < want["detail"] else -0.6
            if cat in ("group", "featured_group"):
                if have["group"] >= max(group_cap, 1):
                    v -= 0.8
            if picked and opt["spread"]:
                d = min(abs(times[i] - times[j]) for j in picked)
                v += 0.3 * min(1.0, d / ideal)
                if d < 15:
                    v -= 0.25
            lab = (p.get("smart") or {}).get("top")
            if lab and labels.get(lab):
                v -= 0.12 * labels[lab]                            # variety: not five kisses
            if picked:
                hd = min(analysis.hamming(hashes[i], hashes[j]) for j in picked)
                if hd <= 10:
                    v -= 0.5 * (11 - hd) / 11 + 0.2
            if v > best_v:
                best, best_v = i, v
        picked.append(best)
        free.discard(best)
        p = pool[best]
        p["_score"] = best_v
        lab = (p.get("smart") or {}).get("top")
        if lab:
            labels[lab] = labels.get(lab, 0) + 1
        if p["_cat"] in ("featured", "featured_group"):
            have["featured"] += 1
        if p["_cat"] == "detail":
            have["detail"] += 1
        if p["_cat"] in ("group", "featured_group"):
            have["group"] += 1
    return [pool[i] for i in picked]


def people_summary(clusters: list[dict], roles: dict | None = None, limit: int = 10) -> list[dict]:
    roles = roles or {}
    return [{"id": c["id"], "photos": len(c["photos"]), "role": roles.get(c["id"])} for c in clusters[:limit] if len(c["photos"]) >= 2]


def events_of(items: list[dict]) -> list[dict]:
    ps = sorted(items, key=lambda p: (p["taken_at"], p["name"]))
    return timeline.cluster_events(ps) if ps else []
