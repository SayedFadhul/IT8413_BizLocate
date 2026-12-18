# BizLocate BH – Business Location and Licensing Assistant

IT8413 Generative AI for Data Insights · Bahrain Polytechnic · Group Project, Brief D · **Group G3**

BizLocate BH helps advisors answer people who want to open a small business in Bahrain: **where** similar businesses are, **what each area is like** (residents, land use, area) and **which registration and licensing rules apply**. Every number is computed in code from published datasets, every rule is quoted word for word from its official document and cited, and the tool says so when the sources cannot answer.

**Try it online:** https://bizlocate-bh.streamlit.app

## Team

| Member | Leads |
|---|---|
| Sayed Fadhul Hashem | F6–F8 (combined questions, refusal, follow-ups), F10 (query log, settings), evaluation, test set, repository and report |
| Mohamed Alradhi | F2–F3 (filters, dashboard), F5 (retrieval and citations), interventions, Responsible AI |
| Ali Haji | F1 (data preparation), F4 (data questions), F9 (report export), vendor benchmark |

Each member commits their own work from their own GitHub account.

## Run it on your computer (Windows)

1. Install **Python 3.12** from python.org (tick *Add Python to PATH*).
2. Get the code, in a folder outside OneDrive:
   ```
   cd C:\Users\<your name>\Projects
   git clone https://github.com/SayedFadhul/IT8413_BizLocate.git
   cd IT8413_BizLocate
   ```
