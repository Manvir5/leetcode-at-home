"""Tests for the pure pieces outside recall: filters, math display, reply
parsing, ranking, and the crash-safe setup."""

import numpy as np
import pytest

from tutor import db, first_run, hints, render, search
from tutor.cli import normalize_id


@pytest.fixture
def conn():
    conn = db.connect(":memory:")
    db.create_tables(conn)
    conn.executemany(
        "INSERT INTO problems (id, title, rating) VALUES (?, ?, ?)",
        [("1/A", "Easy", 800), ("1/B", "Medium", 1500), ("1/C", "Hard", 2400), ("1/D", "Unrated", None)],
    )
    conn.executemany(
        "INSERT INTO problem_tags VALUES (?, ?)",
        [("1/A", "math"), ("1/B", "math"), ("1/B", "dp"), ("1/C", "dp"), ("1/D", "math")],
    )
    return conn


def ids(rows):
    return [row["id"] for row in rows]


# --- filters ----------------------------------------------------------------

def test_no_filter_returns_everything_including_unrated(conn):
    assert ids(db.find_problems(conn)) == ["1/A", "1/B", "1/C", "1/D"]


def test_query_filter_matches_id_or_title(conn):
    assert ids(db.find_problems(conn, query="med")) == ["1/B"]
    assert ids(db.find_problems(conn, query="1/c")) == ["1/C"]


def test_rating_range_is_inclusive_and_drops_unrated(conn):
    assert ids(db.find_problems(conn, 800, 1500)) == ["1/A", "1/B"]


def test_rating_and_tag_combine(conn):
    assert ids(db.find_problems(conn, 1000, 3000, "dp")) == ["1/B", "1/C"]
    assert ids(db.find_problems(conn, tag="math", max_rating=900)) == ["1/A"]


def test_tag_value_cannot_change_the_query(conn):
    assert db.find_problems(conn, tag="math' OR '1'='1") == []


# --- math display -----------------------------------------------------------

def test_math_markers_and_common_commands():
    assert render.render_math(r"$$$1 \le n \le 10^{5}$$$") == "1 ≤ n ≤ 10^5"
    assert render.render_math(r"if $$$a\neq b$$$ then") == "if a ≠ b then"
    assert render.render_math(r"$$$\frac{a}{b}$$$ and $$$a_{i}$$$") == "(a)/(b) and a_i"


def test_short_command_does_not_eat_a_longer_one():
    # \le must not match inside \left or \leq
    assert render.render_math(r"$$$\left(x \leq y\right)$$$") == "(x ≤ y)"


def test_unknown_command_and_plain_text_are_left_alone():
    assert render.render_math(r"$$$\mathcal{O}(n)$$$") == r"\mathcal{O}(n)"
    assert render.render_math("costs $5") == "costs $5"
    assert render.render_math("costs $5 and $10") == "costs $5 and $10"
    assert render.render_math(None) == ""


def test_inline_llm_math_and_braced_base_power():
    assert render.render_math(r"Takes $O(n \log n)$ and $k$ coins.") == "Takes O(n log n) and k coins."
    assert render.render_math(r"$$$2 \cdot {10}^5$$$") == "2 · 10^5"


# --- reply parsing ----------------------------------------------------------

def test_concept_line_is_split_off():
    hint, concept = hints.split_reply("Think about neighbours.\n\nCONCEPT: two pointers")
    assert (hint, concept) == ("Think about neighbours.", "two pointers")


def test_decorated_concept_line_is_still_found():
    assert hints.split_reply("Hint.\n**Concept:** prefix sums.")[1] == "prefix sums"


def test_missing_concept_line_gives_empty_concept():
    assert hints.split_reply("Just a hint.") == ("Just a hint.", "")


def test_long_text_is_cut_and_marked():
    cut = hints.shorten("x" * 50, 10)
    assert cut.startswith("x" * 10 + "\n") and "cut here" in cut
    assert hints.shorten("short", 10) == "short"


# --- ranking ----------------------------------------------------------------

VECTORS = np.array([[1.0, 0.0], [0.8, 0.6], [0.0, 1.0]], dtype=np.float32)
IDS = ["1/A", "1/B", "1/C"]


def test_matches_come_back_best_first():
    result = search.top_matches(VECTORS, IDS, np.array([1.0, 0.0]), 2)
    assert [problem_id for problem_id, score in result] == ["1/A", "1/B"]


def test_filter_applies_before_the_cut():
    # The best two are filtered out. The third must still be returned.
    result = search.top_matches(VECTORS, IDS, np.array([1.0, 0.0]), 2, allowed={"1/C"})
    assert [problem_id for problem_id, score in result] == ["1/C"]


# --- setup and ids ----------------------------------------------------------

def test_unfinished_database_is_not_ready(tmp_path):
    path = tmp_path / "tutor.db"
    assert not first_run.is_ready(path)

    conn = db.connect(path)
    db.create_tables(conn)  # tables exist, but the marker was never written
    conn.commit()
    conn.close()
    assert not first_run.is_ready(path)

    conn = db.connect(path)
    db.set_meta(conn, "setup_complete", "1")
    conn.commit()
    conn.close()
    assert first_run.is_ready(path)


def test_problem_id_is_normalized():
    assert normalize_id("2063a") == "2063/A"
    assert normalize_id(" 2063/A ") == "2063/A"
    assert normalize_id("1723gp1") == "1723/GP1"


def test_prune_blank_problems_keeps_vectors_in_sync(tmp_path):
    db_path = tmp_path / "tutor.db"
    vec_path = tmp_path / "vectors.npy"
    info_path = tmp_path / "vectors.json"

    conn = db.connect(db_path)
    db.create_tables(conn)
    conn.executemany(
        "INSERT INTO problems (id, title, description) VALUES (?, ?, ?)",
        [
            ("1/A", "Good", "Real statement"),
            ("1/B", "Blank", None),
            ("1/C", "BlankWithHint", "   "),
        ],
    )
    conn.executemany(
        "INSERT INTO problem_tags VALUES (?, ?)",
        [("1/A", "math"), ("1/B", "*special"), ("1/C", "*special")],
    )
    db.add_hint(conn, "1/C", "2026-12-10T00:00:00", "tried", "nudge", "hint", "concept")
    conn.commit()
    conn.close()

    np.save(vec_path, np.array([[1.0, 0.0], [0.0, 1.0], [0.5, 0.5]], dtype=np.float32))
    info_path.write_text('{"model": "test", "ids": ["1/A", "1/B", "1/C"]}')

    removed = first_run.prune_blank_problems(db_path, vec_path, info_path)
    assert removed == 1

    conn = db.connect(db_path)
    remaining = [r["id"] for r in conn.execute("SELECT id FROM problems ORDER BY id")]
    conn.close()
    assert remaining == ["1/A", "1/C"]

    import json
    info = json.loads(info_path.read_text())
    assert info["ids"] == ["1/A", "1/C"]
    assert np.load(vec_path).shape == (2, 2)
