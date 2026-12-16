"""
Valid DOCX and A4 academic PDF document generators for PaperPilot exports.
Preserves all headings, comparison matrices, citations, hyperlinks, and reference lists,
and never includes application chrome or UI navigation.
"""
from __future__ import annotations

import html
import io
import re
from typing import Any, Dict, List

import pymupdf
from docx import Document
from docx.shared import Pt, RGBColor


def _style_doc(doc: Document) -> None:
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.font.color.rgb = RGBColor(0x29, 0x35, 0x2D)


def build_docx_bytes(payload: Dict[str, Any]) -> bytes:
    """
    Accepts a structured report payload:
      kind: 'summary' | 'general_review' | 'comparative_analysis'
      title: str
      subtitle: str (optional)
      sections: [{title, content}]
      table: {headers: [str], rows: [[str]]} (optional)
      references: [str | {text: str}] (optional)
    """
    doc = Document()
    _style_doc(doc)

    title = str(payload.get("title") or "PaperPilot Research Report").strip()
    doc.add_heading(title, level=0)

    subtitle = str(payload.get("subtitle") or "").strip()
    if subtitle:
        p = doc.add_paragraph(subtitle)
        p.runs[0].italic = True

    for sec in payload.get("sections") or []:
        heading = str(sec.get("title") or "").strip()
        content = str(sec.get("content") or "").strip()
        if heading:
            doc.add_heading(heading, level=1)
        if content:
            for para in content.split("\n\n"):
                if para.strip():
                    doc.add_paragraph(para.strip())

    table_data = payload.get("table")
    if isinstance(table_data, dict) and table_data.get("headers") and table_data.get("rows"):
        doc.add_heading("Comparison Matrix", level=1)
        headers: List[str] = [str(h) for h in table_data["headers"]]
        rows: List[List[str]] = table_data["rows"]
        table = doc.add_table(rows=1 + len(rows), cols=len(headers))
        table.style = "Table Grid"
        for col_idx, h in enumerate(headers):
            cell = table.rows[0].cells[col_idx]
            cell.text = h
            if cell.paragraphs[0].runs:
                cell.paragraphs[0].runs[0].bold = True
        for r_idx, row in enumerate(rows, start=1):
            for c_idx in range(len(headers)):
                table.rows[r_idx].cells[c_idx].text = str(row[c_idx]) if c_idx < len(row) else ""

    refs = payload.get("references") or []
    if refs:
        doc.add_heading("References", level=1)
        for ref in refs:
            text = ref.get("text") if isinstance(ref, dict) else str(ref)
            if text:
                doc.add_paragraph(str(text))

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


_URL_RE = re.compile(r"https?://[^\s<>()\"']+[A-Za-z0-9/]")
_CITE_BRACKET_RE = re.compile(r"(\[\d+(?:\s*,\s*\d+)*\])")

_PDF_USER_CSS = """
body {
  font-family: Georgia, "Times New Roman", serif;
  font-size: 10.2pt;
  line-height: 1.55;
  color: #202735;
}
.doc-kicker {
  font-family: Helvetica, Arial, sans-serif;
  font-size: 8pt;
  font-weight: bold;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #35415A;
  margin-bottom: 4pt;
}
h1.doc-title {
  font-family: Georgia, "Times New Roman", serif;
  font-size: 17pt;
  line-height: 1.25;
  color: #202735;
  margin: 0 0 6pt 0;
  padding-bottom: 6pt;
  border-bottom: 1.5pt solid #202735;
}
.doc-subtitle {
  font-family: Helvetica, Arial, sans-serif;
  font-size: 9pt;
  color: #737D8C;
  margin: 0 0 10pt 0;
}
.meta-box {
  font-family: Helvetica, Arial, sans-serif;
  font-size: 8.8pt;
  line-height: 1.45;
  background-color: #F5F6F8;
  border: 0.75pt solid #E3E7ED;
  padding: 8pt 10pt;
  margin: 0 0 14pt 0;
}
.meta-row {
  margin: 2pt 0;
}
.meta-label {
  font-weight: bold;
  color: #35415A;
}
h2.sec-heading {
  font-family: Georgia, "Times New Roman", serif;
  font-size: 12pt;
  color: #202735;
  margin: 14pt 0 5pt 0;
  padding-bottom: 2.5pt;
  border-bottom: 0.75pt solid #E3E7ED;
  page-break-after: avoid;
}
p.sec-para {
  margin: 0 0 7pt 0;
  text-align: left;
}
.cite {
  font-family: Helvetica, Arial, sans-serif;
  font-size: 8.8pt;
  font-weight: bold;
  color: #35415A;
}
table.cmp-table {
  width: 100%;
  border-collapse: collapse;
  table-layout: fixed;
  margin: 8pt 0 14pt 0;
  font-family: Helvetica, Arial, sans-serif;
  font-size: 7.7pt;
  line-height: 1.38;
}
table.cmp-table th {
  background-color: #202735;
  color: #FFFFFF;
  font-weight: bold;
  text-align: left;
  padding: 5.5pt 6pt;
  border: 0.5pt solid #35415A;
  overflow-wrap: break-word;
  word-wrap: break-word;
}
table.cmp-table td {
  padding: 5pt 6pt;
  border: 0.5pt solid #E3E7ED;
  vertical-align: top;
  overflow-wrap: break-word;
  word-wrap: break-word;
}
table.cmp-table tr:nth-child(even) td {
  background-color: #F5F6F8;
}
p.ref-item {
  font-family: Helvetica, Arial, sans-serif;
  font-size: 8.6pt;
  line-height: 1.45;
  margin: 0 0 5pt 0;
  padding-left: 10pt;
}
a {
  color: #35415A;
  text-decoration: underline;
}
"""


