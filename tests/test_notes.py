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


def test_the_model_is_loaded_with_the_meeting_bot_context_before_it_is_measured(monkeypatch):
    asked = []

    def ollama(path, payload=None):
        asked.append((path, payload))
        return {"models": [{"name": notes.config.LLM_MODEL, "context_length": payload_size[0]}]} if path == "/api/ps" else {}

    payload_size = [notes.config.LLM_NUM_CTX]
    monkeypatch.setattr(notes, "ollama", ollama)
    notes.check_context("x" * 100)
    assert asked[0] == ("/api/generate", {"model": notes.config.LLM_MODEL, "prompt": "", "options": {"num_ctx": notes.config.LLM_NUM_CTX}})
    payload_size[0] = 4096
    with pytest.raises(SystemExit, match="MEETING_LLM_NUM_CTX"):
        notes.check_context("x" * 100)
