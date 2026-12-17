"""Ask the database: the cage that lets one read-only query through, and the bounded loop where the
local model writes it.

The model never reaches the database itself: it proposes a query, the cage decides, and the query
runs in a read-only transaction with a timeout, through `Port.call("base_dev", …)`, so that a replay
serves the recorded result instead of asking the base again. Never a production database.
"""
import csv
import io
import json
import re
import subprocess
import time
from dataclasses import dataclass, field
from datetime import date, timedelta

from .. import config
from .settings import GRAPH_DIR

FORBIDDEN = re.compile(
    r"\b(insert|update|delete|merge|drop|alter|create|truncate|grant|revoke|copy|vacuum|analyze|cluster|"
    r"reindex|lock|into|call|do|execute|prepare|listen|notify|refresh|comment|security|set_config|"
    r"pg_sleep\w*|pg_terminate_backend|pg_cancel_backend|pg_read_file|pg_read_binary_file|pg_ls_dir|"
    r"pg_stat_file|pg_advisory\w*|lo_\w+|dblink\w*|nextval|setval|txid_\w+|query_to_xml\w*)\b",
    re.IGNORECASE,
)
# what names or reaches a person, or opens a door: never asked for, never shown, even counted under another name.
# A name is cut at its underscores and each part is checked: api_entreprise_token is a token, notification_email an e-mail
PERSONAL_PARTS = {
    "email", "mail", "nom", "prenom", "name", "adresse", "address", "telephone", "phone", "siret", "siren", "nir", "iban",
    "birthdate", "birthday", "naissance", "ip", "value", "data", "token", "password", "secret", "encrypted", "key", "otp",
    # what still points at a person once the name is gone: sex, place of birth, addresses, logins, free contact text
    "gender", "birthplace", "birthcountry", "ips", "networks", "particulier", "login", "contact",
}
IDENTIFIER = re.compile(r"[a-z_][a-z0-9_]*", re.IGNORECASE)


def personal_word(sql):
    """The first identifier of a query, or column name, that names a person or a secret; None if there is none."""
    for word in IDENTIFIER.findall(re.sub(r"'[^']*'", "''", sql)):  # a word inside a string literal is no column
        if PERSONAL_PARTS & set(word.lower().split("_")):
            return word
    return None


ROW_LIMIT = 200  # the most rows a query may return
SHOWN_ROWS = 10  # the most rows that go back into the prompt, and onto the card
MAX_CALLS = 6


class Refused(ValueError):
    """The cage would not let the query through: the reason goes back to the model."""


class DatabaseError(RuntimeError):
    """The database answered with an error, or could not be reached."""


def strip_comments(sql):
    return re.sub(r"/\*.*?\*/", " ", re.sub(r"--[^\n]*", " ", sql), flags=re.S)


def cage(sql):
    """The one read-only query the model meant, with a row limit, or Refused with the reason."""
    sql = re.sub(r"```(?:sql)?", "", sql)
    sql = strip_comments(sql).strip().rstrip(";").strip()
    if not sql:
        raise Refused("requête vide")
    if ";" in sql:
        raise Refused("une seule instruction est permise")
    if not re.match(r"(?is)^(select|with)\b", sql):
        raise Refused("seul un SELECT est permis")
    found = FORBIDDEN.search(sql)
    if found:
        raise Refused(f"mot interdit : {found.group(0)}")
    found = personal_word(sql)
    if found:
        raise Refused(f"colonne interdite : {found} (données personnelles ou secret)")
    return f"SELECT * FROM (\n{sql}\n) AS resultat LIMIT {ROW_LIMIT}"


def personal(header):
    """The result columns that would name or reach a person, whatever the query called them."""
    return [name for name in header if personal_word(name.replace(" ", "_"))]


def reduce(rows):
    """What a result may carry into the prompt, the log and the card: its size, its header, its first rows."""
    header, body = (rows[0], rows[1:]) if rows else ([], [])
    if personal(header):
        return {"count": len(body), "header": [], "rows": [], "withheld": "résultat retenu : données personnelles"}
    return {"count": len(body), "header": header, "rows": body[:SHOWN_ROWS]}


def psql_error(stderr):
    """What the model needs from a psql failure: the ERROR, DETAIL and HINT lines, not the caret."""
    kept = [re.sub(r"^psql:\S*: ", "", line) for line in stderr.strip().splitlines()]
    kept = [line for line in kept if line.startswith(("ERROR", "DETAIL", "HINT"))]
    return " ".join(kept) or (stderr.strip().splitlines() or ["échec de psql"])[-1]


