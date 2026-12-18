"""Shot list: "what I want in this album" as a bulleted list, e.g.

    - bride preparations
    - close-ups
    - portraits
    - groups
    - dancing pictures of the groom and bride

parse() turns typed / pasted text into rows (known shot types are recognised by keyword, anything else becomes a free-text
row that the smart model's text half can match), and choose() fills the requested number of picks across the rows."""
from __future__ import annotations

import difflib
import math
import re
from datetime import datetime

from . import analysis, smart
from .selector import SIG_FACE, _significant

CLOSEUP_FACE = 0.06      # a face covering >= 6% of the frame (box area) is a close-up
PORTRAIT_FACE = 0.02     # 1-2 clearly visible faces
MIN_REL = 0.25           # a photo is a candidate for a row when it matches at least this much

# id: (label, keywords regex, rule). rule keys: face (geometry test), clip (moment labels), who (default subject)
PRESETS: dict[str, dict] = {
    "bride_prep": {"label": "Bride preparations", "re": r"bride.{0,20}(prep|getting ready|make.?up|dress(ing)?)|(prep\w*|getting ready).{0,20}bride", "clip": ["getting_ready", "dress"], "who": "bride"},
    "groom_prep": {"label": "Groom preparations", "re": r"groom.{0,20}(prep|getting ready|dress(ing)?)|(prep\w*|getting ready).{0,20}groom", "clip": ["getting_ready"], "who": "groom"},
    "prep": {"label": "Getting ready", "re": r"\b(prep(aration)?s?|getting ready|make.?up)\b", "clip": ["getting_ready", "dress"]},
    "ceremony": {"label": "Ceremony", "re": r"ceremon|vows|altar|church|aisle|exchang\w+ (of )?(the )?rings|\bI do\b", "clip": ["ceremony", "aisle", "rings"]},
    "rings": {"label": "Rings & details", "re": r"\brings?\b|\bdetails?\b|accessor|shoes|invitation", "clip": ["rings", "dress", "bouquet", "decor"]},
    "closeups": {"label": "Close-ups", "re": r"close[- ]?ups?|closeups?|tight shots?|headshots?", "face": "closeup", "who": "featured"},
    "portraits": {"label": "Portraits", "re": r"portraits?", "face": "portrait", "who": "featured"},
    "couple": {"label": "Couple together", "re": r"\bcouple\b|together|both of them|bride and groom|groom and bride|newlyweds?", "face": "couple", "clip": ["couple", "kiss"], "who": "couple"},
    "groups": {"label": "Groups", "re": r"group|family|friends|everyone|wedding party|bridesmaids|groomsmen|guests", "face": "group"},
    "dancing": {"label": "Dancing", "re": r"danc|first dance|dance floor", "clip": ["first_dance", "party"]},
    "kiss": {"label": "Kiss", "re": r"\bkiss", "clip": ["kiss"]},
    "cake": {"label": "Cake", "re": r"\bcake|cutting", "clip": ["cake"]},
    "toast": {"label": "Toasts & speeches", "re": r"toast|speech|champagne|cheers", "clip": ["toast"]},
    "bouquet": {"label": "Bouquet & flowers", "re": r"bouquet|flowers?|floral", "clip": ["bouquet"]},
    "confetti": {"label": "Confetti & exit", "re": r"confetti|sparkler|petals|exit", "clip": ["confetti"]},
    "decor": {"label": "Décor & venue", "re": r"d[ée]cor|venue|location|table|setting|church|hall", "clip": ["decor", "venue"]},
    "party": {"label": "Party", "re": r"party|reception|celebrat|fun", "clip": ["party", "toast"]},
    "scenery": {"label": "Scenery", "re": r"scener|landscape|sunset|view|sea|beach|mountain|city", "clip": ["scenery"]},
    "food": {"label": "Food & drink", "re": r"\bfood|drinks?|dinner|dessert", "clip": ["food"]},
}
# longest / most specific first, so "bride preparations" wins over "preparations"
_ORDER = ["bride_prep", "groom_prep", "prep", "kiss", "cake", "bouquet", "confetti", "toast", "dancing", "ceremony", "closeups", "portraits",
          "groups", "rings", "couple", "decor", "food", "scenery", "party"]
_WHO = [("couple", r"(bride and groom|groom and bride|the couple|newlyweds?|both)"), ("bride", r"\bbride\b"), ("groom", r"\bgroom\b")]


