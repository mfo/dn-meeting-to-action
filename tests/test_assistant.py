import json

import pytest

from meeting_bot.assistant import events, graphs, journal, settings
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
        if "commande" in answer:
            return json.dumps(answer)
        return json.dumps({"sujet": {"change": answer.get("change", False), "titre": answer.get("title", "Export PDF")},
                           "operations": answer.get("ops", []), "resume": f"résumé {self.calls}"})  # fmt: skip


FIRST = chunk(
    turn(0, "les autres", "Bonjour. L'export est trop lent. Il faut passer en asynchrone."),
    turn(5, "moi", "Est-ce qu'on prévient par courriel ?"),
    through=2,
)
SECOND = chunk(turn(10, "les autres", "Avec un écran d'attente. Et oui, on prévient par courriel."), through=3)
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
    assert entry["passages"] == [{"at": 0, "speaker": "les autres", "text": "Il faut passer en asynchrone.", "found": True}]
    assert run.content("e2")["passages"][0]["speaker"] == "moi"
    assert run.snapshot()["chapters"] == [{"id": "c1", "title": "Export PDF", "start": 0, "end": None}]
    assert [e["status"] for e in run.snapshot()["entries"]] == ["en_attente", "en_attente"]


def test_a_quote_the_model_made_up_is_marked_not_found(tmp_path):
    run = run_with(tmp_path, {"ops": [op("creer", "Refondre le tunnel de paiement.", quote="Il faut refondre le tunnel de paiement.")]})
    run.feed(FIRST)
    assert run.content("e1")["passages"][0]["found"] is False


def test_an_entry_is_refined_and_keeps_its_versions(tmp_path):
    refine = op("preciser", "Passer l'export en asynchrone, avec un écran d'attente.", id="e1", quote="Avec un écran d'attente.", why="ajout de l'écran d'attente")
    reword = op("preciser", "Passer l'export en asynchrone avec un écran d'attente", id="e1", quote="Avec un écran d'attente.")
    run = run_with(tmp_path, CREATE, {"ops": [refine]}, {"ops": [reword]})
    run.feed(FIRST), run.feed(SECOND), run.feed(chunk(turn(20, "moi", "Avec un écran d'attente."), through=4))

    entry = run.content("e1")
    assert entry["text"] == "Passer l'export en asynchrone, avec un écran d'attente."
    assert entry["changed"] == "ajout de l'écran d'attente"
    assert [v["text"] for v in entry["versions"]] == ["Passer l'export en asynchrone.", entry["text"]]  # the rewording added none
    assert [p["text"] for p in entry["passages"]] == ["Il faut passer en asynchrone.", "Avec un écran d'attente."]


def test_once_a_person_took_an_entry_the_model_only_suggests(tmp_path):
    refine = op("preciser", "Passer l'export en asynchrone, avec un écran d'attente.", id="e1", quote="Avec un écran d'attente.")
    other = op("preciser", "Passer l'export en asynchrone et prévenir par courriel à la fin.", id="e1", quote="Avec un écran d'attente.")
    run = run_with(tmp_path, CREATE, {"ops": [refine, op("retirer", id="e1")]}, {"ops": [other]})
    run.feed(FIRST)
    run.resume("e1", {"action": "valider", "text": "Rendre l'export asynchrone."})
    run.feed(SECOND)

    entry = run.content("e1")
    assert (entry["text"], entry["state"], entry["frozen"]) == ("Rendre l'export asynchrone.", "ouverte", True)
    assert entry["proposal"]["text"].endswith("écran d'attente.")
    assert entry["versions"][-1]["by"] == "moi"

    run.edit("proposition", "e1", accept=True)
    assert run.content("e1")["text"].endswith("écran d'attente.") and "proposal" not in run.content("e1")
    run.feed(chunk(turn(20, "moi", "Avec un écran d'attente."), through=4))
    assert "courriel" in run.content("e1")["proposal"]["text"]
    run.edit("proposition", "e1", accept=False)
    assert "proposal" not in run.content("e1") and run.content("e1")["text"].endswith("écran d'attente.")


