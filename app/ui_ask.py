"""F4-F8 on screen: the 'Ask' tab (lead: Sayed Fadhul Hashem).

A conversation: each question is answered by app/assistant.py and shown with
  - the answer and its citations ([T1] computed figures, [P12] document passages),
  - a 'Sources' panel with every function call (arguments, figures, source) and every retrieved
    passage in full, cited ones first, so each claim can be checked (F5),
  - tokens, response time and cost (F10), and a clear label when the question is declined (F7).
Earlier questions stay in the conversation, so a question can refer to them (F8).
Every question is written to the log file (F10) and saved in the database under the account that asked it
(app/ui_account.py). When sign-in is on (online), only a signed-in account can ask, within its daily limit.
Questions must be in English, like the documents, the data and the test set: any other question is stopped with
a short message before the model is called, so it is not answered, logged or counted (is_english).
"""
from __future__ import annotations

import re
import unicodedata
import uuid

import pandas as pd
import streamlit as st

from app import query_log, ui_account
from app.assistant import REFUSAL, Answer, Assistant
from app.config import APP_REQUEST_TIMEOUT, APP_RETRY_PAUSES, Settings
from app.data_prep import Datasets
from app.gemini import Gemini, failure_tag
from app.retrieval import build_index, index_path, load_index
from app.ui_style import card, card_title

EXAMPLES = [
    "How many Italian restaurants are listed in the Capital Governorate?",
    "What share of Muharraq's residents are Bahraini?",
    "What does the food-safety guideline require for staff health?",
    "How many furniture shops are there in the Southern Governorate?",
    "Would a bakery succeed in block 905?",
]


@st.cache_resource(show_spinner=False)
def get_tools(_ds: Datasets):
    from app.data_tools import DataTools
    return DataTools(_ds)


@st.cache_resource(show_spinner="Loading the document index...")
def get_index(embedding_model: str, chunk_words: int, _settings: Settings, _built_at: float):
    return load_index(_settings)


def _index_for(settings: Settings):
    path = index_path(settings)
    return get_index(settings.embedding_model, settings.chunk_words, settings,
                     path.stat().st_mtime if path.exists() else 0.0)


def _md(text: str) -> str:
    return text.replace("$", r"\$")      # '$' would start a formula in Streamlit markdown


# Common short words of English, and of the languages most often typed in Latin letters in Bahrain (Tagalog,
# Indonesian/Malay, French, Spanish, Portuguese, Italian, German). A word in both lists counts as English.
ENGLISH_WORDS = frozenset("""
a an the of and or but is are was were be been being am how what which who whom whose where when why
many much does did do can could should would will must might may have has had need needs want wants
i me you your my we our us they their them it its he she his her this that these those there here
any all some more most less least fewer than then also only just very not no with without for from
about into onto at in on to by as per between among each every other please tell show list give
find compare count open start run get allowed required rules rule law laws business businesses shop shops
licence license governorate governorates residents people
""".split())
OTHER_WORDS = frozenset("""
ang ng mga sa ay ilan ano saan paano bakit kailangan mayroon ba ko ako kami namin nasa po
yang dan di ke dari untuk dengan ini itu berapa apa bagaimana ada adalah saya bisa boleh jumlah banyak
le la les de des du et est sont une pour dans avec sur au aux il elle y à combien quel quelle quels quelles où
comment pourquoi ce cette ces qui que quoi ne pas ont faut peut je nous vous
el los las del en es son un una para por con qué cuántos cuántas cuál dónde cómo hay se su sus lo mi
o os da das dos em um uma com quantos quantas onde é são há existem
gli di della e è che quanti quante dove sono ci
der die das den dem und ist ein eine für mit von zu im wie viele wo gibt ich kann
""".split()) - ENGLISH_WORDS
NOT_ENGLISH = "BizLocate BH answers questions in English only. Please write your question in English."


