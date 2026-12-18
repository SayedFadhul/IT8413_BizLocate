"""F9 on screen: the 'Report' tab (lead: Ali Haji).

The report downloads as a PDF (app/report_pdf.py, built only when the button is clicked) or as an HTML file;
both hold the same content. The figures behind the comparison also download as CSV.
"""
from __future__ import annotations

from datetime import datetime

import streamlit as st

from app.config import Settings
from app.data_prep import Datasets
from app.filters import FilterOptions, Selection
from app.report import build_report, figures_csv
from app.report_pdf import build_pdf
from app.ui_style import card, card_title, selection_pills


@st.cache_resource(show_spinner="Reading the documents...")
def get_chunks(chunk_words: int):
    try:
        from app.documents import build_chunks
        return build_chunks(chunk_words)
    except Exception:
        return None


def render_report(ds: Datasets, sel: Selection, options: FilterOptions, settings: Settings) -> None:
    answers = [a for a in st.session_state.get("answers", []) if not a.error]
    chunks = get_chunks(settings.chunk_words)
    html_report = build_report(ds, sel, options, settings, answers=answers, chunks=chunks)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")

    def pdf_report() -> bytes:          # runs only when 'Download report (PDF)' is clicked
        return build_pdf(ds, sel, options, settings, answers=answers, chunks=chunks)

    with card("report"):
        card_title("summarize", "Summary report for the current filters",
                   sub="The selection, summary figures, three charts, tables, the questions asked in this session "
                       "with their cited passages, and the licensing passages for the selected business groups.")
        selection_pills(sel.describe(options))
        st.caption(f":material/forum: Questions from this session included: {len(answers)}")
        c = st.columns(3)
        c[0].download_button("Download report (PDF)", pdf_report, file_name=f"BizLocate_report_{stamp}.pdf",
                             mime="application/pdf", type="primary", icon=":material/picture_as_pdf:",
                             width="stretch", on_click="ignore")
        c[1].download_button("Download report (HTML)", html_report, file_name=f"BizLocate_report_{stamp}.html",
                             mime="text/html", icon=":material/download:", width="stretch")
        c[2].download_button("Download the figures (CSV)", figures_csv(ds, sel),
                             file_name=f"BizLocate_figures_{stamp}.csv", mime="text/csv",
                             icon=":material/table_view:", width="stretch")
        st.caption(":material/print: The PDF is laid out for A4 paper, ready to print or send. The HTML file opens "
                   "in any browser. Both hold the same content.")
    with st.expander("Preview", icon=":material/visibility:"):
        st.html(html_report)