def test_a_question_is_closed_by_its_answer_even_chapters_later(tmp_path):
    later = chunk(turn(400, "les autres", "Autre sujet, la recette. Et oui, on prévient par courriel."), through=3)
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
    run.feed(chunk(turn(300, "moi", "Passons à la recette."), through=4))
    assert [(c["title"], c["start"], c["end"]) for c in run.snapshot()["chapters"]] == [("Export PDF", 0, 300), ("Recette", 300, None)]


def test_chapters_are_renamed_cut_and_merged_by_hand(tmp_path):
    run = run_with(tmp_path, CREATE)
    run.feed(FIRST)
    run.edit("renommer_chapitre", chapter="c1", title="Export des dossiers")
    run.edit("couper_chapitre", at=4, title="Notification")
    assert [(c["id"], c["title"]) for c in run.snapshot()["chapters"]] == [("c1", "Export des dossiers"), ("c2", "Notification")]
    assert [e["entry"]["chapter"] for e in run.snapshot()["entries"]] == ["c1", "c2"]
    run.edit("fusionner_chapitre", chapter="c2")
    assert [e["entry"]["chapter"] for e in run.snapshot()["entries"]] == ["c1", "c1"]
    assert run.snapshot()["chapters"][0]["end"] is None


# --- replay, journal, resume


def test_a_replay_from_the_journal_is_identical_and_asks_the_model_nothing(tmp_path):
    first = run_with(tmp_path / "a", CREATE)
    first.feed(FIRST), first.feed(SECOND)
    expected = first.snapshot()["entries"]
    first.close()

    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "journal.sqlite").write_bytes((tmp_path / "a" / "journal.sqlite").read_bytes())
    again = Run(tmp_path / "b", SETTING, strict=True)  # strict: no model behind it
    again.feed(FIRST), again.feed(SECOND)
    assert again.snapshot()["entries"] == expected
    with pytest.raises(journal.Missing):
        again.feed(chunk(turn(20, "moi", "Tout autre chose."), through=4))


def test_an_interrupted_run_resumes_without_duplicates(tmp_path):
    model = Model(CREATE)
    run = Run(tmp_path, SETTING, chat=model)
    run.feed(FIRST)
    run.resume("e2", {"action": "ecarter"})
    run.close()

    resumed = Run(tmp_path, SETTING, chat=model)
    assert resumed.turns_done == 2
    resumed.feed(SECOND)
    assert [(e["entry"]["id"], e["status"]) for e in resumed.snapshot()["entries"]] == [("e1", "en_attente"), ("e2", "ecartee")]


def test_a_replay_only_writes_under_replays_and_resumes(tmp_path):
    from meeting_bot.assistant import replay

    lines = ["Il faut passer en asynchrone, c'est important pour tout le monde."] * 3 + ["On met en production jeudi, tout le monde est d'accord ?"] * 20
    transcript = "# Transcript\n\n" + "\n\n".join(f"**[00:00:{i:02d}] moi** : {text}" for i, text in enumerate(lines))
    (tmp_path / "transcript.md").write_text(transcript)
    (tmp_path / "notes.md").write_text("notes")
    model = Model({"ops": [op("creer", "Passer l'export en asynchrone.", quote="Il faut passer en asynchrone")]})

    run = replay.replay(tmp_path, SETTING, chat=model)
    report = replay.write_report(tmp_path, SETTING, run).read_text()
    first_calls, entries = model.calls, run.snapshot()["entries"]
    run.close()

    assert sorted(p.name for p in tmp_path.iterdir()) == ["notes.md", "replays", "transcript.md"]
    assert (tmp_path / "transcript.md").read_text() == transcript
    assert "Passer l'export en asynchrone." in report and "1 sur 1" in report
    assert first_calls >= 2 and len(entries) == 1

    again = replay.replay(tmp_path, SETTING, chat=model)  # a finished replay has nothing left to analyse
    assert model.calls == first_calls and again.snapshot()["entries"] == entries


def test_lag_accumulates_when_the_analysis_is_slower_than_the_meeting():
    from meeting_bot.assistant import replay

    steps = [{"last_end": 10, "seconds": 30}, {"last_end": 20, "seconds": 5}, {"last_end": 200, "seconds": 5}]
    assert replay.lags(steps) == [30, 25, 5]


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


