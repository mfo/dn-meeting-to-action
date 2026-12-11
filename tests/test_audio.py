import numpy as np
import pytest

from meeting_bot import audio

RATE = 16000


def tone(seconds, level_db=-20.0):
    t = np.arange(int(seconds * RATE)) / RATE
    return (10 ** (level_db / 20) * np.sqrt(2) * np.sin(2 * np.pi * 220 * t)).astype("float32")


def silence(seconds):
    return np.zeros(int(seconds * RATE), dtype="float32")


def room_tone(seconds, level_db=-55.0):
    rng = np.random.default_rng(0)
    return (10 ** (level_db / 20) * rng.standard_normal(int(seconds * RATE))).astype("float32")


def test_digital_silence_has_no_utterance():
    assert audio.utterances(silence(10)) == []


def test_two_utterances_separated_by_a_pause():
    spans = audio.utterances(np.concatenate([silence(1), tone(2), silence(1.5), tone(3), silence(1)]))

    assert len(spans) == 2
    assert spans[0] == pytest.approx((0.85, 3.15), abs=0.1)
    assert spans[1] == pytest.approx((4.35, 7.65), abs=0.1)


def test_a_short_pause_does_not_split_an_utterance():
    spans = audio.utterances(np.concatenate([silence(1), tone(2), silence(0.3), tone(2), silence(1)]))

    assert len(spans) == 1


def test_room_tone_of_a_live_microphone_counts_as_silence():
    track = np.concatenate([room_tone(5), tone(2) + room_tone(2), room_tone(5)])

    spans = audio.utterances(track)

    assert len(spans) == 1
    assert spans[0][0] == pytest.approx(5, abs=0.3)
    assert spans[0][1] == pytest.approx(7, abs=0.3)


def test_a_click_is_not_an_utterance():
    assert audio.utterances(np.concatenate([silence(2), tone(0.1), silence(2)])) == []


def test_a_long_monologue_is_cut_under_the_model_window():
    spans = audio.utterances(np.concatenate([silence(1), tone(70), silence(1)]))

    assert len(spans) >= 3
    assert all(end - start <= audio.MAX_UTTERANCE_SECONDS + 0.1 for start, end in spans)
    assert all(previous[1] == pytest.approx(following[0]) for previous, following in zip(spans, spans[1:]))


def test_a_track_that_received_nothing_is_reported():
    import numpy as np

    from meeting_bot import audio

    rate = 16000
    noise = (0.01 * np.random.default_rng(0).standard_normal(rate * 120)).astype("float32")
    nothing = np.zeros(rate * 120, dtype="float32")
    assert audio.coverage_warning(noise, "moi") is None
    assert "est vide" in audio.coverage_warning(nothing, "les autres")
    assert "2 premières minutes" in audio.coverage_warning(np.concatenate((nothing, noise)), "les autres")
    assert "40 %" in audio.coverage_warning(np.concatenate((noise[: rate * 30], nothing[: rate * 60], noise[: rate * 60])), "les autres")


def test_compressing_keeps_every_sample_and_every_segment(tmp_path):
    import numpy as np
    import soundfile as sf

    from meeting_bot import audio

    samples = (0.2 * np.random.default_rng(1).standard_normal(16000 * 5)).astype("float32")
    for index in range(3):
        sf.write(tmp_path / f"{index:05d}.wav", samples, 16000, subtype="PCM_16")
    before = audio.load_track(tmp_path)

    audio.compress(tmp_path)

    assert [path.name for path in audio.segments(tmp_path)] == ["00000.flac", "00001.flac", "00002.flac"]
    assert np.array_equal(audio.load_track(tmp_path), before)  # lossless: a later transcription hears the same sound
    assert sum(path.stat().st_size for path in tmp_path.iterdir()) < 3 * 16000 * 5 * 2