def is_english(question: str) -> bool:
    """False for a question that is not in English: it has letters from another alphabet (Arabic, Urdu, Hindi,
    Malayalam, Russian, Chinese ...), or it has at least 2 common words of another language and more of them than
    common English words (Tagalog, Indonesian, French, Spanish ...). Place names such as "Al Seef" are not counted."""
    if any(ch.isalpha() and not unicodedata.name(ch, "").startswith("LATIN") for ch in question):
        return False
    words = re.findall(r"[^\W\d_]+", question.lower())
    english = sum(w in ENGLISH_WORDS for w in words)
    other = sum(w in OTHER_WORDS for w in words)
    return not (other >= 2 and other > english)


CITED = ":green-badge[:material/check: cited]"
NOT_CITED = ":gray-badge[retrieved, not cited]"


def render_answer(a: Answer, number: int) -> None:
    with st.chat_message("user", avatar=":material/person:"):
        st.markdown(_md(a.question))
    with st.chat_message("assistant", avatar=":material/travel_explore:"):
        if a.error:
            if any(code in a.error for code in ("(429)", "(503)", "(504)")):
                st.error("Google's servers are busy right now, so there is no answer. "
                         "Wait a minute and ask again.", icon=":material/cloud_off:")
                st.caption(f"Details: {a.error}")
            else:
                st.error(f"The request failed, so there is no answer: {a.error}", icon=":material/cloud_off:")
            return
        if a.fallback_from:
            st.info(f"Answered by the backup model `{a.model}`, because the main model `{a.fallback_from}` "
                    "was busy. Evaluation runs use only the main model.", icon=":material/swap_horiz:")
        if a.refused:
            st.info("Declined: the answer is not available in the sources (F7).", icon=":material/block:")
        st.markdown(_md(a.text))
        u = a.usage
        st.caption(f"Q{number} · {u.input_tokens:,} input + {u.output_tokens:,} output tokens · "
                   f"{a.latency_s:.1f} s ({a.latency_without_waits_s:.1f} s without rate-limit waits) · "
                   f"{u.generation_calls} generation + {u.embedding_calls} embedding calls · ${a.cost():.5f}"
                   + (" · follow-up" if a.follow_up else ""))
        if a.unknown_citations:
            st.warning(f"Cited id(s) that do not belong to this answer's results or passages: "
                       f"{', '.join(a.unknown_citations)}. Check these claims against the sources.",
                       icon=":material/report:")
        with st.expander(f"Sources for Q{number}: {len(a.tool_results)} computed result(s), "
                         f"{len(a.passages)} passage(s) retrieved", icon=":material/library_books:"):
            for r in sorted(a.tool_results, key=lambda r: r["id"] not in a.cited):
                mark = CITED if r["id"] in a.cited else ":gray-badge[not cited]"
                st.markdown(f"**[{r['id']}] `{r.get('function')}`** {mark} — {_md(str(r.get('source', '')))}")
                st.caption("Arguments: " + ", ".join(f"{k} = {v}" for k, v in (r.get("arguments") or {}).items()))
                if r.get("error"):
                    st.error(r["error"])
                    continue
                st.json(r.get("result", {}), expanded=False)
                if r.get("rows"):
                    st.dataframe(pd.DataFrame(r["rows"]), hide_index=True)
                for n in r.get("notes", []):
                    st.caption("Note: " + n)
            if a.passages:
                st.markdown("**Passages retrieved** (cosine similarity to the question)")
            for p in sorted(a.passages, key=lambda p: p["id"] not in a.cited):
                mark = CITED if p["id"] in a.cited else NOT_CITED
                with st.container(border=True):
                    st.markdown(f"**[{p['id']}]** {_md(p['title'])} · score {p['score']} · {mark}")
                    st.text(p["text"])
            if a.follow_up:
                st.caption(f"Search text used (follow-up): {a.retrieval_query}")


