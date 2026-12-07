"""Check that every quoted piece of the test set's ground truths is in the sources, word for word.

    python scripts/check_ground_truth.py --test-set "<path to G3 - Test Set and Results.xlsx>"

A ground-truth answer gives document rules in the source's exact words, inside straight double quotes ("...").
Each quoted piece must appear in the text of a document cited in its Source location ([D1] ... [D6]; any document
if none is cited), or be a value or field name of a dataset in data/raw. Spaces and line breaks count as one space.
Figures are checked by computing them from data/raw, not by this script.

Only DEVELOPMENT rows are checked. The held-out ground truths are checked once the last version is fixed,
before the final evaluation: add --final and type FINAL EVALUATION when asked.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

from app.config import ROOT  # noqa: E402
from app.documents import load_pages, page_text  # noqa: E402
from app.evaluation import SET_DEV, SET_HELD, SHEET  # noqa: E402

RAW = ROOT / "data" / "raw"
QUOTED = re.compile(r'"([^"]+)"')
DOC_TAG = re.compile(r"\[(D\d+a?)\]")


def one_line(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def document_texts() -> dict[str, str]:
    """Each document's text as the tool reads it, all pages joined, spaces and line breaks as one space."""
    parts: dict[str, list[str]] = {}
    for page in load_pages():
        parts.setdefault(page.doc, []).append(page_text(page))
    return {doc: one_line(" ".join(texts)) for doc, texts in parts.items()}


def dataset_values() -> set[str]:
    """Every field name and cell value of the raw datasets."""
    values: set[str] = set()
    for f in sorted(RAW.glob("*.csv")):
        df = pd.read_csv(f, dtype=str, encoding="utf-8-sig")
        values |= {str(c).strip() for c in df.columns}
        for c in df.columns:
            values |= set(df[c].dropna().str.strip())
    return values


def quotes_not_found(answer: str, source: str, docs: dict[str, str], values: set[str]) -> tuple[int, list[str]]:
    """(number of quoted pieces in the answer, the pieces found in none of the cited sources)."""
    cited = DOC_TAG.findall(source) or list(docs)
    quotes = QUOTED.findall(answer)
    missing = [q for q in quotes
               if one_line(q) not in values and not any(one_line(q) in docs.get(d, "") for d in cited)]
    return len(quotes), missing


def ground_truth_rows(path: Path, final: bool) -> list[tuple[str, str, str]]:
    """(QID, ground-truth answer, source location) of the filled rows. Held-out rows are skipped,
    before their text is read, unless final is True."""
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    rows = wb[SHEET].iter_rows(values_only=True)
    header = [str(h).strip() if h is not None else "" for h in next(rows)]
    col = {name: header.index(name) for name in ("QID", "Ground-truth answer", "Source location", "Set")}
    out = []
    for row in rows:
        qset = row[col["Set"]]
        if qset not in (SET_DEV, SET_HELD) or (qset == SET_HELD and not final):
            continue
        out.append((str(row[col["QID"]]), str(row[col["Ground-truth answer"]] or ""),
                    str(row[col["Source location"]] or "")))
    wb.close()
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--test-set", default=os.environ.get("BIZLOCATE_TEST_SET"), help="path to the test-set .xlsx")
    ap.add_argument("--final", action="store_true", help="FINAL EVALUATION ONLY: also check the held-out rows")
    args = ap.parse_args()
    if not args.test_set or not Path(args.test_set).exists():
        print("Give the test-set spreadsheet with --test-set (or set BIZLOCATE_TEST_SET).")
        return 1
    if args.final:
        typed = input("The held-out ground truths are checked only after the last version is fixed.\n"
                      "Type FINAL EVALUATION to continue: ")
        if typed.strip() != "FINAL EVALUATION":
            print("Stopped. Nothing was checked.")
            return 1
    docs, values = document_texts(), dataset_values()
    total = bad = 0
    for qid, answer, source in ground_truth_rows(Path(args.test_set), args.final):
        n, missing = quotes_not_found(answer, source, docs, values)
        total += n
        bad += len(missing)
        print(f"{qid}: {n} quoted piece(s)" + (f", NOT FOUND: {len(missing)}" if missing else ""))
        for q in missing:
            print(f'    not found: "{q}"')
    print(f"\n{total} quoted pieces checked; not found in the cited sources: {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
