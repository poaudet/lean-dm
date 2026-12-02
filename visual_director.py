"""On-demand visual director workflow, independent of Flask and the turn engine."""
import base64
import json


class VisualDirector:
    """Run visual-director operations with dependencies supplied by the application."""

    def __init__(self, *, config, root, premise, read_file, load_history, chat_complete,
                 raw_post, with_retries, api_error, read_style_preset, recent_exchanges,
                 scene_packet, scene_messages, parse_scene, strip_code_fence,
                 build_image_prompt, write_scene, read_scene, scene_image_path, ask_messages,
                 image_generator=None):
        self.config = config
        self.root = root
        self.premise = premise
        self.read_file = read_file
        self.load_history = load_history
        self.chat_complete = chat_complete
        self.raw_post = raw_post
        self.with_retries = with_retries
        self.api_error = api_error
        self.read_style_preset = read_style_preset
        self.recent_exchanges = recent_exchanges
        self.scene_packet = scene_packet
        self.scene_messages = scene_messages
        self.parse_scene = parse_scene
        self.strip_code_fence = strip_code_fence
        self.build_image_prompt = build_image_prompt
        self.write_scene = write_scene
        self.read_scene = read_scene
        self.scene_image_path = scene_image_path
        self.ask_messages = ask_messages
        self.image_generator = image_generator or self.generate_image

    def visual_model(self):
        return self.config.visual_model or self.config.model

    def scene_style_text(self):
        parts = []
        if self.config.style_enabled and self.config.style_preset and self.config.style_preset != "none":
            preset_text = self.read_style_preset(self.config.style_preset)
            if preset_text:
                parts.append(preset_text)
        if self.config.style_enabled and self.config.style_notes.strip():
            parts.append(self.config.style_notes.strip())
        return "\n".join(parts)

    def generate_image(self, prompt):
        """Ask the image model for one picture; returns the image bytes."""
        if not self.config.image_model:
            raise self.api_error("no image model is set in Settings")
        if self.config.image_api in ("images", "openrouter"):
            return self.generate_image_via_images(prompt)
        payload = {"model": self.config.image_model, "messages": [{"role": "user", "content": prompt}],
                   "modalities": ["image", "text"], "stream": False}

        def go():
            response = self.raw_post(payload, timeout=180)
            try:
                data = response.json()
            except ValueError:
                raise self.api_error("non-JSON image response", retry=True)
            if not isinstance(data, dict):
                raise self.api_error("unexpected image response")
            if data.get("error"):
                raise self.api_error(f"image API error: {str(data['error'])[:300]}")
            message = ((data.get("choices") or [{}])[0].get("message")) or {}
            images = message.get("images") or []
            url = ""
            if images and isinstance(images[0], dict):
                url = str(((images[0].get("image_url") or {}).get("url")) or "")
            if not url.startswith("data:image/") or ";base64," not in url:
                raise self.api_error("the image model returned no picture")
            try:
                return base64.b64decode(url.split(";base64,", 1)[1])
            except ValueError:
                raise self.api_error("the picture data was not valid base64")

        return self.with_retries(go)

    def generate_image_via_images(self, prompt):
        """OpenAI-style /images/generations or OpenRouter /images: the picture comes back as base64 in data[0]."""
        payload = {"model": self.config.image_model, "prompt": prompt, "n": 1, "response_format": "b64_json"}
        path = "/images" if self.config.image_api == "openrouter" else "/images/generations"

        def go():
            response = self.raw_post(payload, timeout=180, path=path)
            try:
                data = response.json()
            except ValueError:
                raise self.api_error("non-JSON image response", retry=True)
            if not isinstance(data, dict):
                raise self.api_error("unexpected image response")
            if data.get("error"):
                raise self.api_error(f"image API error: {str(data['error'])[:300]}")
            items = data.get("data") or []
            encoded = items[0].get("b64_json") if items and isinstance(items[0], dict) else None
            if not isinstance(encoded, str) or not encoded:
                raise self.api_error("the image model returned no picture")
            try:
                return base64.b64decode(encoded)
            except ValueError:
                raise self.api_error("the picture data was not valid base64")

        return self.with_retries(go)

    def make_scene(self, index):
        """Describe one narrator reply and make its picture; reuse a saved prompt on retry."""
        existing = self.read_scene(self.root, index)
        if existing and existing.get("prompt") and existing.get("packet"):
            packet, scene, prompt = existing["packet"], existing["scene"], existing["prompt"]
        else:
            history = self.load_history()
            if index < 0 or index >= len(history) or history[index]["role"] != "assistant":
                raise LookupError("no narrator reply at that index")
            packet = self.scene_packet(self.read_file(self.premise), self.scene_style_text(),
                                      self.recent_exchanges(history, index), index)
            raw = self.chat_complete(self.scene_messages(packet), model=self.visual_model(), track=False)
            scene = self.parse_scene(json.loads(self.strip_code_fence(raw)))
            prompt = self.build_image_prompt(scene)
            self.write_scene(self.root, index, {"packet": packet, "scene": scene, "prompt": prompt, "qa": []})
        self.scene_image_path(self.root, index).write_bytes(self.image_generator(prompt))
        return scene

    def ask_scene(self, index, question):
        """Answer a question about the picture without changing its prompt or image."""
        record = self.read_scene(self.root, index)
        if record is None:
            raise LookupError("no picture for that reply")
        qa = record.get("qa") or []
        messages = self.ask_messages(record["packet"], record["scene"], record["prompt"], qa, question)
        answer = self.chat_complete(messages, model=self.visual_model(), track=False).strip()
        record["qa"] = qa + [{"q": question, "a": answer}]
        self.write_scene(self.root, index, record)
        return answer
