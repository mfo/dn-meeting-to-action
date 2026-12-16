"""The two graphs: one reads the meeting chunk by chunk, one carries each card to an issue or a mail.

The model only fills bounded outputs; every edge is code, so what an entry may trigger is set by the
shape of its graph, never by what the model answered.
"""
import difflib
import re
import unicodedata
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .. import speakers

TYPES = ["decision", "action", "question", "ticket"]  # the first prompts' kinds, still read in older logs
ACTION_TYPES = ["issue", "mail"]  # what the meeting leaves to do, from analyse-v6 on
ALL_TYPES = TYPES + ACTION_TYPES
ISSUE_TYPES = ("action", "ticket", "issue")
OPERATIONS = ["creer", "preciser", "fermer", "fusionner", "retirer"]
FORMS = ["question", "estimation", "hypothese", "tache", "hors_base", "deja_source", ""]  # of a « chiffre »; the last two make no card
COMMANDS = ["valider", "ecarter", "completer", "preparer_issue", "nouveau_sujet", "ajouter_lien", "capturer_ecran", "interroger_base", "inconnue"]
REFERENCE = re.compile(r"\b(?:PR|pull request|issue|ticket)\s*(?:numéro|n°|#)?\s*(\d{3,6})\b", re.IGNORECASE)
SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
SAME_ENTRY_RATIO = 0.82
SAME_TEXT_RATIO = 0.9  # a rewording this close does not change the substance
FOUND_QUOTE_RATIO = 0.6
EARLIER_ENTRIES_IN_PROMPT = 30
SUMMARY_CHARS = 2500


class MeetingState(TypedDict, total=False):
    chunk: dict
    operations: list
    topic: dict
    summary: str
    chapters: list
    entries: list
    references: list
    wanted: list
    turns_done: int
    seconds: float
    touched: list
    outcomes: list
    ready: float
    call: int
    understood: dict


class EntryState(TypedDict, total=False):
    entry_id: str
    status: str
    previous: str
    later: int
    request: dict
    draft: str
    draft_edited: bool
    issue: dict
    error: str
    said: str


class Uncertain(Exception):
    """The issue may or may not have been created: nothing came back."""


def stamp(seconds):
    seconds = int(seconds)
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def normalize(text):
    text = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9 ]+", " ", text).strip()


def ratio(a, b):
    return difflib.SequenceMatcher(None, normalize(a), normalize(b)).ratio()


def same(a, b):
    return ratio(a, b) >= SAME_ENTRY_RATIO


def next_chapter_id(chapters):
    return f"c{max((int(chapter['id'][1:]) for chapter in chapters), default=0) + 1}"


def is_open(entry):
    return entry["state"] == "ouverte"


def find_passage(quote, turn_number, turns):
    """The sentence of the chunk the model quoted. `found` says whether the quote really is in the chunk."""
    first = turns[min(max(turn_number, 1), len(turns)) - 1]
    wanted = normalize(quote)
    best = (-1.0, first, first["text"])
    for turn in [first] + [turn for turn in turns if turn is not first]:
        for sentence in SENTENCE_END.split(turn["text"]):
            plain = normalize(sentence)
            if not plain:
                continue
            inside = wanted and (wanted in plain or (len(plain) > 15 and plain in wanted))
            score = 1.0 if inside else ratio(quote, sentence)
            if score > best[0]:
                best = (score, turn, sentence)
    score, turn, sentence = best
    return {"at": turn["start"], "speaker": turn["speaker"], "text": sentence.strip()[:400], "found": score >= FOUND_QUOTE_RATIO}


