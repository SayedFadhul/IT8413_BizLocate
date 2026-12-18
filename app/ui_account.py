"""Enhancement on screen: sign-in, sign-up, sign-out and the daily question limit.

Sign-in is on only when the app's settings say so: online, the Secrets hold

    [database]
    url = "postgresql://..."     # the online database (never in the repository)
    [login]
    required = true

On a computer without these settings the app works as before, with no sign-in, and every question is saved in
the local database file (logs/bizlocate.db). Environment variables with the same meaning (BIZLOCATE_DATABASE_URL,
BIZLOCATE_LOGIN_REQUIRED, ...) are used first when they are set. With sign-in on, the Dashboard, Report and Data pages
stay open to everyone; asking questions and the history need an account. Accounts in the "group" role (the
project group and the tutor) see every question and have no daily limit; other accounts see only their own.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import streamlit as st

from app import query_log, storage
from app.storage import AccountError, User
from app.ui_style import card, card_title

PRIVACY_NOTE = ("Your username and every question you ask, with its answer, are saved in the project's database, so "
                "you can see your history. The project group and the course tutor can read all saved questions. "
                "Do not type personal details in your questions. Your password is stored only as a scrambled hash.")
NO_DATABASE = "The database cannot be reached just now. Try again in a minute."


@dataclass(frozen=True)
class LoginSettings:
    required: bool = False             # an account is needed to ask questions and see the history
    signup: bool = True                # people can make their own account
    daily_limit: int = 10              # questions a day for each account outside the group
    all_users_daily_limit: int = 120   # for all those accounts together: a question makes up to 3 model
                                       # requests, and the free key has a daily request limit


def _setting(section: str, key: str, env: str, default):
    """A setting from the environment, otherwise from the Secrets, otherwise the default."""
    value = os.environ.get(env)
    if value is None:
        try:
            value = st.secrets.get(section, {}).get(key)
        except Exception:              # no secrets file on this computer
            value = None
    return default if value is None else value


def _true(value) -> bool:
    return value if isinstance(value, bool) else str(value).strip().lower() in ("1", "true", "yes", "on")


def login_settings() -> LoginSettings:
    d = LoginSettings()
    return LoginSettings(
        required=_true(_setting("login", "required", "BIZLOCATE_LOGIN_REQUIRED", d.required)),
        signup=_true(_setting("login", "signup", "BIZLOCATE_SIGNUP", d.signup)),
        daily_limit=int(_setting("login", "daily_limit", "BIZLOCATE_DAILY_LIMIT", d.daily_limit)),
        all_users_daily_limit=int(_setting("login", "all_users_daily_limit", "BIZLOCATE_ALL_USERS_DAILY_LIMIT",
                                           d.all_users_daily_limit)),
    )


def database_url() -> str | None:
    """The online database's link from the Secrets (or the environment); None = the local SQLite file."""
    return _setting("database", "url", "BIZLOCATE_DATABASE_URL", None)


@st.cache_resource(show_spinner="Opening the database...")
def _engine(url: str | None):
    engine = storage.connect(url)
    if storage.is_local(engine):    # once, the questions asked on this computer before its database file existed
        storage.import_log_file(engine, query_log.read())   # (never copied into the online database)
    return engine


def engine():
    return _engine(database_url())


# Every click redraws the whole page, so the database reads are kept for a minute (and cleared after a question
# is saved): the page does not read the database again on each click.
@st.cache_data(ttl=60, show_spinner=False)
def _rows(url: str | None, user_id: int | None) -> list[dict]:
    return storage.question_rows(_engine(url), None if user_id is None else User(user_id, "", ""))


@st.cache_data(ttl=60, show_spinner=False)
def _today(url: str | None, user_id: int, since: str) -> tuple[int, int]:
    db = _engine(url)
    return (storage.count_questions(db, since, user=User(user_id, "", "")),
            storage.count_questions(db, since, role="user"))


@st.cache_data(ttl=60, show_spinner=False)
def _accounts(url: str | None) -> list[dict]:
    return storage.list_users(_engine(url))


def saved_questions(user: User | None = None) -> list[dict]:
    """The saved questions, oldest first: this account's only, or every question when no account is given."""
    return _rows(database_url(), None if user is None else user.id)


def accounts() -> list[dict]:
    return _accounts(database_url())


# ---------------------------------------------------------------------------- the signed-in account
def current_user() -> User | None:
    return st.session_state.get("user")


def _start(user: User) -> None:
    """A new sign-in starts a new conversation."""
    st.session_state["user"] = user
    st.session_state["answers"] = []
    st.session_state.pop("session_id", None)


def sign_out() -> None:
    for key in ("user", "answers", "session_id"):
        st.session_state.pop(key, None)


