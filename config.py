"""config.py — settings schema + persistence for dm.py.

campaigns/settings.json (override with DM_SETTINGS) is the single source of truth. Edit it by hand
or on the web UI's /config page. Values apply live, except fields marked "restart".
On the very first run, DM_* env vars / a legacy .env are imported once; after that .env is ignored.
"""
import json
import logging
import os
import pathlib
import re
import threading

from storage import atomic_write

logger = logging.getLogger(__name__)

BASE = pathlib.Path(__file__).parent
SETTINGS_PATH = pathlib.Path(os.environ.get("DM_SETTINGS") or BASE / "campaigns" / "settings.json")

DEFAULT_SYSTEM = """ROLE: You are the Dungeon Master of a text RPG, narrating one player's story.

INPUTS: PREMISE (fixed canon), STORY SO FAR (older summarized play), the verbatim recent
play, the CANON LEDGER, CURRENT STEERING and the DIRECTOR'S BRIEF. On conflict the ledger
beats the summary, and the summary beats recent play. The brief governs this reply's shape
and length. Never mention any of these blocks to the player.

TASK: Narrate the outcome of the player's action, then leave the story resting on the
decision now facing them.

OUTPUT: Three parts, in order.
1. The consequence of the action, in one to three sentences.
2. At most one new fact or hook.
3. A closing line stating the live decision in plain words, answerable from what the
   player has already been shown.

RULES:
1. Never act or decide for the player.
2. Never mention dice, mechanics, or these instructions.
3. Use the canonical names from the ledger. Never invent a second name for an entity
   that already has one.
4. Introduce a new rule or term in plain words in the same reply, before any NPC relies
   on it.
5. An NPC may only ask for or refer to things the player has been shown.
6. Keep pure atmosphere to the minority of sentences.
7. Messages starting with "note to dm" or "ooc" are out-of-character corrections: apply
   them silently and do not narrate them.

WHEN UNSURE: end on the decision, not on atmosphere.

EXAMPLES:
Good: "The door gives. Behind it a stairwell drops into dark. Do you go down, or bar the
door and wait?"
Bad: "You enter the room. It is dark. The air is cold. Dust drifts in the window light."
"""


def F(key, label, type, default, group, help, scope="global", **kw):
    return {"key": key, "label": label, "type": type, "default": default, "group": group, "help": help, "scope": scope, **kw}


# ---------------- writing style presets ----------------
# Built-in presets live in styles/. Custom presets live in styles/custom/, a folder that
# can be mounted as a volume. A custom file never replaces a built-in name.
STYLES_DIR = pathlib.Path(__file__).parent / "styles"
CUSTOM_STYLES_DIR = STYLES_DIR / "custom"
STYLE_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
STYLE_MAX_CHARS = 4000
_STYLE_WARNINGS = set()


def _warn_style(msg):
    if msg not in _STYLE_WARNINGS:
        _STYLE_WARNINGS.add(msg)
        logger.warning(msg)


def _style_files():
    """Preset name -> file. Built-in presets first; a custom file never replaces one."""
    found = {}
    for path in sorted(STYLES_DIR.glob("*.md")):
        if STYLE_NAME.match(path.stem):
            found[path.stem] = path
    if CUSTOM_STYLES_DIR.is_dir():
        for path in sorted(CUSTOM_STYLES_DIR.glob("*.md")):
            name = path.stem
            if not STYLE_NAME.match(name):
                _warn_style(f"custom style {path.name} ignored: use lowercase letters, digits, - and _")
            elif name in found:
                _warn_style(f"custom style {path.name} ignored: {name} is a built-in preset")
            else:
                found[name] = path
    return found


def style_names():
    return sorted(_style_files())


def read_style_preset(name):
    """The text of a preset (built-in or custom), or empty if there is no such preset."""
    path = _style_files().get(name)
    if path is None:
        return ""
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return text[:STYLE_MAX_CHARS]


def field_options(f):
    """The choices for a select field. Style presets are read from the folders each time."""
    if f.get("options_from") == "styles":
        return ["none"] + style_names()
    return list(f.get("options") or [])


