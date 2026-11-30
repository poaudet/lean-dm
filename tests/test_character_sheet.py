"""tests/test_character_sheet.py - the character sheet with pinned fields.

Pinned fields reach the premise, and so the narrator and the analyst. Unpinned
fields are stored for the player only and never reach the model.
"""
import json

import pytest

import dm
from campaign import SHEET_FILE, clean_sheet, compose_premise, read_sheet, sync_premise


def _field(label, text, pinned=False):
    return {"label": label, "text": text, "pinned": pinned}


def _init(root):
    root.mkdir(parents=True, exist_ok=True)
    (root / "history.jsonl").write_text("", encoding="utf-8")
    (root / "undone.jsonl").write_text("", encoding="utf-8")
    (root / "summary.md").write_text("", encoding="utf-8")
    (root / "ledger.json").write_text("[]", encoding="utf-8")
    (root / "state.json").write_text(json.dumps({"folded": 0, "ledgered": 0}), encoding="utf-8")


def test_clean_sheet_drops_blank_rows_and_keeps_the_pinned_flag():
    out = clean_sheet([_field("Trait", "brave", True), _field("", ""), _field("Secret", "owes money")])
    assert [f["label"] for f in out] == ["Trait", "Secret"]
    assert out[0]["pinned"] is True
    assert out[1]["pinned"] is False


@pytest.mark.parametrize("raw", [
    "not a list",
    [_field("", "text without a label")],
    [_field("x" * 61, "y")],
    [_field("Long", "y" * 601)],
    [_field(f"F{i}", "t") for i in range(31)],
    [_field(f"P{i}", "p" * 200, True) for i in range(10)],
])
def test_clean_sheet_rejects_bad_input(raw):
    with pytest.raises(ValueError):
        clean_sheet(raw)


def test_pinned_fields_reach_the_premise_and_unpinned_never_do():
    _init(dm.ROOT)
    dm.CHARACTER.write_text("Mira, a ferry pilot.", encoding="utf-8")
    dm.LORE.write_text("A river city under frost.", encoding="utf-8")
    (dm.ROOT / SHEET_FILE).write_text(json.dumps({"fields": [
        _field("Trait", "stubborn", True),
        _field("Hidden debt", "SECRET-DEBT", False),
    ]}), encoding="utf-8")
    sync_premise(dm.CHARACTER, dm.LORE, dm.PREMISE)
    premise = dm.PREMISE.read_text(encoding="utf-8")
    assert "stubborn" in premise
    assert "SECRET-DEBT" not in premise
    assert "Hidden debt" not in premise
    assert premise.index("CHARACTER") < premise.index("PINNED") < premise.index("LORE")


def test_without_a_sheet_the_premise_is_unchanged():
    _init(dm.ROOT)
    dm.CHARACTER.write_text("Mira", encoding="utf-8")
    dm.LORE.write_text("Frost", encoding="utf-8")
    sync_premise(dm.CHARACTER, dm.LORE, dm.PREMISE)
    assert dm.PREMISE.read_text(encoding="utf-8") == compose_premise("Mira", "Frost")
    assert read_sheet(dm.ROOT) == []


def test_sheet_api_round_trip_and_refused_saves_leave_the_file_alone():
    _init(dm.ROOT)
    with dm.app.test_client() as c:
        assert c.get("/api/sheet").get_json() == {"fields": []}
        res = c.post("/api/sheet", json={"fields": [_field("Trait", "stubborn", True), _field("Hidden", "x")]})
        assert res.status_code == 200
        assert c.get("/api/sheet").get_json()["fields"][0]["label"] == "Trait"
        state = c.get("/api/state").get_json()
        assert "stubborn" in state["premise"]
        assert state["sheet"][1]["label"] == "Hidden"
        too_long = c.post("/api/sheet", json={"fields": [_field(name, "p" * 500, True) for name in "ABC"]})
        assert too_long.status_code == 400
        no_label = c.post("/api/sheet", json={"fields": [_field("", "no label")]})
        assert no_label.status_code == 400
    assert "stubborn" in (dm.ROOT / SHEET_FILE).read_text(encoding="utf-8")


def test_new_campaign_from_campaign_carries_only_pinned_sheet_fields():
    root = dm.CAMPAIGNS_DIR / "old"
    root.mkdir(parents=True)
    (root / "history.jsonl").write_text("", encoding="utf-8")
    (root / "character.md").write_text("Mira", encoding="utf-8")
    (root / SHEET_FILE).write_text(json.dumps({"fields": [
        _field("Trait", "stubborn", True),
        _field("Hidden", "SECRET-DEBT", False),
    ]}), encoding="utf-8")
    with dm.app.test_client() as c:
        assert c.post("/api/campaigns", json={"action": "create", "name": "new", "from": "old"}).status_code == 200
    new = dm.CAMPAIGNS_DIR / "new"
    carried = (new / SHEET_FILE).read_text(encoding="utf-8")
    assert "stubborn" in carried
    assert "SECRET-DEBT" not in carried
    assert "SECRET-DEBT" not in (new / "premise.md").read_text(encoding="utf-8")
