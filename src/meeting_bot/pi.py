"""Run pi on the local model, with one skill and one confinement extension and nothing else loaded."""
import os
import subprocess

from . import config

PI_DIR = config.REPO / "pi"


def command(skill, extension, tools, prompt, interactive=False):
    return [
        "pi", *([] if interactive else ["--print"]), "--no-session",
        "--agent-dir", str(PI_DIR / "agent"),
        "--model", f"ollama/{config.LLM_MODEL}", "--thinking", "low",
        "--no-context-files", "--no-mcp", "--no-prompt-templates", "--no-themes",
        "--no-skills", "--skill", str(PI_DIR / "skills" / skill),
        "--no-extensions", "--extension", str(PI_DIR / "extensions" / extension),
        "--tools", tools,
        prompt,
    ]  # fmt: skip


def run(skill, extension, tools, prompt, cwd, env, interactive=False):
    env = os.environ | {"PI_OFFLINE": "1", "MEETING_SKILL_DIR": str(PI_DIR / "skills" / skill)} | env
    args = command(skill, extension, tools, prompt, interactive)
    if interactive:
        return subprocess.run(args, cwd=cwd, env=env)
    # pi waits on an open stdin in print mode
    return subprocess.run(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=1800)
