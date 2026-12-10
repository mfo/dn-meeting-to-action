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
