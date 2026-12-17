"""Stage 3: decide when each concept is reviewed, and write the questions.

The date rule is a Leitner-style ladder. Each review sits on one step, and
the step sets how many days pass before the next review:

    step      0  1  2  3   4
    days      1  3  7  14  30

"remembered" moves up one step (the top step repeats every 30 days).
"vague" stays on the same step. "forgot" goes back to step 0.
"""

from datetime import date, timedelta

from tutor import db
from tutor.llm import ask_llm

INTERVAL_DAYS = [1, 3, 7, 14, 30]
RATINGS = ["remembered", "vague", "forgot"]


def next_step(step, rating):
    """Return the step a review moves to after being rated."""
    if rating == "remembered":
        return min(step + 1, len(INTERVAL_DAYS) - 1)
    if rating == "vague":
        return step
    if rating == "forgot":
        return 0
    raise ValueError(f"unknown rating: {rating!r}")


def review_date(today, step):
    """Return the date of the next review for a review now on `step`."""
    return today + timedelta(days=INTERVAL_DAYS[step])


def schedule_after_hint(conn, problem_id, concept, today):
    """Start (or restart) the review for a problem that just received a hint.

    Needing a hint means the concept is not known yet, so the review always
    goes to step 0, even if this problem was further up the ladder before.
    """
    db.save_review(conn, problem_id, concept, 0, review_date(today, 0).isoformat(), None)


def apply_rating(conn, review, rating, today):
    """Move one review according to the rating and save its new date."""
    step = next_step(review["interval_step"], rating)
    with conn:
        db.save_review(
            conn, review["problem_id"], review["concept"],
            step, review_date(today, step).isoformat(), rating,
        )
    return step


def due(conn, today=None):
    today = today or date.today()
    return db.due_reviews(conn, today.isoformat())


def question_prompt(review, last_hint):
    """The prompt that asks the model for one review question."""
    return f"""You are helping a programmer review a concept they needed a hint for some days ago.

Concept: {review["concept"]}
It came up in the Codeforces problem "{review["title"]}".
The hint they were given then:
{last_hint["hint_text"]}

Write ONE short question that tests whether they understand the concept itself.
Ask why the approach works, or pose a small variant of the situation.
Do not ask them to recall details of that specific problem.
Do not include the answer. Reply with the question only."""


def feedback_prompt(review, question, answer, last_hint=None):
    """The prompt that asks the model to comment on the user's answer."""
    context = ""
    if last_hint:
        context = (
            f"\nOriginal problem context (from the hint they received earlier):\n"
            f"{last_hint['hint_text']}\n"
        )
    return f"""A programmer is reviewing the concept "{review["concept"]}".
{context}
Question they were asked:
{question}

Their answer:
{answer}

In at most four sentences, say what is right, what is missing or wrong, and
give the key point of a good answer. Be direct and kind."""


def write_question(conn, review):
    hints = db.hints_for(conn, review["problem_id"])
    return ask_llm(question_prompt(review, hints[-1]))


def write_feedback(review, question, answer, last_hint=None):
    return ask_llm(feedback_prompt(review, question, answer, last_hint=last_hint))
