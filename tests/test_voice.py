import numpy as np

from meeting_bot.transcribe import Voice

RATE = 16000


def noise(seconds, amplitude):
    return (amplitude * np.random.default_rng(0).standard_normal(int(seconds * RATE))).astype("float32")


def test_a_short_faint_filler_is_invented():
    voice = Voice()
    voice.hear(noise(3, 0.1))
    assert voice.invented(noise(0.5, 0.01), "Merci.")


def test_real_speech_is_kept():
    voice = Voice()
    voice.hear(noise(3, 0.1))
    assert not voice.invented(noise(0.5, 0.08), "Merci.")  # as loud as the rest
    assert not voice.invented(noise(0.5, 0.01), "Le PDF ?")  # not a filler
    assert not voice.invented(noise(2, 0.01), "Voilà.")  # too long for a breath
    assert not Voice().invented(noise(0.5, 0.01), "Merci.")  # no speech level known yet
