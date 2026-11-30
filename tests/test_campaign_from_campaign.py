"""tests/test_campaign_from_campaign.py - start a campaign from another campaign.

Only the character, the lore and a short recent summary carry over. The history,
analyst briefs, notes, ledger, arc and steering stay with the source campaign.
"""
import json

import dm
from campaign import SEED_SUMMARY_CHARS, compose_premise, read_seed_from_campaign, recent_summary

SECRET = "SECRET-TRANSCRIPT"


def _source(name="old", summary="Chapter one: the bridge fell."):
    root = dm.CAMPAIGNS_DIR / name
    root.mkdir(parents=True)
    (root / "history.jsonl").write_text(json.dumps({"role": "user", "content": SECRET}) + "\n", encoding="utf-8")
    (root / "character.md").write_text("Mira, a ferry pilot.", encoding="utf-8")
    (root / "lore.md").write_text("A river city under frost.", encoding="utf-8")
    (root / "summary.md").write_text(summary, encoding="utf-8")
    (root / "briefs.jsonl").write_text(json.dumps({"brief": SECRET}) + "\n", encoding="utf-8")
    (root / "notes.jsonl").write_text(json.dumps({"q": SECRET, "a": "x"}) + "\n", encoding="utf-8")
    (root / "ledger.json").write_text(json.dumps([{"id": "mira", "note": SECRET}]), encoding="utf-8")
    (root / "arc.json").write_text(json.dumps({"secret": SECRET}), encoding="utf-8")
    (root / "steering.json").write_text(json.dumps({"objective": SECRET}), encoding="utf-8")
    return root


def test_recent_summary_keeps_short_text_and_cuts_long_text_at_a_paragraph():
    assert recent_summary("short") == "short"
    long = "Old chapter.\n\n" + "A" * 300 + "\n\nRecent chapter about the bridge."
    out = recent_summary(long, limit=120)
    assert len(out) <= 120
    assert out.startswith("Recent chapter")
    assert "Old chapter" not in out


def test_new_campaign_from_campaign_carries_canon_and_summary_only():
    _source()
    with dm.app.test_client() as c:
        res = c.post("/api/campaigns", json={"action": "create", "name": "new", "from": "old"})
        assert res.status_code == 200
    new = dm.CAMPAIGNS_DIR / "new"
    assert (new / "character.md").read_text(encoding="utf-8") == "Mira, a ferry pilot."
    assert (new / "lore.md").read_text(encoding="utf-8") == "A river city under frost."
    assert (new / "summary.md").read_text(encoding="utf-8") == "Chapter one: the bridge fell."
    assert (new / "premise.md").read_text(encoding="utf-8") == compose_premise(
        "Mira, a ferry pilot.", "A river city under frost.")
    assert (new / "history.jsonl").read_text(encoding="utf-8") == ""
    for private in ("briefs.jsonl", "notes.jsonl", "ledger.json", "arc.json", "steering.json"):
        assert not (new / private).exists(), private
    for path in new.rglob("*"):
        if path.is_file():
            assert SECRET not in path.read_text(encoding="utf-8"), path.name


def test_source_summary_is_capped_to_its_recent_part():
    big = ("Ancient history. " * 400) + "\n\nLatest chapter: the ferry sank."
    _source(summary=big)
    with dm.app.test_client() as c:
        assert c.post("/api/campaigns", json={"action": "create", "name": "new", "from": "old"}).status_code == 200
    carried = (dm.CAMPAIGNS_DIR / "new" / "summary.md").read_text(encoding="utf-8")
    assert len(carried) <= SEED_SUMMARY_CHARS
    assert "Latest chapter: the ferry sank." in carried


def test_source_and_library_picks_together_are_refused():
    _source()
    with dm.app.test_client() as c:
        res = c.post("/api/campaigns", json={"action": "create", "name": "mix", "from": "old", "character": "Mira"})
        assert res.status_code == 400
    assert not (dm.CAMPAIGNS_DIR / "mix").exists()


def test_missing_source_creates_nothing():
    with dm.app.test_client() as c:
        res = c.post("/api/campaigns", json={"action": "create", "name": "ghost", "from": "nope"})
        assert res.status_code == 404
    assert not (dm.CAMPAIGNS_DIR / "ghost").exists()


def test_reserved_library_folder_is_not_a_source():
    with dm.app.test_client() as c:
        assert c.post("/api/campaigns", json={"action": "create", "name": "x", "from": "_library"}).status_code == 404


def test_legacy_source_premise_is_carried_as_lore():
    root = dm.CAMPAIGNS_DIR / "legacy"
    root.mkdir(parents=True)
    (root / "history.jsonl").write_text("", encoding="utf-8")
    (root / "premise.md").write_text("A gritty tavern.", encoding="utf-8")
    assert read_seed_from_campaign(dm.CAMPAIGNS_DIR, "legacy") == {"lore": "A gritty tavern."}


def test_new_campaign_loads_with_only_the_carried_context():
    _source()
    with dm.app.test_client() as c:
        c.post("/api/campaigns", json={"action": "create", "name": "new", "from": "old"})
    dm.bind_campaign(dm.CAMPAIGNS_DIR, "new")
    dm.init_files()
    assert dm.load_history() == []
    assert "bridge fell" in dm.read(dm.SUMMARY)
    assert dm.read(dm.CHARACTER) == "Mira, a ferry pilot."
