"""F9 as a PDF: the same report as the HTML file (app/report.py), laid out for A4 paper.

Enhancement (report export in another format). Before, a PDF copy took five steps (download the HTML file, open
it, Print, choose 'Save as PDF', save) and the browser could cut a chart or a table across two pages. The PDF is
built from the same content as the HTML file (report_content), so both always hold the same figures, charts,
tables and passages. Each chart stays whole on one page, and a table that runs onto the next page repeats its
header row. Drawn with ReportLab; the font (DejaVu Sans) comes with matplotlib, so no font file is added.
Every heading has keepWithNext, so it always starts on the same page as what follows it.
"""
from __future__ import annotations

import base64
import html
import io
from pathlib import Path

import matplotlib
import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import (BaseDocTemplate, Frame, Image, PageTemplate, Paragraph, Spacer, Table,
                                TableStyle)

from app.config import DATA_EXTRACTED, LISTINGS_UPDATED, Settings
from app.data_prep import Datasets
from app.filters import FilterOptions, Selection
from app.palette import CORAL, CREAM, INK_MUTED, NAVY
from app.report import ATTRIBUTION, FIGURES_NOTE, LICENCE, LIMITS, ReportContent, answer_markup, number, report_content

FONT, BOLD, MONO = "DejaVuSans", "DejaVuSans-Bold", "DejaVuSansMono"
CHART_DPI = 200                     # sharper charts for print (the HTML file uses 130)
MARGIN = 16 * mm
LINE, STRIPE, SOFT_CORAL = "#E3D6C0", "#F7F1E6", "#FFE9E6"


def _fonts() -> None:
    if FONT in pdfmetrics.getRegisteredFontNames():
        return
    folder = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
    for name, file in [(FONT, "DejaVuSans.ttf"), (BOLD, "DejaVuSans-Bold.ttf"),
                       (FONT + "-Oblique", "DejaVuSans-Oblique.ttf"),
                       (FONT + "-BoldOblique", "DejaVuSans-BoldOblique.ttf"), (MONO, "DejaVuSansMono.ttf")]:
        pdfmetrics.registerFont(TTFont(name, str(folder / file)))
    pdfmetrics.registerFontFamily(FONT, normal=FONT, bold=BOLD, italic=FONT + "-Oblique",
                                  boldItalic=FONT + "-BoldOblique")


def _style(name: str, size: float = 9.5, **kw) -> ParagraphStyle:
    kw.setdefault("fontName", FONT)
    kw.setdefault("textColor", colors.HexColor(NAVY))
    return ParagraphStyle(name, fontSize=size, leading=kw.pop("leading", size * 1.4), **kw)


def _styles() -> dict[str, ParagraphStyle]:
    box = dict(backColor=colors.white, borderColor=colors.HexColor(LINE), borderWidth=0.6, borderPadding=7,
               leftIndent=7, rightIndent=7, spaceBefore=8, spaceAfter=12)
    return {
        "title": _style("title", 18, fontName=BOLD, textColor=colors.HexColor(CREAM), leading=23),
        "meta": _style("meta", 8, textColor=colors.HexColor("#D9D2C5")),
        "tags": _style("tags", 8, textColor=colors.HexColor(CREAM)),
        "h2": _style("h2", 13, fontName=BOLD, spaceBefore=16, spaceAfter=7, keepWithNext=1),
        "h3": _style("h3", 10, fontName=BOLD, spaceBefore=8, spaceAfter=5, keepWithNext=1),
        "body": _style("body", spaceAfter=5),
        "muted": _style("muted", 8.5, textColor=colors.HexColor(INK_MUTED), spaceAfter=5),
        "bullet": _style("bullet", leftIndent=12, bulletIndent=2, bulletFontName=FONT, spaceAfter=2),
        "kpi_label": _style("kpi_label", 7.5, textColor=colors.HexColor("#DCD5C8"), leading=9.5),
        "kpi_value": _style("kpi_value", 14, fontName=BOLD, textColor=colors.HexColor(CREAM), leading=17),
        "head": _style("head", 7.5, fontName=BOLD, textColor=colors.HexColor(CREAM), leading=9.5),
        "cell": _style("cell", 8, leading=10.5),
        "cell_right": _style("cell_right", 8, leading=10.5, alignment=TA_RIGHT),
        "answer": _style("answer", **box),
        "ptitle": _style("ptitle", 8.5, fontName=BOLD, spaceBefore=4, spaceAfter=2, keepWithNext=1),
        "passage": _style("passage", 8.5, **box),
        "limits": _style("limits", **dict(box, backColor=colors.HexColor(SOFT_CORAL),
                                          borderColor=colors.HexColor("#FFB3AA"))),
    }


