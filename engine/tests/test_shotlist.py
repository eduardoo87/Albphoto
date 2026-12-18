import json
import random
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from albengine import cliptok, shotlist, smart
from test_selector import _info

HERE = Path(__file__).parent


def test_tokenizer_matches_the_reference_implementation():
    gold = json.loads((HERE / "clip_tokens_gold.json").read_text(encoding="utf-8"))
    assert len(gold) >= 10
    for text, ids in gold.items():
        assert cliptok.encode(text) == ids, text
    assert cliptok.encode("")[0] == cliptok.BOS and cliptok.encode("")[-1] == cliptok.EOS
    assert len(cliptok.encode("word " * 200)) == cliptok.MAX_LEN


def test_users_sentence_becomes_rows_and_typo_is_fixed():
    rows = shotlist.parse("Add pictures from the bride preparations, close ups, portraits, groups and fancing pictures of the groom and bride")
    assert [r["preset"] for r in rows] == ["bride_prep", "closeups", "portraits", "groups", "dancing"]
    assert rows[0]["who"] == "bride"
    assert all(r["who"] == "couple" for r in rows[1:])                      # "...of the groom and bride" applies to the rest
    assert "bride & groom" in rows[4]["text"]


def test_bullets_numbers_and_free_text_rows():
    rows = shotlist.parse("- bride preparations\n• groom getting ready\n3) the ceremony and rings\n- grandparents laughing\n* cake cutting\n- cake")
    assert [r["preset"] for r in rows] == ["bride_prep", "groom_prep", "ceremony", "rings", None, "cake"]     # duplicate cake dropped
    assert rows[4]["text"] == "grandparents laughing" and rows[4]["preset"] is None
    assert [r["id"] for r in rows] == [f"r{i}" for i in range(1, 7)]
    assert shotlist.parse("") == [] and shotlist.parse("   \n - \n") == []


def _wedding_day(n=240, seed=3):
    """People ids: p1 = bride, p2 = groom. Mix of close-ups, portraits, groups, a few dances / prep shots flagged by the smart model."""
    rnd = random.Random(seed)
    t0 = datetime(2025, 6, 14, 9)
    items = []
    for i in range(n):
        when = t0 + timedelta(minutes=i * 3)
        kind = rnd.choice(["closeup", "portrait", "group", "other", "other"])
        if kind == "closeup":
            it = _info(i, when, faces=[(0.35, 0.15, 0.3, 0.3)], people=[rnd.choice(["p1", "p2"])], quality=rnd.uniform(.5, .9))
        elif kind == "portrait":
            it = _info(i, when, faces=[(0.3, 0.2, 0.2, 0.2), (0.55, 0.2, 0.2, 0.2)], people=["p1", "p2"], quality=rnd.uniform(.5, .9))
        elif kind == "group":
            it = _info(i, when, faces=[(0.1 + 0.15 * k, 0.3, 0.1, 0.14) for k in range(6)], people=rnd.choice([["p3"], ["p1", "p2", "p3"]]), quality=rnd.uniform(.5, .9))
        else:
            it = _info(i, when, faces=[(0.4, 0.3, 0.05, 0.07)], people=[rnd.choice(["p1", "p4"])], quality=rnd.uniform(.4, .9))
        it["smart"] = {"top": None, "top_p": 0.0, "moments": {}, "junk": 0.05, "aesthetic": 0.5}
        items.append(it)
    for i in range(0, min(20, n), 2):                                      # morning: bride getting ready
        items[i]["people"] = ["p1"]
        items[i]["smart"]["moments"] = {"getting_ready": 0.8}
    for i in range(int(n * 0.62), int(n * 0.78), 2):                       # evening: dancing
        items[i]["smart"]["moments"] = {"first_dance": 0.7, "party": 0.1}
    return items


ROLES = {"p1": "bride", "p2": "groom"}


def test_choose_fills_every_row_with_the_right_kind_of_photo():
    items = _wedding_day()
    byid = {p["id"]: p for p in items}
    rows = shotlist.parse("bride preparations, close ups, portraits, groups, dancing of the groom and bride")
    res = shotlist.choose(items, rows, 30, {}, ["p1", "p2"], ROLES)
    assert len(res["selected"]) == 30 and len({s["id"] for s in res["selected"]}) == 30
    per = {r["text"]: r["got"] for r in res["rows"]}
    assert all(g >= 4 for g in per.values()), per                        # 5 rows -> about 6 each
    for s in res["selected"]:
        p = byid[s["id"]]
        row = next(r for r in res["rows"] if r["id"] == s["row"])["text"]
        if row.startswith("Close-ups"):
            assert max(f["w"] * f["h"] for f in p["faces"]) >= 0.06 * 0.7 and set(p["people"]) & {"p1", "p2"}
        if row.startswith("Portraits"):
            assert 1 <= len(p["faces"]) <= 2
        if row.startswith("Groups"):
            assert len(p["faces"]) >= 3 and {"p1", "p2"} & set(p["people"])        # groups *with* the couple in them
        if row.startswith("Bride preparations"):
            assert "p1" in p["people"] and p["smart"]["moments"].get("getting_ready", 0) > 0.5
        if row.startswith("Dancing"):
            assert p["smart"]["moments"].get("first_dance", 0) > 0.5
    assert [s["id"] for s in res["selected"]] == sorted((s["id"] for s in res["selected"]), key=lambda i: byid[i]["taken_at"])


