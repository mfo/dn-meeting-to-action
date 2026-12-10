"""Write notes.md and actions.md from the transcript, with pi driving a local Ollama model."""
import json
import os
import subprocess
import urllib.request

from . import config

PI_DIR = config.REPO / "pi"
SKILL_DIR = PI_DIR / "skills" / "compte-rendu"
OUTPUTS = ("notes.md", "actions.md")
PROMPT = "/skill:compte-rendu Rédige le compte rendu de la réunion : lis transcript.md, puis écris notes.md et actions.md."
PROPOSE = " Ensuite, présente tes propositions et attends mon choix."

# French runs near 3 characters per token; 2.5 keeps the estimate on the safe side.
CHARS_PER_TOKEN = 2.5
RESERVED_TOKENS = 24_000  # system prompt, skill, reasoning and the two files to write


def ollama(path, payload=None):
    data = json.dumps(payload).encode() if payload else None
    request = urllib.request.Request(config.OLLAMA_URL + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=600) as response:
        return json.load(response)


def served_context():
    """The context length Ollama actually serves, read after loading the model the way pi does."""
    ollama("/v1/chat/completions", {"model": config.LLM_MODEL, "max_tokens": 1, "messages": [{"role": "user", "content": "ok"}]})
    loaded = [model for model in ollama("/api/ps")["models"] if model["name"] == config.LLM_MODEL]
    if not loaded:
        raise SystemExit(f"Ollama n'a pas chargé {config.LLM_MODEL}.")
    return loaded[0]["context_length"]


def check_context(transcript):
    """Ollama truncates an over-long prompt silently: refuse rather than summarize half a meeting."""
    needed = int(len(transcript) / CHARS_PER_TOKEN) + RESERVED_TOKENS
    served = served_context()
    if needed > served:
        raise SystemExit(
            f"Transcript trop long pour le contexte servi par Ollama : ~{needed} jetons nécessaires, {served} servis. "
            "Augmentez OLLAMA_CONTEXT_LENGTH puis relancez `meeting notes`."
        )


def write_notes(meeting_dir, interactive=False):
    """With interactive, pi keeps the terminal after the notes so that its proposals can be picked."""
    check_context((meeting_dir / "transcript.md").read_text())
    for output in OUTPUTS:
        (meeting_dir / output).unlink(missing_ok=True)

    prompt = PROMPT
    if config.GLOSSARY.is_file():
        prompt = prompt.replace("lis transcript.md", f"lis le glossaire {config.GLOSSARY} puis transcript.md")
    if interactive:
        prompt += PROPOSE
        if config.GH_REPO:
            prompt += f" Dépôt GitHub par défaut pour les issues : {config.GH_REPO}."
    command = [
        "pi", *([] if interactive else ["--print"]), "--no-session",
        "--agent-dir", str(PI_DIR / "agent"),
        "--model", f"ollama/{config.LLM_MODEL}", "--thinking", "low",
        "--no-context-files", "--no-mcp", "--no-prompt-templates", "--no-themes",
        "--no-skills", "--skill", str(SKILL_DIR),
        "--no-extensions", "--extension", str(PI_DIR / "extensions" / "confine.ts"),
        "--tools", "read,write,bash" if interactive else "read,write",
        prompt,
    ]  # fmt: skip
    env = os.environ | {"PI_OFFLINE": "1", "MEETING_DIR": str(meeting_dir), "MEETING_SKILL_DIR": str(SKILL_DIR), "MEETING_GLOSSARY": str(config.GLOSSARY)}
    if interactive:
        (meeting_dir / "propositions").mkdir(exist_ok=True)
        result = subprocess.run(command, cwd=meeting_dir, env=env)
    else:
        # pi waits on an open stdin in print mode
        result = subprocess.run(
            command, cwd=meeting_dir, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=1800
        )

    missing = [output for output in OUTPUTS if not (meeting_dir / output).is_file() or not (meeting_dir / output).stat().st_size]
    if result.returncode != 0 or missing:
        raise SystemExit(
            f"Le compte rendu a échoué (pi: code {result.returncode}, fichiers manquants: {missing or 'aucun'}).\n"
            f"{(result.stdout or '')[-2000:]}\n{(result.stderr or '')[-2000:]}"
        )
