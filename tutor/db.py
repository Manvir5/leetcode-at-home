"""The SQLite database: table definitions and every query the program runs.

All values go into SQL through `?` placeholders. The SQL text itself is only
ever built from fixed pieces written in this file.
"""

import sqlite3

SCHEMA = """
CREATE TABLE problems (
    id                 TEXT PRIMARY KEY,   -- for example "2063/A"
    contest_id         TEXT,
    problem_index      TEXT,               -- the letter, for example "A"
    title              TEXT,
    contest_name       TEXT,
    contest_year       INTEGER,
    rating             INTEGER,            -- can be empty
    description        TEXT,               -- can be empty
    input_format       TEXT,
    output_format      TEXT,
    interaction_format TEXT,
    note               TEXT,
    examples           TEXT,               -- JSON list of {"input", "output"}
    editorial          TEXT,               -- can be empty
    time_limit         REAL,
    memory_limit       REAL
);
CREATE INDEX idx_problems_rating ON problems (rating);

CREATE TABLE problem_tags (
    problem_id TEXT NOT NULL REFERENCES problems (id),
    tag        TEXT NOT NULL,
    PRIMARY KEY (problem_id, tag)
);
CREATE INDEX idx_problem_tags_tag ON problem_tags (tag);

-- One row at most. The CHECK makes a second row impossible.
CREATE TABLE profile (
    id                 INTEGER PRIMARY KEY CHECK (id = 1),
    goal               TEXT,
    level              TEXT,
    language           TEXT,
    default_hint_level TEXT
);

-- History: one row for every hint ever given. Never updated.
CREATE TABLE hint_log (
    id           INTEGER PRIMARY KEY,
    problem_id   TEXT NOT NULL REFERENCES problems (id),
    created_at   TEXT NOT NULL,
    attempt_text TEXT,
    hint_level   TEXT,
    hint_text    TEXT,
    concept      TEXT
);

-- Schedule: one row per problem that has had a hint.
CREATE TABLE reviews (
    problem_id    TEXT PRIMARY KEY REFERENCES problems (id),
    concept       TEXT,
    interval_step INTEGER NOT NULL,
    next_review   TEXT NOT NULL,           -- a date, "2026-11-17"
    last_rating   TEXT
);

CREATE TABLE meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


def connect(path):
    """Open the database file. Rows come back so columns can be read by name."""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def create_tables(conn):
    conn.executescript(SCHEMA)


# --- meta -----------------------------------------------------------------

def get_meta(conn, key):
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_meta(conn, key, value):
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))


# --- problems -------------------------------------------------------------

def find_problems(conn, min_rating=None, max_rating=None, tag=None, query=None):
    """Return id, title and rating of every problem that passes the filters.

    A filter left as None is not applied. Once a rating limit is given,
    problems without a rating are left out, because an empty rating is
    neither inside nor outside a range. Rated problems sort ahead of unrated
    ones.
    """
    sql = "SELECT p.id, p.title, p.rating FROM problems p"
    conditions = []
    values = []
    if tag is not None:
        sql += " JOIN problem_tags t ON t.problem_id = p.id"
        conditions.append("t.tag = ?")
        values.append(tag)
    if min_rating is not None:
        conditions.append("p.rating >= ?")
        values.append(min_rating)
    if max_rating is not None:
        conditions.append("p.rating <= ?")
        values.append(max_rating)
    if query:
        like = f"%{query.strip()}%"
        conditions.append("(LOWER(p.id) LIKE LOWER(?) OR LOWER(p.title) LIKE LOWER(?))")
        values.extend([like, like])
    if conditions:
        sql += " WHERE " + " AND ".join(conditions)
    sql += " ORDER BY p.rating IS NULL, p.rating, p.contest_year DESC, p.id"
    return conn.execute(sql, values).fetchall()


def get_problem(conn, problem_id):
    return conn.execute("SELECT * FROM problems WHERE id = ?", (problem_id,)).fetchone()


def get_tags(conn, problem_id):
    rows = conn.execute(
        "SELECT tag FROM problem_tags WHERE problem_id = ? ORDER BY tag", (problem_id,)
    )
    return [row["tag"] for row in rows]


def all_tags(conn):
    """Every tag with how many problems carry it, most common first."""
    return conn.execute(
        "SELECT tag, COUNT(*) AS problems FROM problem_tags GROUP BY tag ORDER BY problems DESC"
    ).fetchall()


# --- profile --------------------------------------------------------------

def get_profile(conn):
    return conn.execute("SELECT * FROM profile WHERE id = 1").fetchone()


def save_profile(conn, goal, level, language, default_hint_level):
    with conn:  # "with conn" saves the change, or undoes it if an error happens
        conn.execute(
            "INSERT OR REPLACE INTO profile (id, goal, level, language, default_hint_level)"
            " VALUES (1, ?, ?, ?, ?)",
            (goal, level, language, default_hint_level),
        )


# --- hint log -------------------------------------------------------------

def add_hint(conn, problem_id, created_at, attempt_text, hint_level, hint_text, concept):
    conn.execute(
        "INSERT INTO hint_log (problem_id, created_at, attempt_text, hint_level, hint_text, concept)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (problem_id, created_at, attempt_text, hint_level, hint_text, concept),
    )


def hints_for(conn, problem_id):
    """Every logged hint for one problem, oldest first."""
    return conn.execute(
        "SELECT * FROM hint_log WHERE problem_id = ? ORDER BY id", (problem_id,)
    ).fetchall()


def hinted_problems(conn):
    """Each problem that has had a hint, with the concept from its latest hint."""
    return conn.execute(
        "SELECT h.problem_id, p.title, h.concept FROM hint_log h"
        " JOIN problems p ON p.id = h.problem_id"
        " WHERE h.id IN (SELECT MAX(id) FROM hint_log GROUP BY problem_id)"
    ).fetchall()


# --- reviews --------------------------------------------------------------

def get_review(conn, problem_id):
    return conn.execute("SELECT * FROM reviews WHERE problem_id = ?", (problem_id,)).fetchone()


def save_review(conn, problem_id, concept, interval_step, next_review, last_rating):
    conn.execute(
        "INSERT OR REPLACE INTO reviews (problem_id, concept, interval_step, next_review, last_rating)"
        " VALUES (?, ?, ?, ?, ?)",
        (problem_id, concept, interval_step, next_review, last_rating),
    )


def due_reviews(conn, today):
    """Reviews whose date is today or earlier, oldest first. `today` is "YYYY-MM-DD"."""
    return conn.execute(
        "SELECT r.*, p.title FROM reviews r JOIN problems p ON p.id = r.problem_id"
        " WHERE r.next_review <= ? ORDER BY r.next_review, r.problem_id",
        (today,),
    ).fetchall()