@dataclass
class Database:
    """A libpq connection string, reached with psql. Every query runs in a READ ONLY transaction,
    with a timeout, after an EXPLAIN that refuses one too costly."""

    url: str
    timeout_s: int = 10
    max_cost: float = 1e10

    def psql(self, sql):
        script = f"BEGIN READ ONLY;\nSET LOCAL statement_timeout = '{self.timeout_s}s';\n{sql};\nROLLBACK;\n"
        try:
            done = subprocess.run(["psql", self.url, "-X", "-q", "--csv", "-v", "ON_ERROR_STOP=1"],
                                  input=script, capture_output=True, text=True, timeout=self.timeout_s + 20)  # fmt: skip
        except (OSError, subprocess.TimeoutExpired) as error:
            raise DatabaseError(f"base injoignable : {error}") from error
        if done.returncode:
            raise DatabaseError(psql_error(done.stderr))
        return list(csv.reader(io.StringIO(done.stdout)))

    def cost(self, sql):
        rows = self.psql(f"EXPLAIN (FORMAT JSON) {sql}")
        return json.loads(rows[1][0])[0]["Plan"]["Total Cost"]

    def run(self, sql):
        """The reduced result of a caged query, and how long it took."""
        cost = self.cost(sql)
        if cost > self.max_cost:
            raise Refused(f"requête trop lourde : coût estimé {cost:.0f}, au-delà de {self.max_cost:.0f}")
        started = time.monotonic()
        rows = self.psql(sql)
        return {**reduce(rows), "db_s": round(time.monotonic() - started, 2)}

    def columns(self, table):
        """The columns of one table, without those that name or reach a person."""
        if not re.fullmatch(r"[a-z_][a-z0-9_]*", table):
            raise Refused(f"nom de table invalide : {table}")
        rows = self.psql(
            "SELECT column_name, data_type FROM information_schema.columns "
            f"WHERE table_schema = 'public' AND table_name = '{table}' ORDER BY ordinal_position"
        )
        kept = [f"{name} ({kind})" for name, kind in rows[1:] if not personal_word(name)]
        if not kept:
            raise Refused(f"table inconnue : {table}")
        return kept


@dataclass(frozen=True)
class QuerySetting:
    name: str
    prompt: str
    model: str
    think: bool
    max_calls: int = MAX_CALLS
    max_sql: int = 3  # the queries tried before the card says it found no answer

    def prompt_text(self, name=None):
        return (GRAPH_DIR / "prompts" / f"{name or self.prompt}.md").read_text()


def load_setting(name="requetage-base"):
    values = json.loads((GRAPH_DIR / "settings" / f"{name}.json").read_text())
    return QuerySetting(name=name, **values)


TOOLS = ["schema", "sql", "a_preciser", "hors_base"]
ANSWER_SCHEMA = {
    "type": "object",
    "properties": {"outil": {"type": "string", "enum": TOOLS}, "argument": {"type": "string"}},
    "required": ["outil", "argument"],
}
WEEKDAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]


def spoken(day):
    return f"{WEEKDAYS[day.weekday()]} {day.day} {MONTHS[day.month - 1]} {day.year}"


def dates(today, copy_end=None):
    """The periods a meeting names, computed by the code rather than by the model."""
    monday = today - timedelta(days=today.weekday())
    first = today.replace(day=1)
    last_month = (first - timedelta(days=1)).replace(day=1)
    lines = [
        f"On est le **{spoken(today)}**, heure de Paris.",
        f"- « la semaine dernière » : du {spoken(monday - timedelta(days=7))} 0 h au {spoken(monday)} 0 h ;",
        f"- « cette semaine » : du {spoken(monday)} 0 h à maintenant ;",
        f"- « le mois dernier » : {MONTHS[last_month.month - 1]} {last_month.year} ;",
        "- « depuis plus de N mois » : avant aujourd'hui 0 h (heure de Paris) moins N mois.",
    ]
    if copy_end:
        lines.append(f"La base s'arrête au {spoken(copy_end)} au soir.")
    return "\n".join(lines)


