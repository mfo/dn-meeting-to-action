"""Prepare and apply the human validation of the benches.

    python bench/valider.py paquet
        Writes ~/meetings/bench/validation.json: the reference queries with their results on each
        base and the node's answers, and the candidate passages with a second opinion if one
        exists. The validation page reads this file in the browser; nothing leaves the machine.

    python bench/valider.py appliquer <decisions.json | ->
        Writes the decisions copied from the page back into claude.jsonl and candidats.jsonl.

The meeting data stays in ~/meetings/bench/, outside the repository.
"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

HOME = Path.home() / "meetings" / "bench"
QUESTIONS = HOME / "requetage" / "questions.jsonl"
REFERENCES = HOME / "requetage" / "claude.jsonl"
CANDIDATES = HOME / "detection-chiffres" / "candidats.jsonl"
OPINIONS = HOME / "detection-chiffres" / "avis.jsonl"
OUT = Path(__file__).parent / "out"
LOCAL = "dbname=tps_development_reimport"
# runs of the node to show next to each reference: file name, label
RUNS = [("requetage-noeud-base.json", "nœud, base locale"), ("requetage-web1.json", "nœud, web1"),
        ("requetage-web1-v2.json", "nœud, web1 v2")]


def lines(path):
    return [json.loads(line) for line in path.open() if line.strip()] if path.exists() else []


def write_lines(path, rows):
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def cached(db):
    path = OUT / f"requetage-claude-{hashlib.sha1(db.encode()).hexdigest()[:8]}.json"
    return json.loads(path.read_text()) if path.exists() else {}


def local_rows(sql):
    done = subprocess.run(["psql", f"host=127.0.0.1 port=5432 {LOCAL}", "-AF", "\t", "-P", "footer=off",
                           "-v", "ON_ERROR_STOP=1", "-c", f"SET statement_timeout = '60s'; {sql}"],
                          capture_output=True, text=True)
    if done.returncode:
        return None
    return [row.split("\t") for row in done.stdout.splitlines()[1:]]


def paquet():
    references = {r["id"]: r for r in lines(REFERENCES)}
    local = cached(LOCAL)
    # the web1 cache is named after a URL only .env knows: take the cache whose numbers differ
    others = {}
    for path in OUT.glob("requetage-claude-*.json"):
        results = json.loads(path.read_text())
        if results.get("q01", {}).get("rows") != local.get("q01", {}).get("rows"):
            others.update(results)
    runs = [(json.loads((OUT / name).read_text()), label) for name, label in RUNS if (OUT / name).exists()]
    questions = []
    for q in lines(QUESTIONS):
        ref = references.get(q["id"], {})
        rows = local.get(q["id"], {}).get("rows") or (local_rows(ref["sql"]) if ref.get("sql") else None)
        answers = []
        for run, label in runs:
            hit = next((r for r in run["results"] if r["id"] == q["id"]), None)
            if hit:
                answers.append({"run": label, "ok": hit["ok"], "etat": hit["etat"], "rows": hit.get("rows"),
                                "sql": (hit.get("tries") or [{}])[-1].get("sql", ""), "raison": hit.get("raison", "")})
        questions.append({**q, "sql": ref.get("sql", ""), "statut": ref.get("statut", "a_valider"),
                          "note": ref.get("note", ""), "local": rows,
                          "web1": others.get(q["id"], {}).get("rows"), "answers": answers})
    opinions = {o["n"]: o for o in lines(OPINIONS)}
    passages = [{**c, "n": n, "avis": opinions.get(n)} for n, c in enumerate(lines(CANDIDATES), 1)]
    target = HOME / "validation.json"
    target.write_text(json.dumps({"questions": questions, "passages": passages}, ensure_ascii=False))
    print(f"{target} : {len(questions)} questions, {len(passages)} passages, {len(opinions)} avis")


def appliquer(path):
    text = sys.stdin.read() if path == "-" else Path(path).read_text()
    try:
        decisions = json.loads(text)
    except json.JSONDecodeError:
        sys.exit(f"Ce ne sont pas les décisions de la page : le texte commence par {text[:60]!r}.\n"
                 "Copiez la commande depuis l'onglet Exporter de la page, puis collez-la ici.")
    references = lines(REFERENCES)
    for r in references:
        d = decisions.get("questions", {}).get(r["id"])
        if d:
            r.update({k: d[k] for k in ("statut", "note", "sql") if k in d})
    write_lines(REFERENCES, references)
    candidates = lines(CANDIDATES)
    for n, c in enumerate(candidates, 1):
        d = decisions.get("passages", {}).get(str(n))
        if d:
            c.update({k: d[k] for k in ("statut", "label", "question_autonome", "note") if k in d})
    write_lines(CANDIDATES, candidates)
    print(f"{len(decisions.get('questions', {}))} références et {len(decisions.get('passages', {}))} passages mis à jour")


if __name__ == "__main__":
    os.environ.setdefault("PGCONNECT_TIMEOUT", "5")
    if sys.argv[1:2] == ["paquet"]:
        paquet()
    elif sys.argv[1:2] == ["appliquer"] and len(sys.argv) == 3:
        appliquer(sys.argv[2])
    else:
        sys.exit(__doc__)
