"""Put evaluation results into the Results sheet of the test-set workbook.

    python scripts/fill_results.py --test-set "<path to G3 - Test Set and Results.xlsx>" results/<run>_<set>_<date>.csv

The files are the ones run_eval.py writes, in the Results sheet's columns. Each row is matched on Run and QID:
  - a new Run and QID is added;
  - one already in the sheet is replaced. If its answer is the same, scores typed in the sheet are kept; if the
    answer changed, the old scores are cleared (they scored another answer) and the script says so.
Scores can be filled the same way: a results file whose scoring columns are filled writes them into the sheet.
Every score must be one of the workbook's drop-down words (its hidden Lists sheet), as the Summary counts them.
--questions Q11,Q12 takes only those rows from the files (for example after a re-run of failed questions).

The rows are kept in the order of the Run list (Control, Baseline, v1, v2 ...), then by QID. Set and Question stay
the sheet's own formulas. Each row is made tall enough to show its longest cell (Excel's limit is 409.5 points),
and the workbook recalculates when it is opened, so the Summary sheet is up to date.

The workbook is changed by editing its sheet XML: drop-down lists, formulas, styles and the other sheets stay as
they are (saving it with a spreadsheet library would drop the drop-down lists). Close it in Excel first. A copy of
the workbook is kept in logs/workbook_backups/ before every change.
"""
from __future__ import annotations

import argparse
import csv
import html
import math
import os
import re
import shutil
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import LOG_DIR  # noqa: E402
from app.evaluation import RESULT_COLUMNS, SCORE_COLUMNS, qid_number  # noqa: E402

COLS = "ABCDEFGHIJKLMNO"                                   # the Results sheet, A = Run ... O = Reasoning
COL = dict(zip(RESULT_COLUMNS, COLS))
FORMULA_COLS = {"C": "Set", "D": "Question"}               # filled by the sheet's formulas from the QID
NUMBER_COLS = {"K", "L", "M"}                              # tokens and latency
LISTS = {"Run": "Run", "Accuracy": "Accuracy", "Groundedness": "Groundedness",   # Results column -> Lists header
         "Refusal behavior": "Refusal", "Completeness": "Completeness", "Failure category": "Failure"}
FIRST_ROW, LAST_ROW = 2, 501
LINE_PT, MIN_PT, MAX_PT = 18.75, 18.75, 409.5               # one line of the sheet's text; Excel's highest row
CHARS_PER_WIDTH = 0.90                                     # fitted to Excel's AutoFit, with a small margin
MAX_CELL = 32767                                           # Excel's limit for one cell
NOT_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
ROW = re.compile(r'<row r="(\d+)"([^>]*?)(?:/>|>(.*?)</row>)', re.S)
CELL = re.compile(r'<c r="([A-Z]+)(\d+)"([^>]*?)(?:/>|>(.*?)</c>)', re.S)


# ---------------------------------------------------------------------------- reading the workbook
def sheet_paths(z: zipfile.ZipFile) -> dict[str, str]:
    """Sheet name -> its XML file in the package."""
    wb = z.read("xl/workbook.xml").decode("utf-8")
    rels = z.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    target = {i: t for i, t in re.findall(r'<Relationship [^>]*?Id="([^"]+)"[^>]*?Target="([^"]+)"', rels)}
    target |= {i: t for t, i in re.findall(r'<Relationship [^>]*?Target="([^"]+)"[^>]*?Id="([^"]+)"', rels)}
    out = {}
    for name, rid in re.findall(r'<sheet [^>]*?name="([^"]+)"[^>]*?r:id="([^"]+)"', wb):
        t = target[rid].lstrip("/")
        out[html.unescape(name)] = t if t.startswith("xl/") else f"xl/{t}"
    return out


def _texts(xml: str) -> str:
    """The text of <t> elements (phonetic runs left out)."""
    xml = re.sub(r"<rPh\b.*?</rPh>", "", xml, flags=re.S)
    return "".join(html.unescape(t or "") for t in re.findall(r"<t(?:\s[^>]*)?/>|<t(?:\s[^>]*)?>(.*?)</t>", xml, re.S))