def test_weights_change_the_share():
    items = _wedding_day()
    rows = shotlist.parse("close ups, groups")
    rows[1]["weight"] = 3
    res = shotlist.choose(items, rows, 20, {}, ["p1", "p2"], ROLES)
    got = {r["text"].split(" –")[0]: r["got"] for r in res["rows"]}
    assert got["Groups"] == 15 and got["Close-ups"] == 5


def test_rows_that_cannot_be_filled_hand_their_share_to_the_others_and_say_so():
    items = _wedding_day()
    rows = shotlist.parse("cake, groups")                                    # nothing in this folder shows a cake
    res = shotlist.choose(items, rows, 12, {}, [], {})
    got = {r["text"]: (r["got"], r["note"]) for r in res["rows"]}
    assert got["Cake"][0] == 0 and "no matching" in got["Cake"][1]
    assert got["Groups"][0] == 12


def test_clip_rows_without_the_smart_model_say_so():
    items = _wedding_day()
    for p in items:
        p.pop("smart")
    res = shotlist.choose(items, shotlist.parse("dancing, groups"), 10, {}, [], {})
    notes = {r["text"]: r["note"] for r in res["rows"]}
    assert "smart model" in notes["Dancing"] and res["rows"][1]["got"] == 10


def test_free_text_rows_use_the_text_half(monkeypatch):
    items = _wedding_day(60)
    rng = np.random.default_rng(1)
    target = rng.normal(size=512)
    target /= np.linalg.norm(target)
    embeds, match = {}, set()
    for i, p in enumerate(items):
        if i % 6 == 0:                                                       # these photos "look like" the typed words
            v = target + rng.normal(scale=0.15, size=512)
            match.add(p["id"])
        else:
            v = rng.normal(size=512)
        embeds[p["id"]] = (v / np.linalg.norm(v)).astype("float32")
    monkeypatch.setattr(smart, "text_installed", lambda: True)
    monkeypatch.setattr(smart, "text_embed", lambda t: target.astype("float32"))
    rows = [{"id": "r1", "text": "grandparents laughing", "preset": None, "who": None, "weight": 1}]
    res = shotlist.choose(items, rows, 8, {}, [], {}, embeds)
    assert len(res["selected"]) == 8 and sum(s["id"] in match for s in res["selected"]) >= 6


def test_free_text_rows_without_text_model_are_flagged():
    rows = [{"id": "r1", "text": "grandparents laughing", "preset": None, "who": None, "weight": 1}]
    res = shotlist.choose(_wedding_day(30), rows, 5, {}, [], {}, {})
    assert "smart model" in res["rows"][0]["note"] and res["selected"] == []


# ------------------------------------------------------------------------------------------------------- API
from albengine import server
from test_features import _wait
from test_selector import _scan


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "CACHE_DIR", tmp_path / "cache")
    server.SCANS.clear()
    return TestClient(server.app)


def test_parse_endpoint(client):
    r = client.post("/api/selector/shotlist/parse", json={"text": "groups, cake and rings of the couple"}).json()
    assert [x["preset"] for x in r["rows"]] == ["groups", "cake", "rings"]
    assert len(r["presets"]) >= 10 and r["smart"] is False and r["text_ready"] is False


def test_select_with_a_shot_list_end_to_end(client, lib):
    sid = _scan(client, lib)["scan_id"]
    j = _wait(client, client.post(f"/api/selector/{sid}/analyze", json={"smart": False}).json()["job"], timeout=120)
    assert j["status"] == "done"
    rows = client.post("/api/selector/shotlist/parse", json={"text": "scenery, cake"}).json()["rows"]
    res = client.post(f"/api/selector/{sid}/select", json={"style": "wedding", "count": 10, "shotlist": rows}).json()
    assert {r["text"] for r in res["rows"]} == {"Scenery", "Cake"}
    assert all(r["note"] for r in res["rows"] if r["got"] == 0) and "selected" in res
    # without a shot list the style quotas still apply
    plain = client.post(f"/api/selector/{sid}/select", json={"style": "scenery", "count": 10}).json()
    assert len(plain["selected"]) == 10 and "rows" not in plain