def beyond_copy(sql, copy_end, today):
    """A warning when the query reaches past the last day the copy holds: the number would be short."""
    if not copy_end or not sql:
        return ""
    days = [date.fromisoformat(d) for d in re.findall(r"'(\d{4}-\d{2}-\d{2})", sql)]
    clock = re.search(r"\b(now\s*\(|current_date\b|current_timestamp\b|localtimestamp\b)", sql, re.I)
    if (days and max(days) > copy_end + timedelta(days=1)) or (clock and today > copy_end):
        return f"La copie s'arrête au {spoken(copy_end)} : la période demandée va au-delà, le chiffre est incomplet."
    return ""


@dataclass
class Answer:
    """What the loop found. etat: chiffre, a_preciser, hors_base or sans_reponse."""

    etat: str
    question: str
    sql: str = ""
    result: dict = field(default_factory=dict)
    raison: str = ""
    tries: list = field(default_factory=list)
    calls: int = 0
    seconds: float = 0.0


def numeric(value):
    """A number as French writes it: 21 353, 81,6. Anything else as it is."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return value
    if number.is_integer() and "." not in str(value):
        return f"{int(number):,}".replace(",", "\u202f")
    return f"{number:,}".replace(",", "\u202f").replace(".", ",")


def sentence(answer):
    """The number in one line, as the card leads with it; never one the base did not give."""
    if not answer:
        return "recherche en cours"
    if answer["etat"] == "a_preciser":
        return f"à préciser : {answer['raison']}"
    if answer["etat"] == "hors_base":
        return f"hors de la base : {answer['raison']}"
    if answer["etat"] != "chiffre":
        return f"pas de réponse : {answer['raison']}"
    result = answer["result"]
    if result.get("withheld"):
        return result["withheld"]
    if result["count"] != 1:
        return f"{result['count']} lignes"
    return " · ".join(f"{numeric(value)} {name.replace('_', ' ')}" for name, value in zip(result["header"], result["rows"][0]))


def loop_input(question, contexte, today, copy_end, history):
    parts = [f"## Date\n\n{dates(today, copy_end)}"]
    if contexte:
        parts.append(f"## Contexte de la réunion\n\n{contexte}")
    parts.append(f"## Question\n\n« {question} »")
    if history:
        parts.append("## Ce que tu as déjà essayé\n\n" + "\n\n".join(history))
    parts.append('Réponds en JSON : {"outil": "…", "argument": "…"}.')
    return "\n\n".join(parts)


def interroger(question, contexte, *, calls, setting, port, db, today=None, copy_end=None):
    """The bounded loop: the model looks at a table, writes a query, reads the error and tries again,
    or says what is missing. The first query that passes the cage and returns rows ends it.

    calls: ModelCalls; port: Port; db: Database, or None when no base is reachable."""
    today = today or date.today()
    history, tries, spent = [], [], 0.0
    if db is None:
        return Answer("sans_reponse", question, raison="aucune base joignable")
    for count in range(1, setting.max_calls + 1):
        user = loop_input(question, contexte, today, copy_end, history)
        answer, seconds, _ = calls.call("interroger", setting, user, ANSWER_SCHEMA)
        spent += seconds
        tool, argument = answer["outil"], answer["argument"].strip()
        if tool in ("a_preciser", "hors_base"):
            return Answer(tool, question, raison=argument, tries=tries, calls=count, seconds=round(spent, 1))
        if tool == "schema":
            try:
                columns = port.call("base_dev", ["schema", argument], lambda: db.columns(argument), failures=(Refused, DatabaseError))
                history.append(f"schema({argument}) :\n" + ", ".join(columns))
            except (Refused, DatabaseError) as error:
                history.append(f"schema({argument}) : {error}")
            continue
        try:
            caged = cage(argument)
            result = port.call("base_dev", ["sql", caged], lambda: db.run(caged), failures=(Refused, DatabaseError))
        except (Refused, DatabaseError) as error:
            tries.append({"sql": argument, "error": str(error)})
            history.append(f"```sql\n{argument}\n```\nRefusée ou en échec : {error}. Corrige-la.")
        else:
            tries.append({"sql": argument, "count": result["count"]})
            if result["count"] or result.get("withheld"):
                return Answer("chiffre", question, argument, result, tries=tries, calls=count, seconds=round(spent + result.get("db_s", 0), 1))
            history.append(f"```sql\n{argument}\n```\nRésultat vide. Vérifie les filtres et les valeurs d'état.")
        if len(tries) >= setting.max_sql:
            break
    last = tries[-1] if tries else {}
    return Answer("sans_reponse", question, last.get("sql", ""), raison=last.get("error") or "aucune requête n'a abouti",
                  tries=tries, calls=count, seconds=round(spent, 1))  # fmt: skip
