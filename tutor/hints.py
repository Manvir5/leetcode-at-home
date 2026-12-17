"""Stage 2: build the hint prompt, ask the model, and log the result."""

import re
from datetime import date, datetime

from tutor import config, db, recall, search
from tutor.llm import ask_llm

# What each hint level is allowed to reveal. The text goes into the prompt.
LEVELS = {
    "nudge": (
        "Give a NUDGE: one or two sentences. Point at the observation they are "
        "missing, or ask a question that leads to it. Do not name the algorithm "
        "or technique."
    ),
    "approach": (
        "Give the APPROACH: name the technique and explain the key idea in a "
        "short paragraph. Do not list the steps of the solution."
    ),
    "walkthrough": (
        "Give a WALKTHROUGH: the main steps of the solution in order, in plain "
        "words, as a short numbered list. Leave the implementation details and "
        "edge cases for them to work out."
    ),
}

CONCEPT_MARK = "CONCEPT:"


def shorten(text, limit):
    """Cut text to `limit` characters and say so, so the model knows it is partial."""
    if len(text) <= limit:
        return text
    return text[:limit] + "\n[... cut here to keep the prompt short ...]"


def build_prompt(problem, tags, profile, attempt, level, related=()):
    """Assemble the full hint prompt from its five ingredients."""
    statement = "\n\n".join(
        part for part in (
            problem["description"], problem["input_format"],
            problem["output_format"], problem["interaction_format"],
        ) if part
    ) or "(no statement text available)"

    if problem["editorial"]:
        editorial = shorten(problem["editorial"], config.MAX_EDITORIAL_CHARS)
        editorial_note = "Base your hint on this official editorial."
    else:
        editorial = "(none)"
        editorial_note = (
            "There is no editorial for this problem. Work out the solution yourself "
            "first, and say plainly if you are not sure about it."
        )

    related_text = ""
    if related:
        lines = "\n".join(f'- "{title}": {concept}' for title, concept in related)
        related_text = (
            "\nConcepts this student needed hints for on similar problems. "
            f"Mention the link if one of them applies here:\n{lines}\n"
        )

    return f"""You are a patient competitive-programming tutor. A student is stuck on a problem and wants a hint, not the answer.

STUDENT
Goal: {profile["goal"]}
Level: {profile["level"]}
Programming language: {profile["language"]}
{related_text}
PROBLEM: {problem["title"]} (rating {problem["rating"] or "unknown"}; tags: {", ".join(tags) or "none"})
{shorten(statement, config.MAX_STATEMENT_CHARS)}

EDITORIAL
{editorial}
{editorial_note}

WHAT THE STUDENT TRIED AND WHERE THEY ARE STUCK
{attempt}

YOUR TASK
{LEVELS[level]}
Rules for every level: never write code, never give the complete solution, and
respond to what the student actually tried. Match the explanation to their level.

After the hint, end with one final line in exactly this form:
{CONCEPT_MARK} <the single concept this hint is about, in under ten words>
Example of that line: {CONCEPT_MARK} two pointers on a sorted array"""


def split_reply(reply):
    """Split the model's reply into (hint, concept).

    The concept is the last line that starts with "CONCEPT:". If the model
    left that line out, the concept comes back as an empty string.
    """
    hint_lines = []
    concept = ""
    for line in reply.splitlines():
        # Small models often decorate the marker, as in "**Concept:** ...".
        bare = line.strip().lstrip("*#_ ").replace("**", "")
        if bare.upper().startswith(CONCEPT_MARK):
            concept = bare[len(CONCEPT_MARK):].strip(" .*_")
        else:
            hint_lines.append(line)
    return "\n".join(hint_lines).strip(), concept


def name_concept(hint):
    """Second attempt at a concept name, used when the first reply had none."""
    reply = ask_llm(
        "Name the single algorithmic concept this hint is about, in under ten words. "
        f"Reply with the name only.\n\nHint:\n{hint}"
    )
    first_line = reply.strip().splitlines()[0] if reply.strip() else ""
    return re.sub(rf"^{CONCEPT_MARK}\s*", "", first_line, flags=re.IGNORECASE).strip(" .*_")


def get_hint(conn, problem, attempt, level, today=None):
    """Ask for one hint, log it, schedule its review. Returns (hint, concept)."""
    today = today or date.today()
    tags = db.get_tags(conn, problem["id"])
    profile = db.get_profile(conn)
    related = search.related_concepts(conn, problem["id"])

    reply = ask_llm(build_prompt(problem, tags, profile, attempt, level, related))
    hint, concept = split_reply(reply)
    if not concept:
        concept = name_concept(hint)
    if not concept:
        # Last resort, so Stage 3 always has something to ask about.
        concept = tags[0] if tags else problem["title"]

    with conn:  # the log row and the review row are saved together
        db.add_hint(
            conn, problem["id"], datetime.now().isoformat(timespec="seconds"),
            attempt, level, hint, concept,
        )
        recall.schedule_after_hint(conn, problem["id"], concept, today)
    return hint, concept
