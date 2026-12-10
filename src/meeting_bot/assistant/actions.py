"""What the graphs' terminal nodes do outside the model: draft with pi, look up and publish with gh."""
import json
import os
import subprocess

from .. import config, pi
from . import graphs

CONTEXT_SECONDS = 180


def gh(*args, body=None):
    binary = os.environ.get("MEETING_GH", "gh")
    return subprocess.run([binary, *args], input=body, capture_output=True, text=True, timeout=60)


def lookup(number):
    """Title and state of an issue or pull request. Only the number leaves the machine."""
    if not config.GH_REPO:
        return None
    query = "{title: .title, state: .state, url: .html_url, pr: (.pull_request != null)}"
    result = gh("api", f"repos/{config.GH_REPO}/issues/{number}", "--jq", query)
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
    result = gh("issue", "create", "--repo", repo, "--title", title, "--body-file", "-", body=body)
    if result.returncode != 0:
        raise RuntimeError(f"gh issue create failed: {result.stderr.strip()}")
    return result.stdout.strip().splitlines()[-1]


def request_text(entry, text, instruction, previous, turns, glossary):
    around = [t for t in turns if abs(t["start"] - entry["at"]) <= CONTEXT_SECONDS]
    parts = [
        f"## Entrée validée\n\n{entry['type']} [{graphs.stamp(entry['at'])}] : {text}",
        "## Extrait de la réunion\n\n"
        + "\n".join(f"[{graphs.stamp(t['start'])}] {t['speaker']} : {t['text']}" for t in around),
        f"## Vocabulaire de l'équipe\n\n{glossary or 'Aucun.'}",
    ]
    if previous:
        parts.append(f"## Brouillon précédent\n\n{previous}")
        parts.append(f"## Consigne de reprise\n\n{instruction or 'Améliore la clarté.'}")
    return "\n\n".join(parts) + "\n"


def drafter(meeting_dir, turns, glossary):
    """draft(entry, text, instruction, previous) for the entry graph: pi writes propositions/<id>.md."""

    def draft(entry, text, instruction, previous):
        folder = meeting_dir / "propositions"
        folder.mkdir(exist_ok=True)
        request, output = folder / f"{entry['id']}-demande.md", folder / f"{entry['id']}.md"
        request.write_text(request_text(entry, text, instruction, previous, turns(), glossary))
        output.unlink(missing_ok=True)
        prompt = f"/skill:issue Lis la demande {request.name} puis écris le brouillon {output.name}."
        env = {"MEETING_ISSUE_REQUEST": str(request), "MEETING_ISSUE_DRAFT": str(output)}
        result = pi.run("issue", "confine-issue.ts", "read,write", prompt, folder, env)
        if not output.is_file() or not output.stat().st_size:
            raise RuntimeError(f"pi wrote no draft (code {result.returncode}): {result.stdout[-500:]} {result.stderr[-500:]}")
        return output.read_text()

    return draft