def _plain(value) -> str:
    """The text with control characters dropped and private-use symbols from the documents' fonts as a bullet."""
    out = []
    for ch in str(value):
        code = ord(ch)
        if 0xE000 <= code <= 0xF8FF:
            out.append("•")
        elif ch == "\t":
            out.append(" ")
        elif code >= 32 or ch == "\n":
            out.append(ch)
    return "".join(out)


def _text(value) -> str:
    """Plain text for a paragraph: markup characters escaped and line breaks kept."""
    return html.escape(_plain(value), quote=False).replace("\n", "<br/>")


def _answer(text: str, style: ParagraphStyle) -> Paragraph:
    """An answer with its bullets, bold and italics (report.answer_markup); as plain text if the model's Markdown
    cannot be read (for example overlapping ** and *)."""
    try:
        return Paragraph(answer_markup(_plain(text)).replace("\n", "<br/>"), style)
    except ValueError:
        return Paragraph(_text(text), style)


def _cell(value) -> str:
    """The same number format as the HTML tables."""
    if pd.isna(value):
        return "–"
    return number(value) if isinstance(value, float) else str(value)


def _table(df: pd.DataFrame, width: float, s: dict) -> Table:
    df = df.rename_axis(columns=None)
    numeric = [pd.api.types.is_numeric_dtype(df[c]) for c in df.columns]
    heads = [str(c).replace("_", " ") for c in df.columns]
    body = [[_cell(v) for v in row] for row in df.itertuples(index=False)]
    weights = [max(max((len(r[i]) for r in body), default=0), max(len(w) for w in h.split()), 5)
               for i, h in enumerate(heads)]
    weights = [min(w, 34) for w in weights]
    widths = [width * w / sum(weights) for w in weights]
    data = [[Paragraph(_text(h), s["head"]) for h in heads]]
    data += [[Paragraph(_text(v), s["cell_right"] if numeric[i] else s["cell"]) for i, v in enumerate(r)] for r in body]
    t = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(NAVY)),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor(STRIPE)]),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, colors.HexColor("#EDE3D2")),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor(LINE)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    return t


def _kpis(figures: pd.DataFrame, width: float, s: dict, columns: int = 3) -> Table:
    """The summary figures as navy cards, three to a row (the last card ends at the right margin)."""
    gap = 6
    inner = (width - gap * (columns - 1)) / columns

    def kpi(label: str, value: str) -> Table:
        t = Table([[Paragraph(_text(label), s["kpi_label"])], [Paragraph(_text(value), s["kpi_value"])]],
                  colWidths=[inner], rowHeights=[33, 24])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(NAVY)),
            ("LINEABOVE", (0, 0), (-1, 0), 3, colors.HexColor(CORAL)),
            ("VALIGN", (0, 0), (-1, 0), "TOP"), ("VALIGN", (0, 1), (-1, 1), "BOTTOM"),
            ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
            ("TOPPADDING", (0, 0), (-1, 0), 7), ("BOTTOMPADDING", (0, 1), (-1, 1), 8),
        ]))
        return t

    cards = [kpi(label, value) for label, value in figures.itertuples(index=False)]
    rows = [cards[i:i + columns] + [""] * (columns - len(cards[i:i + columns])) for i in range(0, len(cards), columns)]
    grid = Table(rows, colWidths=[inner + gap] * (columns - 1) + [inner], hAlign="LEFT")
    grid.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), gap),
                              ("RIGHTPADDING", (-1, 0), (-1, -1), 0),
                              ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), gap)]))
    return grid


def _chart(title: str, png_b64: str, s: dict) -> list:
    """The chart's title and image (an image is never split, and the title keeps with it)."""
    data = base64.b64decode(png_b64)
    px_w, px_h = ImageReader(io.BytesIO(data)).getSize()
    w = 140 * mm                    # three charts fit on one page
    return [Paragraph(_text(title), s["h3"]), Image(io.BytesIO(data), width=w, height=w * px_h / px_w, hAlign="LEFT"),
            Spacer(1, 6)]