def analysis_schema(turn_count, ids, setting=None):
    operation = {
        "type": "object",
        "properties": {
            "op": {"type": "string", "enum": OPERATIONS},
            "id": {"type": "string", "enum": [*ids, ""]},
            "avec": {"type": "string", "enum": [*ids, ""]},
            "type": {"type": "string", "enum": list(getattr(setting, "types", ()) or TYPES)},
            "texte": {"type": "string"},
            "citation": {"type": "string"},
            "tour": {"type": "integer", "minimum": 1, "maximum": turn_count},
            "confiance": {"type": "number"},
            "securite": {"type": "boolean"},
            "raison": {"type": "string"},
        },
        "required": ["op", "id", "avec", "type", "texte", "citation", "tour", "confiance", "securite", "raison"],
    }
    if getattr(setting, "due", False):
        operation["properties"]["echeance"] = {"type": "string"}
        operation["required"].append("echeance")
    if "chiffre" in (getattr(setting, "types", ()) or ()):
        operation["properties"].update(question={"type": "string"}, forme={"type": "string", "enum": FORMS}, valeur_dite={"type": "string"})
        operation["required"] += ["question", "forme", "valeur_dite"]
    topic = {
        "type": "object",
        "properties": {"change": {"type": "boolean"}, "titre": {"type": "string"}},
        "required": ["change", "titre"],
    }
    if not getattr(setting, "summary", True):  # the code keeps the memory: titles and entries, not a text to rewrite
        return {"type": "object", "properties": {"sujet": topic, "operations": {"type": "array", "items": operation}}, "required": ["sujet", "operations"]}
    return {
        "type": "object",
        "properties": {"sujet": topic, "operations": {"type": "array", "items": operation}, "resume": {"type": "string"}},
        "required": ["sujet", "operations", "resume"],
    }


def editable(state):
    """Entries the model may act on: the open ones of the current chapter, and the questions still open from before.
    A card a person took is not among them: the model no longer touches it."""
    chapters = state.get("chapters", [])
    current = chapters[-1]["id"] if chapters else None
    return [
        entry for entry in state.get("entries", [])
        if is_open(entry) and not entry["frozen"] and (entry["chapter"] == current or entry["type"] == "question")
    ]  # fmt: skip


def analysis_input(state, glossary, summary=True, names=None):
    chapters = state.get("chapters", [])
    current = chapters[-1] if chapters else None
    within = editable(state)
    ids = {entry["id"] for entry in within}
    earlier = [e for e in state.get("entries", []) if e["id"] not in ids and e["state"] != "retiree"][-EARLIER_ENTRIES_IN_PROMPT:]
    turns = state["chunk"]["turns"]
    line = "- {id} · {type} · {text}".format
    return "\n\n".join([
        f"## Vocabulaire de l'équipe\n\n{glossary or 'Aucun.'}",
        f"## Sujet en cours\n\n{current['title'] if current else 'La réunion commence.'}",
        # the model lets its summary grow well past what it is asked: only its most recent part is given back
        *([f"## Résumé de la réunion jusqu'ici\n\n{(state.get('summary') or 'Rien encore.')[-SUMMARY_CHARS:]}"] if summary else []),
        *([f"## Chapitres déjà passés\n\n" + "\n".join(f"- {c['title']}" for c in chapters[:-1])] if not summary and len(chapters) > 1 else []),
        "## Entrées que tu peux préciser, fermer, fusionner ou retirer\n\n"
        + ("\n".join(line(**entry) for entry in within) or "Aucune."),
        "## Déjà relevé plus tôt, à ne pas répéter\n\n" + ("\n".join(f"- {e['type']} · {e['text']}" for e in earlier) or "Rien."),
        "## Nouveau morceau\n\n"
        + "\n".join(f"{i}. [{stamp(t['start'])}] {speakers.label(t['speaker'], names)} : {t['text']}" for i, t in enumerate(turns, 1)),
    ])  # fmt: skip


def route_number(operation, entries, chapter, at, setting, threshold):
    """Why a « chiffre » the model saw makes no card, or None when it goes to the base. The code routes."""
    form = operation.get("forme", "")
    if form in ("hors_base", "deja_source"):
        return {"hors_base": "hors base", "deja_source": "chiffre déjà donné avec sa source"}[form]
    if operation["confiance"] < threshold:
        return f"confiance {operation['confiance']:.2f} sous le seuil des chiffres de {threshold:.2f}"
    numbers = [e for e in entries if e["type"] == "chiffre" and e["state"] != "retiree"]
    if sum(e["chapter"] == chapter for e in numbers) >= setting.chiffre_per_chapter:
        return f"plafond de {setting.chiffre_per_chapter} chiffres par chapitre"
    if sum(abs(at - e["at"]) < setting.chiffre_window_seconds for e in numbers) >= setting.chiffre_per_window:
        return f"plafond de {setting.chiffre_per_window} chiffre par tranche de {setting.chiffre_window_seconds // 60} minutes"
    return None


