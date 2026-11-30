"""Reproductions for the arc/pressure wiring problems seen in the saved campaigns.

Each test is marked xfail(strict=True): it documents the current behaviour and
turns into a failure (XPASS) once the bug is fixed, so the marker can be removed.
The assertions describe the desired outcome and allow either fix path where the
design is still open.
"""
import copy

import pytest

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


@pytest.mark.xfail(strict=True, reason="validate_arc accepts id-less pressure steps and the scheduler never fires them")
def test_loaded_pressure_step_without_status_is_scheduled_or_rejected(tmp_path):
    # Shape found in The Long Frost arc.json: steps carry at_minutes and effect only.
    a = copy.deepcopy(BASE)
    a["pressures"][0]["steps"] = [{"at_minutes": 60, "effect": "Scout seen"}]
    arc.save_arc(tmp_path, a)
    loaded = arc.load_arc(tmp_path)
    ok, _reason = arc.validate_arc(loaded)
    moves = arc.allowed_moves(loaded, "standard", turn=1)
    # An arc that validation rejects may be dropped; an arc it accepts must have its steps play.
    assert (not ok) or any(m.get("pressure_id") == "p1" for m in moves)


@pytest.mark.xfail(strict=True, reason="counter slip cannot pull an over-cap deadline back")
def test_counter_slip_respects_stretch_cap():
    # The cap is max(current, original * stretch), so a value already above the cap is kept.
    p = {"deadline_minutes": 480, "effective_deadline_minutes": 1600, "steps": []}
    arc.apply_counter_slip(p, "story", 100)
    assert p["effective_deadline_minutes"] <= int(480 * arc.DEADLINE_MAX_STRETCH["story"])


@pytest.mark.xfail(strict=True, reason="transition_act resolves an act while its beats are pending")
def test_act_does_not_resolve_with_pending_beats(tmp_path):
    arc.save_arc(tmp_path, copy.deepcopy(BASE))
    arc.transition_act(tmp_path, 1, chat_fn=lambda msgs, **kw: "[]", msg_idx=3, history=[])
    act = arc.load_arc(tmp_path)["acts"][0]
    pending = [b for b in act["beats"] if b["status"] == "pending"]
    assert act["status"] != "resolved" or not pending
