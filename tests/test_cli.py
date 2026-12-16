from datetime import datetime

import numpy as np
import soundfile as sf

from meeting_bot import audio, cli


def test_the_env_file_fills_only_what_the_environment_leaves_out(tmp_path, monkeypatch):
    from meeting_bot import config

    (tmp_path / ".env").write_text("# commentaire\nMEETING_ESSAI_A='un tunnel -N'\nexport MEETING_ESSAI_B=fichier\n\n")
    monkeypatch.delenv("MEETING_ESSAI_A", raising=False)
    monkeypatch.setenv("MEETING_ESSAI_B", "environnement")
    config.load_env(tmp_path / ".env")
    assert config.os.environ["MEETING_ESSAI_A"] == "un tunnel -N"
    assert config.os.environ["MEETING_ESSAI_B"] == "environnement"
    monkeypatch.delenv("MEETING_ESSAI_A")


def test_the_sound_is_still_there_after_a_meeting_is_processed(tmp_path, monkeypatch):
    for track in ("others", "me"):
        (tmp_path / "audio" / track).mkdir(parents=True)
        sf.write(tmp_path / "audio" / track / "00000.wav", np.zeros(16000, dtype="float32") + 0.1, 16000, subtype="PCM_16")
    monkeypatch.setattr(cli.transcribe, "transcribe_meeting", lambda *args: 3)
    monkeypatch.setattr(cli, "write_notes", lambda *args: None)

    cli.process(tmp_path, "Essai", datetime.now())

    assert [path.name for track in ("others", "me") for path in audio.segments(tmp_path / "audio" / track)] == ["00000.flac", "00000.flac"]
    assert len(audio.load_track(tmp_path / "audio" / "me")) == 16000
