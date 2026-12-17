"""The meeting's event log: the one source of truth, append-only, from which everything shown is rebuilt.

Two families of events. Facts come from outside and cannot be recomputed. Derived events are what the
system made of them, stage by stage; they are kept to be read, replayed and inspected.
"""
import hashlib
import json
import threading
import time
import urllib.request
from collections import defaultdict, deque

from .. import config

VERSION = 1
FACTS = ("meeting", "segment", "capture", "order", "action", "speaker_named", "speakers_merged")
DERIVED = ("utterance", "turn", "chunk", "model_call", "operation", "understood", "effect")
# effects that leave the machine or depend on the moment: a replay never runs them
OUTGOING = ("publish", "lookup", "clipboard", "notify", "base_dev")


class EventLog:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.events, self.cut = [], False
        if path.is_file():
            text = path.read_text()
            self.cut = bool(text) and not text.endswith("\n")  # the next event must not be glued to the cut line
            for line in text.splitlines():
                try:
                    self.events.append(json.loads(line))
                except json.JSONDecodeError:
                    continue  # a line cut short by a crash is lost, the rest of the log is not

    def append(self, kind, pos, /, **data):
        if "type" in data:
            raise ValueError(f"an event's data cannot carry « type », it would replace « {kind} »")
        with self.lock:
            event = {"v": VERSION, "n": len(self.events), "type": kind, "at": time.time(), "pos": round(float(pos), 3), **data}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a") as output:
                output.write(("\n" if self.cut else "") + json.dumps(event, ensure_ascii=False) + "\n")
            self.cut = False
            self.events.append(event)
        return event

    def of(self, *kinds):
        return [event for event in self.events if event["type"] in kinds]

    def header(self):
        return next(iter(self.of("meeting")), {})


class Missing(Exception):
    """A replay asked the model something the log never recorded."""


class Blocked(Exception):
    """A replay reached an effect that leaves the machine and has no recorded result."""


def ollama_chat(model, think, system, user, schema):
    body = {
        "model": model, "stream": False, "format": schema, "think": think,
        "options": {"temperature": 0, "seed": config.LLM_SEED, "num_ctx": config.LLM_NUM_CTX},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }  # fmt: skip
    request = urllib.request.Request(
        config.OLLAMA_URL + "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=600) as response:
        answer = json.load(response)
    return {"content": answer["message"]["content"], **usage(answer)}


def usage(answer):
    """What a call cost. Ollama does not time the reasoning apart: its share of the output text estimates it."""
    thinking, content = answer["message"].get("thinking") or "", answer["message"]["content"]
    generating = answer.get("eval_duration", 0) / 1e9
    return {
        "tokens_in": answer.get("prompt_eval_count", 0), "tokens_out": answer.get("eval_count", 0),
        "thinking_chars": len(thinking), "generating_seconds": round(generating, 3),
        "thinking_seconds": round(generating * len(thinking) / max(1, len(thinking) + len(content)), 3),
    }  # fmt: skip


class ModelCalls:
    """Every model call is an event. While a log is being replayed, calls are answered from it and nothing else."""

    def __init__(self, emit, recorded=(), chat=ollama_chat, borrowed=()):
        self.emit, self.chat, self.strict = emit, chat, False
        self.known = {event["key"]: event for event in [*borrowed, *recorded]}
        self.logged = {event["key"] for event in recorded}  # borrowed from another log: copied here when first used
        self.forced = None  # while a log is replayed: the recorded call that answers the next question, whatever it is

    def call(self, node, setting, user, schema, prompt=None):
        """The model's parsed answer, the seconds it took when first asked, and the number of its event."""
        prompt = prompt or setting.prompt
        system = setting.prompt_text(prompt)
        identity = [node, setting.model, prompt, setting.think, system, user, schema]
        key = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if self.strict:
            # the log's order is the truth: the prompt files or the glossary may have changed since
            event, self.forced = self.forced, None
            if event is None or event["node"] != node:
                raise Missing(f"No recorded call for node {node} at this point of the log.")
            return json.loads(event["output"]), event["seconds"], event.get("n")
        event = self.known.get(key)
        if event is not None and key not in self.logged:
            copy = {name: event[name] for name in ("key", "node", "model", "prompt", "input", "output", "seconds")}
            event = self.known[key] = self.emit("model_call", borrowed=True, **copy) or event
            self.logged.add(key)
        if event is None:
            started = time.monotonic()
            answer = self.chat(setting.model, setting.think, system, user, schema)
            output, spent = (answer["content"], {k: v for k, v in answer.items() if k != "content"}) if isinstance(answer, dict) else (answer, {})
            json.loads(output)  # an unparsable answer must fail before it is recorded
            call = dict(key=key, node=node, model=setting.model, prompt=prompt, input=user, output=output, seconds=time.monotonic() - started, **spent)
            event = self.known[key] = self.emit("model_call", **call) or call
            self.logged.add(key)
        return json.loads(event["output"]), event["seconds"], event.get("n")


class Port:
    """The only way out of the process: gh, the clipboard, the screen, notifications, the database, and pi.

    Live, an effect runs and its result is recorded. In a replay, what leaves the machine or depends on
    the moment is never run: its recorded result is served again, or it is refused. pi is local and may run.
    """

    def __init__(self, emit, recorded=()):
        self.emit, self.replaying = emit, False
        self.may_run = ()  # outgoing effects a replay may still run when they have no recorded result: reads only
        self.recorded = defaultdict(deque)
        for event in recorded:
            self.recorded[(event["name"], json.dumps(event["key"], ensure_ascii=False))].append(event)

    def call(self, name, key, run, failures=()):
        """failures: exception classes to give back as they were, by name, when a recorded failure is served."""
        served = self.recorded[(name, json.dumps(key, ensure_ascii=False))]
        if self.replaying:
            if served:
                event = served.popleft()
                if "error" in event:
                    raise next((f for f in failures if f.__name__ == event["failure"]), RuntimeError)(event["error"])
                return event["result"]
            if name in OUTGOING and name not in self.may_run:
                raise Blocked(f"Rejeu : « {name} » n'est pas exécuté et n'a pas de résultat enregistré.")
        try:
            result = run()
        except Blocked:
            raise  # nothing was attempted: there is nothing to record
        except Exception as error:
            self.emit("effect", name=name, key=key, error=str(error), failure=type(error).__name__)
            raise
        self.emit("effect", name=name, key=key, result=result)
        return result
