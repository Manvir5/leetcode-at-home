"""Stage 4: find problems by meaning.

An embedding model turns a piece of text into a vector (a list of numbers)
so that texts with similar meaning get vectors pointing in similar
directions. Every problem is embedded once and the vectors are saved in a
`.npy` file (numpy's format for one array). A search embeds the query and
scores it against every row.

The vectors are normalized (scaled to length 1), so the dot product of two
of them is their cosine similarity: 1.0 means same direction, 0 unrelated.
"""

import json

import numpy as np

from tutor import config, db

_model = None  # loaded on first use, because loading takes a few seconds
_index_cache = None  # (model_name, vectors, ids, id_to_pos) cached in memory


def clear_index_cache():
    global _index_cache
    _index_cache = None


def get_model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer  # heavy import, so done late
        _model = SentenceTransformer(config.EMBED_MODEL)
    return _model


def embedding_text(problem, tags):
    """The text that represents one problem: title, tags, start of the statement.

    Small embedding models only read the first few hundred words, so the
    most telling parts go first and the statement is cut.
    """
    opening = " ".join((problem["description"] or "").split()[: config.EMBED_WORDS])
    return f"{problem['title']}. Tags: {', '.join(tags)}. {opening}"


def build_index(conn):
    """Embed every problem and save the vectors plus the ids in the same order."""
    problems = conn.execute("SELECT id, title, description FROM problems ORDER BY id").fetchall()
    tags = {}
    for row in conn.execute("SELECT problem_id, tag FROM problem_tags ORDER BY tag"):
        tags.setdefault(row["problem_id"], []).append(row["tag"])

    texts = [embedding_text(problem, tags.get(problem["id"], [])) for problem in problems]
    vectors = get_model().encode(
        texts, normalize_embeddings=True, show_progress_bar=True, batch_size=64,
    )

    config.HOME.mkdir(parents=True, exist_ok=True)
    np.save(config.VECTORS_PATH, vectors.astype(np.float32))
    # The model name is stored with the vectors. Vectors from two different
    # models cannot be compared, so a change of model means building again.
    config.VECTOR_INFO_PATH.write_text(json.dumps({
        "model": config.EMBED_MODEL,
        "ids": [problem["id"] for problem in problems],
    }))
    clear_index_cache()
    return len(problems)


def load_index():
    """Return (vectors, ids), or None if there is no index for the current model."""
    global _index_cache
    if _index_cache is not None and _index_cache[0] == config.EMBED_MODEL:
        return _index_cache[1], _index_cache[2]
    if not (config.VECTORS_PATH.exists() and config.VECTOR_INFO_PATH.exists()):
        return None
    info = json.loads(config.VECTOR_INFO_PATH.read_text())
    if info["model"] != config.EMBED_MODEL:
        return None
    vectors = np.load(config.VECTORS_PATH)
    ids = info["ids"]
    _index_cache = (config.EMBED_MODEL, vectors, ids, {pid: i for i, pid in enumerate(ids)})
    return vectors, ids


def _position_of(ids, problem_id):
    if _index_cache is not None and _index_cache[2] is ids:
        return _index_cache[3].get(problem_id)
    try:
        return ids.index(problem_id)
    except ValueError:
        return None


def top_matches(vectors, ids, query_vector, count, allowed=None):
    """Return the `count` best (id, score) pairs, best first.

    `allowed` is a set of ids that passed the rating and tag filters, or None
    for no filter. Rows outside it are skipped while walking down the ranking,
    so the filters can never empty out a result list that has matches.
    """
    scores = vectors @ query_vector  # one dot product per row
    results = []
    for position in np.argsort(-scores):  # row numbers, highest score first
        problem_id = ids[position]
        if allowed is not None and problem_id not in allowed:
            continue
        results.append((problem_id, float(scores[position])))
        if len(results) == count:
            break
    return results


def allowed_ids(conn, min_rating, max_rating, tag):
    """The ids passing the filters, or None when no filter is set."""
    if min_rating is None and max_rating is None and tag is None:
        return None
    return {row["id"] for row in db.find_problems(conn, min_rating, max_rating, tag)}


def search(conn, index, query, count=10, min_rating=None, max_rating=None, tag=None):
    """Problems whose meaning is closest to a plain-language query."""
    vectors, ids = index
    query_vector = get_model().encode(query, normalize_embeddings=True)
    return top_matches(vectors, ids, query_vector, count, allowed_ids(conn, min_rating, max_rating, tag))


def similar(conn, index, problem_id, count=10, min_rating=None, max_rating=None, tag=None):
    """Problems closest to an existing problem. Needs no model: its vector is stored."""
    vectors, ids = index
    pos = _position_of(ids, problem_id)
    if pos is None:
        return []
    allowed = allowed_ids(conn, min_rating, max_rating, tag)
    if allowed is None:
        allowed = set(ids)
    allowed = allowed - {problem_id}  # a problem is not similar to itself
    return top_matches(vectors, ids, vectors[pos], count, allowed)


def related_concepts(conn, problem_id, count=3, min_score=0.45):
    """Concepts from past hints on problems similar to this one.

    Returns a list of (title, concept). This is the retrieval step that feeds
    the user's own history into a new hint. It returns nothing until the
    search index has been built.
    """
    index = load_index()
    hinted = {row["problem_id"]: row for row in db.hinted_problems(conn)}
    hinted.pop(problem_id, None)
    if index is None or not hinted:
        return []
    vectors, ids = index
    pos = _position_of(ids, problem_id)
    if pos is None:
        return []
    matches = top_matches(vectors, ids, vectors[pos], count, set(hinted))
    return [
        (hinted[match_id]["title"], hinted[match_id]["concept"])
        for match_id, score in matches if score >= min_score
    ]
