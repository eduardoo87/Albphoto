"""Timeline ordering and event clustering from capture time (+ GPS jumps)."""
from __future__ import annotations

import math
import statistics
from datetime import datetime

DAYPARTS = [(5, "morning"), (12, "afternoon"), (17, "evening"), (21, "night")]


def haversine_km(a: dict, b: dict) -> float:
    r = 6371.0
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    dphi = p2 - p1
    dl = math.radians(b["lon"] - a["lon"])
    h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def apply_time_offsets(photos: list[dict], offsets_hours: dict[str, float]) -> None:
    """Fix unsynchronised camera clocks: offsets keyed by camera string, in hours (can be fractional)."""
    from datetime import timedelta

    for p in photos:
        off = offsets_hours.get(p.get("camera") or "")
        base = p.get("taken_at_raw") or p["taken_at"]
        p["taken_at_raw"] = base
        if off:
            p["taken_at"] = (datetime.fromisoformat(base) + timedelta(hours=off)).isoformat()
        else:
            p["taken_at"] = base


def sort_photos(photos: list[dict]) -> list[dict]:
    return sorted(photos, key=lambda p: (p["taken_at"], p["name"]))


def _title(start: datetime, end: datetime) -> str:
    part = "night"
    for hour, name in reversed(DAYPARTS):
        if start.hour >= hour:
            part = name
            break
    day = start.strftime("%a %d %b %Y")
    if (end - start).days >= 1 or end.date() != start.date():
        return f"{start.strftime('%d %b')} – {end.strftime('%d %b %Y')}"
    return f"{day} · {part}"


def cluster_events(photos: list[dict], min_gap_minutes: float = 150.0, gps_jump_km: float = 25.0,
                   split_on_day_change_after_hours: float = 5.0) -> list[dict]:
    """Photos must already be sorted. Splits where the gap is unusually large for *this* library:
    gap >= max(min_gap, 6x median shooting gap), or a long gap across midnight, or a GPS jump."""
    if not photos:
        return []
    times = [datetime.fromisoformat(p["taken_at"]) for p in photos]
    gaps = [(times[i] - times[i - 1]).total_seconds() / 60 for i in range(1, len(times))]
    pos = [g for g in gaps if g > 0.05]
    median_gap = statistics.median(pos) if pos else 1.0
    threshold = max(min_gap_minutes, 6 * median_gap)

    groups: list[list[int]] = [[0]]
    last_gps = photos[0].get("gps")
    for i in range(1, len(photos)):
        g = gaps[i - 1]
        split = g >= threshold
        if not split and times[i].date() != times[i - 1].date() and g >= split_on_day_change_after_hours * 60:
            split = True
        cur = photos[i].get("gps")
        if not split and cur and last_gps and haversine_km(cur, last_gps) >= gps_jump_km:
            split = True
        if cur:
            last_gps = cur
        if split:
            groups.append([i])
        else:
            groups[-1].append(i)

    events = []
    for n, idxs in enumerate(groups, start=1):
        ps = [photos[i] for i in idxs]
        gpss = [p["gps"] for p in ps if p.get("gps")]
        centroid = ({"lat": round(sum(g["lat"] for g in gpss) / len(gpss), 5),
                     "lon": round(sum(g["lon"] for g in gpss) / len(gpss), 5)} if gpss else None)
        start, end = times[idxs[0]], times[idxs[-1]]
        events.append({
            "id": f"ev{n}", "title": _title(start, end), "start": start.isoformat(), "end": end.isoformat(),
            "photo_ids": [p["id"] for p in ps], "centroid": centroid,
            "unreliable_time": all(p.get("time_source") == "file" for p in ps),
        })
    return events
