"""The two graphs: one reads the meeting chunk by chunk, one carries each entry from proposal to issue.

The model only fills bounded outputs; every edge is code, so what an entry may trigger is set by the
shape of its graph, never by what the model answered.
"""
import difflib
import re
import unicodedata
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

TYPES = ["decision", "action", "question", "ticket"]
ISSUE_TYPES = ("action", "ticket")
REFERENCE = re.compile(r"\b(?:PR|pull request|issue|ticket)\s*(?:numéro|n°|#)?\s*(\d{3,6})\b", re.IGNORECASE)
SAME_ENTRY_RATIO = 0.82
KNOWN_ENTRIES_IN_PROMPT = 60
PASSAGE_CHARS = 400


class MeetingState(TypedDict, total=False):
    chunk: dict
    found: list
    summary: str
    entries: list
    references: list
    wanted: list
    turns_done: int
    seconds: float


class EntryState(TypedDict, total=False):
    entry: dict
    status: str
    text: str
    decision: dict
    request: dict
    draft: str
    issue: dict
    said: str


def stamp(seconds):
    seconds = int(seconds)
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def normalize(text):
    text = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9 ]+", " ", text).strip()


def same(a, b):
    return difflib.SequenceMatcher(None, normalize(a), normalize(b)).ratio() >= SAME_ENTRY_RATIO


def analysis_schema(turn_count):
    entry = {
        "type": "object",
        "properties": {
            "type": {"type": "string", "enum": TYPES},
            "texte": {"type": "string"},
            "tour": {"type": "integer", "minimum": 1, "maximum": turn_count},
            "confiance": {"type": "number"},
            "securite": {"type": "boolean"},
        },
        "required": ["type", "texte", "tour", "confiance", "securite"],
    }
    return {
        "type": "object",
        "properties": {"entrees": {"type": "array", "items": entry}, "resume": {"type": "string"}},
        "required": ["entrees", "resume"],
    }


def analysis_input(state, glossary):
    known = state.get("entries", [])[-KNOWN_ENTRIES_IN_PROMPT:]
    turns = state["chunk"]["turns"]
    return "\n\n".join([
        f"## Vocabulaire de l'équipe\n\n{glossary or 'Aucun.'}",
        f"## Résumé de la réunion jusqu'ici\n\n{state.get('summary') or 'La réunion commence.'}",
        "## Déjà relevé\n\n" + ("\n".join(f"- {e['type']} : {e['text']}" for e in known) or "Rien."),
        "## Nouveau morceau\n\n"
        + "\n".join(f"{i}. [{stamp(t['start'])}] {t['speaker']} : {t['text']}" for i, t in enumerate(turns, 1)),
    ])  # fmt: skip


def build_meeting_graph(deps, checkpointer):
    """deps: journal, setting, glossary, lookup(number) or None when no repository is configured."""

    def analyser(state):
        schema = analysis_schema(len(state["chunk"]["turns"]))
        answer, seconds = deps.journal.call("analyser", deps.setting, analysis_input(state, deps.glossary), schema)
        return {"found": answer["entrees"], "summary": answer["resume"], "seconds": seconds}

    def retenir(state):
        """Keep what is confident enough and new, and tie each entry to the turn it comes from."""
        entries = list(state.get("entries", []))
        turns = state["chunk"]["turns"]
        for found in state["found"]:
            text = found["texte"].strip()
            if found["confiance"] < deps.setting.min_confidence or not text:
                continue
            if any(same(text, entry["text"]) for entry in entries):
                continue
            turn = turns[min(max(found["tour"], 1), len(turns)) - 1]
            entries.append({
                "id": f"e{len(entries) + 1}", "type": found["type"], "text": text, "security": found["securite"],
                "confidence": found["confiance"], "at": turn["start"], "speaker": turn["speaker"],
                "passage": turn["text"][:PASSAGE_CHARS],
            })  # fmt: skip
        numbers = {int(n) for turn in turns for n in REFERENCE.findall(turn["text"])}
        seen = {reference["number"] for reference in state.get("references", [])}
        return {"entries": entries, "wanted": sorted(numbers - seen), "turns_done": state["chunk"]["through"]}

    def a_chercher(state):
        return "chercher_references" if state["wanted"] and deps.lookup else END

    def chercher_references(state):
        found = [deps.lookup(number) for number in state["wanted"]]
        return {"references": state.get("references", []) + [f for f in found if f], "wanted": []}

    graph = StateGraph(MeetingState)
    graph.add_node("analyser", analyser)
    graph.add_node("retenir", retenir)
    graph.add_node("chercher_references", chercher_references)
    graph.add_edge(START, "analyser")
    graph.add_edge("analyser", "retenir")
    graph.add_conditional_edges("retenir", a_chercher, {"chercher_references": "chercher_references", END: END})
    graph.add_edge("chercher_references", END)
    return graph.compile(checkpointer=checkpointer)


