"""F10 - Central settings and credential handling for BizLocate BH (lead: Sayed Fadhul Hashem).

Every setting the app uses is defined here, so the sidebar (F10) can show it and
every evaluation run can save it next to its results.

Versions: v2 is identical to v1 except for ONE setting, chosen after the v1 failure analysis;
v3 is made from v2, and v4 from v3, in the same way. Each change is written in V2_CHANGE,
V3_CHANGE and V4_CHANGE below, so the app and the query log always show which setting differs.

The API key is NEVER stored in this file or anywhere in the repository: it is read
from the environment (a local .env file, which Git ignores) or from Streamlit secrets.
"""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_RAW = ROOT / "data" / "raw"
SOURCES_CSV = ROOT / "data" / "sources.csv"
DOCS_MANIFEST = ROOT / "data" / "documents_manifest.json"
DOCS_DIR = ROOT / "documents"          # the 8 official PDFs, unchanged (checked by scripts/setup_sources.py)
OCR_DIR = DOCS_DIR / "ocr"             # G3's OCR text of the two scanned PDFs (D1a, D3a)
INDEX_DIR = DOCS_DIR / "index"         # passage embeddings built by scripts/build_index.py
LOG_DIR = ROOT / "logs"                # query logs (F10), not committed
RESULTS_DIR = ROOT / "results"         # evaluation run outputs (answers, tokens, latency)

GOVERNORATES = ["Capital", "Muharraq", "Northern", "Southern"]

# Data snapshot used by the tool (see data/sources.csv for every source).
DATA_EXTRACTED = "17/10/2026 (area dataset refreshed 16/11/2026)"
LISTINGS_UPDATED = "28/04/2026"        # last portal update of the three business-location datasets

# Prices used for the cost metric (also in the workbook's Summary sheet; read 18/11/2026), US$ per 1M tokens.
PRICE_INPUT_PER_M = 0.25
PRICE_OUTPUT_PER_M = 1.50              # thinking tokens are billed as output tokens
PRICE_EMBED_PER_M = 0.15
# Paid-tier prices per model (input, output), US$ per 1M tokens; read on the Gemini API pricing page,
# 24/11/2026. Both models are free of charge on the free tier: these give the estimated cost metric.
MODEL_PRICES_PER_M = {
    "gemini-3.1-flash-lite": (PRICE_INPUT_PER_M, PRICE_OUTPUT_PER_M),
    "gemini-3.5-flash-lite": (0.30, 2.50),     # the backup model (app only)
}

# Free-tier limits (proposal Section 5). The client waits instead of going over them.
GENERATION_REQUESTS_PER_MINUTE = 14    # limit is 15; one request kept spare
EMBEDDING_REQUESTS_PER_MINUTE = 90     # limit is 100

# When Google is busy (503), a limit is hit (429) or no answer comes in time (504), a request is tried again
# after these pauses (seconds).
# The app uses short pauses, because a person is waiting; evaluation runs keep the Lab 3.3 pauses (30, 60).
APP_RETRY_PAUSES = (5.0, 15.0)
# The longest the app waits for one request (seconds); then it is stopped and tried again. A whole answer normally
# takes 1 to 13 seconds, but Google sometimes holds a request for more than a minute. Evaluation runs set no limit.
APP_REQUEST_TIMEOUT = 15.0


@dataclass(frozen=True)
class Settings:
    """Every setting that can change an answer. Shown in the app and saved with each logged question."""

    version: str = "v1"                             # "v1" to "v4" (F10 shows which)
    # --- model (prompting and tool use)
    model: str = "gemini-3.1-flash-lite"            # generation + function calling (proposal Section 5)
    fallback_model: str = "gemini-3.5-flash-lite"   # app only: answers when the main model stays busy (shown and
                                                    # logged); evaluation runs never use it. If the main model is
                                                    # retired, all runs are repeated on this one.
    temperature: float = 1.0                        # Gemini 3 default (course labs)
    thinking_level: str = "default"                 # "default" = the model's own default; or minimal/low/medium/high
    check_rule: bool = False                        # True adds CHECK_RULE (app/assistant.py) to the system prompt
    area_note_in_description: bool = True           # True: the get_area description states the 2014 change of
                                                    # governorates; False: it only says that the function's result
                                                    # tells when years cannot be compared (app/data_tools.py)
    max_output_tokens: int = 4096                   # per call, thinking tokens included
    max_generation_calls: int = 3                   # tool-use loop: at most 3 generation calls per question
    history_turns: int = 3                          # follow-ups (F8): previous question/answer pairs sent again
    # --- retrieval (F5)
    embedding_model: str = "gemini-embedding-2"     # as in Labs 3.1 and 3.3 (the proposal said gemini-embedding-001)
    chunk_words: int = 200                          # target maximum words per passage (Lab 3.3 used 200)
    top_k: int = 8                                  # passages retrieved for each question
    # --- pacing for batch runs (evaluation): pause between questions, outside the latency timer
    pause_seconds: float = 5.0

    def as_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------- versions v1 to v4
