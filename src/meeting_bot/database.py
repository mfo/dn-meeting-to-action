"""Access to the database the numbers come from: opened by `meeting start`, closed by `meeting stop`.

MEETING_DB_TUNNEL is a shell command given by a person (an ssh tunnel, say). It runs detached, like
the capture; an access already open is reused and left open. A base out of reach never stops the
meeting: it goes on without « chiffre » cards.
"""
import json
import os
import signal
import subprocess
import time

from . import capture, config

WAIT_SECONDS = 30


def reachable(url, timeout=3):
    """True when the base answers a trivial read."""
    try:
        done = subprocess.run(["psql", url, "-X", "-At", "-c", "SELECT 1"], capture_output=True, text=True,
                              timeout=timeout + 2, env={**os.environ, "PGCONNECT_TIMEOUT": str(timeout)})  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0 and done.stdout.strip() == "1"


def program(command):
    """The program a command runs: what `stop` checks before it sends a signal to the pid it kept."""
    return command.split()[0] if command.split() else ""


def open_access(url, command, log_path, wait=WAIT_SECONDS):
    """Returns (pid of the access opened here or None, one line for the person)."""
    if not url:
        return None, None
    if reachable(url):
        return None, "Base des chiffres joignable (accès déjà ouvert, laissé tel quel)."
    if not command:
        return None, "Base des chiffres injoignable : la réunion continue sans cartes « chiffre »."
    with open(log_path, "w") as log:
        process = subprocess.Popen(command, shell=True, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline and process.poll() is None:
        if reachable(url):
            return process.pid, "Base des chiffres joignable : accès ouvert par MEETING_DB_TUNNEL."
        time.sleep(1)
    close_access(process.pid, program(command))
    return None, f"Base des chiffres injoignable après {wait} s (voir {log_path}) : la réunion continue sans cartes « chiffre »."


def close_access(pid, name):
    """Stop the access this meeting opened, and only that one: a recycled pid never gets the signal."""
    if not pid or not capture.alive(pid, name):
        return
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass


def open_for_meeting(meeting_dir):
    """At `meeting start`: open the access and keep its pid in the capture's state, for `stop`."""
    pid, line = open_access(config.DB_URL, config.DB_TUNNEL, meeting_dir / ".db-tunnel.log")
    if pid:
        state = capture.current() or {}
        config.STATE.write_text(json.dumps({**state, "db_pid": pid, "db_program": program(config.DB_TUNNEL)}))
    return line