def presets_public() -> list[dict]:
    return [{"preset": k, "text": PRESETS[k]["label"]} for k in ["bride_prep", "groom_prep", "ceremony", "rings", "closeups", "portraits",
                                                                   "couple", "groups", "dancing", "kiss", "cake", "toast", "bouquet", "decor", "party", "scenery"]]


def _who(text: str) -> str | None:
    for who, pat in _WHO:
        if re.search(pat, text):
            return who
    return None


def parse(text: str) -> list[dict]:
    """Free text or bullets -> rows [{id, text, preset|None, who|None, weight}]. A trailing "of the groom and bride" applies to every
    item of that sentence. Unknown phrases are kept as free-text rows (matched by the smart model's text half)."""
    rows: list[dict] = []
    for line in re.split(r"[\n;]+", text or ""):
        line = re.sub(r"^\s*([-*•·●▪‣]|\d+[.)])\s*", "", line).strip().strip(".")
        if not line:
            continue
        low = line.lower()
        low = re.sub(r"^(please\s+)?(add|include|select|pick|choose|give me|i want|show)( me)?( some| all| the)?( pictures?| photos?| shots?| images?)?( from| of| with)?( the)?\s+", "", low)
        # "<items> of/with the groom and bride" -> the subject applies to all items of the line
        sentence_who = None
        m = re.search(r"\b(of|with|for|featuring|showing)\s+(the\s+)?(groom and bride|bride and groom|couple|bride|groom|newlyweds?)\s*$", low)
        if m:
            sentence_who = _who(m.group(3)) or "couple"
            low = low[: m.start()].strip(" ,")
        parts = [p.strip() for p in re.split(r",|\band\b|&|\bplus\b", low) if p.strip()]
        for part in parts:
            part = re.sub(r"\b(pictures?|photos?|shots?|images?|pics?)\b", "", part).strip(" -")
            part = re.sub(r"^(the|some|all|a|an)\s+", "", part).strip()
            if len(part) < 2:
                continue
            part = _fix_typos(part)
            preset = next((k for k in _ORDER if re.search(PRESETS[k]["re"], part)), None)
            who = _who(part) or sentence_who
            if preset:
                if preset in ("bride_prep", "groom_prep"):
                    who = PRESETS[preset]["who"]
                label = PRESETS[preset]["label"] if not who or preset in ("bride_prep", "groom_prep") else f"{PRESETS[preset]['label']} – {_who_label(who)}"
                rows.append({"text": label, "preset": preset, "who": who or PRESETS[preset].get("who"), "weight": 1})
            else:
                rows.append({"text": part[:80], "preset": None, "who": who, "weight": 1})
    seen, out = set(), []
    for r in rows:                                          # the same request twice is one row
        key = (r["preset"], r["who"], r["text"] if not r["preset"] else "")
        if key in seen:
            continue
        seen.add(key)
        out.append({**r, "id": f"r{len(out) + 1}"})
    return out[:20]


_VOCAB = ["dancing", "dance", "portrait", "portraits", "groups", "group", "ceremony", "preparations", "preparation", "getting", "ready",
          "closeups", "cake", "kiss", "bouquet", "flowers", "confetti", "toast", "speeches", "party", "reception", "scenery", "landscape",
          "sunset", "family", "rings", "details", "decor", "venue", "food", "drinks", "couple", "bride", "groom", "wedding", "church"]


def _fix_typos(part: str) -> str:
    """"fancing" -> "dancing": words that are not known but are one slip away from a shot-type word are corrected."""
    out = []
    for w in part.split():
        core = re.sub(r"[^a-z]", "", w)
        if len(core) >= 5 and core not in _VOCAB:
            m = difflib.get_close_matches(core, _VOCAB, n=1, cutoff=0.82)
            if m:
                w = w.replace(core, m[0])
        out.append(w)
    return " ".join(out)


def _who_label(who: str) -> str:
    return {"couple": "bride & groom", "bride": "bride", "groom": "groom", "featured": "main people"}.get(who, who)


# ------------------------------------------------------------------------------------------------------ matching

def _face_area(p: dict) -> float:
    return max((f["w"] * f["h"] for f in p.get("faces", [])), default=0.0)


