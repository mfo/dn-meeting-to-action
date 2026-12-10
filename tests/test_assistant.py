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
