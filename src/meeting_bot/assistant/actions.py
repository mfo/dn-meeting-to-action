"""What the graphs' terminal nodes do outside the model: draft with pi, look up and publish with gh."""
import json
import os
import subprocess
import time

from .. import config, pi, speakers
from . import graphs

CONTEXT_SECONDS = 90


def gh(*args, body=None):
    binary = os.environ.get("MEETING_GH", "gh")
    return subprocess.run([binary, *args], input=body, capture_output=True, text=True, timeout=60)


def lookup(number):
    """Title and state of an issue or pull request. Only the number leaves the machine."""
    if not config.GH_REPO:
        return None
    query = "{title: .title, state: .state, url: .html_url, pr: (.pull_request != null)}"
    try:
        result = gh("api", f"repos/{config.GH_REPO}/issues/{number}", "--jq", query)
    except subprocess.TimeoutExpired:
        return None
    if result.returncode != 0:
        return None
    found = json.loads(result.stdout)
    kind = "La PR" if found["pr"] else "L'issue"
    state = {"open": "ouverte", "closed": "fermée"}.get(found["state"], found["state"])
    return {"number": number, **found, "said": f"{kind} {number}, « {found['title']} », est {state}."}


def is_private(repo):
    result = gh("repo", "view", repo, "--json", "visibility", "--jq", ".visibility")
    return result.returncode == 0 and result.stdout.strip() in ("PRIVATE", "INTERNAL")


def publish(title, body, repo):
    try:
        result = gh("issue", "create", "--repo", repo, "--title", title, "--body-file", "-", body=body)
    except subprocess.TimeoutExpired:
        raise graphs.Uncertain("GitHub n'a pas répondu à temps.")
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "gh a échoué sans message.")
    return result.stdout.strip().splitlines()[-1]


def clipboard():
    """The link the user copied. Anything that is not a web address is refused."""
    text = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=5).stdout.strip()
    if not text.startswith(("http://", "https://")) or " " in text:
        raise ValueError("Le presse-papiers ne contient pas un lien.")
    return text


def screen_capture(folder):
    """capture(entry_id) for a run: a silent screenshot filed in the meeting's captures/ folder."""

    def capture(entry_id):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{entry_id}-{time.strftime('%H%M%S')}.png"
        subprocess.run(["screencapture", "-x", str(path)], check=True, timeout=15)
        return path.name

    return capture


def request_text(entry, turns, instruction, previous, glossary, names=None):
    around = [t for t in turns if any(abs(t["start"] - p["at"]) <= CONTEXT_SECONDS for p in entry["passages"])]
    notes = [a["value"] for a in entry["attachments"] if a["kind"] in ("note", "lien")]
    parts = [
        f"## Entrée relevée en réunion\n\n{entry['type']} [{graphs.stamp(entry['at'])}] : {entry['text']}"
        + (f"\n\nÉchéance dite : {entry['due']}" if entry.get("due") else ""),
        "## Phrases qui fondent l'entrée\n\n" + "\n".join(f"- [{graphs.stamp(p['at'])}] {speakers.label(p['speaker'], names)} : {p['text']}" for p in entry["passages"]),
        "## Extrait de la réunion\n\n" + "\n".join(f"[{graphs.stamp(t['start'])}] {speakers.label(t['speaker'], names)} : {t['text']}" for t in around),
        "## Notes et liens ajoutés à la main\n\n" + ("\n".join(f"- {note}" for note in notes) or "Aucun."),
        f"## Vocabulaire de l'équipe\n\n{glossary or 'Aucun.'}",
    ]
    if previous:
        parts.append(f"## Brouillon précédent\n\n{previous}")
        parts.append(f"## Consigne de reprise\n\n{instruction or 'Améliore la clarté.'}")
    return "\n\n".join(parts) + "\n"


def drafter(run, folder):
    """draft(entry_id, instruction, previous) for the entry graph: pi writes <folder>/<id>.md, an issue or a mail."""

    def draft(entry_id, instruction, previous):
        folder.mkdir(parents=True, exist_ok=True)
        entry = run.content(entry_id)
        skill = "mail" if graphs.card_kind(entry["type"]) == "mail" else "issue"
        request, output = folder / f"{entry_id}-demande.md", folder / f"{entry_id}.md"
        request.write_text(request_text(entry, run.turns(), instruction, previous, run.deps.glossary, run.deps.names()))
        output.unlink(missing_ok=True)
        prompt = f"/skill:{skill} Lis la demande {request.name} puis écris le brouillon {output.name}."
        env = {"MEETING_ISSUE_REQUEST": str(request), "MEETING_ISSUE_DRAFT": str(output)}
        try:
            result = pi.run(skill, "confine-issue.ts", "read,write", prompt, folder, env)
        except subprocess.TimeoutExpired:
            raise RuntimeError("pi n'a pas répondu à temps.")
        if not output.is_file() or not output.stat().st_size:
            raise RuntimeError(f"pi n'a écrit aucun brouillon (code {result.returncode}).")
        return output.read_text()

    return draft
