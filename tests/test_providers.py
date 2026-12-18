import json

import providers


def test_provider_secrets_are_not_public_and_blank_key_keeps_existing(tmp_path):
    store = providers.ProviderStore(tmp_path / "providers.json", "https://legacy.example/v1", "legacy-key")
    store.update({"id": "custom", "name": "Custom", "base_url": "https://custom.example/v1", "api_key": "secret"})
    store.update({"id": "custom", "name": "Custom", "base_url": "https://custom.example/v1", "api_key": ""})
    assert store.get("custom")["api_key"] == "secret"
    assert "secret" not in json.dumps(store.public())
    assert (tmp_path / "providers.json").stat().st_mode & 0o777 == 0o600


def test_provider_models_uses_bearer_key_and_sorts_ids(tmp_path, monkeypatch):
    store = providers.ProviderStore(tmp_path / "providers.json")
    store.update({"id": "custom", "name": "Custom", "base_url": "https://custom.example/v1", "api_key": "secret"})
    seen = {}

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"data": [{"id": "z-model"}, {"id": "a-model"}, {"name": "ignored"}]}

    def get(url, headers, timeout):
        seen.update(url=url, headers=headers, timeout=timeout)
        return Response()

    monkeypatch.setattr(providers.requests, "get", get)
    assert store.models("custom") == ["a-model", "z-model"]
    assert seen["url"] == "https://custom.example/v1/models"
    assert seen["headers"]["Authorization"] == "Bearer secret"


def test_provider_model_endpoint_does_not_expose_credentials(tmp_path, monkeypatch):
    import dm

    old = dm.providers
    dm.providers = providers.ProviderStore(tmp_path / "providers.json")
    dm.providers.update({"id": "custom", "name": "Custom", "base_url": "https://custom.example/v1", "api_key": "never-return"})
    monkeypatch.setattr(dm.providers, "models", lambda provider_id: ["model-a"])
    try:
        client = dm.app.test_client()
        listing = client.get("/api/providers").get_json()
        assert listing["providers"][0]["id"] == "default"
        custom = next(item for item in listing["providers"] if item["id"] == "custom")
        assert custom["key_set"] is True
        assert "never-return" not in json.dumps(listing)
        assert client.get("/api/providers/custom/models").get_json() == {"models": ["model-a"]}
        assert client.get("/api/providers/missing/models").status_code == 404
    finally:
        dm.providers = old


def test_chat_transport_uses_the_selected_provider(monkeypatch, tmp_path):
    import dm

    old_store = dm.providers
    old_values = dm.cfg._vals
    store = providers.ProviderStore(tmp_path / "providers.json")
    store.update({"id": "alpha", "name": "Alpha", "base_url": "https://alpha.example/v1", "api_key": "alpha-key"})
    dm.providers = store
    dm.cfg._vals = {**old_values, "model_provider": "alpha"}
    seen = []

    class Response:
        status_code = 200
        headers = {}
        text = ""

        def json(self):
            return {"choices": [{"message": {"content": "ok"}}]}

    def post(url, headers=None, json=None, timeout=None, stream=False):
        seen.append((url, headers["Authorization"]))
        return Response()

    monkeypatch.setattr(dm.requests, "post", post)
    try:
        dm._raw_post({"model": "alpha/model"})
        assert seen == [("https://alpha.example/v1/chat/completions", "Bearer alpha-key")]
    finally:
        dm.providers = old_store
        dm.cfg._vals = old_values


def test_provider_routes_save_redact_and_protect_assigned_profiles(tmp_path, monkeypatch):
    import dm

    old_store = dm.providers
    old_values = dm.cfg._vals
    dm.providers = providers.ProviderStore(tmp_path / "providers.json")
    dm.cfg._vals = {**old_values, "model_provider": "default", "fallback_provider": "default",
                    "scribe_provider": "default", "analyst_provider": "", "planner_provider": "",
                    "visual_provider": "", "image_provider": ""}
    try:
        client = dm.app.test_client()
        saved = client.post("/api/providers", json={
            "id": "secondary", "name": "Secondary", "base_url": "https://secondary.example/v1",
            "api_key": "private-key",
        })
        assert saved.status_code == 200
        assert "private-key" not in json.dumps(saved.get_json())
        dm.cfg._vals["analyst_provider"] = "secondary"
        assert client.delete("/api/providers/secondary").status_code == 409
        dm.cfg._vals["analyst_provider"] = ""
        assert client.delete("/api/providers/secondary").status_code == 200
    finally:
        dm.providers = old_store
        dm.cfg._vals = old_values


def test_model_client_routes_primary_and_fallback_to_their_selected_providers():
    from types import SimpleNamespace

    import model_client

    class ApiError(RuntimeError):
        pass

    calls = []

    class Response:
        def json(self):
            return {"choices": [{"message": {"content": "ok"}}]}

    def raw_post(payload, timeout=None, provider_id=None):
        calls.append((payload["model"], provider_id))
        if payload["model"] == "narrator":
            raise ApiError("primary unavailable")
        return Response()

    def with_fallback(call, primary, fallback=True):
        try:
            return call(primary)
        except ApiError:
            return call("backup")

    client = model_client.ModelClient(
        config=SimpleNamespace(model="narrator", model_provider="alpha", fallback_provider="beta"),
        api_error=ApiError, raw_post=raw_post, with_retries=lambda fn, retries=None: fn(),
        with_fallback=with_fallback, note_usage=lambda usage: None,
        narrator_extra=lambda: {}, retry_codes=(),
    )
    assert client.chat_complete([{"role": "user", "content": "hello"}]) == "ok"
    assert calls == [("narrator", "alpha"), ("backup", "beta")]
