"""The text menu. Everything the user sees or types goes through this file."""

import re
import sys
from datetime import date

from tutor import config, db, first_run, hints, recall, render, search
from tutor.llm import LLMError

PAGE_SIZE = 20


# --- small input helpers ----------------------------------------------------

def ask(prompt):
    """Read one line. Ctrl-D or Ctrl-C leaves the program without a traceback."""
    try:
        return input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        print("\nBye.")
        sys.exit(0)


def ask_number(prompt):
    """Read a whole number, or None when the line is left empty."""
    while True:
        text = ask(prompt)
        if text == "":
            return None
        if text.isdigit():
            return int(text)
        print("  Type a whole number, or press Enter to skip.")


def ask_choice(prompt, choices, default=None):
    """Read one of `choices`. A unique first letter is enough ("n" for "nudge")."""
    shown = "/".join(choices) + (f", Enter = {default}" if default else "")
    while True:
        text = ask(f"{prompt} ({shown}): ").lower()
        if text == "" and default:
            return default
        matches = [choice for choice in choices if choice.startswith(text)] if text else []
        if len(matches) == 1:
            return matches[0]
        print(f"  Type one of: {', '.join(choices)}")


def ask_long(prompt):
    """Read several lines, ended by an empty line."""
    print(prompt + " (finish with an empty line)")
    lines = []
    while True:
        line = ask("> ")
        if line == "":
            return "\n".join(lines)
        lines.append(line)


def normalize_id(text):
    """Accept "2063a" or "2063/A" and return "2063/A"."""
    text = text.strip().upper()
    match = re.fullmatch(r"(\d+)([A-Z].*)", text)
    return f"{match.group(1)}/{match.group(2)}" if match else text


def stop_for_llm_error(error):
    """Explain the LLM problem and leave. Nothing was saved for the failed call."""
    print(f"\n{error}\n")
    sys.exit(1)


# --- filters, shared by browse and search -----------------------------------

def ask_filters(conn):
    """Ask for a rating range and a tag. Returns (min_rating, max_rating, tag)."""
    min_rating = ask_number("Minimum rating (Enter = none): ")
    max_rating = ask_number("Maximum rating (Enter = none): ")
    known = {row["tag"] for row in db.all_tags(conn)}
    while True:
        tag = ask("Tag (Enter = any, ? = list tags): ").lower()
        if tag == "":
            tag = None
            break
        if tag in known:
            break
        if tag != "?":
            print(f'  No tag called "{tag}".')
        print("  " + ", ".join(f"{row['tag']} ({row['problems']})" for row in db.all_tags(conn)))
    if min_rating is not None or max_rating is not None:
        print("  (Problems without a rating are left out when a rating limit is set.)")
    return min_rating, max_rating, tag


# --- problems ---------------------------------------------------------------

def pick_from_list(conn, rows, describe):
    """Show rows a page at a time and open the one the user picks."""
    start = 0
    while True:
        page = rows[start:start + PAGE_SIZE]
        print()
        for number, row in enumerate(page, start=start + 1):
            print(f"{number:>5}  {describe(row)}")
        remaining = len(rows) - (start + len(page))
        more = f", m = next {min(PAGE_SIZE, remaining)}" if remaining > 0 else ""
        choice = ask(f"\nNumber to open{more}, b = back: ").lower()
        if choice == "b" or choice == "":
            return
        if choice == "m" and remaining > 0:
            start += PAGE_SIZE
        elif choice.isdigit() and 1 <= int(choice) <= len(rows):
            open_problem(conn, rows[int(choice) - 1]["id"])
        else:
            print("  Not one of the choices.")


def browse(conn):
    rows = db.find_problems(conn, *ask_filters(conn))
    if not rows:
        print("\nNo problems match those filters.")
        return
    print(f"\n{len(rows)} problems match.")
    pick_from_list(
        conn, rows,
        lambda row: f"{row['id']:<10} {str(row['rating'] or '-'):>5}  {row['title']}",
    )


def open_by_id(conn):
    open_problem(conn, normalize_id(ask("Problem id (for example 2063A): ")))


def open_problem(conn, problem_id):
    problem = db.get_problem(conn, problem_id)
    if problem is None:
        print(f'\nNo problem with id "{problem_id}".')
        return
    print("\n" + render.format_problem(problem, db.get_tags(conn, problem_id)))
    while True:
        choice = ask("h = hint, s = similar problems, p = past hints, b = back: ").lower()
        if choice == "h":
            give_hint(conn, problem)
        elif choice == "s":
            show_similar(conn, problem)
        elif choice == "p":
            show_past_hints(conn, problem_id)
        elif choice == "b" or choice == "":
            return


def show_past_hints(conn, problem_id):
    past = db.hints_for(conn, problem_id)
    if not past:
        print("\nNo hints logged for this problem yet.\n")
    for hint in past:
        print(f"\n[{hint['created_at']}] {hint['hint_level']}  (concept: {hint['concept']})")
        print(render.render_math(hint["hint_text"]) + "\n")


# --- profile and hints ------------------------------------------------------

