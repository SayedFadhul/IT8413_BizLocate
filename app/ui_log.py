"""F10 on screen: the 'Query log' page, with the saved history and its analysis (lead: Sayed Fadhul Hashem).

Every question asked in the app is written to the log file logs/query_log.jsonl (F10) and saved in the database
(app/storage.py), which keeps it when the app restarts. This page reads the database:
  - with sign-in on (online), an account sees only its own questions, and the group sees every question;
  - on a computer (no sign-in), every question is shown.
Four headline figures, then three tabs: the conversations (session history), every question with its answer,
citations, time, tokens and cost (with downloads of every field), and, for the group, the analysis of the saved
record. The settings and the version of each record are stored in the record itself.
"""
from __future__ import annotations

import json

import altair as alt
import pandas as pd
import streamlit as st

from app import log_analysis, query_log, storage, ui_account
from app.config import Settings
from app.palette import CHART_COLOURS, INK_MUTED, NAVY, OTHER_GREY
from app.storage import BAHRAIN
from app.ui_style import card

KIND_COLOURS = {"Data": CHART_COLOURS[0], "Documents": CHART_COLOURS[2], "Data + documents": CHART_COLOURS[4],
                "Declined": CHART_COLOURS[3], "No citation": OTHER_GREY, "Failed": CHART_COLOURS[1]}
CONVERSATIONS_SHOWN = 20


def _md(text: str) -> str:
    return (text or "").replace("$", r"\$")      # '$' would start a formula in Streamlit markdown


def _bahrain(asked_at: str) -> pd.Timestamp:
    return pd.Timestamp(asked_at).tz_convert(BAHRAIN)


def _num(df: pd.DataFrame, column: str) -> pd.Series:
    return pd.to_numeric(df[column], errors="coerce") if column in df else pd.Series(float("nan"), index=df.index)


def _avg(values: pd.Series, fmt: str) -> str:
    return "–" if values.dropna().empty else format(values.mean(), fmt)


def _finish(chart: alt.TopLevelMixin, height: int) -> alt.TopLevelMixin:
    """The same quiet axes and legend as the dashboard's charts."""
    return (chart.properties(height=height, padding={"left": 2, "top": 6, "right": 6, "bottom": 2})
            .configure(background="transparent").configure_view(strokeWidth=0)
            .configure_axis(labelColor=INK_MUTED, titleColor=INK_MUTED, gridColor="#E9DFCF", domainColor="#CDBFA6",
                            tickColor="#CDBFA6", labelFontSize=11, titleFontSize=11, titleFontWeight=600)
            .configure_legend(labelColor=NAVY, labelFontSize=11, symbolType="circle", symbolSize=90))


def render_log(settings: Settings) -> None:
    login = ui_account.login_settings()
    user = ui_account.current_user()
    if login.required and user is None:
        st.info("Sign in on the Ask page to see your questions and conversations.", icon=":material/lock:")
        return
    everyone = not login.required or user.in_group
    show_account = login.required and everyone
    try:
        rows = ui_account.saved_questions(None if everyone else user)
        place = storage.where(ui_account.engine(), server=False)
    except Exception as err:                # the database cannot be reached: show the log file instead
        st.warning(f"The database could not be read ({type(err).__name__}), so this page shows the log file only.",
                   icon=":material/database:")
        rows, place = None, None

    icon, whose = (("groups", "Every account's questions") if show_account
                   else ("lock", "Only you can see your questions") if login.required
                   else ("save", "Every question asked in the app"))
    saved = f"the {place} and the log file" if place else "the log file"
    st.caption(f":material/{icon}: {whose}, saved in {saved} `logs/query_log.jsonl`. "
               f"Now: version **{settings.version}**, model `{settings.model}`.")

    records = [r["record"] for r in rows] if rows is not None else query_log.read()
    if not records:
        st.info("No questions have been asked yet.", icon=":material/inbox:")
        return
    full = query_log.to_frame(records)       # every field, for the CSV download
    if rows is not None:                     # the time it was saved, in Bahrain time, and who asked
        full["timestamp"] = [_bahrain(r["asked_at"]).strftime("%Y-%m-%d %H:%M:%S") for r in rows]
        if show_account:
            full.insert(1, "user", [r["username"] or "(no sign-in)" for r in rows])
    tokens = _num(full, "input_tokens") + _num(full, "output_tokens")
    refused = full["refused"].eq(True) if "refused" in full else pd.Series(False, index=full.index)

    c = st.columns(4)
    c[0].metric(":material/forum: Questions", f"{len(full):,}")
    c[1].metric(":material/block: Declined", f"{int(refused.sum()):,}", help="The sources could not answer.")
    c[2].metric(":material/timer: Avg time (s)", _avg(_num(full, "latency_s"), ".1f"))
    c[3].metric(":material/token: Avg tokens", _avg(tokens, ",.0f"), help="Input + output tokens per question.")

    names = [":material/forum: Conversations", ":material/table_view: All questions"]
    if rows and everyone:
        names.append(":material/monitoring: Analysis")
    tabs = st.tabs(names)
    with tabs[0]:
        if rows:
            _conversations(rows, show_account)
        else:
            st.caption("The conversations come from the database, which cannot be read just now.")
    with tabs[1]:
        _questions(full, tokens, records)
    if len(tabs) == 3:
        with tabs[2]:
            _analysis(rows, show_accounts=login.required)


