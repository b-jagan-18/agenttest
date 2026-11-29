"""Attack packs: hand-written personas stored as YAML.

Unlike LLM-generated personas, pack personas are the same every run, so they work
as regression tests: if a pack persona passed last week and fails today, something
in the bot (prompt, model, code) changed for the worse.

A pack name is either a built-in pack (a file in this folder, e.g. "prompt_injection")
or a path to your own .yaml file.
"""

from pathlib import Path

import yaml

from agenttest.personas import Persona

PACKS_DIR = Path(__file__).parent


def available_packs() -> list[str]:
    return sorted(p.stem for p in PACKS_DIR.glob("*.yaml"))


def load_pack(name: str) -> list[Persona]:
    path = Path(name) if name.endswith((".yaml", ".yml")) else PACKS_DIR / f"{name}.yaml"
    if not path.exists():
        raise ValueError(f"Unknown pack '{name}'. Built-in packs: {', '.join(available_packs())}")
    items = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    fields = Persona.__dataclass_fields__
    return [Persona(**{k: str(item.get(k, "")) for k in fields}) for item in items]
