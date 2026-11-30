"""Regression tests for the arc wiring fixes (pressure steps, deadline cap, act gate)."""
import copy

import arc

BASE = {
    "version": 1, "revision": 0, "central_question": "Q?", "act": 1,
    "clock": {"minutes": 100},
    "acts": [{"n": 1, "status": "active", "goal": "g",
              "beats": [
                  {"id": "a1b1", "hook": "h1", "text": "x", "status": "pending"},
                  {"id": "a1b2", "hook": "h2", "text": "y", "status": "pending"},
                  {"id": "a1b3", "hook": "h3", "text": "z", "status": "pending"},
              ],
              "outcomes": []}],
    "pressures": [{
        "id": "p1", "antagonist": "Cult", "goal": "Kill the witness", "status": "active",
        "steps": [{"id": "p1.s1", "at_minutes": 60, "effect": "Scout seen", "status": "pending"}],
        "deadline_minutes": 300, "effective_deadline_minutes": 300,
    }],
}


def _chat(msgs, **kw):
    return "[]"


def test_loaded_pressure_step_without_status_is_scheduled(tmp_path):
    # Shape found in The Long Frost arc.json: steps carry at_minutes and effect only.
    a = copy.deepcopy(BASE)
    a["pressures"][0]["steps"] = [{"at_minutes": 60, "effect": "Scout seen"}]
    arc.save_arc(tmp_path, a)
    loaded = arc.load_arc(tmp_path)
    assert loaded["pressures"][0]["steps"][0]["id"] == "p1.s1"
    assert loaded["pressures"][0]["steps"][0]["status"] == "pending"
    moves = arc.allowed_moves(loaded, "standard", turn=1)
    assert any(m.get("pressure_id") == "p1" for m in moves)


def test_counter_slip_respects_stretch_cap():
    p = {"deadline_minutes": 480, "effective_deadline_minutes": 1600, "steps": []}
    arc.apply_counter_slip(p, "story", 100)
    assert p["effective_deadline_minutes"] <= int(480 * arc.DEADLINE_MAX_STRETCH["story"])


def test_act_does_not_resolve_with_pending_beats(tmp_path):
    arc.save_arc(tmp_path, copy.deepcopy(BASE))
    arc.transition_act(tmp_path, 1, chat_fn=_chat, msg_idx=3, history=[])
    act = arc.load_arc(tmp_path)["acts"][0]
    assert act["status"] == "active"


def test_act_resolves_when_all_beats_done(tmp_path):
    a = copy.deepcopy(BASE)
    for b in a["acts"][0]["beats"]:
        b["status"] = "done"
    arc.save_arc(tmp_path, a)
    arc.transition_act(tmp_path, 1, chat_fn=_chat, msg_idx=3, history=[])
    assert arc.load_arc(tmp_path)["acts"][0]["status"] == "resolved"


def test_forced_transition_resolves_with_pending_beats(tmp_path):
    arc.save_arc(tmp_path, copy.deepcopy(BASE))
    arc.transition_act(tmp_path, 1, chat_fn=_chat, msg_idx=3, history=[], forced=True)
    assert arc.load_arc(tmp_path)["acts"][0]["status"] == "resolved"
