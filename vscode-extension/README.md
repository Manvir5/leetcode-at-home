# Codeforces Tutor (VS Code / VSCodium Extension)

Local-first Codeforces practice tutor inside VS Code or VSCodium, backed by the
Python HTTP API (`python -m tutor.api`).

## Features
- **Problems sidebar:** browse 9,981 problems, filter by rating/tag/title, or
  run AI semantic search by meaning.
- **Problem panel:** textbook-quality offline KaTeX math rendering, side-by-side
  examples with 1-click **Copy Input**, tabbed **Get Hint** (`nudge` /
  `approach` / `walkthrough`), **Past Hints**, and **Similar Problems**.
- **Due Reviews sidebar & panel:** Leitner spaced-repetition reviews (1 / 3 / 7 /
  14 / 30 days) with LLM-generated conceptual questions and advisory feedback.

## Configuration
- `codeforcesTutor.apiUrl` (default: `http://127.0.0.1:8765`)