def edit_profile(conn):
    """Ask the four profile questions. Enter keeps the current answer."""
    old = db.get_profile(conn)

    def question(label, field, example):
        current = old[field] if old else None
        hint = f"Enter = {current}" if current else f"for example: {example}"
        while True:
            answer = ask(f"{label} ({hint}): ") or current
            if answer:
                return answer

    print("\nYour profile shapes every hint.")
    goal = question("Goal", "goal", "pass coding interviews")
    level = question("Level", "level", "comfortable with loops and arrays, new to graphs")
    language = question("Programming language", "language", "Python")
    default_level = ask_choice(
        "Default hint level", list(hints.LEVELS),
        default=old["default_hint_level"] if old else "nudge",
    )
    db.save_profile(conn, goal, level, language, default_level)
    print("Profile saved.\n")


def give_hint(conn, problem):
    if db.get_profile(conn) is None:
        edit_profile(conn)
    profile = db.get_profile(conn)

    if not problem["editorial"]:
        print("\nNote: this problem has no editorial, so the model is working "
              "unaided and can be wrong, especially on hard problems.")
    attempt = ask_long("\nWhat have you tried, and where are you stuck?")
    if not attempt:
        print("No attempt entered, so no hint was requested.\n")
        return
    level = ask_choice("Hint level", list(hints.LEVELS), default=profile["default_hint_level"])

    print("\nThinking ...")
    try:
        hint, concept = hints.get_hint(conn, problem, attempt, level)
    except LLMError as error:
        stop_for_llm_error(error)
    print(f"\n--- {level} ---\n{render.render_math(hint)}\n\nConcept: {concept}")
    print(f"Logged. First review on {recall.review_date(date.today(), 0)}.\n")


# --- recall -----------------------------------------------------------------

def run_reviews(conn):
    due = recall.due(conn)
    if not due:
        print("\nNothing is due for review.")
        return
    for number, review in enumerate(due, start=1):
        print(f"\nReview {number} of {len(due)}: {review['concept']}  (from {review['title']})")
        try:
            question = recall.write_question(conn, review)
            print("\n" + render.render_math(question))
            answer = ask_long("\nYour answer")
            if answer:
                print("\nFeedback (advisory, your own rating decides):")
                past = db.hints_for(conn, review["problem_id"])
                last_hint = past[-1] if past else None
                print(render.render_math(recall.write_feedback(review, question, answer, last_hint=last_hint)))
        except LLMError as error:
            stop_for_llm_error(error)
        rating = ask_choice("\nHow well did you know it", recall.RATINGS)
        step = recall.apply_rating(conn, review, rating, date.today())
        print(f"Next review on {recall.review_date(date.today(), step)}.")
        if number < len(due) and ask_choice("Continue", ["yes", "no"], default="yes") == "no":
            return


# --- search -----------------------------------------------------------------

def get_index(conn):
    """Load the search index, offering to build it the first time."""
    index = search.load_index()
    if index is not None:
        return index
    print(f"\nSearch needs a one-time index of every problem, built with the "
          f"embedding model {config.EMBED_MODEL}.")
    print("The model is downloaded the first time (about 90 MB for the default), "
          "then building takes a few minutes.")
    if ask_choice("Build it now", ["yes", "no"], default="no") == "no":
        return None
    try:
        count = search.build_index(conn)
    except ImportError:
        print("\nThe sentence-transformers package is not installed. "
              "Run: pip install -r requirements-search.txt")
        return None
    print(f"Indexed {count} problems.")
    return search.load_index()


def show_matches(conn, matches):
    rows = []
    for problem_id, score in matches:
        problem = db.get_problem(conn, problem_id)
        rows.append({"id": problem_id, "title": problem["title"],
                     "rating": problem["rating"], "score": score})
    if not rows:
        print("\nNo problems match.")
        return
    pick_from_list(
        conn, rows,
        lambda row: f"{row['id']:<10} {str(row['rating'] or '-'):>5}  {row['score']:.2f}  {row['title']}",
    )


def search_by_meaning(conn):
    index = get_index(conn)
    if index is None:
        return
    query = ask('\nDescribe the problem you want (for example "shortest subarray meeting a condition"): ')
    if not query:
        return
    filters = ask_filters(conn)
    try:
        matches = search.search(conn, index, query, PAGE_SIZE, *filters)
    except ImportError:
        print("\nThe sentence-transformers package is not installed. "
              "Run: pip install -r requirements-search.txt")
        return
    show_matches(conn, matches)


def show_similar(conn, problem):
    index = get_index(conn)
    if index is None:
        return
    show_matches(conn, search.similar(conn, index, problem["id"], PAGE_SIZE))


# --- main menu --------------------------------------------------------------

def main():
    try:
        first_run.ensure_ready()
    except first_run.SetupError as error:
        print(error)
        sys.exit(1)

    conn = db.connect(config.DB_PATH)
    actions = {
        "1": browse,
        "2": open_by_id,
        "3": search_by_meaning,
        "4": run_reviews,
        "5": edit_profile,
    }
    while True:
        due_count = len(recall.due(conn))
        print(f"""
Codeforces Tutor
  1  Browse problems by rating and tag
  2  Open a problem by id
  3  Search problems by meaning
  4  Review  ({due_count} due)
  5  Edit profile
  q  Quit""")
        choice = ask("> ").lower()
        if choice == "q":
            print("Bye.")
            return
        if choice in actions:
            actions[choice](conn)
        else:
            print("  Not one of the choices.")