def test_a_discarded_entry_goes_nowhere(tmp_path):
    run, _ = entry_run(tmp_path)
    assert run.resume("e1", {"action": "ecarter"})["status"] == "ecartee"
    with pytest.raises(ValueError):
        run.resume("e1", {"action": "preparer"})


def test_a_decision_cannot_become_an_issue(tmp_path):
    run, _ = entry_run(tmp_path)
    validated = run.resume("e2", {"action": "valider"})
    assert (validated["status"], validated["waiting"]) == ("validee", None)


def test_what_is_published_is_the_text_on_screen(tmp_path):
    run, world = entry_run(tmp_path)
    run.resume("e1", {"action": "valider"})
    assert run.resume("e1", {"action": "creer", "repo": "equipe/prive"})["waiting"] == "demande"  # no draft yet
    run.resume("e1", {"action": "preparer"})
    done = run.resume("e1", {"action": "creer", "repo": "equipe/prive", "draft": "# Titre retouché\n\nSans la phrase retirée."})
    assert done["status"] == "issue_creee" and done["issue"]["url"].endswith("/issues/1")
    assert world.published == [("Titre retouché", "# Titre retouché\n\nSans la phrase retirée.", "equipe/prive")]


def test_a_failure_of_pi_leaves_the_entry_ready_for_another_try(tmp_path):
    run, world = entry_run(tmp_path)
    run.resume("e1", {"action": "valider"})
    world.fail_draft = "pi n'a écrit aucun brouillon"
    failed = run.resume("e1", {"action": "preparer"})
    assert (failed["status"], failed["waiting"]) == ("validee", "demande") and "échoué" in failed["error"]
    world.fail_draft = None
    again = run.resume("e1", {"action": "preparer"})
    assert again["status"] == "brouillon" and again["error"] == ""


def test_a_failure_of_gh_leaves_the_draft_editable(tmp_path):
    run, world = entry_run(tmp_path)
    run.resume("e1", {"action": "valider"}), run.resume("e1", {"action": "preparer"})
    world.fail_publish = RuntimeError("HTTP 403")
    failed = run.resume("e1", {"action": "creer", "repo": "equipe/prive"})
    assert failed["waiting"] == "demande" and "HTTP 403" in failed["issue"]["refused"]
    assert run.resume("e1", {"action": "editer", "draft": "# Corrigé"})["draft"] == "# Corrigé"
    world.fail_publish = None
    assert run.resume("e1", {"action": "creer", "repo": "equipe/prive"})["status"] == "issue_creee"


def test_after_a_timeout_nothing_is_created_again_without_a_forced_retry(tmp_path):
    run, world = entry_run(tmp_path)
    run.resume("e1", {"action": "valider"}), run.resume("e1", {"action": "preparer"})
    world.fail_publish = graphs.Uncertain("GitHub n'a pas répondu à temps.")
    assert "Vérifie" in run.resume("e1", {"action": "creer", "repo": "equipe/prive"})["issue"]["uncertain"]
    world.fail_publish = None
    assert run.resume("e1", {"action": "creer", "repo": "equipe/prive"})["status"] == "brouillon" and world.published == []
    assert run.resume("e1", {"action": "creer", "repo": "equipe/prive", "force": True})["status"] == "issue_creee"


def test_a_security_subject_never_goes_to_a_public_repository(tmp_path):
    run, world = entry_run(tmp_path)  # the model did not flag it
    world.private = False
    run.resume("e1", {"action": "valider", "security": True})  # the reader did
    run.resume("e1", {"action": "preparer"})
    refused = run.resume("e1", {"action": "creer", "repo": "equipe/public"})
    assert "sécurité" in refused["issue"]["refused"] and world.published == []
    run.edit("securite", "e1", value=False)
    assert run.resume("e1", {"action": "creer", "repo": "equipe/public"})["status"] == "issue_creee"


def test_a_replay_stops_at_the_draft(tmp_path):
    run, world = entry_run(tmp_path, effects=False)
    run.resume("e1", {"action": "valider"}), run.resume("e1", {"action": "preparer"})
    refused = run.resume("e1", {"action": "creer", "repo": "equipe/prive"})
    assert "Rejeu" in refused["issue"]["refused"] and world.published == [] and refused["status"] == "brouillon"


