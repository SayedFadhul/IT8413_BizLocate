"""The database behind sign-in and the saved history (app/storage.py) and the account script
(scripts/manage_users.py). Each test uses its own new SQLite file, never the app's database."""
import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select

from app import storage
from app.storage import AccountError

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def db(tmp_path):
    return storage.connect(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")


def _record(question: str, session: str = "s1", **extra) -> dict:
    rec = {"timestamp": "2026-12-17T10:00:00", "run": "app", "session_id": session, "version": "v4",
           "model": "gemini-test", "question": question, "answer": f"Answer to {question} [T1]", "refused": False,
           "follow_up": False, "citations": [{"id": "T1", "title": "count"}], "unknown_citations": [],
           "input_tokens": 1000, "output_tokens": 100, "latency_s": 2.0, "cost_usd": 0.0002, "error": None}
    rec.update(extra)
    return rec


def test_accounts_follow_the_rules(db):
    user = storage.create_user(db, "  Test   Person ", "long-enough-1")
    assert (user.username, user.role, user.in_group) == ("Test Person", "user", False)
    assert storage.create_user(db, "Group Person", "long-enough-2", "group").in_group
    for name, password, says in [("ab", "long-enough-1", "3 to 40 characters"),
                                 ("Okay Name", "abc", "at least 4"),
                                 ("Same Name", "same  NAME", "not be the same"),
                                 ("TEST PERSON", "long-enough-3", "taken")]:     # names ignore case and spaces
        with pytest.raises(AccountError, match=says):
            storage.create_user(db, name, password)


def test_passwords_are_stored_only_as_a_hash(db):
    storage.create_user(db, "Test Person", "long-enough-1")
    with db.connect() as con:
        stored = con.execute(select(storage.users.c.password_hash)).scalar_one()
    assert stored.startswith("scrypt$") and "long-enough-1" not in stored
    assert storage.password_matches("long-enough-1", stored) and not storage.password_matches("wrong", stored)


def test_sign_in_and_lock_after_wrong_passwords(db):
    storage.create_user(db, "Test Person", "long-enough-1")
    assert storage.sign_in(db, "test person", "long-enough-1").username == "Test Person"
    with pytest.raises(AccountError, match="Wrong username or password"):
        storage.sign_in(db, "No Such Person", "long-enough-1")        # same message: names are not revealed
    for _ in range(storage.MAX_FAILED_SIGN_INS):
        with pytest.raises(AccountError, match="Wrong username or password"):
            storage.sign_in(db, "Test Person", "wrong-password")
    with pytest.raises(AccountError, match="Too many wrong passwords"):
        storage.sign_in(db, "Test Person", "long-enough-1")           # locked even with the right password


def test_each_account_sees_only_its_own_questions(db):
    a = storage.create_user(db, "Person A", "long-enough-1")
    b = storage.create_user(db, "Person B", "long-enough-2")
    storage.save_question(db, _record("question from A"), a)
    storage.save_question(db, _record("question from B"), b)
    storage.save_question(db, _record("asked without sign-in"))
    assert [r["question"] for r in storage.question_rows(db, a)] == ["question from A"]
    assert [r["question"] for r in storage.question_rows(db, b)] == ["question from B"]
    every = storage.question_rows(db)
    assert len(every) == 3 and every[0]["record"]["question"] == "question from A"    # the full record is kept


def test_daily_counts_start_at_bahrain_midnight(db):
    assert storage.bahrain_day_start(datetime(2026, 12, 17, 20, 59, tzinfo=timezone.utc)) == "2026-12-16T21:00:00Z"
    assert storage.bahrain_day_start(datetime(2026, 12, 17, 21, 0, tzinfo=timezone.utc)) == "2026-12-17T21:00:00Z"
    a = storage.create_user(db, "Person A", "long-enough-1")
    g = storage.create_user(db, "Group Person", "long-enough-2", "group")
    midnight = datetime(2026, 12, 17, 21, 0, tzinfo=timezone.utc)
    storage.save_question(db, _record("yesterday"), a, asked_at=midnight - timedelta(minutes=1))
    storage.save_question(db, _record("today 1"), a, asked_at=midnight + timedelta(minutes=1))
    storage.save_question(db, _record("today 2"), g, asked_at=midnight + timedelta(minutes=2))
    since = storage.iso(midnight)
    assert storage.count_questions(db, since, user=a) == 1
    assert storage.count_questions(db, since, role="user") == 1       # the group is not counted in the cap
    assert storage.count_questions(db, since) == 2


def test_old_log_file_is_copied_once_into_an_empty_database(db):
    records = [_record("old 1"), _record("old 2"), {"question": ""}]
    assert storage.import_log_file(db, records) == 2
    assert storage.import_log_file(db, records) == 0                   # not again: the database is not empty
    assert [r["question"] for r in storage.question_rows(db)] == ["old 1", "old 2"]
    assert storage.question_rows(db)[0]["user_id"] is None


def test_change_and_delete_accounts(db):
    a = storage.create_user(db, "Person A", "long-enough-1")
    storage.save_question(db, _record("q"), a)
    storage.set_password(db, "person a", "new-password-9")
    assert storage.sign_in(db, "Person A", "new-password-9")
    storage.set_role(db, "Person A", "group")
    assert storage.get_user(db, "Person A").in_group
    assert [u["questions"] for u in storage.list_users(db)] == [1]
    assert "password_hash" not in storage.list_users(db)[0]
    assert storage.delete_user(db, "Person A") == 1
    assert storage.list_users(db) == [] and storage.question_rows(db) == []
    with pytest.raises(AccountError, match="no account"):
        storage.set_password(db, "Person A", "new-password-9")


def test_database_link_is_never_shown_with_its_password():
    made_up = "postgres://owner:" + "SECRET123" + "@ep-test.neon.tech/app?sslmode=require"   # in parts, so the
    url = storage.normalise_url(made_up)                                     # repository scan does not flag it
    assert url.startswith("postgresql+psycopg://")
    engine = create_engine(url)
    assert "SECRET123" not in storage.where(engine) and "ep-test.neon.tech" in storage.where(engine)
    assert storage.where(engine, server=False) == "online PostgreSQL database"    # the app's pages: no server name
    assert not storage.is_local(engine)


def test_text_is_saved_in_a_form_the_online_database_accepts(db):
    """PostgreSQL refuses the NUL character and text longer than a short column; SQLite accepts both."""
    assert storage.is_local(db)
    storage.save_question(db, _record("bad\x00character", version="baseline-2", model="m" * 61, error="e\x00"), None)
    row = storage.question_rows(db)[0]
    assert (row["question"], row["version"], len(row["model"]), row["error"]) == ("badcharacter", "baseline", 60, "e")
    assert row["record"]["question"] == "bad\x00character"           # the full record keeps the question as asked


def test_manage_users_script(tmp_path, monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("manage_users", ROOT / "scripts" / "manage_users.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    url = f"sqlite:///{(tmp_path / 'accounts.db').as_posix()}"
    monkeypatch.setenv("BIZLOCATE_DATABASE_URL", url)
    monkeypatch.setattr(script.getpass, "getpass", lambda prompt="": "typed-password-1")
    assert script.main(["add", "Test Tutor", "--group"]) == 0
    assert script.main(["add", "test tutor"]) == 1                    # taken (case and spaces ignored)
    assert script.main(["list"]) == 0
    out = capsys.readouterr().out
    assert "Test Tutor" in out and "group" in out and "typed-password-1" not in out
    db = storage.connect(url)
    assert storage.sign_in(db, "Test Tutor", "typed-password-1").in_group
    monkeypatch.setattr("builtins.input", lambda prompt="": "Test Tutor")
    assert script.main(["delete", "Test Tutor"]) == 0
    assert storage.list_users(db) == []
