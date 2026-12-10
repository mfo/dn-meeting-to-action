import json

import pytest

from meeting_bot.assistant import events, journal, settings
from meeting_bot.assistant.run import Run

SETTING = settings.load("base")


def turn(start, speaker, text):
    return events.Turn(start, start + 2, speaker, text)


class Model:
    """A scripted model: answers each chunk from the words it contains."""

    def __init__(self):
        self.calls = 0

    def __call__(self, model, think, system, user, schema):
        self.calls += 1
        chunk = user.split("## Nouveau morceau")[1]
        entries = []
        if "redirection" in chunk:
            entries.append({"type": "ticket", "texte": "Ne plus suivre les redirections vers une IP.", "tour": 1, "confiance": 0.9, "securite": True})
        if "jeudi" in chunk:
            entries.append({"type": "decision", "texte": "La mise en production est jeudi.", "tour": 2, "confiance": 0.9, "securite": False})
        if "peut-être" in chunk:
            entries.append({"type": "action", "texte": "Peut-être revoir le cache.", "tour": 1, "confiance": 0.3, "securite": False})
        return json.dumps({"entrees": entries, "resume": f"résumé {self.calls}"})


def chunk(*turns, through):
    return {"turns": [vars(t) for t in turns], "through": through}


FIRST = chunk(turn(0, "moi", "Il faut bloquer la redirection vers une IP."), turn(3, "les autres", "On met en production jeudi."), through=2)
SECOND = chunk(turn(6, "moi", "On pourrait peut-être revoir le cache."), turn(9, "les autres", "Oui, production jeudi donc."), through=4)


def test_entries_are_kept_once_and_tied_to_their_turn(tmp_path):
    run = Run(tmp_path, SETTING, chat=Model())
    run.feed(FIRST)
    run.feed(SECOND)  # repeats the decision and adds a low-confidence action

    entries = run.snapshot()["entries"]
    assert [(e["entry"]["type"], e["status"]) for e in entries] == [("ticket", "en_attente"), ("decision", "en_attente")]
    assert entries[0]["entry"]["passage"].startswith("Il faut bloquer") and entries[0]["entry"]["security"]
    assert entries[1]["entry"]["speaker"] == "les autres"
    assert run.turns_done == 4


def test_a_replay_from_the_journal_is_identical_and_asks_the_model_nothing(tmp_path):
    first = Run(tmp_path / "a", SETTING, chat=Model())
    first.feed(FIRST), first.feed(SECOND)
    expected = first.snapshot()["entries"]
    first.close()

    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "journal.sqlite").write_bytes((tmp_path / "a" / "journal.sqlite").read_bytes())
    again = Run(tmp_path / "b", SETTING, strict=True)  # strict: no model behind it
    again.feed(FIRST), again.feed(SECOND)
    assert again.snapshot()["entries"] == expected

    unseen = chunk(turn(20, "moi", "Tout autre chose."), through=5)
    with pytest.raises(journal.Missing):
        again.feed(unseen)


def test_an_interrupted_run_resumes_without_duplicates(tmp_path):
    model = Model()
    run = Run(tmp_path, SETTING, chat=model)
    run.feed(FIRST)
    run.resume("e1", {"action": "ecarter"})
    run.close()

    resumed = Run(tmp_path, SETTING, chat=model)
    assert resumed.turns_done == 2
    resumed.feed(SECOND)
    entries = resumed.snapshot()["entries"]
    assert [e["entry"]["id"] for e in entries] == ["e1", "e2"]
    assert entries[0]["status"] == "ecartee"  # a decision taken before the stop is still there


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


def test_tracing_is_off():
    import langsmith.utils

    assert not langsmith.utils.tracing_is_enabled()


# --- the entry graph: what an entry may trigger is set by the path it took


def entry_run(tmp_path, effects, private=False, published=None):
    def draft(entry, text, instruction, previous):
        return f"# {text}\n\nBrouillon. {instruction}".strip()

    def publish(title, body, repo):
        published.append((title, repo))
        return f"https://example.test/{repo}/issues/1"

    run = Run(tmp_path, SETTING, effects=effects, chat=Model(), draft=draft, publish=publish, is_private=lambda repo: private)
    run.feed(FIRST)  # e1 is a security ticket, e2 a decision
    return run


