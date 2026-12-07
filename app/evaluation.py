"""Evaluation runs: control, baseline and the tool's versions (v1, v2, ...) on the test set (lead: Sayed Fadhul Hashem).

The four configurations of the brief (Section 7.2), all with the same model and settings, and any later version:
  control   the question alone, exactly as asked; no system instruction, no data, documents, retrieval
            or tools (measures what the model knows from training).
  baseline  plain prompting: all sources pasted into the request as text (the six prepared datasets
            and the full text of the eight documents); no retrieval and no tool use.
  v1 / v2   the tool as built (app/assistant.py), with the v1 settings or the v2 settings (one change);
            v3 and v4, if made, each change one more setting (app/config.py).

Held-out protection (brief 7.1): only Development questions are loaded unless the final evaluation
is explicitly unlocked (allow_held_out=True). Held-out rows are skipped before their text is read
into a question object, so no development run can see, print or log them.

Each run writes three files:
  results/<run>_<set>_<date>.csv          one row per question in the columns of the workbook's Results sheet
                                          (Run, QID, Set, Question, Answer, Citation, ..., Latency); the scoring
                                          columns are left empty for the group. Citation: for v1, v2, ... each
                                          cited id with its passage or function result; control and baseline
                                          have no ids, so it lists the source labels their answer names
  results/<run>_<set>_<date>_details.csv  the rest of each answer: calls, embedding tokens, waits, cost, the
                                          passages sent and the function calls
  logs/eval_<run>_<set>_<date>.jsonl      the full records (query log format)
Input tokens are the generation prompt tokens (all generation calls of the question added together) and
latency leaves out rate-limit waits. Scoring (accuracy, groundedness, refusal, completeness, failure
category) is done by the group against the ground truth; this code never scores or changes a result.
"""
from __future__ import annotations

import csv
import json
import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from google.genai import types

from app import query_log
from app.assistant import Answer, Assistant, response_text
from app.config import LOG_DIR, RESULTS_DIR, ROOT, Settings
from app.data_prep import Datasets
from app.gemini import Gemini, failure_tag

TOOL_RUNS = ("v1", "v2", "v3", "v4")                          # the tool as built, one version each
RUNS = ("control", "baseline") + TOOL_RUNS
RUN_NAMES = {"control": "Control", "baseline": "Baseline"} | {v: v for v in TOOL_RUNS}   # the workbook's Run list
SET_DEV, SET_HELD = "Development", "Held-out"
SHEET = "Test Set"
FOLLOW_UPS = ROOT / "data" / "test_set_follow_ups.csv"     # QID,Follow-up of (e.g. Q11,Q10)
TYPE_CODES = {"Answerable only from the documents": "DOC",
              "Requiring information to be combined": "COM",
              "Not answerable from any of the sources": "UNA",
              "Questions where the correct answer contradicts a common expectation": "CTR",
              "Direct lookups": "DIR"}

BASELINE_INSTRUCTION = (
    "You answer questions from advisors at a business support centre in Bahrain. Use only the sources "
    "given in the request (six datasets and eight documents). If the sources do not contain the answer, "
    "say that it is not available in the sources.")


@dataclass
class TestQuestion:
    number: int
    set: str
    type: str
    follow_up_of: int | None
    question: str


def qid_number(qid) -> int:
    """'Q07' -> 7 (a plain number is accepted too)."""
    return int(str(qid).strip().lstrip("Qq"))


def qid_text(number: int) -> str:
    """7 -> 'Q07', as the test set writes it."""
    return f"Q{number:02d}"


def load_follow_ups(path: Path = FOLLOW_UPS) -> dict[int, int]:
    """Follow-up question -> the question it follows (the test-set template has no column for this)."""
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as f:
        return {qid_number(r["QID"]): qid_number(r["Follow-up of"]) for r in csv.DictReader(f) if r.get("QID")}


