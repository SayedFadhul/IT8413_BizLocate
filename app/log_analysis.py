"""Enhancement - analysis of the accumulated record (the questions saved in the database).

From the saved questions it shows how much the tool is used (questions per day, accounts, conversations), what
people ask (data, documents, both, or something the sources cannot answer), how well it runs (response time,
failed requests, answers from the backup model, citation-check warnings) and what it costs. Times are Bahrain time.
"""
from __future__ import annotations

import pandas as pd

from app.storage import BAHRAIN

KINDS = ["Data", "Documents", "Data + documents", "Declined", "No citation", "Failed"]
COLUMNS = ["asked", "day", "account", "session_id", "version", "model", "kind", "follow_up", "latency_s",
           "input_tokens", "output_tokens", "cost_usd", "backup_model", "citation_warning", "question", "answer"]


def kind(record: dict) -> str:
    """What a question needed, from its answer: figures [T..], passages [P..], both, or a refusal."""
    if record.get("error"):
        return "Failed"
    if record.get("refused"):
        return "Declined"
    ids = [c.get("id", "") for c in record.get("citations") or [] if isinstance(c, dict)]
    data, docs = any(i.startswith("T") for i in ids), any(i.startswith("P") for i in ids)
    if data and docs:
        return "Data + documents"
    return "Data" if data else "Documents" if docs else "No citation"


def frame(rows: list[dict]) -> pd.DataFrame:
    """One row per saved question (storage.question_rows) with the fields the analysis uses."""
    out = []
    for r in rows:
        rec = r.get("record") or {}
        asked = pd.Timestamp(r["asked_at"]).tz_convert(BAHRAIN)
        out.append({
            "asked": asked, "day": asked.date(), "account": r.get("username") or "(no sign-in)",
            "session_id": r.get("session_id") or "", "version": r.get("version") or "", "model": r.get("model") or "",
            "kind": kind(rec), "follow_up": bool(r.get("follow_up")), "latency_s": r.get("latency_s"),
            "input_tokens": r.get("input_tokens"), "output_tokens": r.get("output_tokens"),
            "cost_usd": r.get("cost_usd") or 0.0, "backup_model": bool(rec.get("fallback_from")),
            "citation_warning": bool(rec.get("unknown_citations")), "question": r.get("question") or "",
            "answer": r.get("answer") or "",
        })
    return pd.DataFrame(out, columns=COLUMNS)


def summary(df: pd.DataFrame) -> dict:
    """The headline figures of the record."""
    if df.empty:
        return {"questions": 0}
    answered = df[df["kind"] != "Failed"]
    days = df["day"].nunique()
    return {
        "questions": len(df),
        "accounts": int(df.loc[df["account"] != "(no sign-in)", "account"].nunique()),
        "conversations": len(df[["account", "session_id"]].drop_duplicates()),
        "days": days,
        "first_day": df["day"].min(),
        "last_day": df["day"].max(),
        "per_day": len(df) / days,
        "declined_share": float((df["kind"] == "Declined").mean()),
        "failed": int((df["kind"] == "Failed").sum()),
        "follow_up_share": float(df["follow_up"].mean()),
        "median_latency_s": float(answered["latency_s"].median()) if not answered.empty else None,
        "slowest_latency_s": float(answered["latency_s"].max()) if not answered.empty else None,
        "backup_model": int(df["backup_model"].sum()),
        "citation_warnings": int(df["citation_warning"].sum()),
        "cost_total_usd": float(df["cost_usd"].sum()),
        "cost_per_1000_usd": float(df["cost_usd"].mean() * 1000),
    }


def per_day(df: pd.DataFrame) -> pd.DataFrame:
    """Questions per day, by kind (one column per kind that occurs)."""
    if df.empty:
        return pd.DataFrame()
    t = df.pivot_table(index="day", columns="kind", values="question", aggfunc="count", fill_value=0)
    return t[[k for k in KINDS if k in t.columns]]


def by_kind(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=["kind", "questions", "share"])
    t = df["kind"].value_counts().reindex(KINDS).dropna().astype(int).rename("questions").reset_index()
    t["share"] = t["questions"] / t["questions"].sum()
    return t


def by_version(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=["version", "questions", "median_latency_s", "cost_per_1000_usd"])
    g = df.groupby("version")
    return pd.DataFrame({"questions": g.size(), "median_latency_s": g["latency_s"].median(),
                         "cost_per_1000_usd": g["cost_usd"].mean() * 1000}).reset_index()


def by_account(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=["account", "questions", "conversations", "declined", "last_question"])
    g = df.groupby("account")
    return (pd.DataFrame({"questions": g.size(), "conversations": g["session_id"].nunique(),
                          "declined": g["kind"].apply(lambda k: int((k == "Declined").sum())),
                          "last_question": g["asked"].max().dt.strftime("%d/%m/%Y %H:%M")})
            .sort_values("questions", ascending=False).reset_index())
