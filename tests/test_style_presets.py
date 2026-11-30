"""tests/test_style_presets.py - built-in and custom writing style presets."""
import pytest

import config
import dm
from config import FIELDS, cfg, field_options, read_style_preset, style_names


@pytest.fixture
def styles(tmp_path, monkeypatch):
    builtin = tmp_path / "styles"
    custom = builtin / "custom"
    custom.mkdir(parents=True)
    (builtin / "noir.md").write_text("Built-in noir.", encoding="utf-8")
    (custom / "mystyle.md").write_text("My custom style.", encoding="utf-8")
    (custom / "noir.md").write_text("Try to replace noir.", encoding="utf-8")
    (custom / "Bad Name.md").write_text("bad", encoding="utf-8")
    (custom / "notes.txt").write_text("not a preset", encoding="utf-8")
    monkeypatch.setattr(config, "STYLES_DIR", builtin)
    monkeypatch.setattr(config, "CUSTOM_STYLES_DIR", custom)
    return builtin


def _style_field():
    return next(f for f in FIELDS if f["key"] == "style_preset")


def test_custom_presets_are_listed_and_bad_names_skipped(styles):
    names = style_names()
    assert "noir" in names and "mystyle" in names
    assert "Bad Name" not in names and "notes" not in names


def test_a_custom_file_cannot_replace_a_built_in_preset(styles):
    assert read_style_preset("noir") == "Built-in noir."


def test_custom_preset_text_is_read(styles):
    assert read_style_preset("mystyle") == "My custom style."
    assert read_style_preset("nope") == ""


def test_long_custom_preset_is_capped(styles):
    (styles / "custom" / "long.md").write_text("x" * (config.STYLE_MAX_CHARS + 500), encoding="utf-8")
    assert len(read_style_preset("long")) == config.STYLE_MAX_CHARS


def test_validation_and_options_follow_the_folders(styles):
    field = _style_field()
    assert "mystyle" in field_options(field)
    assert field_options(field)[0] == "none"
    assert cfg._coerce(field, "mystyle") == "mystyle"
    with pytest.raises(ValueError):
        cfg._coerce(field, "nope")


def test_settings_page_and_play_screen_see_the_new_preset(styles):
    dm.ROOT.mkdir(parents=True, exist_ok=True)
    (dm.ROOT / "history.jsonl").write_text("", encoding="utf-8")
    (dm.ROOT / "undone.jsonl").write_text("", encoding="utf-8")
    (dm.ROOT / "summary.md").write_text("", encoding="utf-8")
    (dm.ROOT / "ledger.json").write_text("[]", encoding="utf-8")
    (dm.ROOT / "state.json").write_text('{"folded": 0, "ledgered": 0}', encoding="utf-8")
    with dm.app.test_client() as c:
        fields = c.get("/api/config").get_json()["fields"]
        state = c.get("/api/state").get_json()
    options = next(f for f in fields if f["key"] == "style_preset")["options"]
    assert "mystyle" in options
    assert "mystyle" in state["style_presets"]