def render_ask(ds: Datasets, settings: Settings, api_key: str | None) -> None:
    login = ui_account.login_settings()
    user = ui_account.current_user()
    if login.required and user is None:
        ui_account.sign_in_panel(login)
        return
    ui_account.show_save_error()
    left = ui_account.questions_left(user, login)        # None = no daily limit
    st.session_state.setdefault("answers", [])
    st.session_state.setdefault("session_id", uuid.uuid4().hex[:8])
    answers: list[Answer] = st.session_state["answers"]

    index = _index_for(settings)
    top = st.columns([3, 1], vertical_alignment="center")
    with top[0]:
        if index is not None:
            st.caption(f":material/menu_book: Document index: {index.info['passages']} passages, "
                       f"`{index.info['embedding_model']}`, {index.info['chunk_words']}-word passages. "
                       ":material/functions: Data: 7 functions over the six datasets.")
        else:
            st.warning("The document index has not been built yet, so questions about the documents cannot be "
                       "answered. Build it once (about 9 requests), or run `python scripts/build_index.py`.",
                       icon=":material/warning:")
            if api_key and st.button("Build the document index now", icon=":material/build:"):
                bar = st.progress(0.0, text="Embedding passages...")
                try:
                    build_index(Gemini(api_key, settings), settings,
                                progress=lambda msg: bar.progress(min(1.0, int(msg.split()[0]) / int(msg.split()[2])), text=msg))
                    st.rerun()
                except Exception as err:
                    st.error(f"{failure_tag(err)}: {err}")
    with top[1]:
        if st.button("New conversation", icon=":material/add_comment:", width="stretch", disabled=not answers):
            st.session_state["answers"] = []
            st.session_state["session_id"] = uuid.uuid4().hex[:8]     # each conversation keeps its own id
            st.rerun()

    if not api_key:
        st.info("Add a Gemini API key (sidebar or .env file) to ask questions.", icon=":material/key:")
        return

    examples = st.empty()          # shown only before the first question (and while questions are left today)
    if not answers and left != 0:
        with examples.container(), card("ask_intro"):
            card_title("tips_and_updates", "What you can ask",
                       sub="Where businesses are, what an area is like (residents, land use, area), and which "
                           "registration and licensing rules apply. Every figure is computed in code and every rule "
                           "is cited to its passage.")
            st.caption("Try an example:")
            cols = st.columns(len(EXAMPLES))
            for c, ex in zip(cols, EXAMPLES):
                if c.button(ex, icon=":material/arrow_outward:", width="stretch"):
                    st.session_state["pending_question"] = ex

    conversation = st.container()
    typed = st.chat_input("Ask a question in English about businesses, areas or licensing rules", disabled=left == 0)
    question = typed or st.session_state.pop("pending_question", None)
    if left == 0:
        question = None
        st.info(f"{ui_account.limit_reason(user, login)} You can ask again after midnight (Bahrain time). "
                "Your questions and answers are on the Query log page.", icon=":material/hourglass_bottom:")
    if question and not is_english(question):
        question = None                          # not sent to the model, not logged, not counted
        st.warning(NOT_ENGLISH, icon=":material/translate:")

    if question:
        examples.empty()
        with conversation:
            notice = st.empty()          # shows each retry, so a slow answer is never a mystery
            gemini = Gemini(api_key, settings, retry_pauses=APP_RETRY_PAUSES, timeout=APP_REQUEST_TIMEOUT,
                            on_wait=lambda msg: notice.info(msg, icon=":material/hourglass_top:"))
            assistant = Assistant(gemini, settings, tools=get_tools(ds), index=index,
                                  fallback_model=settings.fallback_model)
            with st.spinner("Searching the documents, computing figures and writing the answer..."):
                ans = assistant.ask(question, answers)
            notice.empty()
        answers.append(ans)
        record = ans.log_record(session_id=st.session_state["session_id"], run="app")
        if user is not None:
            record["user"] = user.username
        query_log.append(record)                 # the log file (F10)
        ui_account.save(record, user)            # the database (kept when the app restarts)
        st.rerun()                  # draw the page again with the new answer (and 'New conversation' enabled)

    with conversation:
        for i, a in enumerate(answers, start=1):
            render_answer(a, i)
    if answers:
        st.caption(f":material/info: Answers start with “{REFUSAL}” when the sources cannot answer. Questions in this "
                   f"conversation can refer to the previous {settings.history_turns} questions and answers.")
