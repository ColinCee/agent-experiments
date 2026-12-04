"""Counting: reads the transcripts and the user's measures into the experiments file (docs/architecture.md#counting)."""

from importlib.resources import files
from pathlib import Path

import duckdb

# The tables counting never rebuilds, run against whichever database is in use.
SCHEMA = """
CREATE TABLE IF NOT EXISTS looks (
  trial VARCHAR, started VARCHAR, measure VARCHAR, look INTEGER, "day" VARCHAR, tasks_off INTEGER, tasks_on INTEGER,
  rate_off DOUBLE, rate_on DOUBLE, "drop" DOUBLE, low DOUBLE, high DOUBLE, p DOUBLE, verdict VARCHAR,
  PRIMARY KEY (trial, started, measure, look));
CREATE TABLE IF NOT EXISTS verdicts (
  trial VARCHAR, started VARCHAR, measure VARCHAR, "day" VARCHAR, source VARCHAR, tasks_before INTEGER,
  tasks_after INTEGER, rate_before DOUBLE, rate_after DOUBLE, change DOUBLE, low DOUBLE, high DOUBLE, verdict VARCHAR,
  PRIMARY KEY (trial, started, measure));
CREATE TABLE IF NOT EXISTS replays (
  folder VARCHAR PRIMARY KEY, measure VARCHAR, "day" VARCHAR, in_force VARCHAR, moments INTEGER, paired INTEGER,
  sessions INTEGER, rate_old DOUBLE, rate_new DOUBLE, "drop" DOUBLE, low DOUBLE, high DOUBLE, p DOUBLE,
  real_rate DOUBLE, replay_rate DOUBLE, verdict VARCHAR);
CREATE TABLE IF NOT EXISTS sizes (
  n INTEGER, "commit" VARCHAR, "day" VARCHAR, pattern VARCHAR, file VARCHAR, words INTEGER, added INTEGER,
  deleted INTEGER);
"""


def read_measures(measures: Path) -> str:
    """The measures file's text; exits naming its lines if it holds a control character."""
    text = measures.read_text(encoding="utf-8")
    # A shell heredoc can turn a regex's \b into a backspace, and the measure then never matches.
    lines = enumerate(text.split("\n"), 1)
    if bad := [str(n) for n, line in lines if any(c < " " and c not in "\t\r" for c in line)]:
        raise SystemExit(
            f"{measures} holds control characters on lines {', '.join(bad)}: a regex escape was likely mangled"
        )
    return text


def count(transcripts: str, measures: Path, db: Path) -> None:
    """Rebuilds the sessions, stamps, chances, names, changes, skill measures and rule measures tables in `db` from a glob of transcripts and a measures file."""
    text = read_measures(measures)
    con = duckdb.connect()
    con.execute("SET VARIABLE transcripts = ?", [transcripts.replace("\\", "/")])
    con.execute(files(__package__).joinpath("sessions.sql").read_text(encoding="utf-8"))
    con.execute(text)
    con.execute("CREATE TEMP TABLE IF NOT EXISTS measure_names (measure VARCHAR, name VARCHAR)")
    con.execute('CREATE TEMP TABLE IF NOT EXISTS changes (measure VARCHAR, "day" VARCHAR, what VARCHAR)')
    con.execute("CREATE TEMP TABLE IF NOT EXISTS skill_measures (measure VARCHAR, skill VARCHAR)")
    con.execute("CREATE TEMP TABLE IF NOT EXISTS rule_measures (measure VARCHAR, phrase VARCHAR)")
    db.parent.mkdir(parents=True, exist_ok=True)
    # The temp tables share the stored tables' names, so the file is attached under its own name.
    con.execute(f"ATTACH '{str(db).replace("'", "''")}' AS store")
    con.execute("USE store")
    con.execute(SCHEMA)
    con.execute("USE memory")
    con.execute("BEGIN")
    con.execute("""
        CREATE OR REPLACE TABLE store.sessions AS
        SELECT s AS session, * EXCLUDE (s) FROM temp.sessions ORDER BY "day", session;
        CREATE OR REPLACE TABLE store.stamps AS SELECT s AS session, ts, stamp FROM temp.stamps ORDER BY session, ts;
        CREATE OR REPLACE TABLE store.chances AS
        SELECT measure, s AS session, "day", ts, uuid, miss FROM temp.chances ORDER BY measure, "day", session, ts;
        CREATE OR REPLACE TABLE store.measure_names AS SELECT measure, name FROM temp.measure_names;
        CREATE OR REPLACE TABLE store.changes AS SELECT measure, "day"::VARCHAR AS "day", what FROM temp.changes;
        CREATE OR REPLACE TABLE store.skill_measures AS SELECT measure, skill FROM temp.skill_measures;
        CREATE OR REPLACE TABLE store.rule_measures AS SELECT measure, phrase FROM temp.rule_measures;
    """)
    con.execute("COMMIT")
    con.close()
