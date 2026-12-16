"""
Unified Multi-Format Document Validation & Extraction Pipeline for PaperPilot.

Supports:
  - PDF  (.pdf)  via PyMuPDF (preserving page-wise text, tables, blocks, metadata)
  - DOCX (.docx) via python-docx (preserving heading hierarchy, paragraphs, tables, captions, metadata)
  - DOC  (.doc)  via LibreOffice headless (`soffice --headless --convert-to docx`) when available
  - TXT  (.txt)  via encoding-safe plain text parser (preserving paragraph boundaries & line ranges)
  - MD   (.md)   via markdown-it-py + block parser (preserving headings, lists, tables, fenced code blocks)
  - PPTX (.pptx) via python-pptx (preserving slide titles, body/bullets, tables, speaker notes)
  - XLSX (.xlsx) via openpyxl read-only mode (preserving sheets, headers, formulas, values, cell coordinates)
  - CSV  (.csv)  via dialect-aware csv reader (encoding/delimiter detection, types, dimensions, controlled sampling)

Security safeguards:
  - Strict extension + MIME + magic-byte / ZIP-OOXML / OLE2 validation (never trusts extensions alone).
  - Zip-bomb protection on OOXML packages (member path traversal + uncompressed size caps).
  - Zero macro, script, or spreadsheet formula execution.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import docx
import openpyxl
from markdown_it import MarkdownIt
from pptx import Presentation

from backend.services.pdf_extractor import ExtractedBlock, extract_pdf_content

SUPPORTED_EXTENSIONS = (".pdf", ".docx", ".doc", ".txt", ".md", ".pptx", ".xlsx", ".csv")
SUPPORTED_FILE_TYPES = ("pdf", "docx", "doc", "txt", "md", "pptx", "xlsx", "csv")

MIME_BY_TYPE: Dict[str, str] = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "doc": "application/msword",
    "txt": "text/plain; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv; charset=utf-8",
}

ALLOWED_MIMES_BY_EXT: Dict[str, Tuple[str, ...]] = {
    ".pdf": ("application/pdf", "application/x-pdf", "application/acrobat"),
    ".docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/zip",
        "application/x-zip-compressed",
    ),
    ".doc": ("application/msword", "application/x-msword", "application/vnd.ms-word"),
    ".txt": ("text/plain",),
    ".md": ("text/markdown", "text/x-markdown", "text/plain"),
    ".pptx": (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "application/zip",
        "application/x-zip-compressed",
    ),
    ".xlsx": (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/zip",
        "application/x-zip-compressed",
    ),
    ".csv": (
        "text/csv",
        "application/csv",
        "application/x-csv",
        "text/x-csv",
        "text/comma-separated-values",
        "text/plain",
        "application/vnd.ms-excel",
    ),
}

UNIT_LABELS: Dict[str, str] = {
    "pdf": "pages",
    "docx": "sections",
    "doc": "sections",
    "txt": "sections",
    "md": "sections",
    "pptx": "slides",
    "xlsx": "sheets",
    "csv": "row blocks",
}

MAX_ZIP_UNCOMPRESSED_BYTES = 160 * 1024 * 1024
MAX_ZIP_MEMBERS = 4000
MAX_XLSX_SHEETS = 20
MAX_XLSX_SAMPLE_ROWS = 40
MAX_XLSX_COLS = 40
MAX_CSV_ANALYZE_ROWS = 2000
MAX_CSV_SAMPLE_ROWS = 30
MAX_CSV_BLOCK_ROWS = 25
MAX_TEXT_BYTES = 25 * 1024 * 1024

_OLE2_MAGIC = b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1"
_ZIP_MAGIC = b"PK\x03\x04"
_BINARY_MAGICS: Tuple[Tuple[bytes, str], ...] = (
    (b"MZ", "Windows executable"),
    (b"\x7fELF", "ELF executable"),
    (b"\xfe\xed\xfa\xce", "Mach-O binary"),
    (b"\xfe\xed\xfa\xcf", "Mach-O binary"),
    (b"\xca\xfe\xba\xbe", "Mach-O binary"),
    (b"%PDF-", "PDF document"),
    (_ZIP_MAGIC, "ZIP/OOXML archive"),
    (_OLE2_MAGIC, "OLE2 binary document"),
    (b"\x89PNG\r\n\x1a\n", "PNG image"),
    (b"\xff\xd8\xff", "JPEG image"),
    (b"GIF8", "GIF image"),
)


class DocumentValidationError(ValueError):
    """Raised when uploaded file extension, MIME type, or file signature fails security checks."""


class DocumentExtractionError(ValueError):
    """Raised when a supported file cannot be parsed or safely converted."""


def normalize_extension(filename: str) -> str:
    return Path(filename or "").suffix.lower()


def is_supported_filename(filename: str) -> bool:
    return normalize_extension(filename) in SUPPORTED_EXTENSIONS


def format_accept_attribute() -> str:
    return ",".join(SUPPORTED_EXTENSIONS)


def sanitize_filename_stem(filename: str) -> str:
    stem = Path(filename or "document").stem
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")
    return (cleaned or "document")[:80]


def _check_zip_ooxml_package(path: Path, required_member: str, expected_ext: str) -> None:
    if not zipfile.is_zipfile(path):
        raise DocumentValidationError(
            f"The uploaded {expected_ext.upper()} file is corrupted or does not match a valid Office Open XML signature."
        )
    try:
        with zipfile.ZipFile(path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ZIP_MEMBERS:
                raise DocumentValidationError("The Office package contains too many archive entries.")
            total_uncompressed = 0
            names = set()
            for info in infos:
                if ".." in Path(info.filename).parts or info.filename.startswith(("/", "\\")):
                    raise DocumentValidationError("Unsafe path entry detected inside archive.")
                if info.file_size > MAX_ZIP_UNCOMPRESSED_BYTES:
                    raise DocumentValidationError("Archive entry exceeds safe decompression limit.")
                total_uncompressed += max(0, info.file_size)
                if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
                    raise DocumentValidationError("Archive uncompressed payload exceeds safe size limit.")
                names.add(info.filename.replace("\\", "/"))
            if required_member not in names:
                raise DocumentValidationError(
                    f"File signature does not match {expected_ext.upper()} structure (missing {required_member})."
                )
    except DocumentValidationError:
        raise
    except zipfile.BadZipFile as exc:
        raise DocumentValidationError(f"Corrupted {expected_ext.upper()} archive: {exc}") from exc


def validate_file_format(
    file_path: str | Path,
    original_filename: str,
    declared_mime: Optional[str] = None,
) -> str:
    """
    Validates extension, declared MIME type (if non-generic), and true file signature/bytes.
    Returns canonical normalized file_type (pdf, docx, doc, txt, md, pptx, xlsx, csv).
    Raises DocumentValidationError on mismatch, executable disguise, or corruption.
    """
    path = Path(file_path)
    ext = normalize_extension(original_filename or path.name)
    if ext not in SUPPORTED_EXTENSIONS:
        allowed = ", ".join(e.upper().lstrip(".") for e in SUPPORTED_EXTENSIONS)
        raise DocumentValidationError(f"Unsupported file format '{ext or 'unknown'}'. Supported formats: {allowed}.")

    if not path.is_file() or path.stat().st_size == 0:
        raise DocumentValidationError("The uploaded file is empty.")

    mime_clean = (declared_mime or "").split(";")[0].strip().lower()
    if mime_clean and mime_clean not in ("application/octet-stream", "binary/octet-stream"):
        allowed_mimes = ALLOWED_MIMES_BY_EXT.get(ext, ())
        if mime_clean not in allowed_mimes:
            raise DocumentValidationError(
                f"MIME type '{mime_clean}' does not match expected format for '{ext}' files."
            )

    with path.open("rb") as fh:
        head = fh.read(4096)

    if ext == ".pdf":
        if not head.lstrip().startswith(b"%PDF-"):
            raise DocumentValidationError("Invalid PDF signature. File header does not start with %PDF-.")
        return "pdf"

    if ext in (".docx", ".pptx", ".xlsx"):
        if not head.startswith(_ZIP_MAGIC):
            raise DocumentValidationError(f"Invalid {ext.upper()} signature. Expected Office Open XML container.")
        marker = {
            ".docx": "word/document.xml",
            ".pptx": "ppt/presentation.xml",
            ".xlsx": "xl/workbook.xml",
        }[ext]
        _check_zip_ooxml_package(path, marker, ext)
        return ext.lstrip(".")

    if ext == ".doc":
        if not head.startswith(_OLE2_MAGIC):
            raise DocumentValidationError(
                "Invalid .doc file signature. Expected legacy Microsoft Word binary (OLE2) format."
            )
        return "doc"

    # Text-based formats (.txt, .md, .csv)
    for magic, desc in _BINARY_MAGICS:
        if head.startswith(magic):
            raise DocumentValidationError(
                f"File contents appear to be a {desc}, which does not match '{ext}'."
            )
    if not (head.startswith(b"\xff\xfe") or head.startswith(b"\xfe\xff")) and b"\x00" in head:
        raise DocumentValidationError(f"Binary NUL bytes detected inside '{ext}' text document.")

    return ext.lstrip(".")


def _decode_text_bytes(raw: bytes, label: str = "document") -> Tuple[str, str]:
    if not raw:
        return "", "utf-8"
    if len(raw) > MAX_TEXT_BYTES:
        raise DocumentExtractionError(f"Text file exceeds {MAX_TEXT_BYTES // (1024 * 1024)} MB extraction limit.")
    for enc in ("utf-8-sig", "utf-8", "utf-16", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            if "\x00" in text:
                continue
            return text, enc
        except UnicodeDecodeError:
            continue
    raise DocumentExtractionError(f"Could not decode {label} using UTF-8, UTF-16, or standard Western encodings.")


def _canonical_section_type(heading: str) -> str:
    low = (heading or "").lower()
    if any(k in low for k in ("abstract", "summary", "executive", "overview")):
        return "abstract"
    if any(k in low for k in ("introduction", "background", "motivation", "problem")):
        return "introduction"
    if any(k in low for k in ("related", "literature", "prior work")):
        return "related_work"
    if any(k in low for k in ("method", "approach", "architecture", "design", "algorithm", "dataset", "implementation", "setup")):
        return "methodology"
    if any(k in low for k in ("result", "experiment", "evaluation", "finding", "performance", "analysis", "metric")):
        return "results"
    if any(k in low for k in ("limitation", "threat", "challenge", "weakness")):
        return "limitations"
    if any(k in low for k in ("discussion",)):
        return "discussion"
    if any(k in low for k in ("conclusion", "future", "takeaway")):
        return "conclusion"
    if any(k in low for k in ("reference", "bibliography", "appendix")):
        return "references"
    return "body"


def _make_pdf_compatible_bundle(
    file_type: str,
    original_filename: str,
    title: str,
    authors: List[str],
    units: List[Dict[str, Any]],
    tables: Optional[List[Dict[str, Any]]] = None,
    structured_stats: Optional[Dict[str, Any]] = None,
    metadata: Optional[Dict[str, Any]] = None,
    raw_full_text: Optional[str] = None,
) -> Dict[str, Any]:
    pages: List[Dict[str, Any]] = []
    blocks: List[ExtractedBlock] = []
    text_parts: List[str] = []

    for idx, unit in enumerate(units, start=1):
        u_text = (unit.get("text") or "").strip()
        heading = (unit.get("heading") or f"Section {idx}").strip()
        loc_label = (unit.get("locationLabel") or f"Section {idx}").strip()
        text_parts.append(f"[{loc_label}] {heading}\n{u_text}".strip() if u_text else heading)
        pages.append(
            {
                "page_num": idx,
                "raw_text": u_text or heading,
                "location_label": loc_label,
                "location_type": unit.get("locationType", f"{file_type}_unit"),
                "section": unit.get("section", "body"),
                "heading": heading,
            }
        )
        blocks.append(
            ExtractedBlock(
                text=heading,
                page_num=idx,
                font_size=15.0,
                is_bold=True,
                bbox=(40.0, 20.0, 520.0, 42.0),
            )
        )
        if u_text:
            blocks.append(
                ExtractedBlock(
                    text=u_text[:4000],
                    page_num=idx,
                    font_size=11.0,
                    is_bold=False,
                    bbox=(40.0, 50.0, 520.0, 700.0),
                )
            )

    full_text = (raw_full_text if raw_full_text is not None else "\n\n".join(text_parts)).strip()
    unit_count = max(1, len(units))
    return {
        "file_type": file_type,
        "mime_type": MIME_BY_TYPE.get(file_type, "application/octet-stream"),
        "original_filename": original_filename,
        "document_title": title,
        "meta_title": title,
        "meta_author": ", ".join(authors) if authors else None,
        "authors": authors,
        "original_text": full_text,
        "cleaned_text": full_text,
        "page_count": unit_count,
        "unit_count": unit_count,
        "unit_label": UNIT_LABELS.get(file_type, "sections"),
        "pages": pages,
        "blocks": blocks,
        "units": units,
        "tables": tables or [],
        "structured_stats": structured_stats or {},
        "metadata": metadata or {},
        "extraction_status": "extracted",
    }


def _extract_pdf_unified(path: Path, original_filename: str) -> Dict[str, Any]:
    pdf_data = extract_pdf_content(str(path))
    pages = pdf_data.get("pages") or []
    units: List[Dict[str, Any]] = []
    for p in pages:
        pno = int(p.get("page_number") or p.get("page_num") or 1)
        raw = (p.get("raw_text") or "").strip()
        units.append(
            {
                "unitIndex": pno,
                "section": "body",
                "heading": f"Page {pno}",
                "text": raw,
                "locationType": "pdf_page",
                "locationLabel": f"p. {pno}",
                "pageStart": pno,
                "pageEnd": pno,
            }
        )
    page_1_text = (pages[0].get("raw_text") or "") if pages else ""
    from backend.services.section_detector import detect_title_and_authors
    det_title, det_authors = detect_title_and_authors(
        pdf_data.get("blocks") or [],
        meta_title=pdf_data.get("meta_title"),
        page_1_text=page_1_text,
    )
    fallback_authors = [
        a.strip() for a in (pdf_data.get("meta_author") or "").split(",") if a.strip()
    ]
    return {
        "file_type": "pdf",
        "mime_type": MIME_BY_TYPE["pdf"],
        "original_filename": original_filename,
        "document_title": det_title or pdf_data.get("meta_title") or Path(original_filename).stem,
        "meta_title": pdf_data.get("meta_title"),
        "meta_author": pdf_data.get("meta_author"),
        "meta_creation_date": pdf_data.get("meta_creation_date"),
        "page_1_text": page_1_text,
        "authors": det_authors or fallback_authors,
        "original_text": pdf_data.get("original_text", ""),
        "cleaned_text": pdf_data.get("original_text", ""),
        "page_count": int(pdf_data.get("page_count") or len(pages) or 1),
        "unit_count": int(pdf_data.get("page_count") or len(pages) or 1),
        "unit_label": "pages",
        "pages": pages,
        "blocks": pdf_data.get("blocks", []),
        "units": units,
        "tables": [],
        "structured_stats": {},
        "metadata": {
            "title": det_title or pdf_data.get("meta_title"),
            "author": pdf_data.get("meta_author"),
            "creation_date": pdf_data.get("meta_creation_date"),
        },
        "extraction_status": "extracted",
    }


def _iter_docx_body_items(doc: docx.document.Document):
    """Yield ('p', Paragraph) or ('t', Table) in exact document order."""
    from docx.oxml.text.paragraph import CT_P
    from docx.oxml.table import CT_Tbl
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            yield "p", Paragraph(child, doc)
        elif isinstance(child, CT_Tbl):
            yield "t", Table(child, doc)


def _extract_docx(path: Path, original_filename: str) -> Dict[str, Any]:
    try:
        doc = docx.Document(str(path))
    except Exception as exc:
        raise DocumentExtractionError(f"Could not read DOCX structure: {exc}") from exc

    core = doc.core_properties
    meta_title = (core.title or "").strip() if core else ""
    meta_author = (core.author or "").strip() if core else ""
    authors = [a.strip() for a in meta_author.split(",") if a.strip()] if meta_author else []

    units: List[Dict[str, Any]] = []
    tables_out: List[Dict[str, Any]] = []

    current_heading = "Document Overview"
    current_section = "abstract"
    current_paras: List[str] = []
    para_start = 1
    para_counter = 0
    table_counter = 0
    first_heading_title = ""

    def _flush_unit() -> None:
        if not current_paras and not units:
            return
        body = "\n".join(current_paras).strip()
        if not body:
            return
        u_idx = len(units) + 1
        end_p = max(para_start, para_counter)
        para_span = f"Para {para_start}" if para_start == end_p else f"Para {para_start}–{end_p}"
        heading_tag = f"Heading {current_heading} · {para_span}" if current_heading != "Document Overview" else para_span
        units.append(
            {
                "unitIndex": u_idx,
                "section": current_section,
                "heading": current_heading,
                "text": body,
                "locationType": "docx_heading",
                "locationLabel": heading_tag[:90],
                "pageStart": u_idx,
                "pageEnd": u_idx,
            }
        )

    for kind, item in _iter_docx_body_items(doc):
        if kind == "p":
            txt = (item.text or "").strip()
            if not txt:
                continue
            style_name = ((item.style.name if item.style else "") or "").lower()
            is_heading = style_name.startswith("heading") or style_name in ("title", "subtitle")
            if is_heading:
                if style_name == "title" and not first_heading_title:
                    first_heading_title = txt
                elif not first_heading_title and len(txt.split()) <= 18:
                    first_heading_title = txt
                _flush_unit()
                current_heading = txt[:140]
                current_section = _canonical_section_type(current_heading)
                current_paras = []
                para_start = para_counter + 1
            else:
                para_counter += 1
                # Preserve captions distinctly
                if style_name == "caption" or re.match(r"^(figure|fig\.|table)\s+\d+", txt, re.I):
                    current_paras.append(f"[Caption] {txt}")
                else:
                    current_paras.append(txt)
        elif kind == "t":
            table_counter += 1
            rows_data: List[List[str]] = []
            for row in item.rows[:50]:
                cells = [re.sub(r"\s+", " ", (c.text or "").strip()) for c in row.cells]
                if any(cells):
                    rows_data.append(cells[:25])
            if rows_data:
                tables_out.append(
                    {
                        "tableIndex": table_counter,
                        "section": current_heading,
                        "locationLabel": f"Heading {current_heading} · Table {table_counter}",
                        "headers": rows_data[0],
                        "rows": rows_data[1:25],
                    }
                )
                formatted_rows = [" | ".join(r) for r in rows_data[:20]]
                current_paras.append(f"[Table {table_counter}]\n" + "\n".join(formatted_rows))

    _flush_unit()
    if not units:
        raise DocumentExtractionError("The Word document contains no readable paragraphs or tables.")

    title = meta_title or first_heading_title or Path(original_filename).stem
    return _make_pdf_compatible_bundle(
        file_type="docx",
        original_filename=original_filename,
        title=title,
        authors=authors,
        units=units,
        tables=tables_out,
        metadata={
            "title": title,
            "author": meta_author,
            "paragraphCount": para_counter,
            "tableCount": table_counter,
        },
    )


def _find_soffice_executable() -> Optional[str]:
    env_bin = os.getenv("LIBREOFFICE_PATH", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    for candidate in ("soffice", "libreoffice"):
        found = shutil.which(candidate)
        if found:
            return found
    win_candidates = (
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    )
    for wc in win_candidates:
        if Path(wc).is_file():
            return wc
    return None


def _extract_doc_legacy(path: Path, original_filename: str) -> Dict[str, Any]:
    soffice = _find_soffice_executable()
    if not soffice:
        raise DocumentExtractionError(
            "Legacy binary .doc conversion requires LibreOffice headless (`soffice`), which is not installed on this server. "
            "Please convert the file to .docx or .pdf in Microsoft Word or LibreOffice and upload again."
        )
    with tempfile.TemporaryDirectory(prefix="pp_doc_") as tmpdir:
        try:
            proc = subprocess.run(
                [soffice, "--headless", "--norestore", "--convert-to", "docx", "--outdir", tmpdir, str(path)],
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )
        except Exception as exc:
            raise DocumentExtractionError(
                f"Failed to convert legacy .doc file via LibreOffice: {exc}. Convert to .docx or .pdf and retry."
            ) from exc

        converted_files = list(Path(tmpdir).glob("*.docx"))
        if proc.returncode != 0 or not converted_files:
            err_detail = (proc.stderr or proc.stdout or "").strip()[:200]
            raise DocumentExtractionError(
                f"LibreOffice could not convert '{original_filename}' to .docx"
                + (f": {err_detail}" if err_detail else ". Please save the file as .docx or .pdf and upload again.")
            )
        bundle = _extract_docx(converted_files[0], original_filename)
        bundle["file_type"] = "doc"
        bundle["mime_type"] = MIME_BY_TYPE["doc"]
        bundle["unit_label"] = "sections"
        for u in bundle["units"]:
            u["locationType"] = "doc_heading"
        for p in bundle["pages"]:
            p["location_type"] = "doc_heading"
        bundle["metadata"]["convertedVia"] = "libreoffice_headless"
        return bundle


def _extract_txt(path: Path, original_filename: str) -> Dict[str, Any]:
    raw_bytes = path.read_bytes()
    text, encoding = _decode_text_bytes(raw_bytes, label="text document")
    stripped_all = text.strip()
    if not stripped_all:
        raise DocumentExtractionError("The plain-text document is empty.")

    lines = text.splitlines()
    paragraphs: List[Tuple[int, int, str]] = []
    buf: List[str] = []
    start_line = 1
    for line_no, line in enumerate(lines, start=1):
        if not line.strip():
            if buf:
                paragraphs.append((start_line, line_no - 1, "\n".join(buf).strip()))
                buf = []
        else:
            if not buf:
                start_line = line_no
            buf.append(line.rstrip())
    if buf:
        paragraphs.append((start_line, len(lines), "\n".join(buf).strip()))

    if not paragraphs:
        paragraphs = [(1, len(lines), stripped_all)]

    units: List[Dict[str, Any]] = []
    group_size = 5
    for g_idx in range(0, len(paragraphs), group_size):
        group = paragraphs[g_idx : g_idx + group_size]
        u_idx = len(units) + 1
        p_start = g_idx + 1
        p_end = g_idx + len(group)
        l_start = group[0][0]
        l_end = group[-1][1]
        combined = "\n\n".join(p[2] for p in group)
        heading_guess = group[0][2].splitlines()[0][:80]
        units.append(
            {
                "unitIndex": u_idx,
                "section": _canonical_section_type(heading_guess) if u_idx > 1 else "abstract",
                "heading": heading_guess if len(heading_guess) <= 72 else f"Paragraphs {p_start}–{p_end}",
                "text": combined,
                "locationType": "txt_section",
                "locationLabel": f"Para {p_start}–{p_end} · Lines {l_start}–{l_end}" if p_start != p_end else f"Para {p_start} · Lines {l_start}–{l_end}",
                "pageStart": u_idx,
                "pageEnd": u_idx,
            }
        )

    first_line = paragraphs[0][2].splitlines()[0].strip()
    title = first_line[:120] if 3 <= len(first_line) <= 120 and len(paragraphs) > 1 else Path(original_filename).stem
    return _make_pdf_compatible_bundle(
        file_type="txt",
        original_filename=original_filename,
        title=title,
        authors=[],
        units=units,
        metadata={"encoding": encoding, "lineCount": len(lines), "paragraphCount": len(paragraphs)},
        raw_full_text=stripped_all,
    )


def _extract_markdown(path: Path, original_filename: str) -> Dict[str, Any]:
    raw_bytes = path.read_bytes()
    text, encoding = _decode_text_bytes(raw_bytes, label="Markdown document")
    stripped_all = text.strip()
    if not stripped_all:
        raise DocumentExtractionError("The Markdown document is empty.")

    md = MarkdownIt("commonmark").enable("table")
    tokens = md.parse(text)
    lines = text.splitlines()

    units: List[Dict[str, Any]] = []
    tables_out: List[Dict[str, Any]] = []
    heading_positions: List[Tuple[int, int, str]] = []  # (line_0idx, level, text)

    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.type == "heading_open" and tok.map:
            level = int(tok.tag[1:]) if tok.tag.startswith("h") else 1
            inline_tok = tokens[i + 1] if i + 1 < len(tokens) else None
            h_text = (inline_tok.content if inline_tok else "").strip() or f"Heading {len(heading_positions) + 1}"
            heading_positions.append((tok.map[0], level, h_text))
        elif tok.type == "table_open" and tok.map:
            t_start, t_end = tok.map
            raw_tbl = "\n".join(lines[t_start:t_end])
            tbl_rows = []
            for rline in lines[t_start:t_end]:
                s = rline.strip()
                if not s.startswith("|") or re.fullmatch(r"[\|\s:\-]+", s):
                    continue
                tbl_rows.append([c.strip() for c in s.strip("|").split("|")])
            if tbl_rows:
                tables_out.append(
                    {
                        "tableIndex": len(tables_out) + 1,
                        "locationLabel": f"Lines {t_start + 1}–{t_end}",
                        "headers": tbl_rows[0],
                        "rows": tbl_rows[1:25],
                        "raw": raw_tbl,
                    }
                )
        i += 1

    if not heading_positions:
        units.append(
            {
                "unitIndex": 1,
                "section": "body",
                "heading": Path(original_filename).stem,
                "text": stripped_all,
                "locationType": "md_section",
                "locationLabel": f"Lines 1–{len(lines)}",
                "pageStart": 1,
                "pageEnd": 1,
            }
        )
    else:
        first_h_line = heading_positions[0][0]
        if first_h_line > 0:
            preamble = "\n".join(lines[:first_h_line]).strip()
            if preamble:
                units.append(
                    {
                        "unitIndex": 1,
                        "section": "abstract",
                        "heading": "Document Preamble",
                        "text": preamble,
                        "locationType": "md_section",
                        "locationLabel": f"Lines 1–{first_h_line}",
                        "pageStart": 1,
                        "pageEnd": 1,
                    }
                )
        for idx, (start_idx, _lvl, h_title) in enumerate(heading_positions):
            end_idx = heading_positions[idx + 1][0] if idx + 1 < len(heading_positions) else len(lines)
            sec_lines = lines[start_idx + 1 : end_idx]
            sec_text = "\n".join(sec_lines).strip()
            u_idx = len(units) + 1
            units.append(
                {
                    "unitIndex": u_idx,
                    "section": _canonical_section_type(h_title),
                    "heading": h_title[:140],
                    "text": sec_text or h_title,
                    "locationType": "md_section",
                    "locationLabel": f"Heading {h_title[:50]} · Lines {start_idx + 1}–{end_idx}",
                    "pageStart": u_idx,
                    "pageEnd": u_idx,
                }
            )

    doc_title = heading_positions[0][2] if heading_positions else Path(original_filename).stem
    return _make_pdf_compatible_bundle(
        file_type="md",
        original_filename=original_filename,
        title=doc_title,
        authors=[],
        units=units,
        tables=tables_out,
        metadata={
            "encoding": encoding,
            "headingCount": len(heading_positions),
            "tableCount": len(tables_out),
            "lineCount": len(lines),
        },
        raw_full_text=stripped_all,
    )


def _extract_pptx(path: Path, original_filename: str) -> Dict[str, Any]:
    try:
        prs = Presentation(str(path))
    except Exception as exc:
        raise DocumentExtractionError(f"Could not read PowerPoint presentation: {exc}") from exc

    core = prs.core_properties
    meta_title = (core.title or "").strip() if core else ""
    meta_author = (core.author or "").strip() if core else ""
    authors = [a.strip() for a in meta_author.split(",") if a.strip()] if meta_author else []

    units: List[Dict[str, Any]] = []
    tables_out: List[Dict[str, Any]] = []
    first_slide_title = ""

    for s_idx, slide in enumerate(prs.slides, start=1):
        slide_title = ""
        if slide.shapes.title and slide.shapes.title.text:
            slide_title = re.sub(r"\s+", " ", slide.shapes.title.text).strip()
        if s_idx == 1 and slide_title:
            first_slide_title = slide_title

        body_lines: List[str] = []
        slide_tables: List[Dict[str, Any]] = []
        for shape in slide.shapes:
            if shape == slide.shapes.title:
                continue
            if shape.has_text_frame:
                for p in shape.text_frame.paragraphs:
                    txt = re.sub(r"\s+", " ", (p.text or "").strip())
                    if not txt:
                        continue
                    prefix = "  " * int(getattr(p, "level", 0) or 0) + "- " if getattr(p, "level", 0) else ""
                    body_lines.append(f"{prefix}{txt}")
            if shape.has_table:
                tbl_rows: List[List[str]] = []
                for row in shape.table.rows:
                    cells = [re.sub(r"\s+", " ", (c.text or "").strip()) for c in row.cells]
                    if any(cells):
                        tbl_rows.append(cells[:20])
                if tbl_rows:
                    t_item = {
                        "tableIndex": len(tables_out) + 1,
                        "locationLabel": f"Slide {s_idx}",
                        "headers": tbl_rows[0],
                        "rows": tbl_rows[1:20],
                    }
                    tables_out.append(t_item)
                    slide_tables.append(t_item)
                    body_lines.append("[Table]\n" + "\n".join(" | ".join(r) for r in tbl_rows[:15]))

        notes_text = ""
        if slide.has_notes_slide and slide.notes_slide and slide.notes_slide.notes_text_frame:
            notes_text = re.sub(r"\s+", " ", (slide.notes_slide.notes_text_frame.text or "").strip())

        combined_parts = []
        if slide_title:
            combined_parts.append(slide_title)
        if body_lines:
            combined_parts.append("\n".join(body_lines))
        if notes_text:
            combined_parts.append(f"[Speaker Notes] {notes_text}")

        heading = slide_title or f"Slide {s_idx}"
        units.append(
            {
                "unitIndex": s_idx,
                "section": _canonical_section_type(heading),
                "heading": heading[:140],
                "text": "\n".join(combined_parts).strip() or f"Slide {s_idx} (no extractable text)",
                "locationType": "pptx_slide",
                "locationLabel": f"Slide {s_idx}" + (" · +Notes" if notes_text else ""),
                "pageStart": s_idx,
                "pageEnd": s_idx,
                "notes": notes_text,
                "tables": slide_tables,
            }
        )

    if not units or all("no extractable text" in u["text"] and not u.get("notes") for u in units):
        raise DocumentExtractionError("The PowerPoint deck contains no extractable slide text, tables, or speaker notes.")

    title = meta_title or first_slide_title or Path(original_filename).stem
    return _make_pdf_compatible_bundle(
        file_type="pptx",
        original_filename=original_filename,
        title=title,
        authors=authors,
        units=units,
        tables=tables_out,
        metadata={"title": title, "author": meta_author, "slideCount": len(prs.slides), "tableCount": len(tables_out)},
    )


def _format_cell(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, dt.datetime):
        return val.isoformat(sep=" ", timespec="minutes")
    if isinstance(val, dt.date):
        return val.isoformat()
    if isinstance(val, float):
        if val.is_integer():
            return str(int(val))
        return f"{val:.4g}"
    return re.sub(r"\s+", " ", str(val)).strip()


def _col_letter(idx_1based: int) -> str:
    res = []
    n = max(1, idx_1based)
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res.append(chr(65 + rem))
    return "".join(reversed(res))


def _infer_col_type(values: Sequence[str]) -> str:
    non_empty = [v for v in values if v != ""]
    if not non_empty:
        return "empty"
    num_hits = 0
    bool_hits = 0
    date_hits = 0
    for v in non_empty[:200]:
        lv = v.lower()
        if lv in ("true", "false", "yes", "no"):
            bool_hits += 1
            continue
        cleaned_num = v.replace(",", "").rstrip("%")
        try:
            float(cleaned_num)
            num_hits += 1
            continue
        except ValueError:
            pass
        if re.match(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}", v):
            date_hits += 1
    total = len(non_empty[:200])
    if num_hits / total >= 0.75:
        return "numeric"
    if bool_hits / total >= 0.8:
        return "boolean"
    if date_hits / total >= 0.75:
        return "date"
    return "text"


def _numeric_summary(col_name: str, values: Sequence[str]) -> Optional[str]:
    nums: List[float] = []
    for v in values:
        if not v:
            continue
        try:
            nums.append(float(v.replace(",", "").rstrip("%")))
        except ValueError:
            continue
    if len(nums) < 2:
        return None
    mean_v = sum(nums) / len(nums)
    return f"{col_name}: min={min(nums):.4g}, max={max(nums):.4g}, mean={mean_v:.4g} (n={len(nums)})"


def _extract_xlsx(path: Path, original_filename: str) -> Dict[str, Any]:
    wb_values = None
    wb_formulas = None
    try:
        wb_values = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
        wb_formulas = openpyxl.load_workbook(str(path), read_only=True, data_only=False)
    except Exception as exc:
        if wb_values:
            wb_values.close()
        if wb_formulas:
            wb_formulas.close()
        raise DocumentExtractionError(f"Could not read Excel workbook: {exc}") from exc

    units: List[Dict[str, Any]] = []
    tables_out: List[Dict[str, Any]] = []
    sheet_summaries: List[Dict[str, Any]] = []
    total_rows_across = 0

    try:
        sheet_names = wb_values.sheetnames[:MAX_XLSX_SHEETS]
        for s_idx, sname in enumerate(sheet_names, start=1):
            ws_val = wb_values[sname]
            ws_fml = wb_formulas[sname] if sname in wb_formulas.sheetnames else None

            rows_all: List[List[str]] = []
            formula_examples: List[str] = []
            max_cols_seen = 0
            row_count = 0

            val_iter = ws_val.iter_rows(values_only=True)
            fml_iter = ws_fml.iter_rows(values_only=True) if ws_fml is not None else None

            for r_idx, val_row in enumerate(val_iter, start=1):
                fml_row = next(fml_iter, None) if fml_iter is not None else None
                sliced_vals = [_format_cell(c) for c in (val_row or ())[:MAX_XLSX_COLS]]
                # Trim trailing empty cells
                while sliced_vals and sliced_vals[-1] == "":
                    sliced_vals.pop()
                if not any(sliced_vals):
                    continue
                row_count += 1
                max_cols_seen = max(max_cols_seen, len(sliced_vals))
                if len(rows_all) < MAX_XLSX_SAMPLE_ROWS:
                    # If data_only yielded empty on an unevaluated formula cell, surface formula safely as text
                    if fml_row:
                        for c_idx, f_val in enumerate(fml_row[: len(sliced_vals)]):
                            if isinstance(f_val, str) and f_val.startswith("="):
                                cell_ref = f"{_col_letter(c_idx + 1)}{r_idx}"
                                if len(formula_examples) < 8:
                                    disp = sliced_vals[c_idx] or "(cached value unavailable)"
                                    formula_examples.append(f"{cell_ref}: {f_val} -> {disp}")
                                if sliced_vals[c_idx] == "":
                                    sliced_vals[c_idx] = f"[formula:{f_val}]"
                    rows_all.append(sliced_vals)
                if row_count >= MAX_CSV_ANALYZE_ROWS:
                    # Keep counting up to cap cleanly
                    for extra_row in val_iter:
                        if any(_format_cell(c) for c in (extra_row or ())[:MAX_XLSX_COLS]):
                            row_count += 1
                    break

            if not rows_all:
                continue

            total_rows_across += row_count
            headers = rows_all[0]
            data_rows = rows_all[1:]
            col_count = max(len(headers), max_cols_seen, 1)
            end_col = _col_letter(col_count)
            sample_end_row = len(rows_all)
            cell_range = f"Sheet {sname} · A1:{end_col}{sample_end_row}"

            col_types = []
            num_stats = []
            for c_i in range(len(headers)):
                col_vals = [r[c_i] if c_i < len(r) else "" for r in data_rows]
                c_name = headers[c_i] or f"Column_{c_i + 1}"
                c_type = _infer_col_type(col_vals)
                col_types.append({"name": c_name, "type": c_type})
                if c_type == "numeric":
                    st = _numeric_summary(c_name, col_vals)
                    if st:
                        num_stats.append(st)

            summary_lines = [
                f"Sheet '{sname}' ({row_count} non-empty rows x {col_count} columns, cells A1:{end_col}{sample_end_row}).",
                "Columns: " + ", ".join(f"{c['name']} ({c['type']})" for c in col_types),
            ]
            if num_stats:
                summary_lines.append("Numeric Summary: " + "; ".join(num_stats[:6]))
            if formula_examples:
                summary_lines.append("Formula cells: " + "; ".join(formula_examples[:5]))
            summary_lines.append(
                "Sample Rows:\n"
                + " | ".join(headers)
                + "\n"
                + "\n".join(" | ".join(r) for r in data_rows[:18])
            )

            tables_out.append(
                {
                    "tableIndex": len(tables_out) + 1,
                    "sheetName": sname,
                    "locationLabel": cell_range,
                    "headers": headers,
                    "rows": data_rows[:20],
                    "totalRows": row_count,
                    "colCount": col_count,
                }
            )
            sheet_summaries.append(
                {
                    "sheetName": sname,
                    "rowCount": row_count,
                    "colCount": col_count,
                    "columns": col_types,
                    "cellRange": f"A1:{end_col}{sample_end_row}",
                }
            )
            units.append(
                {
                    "unitIndex": len(units) + 1,
                    "section": "results" if len(units) > 0 else "abstract",
                    "heading": f"Sheet: {sname}",
                    "text": "\n".join(summary_lines),
                    "locationType": "xlsx_range",
                    "locationLabel": cell_range,
                    "pageStart": len(units) + 1,
                    "pageEnd": len(units) + 1,
                }
            )
    finally:
        wb_values.close()
        wb_formulas.close()

    if not units:
        raise DocumentExtractionError("The Excel workbook contains no populated sheets or cell values.")

    title = Path(original_filename).stem
    return _make_pdf_compatible_bundle(
        file_type="xlsx",
        original_filename=original_filename,
        title=title,
        authors=[],
        units=units,
        tables=tables_out,
        structured_stats={
            "kind": "spreadsheet",
            "sheetCount": len(sheet_summaries),
            "totalRows": total_rows_across,
            "sheets": sheet_summaries,
        },
        metadata={
            "sheetCount": len(sheet_summaries),
            "sheetNames": [s["sheetName"] for s in sheet_summaries],
            "totalRows": total_rows_across,
        },
    )


def _extract_csv(path: Path, original_filename: str) -> Dict[str, Any]:
    raw_bytes = path.read_bytes()
    text, encoding = _decode_text_bytes(raw_bytes, label="CSV file")
    stripped = text.strip()
    if not stripped:
        raise DocumentExtractionError("The CSV file is empty.")

    sample = stripped[:8192]
    delimiter = ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        first_line = stripped.splitlines()[0]
        counts = {d: first_line.count(d) for d in (",", ";", "\t", "|")}
        best = max(counts.items(), key=lambda kv: kv[1])
        if best[1] > 0:
            delimiter = best[0]

    reader = csv.reader(io.StringIO(stripped), delimiter=delimiter)
    all_rows_iter = (r for r in reader if any(cell.strip() for cell in r))
    headers = [c.strip() for c in next(all_rows_iter, [])]
    if not headers:
        raise DocumentExtractionError("The CSV file has no readable header row.")

    col_count = len(headers)
    analyzed_rows: List[List[str]] = []
    total_data_rows = 0
    for row in all_rows_iter:
        total_data_rows += 1
        if len(analyzed_rows) < MAX_CSV_ANALYZE_ROWS:
            padded = [c.strip() for c in row[:col_count]]
            if len(padded) < col_count:
                padded.extend([""] * (col_count - len(padded)))
            analyzed_rows.append(padded)

    # Compute column types and stats over analyzed rows
    col_profiles: List[Dict[str, Any]] = []
    num_stats: List[str] = []
    for c_i, col_name in enumerate(headers):
        col_vals = [r[c_i] for r in analyzed_rows]
        missing = sum(1 for v in col_vals if v == "")
        c_type = _infer_col_type(col_vals)
        col_profiles.append(
            {
                "name": col_name or f"Column_{c_i + 1}",
                "type": c_type,
                "missingInSample": missing,
            }
        )
        if c_type == "numeric":
            st = _numeric_summary(col_name or f"Column_{c_i + 1}", col_vals)
            if st:
                num_stats.append(st)

    # Controlled sampling: schema/profile unit + row-block units (beginning, middle, tail for large CSVs)
    units: List[Dict[str, Any]] = []
    schema_lines = [
        f"Dataset '{original_filename}': {total_data_rows} data rows x {col_count} columns (delimiter={repr(delimiter)}, encoding={encoding}).",
        "Schema & Types: " + ", ".join(f"{c['name']} ({c['type']})" for c in col_profiles),
    ]
    if num_stats:
        schema_lines.append("Numeric Statistics: " + "; ".join(num_stats[:8]))
    units.append(
        {
            "unitIndex": 1,
            "section": "dataset",
            "heading": "Dataset Schema & Statistics",
            "text": "\n".join(schema_lines),
            "locationType": "csv_rows",
            "locationLabel": f"Header + Profile (Rows 1–{min(total_data_rows, len(analyzed_rows))})",
            "pageStart": 1,
            "pageEnd": 1,
        }
    )

    if analyzed_rows:
        # Take beginning block, middle block (if large), and tail block (if large), keeping bounded context
        selected_windows: List[Tuple[int, List[List[str]]]] = []
        selected_windows.append((1, analyzed_rows[:MAX_CSV_BLOCK_ROWS]))
        if len(analyzed_rows) > MAX_CSV_BLOCK_ROWS * 2:
            mid = len(analyzed_rows) // 2
            selected_windows.append((mid + 1, analyzed_rows[mid : mid + 15]))
        if len(analyzed_rows) > MAX_CSV_BLOCK_ROWS * 3:
            tail_start = max(0, len(analyzed_rows) - 15)
            selected_windows.append((tail_start + 1, analyzed_rows[tail_start:]))

        for start_row, slice_rows in selected_windows:
            end_row = start_row + len(slice_rows) - 1
            u_idx = len(units) + 1
            block_text = " | ".join(headers) + "\n" + "\n".join(" | ".join(r) for r in slice_rows)
            units.append(
                {
                    "unitIndex": u_idx,
                    "section": "results",
                    "heading": f"Data Sample (Rows {start_row}–{end_row})",
                    "text": block_text,
                    "locationType": "csv_rows",
                    "locationLabel": f"Rows {start_row}–{end_row}",
                    "pageStart": u_idx,
                    "pageEnd": u_idx,
                }
            )

    sample_rows = analyzed_rows[:MAX_CSV_SAMPLE_ROWS]
    tables_out = [
        {
            "tableIndex": 1,
            "sheetName": "CSV Data",
            "locationLabel": f"Rows 1–{len(sample_rows)}",
            "headers": headers,
            "rows": sample_rows,
            "totalRows": total_data_rows,
            "colCount": col_count,
        }
    ]
    return _make_pdf_compatible_bundle(
        file_type="csv",
        original_filename=original_filename,
        title=Path(original_filename).stem,
        authors=[],
        units=units,
        tables=tables_out,
        structured_stats={
            "kind": "tabular_dataset",
            "rowCount": total_data_rows,
            "colCount": col_count,
            "delimiter": delimiter,
            "encoding": encoding,
            "columns": col_profiles,
            "numericStats": num_stats[:10],
            "sampledRowCount": len(sample_rows),
        },
        metadata={
            "rowCount": total_data_rows,
            "colCount": col_count,
            "delimiter": delimiter,
            "encoding": encoding,
        },
    )


def extract_document_content(
    file_path: str | Path,
    original_filename: Optional[str] = None,
    declared_mime: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Validates format & extracts structured content cleanly across all 8 supported document formats.
    """
    path = Path(file_path)
    filename = original_filename or path.name
    file_type = validate_file_format(path, filename, declared_mime=declared_mime)

    if file_type == "pdf":
        return _extract_pdf_unified(path, filename)
    if file_type == "docx":
        return _extract_docx(path, filename)
    if file_type == "doc":
        return _extract_doc_legacy(path, filename)
    if file_type == "txt":
        return _extract_txt(path, filename)
    if file_type == "md":
        return _extract_markdown(path, filename)
    if file_type == "pptx":
        return _extract_pptx(path, filename)
    if file_type == "xlsx":
        return _extract_xlsx(path, filename)
    if file_type == "csv":
        return _extract_csv(path, filename)

    raise DocumentValidationError(f"Unsupported format: {file_type}")


def compute_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
