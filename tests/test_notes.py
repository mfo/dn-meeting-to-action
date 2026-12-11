import pytest

from meeting_bot import notes


def test_notes_that_cannot_be_rewritten_are_put_back(tmp_path, monkeypatch):
    (tmp_path / "transcript.md").write_text("# Transcript\n")
    (tmp_path / "notes.md").write_text("relu à la main")
    (tmp_path / "actions.md").write_text("mes actions")
    monkeypatch.setattr(notes, "check_context", lambda transcript: None)
    monkeypatch.setattr(notes.pi, "run", lambda *args, **kwargs: type("Result", (), {"returncode": 1, "stdout": "", "stderr": "boom"})())

    with pytest.raises(SystemExit):
        notes.write_notes(tmp_path)
    assert (tmp_path / "notes.md").read_text() == "relu à la main" and (tmp_path / "actions.md").read_text() == "mes actions"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["actions.md", "notes.md", "transcript.md"]
