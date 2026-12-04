"""Tests for F10 (the structured query log) and the held-out protection of the evaluation runs.
The test spreadsheet here is made up: the real test-set questions are never used in tests."""
import pytest

from app import query_log
from app.assistant import Answer
from app.evaluation import load_test_set, with_parents


def test_query_log_round_trip(tmp_path):
    path = tmp_path / "log.jsonl"
    a = Answer(question="Q?", text="A [P1].", cited=["P1"], timestamp="2026-11-19T10:00:00")
    query_log.append(a.log_record(), path)
    query_log.append(a.log_record(), path)
    path.open("a", encoding="utf-8").write("not json\n")         # a damaged line is skipped
    records = query_log.read(path)
    assert len(records) == 2 and records[0]["question"] == "Q?"
    df = query_log.to_frame(records)
    assert {"question", "answer", "citations", "latency_s", "input_tokens", "output_tokens"} <= set(df.columns)


@pytest.fixture
def fake_test_set(tmp_path):
    """A made-up workbook in the course template's layout (the real questions are never used in tests)."""
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Test Set"
    ws.append(["QID", "Question", "Ground-truth answer", "Source location", "Set", "Type"])
    ws.append(["Q01", "Made-up question one?", "x", "y", "Development", "Direct lookups"])
    ws.append(["Q02", "SECRET held-out question?", "x", "y", "Held-out", "Answerable only from the documents"])
    ws.append(["Q03", "Made-up follow-up?", "x", "y", "Development", "Requiring information to be combined"])
    ws.append(["Q04", None, None, None, None, None])               # an empty template row
    path = tmp_path / "test_set.xlsx"
    wb.save(path)
    (tmp_path / "follow_ups.csv").write_text("QID,Follow-up of\nQ03,Q01\n", encoding="utf-8")
    return path


def test_held_out_questions_are_not_loaded_by_default(fake_test_set):
    qs = load_test_set(fake_test_set, follow_ups=fake_test_set.parent / "follow_ups.csv")
    assert [q.number for q in qs] == [1, 3]
    assert [q.type for q in qs] == ["DIR", "COM"]
    assert all("SECRET" not in q.question for q in qs)
    assert [q.number for q in load_test_set(fake_test_set, allow_held_out=True, follow_ups=fake_test_set.parent / "follow_ups.csv")] == [1, 2, 3]


def test_follow_up_brings_its_parent(fake_test_set):
    qs = load_test_set(fake_test_set, follow_ups=fake_test_set.parent / "follow_ups.csv")
    picked = with_parents([q for q in qs if q.number == 3], qs)
    assert [q.number for q in picked] == [1, 3]
