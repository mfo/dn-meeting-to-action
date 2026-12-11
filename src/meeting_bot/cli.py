import argparse
import json
import sys
import time
import subprocess
from datetime import datetime
from pathlib import Path

from . import capture, config, live, notes, transcribe


def notify(message):
    script = 'on run argv\ndisplay notification (item 1 of argv) with title "meeting-bot" sound name "Glass"\nend run'
    subprocess.run(["osascript", "-e", script, message], check=False, capture_output=True)


def process(meeting_dir, name, started_at):
    print(f"Transcription ({config.ASR_MODEL})…", flush=True)
    turns = transcribe.transcribe_meeting(meeting_dir, name, started_at)
    print(f"  {meeting_dir / 'transcript.md'} : {turns} tours de parole")
    if turns == 0:
        notify(f"{name} : aucune parole captée, pas de compte rendu.")
        raise SystemExit(f"Aucune parole captée. L'audio est conservé dans {meeting_dir / 'audio'} pour diagnostic.")
    write_notes(meeting_dir, name)


def write_notes(meeting_dir, name):
    print(f"Compte rendu ({config.LLM_MODEL})…", flush=True)
    from .assistant import assist as assistant

    # with the assistant, follow-ups are picked in the dashboard; without it pi proposes them in the terminal
    reviewed = assistant.write_entries(meeting_dir)
    interactive = not reviewed and sys.stdin.isatty() and sys.stdout.isatty()
    if interactive:
        notify(f"{name} : le transcript est prêt, le compte rendu commence.")
    notes.write_notes(meeting_dir, interactive)
    print(f"  {meeting_dir / 'notes.md'}\n  {meeting_dir / 'actions.md'}")
    if reviewed:
        print(f"Pour relire les entrées ou préparer une issue : meeting dashboard {meeting_dir}")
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


def replay_meeting(meeting_dir, setting_name, with_dashboard=False, speed=30.0):
    from .assistant import assist as assistant, replay, settings

    if not (meeting_dir / "transcript.md").is_file():
        raise SystemExit(f"Pas de transcript.md dans {meeting_dir}.")
    setting = settings.load(setting_name)
    if not with_dashboard:
        run = replay.replay(meeting_dir, setting)
        print(f"Rapport : {replay.write_report(meeting_dir, setting, run)}")
        return
    run = replay.fresh_run(meeting_dir, setting)
    assistant.wire(run, run.directory)  # a replay drafts inside its own folder and never publishes
    run.info.update(speed=speed, paused=False)
    print(f"Tableau de bord : {assistant.serve(run, meeting_dir.name, 'rejeu')}\nCtrl+C pour arrêter.", flush=True)
    replay.replay(meeting_dir, setting, speed=speed, run=run)
    stay_up()


def reopen_dashboard(meeting_dir):
    from .assistant import assist as assistant

    if not (meeting_dir / assistant.RUN_DIR / "graph.sqlite").is_file():
        raise SystemExit(f"{meeting_dir} n'a pas été enregistrée avec l'assistant.")
    run = assistant.open_run(meeting_dir)
    run.info["finished"] = True
    print(f"Tableau de bord : {assistant.serve(run, meeting_dir.name, 'direct')}\nCtrl+C pour arrêter.", flush=True)
    stay_up()


def stay_up():
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


def assist():
    """Started by `meeting start`: the live assistant of the running capture."""
    from .assistant import assist as assistant

    state = capture.current()
    if state:
        assistant.follow_capture(state)
        stay_up()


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
    """Started by `meeting start`: checks the capture every half minute and notifies each new problem once."""
    state = capture.current()
    known = set()
    while state:
        time.sleep(30)
        now = capture.current()
        if not now or now["dir"] != state["dir"]:
            return
        found = set(capture.problems(state))
        for problem in found - known:
            notify(f"{state['name']} : {problem}")
        known = found


def transcribe_again(meeting_dir):
    """Finish a meeting whose `stop` failed halfway: its audio is still there."""
    if not any((meeting_dir / "audio").glob("*/*.wav")):
        raise SystemExit(f"Pas d'audio dans {meeting_dir} : il n'y a rien à retranscrire.")
    identity = meeting_dir / "meeting.json"
    known = json.loads(identity.read_text()) if identity.is_file() else {}
    started_at = datetime.fromisoformat(known["started_at"]) if known else datetime.fromtimestamp(meeting_dir.stat().st_mtime)
    config.LANGUAGE = known.get("language", config.LANGUAGE)  # an imported recording may be in another language
    process(meeting_dir, known.get("name", meeting_dir.name), started_at)