# --- enriching by hand


def heard(run, *turns):
    for t in turns:
        run.heard(vars(t))


def test_the_transcript_and_an_entry_are_enriched_by_hand(tmp_path):
    run = run_with(tmp_path, CREATE, clipboard=lambda: "https://example.test/doc", capture=lambda entry_id: f"{entry_id}-120000.png")
    heard(run, turn(0, "les autres", "Il faut passer en asynchrone."), turn(5, "moi", "Avec un écran d'attente."))
    run.feed(FIRST)

    assert run.edit("corriger_tour", index=1, text="Avec un écran d'attente clair.")["before"] == "Avec un écran d'attente."
    assert run.turns()[1]["text"] == "Avec un écran d'attente clair." and run.turns()[1]["edited"]
    run.edit("rattacher", "e1", index=1)
    assert [p["text"] for p in run.content("e1")["passages"]] == ["Il faut passer en asynchrone.", "Avec un écran d'attente clair."]
    run.edit("detacher", "e1", passage=0)
    assert len(run.content("e1")["passages"]) == 1
    run.edit("note", "e1", value="Voir avec le support."), run.edit("lien", "e1"), run.edit("capture", "e1")
    assert run.content("e1")["attachments"] == [
        {"kind": "note", "value": "Voir avec le support."},
        {"kind": "lien", "value": "https://example.test/doc"},
        {"kind": "capture", "value": "e1-120000.png"},
    ]


# --- spoken orders


def test_only_the_user_can_give_an_order_and_the_wake_word_may_be_misheard():
    assert events.spoken_order(turn(0, "moi", "Donc voilà. OK greffier, valide le ticket 1."), "OK greffier") == "valide le ticket 1"
    assert events.spoken_order(turn(0, "moi", "Okay greffié complète la une"), "OK greffier") == "complète la une"
    assert events.spoken_order(turn(0, "les autres", "OK greffier, valide le ticket 1."), "OK greffier") is None
    assert events.spoken_order(turn(0, "moi", "Le greffier du tribunal est OK."), "OK greffier") is None
    assert events.spoken_order(turn(0, "moi", "OK greffier."), "OK greffier") is None
    assert events.spoken_order(turn(0, "moi", "Et greffier, complète l'entrée 2."), "OK greffier") == "complète l'entrée 2."[:-1]
    assert events.spoken_order(turn(0, "moi", "On a vu le greffier hier."), "OK greffier") is None
    assert events.spoken_order(turn(0, "moi", "Je préfère qu'on le traite à part."), "OK greffier") is None
    assert events.spoken_order(turn(0, "moi", "Et pendant que j'y pense, ok, greffié, valide l'entrée 1."), "OK greffier") == "valide l'entrée 1"


def test_a_spoken_order_does_what_a_click_would(tmp_path):
    run = run_with(tmp_path, CREATE, {"commande": "valider", "entree": "1", "texte": ""},
                   {"commande": "completer", "entree": "1", "texte": "à livrer avant la recette"},
                   {"commande": "nouveau_sujet", "entree": "", "texte": "Recette"},
                   {"commande": "inconnue", "entree": "", "texte": ""})  # fmt: skip
    heard(run, turn(0, "les autres", "Il faut passer en asynchrone."), turn(30, "moi", "Avec un écran d'attente."))
    run.feed(FIRST)

    assert run.command("valide le ticket 1", at=20)["done"] == "Entrée 1 validée."
    assert run.entry("e1")["status"] == "validee" and run.content("e1")["frozen"]
    assert run.command("complète la une, à livrer avant la recette", at=40)["done"] == "Entrée 1 complétée avec 2 phrases."
    assert run.content("e1")["attachments"] == [{"kind": "note", "value": "à livrer avant la recette"}]
    assert len(run.content("e1")["passages"]) == 3
    run.command("nouveau sujet, la recette", at=60)
    assert [c["title"] for c in run.snapshot()["chapters"]] == ["Export PDF", "Recette"]
    assert "non compris" in run.command("fais-moi un café", at=70)["done"]
    assert run.turns_done == 2  # an order is not meeting content: the chunk counter did not move


