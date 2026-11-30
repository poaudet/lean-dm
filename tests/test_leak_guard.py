"""The hidden objective must never reach the narrator or the player's state."""
import inspect

import narrator_context
import prompts
import steering


def test_narrator_prompt_has_no_steering_input():
    assert "CURRENT STEERING" not in prompts.DEFAULT_SYSTEM


def test_narrator_context_takes_no_steering():
    assert "steering" not in inspect.signature(narrator_context.assemble_context).parameters


def test_player_state_never_carries_plan_text():
    fields = steering.player_fields({"objective": "SECRET-OBJECTIVE", "open_question": "SECRET-QUESTION"})
    assert "SECRET-OBJECTIVE" not in repr(fields)
    assert "SECRET-QUESTION" not in repr(fields)