def apply_operations(state, min_confidence, pos=0.0, min_chapter_seconds=180, setting=None, number_threshold=None):
    """Apply the model's operations with the rules it cannot bend.

    Returns entries, chapters and one outcome per operation: what was asked, whether it was applied, and
    if not, why. `pos` is when the result became visible in the meeting; entries and versions keep it.
    """
    entries = [dict(entry) for entry in state.get("entries", [])]
    chapters = [dict(chapter) for chapter in state.get("chapters", [])]
    turns = state["chunk"]["turns"]
    start, topic = turns[0]["start"], state["topic"]

    if not chapters:
        chapters.append({"id": "c1", "title": topic["titre"].strip() or "Début de réunion", "start": start, "end": None})
    elif topic["change"] and topic["titre"].strip() and start - chapters[-1]["start"] >= min_chapter_seconds:
        chapters[-1]["end"] = start
        chapters.append({"id": next_chapter_id(chapters), "title": topic["titre"].strip(), "start": start, "end": None})
    chapter = chapters[-1]["id"]

    allowed = {entry["id"] for entry in editable({**state, "chapters": chapters})}
    by_id = {entry["id"]: entry for entry in entries}
    outcomes = []

    def number(operation):  # what the log keeps of a « chiffre » the model saw, routed or not
        if operation["type"] != "chiffre":
            return {}
        return {"type": "chiffre", "forme": operation.get("forme", ""), "confidence": operation["confiance"]}

    def refuse(operation, reason, entry=None):
        outcomes.append({"op": operation["op"], "entry": entry or operation["id"] or None, "applied": False, "reason": reason, "text": operation["texte"], **number(operation)})

    def accept(operation, entry):
        outcomes.append({"op": operation["op"], "entry": entry, "applied": True, "reason": operation["raison"], "text": operation["texte"], **number(operation)})

    for operation in state["operations"]:
        kind, text = operation["op"], operation["texte"].strip()
        passage = find_passage(operation["citation"], operation["tour"], turns)
        if kind == "creer" and operation["type"] == "chiffre":
            text = (operation.get("question") or text).strip()
            twin = next((e for e in entries if e["type"] == "chiffre" and e["state"] != "retiree" and same(text, e["text"])), None)
            why = "texte vide" if not text else route_number(operation, entries, chapter, passage["at"], setting, number_threshold)
            if why or twin:
                refuse(operation, why or f"déjà relevé : entrée {twin['id'][1:]}", twin["id"] if twin and not why else None)
            else:
                entry = {
                    "id": f"e{len(entries) + 1}", "chapter": chapter, "type": "chiffre", "text": text,
                    "confidence": operation["confiance"], "at": passage["at"], "born": pos, "state": "ouverte", "frozen": False,
                    "passages": [passage], "attachments": [], "due": "", "forme": operation.get("forme", ""),
                    "valeur_dite": operation.get("valeur_dite", "").strip(),
                    "versions": [{"text": text, "at": passage["at"], "pos": pos, "by": "analyse", "why": "relevé"}],
                }  # fmt: skip
                entries.append(entry)
                by_id[entry["id"]] = entry
                accept(operation, entry["id"])
            continue
        if kind == "creer":
            twin = next((entry for entry in entries if entry["state"] != "retiree" and same(text, entry["text"])), None)
            if not text:
                refuse(operation, "texte vide")
            elif operation["confiance"] < min_confidence:
                refuse(operation, f"confiance {operation['confiance']:.2f} sous le seuil de {min_confidence:.2f}")
            elif twin:
                refuse(operation, f"déjà relevé : entrée {twin['id'][1:]}", twin["id"])
            else:
                entry = {
                    "id": f"e{len(entries) + 1}", "chapter": chapter, "type": operation["type"], "text": text,
                    "confidence": operation["confiance"], "at": passage["at"],
                    "born": pos, "state": "ouverte", "frozen": False, "passages": [passage], "attachments": [],
                    "due": operation.get("echeance", "").strip(),
                    "versions": [{"text": text, "at": passage["at"], "pos": pos, "by": "analyse", "why": "relevé"}],
                }  # fmt: skip
                entries.append(entry)
                by_id[entry["id"]] = entry
                accept(operation, entry["id"])
            continue

        target = by_id.get(operation["id"])
        if not target:
            refuse(operation, "entrée inconnue")
        elif target["frozen"]:  # a person took the card: the model no longer touches it
            refuse(operation, "carte prise : le modèle n'y touche plus")
        elif target["id"] not in allowed:
            refuse(operation, "entrée hors de portée : chapitre clos ou entrée déjà fermée")
        elif kind == "preciser":
            if not text or ratio(text, target["text"]) >= SAME_TEXT_RATIO:
                refuse(operation, "reformulation sans changement de fond")
            else:
                target["text"], target["changed"] = text, operation["raison"]
                target["due"] = operation.get("echeance", "").strip() or target.get("due", "")
                target["versions"] = target["versions"] + [{"text": text, "at": passage["at"], "pos": pos, "by": "analyse", "why": operation["raison"]}]
                target["passages"] = target["passages"] + [passage]
                accept(operation, target["id"])
        elif kind == "fermer":
            if target["type"] != "question":
                refuse(operation, "seule une question se ferme")
            else:
                target["state"], target["answer"], target["closed"] = "fermee", text or operation["raison"], pos
                target["passages"] = target["passages"] + [passage]
                accept(operation, target["id"])
        elif kind == "fusionner":
            into = by_id.get(operation["avec"])
            if not into or into is target or into["id"] not in allowed:
                refuse(operation, "entrée de destination inconnue ou hors de portée")
            else:
                target["state"], target["into"], target["closed"] = "fusionnee", into["id"], pos
                into["passages"] = into["passages"] + target["passages"]
                accept(operation, target["id"])
        else:
            target["state"], target["changed"], target["closed"] = "retiree", operation["raison"], pos
            accept(operation, target["id"])
    return entries, chapters, outcomes