def test_a_discarded_entry_goes_nowhere(tmp_path):
    run = entry_run(tmp_path, effects=True, published=[])
    assert run.resume("e1", {"action": "ecarter"})["status"] == "ecartee"
    with pytest.raises(ValueError):
        run.resume("e1", {"action": "preparer"})


def test_a_decision_cannot_become_an_issue(tmp_path):
    run = entry_run(tmp_path, effects=True, published=[])
    validated = run.resume("e2", {"action": "valider", "text": "La mise en production est jeudi 12."})
    assert (validated["status"], validated["text"], validated["waiting"]) == ("validee", "La mise en production est jeudi 12.", None)


def test_nothing_is_published_before_a_draft_exists(tmp_path):
    published = []
    run = entry_run(tmp_path, effects=True, private=True, published=published)
    run.resume("e1", {"action": "valider"})
    run.resume("e1", {"action": "creer", "repo": "equipe/prive"})
    assert published == [] and run.entry("e1")["waiting"] == "demande"


def test_draft_revise_edit_then_publish(tmp_path):
    published = []
    run = entry_run(tmp_path, effects=True, private=True, published=published)
    run.resume("e1", {"action": "valider"})
    assert run.resume("e1", {"action": "preparer"})["draft"].startswith("# Ne plus suivre")
    assert "plus court" in run.resume("e1", {"action": "reprendre", "instruction": "plus court"})["draft"]
    run.resume("e1", {"action": "editer", "draft": "# Bloquer les redirections vers une IP\n\nCorps."})
    done = run.resume("e1", {"action": "creer", "repo": "equipe/prive"})
    assert done["status"] == "issue_creee" and done["issue"]["url"].endswith("/issues/1")
    assert published == [("Bloquer les redirections vers une IP", "equipe/prive")]


def test_a_security_subject_never_goes_to_a_public_repository(tmp_path):
    published = []
    run = entry_run(tmp_path, effects=True, private=False, published=published)
    run.resume("e1", {"action": "valider"})
    run.resume("e1", {"action": "preparer"})
    refused = run.resume("e1", {"action": "creer", "repo": "equipe/public"})
    assert "sécurité" in refused["issue"]["refused"] and published == []


def test_a_replay_stops_at_the_draft(tmp_path):
    published = []
    run = entry_run(tmp_path, effects=False, private=True, published=published)
    run.resume("e1", {"action": "valider"})
    run.resume("e1", {"action": "preparer"})
    refused = run.resume("e1", {"action": "creer", "repo": "equipe/prive"})
    assert "Rejeu" in refused["issue"]["refused"] and published == [] and refused["status"] == "brouillon"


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
def dashboard(tmp_path):
    from meeting_bot.assistant.server import Dashboard

    run = entry_run(tmp_path, effects=False, published=[])
    run.heard({"start": 0, "end": 2, "speaker": "moi", "text": "Il faut bloquer la redirection vers une IP."})
    board = Dashboard(run, "Essai", "rejeu", port=0)
    board.start()
    yield board
    board.server.shutdown()


def by_id(dashboard, entry_id):
    return next(e for e in call(dashboard, "/api/state")[1]["entries"] if e["entry"]["id"] == entry_id)


def test_the_page_and_the_state_are_served(dashboard):
    status, page = call(dashboard, "/", token=False)
    assert status == 200 and dashboard.token in page and "https://" not in page.replace("https://example", "")
    status, state = call(dashboard, "/api/state")
    assert status == 200 and state["title"] == "Essai" and len(state["turns"]) == 1
    assert [e["waiting"] for e in state["entries"]] == ["decision", "decision"]
    assert call(dashboard, "/api/state?from=1")[1]["turns"] == []


