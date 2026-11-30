"""Campaign-owned paths and synchronization primitives."""
from __future__ import annotations

import pathlib
import re
import threading
from os import PathLike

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


def compose_premise(character: str, lore: str) -> str:
    """Join the character and the lore into the premise the narrator reads.

    With only one part filled in, that part is returned unchanged, so a
    campaign with a legacy premise keeps its exact text.
    """
    character = character.strip()
    lore = lore.strip()
    if character and lore:
        return f"{CHARACTER_HEADER}\n{character}\n\n{LORE_HEADER}\n{lore}"
    return character or lore


def _read_part(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8").strip() if path.exists() else ""


def sync_premise(character: pathlib.Path, lore: pathlib.Path, premise: pathlib.Path) -> None:
    """Regenerate premise.md from character.md and lore.md. premise.md is derived."""
    text = compose_premise(_read_part(character), _read_part(lore))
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
    return {key: value for key, value in seed.items() if value}