def build_entry_graph(deps, checkpointer):
    """deps: draft(entry, text, instruction, previous) -> markdown, publish(title, body, repo) -> url, is_private(repo), effects."""

    def attendre_decision(state):
        return {"decision": interrupt({"attend": "decision"})}

    def apres_decision(state):
        if state["decision"]["action"] == "ecarter":
            return "ecarter"
        return "valider"

    def ecarter(state):
        return {"status": "ecartee"}

    def valider(state):
        return {"status": "validee", "text": state["decision"].get("text") or state["entry"]["text"]}

    def apres_validation(state):
        return "attendre_demande" if state["entry"]["type"] in ISSUE_TYPES else END

    def attendre_demande(state):
        return {"request": interrupt({"attend": "demande"})}

    def apres_demande(state):
        action = state["request"]["action"]
        if action in ("preparer", "reprendre"):
            return "annoncer"
        if action == "editer":
            return "enregistrer_brouillon"
        if action == "creer" and state.get("draft"):
            return "verifier_publication"
        return "attendre_demande"

    def annoncer(state):
        return {"status": "redaction"}

    def rediger(state):
        draft = deps.draft(state["entry"], state["text"], state["request"].get("instruction", ""), state.get("draft", ""))
        return {"draft": draft, "status": "brouillon", "said": "Le brouillon de l'issue est prêt à être relu."}

    def enregistrer_brouillon(state):
        """The draft as edited in the dashboard replaces the one pi wrote."""
        return {"draft": state["request"]["draft"], "status": "brouillon"}

    def verifier_publication(state):
        """The only way to the node that leaves the machine: effects on, a repository, and no public security issue."""
        repo = state["request"].get("repo", "")
        if not deps.effects:
            return {"issue": {"refused": "Rejeu : la création d'issue est désactivée, le brouillon est conservé."}}
        if not repo:
            return {"issue": {"refused": "Aucun dépôt indiqué."}}
        if state["entry"]["security"] and not deps.is_private(repo):
            return {"issue": {"refused": f"Sujet de sécurité : pas d'issue sur {repo}, qui n'est pas un dépôt privé."}}
        return {"issue": {"repo": repo}}

    def apres_verification(state):
        return "attendre_demande" if "refused" in state["issue"] else "creer_issue"

    def creer_issue(state):
        title = state["draft"].splitlines()[0].lstrip("# ").strip() if state["draft"].startswith("#") else state["text"]
        url = deps.publish(title, state["draft"], state["issue"]["repo"])
        return {"issue": {"repo": state["issue"]["repo"], "url": url}, "status": "issue_creee", "said": "L'issue est créée."}

    graph = StateGraph(EntryState)
    nodes = (attendre_decision, ecarter, valider, attendre_demande, annoncer, rediger, enregistrer_brouillon, verifier_publication, creer_issue)
    for node in nodes:
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "attendre_decision")
    graph.add_conditional_edges("attendre_decision", apres_decision, {"ecarter": "ecarter", "valider": "valider"})
    graph.add_edge("ecarter", END)
    graph.add_conditional_edges("valider", apres_validation, {"attendre_demande": "attendre_demande", END: END})
    graph.add_conditional_edges(
        "attendre_demande", apres_demande,
        {
            "annoncer": "annoncer", "enregistrer_brouillon": "enregistrer_brouillon",
            "verifier_publication": "verifier_publication", "attendre_demande": "attendre_demande",
        },
    )  # fmt: skip
    graph.add_edge("enregistrer_brouillon", "attendre_demande")
    graph.add_edge("annoncer", "rediger")
    graph.add_edge("rediger", "attendre_demande")
    graph.add_conditional_edges(
        "verifier_publication", apres_verification, {"attendre_demande": "attendre_demande", "creer_issue": "creer_issue"}
    )
    graph.add_edge("creer_issue", END)
    return graph.compile(checkpointer=checkpointer)