def _format_rich_text_html(text: str) -> str:
    escaped = html.escape(text)
    escaped = _URL_RE.sub(lambda m: f'<a href="{m.group(0)}">{m.group(0)}</a>', escaped)
    escaped = _CITE_BRACKET_RE.sub(r'<span class="cite">\1</span>', escaped)
    return escaped


def build_pdf_bytes(payload: Dict[str, Any]) -> bytes:
    """
    Renders a clean, searchable A4 academic PDF containing ONLY the research report content:
    title, research topic, selected sources, full multi-page sections, tables, citations,
    clickable URLs, and running A4 page headers/footers.
    """
    title = str(payload.get("title") or "PaperPilot Literature Review").strip()
    subtitle = str(payload.get("subtitle") or "").strip()
    topic = str(payload.get("topic") or "").strip()
    selected_papers = [str(p).strip() for p in (payload.get("selectedPapers") or []) if str(p).strip()]
    generated_at = str(payload.get("generatedAt") or "").strip()
    kind = str(payload.get("kind") or "general_review").replace("_", " ").title()

    parts: List[str] = [
        f'<div class="doc-kicker">PaperPilot · {html.escape(kind)}</div>',
        f'<h1 class="doc-title">{html.escape(title)}</h1>',
    ]
    if subtitle:
        parts.append(f'<p class="doc-subtitle">{html.escape(subtitle)}</p>')

    meta_rows: List[str] = []
    if topic:
        meta_rows.append(f'<div class="meta-row"><span class="meta-label">Research Topic:</span> {html.escape(topic)}</div>')
    if selected_papers:
        papers_str = "; ".join(html.escape(p) for p in selected_papers)
        meta_rows.append(f'<div class="meta-row"><span class="meta-label">Source Papers ({len(selected_papers)}):</span> {papers_str}</div>')
    if generated_at:
        meta_rows.append(f'<div class="meta-row"><span class="meta-label">Generated:</span> {html.escape(generated_at)}</div>')
    if meta_rows:
        parts.append('<div class="meta-box">' + "".join(meta_rows) + "</div>")

    for sec in payload.get("sections") or []:
        heading = str(sec.get("title") or "").strip()
        content = str(sec.get("content") or "").strip()
        if heading:
            parts.append(f'<h2 class="sec-heading">{html.escape(heading)}</h2>')
        if content:
            for para in re.split(r"\n{2,}", content):
                clean_p = para.strip()
                if not clean_p:
                    continue
                inner = "<br/>".join(_format_rich_text_html(line) for line in clean_p.splitlines() if line.strip())
                parts.append(f'<p class="sec-para">{inner}</p>')

    table_data = payload.get("table")
    use_landscape = payload.get("kind") == "comparative_analysis" or (
        isinstance(table_data, dict) and len(table_data.get("headers") or []) >= 5
    )

    if isinstance(table_data, dict) and table_data.get("headers") and table_data.get("rows"):
        headers = [str(h) for h in table_data["headers"]]
        rows = table_data["rows"]
        num_cols = max(1, len(headers))
        dim_w = 14 if num_cols >= 4 else 22
        paper_w = round((100.0 - dim_w) / max(1, num_cols - 1), 2)
        parts.append('<h2 class="sec-heading">Comparison Matrix</h2>')
        parts.append('<table class="cmp-table"><colgroup>')
        parts.append(f'<col style="width: {dim_w}%;"/>')
        for _ in range(1, num_cols):
            parts.append(f'<col style="width: {paper_w}%;"/>')
        parts.append('</colgroup><thead><tr>')
        for h in headers:
            parts.append(f"<th>{html.escape(h)}</th>")
        parts.append("</tr></thead><tbody>")
        for row in rows:
            parts.append("<tr>")
            for c_idx in range(len(headers)):
                val = str(row[c_idx]) if c_idx < len(row) else ""
                if c_idx > 0 and len(val) > 520:
                    val = val[:517].rsplit(" ", 1)[0].rstrip(".,;:") + "..."
                parts.append(f"<td>{_format_rich_text_html(val)}</td>")
            parts.append("</tr>")
        parts.append("</tbody></table>")

    refs = payload.get("references") or []
    if refs:
        parts.append('<h2 class="sec-heading">References &amp; Bibliography</h2>')
        for ref in refs:
            text = ref.get("text") if isinstance(ref, dict) else str(ref)
            if text and str(text).strip():
                parts.append(f'<p class="ref-item">{_format_rich_text_html(str(text).strip())}</p>')

    body_html = "<!DOCTYPE html><html><body>" + "\n".join(parts) + "</body></html>"
    story = pymupdf.Story(html=body_html, user_css=_PDF_USER_CSS)
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    page_rect = pymupdf.Rect(0, 0, 842, 595) if use_landscape else pymupdf.paper_rect("a4")
    content_rect = page_rect + (44, 58, -44, -56)

    more = True
    page_guard = 0
    while more and page_guard < 120:
        page_guard += 1
        dev = writer.begin_page(page_rect)
        more, _ = story.place(content_rect)
        story.draw(dev, None)
        writer.end_page()
    writer.close()

    # Post-process A4 pages to add crisp running headers, page numbers (Page X of Y), and clickable URI links.
    raw_pdf = buf.getvalue()
    doc = pymupdf.open(stream=raw_pdf, filetype="pdf")
    total_pages = len(doc)
    short_title = title if len(title) <= 68 else title[:65] + "..."
    urls_seen_on_doc = set(_URL_RE.findall(body_html))

    for idx in range(total_pages):
        page = doc[idx]
        w, h = page.rect.width, page.rect.height
        # Running header on pages 2+
        if idx > 0:
            page.draw_line(pymupdf.Point(52, 42), pymupdf.Point(w - 52, 42), color=(0.89, 0.91, 0.93), width=0.6)
            page.insert_text(pymupdf.Point(52, 36), short_title, fontsize=8, fontname="helv", color=(0.45, 0.49, 0.55))
        # Footer rule + Page X of Y
        page.draw_line(pymupdf.Point(52, h - 42), pymupdf.Point(w - 52, h - 42), color=(0.89, 0.91, 0.93), width=0.6)
        page.insert_text(
            pymupdf.Point(52, h - 28),
            "PaperPilot · Academic Research Export",
            fontsize=8,
            fontname="helv",
            color=(0.45, 0.49, 0.55),
        )
        page_label = f"Page {idx + 1} of {total_pages}"
        page.insert_text(
            pymupdf.Point(w - 52 - len(page_label) * 4.3, h - 28),
            page_label,
            fontsize=8,
            fontname="helv",
            color=(0.21, 0.25, 0.35),
        )
        # Attach clickable URI link rects for any HTTP/HTTPS URLs on the page
        page_text = page.get_text("text")
        for url in urls_seen_on_doc:
            if url in page_text:
                for rect in page.search_for(url):
                    page.insert_link({"kind": pymupdf.LINK_URI, "from": rect, "uri": url})

    doc.set_metadata(
        {
            "title": title,
            "subject": topic or kind,
            "creator": "PaperPilot Export Service",
        }
    )
    out_bytes = doc.tobytes(deflate=True)
    doc.close()
    return out_bytes