def load_test_set(path: Path, allow_held_out: bool = False, follow_ups: Path = FOLLOW_UPS) -> list[TestQuestion]:
    """The questions of the test-set workbook (the course template: QID, Question, ..., Set, Type).
    Held-out rows are skipped unless allow_held_out is True."""
    import openpyxl

    parents = load_follow_ups(follow_ups)
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    rows = wb[SHEET].iter_rows(values_only=True)
    header = [str(h).strip() if h is not None else "" for h in next(rows)]
    col = {name: header.index(name) for name in ("QID", "Question", "Set", "Type")}
    out = []
    for row in rows:
        qid, qset = row[col["QID"]], row[col["Set"]]
        if qid is None or qset not in (SET_DEV, SET_HELD):
            continue                                    # empty template rows have no Set
        if qset == SET_HELD and not allow_held_out:
            continue                                    # skipped before the question text is read
        number = qid_number(qid)
        out.append(TestQuestion(number=number, set=qset, type=TYPE_CODES.get(row[col["Type"]], str(row[col["Type"]])),
                                follow_up_of=parents.get(number),
                                question=str(row[col["Question"]]).strip()))
    wb.close()
    return out


def with_parents(selected: list[TestQuestion], all_q: list[TestQuestion]) -> list[TestQuestion]:
    """Add the question each follow-up refers to (it must be asked first, in the same conversation)."""
    by_num = {q.number: q for q in all_q}
    nums = {q.number for q in selected}
    for q in selected:
        p = q.follow_up_of
        while p is not None and p in by_num and p not in nums:
            nums.add(p)
            p = by_num[p].follow_up_of
    return sorted((by_num[n] for n in nums if n in by_num), key=lambda q: q.number)


# ------------------------------------------------------------------ the baseline request text
def baseline_sources(ds: Datasets) -> str:
    """All sources as text: the six prepared datasets (CSV) and the full text of every document page."""
    from app.documents import load_pages, page_text

    b = ds.businesses[["source_code", "source_row", "name", "subtype", "block", "governorate"]]
    p = ds.population[["period", "estimate", "governorate", "nationality", "sex", "population"]]
    lu = ds.land_use[["period", "governorate", "land_use_category", "area"]]
    a = ds.area[["year", "governorate", "area_km2"]]
    parts = [
        "DATASET [RC+OS+SH] Business locations (restaurants & cafes, other shops, supermarkets & hypermarkets). "
        "source_row = record number n.\n" + b.to_csv(index=False),
        "DATASET [POP] Population by governorate, nationality and sex.\n" + p.to_csv(index=False),
        "DATASET [LU] Land use by category and governorate (area as published, in m2).\n" + lu.to_csv(index=False),
        "DATASET [AR] Area by governorate (km2).\n" + a.to_csv(index=False),
    ]
    for page in load_pages():
        parts.append(f"DOCUMENT {page.doc}, page {page.page}\n{page_text(page)}")
    return "\n\n".join(parts)


# ------------------------------------------------------------------ one run
class Runner:
    def __init__(self, run: str, gemini: Gemini, settings: Settings, ds: Datasets,
                 assistant: Assistant | None = None, sources_text: str | None = None):
        if run not in RUNS:
            raise ValueError(f"run must be one of {RUNS}")
        self.run, self.gemini, self.settings, self.ds = run, gemini, settings, ds
        self.assistant = assistant
        self.sources_text = sources_text

    def ask(self, q: TestQuestion, history: list[Answer]) -> Answer:
        if self.run in TOOL_RUNS:
            return self.assistant.ask(q.question, history)
        s = self.settings
        ans = Answer(question=q.question, model=s.model, version=self.run, settings=s.as_dict(),
                     timestamp=datetime.now().isoformat(timespec="seconds"))
        contents = []
        for h in history:
            contents.append(types.Content(role="user", parts=[types.Part(text=h.question)]))
            contents.append(types.Content(role="model", parts=[types.Part(text=h.text)]))
        if self.run == "control":
            prompt, instruction = q.question, None                     # exactly as asked
        else:
            prompt, instruction = f"Sources:\n{self.sources_text}\n\nQuestion: {q.question}", BASELINE_INSTRUCTION
        contents.append(types.Content(role="user", parts=[types.Part(text=prompt)]))
        start = time.perf_counter()
        try:
            response = self.gemini.generate(contents, ans.usage, system_instruction=instruction)
            ans.text = response_text(response)
            if not ans.text:
                ans.error = "FAILED: NO TEXT"
        except Exception as err:
            ans.error = f"{failure_tag(err)}: {err}"
        ans.latency_s = time.perf_counter() - start
        low = ans.text.lower()
        ans.says_not_available = "not available in the sources" in low
        ans.refused = ans.says_not_available and len(ans.text.split()) < 80
        return ans


