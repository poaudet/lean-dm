"""OOC responses may use a live lead but must not reveal hidden steering."""
import dm
import steering


def test_ooc_prompt_excludes_hidden_steering(monkeypatch, tmp_path):
    root = tmp_path / "campaigns" / dm.CAMPAIGN
    root.mkdir(parents=True)
    (root / "history.jsonl").write_text("", encoding="utf-8")
    (root / "premise.md").write_text("A city of fog.", encoding="utf-8")
    (root / "summary.md").write_text("", encoding="utf-8")
    (root / "ledger.json").write_text("[]", encoding="utf-8")
    steering.save_steering(root, {
        "objective": "HIDDEN-OBJECTIVE-321",
        "open_question": "HIDDEN-QUESTION-654",
        "active_hook": "A lantern burns in the empty window",
        "turns_since_progress": 3,
    })
    monkeypatch.setattr(dm.cfg, "_vals", {
        **dm.cfg._vals, "notes_routing": True, "api_key": "test", "model": "test-model",
        "steering_enabled": True,
    })
    captured = []

    def fake_chat(messages, **kwargs):
        captured.extend(messages)
        return "The lantern is the only visible lead."

    monkeypatch.setattr(dm, "chat_complete", fake_chat)
    dm.player_turn("// what should I investigate?")

    prompt = captured[-1]["content"]
    assert "A lantern burns in the empty window" in prompt
    assert "HIDDEN-OBJECTIVE-321" not in prompt
    assert "HIDDEN-QUESTION-654" not in prompt


def test_player_safe_steering_is_only_the_live_lead():
    state = {
        "objective": "HIDDEN-OBJECTIVE",
        "open_question": "HIDDEN-QUESTION",
        "active_hook": "A red ribbon hangs from the gate",
    }
    rendered = steering.render_player_steering(state)
    assert rendered == "Live lead: A red ribbon hangs from the gate"
    assert "HIDDEN" not in rendered
    assert "HIDDEN-OBJECTIVE" in steering.render_steering(state)
    assert "HIDDEN-QUESTION" in steering.render_steering(state)
