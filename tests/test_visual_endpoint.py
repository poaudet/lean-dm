"""tests/test_visual_endpoint.py - the visual director's own endpoint, key and image API.

HTTP is replaced by a fake, so no test reaches a provider.
"""
import base64
import json

import pytest

import config
import dm

PNG = b"\x89PNG fake image bytes"


def _set(monkeypatch, **changes):
    monkeypatch.setattr(dm.cfg, "_vals", {**dm.cfg._vals, **changes})


def _fake_post(monkeypatch, body):
    seen = []

    class Resp:
        status_code = 200
        headers = {}
        text = json.dumps(body)

        def json(self):
            return body

    def post(url, headers=None, json=None, timeout=None, stream=False):
        seen.append({"url": url, "auth": headers["Authorization"], "payload": json})
        return Resp()

    monkeypatch.setattr(dm.requests, "post", post)
    return seen


def test_visual_calls_fall_back_to_the_narrator_endpoint_and_key(monkeypatch):
    _set(monkeypatch, base_url="https://main.example/v1", api_key="main-key",
         visual_base_url="", visual_api_key="")
    seen = _fake_post(monkeypatch, {})
    assert dm.visual_endpoint_set() is False
    dm._visual_raw_post({"model": "m"})
    assert seen[0]["url"] == "https://main.example/v1/chat/completions"
    assert seen[0]["auth"] == "Bearer main-key"


def test_visual_endpoint_and_key_are_used_when_set(monkeypatch):
    _set(monkeypatch, base_url="https://main.example/v1", api_key="main-key",
         visual_base_url="https://img.example/api/", visual_api_key="visual-key")
    seen = _fake_post(monkeypatch, {})
    assert dm.visual_endpoint_set() is True
    dm._visual_raw_post({"model": "m"})
    assert seen[0]["url"] == "https://img.example/api/chat/completions"
    assert seen[0]["auth"] == "Bearer visual-key"


def test_visual_key_falls_back_when_only_the_endpoint_is_set(monkeypatch):
    _set(monkeypatch, base_url="https://main.example/v1", api_key="main-key",
         visual_base_url="https://img.example/v1", visual_api_key="")
    seen = _fake_post(monkeypatch, {})
    dm._visual_raw_post({"model": "m"})
    assert seen[0]["url"] == "https://img.example/v1/chat/completions"
    assert seen[0]["auth"] == "Bearer main-key"


def test_visual_chat_completion_goes_to_the_visual_endpoint(monkeypatch):
    _set(monkeypatch, visual_base_url="https://img.example/v1", visual_api_key="visual-key",
         visual_model="vis-model")
    seen = _fake_post(monkeypatch, {"choices": [{"message": {"content": "a scene"}}]})
    assert dm._visual_chat_complete([{"role": "user", "content": "hi"}], model="vis-model",
                                    track=False) == "a scene"
    assert seen[0]["url"] == "https://img.example/v1/chat/completions"
    assert seen[0]["payload"]["model"] == "vis-model"


def test_images_api_posts_to_images_and_decodes_base64(monkeypatch):
    _set(monkeypatch, image_api="images", image_model="gen-model",
         visual_base_url="https://api.example/v1", visual_api_key="visual-key")
    seen = _fake_post(monkeypatch, {"data": [{"b64_json": base64.b64encode(PNG).decode()}]})
    assert dm.generate_image("a prompt") == PNG
    assert seen[0]["url"] == "https://api.example/v1/images/generations"
    assert seen[0]["auth"] == "Bearer visual-key"
    assert seen[0]["payload"] == {"model": "gen-model", "prompt": "a prompt", "n": 1,
                                  "response_format": "b64_json"}


def test_chat_api_still_reads_the_picture_from_the_message(monkeypatch):
    _set(monkeypatch, image_api="chat", image_model="img-model",
         visual_base_url="https://api.example/v1", visual_api_key="visual-key")
    data_url = "data:image/png;base64," + base64.b64encode(PNG).decode()
    seen = _fake_post(monkeypatch, {"choices": [{"message": {"images": [{"image_url": {"url": data_url}}]}}]})
    assert dm.generate_image("a prompt") == PNG
    assert seen[0]["url"] == "https://api.example/v1/chat/completions"
    assert seen[0]["payload"]["modalities"] == ["image", "text"]


def test_images_api_error_is_reported(monkeypatch):
    _set(monkeypatch, image_api="images", image_model="gen-model")
    _fake_post(monkeypatch, {"error": {"message": "bad request"}})
    with pytest.raises(dm.ApiError, match="image API error"):
        dm.generate_image("a prompt")


def test_images_api_without_base64_is_refused(monkeypatch):
    _set(monkeypatch, image_api="images", image_model="gen-model")
    _fake_post(monkeypatch, {"data": [{"url": "https://example.com/p.png"}]})
    with pytest.raises(dm.ApiError, match="returned no picture"):
        dm.generate_image("a prompt")


def test_image_api_rejects_an_unknown_choice(tmp_path):
    cfg = config.Config(tmp_path / "settings.json")
    assert cfg.update({"image_api": "gemini"}) == {"image_api": "must be one of: chat, images, openrouter"}
    assert cfg.update({"image_api": "images"}) == {}


def test_visual_api_key_is_stored_but_never_sent_to_the_browser(tmp_path):
    cfg = config.Config(tmp_path / "settings.json")
    assert cfg.update({"visual_api_key": "sk-visual-secret"}) == {}
    public = cfg.public()
    assert public["secret_set"]["visual_api_key"] is True
    assert "sk-visual-secret" not in json.dumps(public)


def test_reset_keeps_the_visual_key(tmp_path):
    cfg = config.Config(tmp_path / "settings.json")
    cfg.update({"visual_api_key": "sk-visual-secret", "visual_base_url": "https://img.example/v1"})
    cfg.reset()
    assert cfg.visual_api_key == "sk-visual-secret"
    assert cfg.visual_base_url == ""


def test_openrouter_images_posts_to_its_images_path(monkeypatch):
    _set(monkeypatch, image_api="openrouter", image_model="bytedance-seed/seedream-4.5",
         visual_base_url="https://openrouter.ai/api/v1", visual_api_key="or-key")
    seen = _fake_post(monkeypatch, {"created": 1748372400,
                                    "data": [{"media_type": "image/png", "b64_json": base64.b64encode(PNG).decode()}]})
    assert dm.generate_image("a prompt") == PNG
    assert seen[0]["url"] == "https://openrouter.ai/api/v1/images"
    assert seen[0]["auth"] == "Bearer or-key"
    assert seen[0]["payload"] == {"model": "bytedance-seed/seedream-4.5", "prompt": "a prompt", "n": 1,
                                  "response_format": "b64_json"}
