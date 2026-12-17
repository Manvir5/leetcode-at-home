"""The date logic for reviews. This is the test PLAN.md Stage 3 asks for."""

from datetime import date

import pytest

from tutor import db, recall


def test_remembered_moves_up_one_step():
    assert recall.next_step(0, "remembered") == 1
    assert recall.next_step(3, "remembered") == 4


def test_remembered_stays_on_the_top_step():
    assert recall.next_step(4, "remembered") == 4


def test_vague_repeats_the_step():
    assert recall.next_step(2, "vague") == 2


def test_forgot_goes_back_to_the_first_step():
    assert recall.next_step(3, "forgot") == 0


def test_unknown_rating_is_an_error():
    with pytest.raises(ValueError):
        recall.next_step(0, "stuck")


def test_review_date_uses_the_interval_of_the_step():
    today = date(2026, 11, 17)
    days = [(recall.review_date(today, step) - today).days for step in range(5)]
    assert days == [1, 3, 7, 14, 30]


def test_review_date_crosses_month_and_year_ends():
    assert recall.review_date(date(2026, 12, 31), 0) == date(2027, 1, 1)


@pytest.fixture
def conn():
    """A throwaway database in memory with one problem in it."""
    conn = db.connect(":memory:")
    db.create_tables(conn)
    conn.execute("INSERT INTO problems (id, title) VALUES ('1/A', 'Test problem')")
    return conn


def test_a_hint_schedules_a_review_for_tomorrow(conn):
    today = date(2026, 11, 17)
    recall.schedule_after_hint(conn, "1/A", "binary search", today)

    assert recall.due(conn, today) == []
    due_tomorrow = recall.due(conn, date(2026, 11, 18))
    assert [row["problem_id"] for row in due_tomorrow] == ["1/A"]


def test_rating_a_review_saves_the_new_step_and_date(conn):
    today = date(2026, 11, 17)
    recall.schedule_after_hint(conn, "1/A", "binary search", today)

    recall.apply_rating(conn, db.get_review(conn, "1/A"), "remembered", today)
    review = db.get_review(conn, "1/A")
    assert (review["interval_step"], review["next_review"]) == (1, "2026-11-20")

    recall.apply_rating(conn, review, "forgot", today)
    review = db.get_review(conn, "1/A")
    assert (review["interval_step"], review["next_review"]) == (0, "2026-11-18")


def test_a_new_hint_resets_the_review_to_the_first_step(conn):
    today = date(2026, 11, 17)
    recall.schedule_after_hint(conn, "1/A", "binary search", today)
    recall.apply_rating(conn, db.get_review(conn, "1/A"), "remembered", today)

    recall.schedule_after_hint(conn, "1/A", "binary search on the answer", today)
    review = db.get_review(conn, "1/A")
    assert review["interval_step"] == 0
    assert review["concept"] == "binary search on the answer"
