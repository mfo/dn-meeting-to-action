"""Bench: can a local model write the SQL for a question asked in a meeting?

Each question of ~/meetings/bench/requetage/questions.jsonl goes to a model served by Ollama, with the
shared context of bench/requetage/contexte.md. The SQL it writes runs in a read-only cage on a local
copy of the database, and its result is compared with the result of the reference queries
(~/meetings/bench/requetage/claude.jsonl: written by Claude from the same context, to be checked by a
human). Questions drawn from meetings stay out of the repository, next to the meetings.

The database is a libpq connection string, BENCH_DB, by default the local copy
`dbname=tps_development_reimport`. Never a production database, nor a replica of one.

Usage:
  uv run python bench/requetage.py --model qwen4:35b-a3b --think --retries 2 --name qwen-think-r2
Writes bench/out/requetage-<name>.json and prints one line per question.
"""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import subprocess
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent / "requetage"
DATA = Path(os.environ.get("MEETING_HOME", "~/meetings")).expanduser() / "bench" / "requetage"
OUT = Path(__file__).parent / "out"
DB = os.environ.get("BENCH_DB", "dbname=tps_development_reimport")
TIMEOUT_S = 30
FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|copy|vacuum|pg_sleep|"
    r"pg_terminate_backend|set_config|dblink|lo_import|lo_export)\b", re.I)
SCHEMA = {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]}


def cage(sql):
    """Refuse what is not one read-only query. Returns the cleaned query, or raises ValueError."""
    sql = re.sub(r"```(?:sql)?", "", sql).strip().rstrip(";").strip()
    if ";" in sql:
        raise ValueError("une seule instruction est permise")
    if not re.match(r"(?is)^\s*(select|with)\b", sql):
        raise ValueError("seul un SELECT est permis")
    if FORBIDDEN.search(sql):
        raise ValueError(f"mot interdit : {FORBIDDEN.search(sql).group(0)}")
    return sql


def execute(sql):
    """Run one caged query in a read-only transaction with a timeout. Returns (rows, seconds)."""
    script = f"BEGIN READ ONLY;\nSET LOCAL statement_timeout = '{TIMEOUT_S}s';\n{sql};\nROLLBACK;\n"
    start = time.monotonic()
    done = subprocess.run(["psql", DB, "-X", "-q", "--csv", "-v", "ON_ERROR_STOP=1"],
                          input=script, capture_output=True, text=True)
    seconds = round(time.monotonic() - start, 1)
    if done.returncode:
        lines = [line.strip() for line in done.stderr.splitlines() if line.strip()]
        raise RuntimeError(next((line for line in lines if line.startswith(("ERROR", "FATAL", "psql:"))), lines[-1] if lines else "échec psql"))
    rows = list(csv.reader(io.StringIO(done.stdout)))
    return rows, seconds


def numbers(rows):
    """The numeric values of a result, row by row: column names and order of text columns don't count."""
    out = []
    for row in rows[1:]:
        values = []
        for cell in row:
            try:
                values.append(float(cell))
            except ValueError:
                pass
        out.append(tuple(values))
    return out


def same(a, b):
    """a (obtained) answers b (expected) when each expected row matches its own obtained row:
    same numbers in order, extra columns allowed. Counts must be exact, rates to 0.1."""
    na, nb = numbers(a), numbers(b)
    if len(na) != len(nb) or not nb:
        return False
    close = lambda x, y: x == y if float(y).is_integer() else abs(x - y) <= 0.051
    def fits(ra, rb):
        it = iter(ra)
        return all(any(close(x, y) for x in it) for y in rb)  # rb is a subsequence of ra
    left = list(na)
    for rb in nb:
        match = next((ra for ra in left if fits(ra, rb)), None)
        if match is None:
            return False
        left.remove(match)
    return True


