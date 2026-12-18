"""The report as a PDF (app/report_pdf.py): it holds the same figures, charts, tables and passages as the
HTML file, and nothing is lost when the selection is empty."""
import io
from types import SimpleNamespace

import pytest
from pypdf import PdfReader

from app.config import get_settings
from app.data_prep import load_all
from app.filters import default_selection, filter_options
from app.report import build_report, report_content
from app.report_pdf import build_pdf


@pytest.fixture(scope="module")
def ds():
    return load_all()


def _text(pdf: bytes) -> tuple[str, PdfReader]:
    reader = PdfReader(io.BytesIO(pdf))
    return " ".join(" ".join(p.extract_text().split()) for p in reader.pages), reader


ANSWER = SimpleNamespace(question="Which licence & rules?", text="A licence is needed [P1].", cited=["P1"], error=None,
                         tool_results=[], passages=[{"id": "P1", "title": "D4 · guideline · p. 9", "score": 0.8,
                                                     "text": "PASSAGE <TEXT> HERE"}])


def test_pdf_has_the_same_content_as_the_html_report(ds):
    options = filter_options(ds)
    sel = default_selection(options)
    sel.governorates = ["Muharraq", "Southern"]
    settings = get_settings("v4")
    pdf = build_pdf(ds, sel, options, settings, answers=[ANSWER], chunks=None)
    assert pdf.startswith(b"%PDF")
    text, reader = _text(pdf)
    html = build_report(ds, sel, options, settings, answers=[ANSWER], chunks=None)
    content = report_content(ds, sel, options, settings, answers=[ANSWER], chunks=None)
    for label, value in content.figures.itertuples(index=False):      # every summary figure, in both files
        assert value in text and value in html, (label, value)
    for title, _ in content.charts + content.tables:
        assert " ".join(title.split()) in text, title
    assert sum(len(p.images) for p in reader.pages) == len(content.charts) >= 1    # the charts are images
    assert "Governorates: Muharraq, Southern" in text
    assert "PASSAGE <TEXT> HERE" in text and "Which licence & rules?" in text      # cited passage, escaped safely
    assert "Bahrain Open Government Data License" in text and f"Page 1 of {len(reader.pages)}" in text


def test_answers_show_bullets_bold_and_italics_not_markdown_signs(ds):
    """The model writes Markdown; both files show bullets, bold and italics instead of * and ** signs, and an
    answer whose Markdown cannot be read is printed as plain text instead of stopping the PDF."""
    md = SimpleNamespace(question="Staff health?", error=None, cited=[], tool_results=[], passages=[],
                         text="Rules:\n*   **Medical check:** before work [P1].\n*Note: listed only.*")
    odd = SimpleNamespace(question="Odd?", error=None, cited=[], tool_results=[], passages=[],
                          text="*a **b* c** and <tag> & more")
    options = filter_options(ds)
    sel = default_selection(options)
    settings = get_settings("v4")
    text, _ = _text(build_pdf(ds, sel, options, settings, answers=[md, odd]))
    answers = text.split("Q1. Staff health?")[1].split("6 Licensing passages")[0]
    assert "• Medical check: before work [P1]." in answers and "Note: listed only." in answers
    assert "**" not in answers.split("Q2. Odd?")[0] and "and <tag> & more" in answers
    html = build_report(ds, sel, options, settings, answers=[md, odd])
    assert "• <b>Medical check:</b> before work [P1]." in html and "<i>Note: listed only.</i>" in html
    assert "&lt;tag&gt; &amp; more" in html


def test_pdf_for_an_empty_selection(ds):
    options = filter_options(ds)
    sel = default_selection(options)
    sel.governorates = []
    text, reader = _text(build_pdf(ds, sel, options, get_settings("v1")))
    assert "No chart: nothing is selected." in text and "No table: nothing is selected." in text
    assert "Limits of use:" in text
