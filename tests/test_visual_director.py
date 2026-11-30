"""tests/test_visual_director.py - pictures on demand: packet, description, prompt, clarification.

The model calls are replaced by fakes, so no test reaches a provider.
"""
import base64
import json

import pytest

import config
import dm
from campaign import (
    build_image_prompt,
    list_scene_indices,
    parse_scene,
    prune_scenes,
    read_scene,
    recent_exchanges,
    scene_messages,
    scene_packet,
    strip_code_fence,
    write_scene,
)

PNG = b"\x89PNG fake image bytes"
SCENE = {
    "subject": "Mira at the ferry rail, fog rising off the river",
    "setting": "a wooden ferry on a frozen river",
    "composition": "medium shot, low angle",
    "lighting": "grey dawn light",
    "mood": "tense and quiet",
    "style": "painterly",
    "characters": [{"name": "Mira", "appearance": "short dark hair, grey oilskin coat"}],
    "not_shown": ["the cargo"],
}


def _init(root):
    root.mkdir(parents=True, exist_ok=True)
    (root / "history.jsonl").write_text("", encoding="utf-8")
    (root / "undone.jsonl").write_text("", encoding="utf-8")
    (root / "summary.md").write_text("", encoding="utf-8")
    (root / "ledger.json").write_text("[]", encoding="utf-8")
    (root / "state.json").write_text(json.dumps({"folded": 0, "ledgered": 0}), encoding="utf-8")


def _setup(monkeypatch, enabled=True):
    _init(dm.ROOT)
    (dm.ROOT / "history.jsonl").write_text(
        json.dumps({"role": "user", "content": "I open the door."}) + "\n"
        + json.dumps({"role": "assistant", "content": "Frost rushes in. Mira grips the rail."}) + "\n",
        encoding="utf-8")
    dm.PREMISE.write_text("Mira, a ferry pilot.", encoding="utf-8")
    monkeypatch.setattr(dm.cfg, "_vals", {**dm.cfg._vals, "image_enabled": enabled,
                                          "image_model": "img-model", "visual_model": ""})
    calls = {"describe": 0, "ask": 0, "image": 0, "prompts": []}

    def fake_chat(messages, model=None, **kwargs):
        if messages[0]["content"].startswith("ROLE: You answer"):
            calls["ask"] += 1
            return "The fog is the river's, the light is dawn."
        calls["describe"] += 1
        return json.dumps(SCENE)

    def fake_image(prompt):
        calls["image"] += 1
        calls["prompts"].append(prompt)
        return PNG

    monkeypatch.setattr(dm, "chat_complete", fake_chat)
    monkeypatch.setattr(dm, "generate_image", fake_image)
    return calls


def test_recent_exchanges_takes_the_visible_turns_leading_to_the_reply():
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"} for i in range(8)]
    out = recent_exchanges(history, 7, count=2)
    assert len(out) == 4
    assert out[-1]["content"] == "m7"


def test_the_describer_sees_only_the_packet():
    packet = scene_packet("PREMISE-TEXT", "STYLE-TEXT",
                          [{"role": "user", "content": "U1"}, {"role": "assistant", "content": "A1"}], 1)
    user_text = scene_messages(packet)[1]["content"]
    assert "PREMISE-TEXT" in user_text and "STYLE-TEXT" in user_text and "A1" in user_text
    assert "SECRET" not in user_text


def test_parse_scene_and_build_the_prompt_in_code():
    scene = parse_scene(SCENE)
    prompt = build_image_prompt(scene)
    assert prompt.startswith("Illustration of one moment from a story.")
    assert "Character Mira: short dark hair, grey oilskin coat." in prompt
    assert "No text, captions, or logos in the image." in prompt
    assert build_image_prompt(scene) == prompt


def test_parse_scene_rejects_a_scene_without_a_subject():
    with pytest.raises(ValueError):
        parse_scene({"setting": "a river"})


def test_parse_scene_drops_characters_without_names():
    scene = parse_scene({"subject": "a door", "characters": [{"name": "", "appearance": "tall"}, {"name": "Tam"}]})
    assert scene["characters"] == [{"name": "Tam", "appearance": ""}]


def test_strip_code_fence_accepts_fenced_json():
    fence = "\x60" * 3
    assert strip_code_fence(fence + "json\n{\"a\": 1}\n" + fence) == "{\"a\": 1}"
    assert strip_code_fence("{\"a\": 1}") == "{\"a\": 1}"


