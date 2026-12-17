"""Stage 1 setup: build the local database from the slim dataset.

Setup is all-or-nothing. A database without the "setup complete" marker is
treated as a failed attempt: it is deleted and built again from scratch.
"""

import json
from pathlib import Path

import pyarrow.parquet as pq

from tutor import config, db


class SetupError(Exception):
    """Setup cannot continue, and the message says why."""


def is_ready(db_path):
    """True when the database exists and setup ran to the end."""
    if not Path(db_path).exists():
        return False
    conn = db.connect(db_path)
    try:
        return db.get_meta(conn, "setup_complete") == "1"
    except Exception:  # no meta table: an unfinished or foreign file
        return False
    finally:
        conn.close()


def find_slim_file():
    """Return the path of the slim Parquet file, downloading it if needed."""
    if config.SLIM_FILE:
        path = Path(config.SLIM_FILE)
        if not path.exists():
            raise SetupError(f"TUTOR_SLIM_FILE points to {path}, which does not exist.")
        return path
    if config.LOCAL_SLIM_FILE.exists():
        return config.LOCAL_SLIM_FILE
    if config.DATASET_REPO:
        from huggingface_hub import hf_hub_download  # only needed for this path
        print(f"Downloading {config.DATASET_FILENAME} from {config.DATASET_REPO} ...")
        return Path(hf_hub_download(
            repo_id=config.DATASET_REPO, filename=config.DATASET_FILENAME, repo_type="dataset",
        ))
    raise SetupError(
        "No slim dataset found. Do one of these:\n"
        "  - run `python build_slim.py` in this folder, or\n"
        "  - set TUTOR_SLIM_FILE to a problems.parquet file, or\n"
        "  - set TUTOR_DATASET_REPO to a Hugging Face dataset holding it."
    )


def blank_to_none(text):
    """Store text that is missing or only spaces as an empty value."""
    if text is None or text.strip() == "":
        return None
    return text


def problem_values(row):
    """Turn one dataset row into the values for one `problems` row, in table order."""
    return (
        row["id"],
        row["contest_id"],
        row["index"],
        row["title"],
        row["contest_name"],
        row["contest_start_year"],
        row["rating"],
        blank_to_none(row["description"]),
        blank_to_none(row["input_format"]),
        blank_to_none(row["output_format"]),
        blank_to_none(row["interaction_format"]),
        blank_to_none(row["note"]),
        json.dumps(row["examples"] or []),
        blank_to_none(row["editorial"]),
        row["time_limit"],
        row["memory_limit"],
    )


def build_database(db_path, slim_path):
    """Create the tables and insert every problem. Returns the problem count."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()  # left over from a crashed setup

    # to_pylist gives plain Python values: dicts, lists, and None for empty.
    # Drop problems with no statement text (mostly April Fools image/joke puzzles)
    # because they cannot be practiced or hinted meaningfully.
    rows = [
        row for row in pq.read_table(slim_path).to_pylist()
        if blank_to_none(row["description"]) is not None
    ]

    conn = db.connect(db_path)
    try:
        db.create_tables(conn)
        with conn:  # one transaction: every insert is saved together, or none is
            conn.executemany(
                "INSERT INTO problems VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [problem_values(row) for row in rows],
            )
            conn.executemany(
                "INSERT INTO problem_tags (problem_id, tag) VALUES (?, ?)",
                [(row["id"], tag) for row in rows for tag in set(row["tags"] or [])],
            )
            # Written last, so a crash before this point is not mistaken for
            # a finished database.
            db.set_meta(conn, "setup_complete", "1")
    finally:
        conn.close()
    return len(rows)


def prune_blank_problems(db_path=None, vectors_path=None, vector_info_path=None):
    """Remove problems with no statement text from an existing database and index.

    Returns the number of removed problems. Any problem that already has logged
    hints is kept so user history is never deleted.
    """
    db_path = Path(db_path or config.DB_PATH)
    vectors_path = Path(vectors_path or config.VECTORS_PATH)
    vector_info_path = Path(vector_info_path or config.VECTOR_INFO_PATH)

    conn = db.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT p.id FROM problems p"
            " WHERE (p.description IS NULL OR TRIM(p.description) = '')"
            "   AND NOT EXISTS (SELECT 1 FROM hint_log h WHERE h.problem_id = p.id)"
            "   AND NOT EXISTS (SELECT 1 FROM reviews r WHERE r.problem_id = p.id)"
        ).fetchall()
        blank_ids = {row["id"] for row in rows}
        if not blank_ids:
            return 0
        with conn:
            conn.executemany(
                "DELETE FROM problem_tags WHERE problem_id = ?",
                [(pid,) for pid in blank_ids],
            )
            conn.executemany(
                "DELETE FROM problems WHERE id = ?",
                [(pid,) for pid in blank_ids],
            )
    finally:
        conn.close()

    if vectors_path.exists() and vector_info_path.exists():
        import numpy as np

        info = json.loads(vector_info_path.read_text())
        old_ids = info["ids"]
        keep_positions = [i for i, pid in enumerate(old_ids) if pid not in blank_ids]
        if len(keep_positions) != len(old_ids):
            vectors = np.load(vectors_path)
            np.save(vectors_path, vectors[keep_positions])
            info["ids"] = [old_ids[i] for i in keep_positions]
            vector_info_path.write_text(json.dumps(info))

    return len(blank_ids)


def ensure_ready(db_path=None):
    """Run setup if it has not finished before. Called on every launch."""
    db_path = db_path or config.DB_PATH
    if is_ready(db_path):
        return
    print("First run: building the problem database ...")
    count = build_database(db_path, find_slim_file())
    print(f"Done. {count} problems stored in {db_path}.\n")