SUMMARY_INPUT_CHARS = 60_000  # what a summary reads of a long meeting: each chapter keeps its share, from its start


def summary_input(chapters, turns, entries, glossary, names=None):
    """The meeting for one summary call: its chapters and what was said in them, then the cards it left."""
    blocks = []
    share = SUMMARY_INPUT_CHARS // max(1, len(chapters))
    for chapter in chapters or [{"title": "Réunion", "start": 0, "end": None}]:
        inside = [t for t in turns if t["start"] >= chapter["start"] and (chapter["end"] is None or t["start"] < chapter["end"])]
        said = "\n".join(f"[{stamp(t['start'])}] {speakers.label(t['speaker'], names)} : {t['text']}" for t in inside)
        blocks.append(f"### {chapter['title']}\n\n{said[:share] or 'Rien de transcrit.'}")
    cards = [e for e in entries if card_kind(e["type"]) and e["state"] == "ouverte"]
    return "\n\n".join([
        f"## Vocabulaire de l'équipe\n\n{glossary or 'Aucun.'}",
        "## Chapitres\n\n" + "\n\n".join(blocks),
        "## Ce que la réunion laisse à faire\n\n" + ("\n".join(f"- {card_kind(e['type'])} · {e['text']}" for e in cards) or "Rien."),
    ])  # fmt: skip


SUMMARY_SCHEMA = {"type": "object", "properties": {"resume": {"type": "string"}}, "required": ["resume"]}


