"""Turn a stored problem into text that reads well in a terminal.

Statements mark math with `$$$ ... $$$` and write it in LaTeX, for example
`$$$1 \\le n \\le 10^5$$$`. A terminal cannot draw LaTeX, so the common
commands are swapped for Unicode symbols and the markers are removed. The
result is "1 ≤ n ≤ 10^5". Commands not in the table are left as they are.
"""

import json
import re

SYMBOLS = {
    "le": "≤", "leq": "≤", "leqslant": "≤", "lt": "<",
    "ge": "≥", "geq": "≥", "geqslant": "≥", "gt": ">",
    "ne": "≠", "neq": "≠", "equiv": "≡", "approx": "≈",
    "cdot": "·", "times": "×", "oplus": "⊕", "pm": "±", "odot": "⊙",
    "dots": "…", "ldots": "…", "cdots": "…",
    "to": "→", "rightarrow": "→", "longrightarrow": "→", "Rightarrow": "⇒",
    "leftarrow": "←", "in": "∈", "notin": "∉", "infty": "∞",
    "sum": "Σ", "prod": "Π", "cup": "∪", "cap": "∩", "mid": "|",
    "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉",
    "langle": "⟨", "rangle": "⟩", "ell": "ℓ", "dagger": "†", "ddagger": "‡",
    "bmod": "mod", "mod": "mod", "pmod": "mod",
    "max": "max", "min": "min", "gcd": "gcd", "log": "log",
    "left": "", "right": "", "limits": "",
}

# Symbols that sit between two things and read better with a space each side.
SPACED = {
    "le", "leq", "leqslant", "lt", "ge", "geq", "geqslant", "gt", "ne", "neq",
    "equiv", "approx", "cdot", "times", "oplus", "pm", "to", "rightarrow",
    "longrightarrow", "Rightarrow", "leftarrow", "in", "notin", "cup", "cap",
    "mid", "bmod", "mod", "pmod",
}

# Commands that only style their argument: \text{abc} becomes abc.
WRAPPERS = r"\\(?:text|texttt|textbf|textit|textrm|mathrm|mathtt|mathbf|mathit|mathsf|operatorname|underline|overline)\{([^{}]*)\}"


def render_math(text):
    """Replace `$$$ ... $$$` (Codeforces) and paired `$ ... $` (LLM) math spans."""
    if not text:
        return ""
    text = re.sub(r"\$\$\$(.+?)\$\$\$", lambda match: plain_math(match.group(1)), text, flags=re.DOTALL)
    # Single-dollar inline math from LLM replies (e.g. $k$, $O(n\log n)$),
    # skipping currency like "$5" or "$5 and $10".
    return re.sub(
        r"(?<!\\)(?<!\$)\$(?!\$|\s)([^$\n]+?)(?<!\s)\$(?!\$|\d)",
        lambda match: plain_math(match.group(1)),
        text,
    )


def replace_command(match):
    """Swap one `\\name` for its symbol. Used by plain_math for every command."""
    name = match.group(1)
    if name not in SYMBOLS:
        return match.group(0)  # unknown command: leave it as written
    if name in SPACED:
        # Stops "a\neq b" turning into "a≠ b". Extra spaces are removed later.
        return f" {SYMBOLS[name]} "
    return SYMBOLS[name]


def plain_math(latex):
    """Convert one piece of LaTeX math to plain text."""
    text = re.sub(WRAPPERS, r"\1", latex)
    text = re.sub(r"\\d?frac\{([^{}]*)\}\{([^{}]*)\}", r"(\1)/(\2)", text)
    text = re.sub(r"\\sqrt\{([^{}]*)\}", r"√(\1)", text)
    text = re.sub(r"\\([a-zA-Z]+)", replace_command, text)
    # a_{i} becomes a_i, 10^{5} becomes 10^5, and {10}^5 becomes 10^5.
    text = re.sub(r"([_^])\{(\w+)\}", r"\1\2", text)
    text = re.sub(r"\{(\w+)\}([_^])", r"\1\2", text)
    text = text.replace(r"\,", " ").replace(r"\%", "%").replace(r"\{", "{").replace(r"\}", "}")
    return re.sub(r" {2,}", " ", text).strip()


def section(title, body):
    """One titled block of the statement, or nothing when the body is empty."""
    if not body:
        return ""
    return f"\n{title}\n{'-' * len(title)}\n{render_math(body)}\n"


def format_problem(problem, tags):
    """Build the full on-screen text for one problem row."""
    rating = problem["rating"] if problem["rating"] is not None else "unrated"
    lines = [
        "=" * 70,
        f"{problem['id']}  {problem['title']}",
        f"{problem['contest_name']} ({problem['contest_year']})",
        f"Rating: {rating}   Tags: {', '.join(tags) or 'none'}",
        f"Limits: {problem['time_limit']} s, {problem['memory_limit']} MB",
        "=" * 70,
    ]
    text = "\n".join(lines) + "\n"

    if problem["description"]:
        text += "\n" + render_math(problem["description"]) + "\n"
    else:
        text += "\n(This problem has no statement text in the dataset.)\n"
    text += section("Input", problem["input_format"])
    text += section("Output", problem["output_format"])
    text += section("Interaction", problem["interaction_format"])

    for number, example in enumerate(json.loads(problem["examples"]), start=1):
        text += f"\nExample {number} input\n{example['input'].rstrip()}\n"
        text += f"\nExample {number} output\n{example['output'].rstrip()}\n"

    text += section("Note", problem["note"])
    if not problem["editorial"]:
        text += "\n(No editorial for this problem. Hints will be less reliable.)\n"
    return text
