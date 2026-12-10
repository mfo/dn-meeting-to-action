import numpy as np
import soundfile as sf

from meeting_bot import capture


def test_default_output_is_the_device_flagged_by_macos():
    report = {"SPAudioDataType": [{"_items": [
        {"_name": "Casque"},
        {"_name": "Périphérique à sortie multiple", "coreaudio_default_audio_output_device": "spaudio_yes"},
    ]}]}  # fmt: skip
    assert capture.default_output(report) == "Périphérique à sortie multiple"


def test_others_are_silent_only_when_every_closed_segment_is_empty(tmp_path):
    others = tmp_path / "audio" / "others"
    others.mkdir(parents=True)
    silence = np.zeros(16000, dtype="float32")
    for index in range(3):
        sf.write(others / f"{index:05d}.wav", silence, 16000, subtype="PCM_16")
    assert capture.others_are_silent(tmp_path)

    sf.write(others / "00001.wav", silence + 0.1, 16000, subtype="PCM_16")
    assert not capture.others_are_silent(tmp_path)
