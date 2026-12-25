"""Prompts are files, never strings scattered through code (docs/agents.md).

Each is `prompts/<name>.md` with front matter carrying `id` and `version`, so a
trace can say exactly which prompt produced a draft.
"""

from dataclasses import dataclass
from pathlib import Path

PROMPT_DIR = Path(__file__).resolve().parents[1] / "prompts"


@dataclass(frozen=True)
class Prompt:
    id: str
    version: int
    text: str


def load_prompt(name: str, directory: Path = PROMPT_DIR) -> Prompt:
    raw = (directory / f"{name}.md").read_text(encoding="utf-8")
    if not raw.startswith("---\n"):
        raise ValueError(f"prompt {name!r} has no front matter")
    head, _, body = raw[4:].partition("\n---\n")
    meta = dict(line.split(":", 1) for line in head.splitlines() if ":" in line)
    meta = {k.strip(): v.strip() for k, v in meta.items()}
    if "id" not in meta or "version" not in meta:
        raise ValueError(f"prompt {name!r} needs `id` and `version` in its front matter")
    return Prompt(id=meta["id"], version=int(meta["version"]), text=body.strip())
