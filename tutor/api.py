"""Stage 5: local-only HTTP API bridge for the VS Code / VSCodium extension.

Uses Python's built-in `http.server.ThreadingHTTPServer` so no extra Python
packages are required. Every route wraps the existing `db`, `hints`, `recall`,
and `search` modules, keeping the CLI and extension on one source of truth.

Run from anywhere:
    .venv/bin/python -m tutor.api
    .venv/bin/python -m tutor.api --host 0.0.0.0 --port 8765   # for Podman -p
"""

import argparse
import json
import random
import re
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import requests

from tutor import config, db, first_run, hints, recall, search
from tutor.llm import LLMError


def normalize_id(text):
    """Accept "2063a", "2063/A", or "2063%2FA" and return "2063/A"."""
    text = unquote(text).strip().upper()
    match = re.fullmatch(r"(\d+)([A-Z].*)", text)
    return f"{match.group(1)}/{match.group(2)}" if match else text


def _parse_int(params, name, default=None):
    raw = params.get(name, [None])[0]
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        raise ValueError(f"Query parameter '{name}' must be a whole number.")


def _check_llm_reachable():
    """Quick, non-blocking check to see if the configured LLM server answers."""
    url = config.LLM_BASE_URL.rstrip("/") + "/models"
    headers = {}
    if config.LLM_API_KEY:
        headers["Authorization"] = f"Bearer {config.LLM_API_KEY}"
    try:
        response = requests.get(url, headers=headers, timeout=2)
        return response.status_code == 200
    except requests.exceptions.RequestException:
        return False


def _row_to_dict(row):
    return dict(row) if row is not None else None


def _problem_detail(conn, problem_id):
    problem = db.get_problem(conn, problem_id)
    if problem is None:
        return None
    tags = db.get_tags(conn, problem_id)
    past = [_row_to_dict(row) for row in db.hints_for(conn, problem_id)]
    review = _row_to_dict(db.get_review(conn, problem_id))
    return {
        "id": problem["id"],
        "contest_id": problem["contest_id"],
        "problem_index": problem["problem_index"],
        "title": problem["title"],
        "contest_name": problem["contest_name"],
        "contest_year": problem["contest_year"],
        "rating": problem["rating"],
        "description": problem["description"],
        "input_format": problem["input_format"],
        "output_format": problem["output_format"],
        "interaction_format": problem["interaction_format"],
        "note": problem["note"],
        "examples": json.loads(problem["examples"] or "[]"),
        "has_editorial": bool(problem["editorial"]),
        "time_limit": problem["time_limit"],
        "memory_limit": problem["memory_limit"],
        "tags": tags,
        "past_hints": past,
        "review": review,
    }


def _enrich_matches(conn, matches):
    results = []
    for problem_id, score in matches:
        problem = db.get_problem(conn, problem_id)
        if problem is None:
            continue
        results.append({
            "id": problem_id,
            "title": problem["title"],
            "rating": problem["rating"],
            "score": round(score, 4),
        })
    return results


