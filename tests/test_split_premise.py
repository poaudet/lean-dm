"""tests/test_split_premise.py - character and lore as separate canon parts.

premise.md is derived from character.md and lore.md; the narrator still reads premise.md.
"""
import json

import dm
from campaign import compose_premise, sync_premise


def _init(root):
    root.mkdir(parents=True, exist_ok=True)
    (root / "history.jsonl").write_text("", encoding="utf-8")
    (root / "undone.jsonl").write_text("", encoding="utf-8")
    (root / "summary.md").write_text("", encoding="utf-8")
    (root / "ledger.json").write_text("[]", encoding="utf-8")
    (root / "state.json").write_text(json.dumps({"folded": 0, "ledgered": 0}), encoding="utf-8")


def test_compose_single_part_is_returned_verbatim():
    assert compose_premise("", "Old premise.") == "Old premise."
    assert compose_premise("Mira, a ferry pilot.", "   ") == "Mira, a ferry pilot."


def test_compose_labels_both_parts_in_order():
    text = compose_premise("Mira, a ferry pilot.", "A river city under frost.")
    assert text.index("CHARACTER") < text.index("LORE")
    assert "Mira, a ferry pilot." in text
    assert "A river city under frost." in text


def test_sync_removes_derived_premise_when_no_parts_remain(tmp_path):
    premise = tmp_path / "premise.md"
    premise.write_text("stale", encoding="utf-8")
    sync_premise(tmp_path / "character.md", tmp_path / "lore.md", premise)
    assert not premise.exists()


def test_legacy_premise_becomes_lore_on_load():
    _init(dm.ROOT)
    dm.PREMISE.write_text("A gritty tavern.", encoding="utf-8")
    dm.init_files()
    assert dm.LORE.read_text(encoding="utf-8") == "A gritty tavern."
    assert not dm.CHARACTER.exists()
    assert dm.PREMISE.read_text(encoding="utf-8") == "A gritty tavern."


def test_opening_message_pins_the_character_not_the_lore():
    _init(dm.ROOT)
    dm.HISTORY.write_text(
        json.dumps({"role": "user", "content": "Mira, a ferry pilot."}) + "\n"
        + json.dumps({"role": "assistant", "content": "The dock creaks."}) + "\n",
        encoding="utf-8",
    )
    dm.init_files()
    assert dm.CHARACTER.read_text(encoding="utf-8") == "Mira, a ferry pilot."
    assert not dm.LORE.exists()
    assert dm.PREMISE.read_text(encoding="utf-8") == "Mira, a ferry pilot."


def test_character_and_lore_endpoints_compose_the_premise():
    _init(dm.ROOT)
    with dm.app.test_client() as client:
        assert client.post("/api/character", json={"text": "Mira, a ferry pilot."}).get_json() == {"ok": True}
        assert client.post("/api/lore", json={"text": "A river city under frost."}).get_json() == {"ok": True}
        state = client.get("/api/state").get_json()
    assert dm.CHARACTER.read_text(encoding="utf-8") == "Mira, a ferry pilot."
    assert dm.LORE.read_text(encoding="utf-8") == "A river city under frost."
    assert state["character"] == "Mira, a ferry pilot."
    assert state["lore"] == "A river city under frost."
    assert "Mira, a ferry pilot." in state["premise"]
    assert "A river city under frost." in state["premise"]


def test_legacy_premise_endpoint_edits_the_lore():
    _init(dm.ROOT)
    with dm.app.test_client() as client:
        assert client.post("/api/premise", json={"text": "Old-style premise."}).get_json() == {"ok": True}
    assert dm.LORE.read_text(encoding="utf-8") == "Old-style premise."
    assert dm.PREMISE.read_text(encoding="utf-8") == "Old-style premise."


def test_saving_a_part_keeps_the_previous_version_as_backup():
    _init(dm.ROOT)
    dm.CHARACTER.write_text("Old character.", encoding="utf-8")
    with dm.app.test_client() as client:
        client.post("/api/character", json={"text": "New character."})
    assert (dm.ROOT / "character.md.bak").read_text(encoding="utf-8") == "Old character."
    assert dm.CHARACTER.read_text(encoding="utf-8") == "New character."
