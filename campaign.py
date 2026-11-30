"""Campaign-owned paths and synchronization primitives."""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import threading
from os import PathLike
from typing import Any, TypedDict

from storage import atomic_write


class Campaign:
    """Filesystem paths and locks for one active campaign."""
    def __init__(self, campaigns_dir: str | PathLike[str], name: str) -> None:
        self.name = name
        self.campaigns_dir = pathlib.Path(campaigns_dir)
        self.root = self.campaigns_dir / name
        self.history = self.root / "history.jsonl"
        self.undone = self.root / "undone.jsonl"
        self.character = self.root / "character.md"
        self.lore = self.root / "lore.md"
        self.premise = self.root / "premise.md"
        self.summary = self.root / "summary.md"
        self.ledger = self.root / "ledger.json"
        self.audit = self.root / "audit.md"
        self.state = self.root / "state.json"
        self.steering = self.root / "steering.json"
        self.steering_snap = self.root / "steering_snap"
        self.turn_lock = threading.Lock()
        self.maintenance_lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.job_lock = threading.Lock()


CHARACTER_HEADER = "CHARACTER (the player's protagonist; fixed canon):"
LORE_HEADER = "LORE (the world the story happens in; fixed canon):"
PINNED_HEADER = "PINNED TRAITS (the player chose these to steer the story; fixed canon):"


def compose_premise(character: str, lore: str, pinned: str = "") -> str:
    """Join the character, the pinned traits and the lore into the premise the narrator reads.

    With only one part filled in, that part is returned unchanged, so a campaign with a
    legacy premise keeps its exact text. Pinned traits keep their label even when alone.
    """
    parts = [(header, text.strip()) for header, text in (
        (CHARACTER_HEADER, character), (PINNED_HEADER, pinned), (LORE_HEADER, lore)) if text.strip()]
    if len(parts) == 1 and parts[0][0] != PINNED_HEADER:
        return parts[0][1]
    return "\n\n".join(f"{header}\n{text}" for header, text in parts)