# --- turns and chunks


def test_chunker_closes_on_turn_count_and_counts_source_turns():
    chunker = events.Chunker(SETTING)
    closed = [c for i in range(SETTING.chunk_turns + 1) for c in chunker.add(turn(i, "moi", "Une phrase assez longue pour compter."))]
    assert len(closed) == 1 and closed[0]["through"] == SETTING.chunk_turns
    assert chunker.flush()["through"] == SETTING.chunk_turns + 1


def test_a_monologue_is_cut_at_sentence_ends():
    long = events.Turn(0, 100, "les autres", "Une phrase assez longue pour compter. " * 200)
    parts = events.split_long(long, SETTING.chunk_chars)
    assert len(parts) > 1 and all(len(p.text) <= SETTING.chunk_chars for p in parts)
    assert parts[0].start == 0 and parts[-1].end == pytest.approx(100)


def test_live_utterances_are_merged_into_the_turns_a_replay_reads():
    merger = events.TurnMerger()
    said = [events.Turn(0, 1, "moi", "Bonjour."), events.Turn(1.5, 3, "moi", "On commence."), events.Turn(3.2, 4, "les autres", "Oui."), events.Turn(9, 10, "les autres", "Alors.")]
    closed = [t for t in map(merger.add, said) if t] + [merger.flush()]
    assert [(t.speaker, t.text) for t in closed] == [("moi", "Bonjour. On commence."), ("les autres", "Oui."), ("les autres", "Alors.")]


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

    run = Run(tmp_path, SETTING, chat=Model(), lookup=actions.lookup)
    run.feed(chunk(turn(0, "moi", "La PR 14762 est prête, et le secret du client c'est tartempion."), through=1))
    run.feed(chunk(turn(5, "les autres", "Oui la PR 14762, et l'issue 99999 aussi."), through=2))

    references = run.snapshot()["references"]
    assert [(r["number"], r["state"]) for r in references] == [(14762, "closed")]
    assert references[0]["said"] == "La PR 14762, « Add indexes », est fermée."
    sent = fake_gh.read_text()
    assert sent.count("issues/14762") == 1 and "tartempion" not in sent


def test_gh_actions(fake_gh):
    from meeting_bot.assistant import actions

    assert actions.is_private("equipe/depot") is False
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
    heard(run, turn(0, "les autres", "Il faut passer en asynchrone."), turn(5, "moi", "Avec un écran d'attente, Rafael."))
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
    assert status == 200 and dashboard.token in page and "https://" not in page
    status, state = call(dashboard, "/api/state")
    assert status == 200 and state["title"] == "Essai" and len(state["turns"]) == 2 and state["chapters"][0]["title"] == "Export PDF"
    assert [e["waiting"] for e in state["entries"]] == ["decision", "decision"]
    assert call(dashboard, "/api/state?from=2")[1]["turns"] == []


def test_an_entry_is_validated_corrected_and_discarded(dashboard):
    assert call(dashboard, "/api/entries/e1", {"action": "valider", "text": "Rendre l'export asynchrone.", "security": True})[0] == 200
    assert call(dashboard, "/api/entries/e2", {"action": "ecarter"})[0] == 200
    entry = by_id(dashboard, "e1")
    assert (entry["status"], entry["entry"]["text"], entry["entry"]["security"], entry["entry"]["frozen"]) == ("validee", "Rendre l'export asynchrone.", True, True)
    assert by_id(dashboard, "e2")["status"] == "ecartee"
    assert call(dashboard, "/api/entries/e2", {"action": "valider"})[0] == 409  # a discarded entry stays discarded