def shared_strings(z: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in z.namelist():
        return []
    return [_texts(si) for si in re.findall(r"<si>(.*?)</si>", z.read("xl/sharedStrings.xml").decode("utf-8"), re.S)]


def cell_value(attrs: str, inner: str | None, strings: list[str]):
    """The value of a cell as Python text or number ('' when empty); a formula gives its stored result."""
    inner = inner or ""
    kind = re.search(r'\bt="(\w+)"', attrs)
    kind = kind[1] if kind else "n"
    if kind == "inlineStr":
        return _texts(inner)
    v = re.search(r"<v>(.*?)</v>", inner, re.S)
    if v is None:
        return ""
    v = html.unescape(v[1])
    if kind == "s":
        return strings[int(v)]
    if kind in ("str", "e", "b") or v == "":
        return v
    try:
        num = float(v)
    except ValueError:
        return v
    return int(num) if num.is_integer() else num


def sheet_cells(xml: str, strings: list[str]) -> dict[int, dict[str, object]]:
    """Row number -> {column letter: value} of the filled cells."""
    out: dict[int, dict[str, object]] = {}
    for r, _attrs, inner in ROW.findall(xml):
        cells = {}
        for col, _n, attrs, cinner in CELL.findall(inner or ""):
            value = cell_value(attrs, cinner, strings)
            if value != "":
                cells[col] = value
        out[int(r)] = cells
    return out


def drop_down_words(z: zipfile.ZipFile, paths: dict[str, str], strings: list[str]) -> dict[str, set[str]]:
    """Results column -> the words its drop-down list allows (the hidden Lists sheet: one list per column)."""
    cells = sheet_cells(z.read(paths["Lists"]).decode("utf-8"), strings)
    header = {v: c for c, v in cells.get(1, {}).items()}
    return {col: {str(cells[r][header[name]]) for r in cells if r > 1 and header[name] in cells[r]}
            for col, name in LISTS.items()}


# ---------------------------------------------------------------------------- the rows
def read_results_file(path: Path, questions: set[str] | None) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in RESULT_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            sys.exit(f"{path.name} is not a results file of run_eval.py (missing: {', '.join(missing)}). Nothing written.")
        rows = [r for r in reader if r.get("Run") and r.get("QID")]
    for r in rows:
        r["QID"] = f"Q{qid_number(r['QID']):02d}"
    return [r for r in rows if questions is None or r["QID"] in questions]


def number(text):
    if text in (None, ""):
        return ""
    num = float(text)
    return int(num) if num.is_integer() else num


def record_from_file(row: dict) -> dict[str, object]:
    """A results-file row as {column letter: value}."""
    rec = {}
    for name, col in COL.items():
        value = (row.get(name) or "").strip("\r\n") if col not in NUMBER_COLS else number(row.get(name))
        if value != "":
            rec[col] = value
    return rec


def same(a, b) -> bool:
    """Equal as they are stored in the sheet (line breaks and characters XML cannot hold do not count)."""
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    norm = lambda v: NOT_XML.sub("", str(v).replace("\r\n", "\n")).strip()   # noqa: E731
    return norm(a) == norm(b)


def merge(sheet_rows: list[dict], files: list[tuple[Path, list[dict]]], words: dict[str, set[str]]):
    """The sheet's rows with the files' rows added or replacing theirs. Returns (rows, counts, messages)."""
    by_key: dict[tuple[str, str], dict] = {}
    for rec in sheet_rows:
        key = (str(rec["A"]), str(rec["B"]))
        if key in by_key:
            sys.exit(f"The Results sheet has {key[0]} {key[1]} twice. Remove one, then run this again. Nothing written.")
        by_key[key] = rec
    notes, counts = [], {"added": 0, "replaced": 0, "unchanged": 0}
    seen: set[tuple[str, str]] = set()
    for path, rows in files:
        for row in rows:
            new = record_from_file(row)
            key = (new["A"], new["B"])
            if key in seen:
                sys.exit(f"{key[0]} {key[1]} is in the files twice. Use --questions or one file per run. Nothing written.")
            seen.add(key)
            for name, col in COL.items():
                if name in LISTS and col in new and new[col] not in words[name]:
                    sys.exit(f"{path.name}, {key[0]} {key[1]}: '{new[col]}' is not one of the drop-down words for "
                             f"{name}: {sorted(words[name])}. Nothing written.")
            old = by_key.get(key)
            if old is None:
                counts["added"] += 1
            elif same(old.get("E", ""), new.get("E", "")):
                for name in SCORE_COLUMNS:                      # same answer: scores in the sheet are kept
                    col = COL[name]
                    if col not in new and col in old:
                        new[col] = old[col]
                counts["unchanged" if all(same(old.get(c, ""), new.get(c, "")) for c in COLS if c not in FORMULA_COLS)
                       else "replaced"] += 1
            else:
                counts["replaced"] += 1
                cleared = [n for n in SCORE_COLUMNS if COL[n] in old and COL[n] not in new]
                if cleared:
                    notes.append(f"{key[0]} {key[1]}: new answer, so its old scores were cleared ({', '.join(cleared)}).")
            for col, name in FORMULA_COLS.items():             # what the formulas will show (for the row height)
                new[col] = row.get(name, "") or (old or {}).get(col, "")
            by_key[key] = new
    return list(by_key.values()), counts, notes


# ---------------------------------------------------------------------------- row heights
def wrapped_lines(text, width: float) -> int:
    """Lines a wrapped cell needs (greedy word wrap, average character width)."""
    per = max(1, int(width * CHARS_PER_WIDTH))
    total = 0
    for para in str(text).split("\n"):
        count, cur = 1, 0
        for word in para.split(" "):
            w = len(word)
            if cur == 0:
                cur = w
            elif cur + 1 + w <= per:
                cur += 1 + w
            else:
                count, cur = count + 1, w
            if cur > per:                                       # a word longer than the line is broken
                count += math.ceil(cur / per) - 1
                cur = cur - (math.ceil(cur / per) - 1) * per
        total += count
    return total


def row_height(rec: dict, widths: dict[str, float]) -> float:
    lines = max([wrapped_lines(v, widths.get(c, 8.43)) for c, v in rec.items() if v != ""] or [1])
    return min(MAX_PT, max(MIN_PT, lines * LINE_PT))


def column_widths(xml: str) -> dict[str, float]:
    widths = {}
    for tag in re.findall(r"<col\b[^>]*>", xml):
        a = dict(re.findall(r'(\w+)="([^"]*)"', tag))
        if "width" in a:
            for i in range(int(a["min"]), min(int(a["max"]), len(COLS)) + 1):
                widths[COLS[i - 1]] = float(a["width"])
    return widths


# ---------------------------------------------------------------------------- writing
def xml_text(value) -> str:
    text = NOT_XML.sub("", str(value).replace("\r\n", "\n"))
    if len(text) > MAX_CELL:
        text = text[:MAX_CELL - 40] + " ... (cut at Excel's cell limit)"
    return escape(text)


def new_cell(col: str, r: int, attrs: str, inner: str | None, value) -> str:
    """The cell with its style kept; formula cells keep their formula and get the value it will show."""
    ref = f"{col}{r}"
    attrs = re.sub(r'\s+t="\w+"', "", attrs)
    formula = re.search(r"<f\b[^>]*/>|<f\b.*?</f>", inner or "", re.S)
    if formula:
        return f'<c r="{ref}"{attrs} t="str">{formula[0]}<v>{xml_text(value)}</v></c>'
    if value == "":
        return f'<c r="{ref}"{attrs}/>'
    if isinstance(value, (int, float)):
        return f'<c r="{ref}"{attrs}><v>{value}</v></c>'
    return f'<c r="{ref}"{attrs} t="inlineStr"><is><t xml:space="preserve">{xml_text(value)}</t></is></c>'


def write_row(match: re.Match, records: dict[int, dict], widths: dict[str, float], had_content: set[int]) -> str:
    r = int(match[1])
    if not FIRST_ROW <= r <= LAST_ROW or (r not in records and r not in had_content):
        return match[0]                                     # rows that stay empty are not touched
    rec = records.get(r, {})
    cells = {col: (attrs, inner) for col, _n, attrs, inner in CELL.findall(match[3] or "")}
    style = re.search(r'\ss="\d+"', cells.get("A", next(iter(cells.values()), ("", None)))[0])
    style = style[0] if style else ""                       # for a missing cell: the row's own style
    body = "".join(new_cell(col, r, *cells.get(col, (style, None)), rec.get(col, "")) for col in COLS)
    extra = "".join(f'<c r="{col}{r}"{a}' + (f">{i}</c>" if i else "/>") for col, (a, i) in cells.items()
                    if col not in COLS)                         # any cell right of O is kept as it is
    attrs = match[2]
    height = f"{row_height(rec, widths):g}" if rec else f"{MIN_PT:g}"
    attrs = re.sub(r'\sht="[\d.]+"', f' ht="{height}"', attrs) if ' ht="' in attrs else f'{attrs} ht="{height}"'
    return f'<row r="{r}"{attrs}>{body}{extra}</row>'


def fill(book: Path, result_files: list[Path], wanted: set[str] | None = None, dry_run: bool = False,
         backup_dir: Path = LOG_DIR / "workbook_backups", print=print) -> int:
    """Put the rows of the results files into the workbook's Results sheet (see the top of this file)."""
    with zipfile.ZipFile(book) as z:
        paths = sheet_paths(z)
        strings = shared_strings(z)
        xml = z.read(paths["Results"]).decode("utf-8")
        words = drop_down_words(z, paths, strings)
    cells = sheet_cells(xml, strings)
    sheet_rows = []
    for r in range(FIRST_ROW, LAST_ROW + 1):
        rec = {c: v for c, v in cells.get(r, {}).items() if c in COLS}
        if rec.get("A") and rec.get("B"):
            sheet_rows.append(rec)
        elif any(c not in FORMULA_COLS for c in rec):
            print(f"Row {r} of the Results sheet has content but no Run or QID. Fix it first. Nothing written.")
            return 1

    files = [(p, read_results_file(p, wanted)) for p in result_files]
    rows, counts, notes = merge(sheet_rows, files, words)
    if len(rows) > LAST_ROW - FIRST_ROW + 1:
        print(f"{len(rows)} rows do not fit in the Results sheet (rows {FIRST_ROW}-{LAST_ROW}). Nothing written.")
        return 1
    order = [w for w in ("Control", "Baseline", "v1", "v2", "v3", "v4", "Benchmark") if w in words["Run"]]
    run_order = {name: i for i, name in enumerate(order + sorted(words["Run"] - set(order)))}
    rows.sort(key=lambda rec: (run_order.get(rec["A"], 99), qid_number(rec["B"])))
    records = {FIRST_ROW + i: rec for i, rec in enumerate(rows)}

    for p, file_rows in files:
        print(f"{p.name}: {len(file_rows)} row(s)")
    per_run = {}
    for rec in rows:
        per_run[rec["A"]] = per_run.get(rec["A"], 0) + 1
    print(f"Added {counts['added']}, replaced {counts['replaced']}, unchanged {counts['unchanged']}. Results sheet: "
          + ", ".join(f"{k} {v}" for k, v in per_run.items()) + f" (rows {FIRST_ROW}-{FIRST_ROW + len(rows) - 1}).")
    for n in notes:
        print("  " + n)
    if dry_run:
        print("Dry run: nothing written.")
        return 0

    widths = column_widths(xml)
    had_content = {r for r, c in cells.items() if any(v != "" for v in c.values())}
    new_xml = ROW.sub(lambda m: write_row(m, records, widths, had_content), xml)
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / f"{book.stem} {datetime.now():%Y%m%d_%H%M%S_%f}.xlsx"
    shutil.copyfile(book, backup)
    tmp = book.with_name(book.name + ".tmp")
    with zipfile.ZipFile(book) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == paths["Results"]:
                data = new_xml.encode("utf-8")
            elif item.filename == "xl/workbook.xml":           # recalculate when opened (Summary, Set, Question)
                wbxml = data.decode("utf-8")
                if "fullCalcOnLoad" not in wbxml:
                    wbxml = re.sub(r"<calcPr\b", '<calcPr fullCalcOnLoad="1"', wbxml, count=1) if "<calcPr" in wbxml \
                        else wbxml.replace("</workbook>", '<calcPr fullCalcOnLoad="1"/></workbook>')
                data = wbxml.encode("utf-8")
            dst.writestr(item, data)
    try:
        tmp.replace(book)
    except PermissionError:
        tmp.unlink(missing_ok=True)
        print("The workbook is open in another program. Close it and run this again. Nothing written.")
        return 1
    print(f"Written to {book.name}. Copy of the workbook before the change: {backup}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", type=Path, help="results files of run_eval.py")
    ap.add_argument("--test-set", default=os.environ.get("BIZLOCATE_TEST_SET"), help="path to the test-set .xlsx")
    ap.add_argument("--questions", help="only these QIDs from the files, e.g. Q11,Q12")
    ap.add_argument("--dry-run", action="store_true", help="show what would change, write nothing")
    args = ap.parse_args()
    if not args.test_set or not Path(args.test_set).exists():
        print("Give the test-set workbook with --test-set (or set BIZLOCATE_TEST_SET).")
        return 1
    missing = [str(p) for p in args.files if not p.exists()]
    if missing:
        print(f"Not found: {', '.join(missing)}")
        return 1
    wanted = {f"Q{qid_number(q):02d}" for q in args.questions.split(",")} if args.questions else None
    return fill(Path(args.test_set), args.files, wanted, args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
