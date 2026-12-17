"""Record the two tracks of a meeting with one detached ffmpeg process."""
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

from . import config, tunnel


def slugify(name):
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-") or "reunion"


def alive(pid, command="ffmpeg"):
    """True when the process exists and is what we started: a recycled pid must never receive our signals."""
    result = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True)
    return result.returncode == 0 and command in result.stdout


def current():
    """The running capture, or None. A state file whose process is gone is kept: its audio awaits `stop`."""
    if not config.STATE.exists():
        return None
    return json.loads(config.STATE.read_text())


def default_output(report):
    """Name of the default output device in `system_profiler SPAudioDataType -json`."""
    for device in report["SPAudioDataType"][0]["_items"]:
        if device.get("coreaudio_default_audio_output_device") == "spaudio_yes":
            return device["_name"]
    return None


def output_warning():
    """A message when the Mac's sound does not go through BlackHole, else None."""
    result = subprocess.run(["system_profiler", "SPAudioDataType", "-json"], capture_output=True, text=True)
    name = default_output(json.loads(result.stdout)) if result.returncode == 0 else None
    if name in config.OUTPUT_DEVICES:
        return None
    return (
        f"La sortie son du Mac est « {name} » : les autres participants ne seront pas enregistrés. "
        f"Choisissez « {config.OUTPUT_DEVICES[0]} » dans le menu Son."
    )


def others_are_silent(meeting_dir, last_seconds=None):
    """True when the others' track is digital silence, since the start or over the last seconds: nothing reaches BlackHole."""
    import soundfile as sf

    paths = sorted((meeting_dir / "audio" / config.TRACKS["sortie"]).glob("*.wav"))[:-1]
    if last_seconds:
        count = last_seconds // config.SEGMENT_SECONDS
        if len(paths) < count:
            return False
        paths = paths[-count:]

    def silent(path):
        try:
            return abs(sf.read(path, dtype="float32")[0]).max(initial=0) < 1e-4
        except sf.LibsndfileError:
            return False

    return bool(paths) and all(silent(path) for path in paths)


def problems(state):
    """What is wrong with a running capture, as sentences. Checked again and again while it runs."""
    found = []
    if not alive(state["pid"]):
        return ["L'enregistrement s'est arrêté : ffmpeg ne tourne plus."]
    if others_are_silent(Path(state["dir"]), last_seconds=config.WATCH_SECONDS):
        found.append("Aucun son des autres participants depuis deux minutes : vérifiez la sortie son du Mac et celle de la visio.")
    warning = output_warning()
    if warning:
        found.append(warning)
    return found


def ffmpeg_command(meeting_dir):
    command = ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin"]
    for device in (config.OTHERS_DEVICE, config.ME_DEVICE):
        command += ["-f", "avfoundation", "-i", f":{device}"]
    for index, track in enumerate(config.TRACKS.values()):
        command += [
            "-map", f"{index}:a",
            # avfoundation drops samples; without this the track drifts against the clock
            "-af", "aresample=async=1:first_pts=0",
            "-ac", "1", "-ar", str(config.SAMPLE_RATE), "-c:a", "pcm_s16le",
            "-f", "segment", "-segment_time", str(config.SEGMENT_SECONDS), "-reset_timestamps", "1",
            str(meeting_dir / "audio" / track / "%05d.wav"),
        ]  # fmt: skip
    return command