def _geometry(kind: str, p: dict, feat_ids: set[str], couple_ids: set[str]) -> float:
    n, big = _significant(p), _face_area(p)
    if kind == "closeup":
        return min(1.0, big / CLOSEUP_FACE) if big >= CLOSEUP_FACE * 0.7 and n <= 2 else 0.0
    if kind == "portrait":
        return 1.0 if 1 <= n <= 2 and big >= PORTRAIT_FACE else (0.4 if n == 1 and big >= PORTRAIT_FACE * 0.5 else 0.0)
    if kind == "group":
        return min(1.0, n / 4) if n >= 3 else 0.0
    if kind == "couple":
        have = set(p.get("people", []))
        ids = feat_ids if len(feat_ids) >= 2 else couple_ids
        if len(ids) >= 2:
            return 1.0 if len(ids & have) >= 2 else 0.0
        return 1.0 if ids & have else 0.0
    return 1.0


def _who_mask(who: str | None, p: dict, roles: dict[str, str], feat: list[str]) -> bool | None:
    """True/False if the row restricts to certain people, None when it does not (or cannot be checked)."""
    have = set(p.get("people", []))
    if who in (None, ""):
        return None
    if who == "featured":
        return bool(have & set(feat)) if feat else None
    if who == "couple":                                      # whoever is ticked in the people list (defaults to the bride and groom)
        ids = set(feat) or {pid for pid, r in roles.items() if r in ("bride", "groom")}
        return bool(have & ids) if ids else None
    ids = {pid for pid, r in roles.items() if r == who}
    if not ids:                                              # role unknown: fall back to the chosen people
        return bool(have & set(feat)) if feat else None
    return bool(have & ids)


