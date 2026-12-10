"""Record the two tracks of a meeting with one detached ffmpeg process."""
import json
import os
import re
import signal
import subprocess
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

from . import config


def slugify(name):
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-") or "reunion"


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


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


def others_are_silent(meeting_dir):
    """True when every closed segment of the others' track is digital silence: nothing reaches BlackHole."""
    import soundfile as sf

    paths = sorted((meeting_dir / "audio" / config.TRACKS["les autres"]).glob("*.wav"))[:-1]
    return bool(paths) and all(abs(sf.read(path, dtype="float32")[0]).max(initial=0) < 1e-4 for path in paths)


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
    if meeting_dir.exists():
        meeting_dir = meeting_dir.with_name(f"{meeting_dir.name}-{now:%H%M}")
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

    config.STATE.write_text(
        json.dumps({"pid": process.pid, "dir": str(meeting_dir), "name": name, "started_at": now.isoformat()})
    )
    # `watch` checks after two minutes that the others are heard; `assist` is the live assistant (see cli.py)
    for command in ["watch"] + (["assist"] if assistant else []):
        with (meeting_dir / f".{command}.log").open("w") as command_log:
            subprocess.Popen(
                [sys.executable, "-m", "meeting_bot", command],
                stdin=subprocess.DEVNULL, stdout=command_log, stderr=command_log, start_new_session=True,
            )  # fmt: skip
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
    config.STATE.unlink()
    return Path(state["dir"]), state["name"], datetime.fromisoformat(state["started_at"])