def _read_part(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8").strip() if path.exists() else ""


def sync_premise(character: pathlib.Path, lore: pathlib.Path, premise: pathlib.Path) -> None:
    """Regenerate premise.md from character.md and lore.md. premise.md is derived."""
    text = compose_premise(_read_part(character), _read_part(lore), pinned_text(read_sheet(premise.parent)))
    if text:
        atomic_write(premise, text)
    elif premise.exists():
        premise.unlink()


LIBRARY_NAME = "_library"
LIBRARY_KINDS = {"character": "characters", "lore": "lore"}


def library_slug(name: str) -> str:
    """A safe file name for a library entry. Raises ValueError if nothing usable is left."""
    slug = re.sub(r"[^\w.\-]+", "_", name.strip()).strip("._")[:80]
    if not slug:
        raise ValueError("name must contain a letter or a digit")
    return slug


def _library_folder(campaigns_dir: str | PathLike[str], kind: str) -> pathlib.Path:
    return pathlib.Path(campaigns_dir) / LIBRARY_NAME / LIBRARY_KINDS[kind]


def list_library(campaigns_dir: str | PathLike[str], kind: str) -> list[str]:
    folder = _library_folder(campaigns_dir, kind)
    if not folder.is_dir():
        return []
    return sorted(p.stem for p in folder.glob("*.md"))


def read_library_entry(campaigns_dir: str | PathLike[str], kind: str, name: str) -> str:
    """Text of one library entry. Raises ValueError for a bad name, FileNotFoundError if missing."""
    path = _library_folder(campaigns_dir, kind) / f"{library_slug(name)}.md"
    if not path.is_file():
        raise FileNotFoundError(name)
    return path.read_text(encoding="utf-8").strip()


def save_library_entry(campaigns_dir: str | PathLike[str], kind: str, name: str, text: str,
                       overwrite: bool = False) -> str:
    """Save one library entry and return its slug. Raises FileExistsError unless overwrite is set."""
    if not text.strip():
        raise ValueError("text is empty")
    folder = _library_folder(campaigns_dir, kind)
    slug = library_slug(name)
    path = folder / f"{slug}.md"
    if path.exists() and not overwrite:
        raise FileExistsError(slug)
    folder.mkdir(parents=True, exist_ok=True)
    atomic_write(path, text.strip() + "\n")
    return slug


SEED_SUMMARY_CHARS = 4000


def recent_summary(text: str, limit: int = SEED_SUMMARY_CHARS) -> str:
    """The most recent part of a summary, cut at a paragraph break so it starts cleanly."""
    text = text.strip()
    if len(text) <= limit:
        return text
    tail = text[-limit:]
    cut = tail.find("\n\n")
    return (tail[cut + 2:] if cut != -1 else tail).strip()


def read_seed_from_campaign(campaigns_dir: str | PathLike[str], name: str) -> dict[str, str]:
    """What a new campaign may inherit from an existing one: its character, its lore and a
    short recent summary. Never its history, analyst briefs, notes, ledger, arc or steering.
    """
    clean = re.sub(r"[^\w.\-]", "_", name).strip()
    root = pathlib.Path(campaigns_dir) / clean
    if clean in ("", ".", "..", LIBRARY_NAME) or not (root / "history.jsonl").is_file():
        raise FileNotFoundError(name)
    character = _read_part(root / "character.md")
    lore = _read_part(root / "lore.md")
    if not character and not lore:
        lore = _read_part(root / "premise.md")        # a legacy campaign that has not been loaded yet
    seed = {
        "character": character,
        "lore": lore,
        "summary": recent_summary(_read_part(root / "summary.md")),
    }
    pinned = [field for field in read_sheet(root) if field["pinned"]]
    if pinned:
        seed["sheet"] = json.dumps({"fields": pinned}, ensure_ascii=False, indent=1)
    return {key: value for key, value in seed.items() if value}


SHEET_FILE = "sheet.json"
SHEET_MAX_FIELDS = 30
SHEET_LABEL_CHARS = 60
SHEET_TEXT_CHARS = 600
SHEET_PINNED_CHARS = 1500


class SheetField(TypedDict):
    label: str
    text: str
    pinned: bool


def clean_sheet(raw: object) -> list[SheetField]:
    """Validate character sheet fields. Blank rows are dropped. Raises ValueError with a readable message."""
    if not isinstance(raw, list):
        raise ValueError("fields must be a list")
    if len(raw) > SHEET_MAX_FIELDS:
        raise ValueError(f"a sheet holds at most {SHEET_MAX_FIELDS} fields")
    fields: list[SheetField] = []
    pinned_size = 0
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("each field must be an object")
        label = str(item.get("label") or "").strip()
        text = str(item.get("text") or "").strip()
        if not label and not text:
            continue
        if not label:
            raise ValueError("every field needs a label")
        if len(label) > SHEET_LABEL_CHARS or len(text) > SHEET_TEXT_CHARS:
            raise ValueError(f"labels are at most {SHEET_LABEL_CHARS} and text at most {SHEET_TEXT_CHARS} characters")
        pinned = bool(item.get("pinned"))
        if pinned:
            pinned_size += len(label) + len(text) + 4
        fields.append({"label": label, "text": text, "pinned": pinned})
    if pinned_size > SHEET_PINNED_CHARS:
        raise ValueError(f"pinned fields are limited to {SHEET_PINNED_CHARS} characters together")
    return fields


def read_sheet(root: pathlib.Path) -> list[SheetField]:
    """The sheet saved in a campaign folder. Missing or unreadable means no fields."""
    path = root / SHEET_FILE
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return clean_sheet(data.get("fields") if isinstance(data, dict) else None)
    except ValueError:
        return []


def pinned_text(fields: list[SheetField]) -> str:
    """The pinned fields as premise lines. Unpinned fields never appear here."""
    lines = []
    for field in fields:
        if field["pinned"]:
            lines.append(f"- {field['label']}: {field['text']}" if field["text"] else f"- {field['label']}")
    return "\n".join(lines)


SCENE_FILE = "scene.json"
SCENE_IMAGE = "image.png"
SCENE_KEYS = ("subject", "setting", "composition", "lighting", "mood", "style")
FENCE = "\x60\x60\x60"

SCENE_SYSTEM = (
    "ROLE: You are the visual director of a text RPG. You turn one moment of the story into a picture brief.\n"
    "INPUTS: PREMISE (fixed canon, including pinned traits and appearances), WRITING STYLE, and the EXCHANGES "
    "the player has already read, oldest first.\n"
    "TASK: Describe the scene of the LAST narrator reply as the text shows it. Output only JSON.\n"
    "RULES:\n"
    "1. Use only what the exchanges and the premise state. Never add a detail they do not state; name such gaps in not_shown.\n"
    "2. Never reveal anything hidden: no plans, secrets, or future events.\n"
    "3. For each character, give the appearance stated in the premise or the text. If none is stated, leave it empty.\n"
    "4. Keep every field short.\n"
    "OUTPUT: one JSON object with keys subject, setting, composition, lighting, mood, style (strings), "
    "characters (array of objects with name and appearance), and not_shown (array of strings)."
)

ASK_SYSTEM = (
    "ROLE: You answer questions about one picture of a scene in a text RPG.\n"
    "INPUTS: the PREMISE, the WRITING STYLE, the EXCHANGES, the SCENE BRIEF, the PICTURE PROMPT, and EARLIER QUESTIONS.\n"
    "TASK: Answer the player's question about what the picture shows and why.\n"
    "RULES:\n"
    "1. Answer only from the inputs. If the answer is not in them, say it is not shown or not specified.\n"
    "2. Never invent details, and never reveal hidden plans or future events.\n"
    "3. You cannot change the picture or its prompt. If the player asks for a change, say the picture follows "
    "the story, and offer to explain what the story shows.\n"
    "4. Answer in two or three sentences, as plain text (no JSON)."
)


def scene_dir(root: pathlib.Path, index: int) -> pathlib.Path:
    return root / "scenes" / str(index)


def scene_image_path(root: pathlib.Path, index: int) -> pathlib.Path:
    return scene_dir(root, index) / SCENE_IMAGE


def read_scene(root: pathlib.Path, index: int) -> dict[str, Any] | None:
    path = scene_dir(root, index) / SCENE_FILE
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def write_scene(root: pathlib.Path, index: int, data: dict[str, Any]) -> None:
    folder = scene_dir(root, index)
    folder.mkdir(parents=True, exist_ok=True)
    atomic_write(folder / SCENE_FILE, json.dumps(data, ensure_ascii=False, indent=1))


def list_scene_indices(root: pathlib.Path) -> list[int]:
    base = root / "scenes"
    if not base.is_dir():
        return []
    return sorted(int(p.name) for p in base.iterdir() if p.name.isdigit() and (p / SCENE_IMAGE).is_file())


def prune_scenes(root: pathlib.Path, keep_below: int) -> None:
    """Remove the pictures of replies at or after keep_below (used by undo and retry)."""
    base = root / "scenes"
    if not base.is_dir():
        return
    for p in base.iterdir():
        if p.name.isdigit() and int(p.name) >= keep_below:
            shutil.rmtree(p)


def recent_exchanges(history: list[dict[str, str]], index: int, count: int = 3) -> list[dict[str, str]]:
    """The visible turns that lead up to the reply at index, oldest first."""
    start = max(0, index - 2 * count + 1)
    return [m for m in history[start:index + 1] if m.get("role") in ("user", "assistant")]


def scene_packet(premise: str, style: str, exchanges: list[dict[str, str]], reply_index: int) -> dict[str, Any]:
    """Everything the visual director is given. Frozen when the picture is requested."""
    return {"premise": premise, "style": style, "exchanges": exchanges, "reply_index": reply_index}


def scene_messages(packet: dict[str, Any]) -> list[dict[str, str]]:
    lines = ["PREMISE:", str(packet["premise"]), "", "WRITING STYLE:", str(packet["style"]) or "(none)", "",
             "EXCHANGES (oldest first):"]
    for m in packet["exchanges"]:
        label = "PLAYER" if m["role"] == "user" else "NARRATOR"
        lines.append(f"{label}: {m['content']}")
    return [{"role": "system", "content": SCENE_SYSTEM}, {"role": "user", "content": "\n".join(lines)}]


def strip_code_fence(raw: str) -> str:
    text = raw.strip()
    if text.startswith(FENCE):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit(FENCE, 1)[0]
    return text.strip()


def parse_scene(data: object) -> dict[str, Any]:
    """Validate the visual director's JSON. Raises ValueError with a readable message."""
    if not isinstance(data, dict):
        raise ValueError("the scene description must be an object")
    scene: dict[str, Any] = {key: str(data.get(key) or "").strip() for key in SCENE_KEYS}
    if not scene["subject"]:
        raise ValueError("the scene description has no subject")
    characters: list[dict[str, str]] = []
    raw_characters = data.get("characters")
    if isinstance(raw_characters, list):
        for item in raw_characters:
            if isinstance(item, dict) and str(item.get("name") or "").strip():
                characters.append({"name": str(item["name"]).strip(),
                                   "appearance": str(item.get("appearance") or "").strip()})
    scene["characters"] = characters
    gaps = data.get("not_shown")
    scene["not_shown"] = [str(g).strip() for g in gaps if str(g).strip()] if isinstance(gaps, list) else []
    return scene


def build_image_prompt(scene: dict[str, Any]) -> str:
    """The picture prompt, built in code from the scene description. Read-only by design."""
    parts = ["Illustration of one moment from a story."]
    if scene.get("style"):
        parts.append("Style: " + str(scene["style"]) + ".")
    parts.append(str(scene["subject"]).rstrip(".") + ".")
    for key, label in (("setting", "Setting"), ("composition", "Composition"),
                       ("lighting", "Lighting"), ("mood", "Mood")):
        if scene.get(key):
            parts.append(f"{label}: {scene[key]}.")
    for character in scene.get("characters") or []:
        line = str(character["name"])
        if character.get("appearance"):
            line += ": " + str(character["appearance"])
        parts.append("Character " + line + ".")
    parts.append("No text, captions, or logos in the image.")
    return " ".join(parts)


def ask_messages(packet: dict[str, Any], scene: dict[str, Any], prompt: str,
                 qa: list[dict[str, str]], question: str) -> list[dict[str, str]]:
    base = scene_messages(packet)[1]["content"]
    earlier = "\n".join(f"PLAYER: {item['q']}\nDIRECTOR: {item['a']}" for item in qa[-6:])
    body = (base + "\n\nSCENE BRIEF (JSON):\n" + json.dumps(scene, ensure_ascii=False)
            + "\n\nPICTURE PROMPT:\n" + prompt
            + ("\n\nEARLIER QUESTIONS:\n" + earlier if earlier else "")
            + "\n\nQUESTION:\n" + question)
    return [{"role": "system", "content": ASK_SYSTEM}, {"role": "user", "content": body}]
