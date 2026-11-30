"""tests/test_campaign_library.py - reusable character and lore library.

A library entry is copied into a campaign when the campaign is created, so later
library edits never change a running campaign, and one character can start
campaigns with different lore.
"""
import pytest

import dm
from campaign import compose_premise, library_slug, list_library, read_library_entry, save_library_entry


def _client():
    return dm.app.test_client()


def _seed_library(client):
    client.post("/api/library", json={"kind": "character", "name": "Mira", "text": "Mira, a ferry pilot."})
    client.post("/api/library", json={"kind": "lore", "name": "Frost", "text": "A river city under frost."})


def test_library_slug_is_file_safe():
    assert library_slug("Mira the Pilot!") == "Mira_the_Pilot"
    assert library_slug("../../etc") == "etc"
    with pytest.raises(ValueError):
        library_slug("   ...   ")


def test_save_list_read_and_refuse_overwrite(tmp_path):
    assert save_library_entry(tmp_path, "character", "Mira", "A ferry pilot.") == "Mira"
    assert list_library(tmp_path, "character") == ["Mira"]
    assert read_library_entry(tmp_path, "character", "Mira") == "A ferry pilot."
    with pytest.raises(FileExistsError):
        save_library_entry(tmp_path, "character", "Mira", "Other.")
    save_library_entry(tmp_path, "character", "Mira", "Other.", overwrite=True)
    assert read_library_entry(tmp_path, "character", "Mira") == "Other."


def test_library_api_save_list_and_conflict():
    with _client() as c:
        assert c.post("/api/library", json={"kind": "lore", "name": "Frost", "text": "A river city."}).get_json() == {"ok": True, "name": "Frost"}
        assert c.post("/api/library", json={"kind": "lore", "name": "Frost", "text": "Again."}).status_code == 409
        assert c.post("/api/library", json={"kind": "map", "name": "x", "text": "y"}).status_code == 400
        assert c.post("/api/library", json={"kind": "lore", "name": "x", "text": "  "}).status_code == 400
        assert c.get("/api/library").get_json() == {"characters": [], "lore": ["Frost"]}


def test_new_campaign_starts_from_library_entries():
    with _client() as c:
        _seed_library(c)
        res = c.post("/api/campaigns", json={"action": "create", "name": "ferry", "character": "Mira", "lore": "Frost"})
        assert res.status_code == 200
    root = dm.CAMPAIGNS_DIR / "ferry"
    assert (root / "character.md").read_text(encoding="utf-8") == "Mira, a ferry pilot."
    assert (root / "lore.md").read_text(encoding="utf-8") == "A river city under frost."
    assert (root / "premise.md").read_text(encoding="utf-8") == compose_premise(
        "Mira, a ferry pilot.", "A river city under frost.")


def test_one_character_fits_two_lores_and_library_edits_do_not_reach_campaigns():
    with _client() as c:
        _seed_library(c)
        c.post("/api/library", json={"kind": "lore", "name": "Desert", "text": "A salt flat."})
        c.post("/api/campaigns", json={"action": "create", "name": "north", "character": "Mira", "lore": "Frost"})
        c.post("/api/campaigns", json={"action": "create", "name": "south", "character": "Mira", "lore": "Desert"})
        c.post("/api/library", json={"kind": "character", "name": "Mira", "text": "Mira, now a smuggler.", "overwrite": True})
    north = dm.CAMPAIGNS_DIR / "north"
    south = dm.CAMPAIGNS_DIR / "south"
    assert (north / "character.md").read_text(encoding="utf-8") == "Mira, a ferry pilot."
    assert (south / "character.md").read_text(encoding="utf-8") == "Mira, a ferry pilot."
    assert "river city" in (north / "lore.md").read_text(encoding="utf-8")
    assert "salt flat" in (south / "lore.md").read_text(encoding="utf-8")
    assert "smuggler" in read_library_entry(dm.CAMPAIGNS_DIR, "character", "Mira")


def test_missing_library_entry_creates_nothing():
    with _client() as c:
        res = c.post("/api/campaigns", json={"action": "create", "name": "ghost", "lore": "Nowhere"})
        assert res.status_code == 404
    assert not (dm.CAMPAIGNS_DIR / "ghost").exists()


def test_reserved_library_name_is_refused():
    with _client() as c:
        assert c.post("/api/campaigns", json={"action": "create", "name": "_library"}).status_code == 400
    assert not (dm.CAMPAIGNS_DIR / "_library" / "history.jsonl").exists()


def test_library_folder_is_not_listed_as_a_campaign():
    with _client() as c:
        _seed_library(c)
        assert "_library" not in c.get("/api/campaigns").get_json()["campaigns"]