def main():
    parser = argparse.ArgumentParser(prog="meeting", description="Assistant de réunion local.")
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("start", help="démarre la capture des deux pistes")
    start.add_argument("name", help="nom de la réunion")
    start.add_argument("--no-assistant", action="store_true", help="capture seule, sans analyse ni tableau de bord")
    stop = commands.add_parser("stop", help="arrête la capture, transcrit et rédige le compte rendu")
    redo = commands.add_parser("notes", help="rédige à nouveau le compte rendu d'une réunion déjà transcrite")
    redo.add_argument("dir", type=Path, help="dossier de la réunion")
    commands.add_parser("live", help="affiche la transcription de la capture en cours, au fil de l'eau")
    replay = commands.add_parser("replay", help="rejoue une réunion transcrite dans le graphe de décision")
    replay.add_argument("dir", type=Path, help="dossier de la réunion")
    replay.add_argument("--setting", default="base", help="réglage du graphe (graph/settings/<nom>.json)")
    replay.add_argument("--dashboard", action="store_true", help="ouvre le tableau de bord et déroule le rejeu à l'écran")
    replay.add_argument("--speed", type=float, default=30.0, help="vitesse du rejeu à l'écran (1 = temps réel)")
    board = commands.add_parser("dashboard", help="rouvre le tableau de bord d'une réunion enregistrée avec l'assistant")
    board.add_argument("dir", type=Path, help="dossier de la réunion")
    commands.add_parser("assist", help=argparse.SUPPRESS)
    compare = commands.add_parser("compare", help="rejoue une réunion avec deux réglages et montre ce qui diffère")
    compare.add_argument("dir", type=Path, help="dossier de la réunion")
    compare.add_argument("a", help="premier réglage")
    compare.add_argument("b", help="second réglage")
    again = commands.add_parser("transcribe", help="retranscrit une réunion dont l'audio existe encore, puis rédige")
    again.add_argument("dir", type=Path, help="dossier de la réunion")
    imported = commands.add_parser("import", help="fabrique une réunion d'entraînement à partir d'un fichier audio")
    imported.add_argument("file", type=Path, help="fichier audio ou vidéo, pour la piste des autres")
    imported.add_argument("name", help="nom de la réunion")
    imported.add_argument("--me", type=Path, help="second fichier, pour votre piste (sinon un léger bruit de fond)")
    imported.add_argument("--language", help="langue parlée, si ce n'est pas celle par défaut (fr, en…)")
    commands.add_parser("watch", help=argparse.SUPPRESS)
    commands.add_parser("status", help="indique si une capture est en cours")
    args = parser.parse_args()

    config.HOME.mkdir(parents=True, exist_ok=True)
    if args.command == "start":
        warning = capture.output_warning()
        meeting_dir = capture.start(args.name, assistant=not args.no_assistant)
        if warning:
            print(f"ATTENTION — {warning}")
            notify(warning)
        if not args.no_assistant:
            print(f"Tableau de bord : http://127.0.0.1:{config.DASHBOARD_PORT}/ (prêt dès que le modèle de transcription est chargé)")
        print(f"Capture en cours dans {meeting_dir}\nPrévenez les participants que la réunion est transcrite.")
    elif args.command == "stop":
        from .assistant import assist as assistant

        meeting_dir, name, started_at = capture.stop()
        if assistant.STATE.exists() and not assistant.wait_finished(meeting_dir):
            print("L'assistant n'a pas fini d'analyser la réunion : le compte rendu part de ce qu'il a relevé jusqu'ici.")
        try:
            process(meeting_dir, name, started_at)
        except Exception as error:
            if (meeting_dir / "audio").is_dir():
                print(f"La suite a échoué ({error}). L'audio est conservé : relancez avec `meeting transcribe {meeting_dir}`.")
            raise
    elif args.command == "notes":
        meeting_dir = args.dir.expanduser().resolve()
        if not (meeting_dir / "transcript.md").is_file():
            raise SystemExit(f"Pas de transcript.md dans {meeting_dir}.")
        write_notes(meeting_dir, meeting_dir.name)
    elif args.command == "replay":
        replay_meeting(args.dir.expanduser().resolve(), args.setting, args.dashboard, args.speed)
    elif args.command == "dashboard":
        reopen_dashboard(args.dir.expanduser().resolve())
    elif args.command == "assist":
        assist()
    elif args.command == "compare":
        compare_settings(args.dir.expanduser().resolve(), args.a, args.b)
    elif args.command == "transcribe":
        transcribe_again(args.dir.expanduser().resolve())
    elif args.command == "import":
        meeting_dir = capture.import_audio(args.file.expanduser(), args.name, args.language, args.me and args.me.expanduser())
        print(f"Réunion d'entraînement prête : {meeting_dir}\nPour la transcrire et rédiger : meeting transcribe {meeting_dir}")
    elif args.command == "watch":
        watch()
    elif args.command == "live":
        follow_live()
    elif args.command == "status":
        state = capture.current()
        if state:
            minutes = int((datetime.now() - datetime.fromisoformat(state["started_at"])).total_seconds() // 60)
            print(f"Capture lancée il y a {minutes} min : {state['dir']}")
            found = capture.problems(state)
            for problem in found:
                print(f"ATTENTION — {problem}")
            if not found:
                print("L'enregistrement tourne, les autres participants sont entendus, la sortie son passe par BlackHole.")
        else:
            print("Aucune capture en cours.")