def choose(items: list[dict], rows: list[dict], count: int, options: dict, featured: list[str], roles: dict[str, str],
           embeds: dict[str, object] | None = None) -> dict:
    """items: analysed photos (+ 'people', + 'smart'); rows from parse(); embeds: {photo_id: clip image embedding} for free-text rows.
    Returns {selected: [{id, tags, score}], rows: [{id, text, wanted, got, note}], notes: []}."""
    import numpy as np

    count = max(1, int(count))
    feat = list(featured or [])
    notes: list[str] = []
    items = [dict(p) for p in items]
    analysis.group_duplicates(items)
    items.sort(key=lambda p: (p["taken_at"], p["name"]))
    skip_poor = options.get("skip_poor", True)
    pool = []
    for p in items:
        if p.get("dup_group") is not None and not p.get("dup_best"):
            continue
        sm = p.get("smart")
        if skip_poor and (p["blurry"] or p["exposure"] != "ok" or p["eyes_closed"] > 0 or (sm and sm["junk"] >= 0.85)):
            continue
        pool.append(p)
    if not pool or not rows:
        return {"selected": [], "rows": [], "notes": ["Nothing to choose from." if not pool else "The shot list is empty."], "pool": len(pool)}

    times = [datetime.fromisoformat(p["taken_at"]).timestamp() for p in pool]
    hashes = [int(p["phash"], 16) for p in pool]
    span = max(times[-1] - times[0], 1.0)
    couple_ids = {pid for pid, r in roles.items() if r in ("bride", "groom")}

    # text rows: similarity of every photo to the typed words, turned into a z-score across *this* folder
    text_scores: dict[str, np.ndarray] = {}
    for r in rows:
        if r.get("preset") or not embeds or not smart.text_installed():
            continue
        try:
            t = smart.text_embed(f"a photo of {r['text']}")
        except Exception:
            continue
        sims = np.array([float(np.dot(embeds[p["id"]], t)) if p["id"] in embeds else np.nan for p in pool])
        ok = ~np.isnan(sims)
        if ok.sum() >= 3:
            mu, sd = float(sims[ok].mean()), float(sims[ok].std()) or 1.0
            z = np.where(ok, (sims - mu) / sd, -3.0)
            text_scores[r["id"]] = 1 / (1 + np.exp(-(z - 1.0) * 1.6))        # ~0.5 at +1 sd, ~0.85 at +2 sd

    rel: dict[str, list[float]] = {}
    row_note: dict[str, str] = {}
    for r in rows:
        spec = PRESETS.get(r["preset"] or "", {})
        out = []
        need_clip = bool(spec.get("clip")) and not spec.get("face")
        for i, p in enumerate(pool):
            mask = _who_mask(r.get("who"), p, roles, feat)
            if mask is False:
                out.append(0.0)
                continue
            v = 1.0
            if spec.get("face"):
                v = _geometry(spec["face"], p, set(feat), couple_ids)
            if spec.get("clip") and not spec.get("face"):
                sm = p.get("smart")
                v = min(1.0, 1.6 * sum(sm["moments"].get(k, 0.0) for k in spec["clip"])) if sm else 0.0
            if not spec:
                v = float(text_scores[r["id"]][i]) if r["id"] in text_scores else 0.0
            if spec.get("face") and spec.get("clip") and p.get("smart"):           # e.g. couple: geometry OR moment
                v = max(v, min(1.0, 1.6 * sum(p["smart"]["moments"].get(k, 0.0) for k in spec["clip"])) if mask is not False else 0.0)
            out.append(v)
        rel[r["id"]] = out
        if need_clip and not any(p.get("smart") for p in pool):
            row_note[r["id"]] = "needs the smart model"
        if not spec and r["id"] not in text_scores:
            row_note[r["id"]] = "needs the smart model (text part)"

    # quotas: by weight, largest remainder, never more than there are candidates
    cands = {r["id"]: [i for i, v in enumerate(rel[r["id"]]) if v >= MIN_REL] for r in rows}
    wsum = sum(max(1, r.get("weight", 1)) for r in rows)
    raw = {r["id"]: count * max(1, r.get("weight", 1)) / wsum for r in rows}
    quota = {k: int(math.floor(v)) for k, v in raw.items()}
    for k in sorted(raw, key=lambda k: raw[k] - quota[k], reverse=True)[: count - sum(quota.values())]:
        quota[k] += 1
    wanted = dict(quota)
    for k in quota:                                           # what a row cannot fill goes to the others
        quota[k] = min(quota[k], len(cands[k]))
    spare = count - sum(quota.values())
    while spare > 0:
        open_rows = [k for k in quota if len(cands[k]) > quota[k]]
        if not open_rows:
            break
        k = min(open_rows, key=lambda k: quota[k] / max(1, wanted[k]))
        quota[k] += 1
        spare -= 1

    taken: list[int] = []
    owner: dict[int, str] = {}
    for r in sorted(rows, key=lambda r: len(cands[r["id"]])):                      # scarcest row first
        for _ in range(quota[r["id"]]):
            best, best_v = None, -1e9
            for i in cands[r["id"]]:
                if i in owner:
                    continue
                p = pool[i]
                v = rel[r["id"]][i] * 1.0 + 0.6 * p["quality"]
                if options.get("smiles", True) and p.get("smile") and _significant(p):
                    v += 0.1 * p["smile"]
                sm = p.get("smart")
                if sm:
                    v += 0.1 * (sm["aesthetic"] - 0.5) * 2 - 0.3 * sm["junk"]
                if taken and options.get("spread", True):
                    d = min(abs(times[i] - times[j]) for j in taken)
                    v += 0.25 * min(1.0, d / (span / count))
                    if d < 15:
                        v -= 0.25
                if taken:
                    hd = min(analysis.hamming(hashes[i], hashes[j]) for j in taken)
                    if hd <= 10:
                        v -= 0.5 * (11 - hd) / 11 + 0.2
                if v > best_v:
                    best, best_v = i, v
            if best is None:
                break
            taken.append(best)
            owner[best] = r["id"]
            pool[best]["_score"] = best_v
    label = {r["id"]: r["text"] for r in rows}
    got = {r["id"]: sum(1 for o in owner.values() if o == r["id"]) for r in rows}
    sel = []
    for i in sorted(owner, key=lambda i: (pool[i]["taken_at"], pool[i]["name"])):
        p = pool[i]
        tags = [label[owner[i]]]
        if p.get("smile") and p["smile"] > 0.5 and _significant(p):
            tags.append("smile")
        sel.append({"id": p["id"], "tags": tags, "score": round(p.get("_score", 0), 3), "row": owner[i]})
    summary = []
    for r in rows:
        note = row_note.get(r["id"], "")
        if not note and got[r["id"]] > wanted[r["id"]]:
            note = f"+{got[r['id']] - wanted[r['id']]} extra, taken over from lines with no matches"
        if not note and got[r["id"]] < wanted[r["id"]]:
            note = f"only {len(cands[r['id']])} matching photo{'s' if len(cands[r['id']]) != 1 else ''} found" if cands[r["id"]] else "no matching photos found"
        summary.append({"id": r["id"], "text": r["text"], "wanted": wanted[r["id"]], "got": got[r["id"]], "note": note})
    if len(sel) < count:
        notes.append(f"{len(sel)} photos selected – fewer than the {count} asked for, because not enough photos matched the list.")
    return {"selected": sel, "rows": summary, "notes": notes, "pool": len(pool)}
