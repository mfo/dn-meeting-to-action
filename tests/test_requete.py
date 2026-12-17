"""The cage lets one read-only query through, and the loop never makes up a number."""
from datetime import date

import pytest

from meeting_bot.assistant import log, requete
from meeting_bot.assistant.requete import Refused, cage, interroger, reduce


@pytest.mark.parametrize(
    "sql, reason",
    [
        ("DELETE FROM dossiers", "seul un SELECT"),
        ("UPDATE dossiers SET state = 'accepte'", "seul un SELECT"),
        ("SELECT 1; DROP TABLE dossiers", "une seule instruction"),
        ("SELECT 1; SELECT 2", "une seule instruction"),
        ("WITH gone AS (DELETE FROM dossiers RETURNING id) SELECT count(*) FROM gone", "mot interdit : DELETE"),
        ("WITH x AS (UPDATE procedures SET hidden_at = now() RETURNING id) SELECT 1", "mot interdit : UPDATE"),
        ("SELECT pg_sleep(60)", "mot interdit : pg_sleep"),
        ("SELECT count(*) FROM dossiers WHERE pg_sleep_for('1 minute') IS NULL", "mot interdit"),
        ("SELECT id INTO copie FROM dossiers", "mot interdit : INTO"),
        ("SELECT id FROM dossiers FOR UPDATE", "mot interdit : UPDATE"),
        ("SELECT set_config('default_transaction_read_only', 'off', false)", "mot interdit : set_config"),
        ("SELECT email FROM users", "colonne interdite : email"),
        ("SELECT count(DISTINCT u.email) FROM users u", "colonne interdite : email"),
        ("SELECT value AS v FROM champs LIMIT 5", "colonne interdite : value"),
        ("SELECT nom, prenom FROM individuals", "colonne interdite : nom"),
        ("SELECT api_entreprise_token FROM procedures", "colonne interdite : api_entreprise_token"),
        ("SELECT gender, count(*) FROM france_connect_informations GROUP BY 1", "colonne interdite : gender"),
        ("SELECT stored_ips FROM api_tokens", "colonne interdite : stored_ips"),
        ("SELECT other_contact_info FROM services", "colonne interdite : other_contact_info"),
        ("SELECT count(*) FROM procedures WHERE api_particulier_token IS NOT NULL", "colonne interdite : api_particulier_token"),
        ("SELECT notification_email FROM procedures", "colonne interdite : notification_email"),
        ("SELECT encrypted_password FROM users", "colonne interdite : encrypted_password"),
        ("", "requête vide"),
        ("SELECT 1 -- ; DROP TABLE dossiers\n; DELETE FROM dossiers", "une seule instruction"),
    ],
)
def test_the_cage_refuses_what_is_not_one_harmless_read(sql, reason):
    with pytest.raises(Refused, match=reason):
        cage(sql)


def test_the_cage_lets_one_read_through_with_a_row_limit():
    caged = cage("```sql\nWITH d AS (SELECT id FROM dossiers) SELECT count(*) AS deposes FROM d;\n```")
    assert caged.startswith("SELECT * FROM (\nWITH d AS") and caged.endswith(f"LIMIT {requete.ROW_LIMIT}")
    assert ";" not in caged
    assert cage("select count(*) from dossiers -- les déposés").endswith(f"LIMIT {requete.ROW_LIMIT}")
    assert cage("SELECT count(*) FROM types_de_champ WHERE type_champ = 'email'")  # a value in a literal is no column


def test_a_result_that_names_people_is_withheld_and_a_big_one_is_cut():
    assert reduce([["mail"], ["a@exemple.fr"]]) == {"count": 1, "header": [], "rows": [], "withheld": "résultat retenu : données personnelles"}
    big = reduce([["n"]] + [[str(i)] for i in range(50)])
    assert big["count"] == 50 and len(big["rows"]) == requete.SHOWN_ROWS


