import json
import re

import pytest

from meeting_bot import speakers, transcribe
from meeting_bot.assistant import events, graphs, log, process, settings
from meeting_bot.assistant.run import Run

SETTING = settings.load("base")


def turn(start, speaker, text):
    return events.Turn(start, start + 2, speaker, text)


def chunk(*turns, through):
    return {"turns": [vars(t) for t in turns], "through": through}


def op(kind, text="", id="", quote="", type="ticket", avec="", confidence=0.9, security=False, why="précision", tour=1):
    return {"op": kind, "id": id, "avec": avec, "type": type, "texte": text, "citation": quote, "tour": tour,
            "confiance": confidence, "securite": security, "raison": why}  # fmt: skip


class Model:
    """A scripted model: gives its answers in order, then nothing to do."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0

    def __call__(self, model, think, system, user, schema):
        self.calls += 1
        answer = self.answers.pop(0) if self.answers else {}
        if "commande" in answer or "outil" in answer:
            return json.dumps(answer)
        return json.dumps({"sujet": {"change": answer.get("change", False), "titre": answer.get("title", "Export PDF")},
                           "operations": answer.get("ops", []), "resume": f"résumé {self.calls}"})  # fmt: skip


FIRST = chunk(
    turn(0, "spk-2", "Bonjour. L'export est trop lent. Il faut passer en asynchrone."),
    turn(5, "spk-1", "Est-ce qu'on prévient par courriel ?"),
    through=2,
)
SECOND = chunk(turn(10, "spk-2", "Avec un écran d'attente. Et oui, on prévient par courriel."), through=3)
CREATE = {"ops": [
    op("creer", "Passer l'export en asynchrone.", quote="Il faut passer en asynchrone."),
    op("creer", "Prévient-on par courriel ?", type="question", quote="Est-ce qu'on prévient par courriel ?", tour=2),
]}  # fmt: skip


def run_with(tmp_path, *answers, **options):
    run = Run(tmp_path, SETTING, chat=Model(*answers), **options)
    return run


def texts(run):
    return [(e["entry"]["id"], e["entry"]["state"], e["entry"]["text"]) for e in run.snapshot()["entries"]]


# --- living entries


def test_an_entry_is_created_with_the_sentence_that_founds_it(tmp_path):
    run = run_with(tmp_path, CREATE)
    run.feed(FIRST)

    entry = run.content("e1")
    assert entry["passages"] == [{"at": 0, "speaker": "spk-2", "text": "Il faut passer en asynchrone.", "found": True}]
    assert run.content("e2")["passages"][0]["speaker"] == "spk-1"
    assert run.snapshot()["chapters"] == [{"id": "c1", "title": "Export PDF", "start": 0, "end": None}]
    assert [e["status"] for e in run.snapshot()["entries"]] == ["a_traiter", "a_traiter"]


def test_a_quote_the_model_made_up_is_marked_not_found(tmp_path):
    run = run_with(tmp_path, {"ops": [op("creer", "Refondre le tunnel de paiement.", quote="Il faut refondre le tunnel de paiement.")]})
    run.feed(FIRST)
    assert run.content("e1")["passages"][0]["found"] is False


def test_an_entry_is_refined_and_keeps_its_versions(tmp_path):
    refine = op("preciser", "Passer l'export en asynchrone, avec un écran d'attente.", id="e1", quote="Avec un écran d'attente.", why="ajout de l'écran d'attente")
    reword = op("preciser", "Passer l'export en asynchrone avec un écran d'attente", id="e1", quote="Avec un écran d'attente.")
    run = run_with(tmp_path, CREATE, {"ops": [refine]}, {"ops": [reword]})
    run.feed(FIRST), run.feed(SECOND), run.feed(chunk(turn(20, "spk-1", "Avec un écran d'attente."), through=4))

    entry = run.content("e1")
    assert entry["text"] == "Passer l'export en asynchrone, avec un écran d'attente."
    assert entry["changed"] == "ajout de l'écran d'attente"
    assert [v["text"] for v in entry["versions"]] == ["Passer l'export en asynchrone.", entry["text"]]  # the rewording added none
    assert [p["text"] for p in entry["passages"]] == ["Il faut passer en asynchrone.", "Avec un écran d'attente."]


def test_once_a_person_took_a_card_the_model_no_longer_touches_it(tmp_path):
    refine = op("preciser", "Passer l'export en asynchrone, avec un écran d'attente.", id="e1", quote="Avec un écran d'attente.")
    run = run_with(tmp_path, CREATE, {"ops": [refine, op("retirer", id="e1")]})
    run.feed(FIRST)
    run.act("valider", "e1", text="Rendre l'export asynchrone.")
    assert "e1" not in [entry["id"] for entry in graphs.editable(run.values())]  # not even shown to the model as editable
    run.feed(SECOND)

    entry = run.content("e1")
    assert (entry["text"], entry["state"], entry["frozen"]) == ("Rendre l'export asynchrone.", "ouverte", True)
    assert "proposal" not in entry and entry["versions"][-1]["by"] == "personne"
    assert {e["reason"] for e in run.log.of("operation")[2:]} == {"carte prise : le modèle n'y touche plus"}


def test_a_question_is_closed_by_its_answer_even_chapters_later(tmp_path):
    later = chunk(turn(400, "spk-2", "Autre sujet, la recette. Et oui, on prévient par courriel."), through=3)
    close = op("fermer", "Oui, par courriel.", id="e2", quote="on prévient par courriel")
    run = run_with(tmp_path, CREATE, {"change": True, "title": "Recette", "ops": [close, op("retirer", id="e1")]})
    run.feed(FIRST), run.feed(later)

    assert [c["title"] for c in run.snapshot()["chapters"]] == ["Export PDF", "Recette"]
    question = run.content("e2")
    assert (question["state"], question["answer"]) == ("fermee", "Oui, par courriel.")
    assert run.content("e1")["state"] == "ouverte"  # a ticket of a closed chapter is out of the model's reach


def test_entries_are_merged_and_removed(tmp_path):
    create = {"ops": [op("creer", "Passer l'export en asynchrone.", quote="Il faut passer en asynchrone."),
                      op("creer", "Ajouter un écran d'attente à l'export.", quote="L'export est trop lent."),
                      op("creer", "Réécrire l'export en Rust.", quote="Bonjour.")]}  # fmt: skip
    run = run_with(tmp_path, create, {"ops": [op("fusionner", id="e2", avec="e1"), op("retirer", id="e3", why="abandonné")]})
    run.feed(FIRST), run.feed(SECOND)

    assert [state for _, state, _ in texts(run)] == ["ouverte", "fusionnee", "retiree"]
    assert len(run.content("e1")["passages"]) == 2 and run.content("e2")["into"] == "e1"


def test_what_is_already_there_or_unsure_is_not_created(tmp_path):
    again = {"ops": [op("creer", "Passer l'export en asynchrone", quote="x"), op("creer", "Peut-être revoir le cache.", confidence=0.3)]}
    run = run_with(tmp_path, CREATE, again)
    run.feed(FIRST), run.feed(SECOND)
    assert len(texts(run)) == 2


# --- chapters


def test_a_young_chapter_is_not_cut(tmp_path):
    run = run_with(tmp_path, CREATE, {"change": True, "title": "Recette"}, {"change": True, "title": "Recette"})
    run.feed(FIRST)
    run.feed(SECOND)  # ten seconds in: too early to believe a change of subject
    assert len(run.snapshot()["chapters"]) == 1
    run.feed(chunk(turn(300, "spk-1", "Passons à la recette."), through=4))
    assert [(c["title"], c["start"], c["end"]) for c in run.snapshot()["chapters"]] == [("Export PDF", 0, 300), ("Recette", 300, None)]


def test_a_new_subject_cuts_a_chapter_and_takes_the_entries_said_after_it(tmp_path):
    run = run_with(tmp_path, CREATE)
    run.feed(FIRST)
    run.edit("couper_chapitre", at=4, title="Notification")
    assert [(c["id"], c["title"]) for c in run.snapshot()["chapters"]] == [("c1", "Export PDF"), ("c2", "Notification")]
    assert [e["entry"]["chapter"] for e in run.snapshot()["entries"]] == ["c1", "c2"]


class Forbidden:
    """A model, a pi and a gh that must never be reached."""

    def __call__(self, *args, **kwargs):
        raise AssertionError("reached during a replay")


def test_the_state_is_rebuilt_from_the_log_alone_without_model_or_effect(tmp_path):
    world = World()
    first = run_with(tmp_path, CREATE, {"ops": [op("preciser", "Passer l'export en asynchrone, avec un écran d'attente.", id="e1", quote="Avec un écran d'attente.")]},
                     effects=True, draft=world.draft, publish=world.publish, is_private=lambda repo: True)  # fmt: skip
    heard(first, turn(0, "spk-2", "Il faut passer en asynchrone."))
    first.feed(FIRST), first.feed(SECOND)
    first.act("valider", "e1", text="Rendre l'export asynchrone.")
    first.resume("e1", {"action": "preparer"})
    first.resume("e1", {"action": "creer", "repo": "equipe/prive"})
    first.edit("couper_chapitre", at=4, title="Notification")
    expected = first.snapshot()
    assert expected["entries"][0]["status"] == "issue_creee" and len(world.published) == 1

    with (tmp_path / "journal.jsonl").open("a") as output:
        output.write(json.dumps({"v": 9, "n": 999, "type": "hologramme", "at": 0, "pos": 0}) + "\n")  # a type from the future
        output.write("{not json\n")  # a line cut short by a crash
    never = Forbidden()
    again = Run(tmp_path, SETTING, effects=True, chat=never, draft=never, publish=never, is_private=never)
    assert Run(tmp_path, SETTING).snapshot()["entries"] == expected["entries"]  # nothing wired at all: the film

    rebuilt = again.snapshot()
    assert rebuilt["entries"] == expected["entries"] and rebuilt["chapters"] == expected["chapters"]
    assert rebuilt["turns"] == expected["turns"] and rebuilt["steps"] == expected["steps"]
    assert len(world.published) == 1  # reopening did not publish again


def test_a_log_is_rebuilt_even_after_the_glossary_and_the_prompts_changed(tmp_path, monkeypatch):
    monkeypatch.setattr("meeting_bot.config.GLOSSARY", tmp_path / "glossaire.md")
    (tmp_path / "glossaire.md").write_text("- GraphQL\n")
    first = run_with(tmp_path / "run", CREATE, {"commande": "valider", "entree": "1", "texte": ""})
    first.feed(FIRST), first.command("valide la une", at=8)
    expected = first.snapshot()["entries"]

    (tmp_path / "glossaire.md").write_text("- GraphQL\n- bigint\n")  # the model's input would not be the same today
    assert Run(tmp_path / "run", SETTING, chat=Forbidden()).snapshot()["entries"] == expected


def test_no_replay_can_publish_whatever_its_log_says(tmp_path):
    published = []
    forged = run_with(tmp_path, CREATE, effects=True, draft=lambda *a: "# Brouillon", publish=lambda *a: published.append(a) or "url", is_private=lambda repo: True)
    forged.feed(FIRST)
    forged.resume("e1", {"action": "preparer"})
    with (tmp_path / "journal.jsonl").open("a") as output:  # a creation request with no recorded result behind it
        output.write(json.dumps({"v": 1, "n": 99, "type": "action", "at": 0, "pos": 50, "kind": "creer", "entry": "e1", "params": {"repo": "equipe/public"}}) + "\n")

    Run(tmp_path, SETTING, effects=True, publish=lambda *a: published.append(a) or "url", draft=Forbidden(), is_private=lambda repo: True)
    replay = Run(tmp_path, SETTING, effects=False, publish=lambda *a: published.append(a) or "url", draft=lambda *a: "# B", is_private=lambda repo: True)
    replay.resume("e1", {"action": "creer", "repo": "equipe/public"})
    assert published == []


def test_why_an_operation_was_refused_is_recorded(tmp_path):
    again = {"ops": [op("creer", "Passer l'export en asynchrone", quote="x"), op("creer", "Peut-être revoir le cache.", confidence=0.3),
                     op("preciser", "Autre chose.", id="e1", quote="x"), op("fermer", "Oui.", id="e1", quote="x")]}  # fmt: skip
    run = run_with(tmp_path, CREATE, again)
    run.feed(FIRST)
    run.act("valider", "e1")
    run.feed(SECOND)

    recorded = [(e["op"], e["applied"], e["reason"]) for e in run.log.of("operation")][2:]
    assert recorded == [
        ("creer", False, "déjà relevé : entrée 1"),
        ("creer", False, "confiance 0.30 sous le seuil de 0.60"),
        ("preciser", False, "carte prise : le modèle n'y touche plus"),
        ("fermer", False, "carte prise : le modèle n'y touche plus"),
    ]
    assert all(e["call"] is not None for e in run.log.of("operation"))  # each points at the model call it came from


def test_reprocessing_from_the_analysis_reuses_the_turns_and_replays_the_clicks(tmp_path, monkeypatch):
    meeting = tmp_path / "reunion"
    two = {"ops": [op("creer", "Passer l'export en asynchrone.", quote="Il faut passer en asynchrone."),
                   op("creer", "Prévient-on par courriel ?", quote="Est-ce qu'on prévient par courriel ?", tour=2)]}  # fmt: skip
    original = Run(meeting / "assistant", SETTING, chat=Model(two))
    for said in (turn(0, "spk-2", "Bonjour. L'export est trop lent. Il faut passer en asynchrone."), turn(5, "spk-1", "Est-ce qu'on prévient par courriel ?")):
        original.heard(vars(said))
    original.feed(FIRST)
    original.act("valider", "e1"), original.resume("e2", {"action": "pas_utile"})

    def no_sound(*args, **kwargs):
        raise AssertionError("the transcription stage ran again")

    monkeypatch.setattr(process, "process_audio", no_sound)
    only_question = {"ops": [op("creer", "Prévient-on par courriel ?", type="question", quote="Est-ce qu'on prévient par courriel ?", tour=2)]}
    again = process.reprocess(meeting, SETTING, chat=Model(only_question))

    snapshot = again.snapshot()
    assert [t["text"] for t in snapshot["turns"]] == [t["text"] for t in original.snapshot()["turns"]]
    assert not again.log.of("utterance") and again.log.header()["from"] == "analyse"
    assert snapshot["info"]["orphan_clicks"] == 1  # the click on the ticket has no ticket to land on here
    result = process.evaluate(original.snapshot(), snapshot)
    assert (result["validated"], result["validated_found"], result["discarded"], result["discarded_again"]) == (1, 0, 1, 1)
    assert "## Validées, non retrouvées" in process.evaluation(original.snapshot(), snapshot, "essai")
    assert "Vitesse d'écoute soutenable" in process.write_report(again, "essai").read_text()


def test_a_meeting_without_a_log_gets_one_rebuilt_from_its_transcript(tmp_path):
    lines = ["Il faut passer en asynchrone, c'est important pour tout le monde."] * 3
    transcript = "# Transcript\n\n" + "\n\n".join(f"**[00:00:{i * 10:02d}] moi** : {text}" for i, text in enumerate(lines))
    (tmp_path / "transcript.md").write_text(transcript)

    assert process.reconstruct(tmp_path, SETTING) and not process.reconstruct(tmp_path, SETTING)
    header, *turns = process.read_events(process.source_log(tmp_path))
    assert header["reconstructed"] and [e["type"] for e in turns] == ["turn"] * 3
    assert (tmp_path / "transcript.md").read_text() == transcript
    run = process.reprocess(tmp_path, SETTING, chat=Model({"ops": [op("creer", "Passer l'export en asynchrone.", quote="Il faut passer en asynchrone")]}))
    assert len(run.snapshot()["entries"]) == 1 and run.snapshot()["header"]["reconstructed"]


def test_an_interrupted_run_resumes_without_duplicates(tmp_path):
    model = Model(CREATE)
    run = Run(tmp_path, SETTING, chat=model)
    run.feed(FIRST)
    run.resume("e1", {"action": "pas_utile"})

    resumed = Run(tmp_path, SETTING, chat=model)
    assert resumed.turns_done == 2
    resumed.feed(SECOND)
    assert [(e["entry"]["id"], e["status"]) for e in resumed.snapshot()["entries"]] == [("e1", "pas_utile"), ("e2", "a_traiter")]


def test_a_long_silence_closes_the_chunk_in_progress(tmp_path):
    run = run_with(tmp_path)
    closed = []
    feeder = process.Feeder(run, closed.append, lambda *order: None)
    for said in (turn(0, "spk-1", "Une première phrase assez longue."), turn(4, "spk-1", "Une deuxième phrase assez longue."), turn(200, "spk-2", "Bien plus tard, autre chose.")):
        feeder.turn(said)
    assert [len(c["turns"]) for c in closed] == [2] and closed[0]["through"] == 2


def test_a_reprocessing_computes_when_each_result_would_have_shown():
    steps = [{"last_end": 10, "ready": 40}, {"last_end": 20, "ready": 45}, {"last_end": 200, "ready": 205}]
    assert process.lags(steps) == [30, 25, 5]


# --- the entry graph: what an entry may trigger is set by the path it took


class World:
    """pi and gh as the entry graph sees them, failing on demand."""

    def __init__(self):
        self.published, self.private, self.fail_draft, self.fail_publish = [], True, None, None

    def draft(self, entry_id, instruction, previous):
        if self.fail_draft:
            raise RuntimeError(self.fail_draft)
        return f"# Brouillon de {entry_id}\n\n{instruction}".strip()

    def publish(self, title, body, repo):
        if self.fail_publish:
            raise self.fail_publish
        self.published.append((title, body, repo))
        return f"https://example.test/{repo}/issues/1"


def entry_run(tmp_path, effects=True, security=False):
    world = World()
    create = {"ops": [op("creer", "Passer l'export en asynchrone.", quote="Il faut passer en asynchrone.", security=security),
                      op("creer", "La mise en production est jeudi.", type="decision", quote="Bonjour.")]}  # fmt: skip
    run = run_with(tmp_path, create, effects=effects, draft=world.draft, publish=world.publish, is_private=lambda repo: world.private)
    run.feed(FIRST)
    return run, world


def test_a_card_not_useful_does_nothing_more_until_the_gesture_is_undone(tmp_path):
    run, _ = entry_run(tmp_path)
    assert run.resume("e1", {"action": "pas_utile"})["status"] == "pas_utile"
    with pytest.raises(ValueError):
        run.resume("e1", {"action": "preparer"})
    assert run.resume("e1", {"action": "annuler"})["status"] == "a_traiter"
    assert run.resume("e1", {"action": "preparer"})["status"] == "brouillon"


def test_a_decision_is_not_a_card(tmp_path):
    run, _ = entry_run(tmp_path)
    assert (run.entry("e2")["kind"], run.entry("e2")["gestures"]) == (None, [])
    with pytest.raises(ValueError):
        run.resume("e2", {"action": "preparer"})


def test_a_card_put_off_keeps_its_state_and_counts_it(tmp_path):
    run, _ = entry_run(tmp_path)
    run.resume("e1", {"action": "preparer"})
    put_off = run.resume("e1", {"action": "plus_tard"})
    assert (put_off["status"], put_off["later"]) == ("brouillon", 1)


def test_what_is_published_is_the_text_on_screen(tmp_path):
    run, world = entry_run(tmp_path)
    with pytest.raises(ValueError):
        run.resume("e1", {"action": "creer", "repo": "equipe/prive"})  # no draft yet
    run.resume("e1", {"action": "preparer"})
    done = run.resume("e1", {"action": "creer", "repo": "equipe/prive", "draft": "# Titre retouché\n\nSans la phrase retirée."})
    assert done["status"] == "issue_creee" and done["issue"]["url"].endswith("/issues/1") and done["gestures"] == []
    assert world.published == [("Titre retouché", "# Titre retouché\n\nSans la phrase retirée.", "equipe/prive")]
    assert run.content("e1")["frozen"]


def test_a_mail_is_opened_elsewhere_and_that_can_be_undone(tmp_path):
    run = Run(tmp_path, ACTIONS, chat=Model({"ops": [op("creer", "Prévenir le support.", type="mail", quote="x")]}), draft=lambda *a: "À : support@exemple.fr\nObjet : Export\n\nBonjour.")
    run.feed(FIRST)
    assert "creer" not in run.allowed("e1") and "mail_ouvert" not in run.allowed("e1")  # nothing to send before a draft
    run.resume("e1", {"action": "preparer"})
    assert "mail_ouvert" in run.allowed("e1") and "creer" not in run.allowed("e1")
    assert run.resume("e1", {"action": "mail_ouvert"})["status"] == "mail_ouvert"
    assert run.resume("e1", {"action": "annuler"})["status"] == "brouillon"


def test_a_failure_of_pi_leaves_the_entry_ready_for_another_try(tmp_path):
    run, world = entry_run(tmp_path)
    world.fail_draft = "pi n'a écrit aucun brouillon"
    failed = run.resume("e1", {"action": "preparer"})
    assert (failed["status"], failed["waiting"]) == ("a_traiter", "geste") and "échoué" in failed["error"]
    world.fail_draft = None
    again = run.resume("e1", {"action": "preparer"})
    assert again["status"] == "brouillon" and again["error"] == ""


def test_a_failure_of_gh_leaves_the_draft_editable(tmp_path):
    run, world = entry_run(tmp_path)
    run.resume("e1", {"action": "preparer"})
    world.fail_publish = RuntimeError("HTTP 403")
    failed = run.resume("e1", {"action": "creer", "repo": "equipe/prive"})
    assert failed["status"] == "brouillon" and "HTTP 403" in failed["issue"]["refused"]
    assert run.resume("e1", {"action": "editer", "draft": "# Corrigé"})["draft"] == "# Corrigé"
    world.fail_publish = None
    assert run.resume("e1", {"action": "creer", "repo": "equipe/prive"})["status"] == "issue_creee"


def test_after_a_timeout_nothing_is_created_again_without_a_forced_retry(tmp_path):
    run, world = entry_run(tmp_path)
    run.resume("e1", {"action": "preparer"})
    world.fail_publish = graphs.Uncertain("GitHub n'a pas répondu à temps.")
    assert "Vérifie" in run.resume("e1", {"action": "creer", "repo": "equipe/prive"})["issue"]["uncertain"]
    world.fail_publish = None
    assert run.resume("e1", {"action": "creer", "repo": "equipe/prive"})["status"] == "brouillon" and world.published == []
    assert run.resume("e1", {"action": "creer", "repo": "equipe/prive", "force": True})["status"] == "issue_creee"


def test_a_replay_stops_at_the_draft(tmp_path):
    run, world = entry_run(tmp_path, effects=False)
    run.resume("e1", {"action": "preparer"})
    refused = run.resume("e1", {"action": "creer", "repo": "equipe/prive"})
    assert "Rejeu" in refused["issue"]["refused"] and world.published == [] and refused["status"] == "brouillon"


def test_a_live_card_is_drafted_in_the_background_once_nothing_waits_to_be_analysed(tmp_path):
    import time

    world = World()
    run = run_with(tmp_path, CREATE, draft=world.draft)
    run.follow_drafts, pending = True, [1]
    run.waiting = lambda: len(pending)
    run.feed(FIRST)
    time.sleep(0.8)
    assert run.entry("e1")["status"] == "a_traiter"  # a chunk waits: the analysis goes first
    pending.clear()
    run.jobs.join()
    assert run.entry("e1")["status"] == "brouillon" and run.entry("e2").get("draft") is None  # a question is no card
    assert run.log.of("action")[-1]["params"] == {"by": "auto"}


# --- enriching by hand


def heard(run, *turns):
    for t in turns:
        run.heard(vars(t))


def test_an_entry_is_enriched_by_voice(tmp_path):
    run = run_with(tmp_path, CREATE, effects=True, clipboard=lambda: "https://example.test/doc")
    heard(run, turn(0, "spk-2", "Il faut passer en asynchrone."), turn(5, "spk-1", "Avec un écran d'attente."))
    run.feed(FIRST)

    run.edit("rattacher", "e1", index=1)
    assert [p["text"] for p in run.content("e1")["passages"]] == ["Il faut passer en asynchrone.", "Avec un écran d'attente."]
    run.edit("note", "e1", value="Voir avec le support."), run.edit("lien", "e1")
    assert run.content("e1")["attachments"] == [{"kind": "note", "value": "Voir avec le support."}, {"kind": "lien", "value": "https://example.test/doc"}]


# --- spoken orders


def test_anyone_can_give_an_order_and_the_wake_word_may_be_misheard():
    assert events.spoken_order(turn(0, "spk-1", "Donc voilà. OK greffier, valide le ticket 1."), "OK greffier") == "valide le ticket 1"
    assert events.spoken_order(turn(0, "spk-1", "Okay greffié complète la une"), "OK greffier") == "complète la une"
    assert events.spoken_order(turn(0, "spk-2", "OK greffier, valide le ticket 1."), "OK greffier") == "valide le ticket 1"
    assert events.spoken_order(turn(0, "spk-1", "Le greffier du tribunal est OK."), "OK greffier") is None
    assert events.spoken_order(turn(0, "spk-1", "OK greffier."), "OK greffier") is None
    assert events.spoken_order(turn(0, "spk-1", "Et greffier, complète l'entrée 2."), "OK greffier") == "complète l'entrée 2."[:-1]
    assert events.spoken_order(turn(0, "spk-1", "On a vu le greffier hier."), "OK greffier") is None
    assert events.spoken_order(turn(0, "spk-1", "Je préfère qu'on le traite à part."), "OK greffier") is None
    assert events.spoken_order(turn(0, "spk-1", "Et pendant que j'y pense, ok, greffié, valide l'entrée 1."), "OK greffier") == "valide l'entrée 1"


@pytest.mark.parametrize("said", [
    "On l'a affiché sur l'ordinateur de la salle.",
    "Il faut redémarrer cet ordinateur avant la démo.",
    "Le fichier est passé par ordinateur, pas par la clé.",
])  # fmt: skip
def test_the_computer_named_in_a_sentence_is_not_an_order(said):
    assert events.spoken_order(turn(0, "spk-2", said), "OK ordinateur") is None


def test_a_spoken_order_does_what_a_click_would(tmp_path):
    run = run_with(tmp_path, CREATE, {"commande": "valider", "entree": "1", "texte": ""},
                   {"commande": "completer", "entree": "1", "texte": "à livrer avant la recette"},
                   {"commande": "nouveau_sujet", "entree": "", "texte": "Recette"},
                   {"commande": "inconnue", "entree": "", "texte": ""})  # fmt: skip
    heard(run, turn(0, "spk-2", "Il faut passer en asynchrone."), turn(30, "spk-1", "Avec un écran d'attente."))
    run.feed(FIRST)

    assert run.command("valide le ticket 1", at=20)["done"] == "Entrée 1 retenue : elle attend dans la pile."
    assert run.entry("e1")["status"] == "a_traiter" and run.content("e1")["frozen"]
    assert [click["kind"] for click in run.snapshot()["entries"][0]["clicks"]] == ["valider"]  # the film shows it at its moment
    assert run.command("complète la une, à livrer avant la recette", at=40)["done"] == "Entrée 1 complétée avec 2 phrases."
    assert run.content("e1")["attachments"] == [{"kind": "note", "value": "à livrer avant la recette"}]
    assert len(run.content("e1")["passages"]) == 3
    run.command("nouveau sujet, la recette", at=60)
    assert [c["title"] for c in run.snapshot()["chapters"]] == ["Export PDF", "Recette"]
    assert "non compris" in run.command("fais-moi un café", at=70)["done"]
    assert run.turns_done == 2  # an order is not meeting content: the chunk counter did not move


class Base:
    """The database, as interroger sees it: one result per query, and a count of what reached it."""

    def __init__(self, *results):
        self.results, self.ran = list(results), []

    def run(self, sql):
        self.ran.append(sql)
        return self.results.pop(0)


def test_a_number_asked_by_voice_is_looked_up_in_the_base_and_comes_back_from_the_log(tmp_path):
    base = Base({"count": 1, "header": ["deposes"], "rows": [["21353"]]})
    run = run_with(tmp_path, CREATE, {"commande": "interroger_base", "entree": "", "texte": "combien de dossiers déposés en février sur la médaille ?"},
                   {"outil": "sql", "argument": "SELECT count(*) AS deposes FROM dossiers"}, base=base)  # fmt: skip
    heard(run, turn(0, "spk-2", "Il faut passer en asynchrone."), turn(30, "spk-1", "On parle de la médaille."))
    run.feed(FIRST)
    run.jobs = __import__("queue").Queue()  # held: the card is seen while the base is being asked
    done = run.command("OK ordinateur, combien de dossiers déposés en février sur la médaille ?", at=40)["done"]
    assert done == "Question posée à la base : carte 3."
    card = run.entry("e3")
    assert card["kind"] == "chiffre" and card["gestures"] == [] and card["entry"]["frozen"] and card["entry"]["chapter"] == "c1"
    assert card["entry"]["passages"][0]["text"] == "On parle de la médaille."
    job = run.jobs.get()
    job()
    answer = run.content("e3")["reponse"]
    assert answer["etat"] == "chiffre" and answer["result"]["rows"] == [["21353"]] and len(base.ran) == 1
    assert run.entry("e3")["gestures"] == ["garder", "pas_utile", "plus_tard"]
    run.resume("e3", {"action": "garder"})
    assert run.entry("e3")["status"] == "garde" and run.entry("e3")["gestures"] == ["annuler"]
    asked = [e for e in run.log.of("model_call") if e["node"] == "interroger"][0]["input"]
    assert "Sujet en cours : Export PDF" in asked and "On parle de la médaille." in asked  # the chapter and the last turns

    again = Run(tmp_path, SETTING, chat=Forbidden())  # neither the model nor the base: the log answers
    assert again.content("e3")["reponse"] == answer and again.entry("e3")["status"] == "garde"


def test_no_base_gives_a_card_that_says_so_and_no_number(tmp_path):
    run = run_with(tmp_path, CREATE, {"commande": "interroger_base", "entree": "", "texte": "combien de démarches publiées ?"})
    run.feed(FIRST)
    run.command("OK ordinateur, combien de démarches publiées ?", at=20)
    run.jobs.join()
    answer = run.content("e3")["reponse"]
    assert answer["etat"] == "sans_reponse" and answer["raison"] == "aucune base joignable" and not answer["result"]


def test_a_shared_link_sees_the_number_but_not_the_query_nor_who_asked(tmp_path):
    from meeting_bot.assistant.server import Dashboard

    base = Base({"count": 1, "header": ["n"], "rows": [["7"]]})
    run = run_with(tmp_path, CREATE, {"commande": "interroger_base", "entree": "", "texte": "combien ?"}, {"outil": "sql", "argument": "SELECT 7 AS n"}, base=base)
    heard(run, turn(0, "spk-2", "Il faut passer en asynchrone."))
    run.feed(FIRST)
    run.command("OK ordinateur, combien ?", at=20)
    run.jobs.join()
    board = Dashboard(run, "Essai", "direct", port=0)
    try:
        owner = next(e for e in board.state()["entries"] if e["kind"] == "chiffre")["entry"]
        guest = next(e for e in board.state(guest=True)["entries"] if e["kind"] == "chiffre")["entry"]
    finally:
        board.server.server_close()
    assert owner["reponse"]["sql"] and owner["passages"]
    assert guest["reponse"]["result"]["rows"] == [["7"]] and "sql" not in guest["reponse"] and "tries" not in guest["reponse"]
    assert guest["passages"] == [] and guest["versions"] == []


# --- turns and chunks


def test_chunker_closes_on_turn_count_and_counts_source_turns():
    chunker = events.Chunker(SETTING)
    closed = [c for i in range(SETTING.chunk_turns + 1) for c in chunker.add(turn(i, "spk-1", "Une phrase assez longue pour compter."))]
    assert len(closed) == 1 and closed[0]["through"] == SETTING.chunk_turns
    assert chunker.flush()["through"] == SETTING.chunk_turns + 1


def test_a_monologue_is_cut_at_sentence_ends():
    long = events.Turn(0, 100, "spk-2", "Une phrase assez longue pour compter. " * 200)
    parts = events.split_long(long, SETTING.chunk_chars)
    assert len(parts) > 1 and all(len(p.text) <= SETTING.chunk_chars for p in parts)
    assert parts[0].start == 0 and parts[-1].end == pytest.approx(100)


def test_live_utterances_are_merged_into_the_turns_a_replay_reads():
    merger = events.TurnMerger()
    said = [events.Turn(0, 1, "spk-1", "Bonjour."), events.Turn(1.5, 3, "spk-1", "On commence."), events.Turn(3.2, 4, "spk-2", "Oui."), events.Turn(9, 10, "spk-2", "Alors.")]
    closed = [t for t in map(merger.add, said) if t] + [merger.flush()]
    assert [(t.speaker, t.text) for t in closed] == [("spk-1", "Bonjour. On commence."), ("spk-2", "Oui."), ("spk-2", "Alors.")]


def test_tracing_is_off():
    import langsmith.utils

    assert not langsmith.utils.tracing_is_enabled()


# --- gh, behind a double


@pytest.fixture
def fake_gh(tmp_path, monkeypatch):
    log = tmp_path / "gh.log"
    script = tmp_path / "gh"
    script.write_text(
        "#!/bin/sh\n"
        f'echo "$@" >> {log}\n'
        'case "$1 $2" in\n'
        '  "api repos/equipe/depot/issues/14762") echo \'{"title":"Add indexes","state":"closed","url":"u","pr":true}\' ;;\n'
        '  "api "*) exit 1 ;;\n'
        '  "repo view") echo PUBLIC ;;\n'
        '  "issue create") cat > /dev/null; echo https://example.test/issues/7 ;;\n'
        "esac\n"
    )
    script.chmod(0o755)
    monkeypatch.setenv("MEETING_GH", str(script))
    monkeypatch.setattr("meeting_bot.config.GH_REPO", "equipe/depot")
    return log


def test_a_cited_number_is_looked_up_once_and_only_the_number_leaves(tmp_path, fake_gh):
    from meeting_bot.assistant import actions

    run = Run(tmp_path, SETTING, effects=True, chat=Model(), lookup=actions.lookup)
    run.feed(chunk(turn(0, "spk-1", "La PR 14762 est prête, et le secret du client c'est tartempion."), through=1))
    run.feed(chunk(turn(5, "spk-2", "Oui la PR 14762, et l'issue 99999 aussi."), through=2))

    references = run.snapshot()["references"]
    assert [(r["number"], r["state"]) for r in references] == [(14762, "closed")]
    assert references[0]["said"] == "La PR 14762, « Add indexes », est fermée."
    sent = fake_gh.read_text()
    assert sent.count("issues/14762") == 1 and "tartempion" not in sent


def test_gh_actions(fake_gh):
    from meeting_bot.assistant import actions

    assert actions.publish("Titre", "Corps", "equipe/depot") == "https://example.test/issues/7"


# --- the dashboard's API


def call(dashboard, path, body=None, token=True, host=None):
    import urllib.error
    import urllib.request

    headers = {"X-Meeting-Token": dashboard.token} if token else {}
    if host:
        headers["Host"] = host
    request = urllib.request.Request(dashboard.url.rstrip("/") + path, json.dumps(body).encode() if body else None, headers)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read()) if path != "/" else response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


@pytest.fixture
def dashboard(tmp_path, monkeypatch):
    from meeting_bot.assistant.server import Dashboard

    monkeypatch.setattr("meeting_bot.config.GLOSSARY", tmp_path / "glossaire.md")
    run, world = entry_run(tmp_path / "run", effects=False)
    heard(run, turn(0, "spk-2", "Il faut passer en asynchrone."), turn(5, "spk-1", "Avec un écran d'attente, Rafael."))
    board = Dashboard(run, "Essai", "rejeu", port=0)
    board.world = world
    board.start()
    yield board
    board.server.shutdown()


def by_id(dashboard, entry_id):
    return next(e for e in call(dashboard, "/api/state")[1]["entries"] if e["entry"]["id"] == entry_id)


def wait_for(dashboard, entry_id, ready):
    import time

    for _ in range(50):
        if ready(by_id(dashboard, entry_id)):
            return by_id(dashboard, entry_id)
        time.sleep(0.1)
    raise AssertionError("the entry never got there")


def test_the_page_and_the_state_are_served(dashboard):
    status, page = call(dashboard, "/", token=False)
    assert status == 200 and dashboard.token in page
    assert not re.search(r"""(src|@import|url\()\s*=?\s*["']?https?://""", page)  # nothing is loaded from elsewhere
    status, state = call(dashboard, "/api/state")
    assert status == 200 and state["title"] == "Essai" and len(state["turns"]) == 2 and state["chapters"][0]["title"] == "Export PDF"
    assert [(e["kind"], e["gestures"]) for e in state["entries"]] == [("issue", ["preparer", "reprendre", "editer", "pas_utile", "plus_tard"]), (None, [])]
    assert call(dashboard, "/api/state?from=2")[1]["turns"] == []


def test_a_card_is_not_useful_then_brought_back(dashboard):
    assert call(dashboard, "/api/entries/e1", {"action": "pas_utile"})[0] == 200
    assert by_id(dashboard, "e1")["status"] == "pas_utile" and by_id(dashboard, "e1")["entry"]["frozen"]
    assert call(dashboard, "/api/entries/e1", {"action": "preparer"})[0] == 409  # not useful until undone
    assert call(dashboard, "/api/entries/e2", {"action": "pas_utile"})[0] == 409  # a decision is no card
    assert call(dashboard, "/api/entries/e1", {"action": "annuler"})[0] == 200 and by_id(dashboard, "e1")["status"] == "a_traiter"


def test_a_draft_is_prepared_and_a_failure_of_pi_shows_on_the_card(dashboard):
    dashboard.world.fail_draft = "pi n'a écrit aucun brouillon"
    assert call(dashboard, "/api/entries/e1", {"action": "preparer"})[1] == {"started": True}
    failed = wait_for(dashboard, "e1", lambda e: e.get("error") and not e["busy"])
    assert failed["status"] == "a_traiter" and "échoué" in failed["error"]
    dashboard.world.fail_draft = None
    call(dashboard, "/api/entries/e1", {"action": "preparer"})
    drafted = wait_for(dashboard, "e1", lambda e: e.get("draft") and not e["busy"])
    assert not drafted["error"]
    assert call(dashboard, "/api/entries/e1", {"action": "editer", "draft": "# Titre corrigé"})[0] == 200
    assert (dashboard.run.drafts_dir / "e1.md").read_text() == "# Titre corrigé"
    assert "Rejeu" in call(dashboard, "/api/entries/e1", {"action": "creer", "repo": "a/b", "draft": "# Autre"})[1]["issue"]["refused"]


def test_hand_edits_go_through_the_page(dashboard):
    assert call(dashboard, "/api/edit", {"kind": "rattacher", "entry": "e1", "index": 1})[0] == 200
    assert call(dashboard, "/api/edit", {"kind": "note", "entry": "e1", "value": "À voir avec le support."})[0] == 200
    assert len(by_id(dashboard, "e1")["entry"]["passages"]) == 2
    assert call(dashboard, "/api/edit", {"kind": "rattacher", "entry": "e9", "index": 1})[0] == 409
    assert call(dashboard, "/api/edit", {"kind": "renommer_chapitre", "chapter": "c1", "title": "Export"})[0] == 409  # gone: action, not editing
    assert [e["kind"] for e in call(dashboard, "/api/events?type=action")[1]] == ["rattacher", "note", "rattacher", "renommer_chapitre"]


def test_the_state_reports_errors_and_its_own_failures(dashboard):
    dashboard.run.info["error"] = "L'analyse a échoué : connexion refusée"
    assert "refusée" in call(dashboard, "/api/state")[1]["info"]["error"]
    dashboard.run.info["audio"] = {"micro": object()}  # something json cannot write
    status, body = call(dashboard, "/api/state")
    assert status == 500 and "error" in body


def test_a_click_in_a_replay_happens_where_the_viewer_is(dashboard):
    call(dashboard, "/api/entries/e1", {"action": "plus_tard", "at": 754.5})
    entry = by_id(dashboard, "e1")
    assert entry["clicks"] == [{"pos": 754.5, "kind": "plus_tard"}] and entry["entry"]["born"] <= 754.5


def test_the_inspector_shows_a_model_call_and_what_the_code_made_of_it(dashboard):
    status, events = call(dashboard, "/api/events?type=model_call")
    assert status == 200 and len(events) == 1 and "input" not in events[0] and events[0]["node"] == "analyser"
    full = call(dashboard, f"/api/events/{events[0]['n']}")[1]
    assert "## Nouveau morceau" in full["input"] and json.loads(full["output"])["operations"]
    operations = [e for e in call(dashboard, "/api/events?type=operation")[1] if e["call"] == events[0]["n"]]
    assert [(o["op"], o["applied"]) for o in operations] == [("creer", True), ("creer", True)]
    assert {e["type"] for e in call(dashboard, "/api/events?entry=e1")[1]} == {"operation"}
    call(dashboard, "/api/entries/e1", {"action": "preparer"})
    wait_for(dashboard, "e1", lambda e: e.get("draft") and not e["busy"])
    assert [e["type"] for e in call(dashboard, "/api/events?entry=e1")[1]] == ["operation", "action", "effect"]
    assert call(dashboard, "/api/events/9999")[0] == 404


def test_the_film_is_read_only(dashboard):
    dashboard.mode = "film"
    assert call(dashboard, "/api/entries/e1", {"action": "pas_utile"})[0] == 409
    assert call(dashboard, "/api/edit", {"kind": "note", "entry": "e1", "value": "x"})[0] == 409
    assert by_id(dashboard, "e1")["status"] == "a_traiter"


def test_the_sound_is_served_in_ranges_and_only_with_the_token(dashboard, tmp_path):
    meeting = tmp_path / "reunion"
    (meeting / "audio").mkdir(parents=True)
    (meeting / "audio" / "ecoute.m4a").write_bytes(bytes(range(200)))
    dashboard.meeting_dir = meeting
    import urllib.error
    import urllib.request

    request = urllib.request.Request(dashboard.url + "audio", headers={"X-Meeting-Token": dashboard.token, "Range": "bytes=10-19"})
    with urllib.request.urlopen(request) as response:
        assert response.status == 206 and response.read() == bytes(range(10, 20)) and response.headers["Content-Range"] == "bytes 10-19/200"
    with urllib.request.urlopen(dashboard.url + f"audio?token={dashboard.token}") as response:
        assert response.status == 200 and len(response.read()) == 200
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(dashboard.url + "audio")
    assert call(dashboard, "/api/state")[1]["has_sound"] is True


def test_requests_from_elsewhere_are_refused(dashboard):
    assert call(dashboard, "/api/state", token=False)[0] == 403
    assert call(dashboard, "/api/entries/e1", {"action": "pas_utile"}, token=False)[0] == 403
    assert call(dashboard, "/api/state", host="evil.example:80")[0] == 403
    assert by_id(dashboard, "e1")["status"] == "a_traiter"


def test_a_shared_link_only_watches(dashboard):
    import urllib.request

    tunnel = "abcd.ngrok-free.app"
    assert call(dashboard, "/", token=False, host=tunnel)[0] == 403  # the page alone no longer hands out a token
    request = urllib.request.Request(dashboard.url + f"?invite={dashboard.guest_token}", headers={"Host": tunnel})
    with urllib.request.urlopen(request) as response:
        page = response.read().decode()
    assert dashboard.guest_token in page and dashboard.token not in page and 'const GUEST = "1" === "1"' in page
    guest = {"X-Meeting-Token": dashboard.guest_token, "Host": tunnel}
    with urllib.request.urlopen(urllib.request.Request(dashboard.url + "api/state", headers=guest)) as response:
        assert response.status == 200
    with pytest.raises(urllib.error.HTTPError) as refused:
        urllib.request.urlopen(urllib.request.Request(dashboard.url + "api/entries/e1", b'{"action": "pas_utile"}', guest))
    assert refused.value.code == 403 and by_id(dashboard, "e1")["status"] == "a_traiter"
    for path in ("api/events", "api/events?type=model_call", "api/events/0"):  # the log holds every model call's input and output
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(urllib.request.Request(dashboard.url + path, headers=guest))
        assert refused.value.code == 403
    assert call(dashboard, "/api/events")[0] == 200 and call(dashboard, "/api/events/0")[0] == 200
    assert 'const GUEST = "" === "1"' in call(dashboard, "/", token=False)[1]  # this machine's page keeps every gesture


# --- one feed for live and replay


def test_an_order_is_run_after_what_was_said_before_it_and_is_not_meeting_content(tmp_path):
    from meeting_bot.assistant.process import Feeder

    run = run_with(tmp_path, CREATE, {"commande": "valider", "entree": "1", "texte": ""})
    seen = []
    feeder = Feeder(run, lambda c: (seen.append("morceau"), run.feed(c)), lambda order, at, speaker: (seen.append(order), run.command(order, at, speaker)))
    for said in (turn(0, "spk-2", "Il faut passer en asynchrone, c'est urgent."), turn(5, "spk-1", "OK ordinateur, valide le ticket 1."), turn(9, "spk-1", "Passons à la suite de la réunion.")):
        feeder.turn(said)
    feeder.flush()

    assert seen == ["morceau", "valide le ticket 1", "morceau"]
    assert run.content("e1")["frozen"]
    assert len(run.turns()) == 3 and run.turns_done == 3


def test_an_event_written_after_a_line_cut_by_a_crash_is_kept(tmp_path):
    path = tmp_path / "journal.jsonl"
    path.write_text('{"v": 1, "n": 0, "type": "meeting", "at": 0, "pos": 0}\n{"v": 1, "n": 1, "type": "tu')
    log.EventLog(path).append("turn", 3.0, turn={"start": 1, "end": 3, "speaker": "spk-1", "text": "Bonjour."})

    assert [event["type"] for event in log.EventLog(path).events] == ["meeting", "turn"]


def test_a_model_call_records_its_tokens_and_its_reasoning_time(tmp_path, monkeypatch):
    sent = {}

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return json.dumps({"message": {"content": '{"ok": true}', "thinking": "x" * 300}, "prompt_eval_count": 1200,
                               "eval_count": 400, "eval_duration": 8e9}).encode()  # fmt: skip

    def urlopen(request, timeout):
        sent.update(json.loads(request.data))
        return Answer()

    monkeypatch.setattr(log.urllib.request, "urlopen", urlopen)
    calls = log.ModelCalls(lambda kind, **data: {**data, "n": 0})
    calls.chat = log.ollama_chat
    calls.call("analyser", SETTING, "texte", {"type": "object"})

    assert sent["options"] == {"temperature": 0, "seed": 42, "num_ctx": 32768}
    recorded = calls.known[next(iter(calls.known))]
    assert (recorded["tokens_in"], recorded["tokens_out"], recorded["thinking_chars"]) == (1200, 400, 300)
    assert recorded["thinking_seconds"] == pytest.approx(8 * 300 / 312, abs=0.001)


def test_an_utterance_carries_its_speaker_and_keeps_its_track(tmp_path):
    run = run_with(tmp_path)
    pipeline = process.Pipeline(run, lambda chunk: None, lambda *order: None)
    pipeline.utterance(transcribe.Line(0, 2, "sortie", "Bonjour à tous."))
    pipeline.finish()

    said = run.log.of("utterance")[0]
    assert (said["track"], said["speaker"]) == ("sortie", {"id": "spk-2", "source": "piste", "confidence": 1.0})
    assert run.turn_list[0]["speaker"] == "spk-2"


def test_an_older_log_that_named_the_tracks_is_read_with_speakers(tmp_path):
    path = tmp_path / "journal.jsonl"
    old = [{"v": 1, "n": 0, "type": "meeting", "at": 0, "pos": 0, "setting": "base"},
           {"v": 1, "n": 1, "type": "turn", "at": 0, "pos": 2, "turn": {"start": 0, "end": 2, "speaker": "les autres", "text": "Bonjour."}},
           {"v": 1, "n": 2, "type": "turn", "at": 0, "pos": 4, "turn": {"start": 2, "end": 4, "speaker": "moi", "text": "Salut."}}]  # fmt: skip
    path.write_text("".join(json.dumps(event) + "\n" for event in old))

    assert [turn["speaker"] for turn in Run(tmp_path, SETTING).turns()] == ["spk-2", "spk-1"]


def test_what_was_said_before_the_order_in_its_turn_is_analysed(tmp_path):
    from meeting_bot.assistant.process import Feeder

    run = run_with(tmp_path, CREATE, {"commande": "valider", "entree": "1", "texte": ""})
    chunks, orders = [], []
    feeder = Feeder(run, lambda c: (chunks.append(c), run.feed(c)), lambda order, at, speaker: orders.append((order, speaker)))
    feeder.turn(turn(0, "spk-2", "Il faut passer en asynchrone, et pendant que j'y pense, OK ordinateur, valide le ticket 1."))
    feeder.flush()

    assert [t["text"] for c in chunks for t in c["turns"]] == ["Il faut passer en asynchrone, et pendant que j'y pense"]
    assert orders == [("valide le ticket 1", "spk-2")]
    assert run.turns_done == 1


def test_an_order_keeps_who_gave_it(tmp_path):
    run = run_with(tmp_path, {"commande": "inconnue", "entree": "", "texte": ""})
    run.command("fais-moi un café", at=3, speaker="spk-2")
    assert run.log.of("order")[0]["speaker"] == "spk-2"


# --- the analysis that leaves only issues and mails


ACTIONS = settings.load("actions")


def test_the_actions_setting_asks_for_issues_and_mails_with_a_deadline_and_no_summary():
    schema = graphs.analysis_schema(3, ["e1"], ACTIONS)
    operation = schema["properties"]["operations"]["items"]
    assert operation["properties"]["type"]["enum"] == ["issue", "mail"] and "echeance" in operation["required"]
    assert "resume" not in schema["properties"]
    assert "resume" in graphs.analysis_schema(3, ["e1"], SETTING)["properties"]  # older settings are read as they were


def test_without_a_summary_the_code_keeps_the_memory(tmp_path):
    state = {"chunk": FIRST, "summary": "", "entries": [], "chapters": [{"id": "c1", "title": "Ouverture", "start": 0, "end": 60},
                                                                         {"id": "c2", "title": "Export PDF", "start": 60, "end": None}]}  # fmt: skip
    text = graphs.analysis_input(state, "", summary=False)
    assert "Résumé" not in text and "## Chapitres déjà passés\n\n- Ouverture" in text and "## Sujet en cours\n\nExport PDF" in text


def test_a_mail_is_raised_with_its_deadline(tmp_path):
    mail = {**op("creer", "Prévenir les utilisateurs de la recette de la migration de mardi matin.", type="mail", quote="Il faut passer en asynchrone."), "echeance": "avant mardi"}
    run = Run(tmp_path, ACTIONS, chat=Model({"ops": [mail]}))
    run.feed(FIRST)
    assert (run.content("e1")["type"], run.content("e1")["due"]) == ("mail", "avant mardi")


# --- the summary


class Summarizer(Model):
    def __call__(self, model, think, system, user, schema):
        if "resume" in schema["properties"] and "operations" not in schema["properties"]:
            self.calls += 1
            return json.dumps({"resume": f"**Export PDF** : on passe en asynchrone. ({self.calls})"})
        return super().__call__(model, think, system, user, schema)


def test_a_summary_is_asked_then_read_again_from_the_log(tmp_path):
    run = Run(tmp_path, ACTIONS, chat=Summarizer(CREATE))
    heard(run, turn(0, "spk-2", "Il faut passer en asynchrone."))
    run.feed(FIRST)
    recap = run.act("resumer")
    assert recap["text"].startswith("**Export PDF**") and run.snapshot()["recap"]["by"] == "personne"
    call = [e for e in run.log.of("model_call") if e["node"] == "resumer"][0]
    assert "### Export PDF" in call["input"] and "Locuteur 2 : Il faut passer en asynchrone." in call["input"]

    assert Run(tmp_path, ACTIONS, chat=Forbidden()).snapshot()["recap"]["text"] == recap["text"]


def test_a_summary_waits_for_the_analysis(tmp_path):
    import time

    run = Run(tmp_path, ACTIONS, chat=Summarizer(CREATE))
    pending = [1]
    run.waiting = lambda: len(pending)
    run.in_background(run.summarize)
    time.sleep(0.8)
    assert run.recap is None
    pending.clear()
    run.jobs.join()
    assert run.recap is not None


def test_the_notes_get_the_done_cards_by_chapter_and_the_rest_apart(tmp_path):
    from meeting_bot.assistant import assist

    three = {"ops": [op("creer", "Rendre l'export asynchrone.", type="issue", quote="Il faut passer en asynchrone."),
                     {**op("creer", "Demander au support s'il faut un courriel.", type="mail", quote="Est-ce qu'on prévient par courriel ?", tour=2), "echeance": "jeudi"},
                     op("creer", "Réécrire l'export en Rust.", type="issue", quote="Bonjour.")]}  # fmt: skip
    drafts = {"e1": "# Rendre l'export PDF asynchrone\n\nTrop lent.", "e2": "À : support@exemple.fr\nObjet : Courriel ou interface ?\n\nBonjour,"}
    run = Run(tmp_path, ACTIONS, chat=Summarizer(three), effects=True, draft=lambda entry_id, *a: drafts.get(entry_id, "# Rust"),
              publish=lambda *a: "https://example.test/issues/7", is_private=lambda repo: True)  # fmt: skip
    run.feed(FIRST)
    for entry_id in ("e1", "e2", "e3"):
        run.resume(entry_id, {"action": "preparer"})
    run.resume("e1", {"action": "creer", "repo": "equipe/prive"}), run.resume("e2", {"action": "mail_ouvert"})
    run.act("resumer")

    text = assist.entries_text(run.snapshot())
    done, rest = text.split("## Pas utiles")
    assert "### Export PDF" in done and "Issue : Rendre l'export PDF asynchrone — Locuteur 2 — issue créée : https://example.test/issues/7 [00:00:00]" in done
    assert "Mail : Courriel ou interface ? — Locuteur 1 — jeudi — mail ouvert, à : support@exemple.fr" in done
    assert "## Résumé écrit pendant la réunion" in done
    assert "## Non traitées\n\n- Issue : Rust" in rest and "moi" not in text.lower().split()


CHIFFRES = settings.load("chiffres")


def number_op(question, form="question", confidence=0.9, said="", quote="Il faut passer en asynchrone.", id="", kind="creer", tour=1):
    return {**op(kind, question, id=id, quote=quote, type="chiffre", confidence=confidence, tour=tour), "question": question, "forme": form, "valeur_dite": said, "echeance": ""}


def numbers_seen(run):
    return [(e["entree"], e["envoye"], e["motif"]) for e in run.log.of("chiffre_route")]


def test_a_number_the_model_sees_is_routed_by_the_code_and_looked_up_in_the_background(tmp_path):
    answer = {"count": 1, "header": ["n"], "rows": [["1522"]]}
    run = Run(tmp_path, CHIFFRES, chat=Model(
        {"ops": [number_op("Combien de démarches publiées ont un titre de section conditionné ?", form="hypothese", said="peu"),
                 number_op("Combien d'erreurs Sentry sur l'export ?", form="hors_base"),
                 number_op("Combien de dossiers d'après la gazette ?", form="deja_source"),
                 number_op("Combien de démarches utilisent le routage ?", confidence=0.5)]},
        {"outil": "sql", "argument": "SELECT 1522 AS n"}), base=Base(answer))  # fmt: skip
    run.feed(FIRST)
    entry = run.content("e1")
    assert entry["type"] == "chiffre" and entry["forme"] == "hypothese" and entry["valeur_dite"] == "peu" and not entry["frozen"]
    assert numbers_seen(run) == [("e1", True, None), (None, False, "hors base"), (None, False, "chiffre déjà donné avec sa source"),
                                 (None, False, "confiance 0.50 sous le seuil des chiffres de 0.70")]  # fmt: skip
    assert [e["forme"] for e in run.log.of("chiffre_detecte")] == ["hypothese", "hors_base", "deja_source", "question"]
    assert [e["type_entree"] for e in run.log.of("operation")][:4] == ["chiffre"] * 4  # still « operation » events
    run.jobs.join()
    assert run.content("e1")["reponse"]["result"]["rows"] == [["1522"]] and run.entry("e1")["gestures"] == ["garder", "pas_utile", "plus_tard"]

    again = Run(tmp_path, CHIFFRES, chat=Forbidden())  # the film: neither the model nor the base
    assert again.content("e1")["reponse"] == run.content("e1")["reponse"] and numbers_seen(again) == numbers_seen(run)


def test_numbers_are_capped_per_chapter_and_per_three_minutes(tmp_path):
    late = chunk(turn(400, "spk-1", "Et les brouillons ?"), turn(700, "spk-2", "Et les corrections ?"), turn(1000, "spk-1", "Et les usagers ?"),
                 turn(1300, "spk-2", "Et les instructeurs ?"), through=6)  # fmt: skip
    run = Run(tmp_path, CHIFFRES, chat=Model(
        {"ops": [number_op("Combien de démarches publiées ?"), number_op("Combien de dossiers déposés hier ?", quote="Est-ce qu'on prévient par courriel ?")]},
        {"ops": [number_op(f"Combien de {what} ?", quote=f"Et les {what} ?", tour=i)
                 for i, what in enumerate(("brouillons", "corrections", "usagers", "instructeurs"), 1)]}))  # fmt: skip
    run.feed(FIRST)
    run.feed(late)
    assert numbers_seen(run)[1] == (None, False, "plafond de 1 chiffre par tranche de 3 minutes")
    assert [e[1] for e in numbers_seen(run)[2:]] == [True, True, False, False]
    assert numbers_seen(run)[-1][2] == "plafond de 3 chiffres par chapitre"


def test_two_numbers_marked_not_useful_raise_the_threshold_for_the_rest_of_the_meeting(tmp_path):
    far = lambda start, text: chunk(turn(start, "spk-1", text), through=int(start))
    run = Run(tmp_path, CHIFFRES, chat=Model(
        {"ops": [number_op("Combien de démarches publiées ?")]},
        {"ops": [number_op("Combien de dossiers déposés hier ?", quote="Et hier ?")]},
        {"outil": "sql", "argument": "SELECT 1 AS n"}, {"outil": "sql", "argument": "SELECT 1 AS n"},
        {"ops": [number_op("Combien de brouillons ?", quote="Et les brouillons ?", confidence=0.75)]}), base=Base(*[{"count": 1, "header": ["n"], "rows": [["1"]]}] * 2))  # fmt: skip
    run.jobs = __import__("queue").Queue()  # held: the two look-ups run here, in order, between the analyses
    run.feed(FIRST)
    run.feed(far(400, "Et hier ?"))
    for _ in range(2):
        run.jobs.get()()
    for entry_id in ("e1", "e2"):
        run.resume(entry_id, {"action": "pas_utile"})
    assert [e["seuil"] for e in run.log.of("seuil_chiffre")] == [0.8]
    run.feed(far(800, "Et les brouillons ?"))
    assert numbers_seen(run)[-1] == (None, False, "confiance 0.75 sous le seuil des chiffres de 0.80")
    assert numbers_seen(Run(tmp_path, CHIFFRES, chat=Forbidden())) == numbers_seen(run)  # the same threshold, at the same moment


def test_the_notes_get_the_kept_numbers_with_their_query_and_the_others_apart(tmp_path, monkeypatch):
    from meeting_bot.assistant import assist

    monkeypatch.setattr("meeting_bot.config.DB_COPY_END", "2026-03-12")
    base = Base({"count": 1, "header": ["deposes"], "rows": [["21353"]]}, {"count": 1, "header": ["n"], "rows": [["7"]]})
    run = run_with(tmp_path, CREATE, {"commande": "interroger_base", "entree": "", "texte": "combien de dossiers déposés en février ?"},
                   {"outil": "sql", "argument": "SELECT count(*) AS deposes\nFROM dossiers"},
                   {"commande": "interroger_base", "entree": "", "texte": "combien de démarches ?"},
                   {"outil": "sql", "argument": "SELECT 7 AS n"}, base=base)  # fmt: skip
    heard(run, turn(0, "spk-2", "Il faut passer en asynchrone."))
    run.feed(FIRST)
    run.command("combien de dossiers déposés en février ?", at=20)
    run.jobs.join()
    run.command("combien de démarches ?", at=30)
    run.jobs.join()
    run.resume("e3", {"action": "garder"})

    text = assist.entries_text(run.snapshot())
    cited = text.split("## Chiffres cités")[1]
    assert "- 21\u202f353 deposes — question : combien de dossiers déposés en février ? — copie de la base au 2026-03-12 [00:00:20]" in cited
    assert "  ```sql\n  SELECT count(*) AS deposes\n  FROM dossiers\n  ```" in cited and "combien de démarches" not in cited
    assert "- Chiffre : combien de démarches ? —" in text.split("## Non traitées")[1].split("## Chiffres cités")[0]


def test_a_card_shows_its_fields_and_saves_them_back_into_its_draft(dashboard):
    call(dashboard, "/api/entries/e1", {"action": "preparer"})
    drafted = wait_for(dashboard, "e1", lambda e: e.get("draft") and not e["busy"])
    assert drafted["fields"]["title"] == "Brouillon de e1"
    assert call(dashboard, "/api/edit", {"kind": "champs", "entry": "e1", "card": "issue", "fields": {"title": "Export asynchrone", "description": "Trop lent."}})[0] == 200
    saved = by_id(dashboard, "e1")
    assert saved["draft"] == "# Export asynchrone\n\nTrop lent.\n" and saved["fields"]["description"] == "Trop lent."


def test_a_spoken_order_is_shown_where_it_was_said_never_from_the_start(dashboard):
    dashboard.run.info["voice"] = {"heard": "écarte la une", "done": "fait"}
    dashboard.run.log.append("understood", 120.0, commande="ecarter", entree="1", texte="", heard="écarte la une", at=118.0, done="Entrée 1 marquée pas utile.")
    state = call(dashboard, "/api/state")[1]
    assert "voice" not in state["info"] and state["orders"] == [{"pos": 120.0, "heard": "écarte la une", "commande": "ecarter", "entree": "1", "done": "Entrée 1 marquée pas utile."}]
    dashboard.mode = "direct"
    assert call(dashboard, "/api/state")[1]["info"]["voice"]["heard"] == "écarte la une"


def test_a_summary_asked_from_the_page_waits_its_turn_and_the_film_cannot_ask(dashboard):
    dashboard.mode = "film"
    assert call(dashboard, "/api/summary", {"at": 0})[0] == 409


# --- voices named by hand


def test_a_voice_named_and_merged_by_hand_is_read_back_and_reaches_the_model(tmp_path):
    run = Run(tmp_path, ACTIONS, chat=Model({"ops": []}, {"ops": []}))
    run.feed(FIRST)
    run.name_speaker("spk-2", "Aurélie"), run.merge_speakers("spk-5", "spk-2")
    with pytest.raises(ValueError):
        run.merge_speakers("spk-2", "spk-2")
    assert speakers.names(Run(tmp_path, ACTIONS, chat=Forbidden()).log.events) == {"spk-2": "Aurélie", "spk-5": "Aurélie"}

    run.feed(SECOND)
    asked = [e for e in run.log.of("model_call") if e["node"] == "analyser"][-1]["input"]
    assert "Aurélie : Avec un écran d'attente." in asked


def test_a_voice_is_named_from_the_page_but_not_in_the_film(dashboard):
    assert call(dashboard, "/api/speaker", {"action": "nommer", "speaker": "spk-2", "name": "Aurélie", "at": 3})[0] == 200
    state = call(dashboard, "/api/state")[1]
    assert state["voices"] == [{"pos": 3.0, "type": "speaker_named", "speaker": "spk-2", "name": "Aurélie", "from": None, "into": None}]
    assert call(dashboard, "/api/speaker", {"action": "fondre", "speaker": "spk-1", "into": "spk-2"})[0] == 200
    dashboard.mode = "film"
    assert call(dashboard, "/api/speaker", {"action": "nommer", "speaker": "spk-1", "name": "Jacques"})[0] == 409


# --- three bugs the review found


def test_a_draft_also_waits_for_the_chunks_queued_live(tmp_path, monkeypatch):
    import queue
    from meeting_bot.assistant import assist

    run = run_with(tmp_path)
    items = queue.Queue()
    monkeypatch.setattr(assist.threading, "Thread", lambda target, args, daemon: type("T", (), {"start": lambda self: None})())
    assist.start_analysis(run, items)
    items.put(("chunk", {}, 0.0))
    assert run.waiting() == 1


def test_a_replay_reads_an_older_log_with_todays_speakers():
    old = [{"type": "turn", "turn": {"start": 0, "end": 2, "speaker": "les autres", "text": "Bonjour."}}, {"type": "meeting"}]
    assert [turn.speaker for turn in process.source_turns(old)] == ["spk-2"]


def test_live_the_playhead_is_now(tmp_path):
    run = run_with(tmp_path)
    run.clock = lambda: 42.5
    assert run.snapshot()["info"]["position"] == 42.5


def test_an_event_cannot_have_its_type_replaced(tmp_path):
    with pytest.raises(ValueError):
        log.EventLog(tmp_path / "journal.jsonl").append("operation", 0.0, type="chiffre")