def ask(model, think, messages):
    body = {"model": model, "messages": messages, "stream": False, "think": think, "format": SCHEMA,
            "options": {"temperature": 0, "num_ctx": 16384}}
    request = urllib.request.Request("http://127.0.0.1:11434/api/chat", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
    start = time.monotonic()
    with urllib.request.urlopen(request, timeout=600) as response:
        answer = json.load(response)
    content = answer["message"]["content"]
    return json.loads(content)["sql"], round(time.monotonic() - start, 1), len(answer["message"].get("thinking") or "")


def prompt(question):
    extra = f"Contexte de la réunion : {question['contexte']}\n\n" if question["contexte"] else ""
    return f"{extra}Question : « {question['question']} »\n\nRéponds en JSON : {{\"sql\": \"…\"}}."


def run_one(question, args, reference):
    messages = [{"role": "system", "content": (HERE / "contexte.md").read_text()},
                {"role": "user", "content": prompt(question)}]
    tries, model_s, think_chars = [], 0.0, 0
    for attempt in range(args.retries + 1):
        sql, seconds, thinking = ask(args.model, args.think, messages)
        model_s += seconds
        think_chars += thinking
        try:
            rows, db_s = execute(cage(sql))
            tries.append({"sql": sql, "rows": rows[:12], "db_s": db_s})
            break
        except (ValueError, RuntimeError) as error:
            tries.append({"sql": sql, "error": str(error)})
            messages += [{"role": "assistant", "content": json.dumps({"sql": sql}, ensure_ascii=False)},
                         {"role": "user", "content": f"La requête a échoué : {error}\nCorrige-la. Réponds en JSON : {{\"sql\": \"…\"}}."}]
    last = tries[-1]
    ok = "rows" in last and same(last["rows"], reference)
    return {"id": question["id"], "ok": ok, "tries": tries, "model_s": round(model_s, 1),
            "total_s": round(model_s + last.get("db_s", 0), 1), "think_chars": think_chars}


def run_node(question, args, reference):
    """The same question through the product's node: its prompt, its cage, its loop."""
    from datetime import date
    from meeting_bot.assistant import log, requete

    setting = requete.load_setting(args.setting)
    calls = log.ModelCalls(lambda kind, **data: data)
    port = log.Port(lambda kind, **data: None)
    db = requete.Database(DB, timeout_s=TIMEOUT_S)
    start = time.monotonic()
    answer = requete.interroger(question["question"], question["contexte"], calls=calls, setting=setting, port=port,
                                db=db, today=date(2026, 3, 13), copy_end=date(2026, 3, 12))
    rows = [answer.result["header"], *answer.result["rows"]] if answer.result.get("header") else []
    ok = answer.etat == "chiffre" and same(rows, reference)
    return {"id": question["id"], "ok": ok, "etat": answer.etat, "raison": answer.raison, "tries": answer.tries,
            "rows": rows[:3], "calls": answer.calls, "total_s": round(time.monotonic() - start, 1),
            "db_s": answer.result.get("db_s", 0), "model_s": round(answer.seconds - answer.result.get("db_s", 0), 1)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="qwen4:35b-a3b")
    parser.add_argument("--think", action="store_true")
    parser.add_argument("--retries", type=int, default=0)
    parser.add_argument("--name", required=True)
    parser.add_argument("--only", nargs="*")
    parser.add_argument("--node", action="store_true", help="ask through the interroger node of meeting-bot")
    parser.add_argument("--setting", default="requetage-base", help="graph/settings/<name>.json, with --node")
    args = parser.parse_args()
    questions = [json.loads(line) for line in (DATA / "questions.jsonl").read_text().splitlines() if line]
    references = {r["id"]: r["sql"] for r in map(json.loads, (DATA / "claude.jsonl").read_text().splitlines())}
    # the references' results belong to one base: another copy has other numbers (the name never shows the URL)
    cache = OUT / f"requetage-claude-{hashlib.sha1(DB.encode()).hexdigest()[:8]}.json"
    expected = json.loads(cache.read_text()) if cache.exists() else {}
    for q in questions:
        if q["id"] not in expected:
            try:
                rows, seconds = execute(cage(references[q["id"]]))
            except (ValueError, RuntimeError) as error:  # a reference that fails on this base: said, then left out
                print(f"! {q['id']} référence en échec sur cette base : {error}", flush=True)
                continue
            expected[q["id"]] = {"rows": rows, "db_s": seconds}
    OUT.mkdir(exist_ok=True)
    cache.write_text(json.dumps(expected, ensure_ascii=False, indent=1))
    results = []
    for q in questions:
        if args.only and q["id"] not in args.only or q["id"] not in expected:
            continue
        if args.node:
            r = run_node(q, args, expected[q["id"]]["rows"])
            results.append(r)
            print(f"{'✓' if r['ok'] else '✗'} {q['id']} {r['total_s']:>6}s (base {r['db_s']} s, modèle {r['model_s']} s) appels={r['calls']} {r['etat']} "
                  f"attendu={expected[q['id']]['rows'][1:3]} obtenu={r['rows'][1:3] or r['raison']}", flush=True)
            continue
        r = run_one(q, args, expected[q["id"]]["rows"])
        results.append(r)
        last = r["tries"][-1]
        got = last.get("rows", [None, None])[1:3] if "rows" in last else last["error"]
        print(f"{'✓' if r['ok'] else '✗'} {q['id']} {r['total_s']:>6}s essais={len(r['tries'])} "
              f"attendu={expected[q['id']]['rows'][1:3]} obtenu={got}", flush=True)
    (OUT / f"requetage-{args.name}.json").write_text(json.dumps(
        {"model": args.model, "think": args.think, "retries": args.retries, "node": args.setting if args.node else None,
         "results": results},
        ensure_ascii=False, indent=1))
    ok = sum(r["ok"] for r in results)
    times = sorted(r["total_s"] for r in results)
    p95 = times[min(len(times) - 1, int(0.95 * len(times)))]
    print(f"{args.name} : {ok}/{len(results)} justes · médiane {times[len(times) // 2]} s · P95 {p95} s")


if __name__ == "__main__":
    main()