def test_a_draft_is_prepared_and_a_failure_of_pi_shows_on_the_card(dashboard):
    call(dashboard, "/api/entries/e1", {"action": "valider"})
    dashboard.world.fail_draft = "pi n'a écrit aucun brouillon"
    assert call(dashboard, "/api/entries/e1", {"action": "preparer"})[1] == {"started": True}
    failed = wait_for(dashboard, "e1", lambda e: e.get("error") and not e["busy"])
    assert failed["waiting"] == "demande" and "échoué" in failed["error"]
    dashboard.world.fail_draft = None
    call(dashboard, "/api/entries/e1", {"action": "preparer"})
    drafted = wait_for(dashboard, "e1", lambda e: e.get("draft") and not e["busy"])
    assert not drafted["error"]
    assert call(dashboard, "/api/entries/e1", {"action": "editer", "draft": "# Titre corrigé"})[0] == 200
    assert (dashboard.run.drafts_dir / "e1.md").read_text() == "# Titre corrigé"
    assert "Rejeu" in call(dashboard, "/api/entries/e1", {"action": "creer", "repo": "a/b", "draft": "# Autre"})[1]["issue"]["refused"]


def test_hand_edits_go_through_the_page(dashboard):
    status, result = call(dashboard, "/api/edit", {"kind": "corriger_tour", "index": 1, "text": "Avec un écran d'attente, GraphQL."})
    assert status == 200 and result["suggestion"] == "- GraphQL — « Rafael »"
    assert call(dashboard, "/api/glossary", {"line": result["suggestion"]})[0] == 200
    from meeting_bot import config

    assert config.GLOSSARY.read_text() == "- GraphQL — « Rafael »\n"
    assert call(dashboard, "/api/edit", {"kind": "rattacher", "entry": "e1", "index": 1})[0] == 200
    assert call(dashboard, "/api/edit", {"kind": "note", "entry": "e1", "value": "À voir avec le support."})[0] == 200
    assert call(dashboard, "/api/edit", {"kind": "renommer_chapitre", "chapter": "c1", "title": "Export"})[0] == 200
    state = call(dashboard, "/api/state")[1]
    assert state["chapters"][0]["title"] == "Export" and len(by_id(dashboard, "e1")["entry"]["passages"]) == 2
    assert call(dashboard, "/api/edit", {"kind": "rattacher", "entry": "e9", "index": 1})[0] == 409
    assert call(dashboard, "/api/replay", {"speed": 60, "paused": True})[0] == 200
    assert call(dashboard, "/api/state")[1]["info"] == {"speed": 60, "paused": True}


def test_the_state_reports_errors_and_its_own_failures(dashboard):
    dashboard.run.info["error"] = "L'analyse a échoué : connexion refusée"
    assert "refusée" in call(dashboard, "/api/state")[1]["info"]["error"]
    dashboard.run.info["audio"] = {"moi": object()}  # something json cannot write
    status, body = call(dashboard, "/api/state")
    assert status == 500 and "error" in body


def test_requests_from_elsewhere_are_refused(dashboard):
    assert call(dashboard, "/api/state", token=False)[0] == 403
    assert call(dashboard, "/api/entries/e1", {"action": "valider"}, token=False)[0] == 403
    assert call(dashboard, "/api/state", host="evil.example:80")[0] == 403
    assert by_id(dashboard, "e1")["waiting"] == "decision"


def test_the_analysis_is_only_said_up_to_date_when_nothing_waits(dashboard):
    import time

    assert call(dashboard, "/api/state")[1]["behind"] == 0
    dashboard.run.info["working_since"] = time.time() - 120
    assert call(dashboard, "/api/state")[1]["behind"] >= 120


# --- one feed for live and replay


def test_an_order_is_run_after_what_was_said_before_it_and_is_not_meeting_content(tmp_path):
    from meeting_bot.assistant.replay import Feeder

    run = run_with(tmp_path, CREATE, {"commande": "valider", "entree": "1", "texte": ""})
    seen = []
    feeder = Feeder(run, lambda c: (seen.append("morceau"), run.feed(c)), lambda order, at: (seen.append(order), run.command(order, at)))
    for said in (turn(0, "les autres", "Il faut passer en asynchrone, c'est urgent."), turn(5, "moi", "OK ordinateur, valide le ticket 1."), turn(9, "moi", "Passons à la suite de la réunion.")):
        feeder.turn(said)
    feeder.flush()

    assert seen == ["morceau", "valide le ticket 1", "morceau"]
    assert run.entry("e1")["status"] == "validee"
    assert len(run.turns()) == 3 and run.turns_done == 3