def _canvas_with_footer(footer: str):
    """A canvas that writes the footer and 'Page x of y' on every page (the page count is known at the end)."""
    class FooterCanvas(canvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._pages = []

        def showPage(self):
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            for state in self._pages:
                self.__dict__.update(state)
                self._footer(len(self._pages))
                super().showPage()
            super().save()

        def _footer(self, total: int) -> None:
            w, _ = A4
            self.setStrokeColor(colors.HexColor("#DCCDB4"))
            self.setLineWidth(0.5)
            self.line(MARGIN, 12 * mm, w - MARGIN, 12 * mm)
            self.setFont(FONT, 7.5)
            self.setFillColor(colors.HexColor(INK_MUTED))
            self.drawString(MARGIN, 8 * mm, footer)
            self.drawRightString(w - MARGIN, 8 * mm, f"Page {self._pageNumber} of {total}")

    return FooterCanvas


def report_pdf(c: ReportContent) -> bytes:
    """The report as a PDF file (bytes)."""
    _fonts()
    s = _styles()
    buf = io.BytesIO()
    doc = BaseDocTemplate(buf, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN,
                          bottomMargin=18 * mm, title="BizLocate BH – area summary report",
                          author="IT8413 Group G3", subject="Area summary report for the selected filters",
                          creator="BizLocate BH")
    doc.addPageTemplates([PageTemplate("page", [Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height,
                                                      leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)])])
    width = doc.width

    def h2(n: int, title: str) -> Paragraph:
        return Paragraph(f'<font color="{CORAL}">{n}</font>&nbsp;&nbsp;{_text(title)}', s["h2"])

    hero = Table([[[
        Paragraph("BizLocate BH – area summary report", s["title"]), Spacer(1, 5),
        Paragraph(_text(f"Generated {c.generated} · model {c.model} · version {c.version} · data extracted from "
                        f"data.gov.bh on {DATA_EXTRACTED} · business listings as at {LISTINGS_UPDATED}"), s["meta"]),
        Spacer(1, 7),
        Paragraph(f'IT8413 · Group G3 · Brief D &nbsp;·&nbsp; <font color="{CORAL}"><b>Version {_text(c.version)}</b>'
                  "</font> &nbsp;·&nbsp; Business Location and Licensing Assistant", s["tags"]),
    ]]], colWidths=[width])
    hero.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(NAVY)),
        ("LINEBEFORE", (0, 0), (0, -1), 5, colors.HexColor(CORAL)),
        ("LEFTPADDING", (0, 0), (-1, -1), 16), ("RIGHTPADDING", (0, 0), (-1, -1), 14),
        ("TOPPADDING", (0, 0), (-1, -1), 14), ("BOTTOMPADDING", (0, 0), (-1, -1), 14),
    ]))
    story = [hero, h2(1, "Selection")]
    story += [Paragraph(_text(line), s["bullet"], bulletText="•") for line in c.selection]

    story += [h2(2, "Summary figures"), _kpis(c.figures, width, s), Paragraph(_text(FIGURES_NOTE), s["muted"])]

    story.append(h2(3, "Charts"))
    for title, png in c.charts:
        story += _chart(title, png, s)
    if not c.charts:
        story.append(Paragraph("No chart: nothing is selected.", s["muted"]))

    story.append(h2(4, "Tables"))
    for title, table in c.tables:       # a table moves to the next page whole when it fits there
        story += [Paragraph(_text(title), s["h3"]), _table(table, width, s), Spacer(1, 8)]
    if not c.tables:
        story.append(Paragraph("No table: nothing is selected.", s["muted"]))

    story.append(h2(5, "Questions asked in this session, with cited passages"))
    if not c.answers:
        story.append(Paragraph("No questions were asked in this session.", s["muted"]))
    for i, a in enumerate(c.answers, start=1):
        story += [Paragraph(f"Q{i}. {_text(a.question)}", s["h3"]), _answer(a.text, s["answer"])]
        for res in a.tool_results:
            if res.get("id") in a.cited:
                story.append(Paragraph(f"[{_text(res['id'])}] computed by <font name=\"{MONO}\">"
                                       f"{_text(res.get('function'))}</font>: {_text(res.get('source', ''))}",
                                       s["muted"]))
        for p in a.passages:
            if p["id"] in a.cited:
                story += [Paragraph(f"[{_text(p['id'])}] {_text(p['title'])}", s["ptitle"]),
                          Paragraph(_text(p["text"]), s["passage"])]

    story.append(h2(6, "Licensing passages for the selected business groups"))
    if c.passages is not None:
        story.append(Paragraph("Found by keyword search in the official documents (no model involved). "
                               "Check the full document before relying on a requirement.", s["muted"]))
        for _, chunk in c.passages:
            story += [Paragraph(f"[{_text(chunk.id)}] {_text(chunk.title())}", s["ptitle"]),
                      Paragraph(_text(chunk.text), s["passage"])]
    else:
        story.append(Paragraph("The documents are not available on this computer (run scripts/setup_sources.py).",
                               s["muted"]))

    story += [h2(7, "Sources, licence and limits of use"), Paragraph(_text(LICENCE), s["body"]),
              Paragraph(_text(ATTRIBUTION), s["body"]),
              Paragraph(f"<b>Limits of use:</b> {_text(LIMITS)}", s["limits"])]

    doc.build(story, canvasmaker=_canvas_with_footer(f"BizLocate BH · IT8413 · Group G3 · generated {c.generated}"))
    return buf.getvalue()


def build_pdf(ds: Datasets, sel: Selection, options: FilterOptions, settings: Settings,
              answers: list | None = None, chunks: list | None = None) -> bytes:
    """The report for the current selection as a PDF (the same content as build_report's HTML file)."""
    return report_pdf(report_content(ds, sel, options, settings, answers=answers, chunks=chunks,
                                     chart_dpi=CHART_DPI))
