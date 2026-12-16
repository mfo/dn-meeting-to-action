"""The access to the base: opened by start, closed by stop, reused when already open, never blocking."""
import time

from meeting_bot import capture, database


def test_an_access_already_open_is_reused_and_nothing_is_started(monkeypatch, tmp_path):
    monkeypatch.setattr(database, "reachable", lambda url: True)
    pid, line = database.open_access("postgresql://base", "sleep 30", tmp_path / "log")
    assert pid is None and "déjà ouvert" in line and not (tmp_path / "log").exists()


def test_no_url_means_no_base_and_nothing_said(tmp_path):
    assert database.open_access("", "sleep 30", tmp_path / "log") == (None, None)


def test_the_command_opens_the_access_and_stop_closes_it(monkeypatch, tmp_path):
    answers = iter([False, False, True])
    monkeypatch.setattr(database, "reachable", lambda url: next(answers))
    monkeypatch.setattr(database.time, "sleep", lambda s: None)
    pid, line = database.open_access("postgresql://base", "sleep 30", tmp_path / "log")
    assert pid and "ouvert par MEETING_DB_TUNNEL" in line
    monkeypatch.undo()  # time.sleep again, for the wait below
    monkeypatch.setattr(capture, "alive", lambda p, name: p == pid and name == "sleep")
    database.close_access(pid, "sleep")
    import os
    for _ in range(50):  # our own child: waiting on it says whether it ended
        if os.waitpid(pid, os.WNOHANG)[0] == pid:
            break
        time.sleep(0.05)
    else:
        raise AssertionError("the access is still open")


def test_a_base_out_of_reach_lets_the_meeting_go_on(monkeypatch, tmp_path):
    monkeypatch.setattr(database, "reachable", lambda url: False)
    monkeypatch.setattr(capture, "alive", lambda pid, name: True)
    pid, line = database.open_access("postgresql://base", "sleep 30", tmp_path / "log", wait=0)
    assert pid is None and "continue sans cartes « chiffre »" in line
    assert database.open_access("postgresql://base", "", tmp_path / "log")[0] is None


def test_a_recycled_pid_never_gets_the_signal(monkeypatch):
    monkeypatch.setattr(capture, "alive", lambda pid, name: False)
    monkeypatch.setattr(database.os, "killpg", lambda *a: (_ for _ in ()).throw(AssertionError("signal sent")))
    database.close_access(12345, "ssh")
