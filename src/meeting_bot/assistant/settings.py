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
    summary_prompt: str = "resume-v1"
    types: tuple = ()  # what an entry may be; empty for the four kinds of the first prompts
    summary: bool = True  # the model rewrites a running summary at each chunk
    due: bool = False  # each operation says the deadline it heard
    min_chapter_seconds: int = 180  # a chapter this young is not cut: better too long than a subject split in two

    def prompt_text(self, name=None):
        return (GRAPH_DIR / "prompts" / f"{name or self.prompt}.md").read_text()


def load(name="base"):
    path = GRAPH_DIR / "settings" / f"{name}.json"
    if not path.is_file():
        known = ", ".join(sorted(p.stem for p in path.parent.glob("*.json")))
        raise SystemExit(f"Réglage inconnu : {name}. Réglages disponibles : {known}.")
    values = json.loads(path.read_text())
    return Setting(name=name, **{**values, "types": tuple(values.get("types", ()))})