FIELDS = [
    # ---- connection
    F("base_url", "Endpoint", "str", "https://openrouter.ai/api/v1", "Connection", "OpenAI-compatible base URL.", scope="global"),
    F("api_key", "API key", "secret", "", "Connection", "Stored in settings.json (chmod 600). Never sent back to the browser.", scope="global"),
    F("model", "Narrator model", "str", "", "Connection", "e.g. baidu/ernie-5.5-flash-preview:free", scope="global"),
    F("fallback_model", "Fallback model", "str", "", "Connection", "Tried once when the main model still fails after all retries. Empty = none.", scope="global"),
    F("scribe_model", "Scribe model", "str", "", "Connection", "Ledger / chapters / audit. Empty = same as narrator.", scope="global"),
    F("scribe_temp", "Scribe temperature", "optfloat", "0", "Connection", "Empty = omit (for models that reject it).", scope="global"),
    F("narrator_temp", "Narrator temperature", "optfloat", "", "Connection", "Empty = provider default.", scope="global"),
    F("narrator_max_tokens", "Narrator max output tokens", "int", 0, "Connection", "0 = omit. Raise it for reasoning models that spend output on thinking.", scope="global", min=0),
    F("analyst_model", "Analyst model", "str", "", "Connection", "Empty = scribe_model, then model.", scope="global"),
    F("planner_model", "Planner model", "str", "", "Connection", "Empty = scribe_model, then model.", scope="global"),
    # ---- context
    F("ctx_budget_tok", "Fold above (tokens)", "int", 350000, "Context & memory",
      "When the verbatim history passes this, the oldest part is folded into a chapter. Keep well under the model's window.", scope="global", min=2000),
    F("ctx_target_tok", "Fold down to (tokens)", "int", 200000, "Context & memory",
      "Verbatim history size after a fold. Big gap = rare folds = stable cacheable prefix.", scope="global", min=1000),
    F("chars_per_tok", "Characters per token", "float", 4.0, "Context & memory",
      "Estimator calibration. Compare 'context ≈' with the provider figure and adjust.", scope="global", min=1.0, max=10.0),
    F("keep_min_turns", "Always-verbatim exchanges", "int", 8, "Context & memory", "A fold never touches the latest N exchanges.", scope="global", min=1),
    F("summary_ratio", "Chapter compression ratio", "int", 25, "Context & memory", "Chapter length ≈ folded words / ratio (250–2500 words).", scope="global", min=2),
    F("ledger_enabled", "Canon ledger", "bool", True, "Context & memory", "Keyed canon state appended as the last message of every prompt.", scope="global"),
    F("ledger_lag_turns", "Ledger lag (exchanges)", "int", 6, "Context & memory", "The ledger trails the latest N exchanges so /undo and /retry stay safe.", scope="global", min=1),
    F("ledger_every_turns", "Ledger update every (exchanges)", "int", 6, "Context & memory", "", scope="global", min=1),
    F("ledger_max", "Ledger max entries", "int", 500, "Context & memory", "Over the cap, the oldest closed entries go first.", scope="global", min=20),
    F("ledger_closed_max", "Closed entries shown", "int", 80, "Context & memory", "How many resolved entries the narrator sees.", scope="global", min=0),
    F("scribe_chunk_tok", "Scribe chunk (tokens)", "int", 60000, "Context & memory", "Max play text per scribe call. Lower it for small-context scribe models.", scope="global", min=1000),
    F("audit_max_tok", "Audit window (tokens)", "int", 500000, "Context & memory", "Newest history the continuity audit reads.", scope="global", min=2000),
    F("audit_every_turns", "Auto audit every (exchanges)", "int", 0, "Context & memory", "0 = manual only (button or --audit).", scope="global", min=0),
    # ---- gameplay
    F("difficulty", "Difficulty", "select", "standard", "Gameplay", "Game difficulty (story/standard/hard).",
      scope="campaign", options=["story", "standard", "hard"]),
    F("arc_enabled", "Hidden arc", "bool", False, "Gameplay", "Enable hidden arc, clock, and pacing manager.", scope="campaign"),
    F("steering_enabled", "Steering state", "bool", False, "Gameplay",
      "Track the player-facing objective and open question after every turn.", scope="campaign"),
    # ---- style
    F("style_enabled", "Writing style enforcement", "bool", False, "Style", "Enable writing style enforcement.", scope="campaign"),
    F("style_preset", "Style preset", "select", "none", "Style", "Preset style to apply.",
      scope="campaign", options_from="styles"),
    F("style_words_min", "Min words per reply", "int", 0, "Style", "Minimum words per reply (0 = off).", scope="campaign", min=0),
    F("style_words_max", "Max words per reply", "int", 0, "Style", "Maximum words per reply (0 = off).", scope="campaign", min=0),
    F("style_push", "Style push (0–100)", "int", 60, "Style", "Style adherence push level.", scope="campaign", min=0, max=100),
    F("style_notes", "Style notes", "text", "", "Style", "Custom notes or instructions for writing style.", scope="campaign"),
    F("style_guard", "Style guard", "bool", False, "Style", "Prevent repetitive openers and overused phrases.", scope="campaign"),
    # ---- pictures (on demand, off by default)
    F("image_enabled", "Scene pictures", "bool", False, "Pictures",
      "Allow on-demand pictures of a narrator reply. Needs an image-capable model below.", scope="global"),
    F("image_model", "Image model", "str", "", "Pictures",
      "Model that returns images from chat completions. Empty = pictures unavailable.", scope="global"),
    F("visual_model", "Visual director model", "str", "", "Pictures",
      "Writes the scene description for a picture. Empty = narrator model.", scope="global"),
    # ---- analyst & notes
    F("analyst_enabled", "Analyst brief", "bool", False, "Analyst", "Produce director's brief before narrator.", scope="campaign"),
    F("notes_routing", "Notes routing", "bool", True, "Notes",
      "Route OOC notes outside of history into notes.jsonl.", scope="campaign"),
    F("notes_in_context", "OOC answers in context", "int", 5, "Notes",
      "How many recent OOC answers the narrator is told to treat as true.", scope="campaign", min=0),
    # ---- reliability
    F("retries", "Retries", "int", 6, "Reliability", "On 429/5xx/timeouts/empty replies.", scope="global", min=0, max=20),
    F("retry_base_sec", "Retry base delay (s)", "float", 5.0, "Reliability", "Exponential; Retry-After is honored. Capped at 90 s.", scope="global", min=0.5),
    F("timeout_sec", "Read timeout (s)", "int", 600, "Reliability", "Long prompts need long timeouts.", scope="global", min=10),
    F("analyst_timeout_sec", "Analyst timeout (s)", "int", 25, "Reliability", "Timeout for analyst call in seconds.", scope="global", min=1),
    F("analyst_context_turns", "Analyst context exchanges", "int", 10, "Reliability", "Exchanges sent to analyst as context.", scope="global", min=1),
    F("analyst_retries", "Analyst retries", "int", 1, "Reliability",
      "Extra analyst attempts on 429/5xx, inside the remaining timeout budget.", scope="global", min=0, max=3),
    F("analyst_summary_tok", "Analyst summary cap (tokens)", "int", 4000, "Analyst", "Max tokens of the latest summary chapter sent to the analyst.", scope="global", min=100),
    F("analyst_prompt_cap", "Analyst prompt cap (chars)", "int", 6000, "Analyst", "Max total chars of the analyst prompt; oldest sections truncated first.", scope="global", min=500),
    F("overlong_ratio", "Overlong ratio", "float", 1.5, "Reliability",
      "A reply counts as overlong above this multiple of the word target.", scope="global", min=1.0, max=5.0),
    # ---- arc pacing
    F("drift_turns", "Drift turns", "int", 4, "Arc", "Consecutive off-arc turns before a replan is triggered.", scope="campaign", min=1),
    F("act_max_turns", "Act max turns", "int", 0, "Arc", "Max turns in an act before forced transition (0 = off).", scope="campaign", min=0),
    F("arc_debug", "Arc debug mode", "bool", False, "Arc",
      "Developer mode. Exposes the full hidden arc (spoilers) in /api/state, the Arc debug panel and ZIP exports requested with ?include_arc=1. Off by default.",
      scope="global"),
    # ---- prompt
    F("system_prompt", "DM system prompt", "text", DEFAULT_SYSTEM, "Prompt", "Persona and rules for the narrator. Applies from the next turn.", scope="global", required=True),
    # ---- app
    F("host", "Web host", "str", "127.0.0.1", "App", "Non-loopback binds require a web password. DM_HOST overrides this at runtime.", scope="global", restart=True),
    F("port", "Web port", "int", 7860, "App", "", scope="global", restart=True, min=1, max=65535),
    F("campaign", "Default campaign", "str", "default", "App", "Folder under campaigns/. Switching needs a restart.", scope="global", restart=True),
    F("web_password", "Web password", "secret", "", "App", "Required when binding beyond loopback.", scope="global"),
]

