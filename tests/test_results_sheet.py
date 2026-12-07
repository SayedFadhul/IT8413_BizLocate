"""Tests for the evaluation output: the Results sheet's columns (run_eval.py) and putting them into the
workbook (fill_results.py). The workbook here is made up in the course template's layout: the real test-set
questions are never used in tests."""
import csv
import importlib.util
import zipfile
from pathlib import Path

import openpyxl
import pytest

from app.assistant import Answer
from app.evaluation import RESULT_COLUMNS, SCORE_COLUMNS, result_row
from app.evaluation import TestQuestion as Question

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("fill_results", ROOT / "scripts" / "fill_results.py")
fill_results = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fill_results)


def made_up_answer() -> Answer:
    a = Answer(question="Made-up question?", text="Two shops [T1]. The rule [P1]. Something else [P9].",
               cited=["T1", "P1", "P9"])
    a.passages = [{"id": "P1", "doc": "D9", "title": "D9 Made-up guide, p. 3", "pages": [3], "score": 0.71,
                   "text": "The passage text."},
                  {"id": "P2", "doc": "D9", "title": "D9 Made-up guide, p. 4", "pages": [4], "score": 0.65,
                   "text": "Sent but not cited."}]
    a.tool_results = [{"id": "T1", "function": "count_businesses", "arguments": {"governorate": "Capital"},
                       "result": {"count": 2}, "rows": [{"block": 101, "count": 2}], "source": "[XX] made-up data",
                       "notes": ["A note."]}]
    a.usage.input_tokens, a.usage.output_tokens, a.usage.embed_tokens = 1000, 50, 12
    a.latency_s, a.usage.wait_seconds = 7.46, 3.0
    return a


def test_results_row_has_the_sheet_columns_and_the_lab_measures():
    q = Question(number=7, set="Development", type="DIR", follow_up_of=None, question="Made-up question?")
    assert result_row("control", q, made_up_answer())[0] == "Control"          # the workbook's run names
    v3 = dict(zip(RESULT_COLUMNS, result_row("v3", q, made_up_answer())))   # later versions: same as v1
    assert v3["Run"] == "v3" and v3["Citation (as produced)"].startswith("[T1] count_businesses")
    row = dict(zip(RESULT_COLUMNS, result_row("v1", q, made_up_answer())))
    assert (row["Run"], row["QID"], row["Set"], row["Question"]) == ("v1", "Q07", "Development", "Made-up question?")
    assert row["Input tokens"] == 1000                 # generation prompt tokens only (no embedding tokens)
    assert row["Latency (seconds)"] == 4.5             # the 3 s rate-limit wait is left out
    assert all(row[c] == "" for c in SCORE_COLUMNS)    # scoring is left to the group
    cited = row["Citation (as produced)"]
    assert cited.startswith("[T1] count_businesses: [XX] made-up data\ncount = 2\nblock = 101; count = 2\nNote: A note.")
    assert "[P1] D9 Made-up guide, p. 3\nThe passage text." in cited
    assert "[P9] not one of the passages" in cited and "Sent but not cited." not in cited
    a = made_up_answer()
    a.passages[0]["block"] = "[P1] D9 Made-up guide, p. 3\nNote: An amendment note.\nThe passage text."
    assert "[P1] D9 Made-up guide, p. 3\nNote: An amendment note.\nThe passage text." in result_row("v1", q, a)[5]


def test_control_and_baseline_list_the_sources_their_answer_names():
    from app.evaluation import mentioned_sources
    q = Question(number=30, set="Development", type="DIR", follow_up_of=None, question="Made-up question?")
    a = Answer(question="Made-up question?",
               text="From the **[AR] Area** dataset and [POP]; DOCUMENT D2, page 5 and (D4, pp. 30–31), again [AR], D6.")
    assert mentioned_sources(a.text) == "[AR]\n[POP]\n[D2] p. 5\n[D4] p. 30–31\n[D6]"
    assert dict(zip(RESULT_COLUMNS, result_row("baseline", q, a)))["Citation (as produced)"].startswith("[AR]\n[POP]")
    assert mentioned_sources("About 175 square kilometres, under Decree No. 27 of 2015.") == ""


def test_wrapped_lines():
    assert fill_results.wrapped_lines("short", 40) == 1
    assert fill_results.wrapped_lines("one\ntwo\n\nfour", 40) == 4
    assert fill_results.wrapped_lines("word " * 40, 20) > 8          # 200 characters in an 18-character line


# ---------------------------------------------------------------------------- a made-up workbook
LISTS = [["Direct lookups"], ["Development", "Held-out"], ["Control", "Baseline", "v1", "v2", "v3", "v4", "Benchmark"],
         ["Correct", "Partially correct", "Incorrect"], ["Grounded", "Ungrounded", "Not applicable"],
         ["Answered an answerable question", "Correct refusal", "Declined an answerable question",
          "Answered an unanswerable question"], ["Complete", "Partial", "Not addressed"],
         ["Retrieval returned the wrong passage", "Other cause (described in Reasoning)"]]


