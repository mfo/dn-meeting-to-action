from datetime import datetime

from meeting_bot.transcribe import Line, merge, render, timestamp


def test_merge_interleaves_the_two_tracks_by_start_time():
    lines = [Line(0, 4, "moi", "Bonjour."), Line(10, 12, "moi", "D'accord."), Line(5, 9, "les autres", "Salut.")]

    assert [(turn.speaker, turn.text) for turn in merge(lines)] == [
        ("moi", "Bonjour."),
        ("les autres", "Salut."),
        ("moi", "D'accord."),
    ]


def test_merge_joins_consecutive_utterances_of_one_speaker():
    turns = merge([Line(0, 4, "moi", "Bonjour."), Line(5, 8, "moi", "On commence.")])

    assert [(turn.start, turn.end, turn.text) for turn in turns] == [(0, 8, "Bonjour. On commence.")]


def test_merge_keeps_a_new_turn_after_a_long_silence():
    assert len(merge([Line(0, 4, "moi", "Bonjour."), Line(30, 34, "moi", "Vous m'entendez ?")])) == 2


def test_timestamp_counts_from_the_start_of_the_meeting():
    assert timestamp(3725.9) == "01:02:05"


def test_render_writes_one_paragraph_per_turn():
    transcript = render([Line(65, 70, "les autres", "Salut.")], "Point hebdo", datetime(2026, 12, 10, 9, 30))

    assert "# Transcript — Point hebdo" in transcript
    assert "**[00:01:05] Locuteur 2** : Salut." in transcript


def test_a_speaker_who_never_pauses_still_gets_several_turns():
    lines = [Line(i * 10, i * 10 + 9.5, "les autres", f"Phrase {i}.") for i in range(12)]

    turns = merge(lines)

    assert len(turns) == 3 and all(turn.end - turn.start <= 40 for turn in turns)
    assert [turn.start for turn in turns] == [0, 40, 80]