class Script:
    """The model, answering the loop's turns in order. Keeps what it was asked."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def call(self, node, setting, user, schema):
        assert node == "interroger" and schema == requete.ANSWER_SCHEMA
        self.asked.append(user)
        outil, argument = self.answers.pop(0)
        return {"outil": outil, "argument": argument}, 1.0, len(self.asked)


class Base:
    def __init__(self, *results):
        self.results, self.ran = list(results), []

    def run(self, sql):
        self.ran.append(sql)
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def columns(self, table):
        return ["id (bigint)", "state (character varying)"]


SETTING = requete.QuerySetting(name="essai", prompt="interroger-v1", model="m", think=False)
TODAY = date(2026, 3, 13)


def port(events, recorded=()):
    return log.Port(lambda kind, **data: events.append({"type": kind, **data}), recorded)


def test_an_error_goes_back_to_the_model_which_corrects_its_query():
    model = Script(("sql", "SELECT count(*) FROM dosiers"), ("sql", "SELECT count(*) AS n FROM dossiers"))
    base = Base(requete.DatabaseError('relation "dosiers" does not exist'), {"count": 1, "header": ["n"], "rows": [["42"]]})
    events = []
    answer = interroger("Combien de dossiers ?", "", calls=model, setting=SETTING, port=port(events), db=base, today=TODAY)
    assert answer.etat == "chiffre" and answer.result["rows"] == [["42"]] and answer.calls == 2
    assert 'relation "dosiers" does not exist' in model.asked[1] and "vendredi 13 mars 2026" in model.asked[0]
    assert [e.get("error") for e in events] == ['relation "dosiers" does not exist', None]  # both are in the log


def test_a_refused_query_never_reaches_the_base():
    model = Script(("sql", "DELETE FROM dossiers"), ("sql", "SELECT 1 AS n"))
    base = Base({"count": 1, "header": ["n"], "rows": [["1"]]})
    answer = interroger("?", "", calls=model, setting=SETTING, port=port([]), db=base, today=TODAY)
    assert len(base.ran) == 1 and "seul un SELECT" in model.asked[1] and answer.etat == "chiffre"


def test_the_model_may_ask_for_a_table_or_say_what_is_missing():
    model = Script(("schema", "dossier_corrections"), ("a_preciser", "quelle démarche ?"))
    answer = interroger("Et depuis lundi ?", "", calls=model, setting=SETTING, port=port([]), db=Base(), today=TODAY)
    assert answer.etat == "a_preciser" and answer.raison == "quelle démarche ?"
    assert "schema(dossier_corrections)" in model.asked[1] and "state (character varying)" in model.asked[1]


def test_no_number_is_made_up_when_every_query_fails_or_no_base_is_there():
    model = Script(*[("sql", f"SELECT {i} AS n WHERE false") for i in range(3)])
    empty = {"count": 0, "header": ["n"], "rows": []}
    answer = interroger("?", "", calls=model, setting=SETTING, port=port([]), db=Base(empty, empty, empty), today=TODAY)
    assert answer.etat == "sans_reponse" and not answer.result and answer.calls == 3
    assert "Résultat vide" in model.asked[1]
    assert interroger("?", "", calls=Script(), setting=SETTING, port=port([]), db=None).etat == "sans_reponse"


def test_a_replay_serves_the_recorded_result_and_never_asks_the_base():
    events = []
    first = Script(("sql", "SELECT 7 AS n"))
    interroger("?", "", calls=first, setting=SETTING, port=port(events), db=Base({"count": 1, "header": ["n"], "rows": [["7"]]}), today=TODAY)
    replay = port([], recorded=events)
    replay.replaying = True
    answer = interroger("?", "", calls=Script(("sql", "SELECT 7 AS n")), setting=SETTING, port=replay, db=Base(), today=TODAY)
    assert answer.result["rows"] == [["7"]]
    with pytest.raises(log.Blocked):  # another query, never run in the log: refused, not sent to the base
        interroger("?", "", calls=Script(("sql", "SELECT 8 AS n")), setting=SETTING, port=replay, db=Base(), today=TODAY)


def test_the_periods_are_computed_by_the_code():
    text = requete.dates(date(2026, 3, 13), date(2026, 3, 12))
    assert "du lundi 2 mars 2026 0 h au lundi 9 mars 2026 0 h" in text
    assert "« le mois dernier » : février 2026" in text and "jeudi 12 mars 2026 au soir" in text
    assert "décembre 2025" in requete.dates(date(2026, 1, 5))


def test_a_number_is_said_in_one_line_and_never_made_up():
    answer = {"etat": "chiffre", "result": {"count": 1, "header": ["decisions", "part_acceptes"], "rows": [["86226", "81.6"]]}}
    assert requete.sentence(answer) == "86\u202f226 decisions · 81,6 part acceptes"
    assert requete.sentence({"etat": "sans_reponse", "raison": "aucune base joignable"}) == "pas de réponse : aucune base joignable"
    assert requete.sentence({"etat": "chiffre", "result": {"count": 1, "withheld": "résultat retenu : données personnelles"}}) == "résultat retenu : données personnelles"
    assert requete.sentence(None) == "recherche en cours"


def test_a_psql_failure_tells_the_error_and_the_hint_not_the_caret():
    stderr = (
        "psql:<stdin>:3: ERROR:  recursive reference to query \"noeuds\" must not appear within its non-recursive term\n"
        "LINE 18:   FROM noeuds\n"
        "                ^\n"
        "HINT:  Use WITH RECURSIVE, or re-order the WITH items to remove forward references.\n"
    )
    message = requete.psql_error(stderr)
    assert message.startswith("ERROR:  recursive reference")
    assert message.endswith("remove forward references.")
    assert "^" not in message


def test_an_unknown_psql_failure_keeps_its_last_line():
    assert requete.psql_error("could not connect\n") == "could not connect"


def test_a_query_past_the_copy_says_its_number_is_short():
    end, today = date(2026, 12, 15), date(2026, 12, 17)
    inside = "SELECT count(*) FROM dossiers WHERE depose_at >= '2026-12-07 00:00' AND depose_at < '2026-12-14 00:00'"
    up_to_the_end = "SELECT count(*) FROM dossiers WHERE depose_at < '2026-12-16 00:00'"
    past = "SELECT count(*) FROM dossiers WHERE depose_at >= '2026-12-14 00:00' AND depose_at < '2026-12-21 00:00'"
    assert requete.beyond_copy(inside, end, today) == "" and requete.beyond_copy(up_to_the_end, end, today) == ""
    assert requete.beyond_copy(past, end, today).startswith("La copie s'arrête au mardi 15 décembre 2026")
    assert requete.beyond_copy("SELECT count(*) FROM dossiers WHERE depose_at > now() - interval '7 days'", end, today)
    assert requete.beyond_copy(past, None, today) == ""
