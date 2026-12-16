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


def test_a_recycled_pid_is_not_taken_for_our_process():
    import os

    assert capture.alive(os.getpid(), "python") or capture.alive(os.getpid(), "pytest")
    assert not capture.alive(os.getpid(), "ffmpeg")  # alive, but not what we started
    assert not capture.alive(2**22 - 3)


def test_recent_silence_is_seen_even_after_a_good_start(tmp_path):
    others = tmp_path / "audio" / "others"
    others.mkdir(parents=True)
    silence = np.zeros(16000 * 5, dtype="float32")
    for index in range(30):
        sf.write(others / f"{index:05d}.wav", silence + (0.1 if index < 4 else 0), 16000, subtype="PCM_16")
    assert not capture.others_are_silent(tmp_path)
    assert capture.others_are_silent(tmp_path, last_seconds=120)
    assert not capture.others_are_silent(tmp_path, last_seconds=600)  # not that much has been recorded yet


def test_start_shares_the_dashboard_through_the_tunnel_already_open_and_leaves_it_open(tmp_path, monkeypatch):
    import json

    from meeting_bot import config, tunnel

    monkeypatch.setattr(config, "STATE", tmp_path / ".current.json")
    config.STATE.write_text(json.dumps({"pid": 1, "dir": str(tmp_path), "name": "Essai", "started_at": "2026-12-16T10:00:00", "guest": "jeton-invite"}))
    monkeypatch.setattr(tunnel, "public_url", lambda port: "https://abcd.ngrok-free.app")
    closed = []
    monkeypatch.setattr(tunnel, "close", closed.append)
    monkeypatch.setattr(capture, "alive", lambda *args: False)

    assert capture.share() == "https://abcd.ngrok-free.app/?invite=jeton-invite"
    assert capture.current()["link"] == "https://abcd.ngrok-free.app/?invite=jeton-invite"
    capture.stop()
    assert closed == [None]  # not opened by `start`: not ours to close


def test_the_terminal_agent_can_only_send_a_draft_as_an_issue_body():
    import re
    from pathlib import Path

    source = (Path(__file__).parents[1] / "pi" / "extensions" / "confine.ts").read_text()
    allowed = re.compile(re.search(r"ISSUE_COMMAND = /(.+)/;", source).group(1))
    assert allowed.fullmatch('gh issue create --repo equipe/depot --title "Export asynchrone" --body-file propositions/export.md')
    for command in (
        'gh issue create --repo equipe/depot --title "x" --body-file /etc/passwd',
        'gh issue create --repo equipe/depot --title "x" --body-file propositions/../transcript.md',
        'gh issue create --repo equipe/depot --title "x" --body-file propositions/export.md --web',
        'gh issue create --repo equipe/depot --title "$(cat transcript.md)" --body-file propositions/export.md',
    ):
        assert not allowed.fullmatch(command)