# Each later version is the version before it with exactly ONE setting changed (one aspect per
# intervention, each carried out, evaluated and documented in sequence). Each change is chosen after the failure
# analysis of the version before it.
# v2: the v1 development run had two failures, one per category. In one, "Retrieval returned the right passage, and
# the model did not use it", the asked place's own figure was in the function result but left out of the answer; the
# other ("Other cause") was a decline without calling the function that had the answer.
V2_CHANGE: dict = {"check_rule": True}
V2_REASON = "one extra prompt rule, because the right passage or result was given but not fully used in v1"
# v3: the v2 development run had two failures, one per category, with one cause: the model wrote its answer
# without calling the function it needed. In one ("The calculation was wrong") it gave counts that no function
# computed; in the other ("Other cause") it declined although a function had the answer. Thinking first lets the
# model plan its function calls before it answers. Level "low" leaves room under max_output_tokens, which includes
# the thinking tokens.
V3_CHANGE: dict = {"thinking_level": "low"}
V3_REASON = ("the model plans before it answers, because in v2 it answered or declined without calling the "
             "function it needed")
# v4: the v3 development run had one failure ("Other cause"): the model declined without calling the area function.
# It quoted the sentence on the five and four governorates from the function's description instead, and said the
# sources do not explain the change. In v4 the description no longer states the change; it says the function's
# result tells when figures for different years cannot be compared, so the model calls the function to get the
# figures and the note.
V4_CHANGE: dict = {"area_note_in_description": False}
V4_REASON = ("the area function's description no longer states the change of governorates, because in v3 the model "
             "answered from that description and declined without calling the function")

VERSIONS = ("v1", "v2", "v3", "v4")


def version_changes() -> dict[str, tuple[dict, str]]:
    """The one change of each later version, with its reason."""
    return {"v2": (V2_CHANGE, V2_REASON), "v3": (V3_CHANGE, V3_REASON), "v4": (V4_CHANGE, V4_REASON)}


def ready_versions() -> list[str]:
    """v1 and each later version whose change is chosen, in order (a version needs every version before it)."""
    out = ["v1"]
    for version, (change, _) in version_changes().items():
        if not change:
            break
        out.append(version)
    return out


def get_settings(version: str = "v1") -> Settings:
    """The settings of a version: v1, or the version before it with exactly the one change in its V<n>_CHANGE."""
    if version == "v1":
        return Settings()
    if version not in VERSIONS:
        raise ValueError(f"Unknown version {version!r}: use one of {', '.join(VERSIONS)}")
    previous = VERSIONS[VERSIONS.index(version) - 1]
    base = get_settings(previous)
    change, _ = version_changes()[version]
    if not change:
        raise ValueError(f"{version} is not chosen yet: its change is decided after the {previous} failure analysis")
    if len(change) > 1:
        raise ValueError(f"{version} must change exactly ONE setting of {previous}")
    unknown = set(change) - set(base.as_dict())
    if unknown:
        raise ValueError(f"Unknown setting(s) in the {version} change: {unknown}")
    return replace(base, version=version, **change)


def describe_change(version: str) -> str:
    """Which setting a version changes from the version before it, from what to what, and why."""
    change, reason = version_changes()[version]
    if not change:
        return reason
    before = get_settings(VERSIONS[VERSIONS.index(version) - 1]).as_dict()
    return "; ".join(f"{k}: {before[k]} → {v}" for k, v in change.items()) + f" ({reason})"


def describe_changes() -> str:
    """Every chosen change in one line, for the query log."""
    return " · ".join(f"{v}: {describe_change(v)}" for v in ready_versions()[1:]) or "none yet"


def get_api_key() -> str | None:
    """Return the Gemini API key from the environment or Streamlit secrets, or None.

    Order: GEMINI_API_KEY environment variable (a .env file is loaded if python-dotenv
    is installed), then st.secrets["GEMINI_API_KEY"]. The key is never logged or shown.
    """
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    key = os.environ.get("GEMINI_API_KEY")
    if key:
        return key
    try:
        import streamlit as st

        return st.secrets.get("GEMINI_API_KEY")
    except Exception:
        return None


def cost_usd(input_tokens: int, output_tokens: int, embed_tokens: int = 0, model: str | None = None) -> float:
    """Estimated cost of one question in US$, from the token counts and the prices of the model that
    answered (the main model's prices if the model is not listed above)."""
    price_in, price_out = MODEL_PRICES_PER_M.get(model or "", (PRICE_INPUT_PER_M, PRICE_OUTPUT_PER_M))
    return (input_tokens * price_in + output_tokens * price_out + embed_tokens * PRICE_EMBED_PER_M) / 1_000_000