# ------------------------------------------------------------------ the results files
RESULT_COLUMNS = ["Run", "QID", "Set", "Question", "Answer (as produced)", "Citation (as produced)", "Accuracy",
                  "Groundedness", "Refusal behavior", "Completeness", "Input tokens", "Output tokens",
                  "Latency (seconds)", "Failure category", "Reasoning"]          # the Results sheet, in order
SCORE_COLUMNS = ["Accuracy", "Groundedness", "Refusal behavior", "Completeness", "Failure category", "Reasoning"]
DETAIL_COLUMNS = ["Run", "QID", "Set", "Type", "Follow-up of", "Run date", "Model", "Generation calls",
                  "Embedding calls", "Embedding tokens", "Thinking tokens", "Wait (seconds)", "Cost (USD)", "Declined",
                  "Passages sent", "Function calls", "Unknown citations", "Error"]


def _value(v) -> str:
    return json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else str(v)


def result_text(r: dict, max_rows: int = 25) -> str:
    """A function result as the model received it: the figures, up to 25 rows and the notes."""
    if r.get("error"):
        return f"error: {r['error']}"
    lines = ["; ".join(f"{k} = {_value(v)}" for k, v in (r.get("result") or {}).items())]
    rows = r.get("rows") or []
    lines += ["; ".join(f"{k} = {_value(v)}" for k, v in row.items()) for row in rows[:max_rows]]
    if len(rows) > max_rows:
        lines.append(f"({len(rows) - max_rows} more rows not shown)")
    lines += [f"Note: {n}" for n in r.get("notes") or []]
    return "\n".join(line for line in lines if line)


SOURCE_TAG = re.compile(r"\[(RC\+OS\+SH|RC|OS|SH|POP|LU|AR)\]")
DOC_MENTION = re.compile(r"\b(D(?:1a|3a|[1-6]))\b(?:\W{1,3}(?i:pages|page|pp\.|p\.)\s*(\d+(?:\s*[–-]\s*\d+)?))?")


def mentioned_sources(text: str) -> str:
    """For control and baseline answers, which have no citation ids: the source labels the answer itself names
    ([AR], [POP] ... and D1-D6 with a page), in order."""
    hits = [(m.start(), f"[{m[1]}]") for m in SOURCE_TAG.finditer(text or "")]
    hits += [(m.start(), f"[{m[1]}]" + (f" p. {m[2]}" if m[2] else "")) for m in DOC_MENTION.finditer(text or "")]
    out: list[str] = []
    for _, label in sorted(hits):
        if label not in out:
            out.append(label)
    return "\n".join(out)


def citation_text(a: Answer) -> str:
    """Each id the answer cites, with its source and the cited text, as in Lab 5.2: the passage as the model
    received it (with its document's note, if any), or the function result."""
    out = []
    for cid in a.cited:
        p = next((p for p in a.passages if p["id"] == cid), None)
        r = next((r for r in a.tool_results if r.get("id") == cid), None)
        if p is not None:
            out.append(p.get("block") or f"[{cid}] {p['title']}\n{p['text']}")
        elif r is not None:
            source = f": {r['source']}" if r.get("source") else ""
            out.append(f"[{cid}] {r.get('function')}{source}\n{result_text(r)}")
        else:
            out.append(f"[{cid}] not one of the passages or results this answer received")
    return "\n\n".join(out)


