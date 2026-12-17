"""Tests for the Stage 5 local HTTP API bridge (`tutor/api.py`)."""

import json
import threading

import pytest
import requests

from tutor import api, db, hints, recall, search
from tutor.llm import LLMError


@pytest.fixture
def api_server(tmp_path, monkeypatch):
    db_path = tmp_path / "tutor.db"
    conn = db.connect(db_path)
    db.create_tables(conn)
    conn.executemany(
        "INSERT INTO problems (id, contest_id, problem_index, title, contest_name, contest_year,"
        " rating, description, input_format, output_format, examples, editorial, time_limit, memory_limit)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                "1995/B1", "1995", "B1", "Bouquet (Easy Version)", "Round 961", 2024,
                1100, "Buy max petals with m coins.", "n m", "max petals",
                json.dumps([{"input": "5 10\n1 1 2 2 3", "output": "7"}]),
                "Sort and pair adjacent values.", 1.5, 512.0,
            ),
            (
                "2063/A", "2063", "A", "Minimal Coprime", "Round 1000", 2025,
                800, "Count minimal coprime segments.", "l r", "count",
                json.dumps([{"input": "1 2", "output": "1"}]),
                None, 1.0, 256.0,
            ),
            (
                "2100/Z", "2100", "Z", "Fresh Unrated", "Round 1050", 2025,
                None, "An unrated problem with a real statement.", "n", "ans",
                "[]", None, 2.0, 256.0,
            ),
        ],
    )
    conn.executemany(
        "INSERT INTO problem_tags VALUES (?, ?)",
        [("1995/B1", "greedy"), ("1995/B1", "sortings"), ("2063/A", "math"), ("2100/Z", "math")],
    )
    db.set_meta(conn, "setup_complete", "1")
    conn.commit()
    conn.close()

    # Keep tests isolated from any real local search index or LLM server.
    monkeypatch.setattr(search, "load_index", lambda: None)
    monkeypatch.setattr(api, "_check_llm_reachable", lambda: False)

    server = api.create_server("127.0.0.1", 0, db_path=db_path, log_requests=False)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", db_path
    finally:
        server.shutdown()
        server.server_close()


def test_health_and_tags(api_server):
    base, _ = api_server
    health = requests.get(f"{base}/api/health").json()
    assert health["status"] == "ok"
    assert health["problems"] == 3
    assert health["search_ready"] is False
    assert health["due_reviews"] == 0

    tags = requests.get(f"{base}/api/tags").json()["tags"]
    assert tags[0] == {"tag": "math", "problems": 2}


def test_browse_pagination_filters_and_rated_first(api_server):
    base, _ = api_server
    all_rows = requests.get(f"{base}/api/problems").json()
    assert all_rows["total"] == 3
    assert [p["id"] for p in all_rows["problems"]] == ["2063/A", "1995/B1", "2100/Z"]

    filtered = requests.get(f"{base}/api/problems", params={"min_rating": 1000, "tag": "greedy"}).json()
    assert [p["id"] for p in filtered["problems"]] == ["1995/B1"]

    by_query = requests.get(f"{base}/api/problems", params={"q": "coprime"}).json()
    assert [p["id"] for p in by_query["problems"]] == ["2063/A"]


def test_problem_detail_accepts_compact_and_slash_ids(api_server):
    base, _ = api_server
    res1 = requests.get(f"{base}/api/problems/1995B1")
    res2 = requests.get(f"{base}/api/problems/1995/B1")
    assert res1.status_code == 200 and res2.status_code == 200
    data = res1.json()
    assert data["id"] == "1995/B1"
    assert data["has_editorial"] is True
    assert data["examples"] == [{"input": "5 10\n1 1 2 2 3", "output": "7"}]
    assert data["tags"] == ["greedy", "sortings"]

    missing = requests.get(f"{base}/api/problems/9999A")
    assert missing.status_code == 404


def test_profile_and_hint_flow(api_server, monkeypatch):
    base, _ = api_server
    # Hint without profile fails cleanly with 400.
    no_prof = requests.post(f"{base}/api/problems/1995B1/hint", json={"attempt": "stuck", "level": "nudge"})
    assert no_prof.status_code == 400

    # Save profile.
    saved = requests.put(f"{base}/api/profile", json={
        "goal": "interviews",
        "level": "beginner",
        "language": "Python",
        "default_hint_level": "nudge",
    })
    assert saved.status_code == 200
    assert saved.json()["profile"]["language"] == "Python"

    # Mock LLM reply and request a hint.
    monkeypatch.setattr(hints, "ask_llm", lambda prompt: "Group equal petals first.\n\nCONCEPT: group equal values")
    res = requests.post(f"{base}/api/problems/1995B1/hint", json={"attempt": "nested loops", "level": "nudge"})
    assert res.status_code == 200
    body = res.json()
    assert body["hint"] == "Group equal petals first."
    assert body["concept"] == "group equal values"

    # Past hint now shows up on the problem detail.
    detail = requests.get(f"{base}/api/problems/1995B1").json()
    assert len(detail["past_hints"]) == 1
    assert detail["review"]["concept"] == "group equal values"


def test_hint_llm_error_returns_502(api_server, monkeypatch):
    base, _ = api_server
    requests.put(f"{base}/api/profile", json={
        "goal": "practice", "level": "mid", "language": "Python", "default_hint_level": "nudge",
    })
    def boom(_prompt):
        raise LLMError("Cannot reach server")
    monkeypatch.setattr(hints, "ask_llm", boom)

    res = requests.post(f"{base}/api/problems/1995B1/hint", json={"attempt": "stuck"})
    assert res.status_code == 502
    assert "Cannot reach server" in res.json()["error"]


def test_review_question_feedback_and_rate(api_server, monkeypatch):
    base, db_path = api_server
    # Seed a past hint and a due review directly.
    conn = db.connect(db_path)
    with conn:
        db.add_hint(conn, "1995/B1", "2026-12-01T10:00:00", "nested loop", "nudge", "Group equal values.", "group equal values")
        db.save_review(conn, "1995/B1", "group equal values", 0, "2020-01-01", None)
    conn.close()

    due = requests.get(f"{base}/api/reviews/due").json()["reviews"]
    assert [r["problem_id"] for r in due] == ["1995/B1"]

    seen_prompts = []
    def fake_llm(prompt):
        seen_prompts.append(prompt)
        return "Mock LLM response"
    monkeypatch.setattr(recall, "ask_llm", fake_llm)

    q = requests.post(f"{base}/api/reviews/1995B1/question")
    assert q.status_code == 200 and q.json()["question"] == "Mock LLM response"

    fb = requests.post(f"{base}/api/reviews/1995B1/feedback", json={
        "question": "Why group?", "answer": "Because order does not matter.",
    })
    assert fb.status_code == 200
    # Verify last_hint context was included in the feedback prompt.
    assert "Group equal values." in seen_prompts[-1]

    rated = requests.post(f"{base}/api/reviews/1995B1/rate", json={"rating": "remembered"})
    assert rated.status_code == 200
    assert rated.json()["interval_step"] == 1


def test_search_without_index_returns_503(api_server):
    base, _ = api_server
    res = requests.get(f"{base}/api/search", params={"q": "shortest subarray"})
    assert res.status_code == 503


def test_random_problem_respects_filters(api_server):
    base, _ = api_server
    res = requests.get(f"{base}/api/problems/random", params={"tag": "greedy"})
    assert res.status_code == 200
    assert res.json()["id"] == "1995/B1"

    empty = requests.get(f"{base}/api/problems/random", params={"min_rating": 3000})
    assert empty.status_code == 404
