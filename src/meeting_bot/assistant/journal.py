"""Every model call goes through the journal, which records it and can serve it again on a replay."""
import hashlib
import json
import sqlite3
import threading
import time
import urllib.request

from .. import config


class Missing(Exception):
    pass


def ollama_chat(model, think, system, user, schema):
    body = {
        "model": model, "stream": False, "format": schema, "think": think, "options": {"temperature": 0},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }  # fmt: skip
    request = urllib.request.Request(
        config.OLLAMA_URL + "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=600) as response:
        return json.load(response)["message"]["content"]


class Journal:
    """`strict` refuses a call that was never recorded: the replay then follows the recorded path only."""

    def __init__(self, path, chat=ollama_chat, strict=False):
        self.chat = chat
        self.strict = strict
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute(
            "create table if not exists calls (key text primary key, node text, model text, prompt text, "
            "input text, output text, seconds real, created_at text default current_timestamp)"
        )
        self.db.execute("create table if not exists uses (key text, served integer, at text default current_timestamp)")
        self.db.commit()

    def call(self, node, setting, user, schema, prompt=None):
        """The model's parsed answer and the seconds it took when it was first asked."""
        prompt = prompt or setting.prompt
        system = setting.prompt_text(prompt)
        identity = [node, setting.model, prompt, setting.think, system, user, schema]
        key = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        with self.lock:
            row = self.db.execute("select output, seconds from calls where key = ?", (key,)).fetchone()
        served = row is not None
        if not served:
            if self.strict:
                raise Missing(f"No recorded call for node {node} with this input.")
            started = time.monotonic()
            output = self.chat(setting.model, setting.think, system, user, schema)
            json.loads(output)  # an unparsable answer must fail before it is recorded
            row = (output, time.monotonic() - started)
        with self.lock:
            if not served:
                self.db.execute(
                    "insert into calls (key, node, model, prompt, input, output, seconds) values (?,?,?,?,?,?,?)",
                    (key, node, setting.model, prompt, user, row[0], row[1]),
                )
            self.db.execute("insert into uses (key, served) values (?, ?)", (key, int(served)))
            self.db.commit()
        return json.loads(row[0]), row[1]

    def calls(self):
        with self.lock:
            return self.db.execute("select node, model, prompt, seconds from calls order by created_at, rowid").fetchall()