def questions_left(user: User | None, ls: LoginSettings) -> int | None:
    """Questions this account may still ask today (Bahrain time); None = no limit."""
    if not ls.required or user is None or user.in_group:
        return None
    try:
        own, everyone = _today(database_url(), user.id, storage.bahrain_day_start())
    except Exception:                  # the database cannot be reached just now: the limit cannot be checked
        return None
    return max(0, min(ls.daily_limit - own, ls.all_users_daily_limit - everyone))


def limit_reason(user: User, ls: LoginSettings) -> str:
    """Why no question is left today: this account's own limit, or the limit for all visitors together."""
    own, _ = _today(database_url(), user.id, storage.bahrain_day_start())
    if own >= ls.daily_limit:
        return f"You have reached your daily limit ({ls.daily_limit} questions)."
    return "Today's questions for all visitors are used up."


def save(record: dict, user: User | None) -> None:
    """Save a question in the database. If that fails the answer is still shown and the log file keeps it."""
    try:
        storage.save_question(engine(), record, user)
    except Exception as err:           # only the kind of error is shown (the message could name the server)
        st.session_state["db_error"] = type(err).__name__
    for cached in (_rows, _today, _accounts):
        cached.clear()


def show_save_error() -> None:
    err = st.session_state.pop("db_error", None)
    if err:
        st.warning(f"The last question could not be saved in the database ({err}); it is in the log file.",
                   icon=":material/database:")


# ---------------------------------------------------------------------------- screens
def sidebar_account(ls: LoginSettings) -> None:
    """Who is signed in, the questions left today and 'Sign out' (inside the sidebar)."""
    if not ls.required:
        return
    user = current_user()
    if user is None:
        st.caption(":material/account_circle: Not signed in. Sign in on the **Ask** page to ask questions.")
        return
    st.caption(f":material/account_circle: Signed in as **{user.username}**"
               + (" · group (sees every question)" if user.in_group else ""))
    left = questions_left(user, ls)
    if left is not None:
        st.caption(f":material/hourglass_bottom: Questions left today: {left} of {ls.daily_limit}")
    if st.button("Sign out", icon=":material/logout:", key="sign_out", width="stretch"):
        sign_out()
        st.rerun()


def sign_in_panel(ls: LoginSettings) -> None:
    """Sign in, or create an account (shown on the Ask page when nobody is signed in)."""
    with card("sign_in"):
        card_title("lock", "Sign in to ask questions",
                   sub="The Dashboard, Report and Data pages work without an account. Questions and their history "
                       "need one, so each person sees only their own questions.")
        tabs = st.tabs(["Sign in", "Create an account"] if ls.signup else ["Sign in"])
        with tabs[0]:
            with st.form("sign_in_form", border=False, clear_on_submit=True):
                name = st.text_input("Username", key="sign_in_name", autocomplete="username")
                password = st.text_input("Password", type="password", key="sign_in_password",
                                         autocomplete="current-password")
                go = st.form_submit_button("Sign in", type="primary", icon=":material/login:")
            if go:
                try:
                    user = storage.sign_in(engine(), name, password)
                except AccountError as err:
                    st.error(str(err), icon=":material/error:")
                except Exception:
                    st.error(NO_DATABASE, icon=":material/database:")
                else:
                    _start(user)
                    st.rerun()
        if ls.signup:
            with tabs[1]:
                with st.form("sign_up_form", border=False, clear_on_submit=True):
                    name = st.text_input("Username", key="sign_up_name", autocomplete="username",
                                         help="3 to 40 characters: letters, digits and spaces (also . _ -).")
                    password = st.text_input("Password", type="password", key="sign_up_password",
                                             autocomplete="new-password",
                                             help=f"At least {storage.MIN_PASSWORD} characters, not your username.")
                    again = st.text_input("Repeat the password", type="password", key="sign_up_again",
                                          autocomplete="new-password")
                    st.caption(f":material/shield_person: {PRIVACY_NOTE}")
                    agree = st.checkbox("I understand how my questions are saved", key="sign_up_agree")
                    go = st.form_submit_button("Create account", type="primary", icon=":material/person_add:")
                if go:
                    if password != again:
                        st.error("The two passwords are not the same.", icon=":material/error:")
                    elif not agree:
                        st.error("Tick the box to say you understand how your questions are saved.",
                                 icon=":material/error:")
                    else:
                        try:
                            user = storage.create_user(engine(), name, password)
                        except AccountError as err:
                            st.error(str(err), icon=":material/error:")
                        except Exception:
                            st.error(NO_DATABASE, icon=":material/database:")
                        else:
                            _start(user)
                            st.rerun()