3. Install the libraries:
   ```
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```
4. Add your Gemini API key (free at https://aistudio.google.com/apikey): copy `.env.example` to `.env` and write your key after `GEMINI_API_KEY=`. Git ignores `.env`, so the key is never committed. (You can also type the key in the app's sidebar.)
5. Run the tests: `python -m pytest -q`
6. Start the app: `streamlit run streamlit_app.py` (it opens at http://localhost:8501)

The documents and their search index come with the code (in `documents/`), so there is nothing else to download. On macOS or Linux, use `python3` and `source .venv/bin/activate`.

## Using the app

- **Sidebar:** the account signed in (online), the version (v1, v2, ...), the settings in use and what each version changed (F10), and the filters (F2): governorates, then Businesses, Population and Land use sections; *Reset filters* selects everything again.
- **Dashboard:** summary figures, charts and a map for the filters (F3).
- **Ask:** questions about the data, the documents or both. Answers cite figures as `[T1]` and passages as `[P12]`, and *Sources* shows them in full. Follow-up questions work. When the sources cannot answer, the reply starts with “This is not available in the sources.” (F4–F8) Online, asking needs an account: sign in, or create one on this page.
- **Report:** downloads the report for the filters as a PDF (A4) or an HTML file, with the same content, and the figures as CSV (F9).
- **Query log:** every question with its answer, citations, time, tokens and cost (F10), grouped into conversations. Online, each account sees only its own questions; the group accounts see all of them and the analysis of the saved record (questions per day, what they needed, response time, cost).
- **Data & sources:** the datasets, every preparation step and the sources (F1).

## How it answers a question

1. It finds the 8 document passages closest to the question (`gemini-embedding-2`, cosine similarity).
2. The model (`gemini-3.1-flash-lite`) can call 7 functions that compute figures from the datasets; it never calculates a number itself.
3. It writes the answer only from those figures and passages, with a citation after each sentence (at most 3 model calls).
4. The citations are checked against what the model received.

All settings are in `app/config.py` and shown in the sidebar.

**When Google is busy** (error 503) or a limit is reached (429), the app tries again after 5 and 15 seconds and shows the wait on screen. If the main model is still busy, the backup model (`gemini-3.5-flash-lite`, also free) answers, the answer says so, and the query log records it (`fallback_from`). Evaluation runs never use the backup: they wait 30 and 60 seconds and record a failure if the model is still busy, so every scored answer comes from `gemini-3.1-flash-lite`.

## Evaluation

```
python scripts/run_eval.py --run v1 --test-set "<path to G3 - Test Set and Results.xlsx>"
python scripts/fill_results.py --test-set "<path to G3 - Test Set and Results.xlsx>" results/<run>_development_<date>.csv
```
`--run` can be `control` (question only), `baseline` (all sources pasted in, no retrieval or tools) or a version of the tool: `v1`, `v2`, `v3` or `v4`. Each version changes one setting of the version before it (`V2_CHANGE`, `V3_CHANGE`, `V4_CHANGE` in `app/config.py`): v2 turns on `check_rule`, one extra rule in the system prompt (`CHECK_RULE` in `app/assistant.py`); v3 lets the model think before it answers (`thinking_level` low; thinking tokens are billed as output tokens); v4 takes the sentence on the 2014 change of governorates out of the area function's description, so the model calls the function to get the figures and the note (`area_note_in_description` off). Runs use the **development** questions. The held-out questions stay locked until the final evaluation (`--final`).

Each run saves `results/<run>_development_<date>.csv` in the columns of the workbook's Results sheet (input tokens are the generation prompt tokens, latency leaves out rate-limit waits, the scoring columns are empty) and `..._details.csv` (calls, embedding tokens, cost, the passages sent and the function calls). `fill_results.py` puts a run into the Results sheet and keeps the workbook's drop-down lists and formulas; scores filled into a results file go in the same way.

## Online version

The online app runs on Streamlit Community Cloud from the `main` branch (Python 3.12), and every push updates it. Online, asking questions needs an account, and every question is saved in a free PostgreSQL database (Neon), so the history is kept when the app restarts (the app's own log file is wiped on each restart). Each account sees only its own questions; the group accounts (the three members and the tutor) see every question, have no daily limit and see the analysis. Anyone can create an account on the Ask page, with 10 questions a day each and 120 a day for all these accounts together, so the free key's daily request limit is not used up (both can be changed in `[login]`: `daily_limit`, `all_users_daily_limit`). Passwords are stored only as a scrypt hash, and an account is locked for 15 minutes after 5 wrong passwords. Every question is still written to the log file too (F10).

The app's **Secrets** on share.streamlit.io hold the key, the database link (it contains the database password) and the sign-in switch. They are never put in the repository:

```toml
GEMINI_API_KEY = "your-key"

[database]
url = "<the connection string from Neon>"

[login]
required = true
```

To make or change accounts, put the same `[database]` lines in `.streamlit/secrets.toml` on your computer (git ignores this file) and run, for example:

```
python scripts/manage_users.py add "Your Name" --group
python scripts/manage_users.py list
```

The script asks for the password twice and never shows it; give each person their password in private. `python scripts/manage_users.py --help` lists the other commands (new password, role, delete). On a computer without these settings there is no sign-in, and questions are saved in `logs/bizlocate.db` (git-ignored). Evaluation runs are done on a computer.

## Data and documents

- **6 datasets** (5,330 rows) from data.gov.bh, under the Bahrain Open Government Data License v1.1: business locations (restaurants and cafes, other shops, supermarkets), population, land use and area. They are linked by **governorate**.
- **8 official documents** from MOIC and MOH: the Commercial Register law and its regulation, two amendments, two guides, a service notice and a food-safety guideline. They are stored unchanged in `documents/`, with G3's OCR text of the two scanned ones and the search index. A test checks every file against its SHA-256, and `python scripts/setup_sources.py --check` compares them with the publishers' current files. Their terms are explained in [ATTRIBUTION.md](ATTRIBUTION.md).

Details: [data/sources.csv](data/sources.csv) (every source with its licence or terms) and [ATTRIBUTION.md](ATTRIBUTION.md) (licence statement and the documents' terms).

## Files

| Path | What it is |
|---|---|
| `streamlit_app.py` | the app |
| `app/` | the code, one file per feature: `data_prep` (F1), `filters` (F2), `dashboard` (F3), `data_tools` (F4), `documents` and `retrieval` (F5), `assistant` (F6–F8), `report` and `report_pdf` (F9), `query_log` (F10), `storage`, `ui_account` and `log_analysis` (accounts, the saved questions and their analysis), plus `config` (all settings), `gemini` (the API client), and `palette` and `ui_style` (colours and look; the theme is in `.streamlit/config.toml`) |
| `data/` | the six datasets, unchanged, with `sources.csv` and the documents' checksums |
| `documents/` | the 8 official PDFs, unchanged, the OCR text of the two scans and the search index |
| `scripts/` | check the documents against the publishers, rebuild the index, run evaluations and put them into the results workbook, make accounts for the online version |
| `results/` | evaluation outputs |
| `tests/` | tests (no API key needed) |

**Rules we follow:** no API key or database password is ever committed, and the held-out questions are never used before the final evaluation.
