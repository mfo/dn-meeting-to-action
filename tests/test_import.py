import json
import subprocess

import soundfile as sf

from meeting_bot import capture


def test_an_audio_file_becomes_a_meeting_folder(tmp_path, monkeypatch):
    monkeypatch.setattr("meeting_bot.config.HOME", tmp_path / "meetings")
    source = tmp_path / "talk.wav"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-t", "12", "-i", "sine=frequency=220", str(source)], check=True)

    meeting_dir = capture.import_audio(source, "Entraînement", language="en")

    others = sorted((meeting_dir / "audio" / "others").glob("*.wav"))
    mine = sorted((meeting_dir / "audio" / "me").glob("*.wav"))
    assert len(others) == len(mine) == 3
    assert sf.info(others[0]).samplerate == 16000 and sf.info(others[0]).channels == 1
    assert abs(sf.read(mine[0])[0]).max() > 1e-4  # a faint noise, not the digital silence of an unplugged device
    identity = json.loads((meeting_dir / "meeting.json").read_text())
    assert identity["language"] == "en" and identity["imported_from"] == "talk.wav"
