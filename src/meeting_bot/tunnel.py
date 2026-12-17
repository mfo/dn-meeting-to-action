"""The guest link to the live dashboard: an ngrok tunnel to its port, opened by `meeting start`, closed by `meeting stop`."""
import json
import os
import shutil
import signal
import subprocess
import time
import urllib.request

API = "http://127.0.0.1:4040/api/tunnels"  # the ngrok agent lists its tunnels on this machine only


def public_url(port):
    try:
        with urllib.request.urlopen(API, timeout=3) as response:
            tunnels = json.loads(response.read())["tunnels"]
    except OSError:
        return None
    return next((t["public_url"] for t in tunnels if t["public_url"].startswith("https") and t["config"]["addr"].endswith(f":{port}")), None)


def open_tunnel(port, log_path, timeout=20):
    """(public url, pid of the ngrok started here). A tunnel already open on the port is reused, and left open by `stop`."""
    url = public_url(port)
    if url:
        return url, None
    if not shutil.which("ngrok"):
        raise RuntimeError("ngrok n'est pas installé (brew install ngrok)")
    with log_path.open("w") as log:
        process = subprocess.Popen(["ngrok", "http", str(port), "--log", "stdout"], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    deadline = time.time() + timeout
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"ngrok s'est arrêté, voir {log_path}")
        url = public_url(port)
        if url:
            return url, process.pid
        time.sleep(0.5)
    process.terminate()
    raise RuntimeError(f"ngrok n'a ouvert aucun tunnel, voir {log_path}")


def close(pid):
    from .capture import alive

    if pid and alive(pid, "ngrok"):
        os.kill(pid, signal.SIGTERM)
