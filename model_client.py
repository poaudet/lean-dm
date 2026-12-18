"""Chat completion and streaming client, with application transport injected."""
import json


class ModelClient:
    """Provider-neutral completion operations using the configured transport."""

    def __init__(self, *, config, api_error, raw_post, with_retries, with_fallback, note_usage,
                 narrator_extra, retry_codes):
        self.config = config
        self.api_error = api_error
        self.raw_post = raw_post
        self.with_retries = with_retries
        self.with_fallback = with_fallback
        self.note_usage = note_usage
        self.narrator_extra = narrator_extra
        self.retry_codes = retry_codes

    def chat_complete(self, messages, model=None, *, track=True, retries=None, fallback=True,
                      timeout=None, provider_id=None, **extra):
        """Keep timeout out of the provider payload and pass it to the transport."""
        def call(m):
            def go():
                primary_model = model or self.config.model
                selected_provider = provider_id or getattr(self.config, "model_provider", "default")
                if m != primary_model:
                    selected_provider = getattr(self.config, "fallback_provider", selected_provider)
                payload = {"model": m, "messages": messages, "stream": False, **extra}
                try:
                    response = self.raw_post(payload, timeout=timeout, provider_id=selected_provider)
                except TypeError as exc:
                    if "unexpected keyword argument 'provider_id'" not in str(exc):
                        raise
                    response = self.raw_post(payload, timeout=timeout)
                try:
                    data = response.json()
                except ValueError:
                    raise self.api_error("non-JSON response", retry=True)
                if data.get("error"):
                    error = data["error"]
                    code = error.get("code") if isinstance(error, dict) else None
                    raise self.api_error(
                        f"API error: {str(error)[:300]}", retry=code in self.retry_codes
                    )
                if track:
                    self.note_usage(data.get("usage"))
                message = ((data.get("choices") or [{}])[0].get("message")) or {}
                content = message.get("content")
                if not isinstance(content, str) or not content.strip():
                    raise self.api_error("model returned an empty reply", retry=True)
                return content
            return self.with_retries(go, retries)
        return self.with_fallback(call, model or self.config.model, fallback)

    def chat_stream(self, messages):
        """Stream the narrator reply to the terminal and return its complete text."""
        def open_stream(model):
            payload = {
                "model": model, "messages": messages, "stream": True,
                "stream_options": {"include_usage": True}, **self.narrator_extra(),
            }
            def post():
                selected_provider = getattr(self.config, "model_provider", "default")
                if model != self.config.model:
                    selected_provider = getattr(self.config, "fallback_provider", selected_provider)
                try:
                    return self.raw_post(payload, stream=True, provider_id=selected_provider)
                except TypeError as exc:
                    if "unexpected keyword argument 'provider_id'" not in str(exc):
                        raise
                    return self.raw_post(payload, stream=True)
            return self.with_retries(post)

        response = self.with_fallback(open_stream, self.config.model)
        text = ""
        try:
            for line in response.iter_lines():
                if not line or not line.startswith(b"data: "):
                    continue
                payload = line[6:].strip()
                if payload == b"[DONE]":
                    break
                try:
                    chunk = json.loads(payload)
                except json.JSONDecodeError:
                    continue
                if chunk.get("error"):
                    raise RuntimeError(f"API error mid-stream: {str(chunk['error'])[:300]}")
                self.note_usage(chunk.get("usage"))
                choices = chunk.get("choices") or []
                piece = ((choices[0].get("delta") or {}).get("content") or "") if choices else ""
                text += piece
                print(piece, end="", flush=True)
        finally:
            response.close()
        if not text.strip():
            raise RuntimeError("model returned an empty reply")
        return text


def chat_with_provider(chat_fn, messages, *, provider_id=None, **kwargs):
    """Pass provider routing when the injected chat function supports it."""
    try:
        return chat_fn(messages, provider_id=provider_id, **kwargs)
    except TypeError as exc:
        if "unexpected keyword argument 'provider_id'" not in str(exc):
            raise
        return chat_fn(messages, **kwargs)