def _conversations(rows: list[dict], show_account: bool) -> None:
    """Session history: each conversation with its questions and answers, newest first."""
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault((r["session_id"] or "", r["username"] or ""), []).append(r)
    newest_first = sorted(groups.items(), key=lambda kv: kv[1][-1]["asked_at"], reverse=True)
    with card("log_conversations"):
        st.caption(f"{len(newest_first):,} conversation(s), newest first. Open one to read it.")
        for (_, account), items in newest_first[:CONVERSATIONS_SHOWN]:
            first = items[0]["question"]
            parts = [f"{_bahrain(items[0]['asked_at']):%d/%m/%Y %H:%M}",
                     f"{len(items)} question{'s' if len(items) > 1 else ''}"]
            if show_account:
                parts.append(account or "(no sign-in)")
            parts.append(first[:70] + ("…" if len(first) > 70 else ""))
            with st.expander(" · ".join(parts), icon=":material/chat:"):
                for n, r in enumerate(items, start=1):
                    st.markdown(f"**Q{n}. {_md(r['question'])}**")
                    st.markdown(_md(r["answer"] or f"No answer: {r['error']}"))
                    st.caption(f"{_bahrain(r['asked_at']):%H:%M} · version {r['version']} · "
                               f"{(r['latency_s'] or 0):.1f} s")
        if len(newest_first) > CONVERSATIONS_SHOWN:
            st.caption(f"The {CONVERSATIONS_SHOWN} newest are shown; every question is in All questions.")


def _questions(full: pd.DataFrame, tokens: pd.Series, records: list[dict]) -> None:
    """Every question, newest first, with the main fields; the downloads hold every field."""
    table = pd.DataFrame(index=full.index)
    for column, name in [("timestamp", "asked"), ("user", "user"), ("version", "version"), ("question", "question"),
                         ("answer", "answer"), ("citations", "citations")]:
        if column in full:
            table[name] = full[column]
    table["time (s)"] = _num(full, "latency_s").round(1)
    table["tokens"] = tokens.round().astype("Int64")
    table["cost ($)"] = _num(full, "cost_usd").round(5)
    with card("log_table"):
        st.dataframe(table.iloc[::-1], hide_index=True)
        c = st.columns(2)
        c[0].download_button("Download the log (JSON Lines)",
                             "\n".join(json.dumps(r, ensure_ascii=False) for r in records),
                             file_name="query_log.jsonl", mime="application/json", icon=":material/download:",
                             width="stretch")
        c[1].download_button("Download the table (CSV)", full.to_csv(index=False), file_name="query_log.csv",
                             mime="text/csv", icon=":material/table_view:", width="stretch")
        st.caption("Newest first. Both downloads hold every field (tokens, calls, errors, settings).")
    with st.expander("One full record", icon=":material/data_object:"):
        i = st.number_input("Record number (1 = first)", 1, len(records), len(records))
        st.json(records[int(i) - 1])


def _accounts_table(accounts: list[dict]) -> pd.DataFrame:
    """The accounts, with times in Bahrain time."""
    def when(t):
        return _bahrain(t).strftime("%d/%m/%Y %H:%M") if t else "–"
    return pd.DataFrame([{"username": a["username"], "role": a["role"], "made": when(a["created_at"]),
                          "last sign-in": when(a["last_sign_in_at"]), "questions": a["questions"]} for a in accounts],
                        columns=["username", "role", "made", "last sign-in", "questions"])