def build_meeting_graph(deps, checkpointer):
    """deps: calls, setting, glossary, ready(last_end, seconds) -> position, lookup(number) or None."""

    def quoi(state):
        return "interpreter" if state["chunk"].get("command") else "analyser"

    def analyser(state):
        schema = analysis_schema(len(state["chunk"]["turns"]), [entry["id"] for entry in editable(state)], deps.setting)
        user = analysis_input(state, deps.glossary, deps.setting.summary, deps.names())
        answer, seconds, call = deps.calls.call("analyser", deps.setting, user, schema)
        return {"operations": answer["operations"], "topic": answer["sujet"], "summary": answer.get("resume", ""), "seconds": seconds, "call": call}

    def appliquer(state):
        pos = deps.ready(state["chunk"]["turns"][-1]["end"], state["seconds"])
        threshold = deps.number_threshold() if deps.number_threshold else None
        entries, chapters, outcomes = apply_operations(state, deps.setting.min_confidence, pos, deps.setting.min_chapter_seconds, deps.setting, threshold)
        touched = [outcome["entry"] for outcome in outcomes if outcome["applied"]]
        numbers = {int(n) for turn in state["chunk"]["turns"] for n in REFERENCE.findall(turn["text"])}
        seen = {reference["number"] for reference in state.get("references", [])}
        return {
            "entries": entries, "chapters": chapters, "touched": touched, "outcomes": outcomes, "ready": pos,
            "wanted": sorted(numbers - seen), "turns_done": state["chunk"]["through"],
        }  # fmt: skip

    def a_chercher(state):
        return "chercher_references" if state["wanted"] and deps.lookup else END

    def chercher_references(state):
        found = [deps.lookup(number) for number in state["wanted"]]
        return {"references": state.get("references", []) + [f for f in found if f], "wanted": []}

    def interpreter(state):
        """A spoken order becomes one bounded command; running it is the caller's job, the same way as a click."""
        numbers = [entry["id"][1:] for entry in state.get("entries", []) if entry["state"] != "retiree"]
        schema = {
            "type": "object",
            "properties": {
                "commande": {"type": "string", "enum": COMMANDS},
                "entree": {"type": "string", "enum": [*numbers, ""]},
                "texte": {"type": "string"},
            },
            "required": ["commande", "entree", "texte"],
        }
        listing = "\n".join(f"- {e['id'][1:]} · {e['type']} · {e['text']}" for e in state.get("entries", []) if e["state"] != "retiree")
        user = f"## Entrées, par numéro\n\n{listing or 'Aucune.'}\n\n## Ordre dicté\n\n{state['chunk']['command']}"
        answer, seconds, _ = deps.calls.call("interpreter", deps.setting, user, schema, prompt=deps.setting.command_prompt)
        return {"understood": {**answer, "heard": state["chunk"]["command"], "at": state["chunk"]["at"]}, "seconds": seconds, "touched": []}

    graph = StateGraph(MeetingState)
    for node in (analyser, appliquer, chercher_references, interpreter):
        graph.add_node(node.__name__, node)
    graph.add_conditional_edges(START, quoi, {"analyser": "analyser", "interpreter": "interpreter"})
    graph.add_edge("analyser", "appliquer")
    graph.add_conditional_edges("appliquer", a_chercher, {"chercher_references": "chercher_references", END: END})
    graph.add_edge("chercher_references", END)
    graph.add_edge("interpreter", END)
    return graph.compile(checkpointer=checkpointer)


MAIL_TYPES = ("mail",)
GESTURES = ("preparer", "reprendre", "editer", "creer", "mail_ouvert", "garder", "pas_utile", "plus_tard", "annuler")
DRAFTED = ("issue", "mail")  # the cards pi writes a draft for


def card_kind(entry_type):
    """What an entry leaves to do: an issue to create, a mail to send, a number from the base to keep or
    drop, or nothing (a decision, a question)."""
    if entry_type == "chiffre":
        return "chiffre"
    return "issue" if entry_type in ISSUE_TYPES else "mail" if entry_type in MAIL_TYPES else None


def gestures(kind, status, has_draft):
    """What a person may do with a card in this state. The graph follows; the page shows only these.
    A number still being looked up has none: Run.allowed says so, from the entry."""
    if kind is None or status in ("redaction", "issue_creee"):
        return ()
    if status in ("pas_utile", "mail_ouvert", "garde"):
        return ("annuler",)
    if kind == "chiffre":
        return ("garder", "pas_utile", "plus_tard")
    done = ("creer",) if kind == "issue" else ("mail_ouvert",)
    return ("preparer", "reprendre", "editer", "pas_utile", "plus_tard") + (done if has_draft else ())


