"""Persistent OpenAI-compatible provider profiles."""
import json
import pathlib
import re
import threading

import requests

from storage import atomic_write


class ProviderStore:
    def __init__(self, path, legacy_base_url="", legacy_api_key=""):
        self.path = pathlib.Path(path)
        self.lock = threading.RLock()
        self.providers = {}
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self.providers = data
            except (OSError, ValueError):
                self.providers = {}
        if not self.providers:
            self.providers = {"default": {"name": "Default", "base_url": legacy_base_url,
                                           "api_key": legacy_api_key}}
            self.save()

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(self.path, json.dumps(self.providers, indent=2, ensure_ascii=False), mode=0o600)

    def public(self):
        with self.lock:
            return [{"id": key, "name": value.get("name", key),
                     "base_url": value.get("base_url", ""),
                     "key_set": bool(value.get("api_key"))}
                    for key, value in self.providers.items()]

    def get(self, provider_id):
        with self.lock:
            return dict(self.providers.get(provider_id) or self.providers.get("default") or {})

    def update(self, data):
        name = str(data.get("name") or "").strip()[:80]
        base_url = str(data.get("base_url") or "").strip().rstrip("/")
        provider_id = str(data.get("id") or re.sub(r"[^a-z0-9_-]+", "-", name.lower()).strip("-"))[:40]
        if not provider_id or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", provider_id):
            raise ValueError("provider ID must use lowercase letters, numbers, hyphens or underscores")
        if not name or not base_url.startswith(("https://", "http://")):
            raise ValueError("provider name and an HTTP(S) base URL are required")
        with self.lock:
            old = self.providers.get(provider_id, {})
            key = str(data.get("api_key") or old.get("api_key") or "").strip()
            self.providers[provider_id] = {"name": name, "base_url": base_url, "api_key": key}
            self.save()
        return provider_id

    def delete(self, provider_id):
        if provider_id == "default":
            raise ValueError("the default provider cannot be deleted")
        with self.lock:
            if provider_id not in self.providers:
                raise KeyError(provider_id)
            del self.providers[provider_id]
            self.save()

    def models(self, provider_id, timeout=20):
        provider = self.get(provider_id)
        if not provider.get("base_url") or not provider.get("api_key"):
            raise ValueError("provider endpoint or API key is missing")
        response = requests.get(provider["base_url"].rstrip("/") + "/models",
                                headers={"Authorization": "Bearer " + provider["api_key"]},
                                timeout=timeout)
        response.raise_for_status()
        data = response.json()
        models = data.get("data", []) if isinstance(data, dict) else []
        return sorted({str(item["id"]) for item in models
                       if isinstance(item, dict) and item.get("id")})
