# BizLocate BH

**Business location and licensing assistant for Bahrain**

IT8413 Generative AI for Data Insights · Bahrain Polytechnic · Group G3 · Brief D

[![Open the app](https://static.streamlit.io/badges/streamlit_badge_black_white.svg)](https://bizlocate-bh.streamlit.app)

BizLocate BH helps advisors answer people who want to open a small business in Bahrain: **where** similar businesses are, **what each area is like** and **which registration and licensing rules apply**. Every number is computed in code from published datasets, every rule is quoted from its official document with a citation, and the app says so when the sources cannot answer.

![The dashboard](docs/screenshots/dashboard.png)

## What it does

| Page | What you can do |
|---|---|
| **Dashboard** | Figures, charts and a map for the governorates and businesses picked in the sidebar |
| **Ask** | Questions about the data, the rules or both, with follow-ups. Figures are cited as `[T1]`, passages as `[P12]` |
| **Report** | The current selection as a PDF or HTML report, and its figures as CSV |
| **Query log** | Every question with its answer, citations, time, tokens and cost, grouped into conversations |
| **Data & sources** | The datasets, every preparation step and the licences |

<table>
  <tr>
    <td width="33%"><img src="docs/screenshots/ask.png" alt="An answer with cited figures and passages"><br>Answers with citations</td>
    <td width="33%"><img src="docs/screenshots/pdf-report.png" alt="The PDF report"><br>PDF report</td>
    <td width="33%"><img src="docs/screenshots/query-log.png" alt="The query log"><br>Query log</td>
  </tr>
</table>

## Run it on your computer

You need **Python 3.12** and a free Gemini API key from https://aistudio.google.com/apikey. Use a folder outside OneDrive.

```powershell
git clone https://github.com/SayedFadhul/IT8413_BizLocate.git
cd IT8413_BizLocate
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Open `.env` and write your key after `GEMINI_API_KEY=`. Then run the tests (no key needed) and start the app, which opens at http://localhost:8501:

```powershell
python -m pytest -q
streamlit run streamlit_app.py
```

The documents and their search index come with the code, so there is nothing else to download. On macOS or Linux, use `python3`, `source .venv/bin/activate` and `cp`.

## Keys and passwords

No key or password is ever put in the repository.

- **On your computer:** the key goes in `.env`, which Git ignores (you can also type it in the sidebar). There is no sign-in, and questions are saved in `logs/bizlocate.db`.
- **Online:** the app's **Secrets** on share.streamlit.io hold the key, the database link and the sign-in switch:

```toml
GEMINI_API_KEY = "your-key"

[database]
url = "<the connection string from Neon>"

[login]
required = true
```

To make accounts, put the same `[database]` lines in `.streamlit/secrets.toml` on your computer (Git ignores it) and run `python scripts/manage_users.py add "Name" --group` (`list` shows them, `--help` the other commands). The script asks for the password and never shows it.

## Online version

- Runs on Streamlit Community Cloud from the `main` branch; every push updates it.
- Asking needs an account. Anyone can create one on the Ask page, with **10 questions a day**, and **120 a day** for all these accounts together (`daily_limit` and `all_users_daily_limit` in `[login]`).
- Every question is saved in a free PostgreSQL database (Neon), so the history is kept when the app restarts. Each account sees only its own questions; the group accounts see all of them and the analysis.
- Passwords are stored only as a scrypt hash, and 5 wrong passwords lock an account for 15 minutes.

## How it answers

1. It finds the 8 document passages closest to the question (`gemini-embedding-2`).
2. The model (`gemini-3.1-flash-lite`) calls 7 functions that compute figures from the datasets; it never calculates a number itself.
3. It answers only from those figures and passages, with a citation after each sentence, and the citations are checked.
4. When Google is busy, it waits and tries again, then the backup model (`gemini-3.5-flash-lite`) answers and the answer says so.

All settings are in `app/config.py` and shown in the sidebar, with what each version changes.

## Evaluation

```powershell
python scripts/run_eval.py --run v1 --test-set "<path to G3 - Test Set and Results.xlsx>"
python scripts/fill_results.py --test-set "<path to the workbook>" results/<run>_development_<date>.csv
```

`--run` is `control` (question only), `baseline` (all sources pasted in, no search or functions) or a version: `v1` to `v4`. Each version changes one setting of the one before (`app/config.py`): **v2** adds a checking rule to the prompt, **v3** lets the model think first (thinking level low), **v4** takes the note on the 2014 change of governorates out of the area function's description. Each run saves its results in `results/`, and `fill_results.py` puts them into the workbook's Results sheet. Evaluation runs never use the backup model, and the held-out questions only run with `--final`.

## Data and documents

- **6 datasets** from data.gov.bh (Bahrain Open Government Data License v1.1): business locations, population, land use and area, linked by governorate.
- **8 official documents** from MOIC and MOH (Commercial Register law and regulation, amendments, guides, a service notice and a food-safety guideline), stored unchanged in `documents/`. A test checks each file's SHA-256, and `python scripts/setup_sources.py --check` compares them with the publishers' files.
- Every source with its licence: [data/sources.csv](data/sources.csv). Licence statement and terms: [ATTRIBUTION.md](ATTRIBUTION.md).

## Team

| Member | Leads |
|---|---|
| Sayed Fadhul Hashem | F6–F8 (combined questions, refusal, follow-ups), F10 (query log, settings), evaluation, test set and repository |
| Mohamed Alradhi | F2–F3 (filters, dashboard), F5 (retrieval and citations), interventions, Responsible AI |
| Ali Haji | F1 (data preparation), F4 (data questions), F9 (report export), vendor benchmark |
| All of us | the project report |

Each member commits their own work from their own GitHub account.

<details>
<summary><b>Which file does what</b></summary>

| Path | What it is |
|---|---|
| `streamlit_app.py` | the app |
| `app/` | one file per feature: `data_prep` (F1), `filters` (F2), `dashboard` (F3), `data_tools` (F4), `documents` and `retrieval` (F5), `assistant` (F6–F8), `report` and `report_pdf` (F9), `query_log` (F10), `storage`, `ui_account` and `log_analysis` (accounts, saved questions and their analysis), `config` (all settings), `gemini` (the API client), `palette` and `ui_style` (the look) |
| `data/` | the six datasets, unchanged, with `sources.csv` and the documents' checksums |
| `documents/` | the 8 official PDFs, unchanged, the text of the two scanned ones and the search index |
| `scripts/` | evaluation runs and results, accounts, document checks, index rebuild |
| `results/` | evaluation outputs |
| `tests/` | tests (no API key needed) |
| `docs/screenshots/` | the pictures in this README |

</details>