def build_entry_graph(deps, checkpointer):
    """One card's life: drafted, edited, then done (an issue created, a mail opened), not useful or put off.

    deps: entry(id) -> the live entry, draft(id, instruction, previous) -> markdown,
    publish(title, body, repo) -> url, effects. Everything but a created issue can be undone."""

    def attendre(state):
        return {"request": interrupt({"attend": "geste"})}

    def apres_geste(state):
        action, kind = state["request"]["action"], card_kind(deps.entry(state["entry_id"])["type"])
        if action not in gestures(kind, state.get("status"), bool(state.get("draft") or state["request"].get("draft"))):
            return "attendre"
        return {"preparer": "annoncer", "reprendre": "annoncer", "editer": "enregistrer_brouillon", "creer": "verifier_publication",
                "mail_ouvert": "ouvrir_mail", "garder": "garder", "pas_utile": "ecarter", "plus_tard": "remettre", "annuler": "annuler"}[action]  # fmt: skip

    def annoncer(state):
        return {"status": "redaction", "previous": state.get("status", "a_traiter"), "error": ""}

    def rediger(state):
        """A failure of pi is a state like another: the card goes back to what it was, with the reason shown."""
        try:
            draft = deps.draft(state["entry_id"], state["request"].get("instruction", ""), state.get("draft", ""))
        except Exception as error:
            return {"status": state.get("previous") or "a_traiter", "error": f"La rédaction a échoué : {error}"}
        return {"draft": draft, "status": "brouillon", "said": "Le brouillon est prêt à être relu."}

    def enregistrer_brouillon(state):
        """The draft as edited in the dashboard replaces the one pi wrote, and pi stops touching it."""
        return {"draft": state["request"]["draft"], "draft_edited": True, "status": "brouillon"}

    def ouvrir_mail(state):
        """The mail left in the person's own mail client: the meeting only knows it was opened there."""
        return {"status": "mail_ouvert", "previous": state.get("status")}

    def ecarter(state):
        return {"status": "pas_utile", "previous": state.get("status")}

    def garder(state):
        """A number kept for the minutes: it goes to notes.md, under « Chiffres cités »."""
        return {"status": "garde", "previous": state.get("status")}

    def remettre(state):
        return {"later": state.get("later", 0) + 1}

    def annuler(state):
        return {"status": state.get("previous") or ("brouillon" if state.get("draft") else "a_traiter"), "previous": ""}

    def verifier_publication(state):
        """The only way to the node that leaves the machine. What is published is the text sent with the request."""
        request = state["request"]
        draft = request.get("draft") or state["draft"]
        repo = request.get("repo", "")
        result = {"draft": draft, "error": ""}
        if not deps.effects:
            return {**result, "issue": {"refused": "Rejeu : la création d'issue est désactivée, le brouillon est conservé."}}
        if not repo:
            return {**result, "issue": {"refused": "Aucun dépôt indiqué."}}
        if state.get("issue", {}).get("uncertain") and not request.get("force"):
            return result  # the earlier attempt may have gone through: keep asking the user to check
        return {**result, "issue": {"repo": repo}}

    def apres_verification(state):
        return "creer_issue" if set(state["issue"]) == {"repo"} else "attendre"

    def creer_issue(state):
        draft, repo = state["draft"], state["issue"]["repo"]
        title = draft.splitlines()[0].lstrip("# ").strip() if draft.startswith("#") else deps.entry(state["entry_id"])["text"]
        try:
            url = deps.publish(title, draft, repo)
        except Uncertain as error:
            return {"issue": {"uncertain": f"{error} Vérifie sur {repo} si l'issue existe avant de recommencer."}}
        except Exception as error:
            return {"issue": {"refused": f"La création a échoué : {error}"}}
        return {"issue": {"repo": repo, "url": url}, "status": "issue_creee", "said": "L'issue est créée."}

    def apres_creation(state):
        return END if state["issue"].get("url") else "attendre"

    nodes = (attendre, annoncer, rediger, enregistrer_brouillon, ouvrir_mail, garder, ecarter, remettre, annuler, verifier_publication, creer_issue)
    graph = StateGraph(EntryState)
    for node in nodes:
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "attendre")
    graph.add_conditional_edges("attendre", apres_geste, {name: name for name in (
        "attendre", "annoncer", "enregistrer_brouillon", "verifier_publication", "ouvrir_mail", "garder", "ecarter", "remettre", "annuler")})  # fmt: skip
    graph.add_edge("annoncer", "rediger")
    for node in ("rediger", "enregistrer_brouillon", "ouvrir_mail", "garder", "ecarter", "remettre", "annuler"):
        graph.add_edge(node, "attendre")
    graph.add_conditional_edges("verifier_publication", apres_verification, {"attendre": "attendre", "creer_issue": "creer_issue"})
    graph.add_conditional_edges("creer_issue", apres_creation, {"attendre": "attendre", END: END})
    return graph.compile(checkpointer=checkpointer)