def test_an_entry_is_validated_corrected_and_discarded(dashboard):
    assert call(dashboard, "/api/entries/e1", {"action": "valider", "text": "Bloquer les redirections vers une IP."})[0] == 200
    assert call(dashboard, "/api/entries/e2", {"action": "ecarter"})[0] == 200
    assert (by_id(dashboard, "e1")["status"], by_id(dashboard, "e1")["text"]) == ("validee", "Bloquer les redirections vers une IP.")
    assert by_id(dashboard, "e2")["status"] == "ecartee"
    assert call(dashboard, "/api/entries/e2", {"action": "valider"})[0] == 409  # a discarded entry stays discarded


def test_a_draft_is_prepared_and_edited_from_the_page(dashboard):
    import time

    call(dashboard, "/api/entries/e1", {"action": "valider"})
    assert call(dashboard, "/api/entries/e1", {"action": "creer", "repo": "a/b"})[0] == 200  # no draft yet: nothing happens
    assert call(dashboard, "/api/entries/e1", {"action": "preparer"})[1] == {"started": True}
    for _ in range(50):
        entry = by_id(dashboard, "e1")
        if entry.get("draft") and not entry["busy"]:  # the drafting thread has handed the entry back
            break
        time.sleep(0.1)
    assert call(dashboard, "/api/entries/e1", {"action": "editer", "draft": "# Titre corrigé"})[0] == 200
    entry = by_id(dashboard, "e1")
    assert entry["draft"] == "# Titre corrigé" and (dashboard.run.drafts_dir / "e1.md").read_text() == "# Titre corrigé"
    assert "Rejeu" in call(dashboard, "/api/entries/e1", {"action": "creer", "repo": "a/b"})[1]["issue"]["refused"]


def test_the_state_reports_what_the_source_says_and_its_own_failures(dashboard):
    dashboard.run.info["audio"] = {"moi": {"db": -32.5, "silent": False}}
    assert call(dashboard, "/api/state")[1]["info"]["audio"]["moi"]["db"] == -32.5
    dashboard.run.info["audio"] = {"moi": object()}  # something json cannot write
    status, body = call(dashboard, "/api/state")
    assert status == 500 and "error" in body


def test_requests_from_elsewhere_are_refused(dashboard):
    assert call(dashboard, "/api/state", token=False)[0] == 403
    assert call(dashboard, "/api/entries/e1", {"action": "valider"}, token=False)[0] == 403
    assert call(dashboard, "/api/state", host="evil.example:80")[0] == 403
    assert by_id(dashboard, "e1")["waiting"] == "decision"


# --- replaying a recorded meeting


def test_a_replay_only_writes_under_replays_and_resumes(tmp_path):
    from meeting_bot.assistant import replay

    transcript = "# Transcript\n\n" + "\n\n".join(
        f"**[00:00:{i:02d}] moi** : {text}"
        for i, text in enumerate(["Il faut bloquer la redirection vers une IP, c'est important."] * 3 + ["On met en production jeudi, tout le monde est d'accord ?"] * 20)
    )
    (tmp_path / "transcript.md").write_text(transcript)
    (tmp_path / "notes.md").write_text("notes")
    model = Model()

    run = replay.replay(tmp_path, SETTING, chat=model)
    report = replay.write_report(tmp_path, SETTING, run).read_text()
    first_calls, entries = model.calls, run.snapshot()["entries"]
    run.close()

    assert sorted(p.name for p in tmp_path.iterdir()) == ["notes.md", "replays", "transcript.md"]
    assert (tmp_path / "transcript.md").read_text() == transcript
    assert "## Sujets de ticket" in report and "Ne plus suivre les redirections" in report
    assert first_calls >= 2 and len(entries) == 2

    again = replay.replay(tmp_path, SETTING, chat=model)  # a finished replay has nothing left to analyse
    assert model.calls == first_calls and again.snapshot()["entries"] == entries


def test_lag_accumulates_when_the_analysis_is_slower_than_the_meeting():
    from meeting_bot.assistant import replay

    steps = [{"last_end": 10, "seconds": 30}, {"last_end": 20, "seconds": 5}, {"last_end": 200, "seconds": 5}]
    assert replay.lags(steps) == [30, 25, 5]
