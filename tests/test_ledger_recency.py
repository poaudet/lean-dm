"""Ledger recency: the prompts state what the ledger has seen, and newer play wins."""
import json

import analyst
import dm
from ledger import render_ledger
from narrator_context import ledger_header

ENTRY = {"id": "wren", "kind": "player", "name": "Wren", "state": "at the lintel",
         "src": "dm", "msg": 59, "status": "active"}

BRIEF = {
    "intent": "act", "assessment": "She knocks.", "outcome": "clean",
    "plot_moves": [], "deferred": [], "keep_true": [],
    "narration": {"words": 120, "push": 0.5, "end": "question"},
    "clarify": None, "act_complete": False,
}


def _play(n):
    return [{"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"} for i in range(n)]


def _run_analyst(tmp_path, monkeypatch, **kwargs):
    monkeypatch.setattr(analyst.cfg, "_vals", {
        **analyst.cfg._vals, "api_key": "test", "model": "test", "analyst_enabled": True,
    })
    seen = {}

    def chat(messages, **_kw):
        seen["system"] = messages[0]["content"]
        seen["user"] = messages[1]["content"]
        return json.dumps(BRIEF)

    analyst.run_analyst(tmp_path, _play(80), "I knock.", [], [], chat,
                        premise="p", summary="s", ledger=[ENTRY], **kwargs)
    return seen


def test_render_ledger_is_unstamped_by_default_and_stamped_on_request():
    assert render_ledger([ENTRY]) == "[PLAYER]\n- Wren: at the lintel"
    assert "- Wren: at the lintel [m59]" in render_ledger([ENTRY], stamp=True)


def test_ledger_header_states_coverage():
    assert "it has seen messages 0–59 only" in ledger_header(60, 73)
    assert "Messages 60–72 are NEWER than the ledger" in ledger_header(60, 73)
    assert "it has seen no messages only" in ledger_header(0, 3)
    assert "up to date" in ledger_header(5, 5)
    assert "possibly behind" in ledger_header(None, 5)


def test_narrator_block_states_ledger_coverage_and_newer_play_wins(monkeypatch):
    dm.init_files()
    dm.LEDGER.write_text(json.dumps([ENTRY]), encoding="utf-8")
    dm.set_state(ledgered=60)
    monkeypatch.setattr(dm.cfg, "_campaign_vals", {})
    monkeypatch.setattr(dm.cfg, "_vals", {**dm.cfg._vals, "style_guard": False, "ledger_enabled": True})
    content = dm.build_context(_play(73))[-1]["content"]
    assert "it has seen messages 0–59 only" in content
    assert "Messages 60–72 are NEWER than the ledger" in content
    assert "- Wren: at the lintel [m59]" in content
    assert "the ledger wins" not in content
    assert content.endswith("--- end of ledger: now narrate the outcome of the player's action above.")


def test_analyst_prompt_states_ledger_coverage_and_uses_absolute_indices(monkeypatch, tmp_path):
    seen = _run_analyst(tmp_path, monkeypatch, ledger_through=60)
    user = seen["user"]
    assert "current through message 59" in user
    assert "- Wren: at the lintel [m59]" in user
    assert "messages from 60 on are NEWER than the ledger" in user
    assert "[79] " in user and "[0] " not in user
    assert "override unpinned ledger entries" in seen["system"]


def test_analyst_prompt_without_coverage_keeps_the_legacy_headers(monkeypatch, tmp_path):
    user = _run_analyst(tmp_path, monkeypatch)["user"]
    assert "CANON LEDGER (authoritative; [pinned] entries are immutable):" in user
    assert "RECENT PLAY (subordinate to ledger and summary):" in user
    assert "[m59]" not in user