@pytest.fixture
def book(tmp_path):
    wb = openpyxl.Workbook()
    ts = wb.active
    ts.title = "Test Set"
    ts.append(["QID", "Question", "Ground-truth answer", "Source location", "Set", "Type"])
    ts.append(["Q01", "Made-up one?", "x", "y", "Development", "Direct lookups"])
    ts.append(["Q02", "Made-up two?", "x", "y", "Development", "Direct lookups"])
    rs = wb.create_sheet("Results")
    rs.append(RESULT_COLUMNS)
    for r in range(2, 502):
        rs[f"C{r}"] = f"=IF(B{r}=\"\",\"\",IFERROR(INDEX('Test Set'!$E$2:$E$61,MATCH(B{r},'Test Set'!$A$2:$A$61,0)),\"QID not found\"))"
        rs[f"D{r}"] = f"=IF(B{r}=\"\",\"\",IFERROR(INDEX('Test Set'!$B$2:$B$61,MATCH(B{r},'Test Set'!$A$2:$A$61,0)),\"\"))"
    for col, w in zip("ABCDEFGHIJKLMNO", [12, 8, 15, 38, 48, 40, 17, 18, 26, 18, 16, 17, 21, 34, 42]):
        rs.column_dimensions[col].width = w
    lists = wb.create_sheet("Lists")
    lists.append(["Type", "Set", "Run", "Accuracy", "Groundedness", "Refusal", "Completeness", "Failure"])
    for i in range(max(map(len, LISTS))):
        lists.append([v[i] if i < len(v) else None for v in LISTS])
    path = tmp_path / "book.xlsx"
    wb.save(path)
    return path


def results_file(path: Path, rows: list[dict]) -> Path:
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=RESULT_COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in RESULT_COLUMNS})
    return path


def row(run, qid, answer, **scores):
    return {"Run": run, "QID": qid, "Set": "Development", "Question": f"Made-up {qid}?", "Answer (as produced)": answer,
            "Input tokens": 1200, "Output tokens": 80, "Latency (seconds)": 2.5, **scores}


def fill(book, tmp_path, rows, name="r.csv", messages=None):
    out = messages if messages is not None else []
    code = fill_results.fill(book, [results_file(tmp_path / name, rows)], backup_dir=tmp_path / "backups",
                             print=out.append)
    assert code == 0, out
    return openpyxl.load_workbook(book)["Results"]


def values(ws, r):
    return [ws[f"{c}{r}"].value for c in "ABEGKM"]


def test_fill_adds_sorts_and_keeps_the_formulas(book, tmp_path):
    long_answer = "A long answer line.\n" * 30
    ws = fill(book, tmp_path, [row("v1", "Q02", "Answer two."), row("v1", "Q01", long_answer)])
    assert values(ws, 2) == ["v1", "Q01", long_answer.strip("\n"), None, 1200, 2.5]
    assert values(ws, 3)[:3] == ["v1", "Q02", "Answer two."]
    assert ws["C2"].value.startswith('=IF(B2="",""') and ws["D3"].value.startswith('=IF(B3="",""')
    assert ws.row_dimensions[2].height > 18.75 * 25 / 2 and ws.row_dimensions[3].height == 18.75
    assert ws.row_dimensions[2].height <= 409.5                           # Excel's highest row
    ws = fill(book, tmp_path, [row("Control", "Q01", "Control answer.")], name="c.csv")
    assert [values(ws, r)[:2] for r in (2, 3, 4)] == [["Control", "Q01"], ["v1", "Q01"], ["v1", "Q02"]]
    assert ws["C3"].value.startswith('=IF(B3="",""')                     # each row keeps its own formula
    with zipfile.ZipFile(book) as z:
        assert 'fullCalcOnLoad="1"' in z.read("xl/workbook.xml").decode()
    assert len(list((tmp_path / "backups").iterdir())) == 2               # a copy before each change


def test_scores_are_written_kept_and_cleared(book, tmp_path):
    fill(book, tmp_path, [row("v1", "Q01", "Answer one."), row("v1", "Q02", "Answer two.")])
    ws = fill(book, tmp_path, [row("v1", "Q01", "Answer one.", **{"Accuracy": "Correct", "Groundedness": "Grounded",
                                                               "Reasoning": "Matches the ground truth."})])
    assert values(ws, 2)[3] == "Correct" and ws["O2"].value == "Matches the ground truth."
    ws = fill(book, tmp_path, [row("v1", "Q01", "Answer one.")])          # same answer: the scores stay
    assert values(ws, 2)[3] == "Correct"
    messages = []
    ws = fill(book, tmp_path, [row("v1", "Q01", "A different answer.")], messages=messages)
    assert values(ws, 2)[3] is None and ws["O2"].value is None             # new answer: old scores cleared
    assert any("old scores were cleared" in m for m in messages)
    assert ws["E3"].value == "Answer two."                                 # other rows untouched


def test_wrong_drop_down_word_stops_without_writing(book, tmp_path):
    before = book.read_bytes()
    with pytest.raises(SystemExit):
        fill(book, tmp_path, [row("v1", "Q01", "Answer.", **{"Accuracy": "Mostly right"})])
    with pytest.raises(SystemExit):
        fill(book, tmp_path, [row("v9", "Q01", "Answer.")])                # not a run of the template
    assert book.read_bytes() == before


def test_only_the_chosen_questions(book, tmp_path):
    path = results_file(tmp_path / "rerun.csv", [row("v1", "Q01", "Parent again."), row("v1", "Q02", "Re-run.")])
    assert fill_results.fill(book, [path], wanted={"Q02"}, backup_dir=tmp_path / "b", print=lambda *_: None) == 0
    ws = openpyxl.load_workbook(book)["Results"]
    assert values(ws, 2)[:3] == ["v1", "Q02", "Re-run."] and ws["B3"].value is None
