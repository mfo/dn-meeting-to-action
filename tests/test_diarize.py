from types import SimpleNamespace

import numpy as np

from meeting_bot import config, diarize, transcribe
from meeting_bot.assistant import events, process
from meeting_bot.assistant.run import Run
from meeting_bot.assistant import settings

SECOND = config.SAMPLE_RATE


class Model:
    """A diarisation model whose answers are known: `turns` lists (start, end, speaker) per track, in track time."""

    def __init__(self, turns):
        self.turns, self.fed = turns, 0

    def init_streaming_state(self):
        return SimpleNamespace(at=0.0)

    def generate_stream(self, chunk, state, **options):
        start, end = state.at, state.at + len(chunk) / SECOND
        self.fed += 1
        found = [SimpleNamespace(start=max(a, start), end=min(b, end), speaker=s) for a, b, s in self.turns if a < end and b > start]
        yield SimpleNamespace(segments=found, state=SimpleNamespace(at=end))


def fed(turns, seconds=30, track="sortie"):
    diarizer = diarize.Diarizer(Model(turns), enabled=True)
    for _ in range(0, seconds, 5):
        diarizer.feed(track, np.zeros(5 * SECOND, dtype=np.float32))
    return diarizer


def test_two_voices_on_one_track_get_two_speakers_numbered_as_they_appear():
    diarizer = fed([(0, 6, 1), (7, 12, 0), (13, 20, 1)])
    said = [diarizer.speaker("sortie", a, b) for a, b in ((0.5, 5.5), (7.5, 11), (14, 19))]
    assert [s["id"] for s in said] == ["spk-1", "spk-2", "spk-1"]
    assert all(s["source"] == "diarisation" and s["confidence"] == 1.0 for s in said)


def test_a_voice_that_comes_back_after_a_silence_keeps_its_id_and_tracks_never_share_one():
    diarizer = fed([(0, 4, 0), (25, 29, 0)])
    diarizer.feed("micro", np.zeros(5 * SECOND, dtype=np.float32))
    assert diarizer.speaker("sortie", 1, 3)["id"] == diarizer.speaker("sortie", 26, 28)["id"] == "spk-1"
    assert diarizer.speaker("micro", 1, 3)["id"] == "spk-2"  # the microphone's voice 0 is another person


def test_three_voices_and_an_utterance_nobody_covers():
    diarizer = fed([(0, 3, 0), (3, 6, 1), (6, 9, 2)], seconds=10)
    assert {diarizer.speaker("sortie", a, a + 2)["id"] for a in (0.5, 3.5, 6.5)} == {"spk-1", "spk-2", "spk-3"}
    unsure = diarizer.speaker("sortie", 9.5, 9.9)
    assert (unsure["id"], unsure["source"], unsure["confidence"]) == ("spk-2", "piste", 0.3)  # the track's speaker, doubtful


def test_a_half_covered_utterance_is_unsure():
    diarizer = fed([(0, 2, 0)], seconds=5)
    assert diarizer.speaker("sortie", 0, 4)["confidence"] == 0.5


def test_off_keeps_one_speaker_per_track_and_never_loads_a_model(monkeypatch):
    monkeypatch.setattr(config, "DIARIZATION", "off")
    diarizer = diarize.Diarizer()
    diarizer.feed("sortie", np.zeros(SECOND, dtype=np.float32))
    assert diarizer.model is None and diarizer.speaker("sortie", 0, 1) == {"id": "spk-2", "source": "piste", "confidence": 1.0}


def test_a_diarisation_that_cannot_keep_up_steps_aside_and_says_so(monkeypatch):
    diarizer = fed([(0, 30, 0)], seconds=5)
    clock = iter([0.0, 20.0])
    monkeypatch.setattr(diarize.time, "monotonic", lambda: next(clock))
    diarizer.feed("sortie", np.zeros(5 * SECOND, dtype=np.float32))
    assert "ne suit pas" in diarizer.degraded and diarizer.speaker("sortie", 1, 2)["source"] == "piste"


def test_an_unsure_speaker_never_glues_two_turns():
    merger = events.TurnMerger()
    merger.add(events.Turn(0, 2, "spk-1", "Bonjour.", 1.0))
    assert merger.add(events.Turn(2.5, 4, "spk-1", "Ça va ?", 0.3)) is not None  # a new turn, not « Bonjour. Ça va ? »
    sure = events.TurnMerger()
    sure.add(events.Turn(0, 2, "spk-1", "Bonjour.", 1.0))
    assert sure.add(events.Turn(2.5, 4, "spk-1", "Ça va ?", 0.9)) is None


def test_the_log_keeps_an_id_and_a_confidence_never_a_voice(tmp_path):
    run = Run(tmp_path, settings.load("base"))
    pipeline = process.Pipeline(run, lambda chunk: None, lambda *order: None)
    voice = {"id": "spk-3", "source": "diarisation", "confidence": 0.82}
    pipeline.utterance(transcribe.Line(0, 2, "sortie", "Bonjour à tous.", voice, 12.5))
    pipeline.finish()

    said = run.log.of("utterance")[0]
    assert set(said) == {"v", "n", "type", "at", "pos", "start", "end", "track", "speaker", "text", "diarization_ms"}
    assert said["speaker"] == voice and said["diarization_ms"] == 12.5
    assert all(not isinstance(value, list) for event in run.log.events for value in event.values())  # no vector anywhere
    assert run.turn_list[0]["speaker"] == "spk-3" and run.turn_list[0]["confidence"] == 0.82