def test_prune_keeps_earlier_pictures_and_removes_later_ones(tmp_path):
    for index in (0, 1, 2):
        write_scene(tmp_path, index, {"prompt": "p"})
        (tmp_path / "scenes" / str(index) / "image.png").write_bytes(PNG)
    assert list_scene_indices(tmp_path) == [0, 1, 2]
    prune_scenes(tmp_path, 2)
    assert list_scene_indices(tmp_path) == [0, 1]


def test_picture_is_made_and_served_with_its_packet(monkeypatch):
    calls = _setup(monkeypatch)
    with dm.app.test_client() as c:
        assert c.post("/api/scene/1").get_json() == {"ok": True}
        assert c.get("/api/scene/1/image").data == PNG
        state = c.get("/api/state").get_json()
    assert state["image_enabled"] is True
    assert state["scene_indices"] == [1]
    record = read_scene(dm.ROOT, 1)
    assert "Mira at the ferry rail" in record["prompt"]
    assert "Frost rushes in" in json.dumps(record["packet"])
    assert "Mira, a ferry pilot." in record["packet"]["premise"]
    assert calls["describe"] == 1 and calls["image"] == 1


def test_pictures_off_means_no_model_calls(monkeypatch):
    calls = _setup(monkeypatch, enabled=False)
    with dm.app.test_client() as c:
        assert c.post("/api/scene/1").status_code == 400
    assert calls["describe"] == 0 and calls["image"] == 0


def test_a_second_request_reuses_the_picture(monkeypatch):
    calls = _setup(monkeypatch)
    with dm.app.test_client() as c:
        c.post("/api/scene/1")
        assert c.post("/api/scene/1").get_json() == {"ok": True, "exists": True}
    assert calls["image"] == 1


def test_a_failed_picture_keeps_its_description_and_retry_reuses_the_prompt(monkeypatch):
    calls = _setup(monkeypatch)
    monkeypatch.setattr(dm, "generate_image", lambda prompt: (_ for _ in ()).throw(dm.ApiError("boom")))
    with dm.app.test_client() as c:
        assert c.post("/api/scene/1").status_code == 502
        assert read_scene(dm.ROOT, 1) is not None
        assert list_scene_indices(dm.ROOT) == []
        stored_prompt = read_scene(dm.ROOT, 1)["prompt"]
        good = []
        monkeypatch.setattr(dm, "generate_image", lambda prompt: good.append(prompt) or PNG)
        assert c.post("/api/scene/1").get_json() == {"ok": True}
    assert good == [stored_prompt]
    assert calls["describe"] == 1


def test_clarification_answers_and_never_changes_the_prompt(monkeypatch):
    _setup(monkeypatch)
    with dm.app.test_client() as c:
        c.post("/api/scene/1")
        before = read_scene(dm.ROOT, 1)["prompt"]
        answer = c.post("/api/scene/1/ask", json={"question": "Why is it grey?"}).get_json()
        assert answer["ok"] and "dawn" in answer["answer"]
        c.post("/api/scene/1", json={"prompt": "a different picture"})
        record = read_scene(dm.ROOT, 1)
    assert record["prompt"] == before
    assert record["qa"] == [{"q": "Why is it grey?", "a": "The fog is the river's, the light is dawn."}]


def test_a_question_without_a_picture_is_refused(monkeypatch):
    _setup(monkeypatch)
    with dm.app.test_client() as c:
        assert c.post("/api/scene/0/ask", json={"question": "hi"}).status_code == 404


def test_the_image_response_is_decoded_from_its_data_url(monkeypatch):
    _setup(monkeypatch)
    monkeypatch.setattr(dm.cfg, "_vals", {**dm.cfg._vals, "image_model": "img-model"})
    data_url = "data:image/png;base64," + base64.b64encode(PNG).decode()
    body = {"choices": [{"message": {"images": [{"image_url": {"url": data_url}}]}}]}

    class FakeResponse:
        def json(self):
            return body

    monkeypatch.setattr(dm, "_raw_post", lambda payload, stream=False, timeout=None: FakeResponse())
    assert dm.generate_image("a prompt") == PNG


def test_undo_removes_the_picture_of_the_undone_reply(monkeypatch):
    _setup(monkeypatch)
    with dm.app.test_client() as c:
        c.post("/api/scene/1")
    assert list_scene_indices(dm.ROOT) == [1]
    dm.undo_turn()
    assert list_scene_indices(dm.ROOT) == []