def _analysis(rows: list[dict], show_accounts: bool) -> None:
    """The analysis of the accumulated record (for the group, or on a computer)."""
    df = log_analysis.frame(rows)
    s = log_analysis.summary(df)
    with card("log_analysis"):
        st.caption(f"{s['questions']:,} questions from {s['first_day']:%d/%m/%Y} to {s['last_day']:%d/%m/%Y} "
                   f"(Bahrain time).")
        c = st.columns(3) + st.columns(3)
        c[0].metric(":material/calendar_today: Questions per day", f"{s['per_day']:.1f}")
        if show_accounts:
            c[1].metric(":material/group: Accounts", f"{s['accounts']:,}")
        else:
            c[1].metric(":material/reply: Follow-ups", f"{s['follow_up_share']:.0%}")
        c[2].metric(":material/forum: Conversations", f"{s['conversations']:,}")
        c[3].metric(":material/block: Declined", f"{s['declined_share']:.0%}")
        c[4].metric(":material/timer: Median time (s)",
                    "–" if s["median_latency_s"] is None else f"{s['median_latency_s']:.1f}")
        c[5].metric(":material/payments: Cost per 1,000 ($)", f"{s['cost_per_1000_usd']:.2f}",
                    help="Average cost of 1,000 questions at the model's list price.")

        t = log_analysis.per_day(df)
        long = t.reset_index().melt(id_vars="day", var_name="kind", value_name="questions")
        long["date"] = pd.to_datetime(long["day"]).dt.strftime("%d %b")
        kinds = list(t.columns)
        chart = alt.Chart(long).mark_bar(stroke="#FBF7F0", strokeWidth=1.5).encode(
            x=alt.X("date:O", sort=None, title=None, axis=alt.Axis(labelAngle=0)),
            y=alt.Y("questions:Q", title="Questions", stack="zero"),
            color=alt.Color("kind:N", scale=alt.Scale(domain=kinds, range=[KIND_COLOURS[k] for k in kinds]),
                            legend=alt.Legend(orient="bottom", title=None)),
            order=alt.Order("kind:N"),
            tooltip=["date", "kind", "questions"])
        st.markdown("**Questions per day, by what they needed**")
        st.altair_chart(_finish(chart, 240), width="stretch")
        st.caption("Data = figures [T..] · Documents = passages [P..] · Declined = not in the sources · "
                   "Failed = no answer (for example Google busy)")

        c = st.columns(2)
        kinds_t = log_analysis.by_kind(df)
        kinds_t["share"] = kinds_t["share"].map(lambda v: f"{v:.0%}")
        c[0].markdown("**What the questions needed**")
        c[0].dataframe(kinds_t, hide_index=True)
        versions_t = (log_analysis.by_version(df).round({"median_latency_s": 1, "cost_per_1000_usd": 2})
                      .rename(columns={"median_latency_s": "median time (s)",
                                       "cost_per_1000_usd": "cost per 1,000 ($)"}))
        c[1].markdown("**By version**")
        c[1].dataframe(versions_t, hide_index=True)
        if show_accounts:
            st.markdown("**By account**")
            st.dataframe(log_analysis.by_account(df).rename(columns={"last_question": "last question"}),
                         hide_index=True)
        slowest = "–" if s["slowest_latency_s"] is None else f"{s['slowest_latency_s']:.1f} s"
        more = [f"follow-ups {s['follow_up_share']:.0%}"] if show_accounts else []
        line = " · ".join(more + [f"slowest answer {slowest}", f"backup model {s['backup_model']}",
                                  f"citation warnings {s['citation_warnings']}", f"failed {s['failed']}",
                                  f"total cost \\${s['cost_total_usd']:.4f}"])
        st.caption(line[0].upper() + line[1:])
    if show_accounts:
        with st.expander("Accounts", icon=":material/manage_accounts:"):
            try:
                st.dataframe(_accounts_table(ui_account.accounts()), hide_index=True)
            except Exception:
                st.caption("The account list cannot be read just now.")
            st.caption("Accounts are made on the Ask page, or with scripts/manage_users.py (see the README). "
                       "Passwords are stored only as a hash.")
