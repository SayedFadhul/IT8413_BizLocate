"""BizLocate BH - Business Location and Licensing Assistant (IT8413 G3, Brief D).

Run:  streamlit run streamlit_app.py

Page layout
  Sidebar ........ the account signed in (when sign-in is on), settings in use (F10: model, settings, the change
                   of each version), API key, filters (F2)
  Dashboard ...... summary figures and charts for the current filters (F3)
  Ask ............ questions over the data and documents, with citations (F4-F8); sign-in or sign-up when it is on
  Report ......... downloadable report for the current filters, as HTML or PDF (F9)
  Query log ...... every question asked, with answer, citations, time and tokens (F10), the conversations and,
                   for the group, the analysis of the saved record
  Data & sources . datasets, preparation steps, sources and licence (F1)

Each feature lives in its own files. The page shows a feature only when all the files it needs
are present, so the app still starts if a feature's files are missing.
"""
from __future__ import annotations

import importlib
import importlib.util

import streamlit as st

from app.config import DATA_EXTRACTED, VERSIONS, get_api_key, get_settings, ready_versions, version_changes
from app.ui_style import apply_style, footer, page_header, sidebar_brand

st.set_page_config(page_title="BizLocate BH", page_icon=":material/location_on:", layout="wide")
apply_style()
DATA_DATE = DATA_EXTRACTED.split(" (")[0]          # e.g. "17/10/2026"

# The files each feature needs.
FEATURES = {
    "data": (("app.data_prep", "app.ui_data"), "Data loading and preparation (F1)"),
    "dashboard": (("app.filters", "app.dashboard", "app.ui_dashboard"), "The filters and dashboard (F2–F3)"),
    "report": (("app.report", "app.report_pdf", "app.ui_report", "app.filters", "app.dashboard"),
               "The report download (F9), which also uses the filters and dashboard,"),
    "ask": (("app.assistant", "app.ui_ask", "app.data_tools", "app.documents", "app.retrieval", "app.query_log",
             "app.storage", "app.ui_account"), "Question answering (F4–F8)"),
    "log": (("app.query_log", "app.ui_log", "app.storage", "app.ui_account", "app.log_analysis"),
            "The query log (F10)"),
    "account": (("app.storage", "app.ui_account", "app.query_log"), "Accounts and the saved history"),
}


def has(feature: str) -> bool:
    """True when every file the feature needs is present."""
    return all(importlib.util.find_spec(m) is not None for m in FEATURES[feature][0])


def not_yet(feature: str) -> None:
    st.info(f"{FEATURES[feature][1]} is not available: some of its files are missing.")


@st.cache_resource(show_spinner="Loading and preparing the datasets...")
def get_data():
    from app.data_prep import load_all
    return load_all()


ds = get_data() if has("data") else None

# What each version changes, in plain words for the sidebar. The setting names are the ones in "Settings in use".
SETTING_NAMES = {"check_rule": "Check rule in the prompt", "thinking_level": "Thinking",
                 "area_note_in_description": "Area change note in the function description"}
VERSION_LINE = {
    "v1": "v1 is the starting version.",
    "v2": "v2 = v1 + the check rule in the prompt.",
    "v3": "v3 = v2 + thinking set to low.",
    "v4": "v4 = v3 with the area note taken out of the function description.",
}
VERSION_WHY = {
    "v2": "in v1 the model had the right passage or result but did not fully use it.",
    "v3": "in v2 the model answered, or said it could not answer, without calling the function it needed.",
    "v4": "in v3 the model quoted this note and said it could not answer, without calling the function.",
}


def on_off(value) -> str:
    return ("on" if value else "off") if isinstance(value, bool) else str(value)


def plain_change(version: str) -> str:
    """The setting a version changes from the version before it, e.g. "Thinking: default → low"."""
    change, _ = version_changes()[version]
    before = get_settings(VERSIONS[VERSIONS.index(version) - 1]).as_dict()
    return "; ".join(f"{SETTING_NAMES.get(k, k)}: {on_off(before[k])} → {on_off(new)}" for k, new in change.items())


# ------------------------------------------------------------------ sidebar: settings in use (F10)
with st.sidebar:
    sidebar_brand()
    if has("account"):
        from app import ui_account
        ui_account.sidebar_account(ui_account.login_settings())   # shows nothing when sign-in is off
    versions = ready_versions()
    version = st.segmented_control("Version", versions, default="v1", key="version",
                                   help="Each version is the one before it with one setting changed.") or "v1"
    settings = get_settings(version)
    line = VERSION_LINE.get(version) or f"{version}: {plain_change(version)}"
    st.caption(f":material/info: {line}")
    with st.expander("Settings in use", expanded=False, icon=":material/tune:"):
        st.markdown(
            f"**Model:** `{settings.model}`  \n"
            f"**Backup model (only if busy, not in evaluation runs):** `{settings.fallback_model}`  \n"
            f"**Embeddings:** `{settings.embedding_model}`  \n"
            f"**Temperature:** {settings.temperature} · **Thinking:** {settings.thinking_level}  \n"
            f"**Check rule in the prompt:** {'on' if settings.check_rule else 'off'}  \n"
            f"**Area change note in the function description:** "
            f"{'on' if settings.area_note_in_description else 'off'}  \n"
            f"**Max output tokens:** {settings.max_output_tokens}  \n"
            f"**Passages per question (k):** {settings.top_k} · **Chunk size:** {settings.chunk_words} words  \n"
            f"**Generation calls per question (max):** {settings.max_generation_calls}  \n"
            f"**Follow-up memory:** {settings.history_turns} previous questions"
        )
    with st.expander("What changed in each version", expanded=False, icon=":material/history:"):
        for v in versions[1:]:
            st.markdown(f"**{v}** · {plain_change(v)}")
            st.caption(f"Why: {VERSION_WHY.get(v) or version_changes()[v][1]}")

    key = get_api_key()
    if not key:
        key = st.text_input("Gemini API key", type="password", key="api_key_input",
                            help="Used only in this browser session; never saved. Or put it in a .env file (README, step 4).")
    st.caption(":material/key: API key: found" if key else ":material/key_off: API key: missing (README, step 4)")
    st.divider()


options = selection = None
if ds is not None and has("dashboard"):
    from app import ui_dashboard
    from app.filters import filter_options

    options = filter_options(ds)
    selection = ui_dashboard.sidebar_filters(options)

# ------------------------------------------------------------------ main page
page_header(settings.model, version, DATA_DATE)        # shows the model and version in use (F10)

TABS = [":material/space_dashboard: Dashboard", ":material/forum: Ask", ":material/description: Report",
        ":material/receipt_long: Query log", ":material/dataset: Data & sources"]
tab_dash, tab_ask, tab_report, tab_log, tab_data = st.tabs(TABS)

with tab_dash:
    if selection is not None:
        ui_dashboard.render_dashboard(ds, selection, options)
    else:
        not_yet("dashboard" if ds is not None else "data")
with tab_ask:
    if ds is not None and has("ask"):
        importlib.import_module("app.ui_ask").render_ask(ds, settings, key)
    else:
        not_yet("ask")
with tab_report:
    if selection is not None and has("report"):
        importlib.import_module("app.ui_report").render_report(ds, selection, options, settings)
    else:
        not_yet("report")
with tab_log:
    if has("log"):
        importlib.import_module("app.ui_log").render_log(settings)
    else:
        not_yet("log")
with tab_data:
    if ds is not None:
        importlib.import_module("app.ui_data").render_data_page(ds)
    else:
        not_yet("data")

footer(DATA_DATE)