def _make_handler(db_path):
    """Build a request handler bound to `db_path` (each request opens its own conn)."""

    class TutorAPIHandler(BaseHTTPRequestHandler):
        # Silence per-request stderr noise during tests; override via log_requests.
        log_requests = True

        def log_message(self, fmt, *args):
            if self.log_requests:
                super().log_message(fmt, *args)

        def _send_json(self, status, payload):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            # Allow VS Code webviews (vscode-webview://) to fetch if needed.
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self):
            length = int(self.headers.get("Content-Length", "0"))
            if length == 0:
                return {}
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                raise ValueError("Request body must be valid JSON.")
            if not isinstance(data, dict):
                raise ValueError("Request body must be a JSON object.")
            return data

        def do_OPTIONS(self):
            self._send_json(HTTPStatus.NO_CONTENT, {})

        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            params = parse_qs(parsed.query)

            conn = db.connect(db_path)
            try:
                if path == "/api/health":
                    count = conn.execute("SELECT COUNT(*) FROM problems").fetchone()[0]
                    due_count = len(recall.due(conn))
                    self._send_json(HTTPStatus.OK, {
                        "status": "ok",
                        "problems": count,
                        "search_ready": search.load_index() is not None,
                        "due_reviews": due_count,
                        "llm_base_url": config.LLM_BASE_URL,
                        "llm_reachable": _check_llm_reachable(),
                    })
                    return

                if path == "/api/tags":
                    rows = db.all_tags(conn)
                    self._send_json(HTTPStatus.OK, {
                        "tags": [{"tag": row["tag"], "problems": row["problems"]} for row in rows],
                    })
                    return

                if path == "/api/profile":
                    self._send_json(HTTPStatus.OK, {"profile": _row_to_dict(db.get_profile(conn))})
                    return

                if path == "/api/reviews/due":
                    rows = recall.due(conn)
                    self._send_json(HTTPStatus.OK, {
                        "reviews": [_row_to_dict(row) for row in rows],
                    })
                    return

                if path == "/api/problems":
                    min_rating = _parse_int(params, "min_rating")
                    max_rating = _parse_int(params, "max_rating")
                    tag = params.get("tag", [None])[0] or None
                    query = params.get("q", [None])[0] or None
                    limit = max(1, min(_parse_int(params, "limit", 50), 200))
                    offset = max(0, _parse_int(params, "offset", 0))

                    rows = db.find_problems(conn, min_rating, max_rating, tag, query=query)
                    page = rows[offset:offset + limit]
                    self._send_json(HTTPStatus.OK, {
                        "total": len(rows),
                        "offset": offset,
                        "limit": limit,
                        "problems": [_row_to_dict(row) for row in page],
                    })
                    return

                if path == "/api/search":
                    query = (params.get("q", [""])[0] or "").strip()
                    if not query:
                        raise ValueError("Query parameter 'q' is required.")
                    index = search.load_index()
                    if index is None:
                        self._send_json(
                            HTTPStatus.SERVICE_UNAVAILABLE,
                            {"error": "Search index is not built yet. Run search in the CLI once to build it."},
                        )
                        return
                    min_rating = _parse_int(params, "min_rating")
                    max_rating = _parse_int(params, "max_rating")
                    tag = params.get("tag", [None])[0] or None
                    limit = max(1, min(_parse_int(params, "limit", 20), 100))
                    matches = search.search(conn, index, query, limit, min_rating, max_rating, tag)
                    self._send_json(HTTPStatus.OK, {"problems": _enrich_matches(conn, matches)})
                    return

                if path == "/api/problems/random":
                    min_rating = _parse_int(params, "min_rating")
                    max_rating = _parse_int(params, "max_rating")
                    tag = params.get("tag", [None])[0] or None
                    query = params.get("q", [None])[0] or None
                    rows = db.find_problems(conn, min_rating, max_rating, tag, query=query)
                    if not rows:
                        self._send_json(
                            HTTPStatus.NOT_FOUND,
                            {"error": "No problems match the current filters."},
                        )
                        return
                    picked = random.choice(rows)
                    self._send_json(HTTPStatus.OK, _row_to_dict(picked))
                    return

                if path.startswith("/api/problems/"):
                    rest = path[len("/api/problems/"):]
                    if rest.endswith("/similar"):
                        pid = normalize_id(rest[:-len("/similar")])
                        if db.get_problem(conn, pid) is None:
                            self._send_json(HTTPStatus.NOT_FOUND, {"error": f'No problem with id "{pid}".'})
                            return
                        index = search.load_index()
                        if index is None:
                            self._send_json(
                                HTTPStatus.SERVICE_UNAVAILABLE,
                                {"error": "Search index is not built yet."},
                            )
                            return
                        min_rating = _parse_int(params, "min_rating")
                        max_rating = _parse_int(params, "max_rating")
                        tag = params.get("tag", [None])[0] or None
                        limit = max(1, min(_parse_int(params, "limit", 15), 50))
                        matches = search.similar(conn, index, pid, limit, min_rating, max_rating, tag)
                        self._send_json(HTTPStatus.OK, {"problems": _enrich_matches(conn, matches)})
                        return

                    pid = normalize_id(rest)
                    detail = _problem_detail(conn, pid)
                    if detail is None:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": f'No problem with id "{pid}".'})
                        return
                    self._send_json(HTTPStatus.OK, detail)
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown endpoint: {path}"})
            except ValueError as err:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(err)})
            except ImportError as err:
                self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(err)})
            finally:
                conn.close()

        def do_PUT(self):
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"

            conn = db.connect(db_path)
            try:
                if path == "/api/profile":
                    body = self._read_json()
                    goal = (body.get("goal") or "").strip()
                    level = (body.get("level") or "").strip()
                    language = (body.get("language") or "").strip()
                    default_level = (body.get("default_hint_level") or "nudge").strip().lower()
                    if not (goal and level and language):
                        raise ValueError("Fields 'goal', 'level', and 'language' are required.")
                    if default_level not in hints.LEVELS:
                        raise ValueError(f"default_hint_level must be one of: {', '.join(hints.LEVELS)}")
                    db.save_profile(conn, goal, level, language, default_level)
                    self._send_json(HTTPStatus.OK, {"profile": _row_to_dict(db.get_profile(conn))})
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown endpoint: {path}"})
            except ValueError as err:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(err)})
            finally:
                conn.close()

        def do_POST(self):
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"

            conn = db.connect(db_path)
            try:
                if path.startswith("/api/problems/") and path.endswith("/hint"):
                    pid = normalize_id(path[len("/api/problems/"):-len("/hint")])
                    problem = db.get_problem(conn, pid)
                    if problem is None:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": f'No problem with id "{pid}".'})
                        return
                    profile = db.get_profile(conn)
                    if profile is None:
                        self._send_json(
                            HTTPStatus.BAD_REQUEST,
                            {"error": "Set your profile first before requesting a hint."},
                        )
                        return
                    body = self._read_json()
                    attempt = (body.get("attempt") or "").strip()
                    if not attempt:
                        raise ValueError("Field 'attempt' is required.")
                    level = (body.get("level") or profile["default_hint_level"]).strip().lower()
                    if level not in hints.LEVELS:
                        raise ValueError(f"Hint level must be one of: {', '.join(hints.LEVELS)}")

                    hint_text, concept = hints.get_hint(conn, problem, attempt, level)
                    next_rev = recall.review_date(date.today(), 0).isoformat()
                    self._send_json(HTTPStatus.OK, {
                        "hint": hint_text,
                        "concept": concept,
                        "hint_level": level,
                        "next_review": next_rev,
                    })
                    return

                if path.startswith("/api/reviews/") and path.endswith("/question"):
                    pid = normalize_id(path[len("/api/reviews/"):-len("/question")])
                    review = _get_review_with_title(conn, pid)
                    if review is None:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": f'No review found for "{pid}".'})
                        return
                    question = recall.write_question(conn, review)
                    self._send_json(HTTPStatus.OK, {"question": question})
                    return

                if path.startswith("/api/reviews/") and path.endswith("/feedback"):
                    pid = normalize_id(path[len("/api/reviews/"):-len("/feedback")])
                    review = _get_review_with_title(conn, pid)
                    if review is None:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": f'No review found for "{pid}".'})
                        return
                    body = self._read_json()
                    question = (body.get("question") or "").strip()
                    answer = (body.get("answer") or "").strip()
                    if not (question and answer):
                        raise ValueError("Fields 'question' and 'answer' are required.")
                    past = db.hints_for(conn, pid)
                    last_hint = past[-1] if past else None
                    feedback = recall.write_feedback(review, question, answer, last_hint=last_hint)
                    self._send_json(HTTPStatus.OK, {"feedback": feedback})
                    return

                if path.startswith("/api/reviews/") and path.endswith("/rate"):
                    pid = normalize_id(path[len("/api/reviews/"):-len("/rate")])
                    review = _get_review_with_title(conn, pid)
                    if review is None:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": f'No review found for "{pid}".'})
                        return
                    body = self._read_json()
                    rating = (body.get("rating") or "").strip().lower()
                    if rating not in recall.RATINGS:
                        raise ValueError(f"Rating must be one of: {', '.join(recall.RATINGS)}")
                    today = date.today()
                    step = recall.apply_rating(conn, review, rating, today)
                    self._send_json(HTTPStatus.OK, {
                        "interval_step": step,
                        "next_review": recall.review_date(today, step).isoformat(),
                    })
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown endpoint: {path}"})
            except ValueError as err:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(err)})
            except LLMError as err:
                self._send_json(HTTPStatus.BAD_GATEWAY, {"error": str(err)})
            finally:
                conn.close()

    return TutorAPIHandler


def _get_review_with_title(conn, problem_id):
    return conn.execute(
        "SELECT r.*, p.title FROM reviews r JOIN problems p ON p.id = r.problem_id"
        " WHERE r.problem_id = ?",
        (problem_id,),
    ).fetchone()


def create_server(host=None, port=None, db_path=None, log_requests=True):
    """Create a configured ThreadingHTTPServer (useful for both CLI and tests)."""
    host = host if host is not None else config.API_HOST
    port = port if port is not None else config.API_PORT
    db_path = db_path if db_path is not None else config.DB_PATH
    handler = _make_handler(db_path)
    handler.log_requests = log_requests
    return ThreadingHTTPServer((host, port), handler)


def main():
    parser = argparse.ArgumentParser(description="Local HTTP API server for Codeforces Tutor.")
    parser.add_argument("--host", default=config.API_HOST, help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=config.API_PORT, help="Port (default: 8765)")
    args = parser.parse_args()

    first_run.ensure_ready()
    server = create_server(args.host, args.port)
    print(f"Codeforces Tutor API listening on http://{args.host}:{args.port}")
    print(f"Database: {config.DB_PATH}")
    print(f"LLM backend: {config.LLM_BASE_URL}")
    print("Press Ctrl-C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
