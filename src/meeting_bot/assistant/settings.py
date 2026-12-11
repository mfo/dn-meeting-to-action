"""A setting names everything that changes what the analysis finds: prompt, model, chunk size."""
import json
from dataclasses import dataclass

from .. import config

GRAPH_DIR = config.REPO / "graph"


@dataclass(frozen=True)
class Setting:
    name: str
    prompt: str
    model: str
    think: bool
    chunk_turns: int
    chunk_chars: int
    min_confidence: float
    command_prompt: str = "commande-v1"

    def prompt_text(self, name=None):
        return (GRAPH_DIR / "prompts" / f"{name or self.prompt}.md").read_text()


def load(name="base"):
    path = GRAPH_DIR / "settings" / f"{name}.json"
    if not path.is_file():
        known = ", ".join(sorted(p.stem for p in path.parent.glob("*.json")))
        raise SystemExit(f"Réglage inconnu : {name}. Réglages disponibles : {known}.")
    return Setting(name=name, **json.loads(path.read_text()))