def start(name, assistant=False):
    state = current()
    if state:
        raise SystemExit(f"Une capture existe déjà ({state['dir']}). Lancez `meeting stop` d'abord.")

    now = datetime.now()
    meeting_dir = config.HOME / f"{now:%Y-%m-%d}-{slugify(name)}"
    for suffix in (f"-{now:%H%M}", f"-{now:%H%M%S}"):
        if meeting_dir.exists():
            meeting_dir = meeting_dir.with_name(f"{now:%Y-%m-%d}-{slugify(name)}{suffix}")
    for track in config.TRACKS.values():
        (meeting_dir / "audio" / track).mkdir(parents=True)

    log = meeting_dir / "audio" / "ffmpeg.log"
    with log.open("w") as log_io:
        process = subprocess.Popen(
            ffmpeg_command(meeting_dir), stdout=log_io, stderr=log_io, stdin=subprocess.DEVNULL, start_new_session=True
        )
    time.sleep(2)
    if process.poll() is not None:
        raise SystemExit(f"ffmpeg n'a pas démarré :\n{log.read_text()}")

    identity = {"name": name, "started_at": now.isoformat()}
    # kept in the folder itself, so that `meeting transcribe` can finish the job if `stop` fails halfway
    (meeting_dir / "meeting.json").write_text(json.dumps(identity))
    # the guest token is chosen here, so that `start` prints the link before the assistant is up
    guest = {"guest": secrets.token_urlsafe(24)} if assistant else {}
    config.STATE.write_text(json.dumps({"pid": process.pid, "dir": str(meeting_dir), **identity, **guest}))
    # `watch` keeps checking that the capture is healthy; `assist` is the live assistant (see cli.py)
    for command in ["watch"] + (["assist"] if assistant else []):
        with (meeting_dir / f".{command}.log").open("w") as command_log:
            subprocess.Popen(
                [sys.executable, "-m", "meeting_bot", command],
                stdin=subprocess.DEVNULL, stdout=command_log, stderr=command_log, start_new_session=True,
            )  # fmt: skip
    return meeting_dir


def share():
    """The guest link of the running capture's dashboard, through a tunnel that `stop` closes if it opened here."""
    state = current()
    url, pid = tunnel.open_tunnel(config.DASHBOARD_PORT, Path(state["dir"]) / ".ngrok.log")
    state.update(link=f"{url.rstrip('/')}/?invite={state['guest']}", tunnel=pid)
    config.STATE.write_text(json.dumps(state))
    return state["link"]


def import_audio(source, name, language=None, mine=None):
    """Make a meeting folder out of an audio file, as if it had been captured: for practice and for tests.

    The file becomes the others' track. Mine is a second file, or a faint room noise so that the track is not empty.
    """
    now = datetime.now()
    meeting_dir = config.HOME / f"{now:%Y-%m-%d}-{slugify(name)}"
    if meeting_dir.exists():
        raise SystemExit(f"{meeting_dir} existe déjà.")
    segment = ["-ac", "1", "-ar", str(config.SAMPLE_RATE), "-c:a", "pcm_s16le",
               "-f", "segment", "-segment_time", str(config.SEGMENT_SECONDS), "-reset_timestamps", "1"]  # fmt: skip
    seconds = float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(source)],
        capture_output=True, text=True, check=True,
    ).stdout)  # fmt: skip
    noise = ["-f", "lavfi", "-t", str(seconds), "-i", f"anoisesrc=color=white:amplitude=0.0005:sample_rate={config.SAMPLE_RATE}"]
    for track, source_args in (("others", ["-i", str(source)]), ("me", ["-i", str(mine)] if mine else noise)):
        (meeting_dir / "audio" / track).mkdir(parents=True)
        command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", *source_args, *segment]
        subprocess.run([*command, str(meeting_dir / "audio" / track / "%05d.wav")], check=True)
    identity = {"name": name, "started_at": now.isoformat(), "imported_from": Path(source).name}
    if language:
        identity["language"] = language
    (meeting_dir / "meeting.json").write_text(json.dumps(identity))
    return meeting_dir


def stop():
    """Stop the capture and return (meeting_dir, name, started_at)."""
    state = current()
    if not state:
        raise SystemExit("Aucune capture en cours.")

    pid = state["pid"]
    if alive(pid):
        os.kill(pid, signal.SIGINT)  # ffmpeg finalizes the open wav headers on SIGINT
        deadline = time.time() + 15
        while alive(pid) and time.time() < deadline:
            time.sleep(0.2)
        if alive(pid):
            os.kill(pid, signal.SIGKILL)
    tunnel.close(state.get("tunnel"))
    config.STATE.unlink()
    return Path(state["dir"]), state["name"], datetime.fromisoformat(state["started_at"])
