"""The app starts without errors (a feature is shown only when all its files are present), the
'Reset filters' button selects everything again, and the sidebar says what each version changes.
With sign-in on: questions need an account, the daily limit stops questions, a question not in English is stopped,
and the Query log shows each account only its own questions (the group sees all of them and the analysis).
Runs the Streamlit script headless with a made-up API key, so the tests also pass on a computer without a key;
no request is ever sent. Every test uses its own new database file, never the app's own."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import query_log, storage, ui_ask
from app.assistant import Answer

APP = Path(__file__).resolve().parents[1] / "streamlit_app.py"
TABS = ["Dashboard", "Ask", "Report", "Query log", "Data & sources"]


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'app.db').as_posix()}"
    monkeypatch.setenv("BIZLOCATE_DATABASE_URL", url)
    monkeypatch.setenv("GEMINI_API_KEY", "not-a-real-key")                  # the question box needs a key; none is used
    monkeypatch.setattr(query_log, "read", lambda *args, **kwargs: [])     # no old log file to copy in
    return storage.connect(url)


def _app(login: bool = False, user=None, **login_settings) -> AppTest:
    at = AppTest.from_file(str(APP), default_timeout=180)
    at.secrets["login"] = {"required": login, **login_settings}
    if user is not None:
        at.session_state["user"] = user
    return at


def _record(question: str) -> dict:
    return {"timestamp": "2026-12-17T10:00:00", "run": "app", "session_id": "s1", "version": "v4", "model": "m",
            "question": question, "answer": "An answer [T1].", "refused": False, "citations": [{"id": "T1", "title": ""}],
            "input_tokens": 1000, "output_tokens": 100, "latency_s": 2.0, "cost_usd": 0.0002, "error": None}


def _no_error(at: AppTest) -> None:
    assert not at.exception, [e.value for e in at.exception]


def _by_label(widgets, label):
    return next(w for w in widgets if w.label == label)


def test_app_starts_without_errors():
    at = _app()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    labels = [t.label for t in at.tabs]
    for tab in TABS:                                   # each tab label is an icon and the tab name
        assert any(label.endswith(" " + tab) for label in labels), (tab, labels)
    assert any("Settings in use" == e.label for e in at.sidebar.expander)   # F10: settings always shown


def test_reset_filters_selects_everything_again():
    at = _app()
    at.run()
    govs = _by_label(at.sidebar.multiselect, "Governorates")
    everything = list(govs.value)
    govs.unselect("Capital").run()
    _by_label(at.sidebar.multiselect, "Business groups").unselect("Other Shops").run()
    _by_label(at.sidebar.multiselect, "Sex").unselect("Female").run()
    _by_label(at.sidebar.select_slider, "Population years (mid-year estimates)").set_value((2013, 2025)).run()
    assert "Capital" not in _by_label(at.sidebar.multiselect, "Governorates").value

    _by_label(at.sidebar.button, "Reset filters").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert _by_label(at.sidebar.multiselect, "Governorates").value == everything
    assert "Other Shops" in _by_label(at.sidebar.multiselect, "Business groups").value
    assert "Female" in _by_label(at.sidebar.multiselect, "Sex").value
    assert _by_label(at.sidebar.select_slider, "Population years (mid-year estimates)").value == (2010, 2025)


def test_sidebar_says_what_each_version_changes():
    at = _app()
    at.run()
    assert any(c.value.endswith("v1 is the starting version.") for c in at.sidebar.caption)

    at.sidebar.segmented_control(key="version").set_value("v3").run()
    assert not at.exception, [e.value for e in at.exception]
    assert any(c.value.endswith("v3 = v2 + thinking set to low.") for c in at.sidebar.caption)
    box = _by_label(at.sidebar.expander, "What changed in each version")
    assert [m.value for m in box.markdown] == ["**v2** · Check rule in the prompt: off → on",
                                               "**v3** · Thinking: default → low",
                                               "**v4** · Area change note in the function description: on → off"]
    assert len(box.caption) == 3 and all(c.value.startswith("Why: in v") for c in box.caption)


def test_sign_in_is_needed_to_ask_when_it_is_on(db):
    storage.create_user(db, "Test Person", "long-enough-1")
    at = _app(login=True)
    at.run()
    _no_error(at)
    assert not at.chat_input                                       # no question box before signing in
    assert any("Not signed in" in c.value for c in at.sidebar.caption)

    at.text_input(key="sign_in_name").set_value("Test Person")
    at.text_input(key="sign_in_password").set_value("wrong-password")
    _by_label(at.button, "Sign in").click().run()
    assert any("Wrong username or password" in e.value for e in at.error)

    at.text_input(key="sign_in_name").set_value("test person")
    at.text_input(key="sign_in_password").set_value("long-enough-1")
    _by_label(at.button, "Sign in").click().run()
    _no_error(at)
    assert at.session_state["user"].username == "Test Person"
    assert len(at.chat_input) == 1
    captions = [c.value for c in at.sidebar.caption]
    assert any("Signed in as **Test Person**" in c for c in captions)
    assert any("Questions left today: 10 of 10" in c for c in captions)

    _by_label(at.sidebar.button, "Sign out").click().run()
    assert "user" not in at.session_state and not at.chat_input


def test_sign_up_needs_the_privacy_tick(db):
    at = _app(login=True)
    at.run()
    for agree in (False, True):
        at.text_input(key="sign_up_name").set_value("New Person")
        at.text_input(key="sign_up_password").set_value("long-enough-2")
        at.text_input(key="sign_up_again").set_value("long-enough-2")
        at.checkbox(key="sign_up_agree").set_value(agree)
        _by_label(at.button, "Create account").click().run()
        _no_error(at)
        if not agree:
            assert any("Tick the box" in e.value for e in at.error)
            assert storage.get_user(db, "New Person") is None
    assert at.session_state["user"].username == "New Person" and at.session_state["user"].role == "user"
    assert storage.get_user(db, "new person") is not None


def test_daily_limit_stops_questions(db):
    user = storage.create_user(db, "Test Person", "long-enough-1")
    storage.save_question(db, _record("the one question for today"), user)
    at = _app(login=True, user=user, daily_limit=1)
    at.run()
    _no_error(at)
    assert at.chat_input[0].proto.disabled
    assert any("reached your daily limit (1 questions)" in i.value for i in at.info)
    assert any("Questions left today: 0 of 1" in c.value for c in at.sidebar.caption)


def test_query_log_shows_each_account_only_its_own_questions(db):
    person = storage.create_user(db, "Person A", "long-enough-1")
    group = storage.create_user(db, "Group Person", "long-enough-2", "group")
    storage.save_question(db, _record("question from A"), person)
    storage.save_question(db, _record("question from the group"), group)

    def log_table(at):
        return next(d.value for d in at.dataframe if "question" in d.value.columns)

    def has_analysis(at):
        return any("Questions per day" in m.label for m in at.metric)

    at = _app(login=True, user=person)
    at.run()
    _no_error(at)
    assert log_table(at)["question"].tolist() == ["question from A"] and not has_analysis(at)

    at = _app(login=True, user=group)
    at.run()
    _no_error(at)
    assert sorted(log_table(at)["question"]) == ["question from A", "question from the group"]
    assert has_analysis(at)


def test_a_question_is_saved_under_the_account_that_asked(db, monkeypatch):
    """The model is replaced by a made-up answer, so no request is sent; the log file is not written."""
    class MadeUpAssistant:
        def __init__(self, *args, **kwargs):
            pass

        def ask(self, question, history):
            return Answer(question=question, text="There are 61 shops [T1].", cited=["T1"], model="gemini-test",
                          tool_results=[{"id": "T1", "function": "count_businesses", "source": "test", "result": {}}],
                          version="v4", latency_s=1.0, timestamp="2026-12-17T22:00:00")

    written = []
    monkeypatch.setattr(ui_ask, "Gemini", lambda *args, **kwargs: None)
    monkeypatch.setattr(ui_ask, "Assistant", MadeUpAssistant)
    monkeypatch.setattr(query_log, "append", lambda record, *args: written.append(record))
    user = storage.create_user(db, "Test Person", "long-enough-1")
    at = _app(login=True, user=user, daily_limit=2)
    at.run()
    at.chat_input[0].set_value("How many shops are in Muharraq?").run()
    _no_error(at)
    saved = storage.question_rows(db, user)
    assert [r["question"] for r in saved] == ["How many shops are in Muharraq?"]
    assert saved[0]["username"] == "Test Person" and written[0]["user"] == "Test Person"    # database and log file
    assert any("Questions left today: 1 of 2" in c.value for c in at.sidebar.caption)
    at.chat_input[0].set_value("And in the Capital?").run()
    _no_error(at)
    assert len(storage.question_rows(db, user)) == 2 and at.chat_input[0].proto.disabled


def test_a_question_not_in_english_is_stopped(db, monkeypatch):
    """It gets a short message: the model is never called, and nothing is saved or counted."""
    asked = []

    class MadeUpAssistant:
        def __init__(self, *args, **kwargs):
            pass

        def ask(self, question, history):
            asked.append(question)
            return Answer(question=question, text="There are 61 shops [T1].", cited=["T1"], model="gemini-test",
                          tool_results=[{"id": "T1", "function": "count_businesses", "source": "test", "result": {}}],
                          version="v4", latency_s=1.0, timestamp="2026-12-17T22:00:00")

    monkeypatch.setattr(ui_ask, "Gemini", lambda *args, **kwargs: None)
    monkeypatch.setattr(ui_ask, "Assistant", MadeUpAssistant)
    monkeypatch.setattr(query_log, "append", lambda record, *args: None)
    user = storage.create_user(db, "Test Person", "long-enough-1")
    at = _app(login=True, user=user, daily_limit=2)
    at.run()
    at.chat_input[0].set_value("كم عدد المحلات في المحرق؟").run()
    _no_error(at)
    assert any(w.value == ui_ask.NOT_ENGLISH for w in at.warning)
    assert asked == [] and storage.question_rows(db, user) == []
    assert any("Questions left today: 2 of 2" in c.value for c in at.sidebar.caption)
    at.chat_input[0].set_value("How many shops are in Muharraq?").run()       # English still works
    _no_error(at)
    assert asked == ["How many shops are in Muharraq?"] and len(storage.question_rows(db, user)) == 1


def test_cap_for_all_visitors_together(db):
    first = storage.create_user(db, "First Visitor", "long-enough-1")
    second = storage.create_user(db, "Second Visitor", "long-enough-2")
    storage.save_question(db, _record("a question"), first)
    at = _app(login=True, user=second, daily_limit=10, all_users_daily_limit=1)
    at.run()
    _no_error(at)
    assert at.chat_input[0].proto.disabled
    assert any("questions for all visitors are used up" in i.value for i in at.info)


def test_app_still_opens_when_the_database_cannot_be_reached(monkeypatch):
    monkeypatch.setenv("BIZLOCATE_DATABASE_URL", "postgresql://nobody@127.0.0.1:1/none?connect_timeout=2")
    at = _app(login=True)
    at.run()
    _no_error(at)                                       # the dashboard and report still work
    at.text_input(key="sign_in_name").set_value("Test Person")
    at.text_input(key="sign_in_password").set_value("long-enough-1")
    _by_label(at.button, "Sign in").click().run()
    _no_error(at)
    assert any("cannot be reached" in e.value for e in at.error)