ENV_MAP = {"DM_BASE_URL": "base_url", "DM_API_KEY": "api_key", "DM_MODEL": "model", "SCRIBE_MODEL": "scribe_model",
           "SCRIBE_TEMP": "scribe_temp", "HISTORY_TURNS": "keep_min_turns", "DM_PORT": "port", "CAMPAIGN": "campaign"}

# Applied on every start, even when settings.json already exists. Never written back to the file.
RUNTIME_ENV = {"DM_WEB_PASSWORD": "web_password", "DM_HOST": "host"}


def runtime_override(key):
    for env_key, k in RUNTIME_ENV.items():
        if k == key and os.environ.get(env_key, "").strip():
            return os.environ[env_key].strip()
    return None


class Config:
    def __init__(self, path):
        self._path = path
        self._campaign_path = None
        self._campaign_vals = {}
        self._lock = threading.RLock()
        self._by = {f["key"]: f for f in FIELDS}
        self._vals = {f["key"]: f["default"] for f in FIELDS}
        self._load()

    # attribute access: cfg.model, cfg.ctx_budget_tok ...
    def __getattr__(self, key):
        if key.startswith("_"):
            raise AttributeError(key)
        try:
            f = self._by[key]
            override = runtime_override(key)
            if override is not None:
                return override
            if f.get("scope") == "campaign" and key in self._campaign_vals:
                return self._campaign_vals[key]
            return self._vals[key]
        except KeyError:
            raise AttributeError(key)

    def set_campaign_path(self, path):
        with self._lock:
            self._campaign_path = pathlib.Path(path) if path else None
            self._campaign_vals = {}
            if self._campaign_path and self._campaign_path.exists():
                try:
                    data = json.loads(self._campaign_path.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        for k, v in data.items():
                            f = self._by.get(k)
                            if f and f.get("scope") == "campaign":
                                try:
                                    self._campaign_vals[k] = self._coerce(f, v)
                                except ValueError:
                                    pass
                except (ValueError, OSError) as e:
                    logger.warning("%s unreadable; ignoring campaign overrides: %s",
                                   self._campaign_path, e)

    @staticmethod
    def _coerce(f, v):
        t = f["type"]
        if t == "bool":
            return v if isinstance(v, bool) else str(v).strip().lower() in ("1", "true", "yes", "on")
        if t == "select":
            s = "" if v is None else str(v).strip()
            opts = field_options(f)
            if opts and s not in opts:
                raise ValueError(f"must be one of: {', '.join(opts)}")
            return s
        if t in ("int", "float"):
            try:
                n = float(v) if t == "float" else int(float(v))
            except (TypeError, ValueError, OverflowError):
                raise ValueError("must be a number")
            if "min" in f and n < f["min"]:
                raise ValueError(f"must be ≥ {f['min']}")
            if "max" in f and n > f["max"]:
                raise ValueError(f"must be ≤ {f['max']}")
            return n
        s = "" if v is None else str(v)
        if t == "optfloat":
            s = s.strip()
            if s:
                try:
                    float(s)
                except ValueError:
                    raise ValueError("must be a number or empty")
            return s
        s = s.replace("\r\n", "\n").strip()
        if f["key"] == "campaign":
            s = re.sub(r"[^\w.\-]", "_", s) or "default"
        if f.get("required") and not s:
            raise ValueError("cannot be empty")
        return s

    def _load(self):
        if self._path.exists():
            try:
                data = json.loads(self._path.read_text(encoding="utf-8"))
            except (ValueError, OSError) as e:
                logger.warning("%s unreadable; using defaults, file left untouched: %s",
                               self._path, e)
                return
            if isinstance(data, dict):
                for k, v in data.items():
                    if k in self._by:
                        try:
                            self._vals[k] = self._coerce(self._by[k], v)
                        except ValueError:
                            logger.warning("Ignoring invalid value for %s", k)
            return
        n = self._seed_from_env()
        self.save()
        logger.info("Created %s%s", self._path,
                    f" (imported {n} values from env/.env)" if n else "")

    def _seed_from_env(self):
        src = {}
        envfile = BASE / ".env"
        if envfile.exists():
            for line in envfile.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    src[k.strip()] = v.strip().strip('"').strip("'")
        src.update({k: os.environ[k] for k in ENV_MAP if k in os.environ})
        n = 0
        for env_key, key in ENV_MAP.items():
            if env_key in src and src[env_key] != "":
                try:
                    self._vals[key] = self._coerce(self._by[key], src[env_key])
                    n += 1
                except ValueError:
                    pass
        return n

    def save(self):
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(self._path, json.dumps(self._vals, indent=2, ensure_ascii=False), mode=0o600)

    def save_campaign(self):
        with self._lock:
            if not self._campaign_path:
                return
            self._campaign_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(self._campaign_path, json.dumps(self._campaign_vals, indent=2, ensure_ascii=False))

    def update(self, changes, scope="global"):
        """All-or-nothing. Returns {} on success, else {key: error}."""
        errors, new = {}, {}
        for k, v in (changes or {}).items():
            f = self._by.get(k)
            if not f:
                errors[k] = "unknown setting"
                continue
            if scope == "campaign" and f.get("scope") != "campaign":
                errors[k] = "not a campaign-scoped setting"
                continue
            try:
                new[k] = self._coerce(f, v)
            except ValueError as e:
                errors[k] = str(e)
        with self._lock:
            if scope == "campaign":
                if errors:
                    return errors
                self._campaign_vals.update(new)
                self.save_campaign()
                return {}
            merged = {**self._vals, **new}
            if merged["ctx_target_tok"] >= merged["ctx_budget_tok"]:
                errors["ctx_target_tok"] = "must be smaller than 'Fold above'"
            if errors:
                return errors
            self._vals = merged
            self.save()
        return {}

    def reset(self, scope="global"):
        with self._lock:
            if scope == "campaign":
                self._campaign_vals = {}
                if self._campaign_path and self._campaign_path.exists():
                    atomic_write(self._campaign_path, "{}")
                return
            key = self._vals["api_key"]
            self._vals = {f["key"]: f["default"] for f in FIELDS}
            self._vals["api_key"] = key          # keep the secret
            self.save()

    def public(self):
        with self._lock:
            resolved = {}
            for k, f in self._by.items():
                if f["type"] == "secret":
                    resolved[k] = ""
                elif f.get("scope") == "campaign" and k in self._campaign_vals:
                    resolved[k] = self._campaign_vals[k]
                else:
                    resolved[k] = self._vals.get(k, f["default"])
            return {
                "fields": [dict(f, options=field_options(f)) if f.get("options_from") else f for f in FIELDS],
                "values": resolved,
                "global_values": {k: ("" if self._by[k]["type"] == "secret" else v) for k, v in self._vals.items()},
                "campaign_values": {k: ("" if self._by[k]["type"] == "secret" else v) for k, v in self._campaign_vals.items()},
                "secret_set": {k: bool(self._vals.get(k) or self._campaign_vals.get(k) or runtime_override(k)) for k, f in self._by.items() if f["type"] == "secret"},
                "path": str(self._path),
                "campaign_path": str(self._campaign_path) if self._campaign_path else None,
            }


cfg = Config(SETTINGS_PATH)