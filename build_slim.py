"""Stage 0: build the slim Codeforces dataset.

Reads the `default` subset of open-r1/codeforces, keeps only the columns the
tutor needs, merges the train and test splits, prints a few counts, and
writes one Parquet file plus a dataset card into data/slim/.

Run:  python build_slim.py --peek     (show 3 rows and stop)
      python build_slim.py            (build the file)

Uploading is a separate, manual step. See the README.
"""

import argparse
from pathlib import Path

from datasets import Dataset, load_dataset

SOURCE = "open-r1/codeforces"
SUBSET = "default"
# The exact version of the original that this file was built from. Pinning it
# means a re-run gives the same result even if the original changes later.
REVISION = "fbe3f6e903ee854eec2e69e9d96d0306cde59baf"
SPLITS = ["train", "test"]

KEEP = [
    "id", "aliases", "contest_id", "contest_name", "contest_start_year",
    "index", "title", "description", "input_format", "output_format",
    "interaction_format", "note", "examples", "editorial", "rating", "tags",
    "time_limit", "memory_limit",
]

OUT_DIR = Path("data/slim")
OUT_FILE = OUT_DIR / "problems.parquet"
CARD_FILE = OUT_DIR / "README.md"


def open_split(split):
    """Open one split in streaming mode with only the kept columns.

    Streaming reads rows over the network instead of downloading the files.
    Parquet stores each column separately, so asking for a few columns means
    the big test-case columns are never fetched.
    """
    return load_dataset(
        SOURCE, SUBSET, split=split, streaming=True,
        columns=KEEP, revision=REVISION,
    )


def is_empty(value):
    """True for a missing value or a string with nothing but spaces."""
    return value is None or (isinstance(value, str) and value.strip() == "")


def peek(count=3):
    """Print the first few rows, with long values cut short."""
    for number, row in enumerate(open_split("test")):
        if number >= count:
            break
        print(f"--- row {number}")
        for name, value in row.items():
            print(f"{name}: {repr(value)[:120]}")


def collect_rows():
    """Read every row of every split into one list, and keep the column types."""
    rows = []
    features = None
    for split in SPLITS:
        stream = open_split(split)
        features = stream.features
        before = len(rows)
        rows.extend(stream)
        print(f"{split}: {len(rows) - before} rows")
    return rows, features


def count_stats(rows):
    """Count the things later stages need to know about."""
    ids = [row["id"] for row in rows]
    return {
        "rows": len(rows),
        "duplicate_ids": len(ids) - len(set(ids)),
        "empty_rating": sum(is_empty(row["rating"]) for row in rows),
        "empty_editorial": sum(is_empty(row["editorial"]) for row in rows),
        "empty_description": sum(is_empty(row["description"]) for row in rows),
    }


def write_card(stats, size_mb):
    """Write the dataset card: credit, license, and what was removed."""
    kept = ", ".join(f"`{name}`" for name in KEEP)
    CARD_FILE.write_text(f"""---
license: cc-by-4.0
language:
- en
pretty_name: Codeforces problems (slim)
---

# Codeforces problems (slim)

Problem statements, editorials, ratings and tags for {stats["rows"]} Codeforces
problems in one {size_mb:.0f} MB Parquet file.

## Source and credit

This is a reduced copy of [`{SOURCE}`](https://huggingface.co/datasets/{SOURCE})
(`{SUBSET}` subset, revision `{REVISION}`), created by the Open-R1 project
from problems published on [Codeforces](https://codeforces.com).

## License

The original's card text says ODC-By 4.0 and its license tag says CC BY 4.0.
Both require attribution. This copy is shared under the same terms.

## Changes from the original

- The `train` and `test` splits are merged into one `train` split.
- Kept columns: {kept}.
- Removed: every other column. These are the test-case and execution
  columns (`official_tests`, `generated_checker`, `testset_size`, and the
  rest), which make up most of the original's size.
- No row was removed and no value was edited.

## Counts

| | |
|---|---|
| Problems | {stats["rows"]} |
| Without a rating | {stats["empty_rating"]} |
| Without an editorial | {stats["empty_editorial"]} |
| Without a statement | {stats["empty_description"]} |
""")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--peek", action="store_true", help="show 3 rows and stop")
    args = parser.parse_args()

    if args.peek:
        peek()
        return

    rows, features = collect_rows()
    stats = count_stats(rows)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # Passing the original's features keeps column types the same, even for
    # columns where the first rows happen to be empty.
    Dataset.from_list(rows, features=features).to_parquet(OUT_FILE)
    size_mb = OUT_FILE.stat().st_size / 1_000_000
    write_card(stats, size_mb)

    for name, value in stats.items():
        print(f"{name}: {value}")
    print(f"file size: {size_mb:.1f} MB  ({OUT_FILE})")


if __name__ == "__main__":
    main()