def passages_sent(a: Answer) -> str:
    """Every passage the model received (cited or not): id, title and similarity score."""
    return "\n".join(f"[{p['id']}] {p['title']} (score {p['score']})" for p in a.passages)


def function_calls(a: Answer) -> str:
    """Every function call: id, function and arguments, and the error if it failed."""
    return "\n".join(f"[{r.get('id')}] {r.get('function')}("
                     + ", ".join(f"{k} = {_value(v)}" for k, v in (r.get("arguments") or {}).items()) + ")"
                     + (f" error: {r['error']}" if r.get("error") else "") for r in a.tool_results)


def result_row(run: str, q: TestQuestion, a: Answer) -> list:
    """One row of the Results sheet; the scoring columns are left empty."""
    u = a.usage
    row = dict.fromkeys(RESULT_COLUMNS, "")
    cited = citation_text(a) if run in TOOL_RUNS else mentioned_sources(a.text)
    row.update({"Run": RUN_NAMES[run], "QID": qid_text(q.number), "Set": q.set, "Question": q.question,
                "Answer (as produced)": a.text, "Citation (as produced)": cited,
                "Input tokens": u.input_tokens, "Output tokens": u.output_tokens,
                "Latency (seconds)": round(a.latency_without_waits_s, 1)})
    return list(row.values())


def detail_row(run: str, q: TestQuestion, a: Answer) -> list:
    u = a.usage
    return [RUN_NAMES[run], qid_text(q.number), q.set, q.type, qid_text(q.follow_up_of) if q.follow_up_of else "",
            datetime.now().strftime("%d/%m/%Y"), a.model, u.generation_calls, u.embedding_calls, u.embed_tokens,
            u.thinking_tokens, round(u.wait_seconds, 1), round(a.cost(), 6), "yes" if a.refused else "",
            passages_sent(a), function_calls(a), ", ".join(a.unknown_citations), a.error or ""]


def run_questions(runner: Runner, questions: list[TestQuestion], pause: float,
                  progress=print) -> tuple[Path, Path, Path, list[str]]:
    """Ask every question (follow-ups in the same conversation as their parent) and save the results.
    Returns the results file, the details file, the log and the questions that got no answer."""
    RESULTS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    name = f"{runner.run}_{'+'.join(sorted({q.set for q in questions})).lower()}_{stamp}"
    csv_path, details_path = RESULTS_DIR / f"{name}.csv", RESULTS_DIR / f"{name}_details.csv"
    log_path = LOG_DIR / f"eval_{name}.jsonl"
    answers: dict[int, Answer] = {}
    by_num = {q.number: q for q in questions}
    failed = []
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f, \
            details_path.open("w", newline="", encoding="utf-8-sig") as fd:
        w, wd = csv.writer(f), csv.writer(fd)
        w.writerow(RESULT_COLUMNS)
        wd.writerow(DETAIL_COLUMNS)
        for i, q in enumerate(questions, start=1):
            history = []
            p = q.follow_up_of
            while p is not None and p in answers:          # the conversation this follow-up belongs to
                history.insert(0, answers[p])
                p = by_num[p].follow_up_of if p in by_num else None
            a = runner.ask(q, history)
            answers[q.number] = a
            query_log.append(a.log_record(session_id=f"{runner.run}-{stamp}", run=f"eval-{runner.run}"), log_path)
            w.writerow(result_row(runner.run, q, a))
            wd.writerow(detail_row(runner.run, q, a))
            f.flush()
            fd.flush()
            if a.error or not a.text:
                failed.append(qid_text(q.number))
            u = a.usage
            progress(f"[{i}/{len(questions)}] {qid_text(q.number)} {RUN_NAMES[runner.run]}: "
                     + (a.error or f"{u.input_tokens} in / {u.output_tokens} out tokens, "
                                   f"{a.latency_without_waits_s:.1f} s" + (" (declined)" if a.refused else "")))
            if i < len(questions):
                time.sleep(pause)                          # pacing between questions, outside the latency
    return csv_path, details_path, log_path, failed
