import argparse
import shutil
import sys
import time
import subprocess
from datetime import datetime
from pathlib import Path

from . import capture, config, live, notes, transcribe


def notify(message):
    script = 'on run argv\ndisplay notification (item 1 of argv) with title "meeting-bot" sound name "Glass"\nend run'
    subprocess.run(["osascript", "-e", script, message], check=False, capture_output=True)


def process(meeting_dir, name, started_at, keep_audio):
    print(f"Transcription ({config.ASR_MODEL})…", flush=True)
    turns = transcribe.transcribe_meeting(meeting_dir, name, started_at)
    print(f"  {meeting_dir / 'transcript.md'} : {turns} tours de parole")
    if turns == 0:
        notify(f"{name} : aucune parole captée, pas de compte rendu.")
        raise SystemExit(f"Aucune parole captée. L'audio est conservé dans {meeting_dir / 'audio'} pour diagnostic.")
    if not keep_audio:
        shutil.rmtree(meeting_dir / "audio")
    write_notes(meeting_dir, name)


def write_notes(meeting_dir, name):
    print(f"Compte rendu ({config.LLM_MODEL})…", flush=True)
    # in a terminal pi stays open after the notes, to propose follow-ups; elsewhere it only writes the files
    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if interactive:
        notify(f"{name} : le transcript est prêt, le compte rendu commence.")
    notes.write_notes(meeting_dir, interactive)
    print(f"  {meeting_dir / 'notes.md'}\n  {meeting_dir / 'actions.md'}")
    if not interactive:
        notify(f"{name} : le compte rendu est prêt.")


def follow_live():
    state = capture.current()
    if not state:
        raise SystemExit("Aucune capture en cours.")

    def running():
        now = capture.current()
        return bool(now) and now["dir"] == state["dir"] and capture.alive(now["pid"])

    print(f"Chargement du modèle ({config.ASR_MODEL})…", flush=True)
    path = live.run(Path(state["dir"]), state["name"], datetime.fromisoformat(state["started_at"]), running)
    print(f"Capture terminée. Transcript provisoire : {path}")


def replay_meeting(meeting_dir, setting_name):
    from .assistant import replay, settings

    if not (meeting_dir / "transcript.md").is_file():
        raise SystemExit(f"Pas de transcript.md dans {meeting_dir}.")
    setting = settings.load(setting_name)
    run = replay.replay(meeting_dir, setting)
    print(f"Rapport : {replay.write_report(meeting_dir, setting, run)}")


def compare_settings(meeting_dir, name_a, name_b):
    from .assistant import replay, settings

    a, b = settings.load(name_a), settings.load(name_b)
    runs = [replay.replay(meeting_dir, setting) for setting in (a, b)]
    for setting, run in zip((a, b), runs):
        replay.write_report(meeting_dir, setting, run)
    text = replay.comparison(meeting_dir, a, b, runs[0].snapshot(), runs[1].snapshot())
    path = meeting_dir / "replays" / f"comparaison-{a.name}-{b.name}.md"
    path.write_text(text)
    print(f"{text}\nComparaison : {path}")


def watch():
    """Started by `meeting start`: one notification if nothing has reached the others' track after two minutes."""
    state = capture.current()
    time.sleep(config.WATCH_SECONDS)
    now = capture.current()
    if state and now and now["dir"] == state["dir"] and capture.others_are_silent(Path(state["dir"])):
        notify(f"{state['name']} : aucun son des autres participants. Vérifiez la sortie son du Mac et celle de la visio.")


def main():
    parser = argparse.ArgumentParser(prog="meeting", description="Assistant de réunion local.")
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("start", help="démarre la capture des deux pistes")
    start.add_argument("name", help="nom de la réunion")
    stop = commands.add_parser("stop", help="arrête la capture, transcrit et rédige le compte rendu")
    stop.add_argument("--keep-audio", action="store_true", help="garde les fichiers audio après transcription")
    redo = commands.add_parser("notes", help="rédige à nouveau le compte rendu d'une réunion déjà transcrite")
    redo.add_argument("dir", type=Path, help="dossier de la réunion")
    commands.add_parser("live", help="affiche la transcription de la capture en cours, au fil de l'eau")
    replay = commands.add_parser("replay", help="rejoue une réunion transcrite dans le graphe de décision")
    replay.add_argument("dir", type=Path, help="dossier de la réunion")
    replay.add_argument("--setting", default="base", help="réglage du graphe (graph/settings/<nom>.json)")
    compare = commands.add_parser("compare", help="rejoue une réunion avec deux réglages et montre ce qui diffère")
    compare.add_argument("dir", type=Path, help="dossier de la réunion")
    compare.add_argument("a", help="premier réglage")
    compare.add_argument("b", help="second réglage")
    commands.add_parser("watch", help=argparse.SUPPRESS)
    commands.add_parser("status", help="indique si une capture est en cours")
    args = parser.parse_args()

    config.HOME.mkdir(parents=True, exist_ok=True)
    if args.command == "start":
        warning = capture.output_warning()
        meeting_dir = capture.start(args.name)
        if warning:
            print(f"ATTENTION — {warning}")
            notify(warning)
        print(f"Capture en cours dans {meeting_dir}\nPrévenez les participants que la réunion est transcrite.")
    elif args.command == "stop":
        meeting_dir, name, started_at = capture.stop()
        process(meeting_dir, name, started_at, args.keep_audio)
    elif args.command == "notes":
        meeting_dir = args.dir.expanduser().resolve()
        if not (meeting_dir / "transcript.md").is_file():
            raise SystemExit(f"Pas de transcript.md dans {meeting_dir}.")
        write_notes(meeting_dir, meeting_dir.name)
    elif args.command == "replay":
        replay_meeting(args.dir.expanduser().resolve(), args.setting)
    elif args.command == "compare":
        compare_settings(args.dir.expanduser().resolve(), args.a, args.b)
    elif args.command == "watch":
        watch()
    elif args.command == "live":
        follow_live()
    elif args.command == "status":
        state = capture.current()
        if state:
            minutes = int((datetime.now() - datetime.fromisoformat(state["started_at"])).total_seconds() // 60)
            print(f"Capture en cours depuis {minutes} min : {state['dir']}")
            if capture.others_are_silent(Path(state["dir"])):
                print("ATTENTION — aucun son des autres participants depuis le début.")
            print(capture.output_warning() or "La sortie son du Mac passe par BlackHole.")
        else:
            print("Aucune capture en cours.")
