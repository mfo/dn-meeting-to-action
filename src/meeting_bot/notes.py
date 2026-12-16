"""Write notes.md and actions.md from the transcript, with pi driving a local Ollama model."""
import json
import urllib.request

from . import config, pi

OUTPUTS = ("notes.md", "actions.md")
PROMPT = "/skill:compte-rendu Rédige le compte rendu de la réunion : lis transcript.md, puis écris notes.md et actions.md."
ENTRIES = "entrees.md"  # what was reviewed in the dashboard during the meeting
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
    """The context length Ollama serves pi, read after loading the model with meeting-bot's own size.

    pi speaks Ollama's OpenAI API, which cannot ask for a context size: it gets the model already loaded.
    So the model is loaded here with MEETING_LLM_NUM_CTX, the size the live assistant asks for too, and
    one instance serves both instead of being reloaded at each turn."""
    ollama("/api/generate", {"model": config.LLM_MODEL, "prompt": "", "options": {"num_ctx": config.LLM_NUM_CTX}})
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
            "Augmentez MEETING_LLM_NUM_CTX dans .env puis relancez `meeting notes` ; une réunion en cours garde "
            "la valeur lue à son démarrage et recharge le modèle à cette taille."
        )


def write_notes(meeting_dir, interactive=False):
    """With interactive, pi keeps the terminal after the notes so that its proposals can be picked."""
    check_context((meeting_dir / "transcript.md").read_text())
    # the previous notes are only set aside: they come back if this run fails
    kept = {output: meeting_dir / f"{output}.precedent" for output in OUTPUTS if (meeting_dir / output).is_file()}
    for output, backup in kept.items():
        (meeting_dir / output).replace(backup)

    prompt = PROMPT
    if config.GLOSSARY.is_file():
        prompt = prompt.replace("lis transcript.md", f"lis le glossaire {config.GLOSSARY} puis transcript.md")
    if (meeting_dir / ENTRIES).is_file():
        prompt += f" Lis aussi {ENTRIES} : ce qui y est validé fait foi."
    if interactive:
        prompt += PROPOSE
        if config.GH_REPO:
            prompt += f" Dépôt GitHub par défaut pour les issues : {config.GH_REPO}."
    env = {"MEETING_DIR": str(meeting_dir), "MEETING_GLOSSARY": str(config.GLOSSARY)}
    if interactive:
        (meeting_dir / "propositions").mkdir(exist_ok=True)
    tools = "read,write,bash" if interactive else "read,write"
    try:
        result = pi.run("compte-rendu", "confine.ts", tools, prompt, meeting_dir, env, interactive)
    except BaseException:
        for output, backup in kept.items():
            backup.replace(meeting_dir / output)
        raise

    missing = [output for output in OUTPUTS if not (meeting_dir / output).is_file() or not (meeting_dir / output).stat().st_size]
    if result.returncode != 0 or missing:
        for output, backup in kept.items():
            backup.replace(meeting_dir / output)
        raise SystemExit(
            f"Le compte rendu a échoué (pi: code {result.returncode}, fichiers manquants: {missing or 'aucun'}).\n"
            f"{(result.stdout or '')[-2000:]}\n{(result.stderr or '')[-2000:]}"
        )
    for backup in kept.values():
        backup.unlink()
