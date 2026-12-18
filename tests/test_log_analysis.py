"""The analysis of the saved questions (app/log_analysis.py), on a small made-up record."""
from app import log_analysis


def _row(asked_at: str, account: str | None, session: str, citations=(), **rec) -> dict:
    record = {"citations": [{"id": c} for c in citations], **rec}
    return {"asked_at": asked_at, "username": account, "session_id": session, "version": rec.get("version", "v4"),
            "model": "gemini-test", "question": f"question at {asked_at}", "answer": "answer",
            "follow_up": rec.get("follow_up", False), "latency_s": rec.get("latency_s", 2.0), "input_tokens": 1000,
            "output_tokens": 100, "cost_usd": rec.get("cost_usd", 0.0002), "record": record}


ROWS = [
    _row("2026-12-16T08:00:00Z", "Person A", "a1", ["T1"]),                       # 11:00 Bahrain, 16/12
    _row("2026-12-16T08:05:00Z", "Person A", "a1", ["T1", "P4"], follow_up=True),
    _row("2026-12-16T21:30:00Z", "Person B", "b1", ["P2"], latency_s=6.0),       # 00:30 Bahrain, 17/12
    _row("2026-12-17T09:00:00Z", "Person B", "b1", [], refused=True),
    _row("2026-12-17T10:00:00Z", None, "x1", [], error="503 busy", latency_s=None, cost_usd=0.0),
    _row("2026-12-17T11:00:00Z", "Person A", "a2", ["T2"], fallback_from="main", unknown_citations=["T9"]),
]


def test_kind_of_question():
    assert log_analysis.kind({"citations": [{"id": "T1"}]}) == "Data"
    assert log_analysis.kind({"citations": [{"id": "P3"}]}) == "Documents"
    assert log_analysis.kind({"citations": [{"id": "T1"}, {"id": "P3"}]}) == "Data + documents"
    assert log_analysis.kind({"refused": True, "citations": []}) == "Declined"
    assert log_analysis.kind({"error": "busy", "refused": True}) == "Failed"
    assert log_analysis.kind({"citations": []}) == "No citation"


def test_summary_of_the_record():
    s = log_analysis.summary(log_analysis.frame(ROWS))
    assert (s["questions"], s["accounts"], s["conversations"], s["days"]) == (6, 2, 4, 2)
    assert s["per_day"] == 3.0 and s["failed"] == 1 and s["backup_model"] == 1 and s["citation_warnings"] == 1
    assert round(s["declined_share"], 3) == round(1 / 6, 3) and round(s["follow_up_share"], 3) == round(1 / 6, 3)
    assert s["median_latency_s"] == 2.0 and s["slowest_latency_s"] == 6.0      # failed requests left out
    assert round(s["cost_per_1000_usd"], 4) == round(0.001 / 6 * 1000, 4)


def test_days_are_bahrain_days():
    t = log_analysis.per_day(log_analysis.frame(ROWS))
    assert [str(d) for d in t.index] == ["2026-12-16", "2026-12-17"]          # 21:30 UTC is already the 17th
    assert t.loc[t.index[0]].sum() == 2 and t.loc[t.index[1]].sum() == 4
    assert list(t.columns) == ["Data", "Documents", "Data + documents", "Declined", "Failed"]


def test_tables_by_kind_version_and_account():
    df = log_analysis.frame(ROWS)
    kinds = log_analysis.by_kind(df).set_index("kind")["questions"].to_dict()
    assert kinds == {"Data": 2, "Documents": 1, "Data + documents": 1, "Declined": 1, "Failed": 1}
    assert log_analysis.by_version(df)["questions"].tolist() == [6]
    accounts = log_analysis.by_account(df).set_index("account")
    assert accounts.loc["Person A", "questions"] == 3 and accounts.loc["Person A", "conversations"] == 2
    assert accounts.loc["Person B", "declined"] == 1 and "(no sign-in)" in accounts.index


def test_empty_record():
    df = log_analysis.frame([])
    assert log_analysis.summary(df) == {"questions": 0}
    assert log_analysis.per_day(df).empty and log_analysis.by_kind(df).empty
