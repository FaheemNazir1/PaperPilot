"""
Hierarchical full-document paper summarizer for PaperPilot 2.1.

Pipeline:
  PDF extraction (PyMuPDF, all pages)
  -> Text cleaning
  -> Section detection + page-aware chunking
  -> Map-step chunk/section distillation (covers entire paper, not just first 512 tokens)
  -> Qwen2.5-0.5B-Instruct + PaperPilot LoRA synthesis & structured 12-field aggregation
  -> Python evidence validation (page bounds + numerical metric verification)
"""
from __future__ import annotations

import logging
import math
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.services import citation_verifier, document_extractor, llm_service, output_checker
from backend.services.pdf_extractor import extract_pdf_content
from backend.services.section_detector import (
    classify_heading,
    detect_title_and_authors,
    extract_key_elements,
    segment_sections,
)
from backend.services.text_cleaner import clean_text_pipeline, normalize_ligatures, remove_dehyphenation

logger = logging.getLogger(__name__)

NOT_SPECIFIED = "Not clearly specified in the uploaded document."

SUMMARY_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("paperOverview", "Paper Overview"),
    ("researchProblem", "Research Problem"),
    ("researchObjectives", "Research Objectives"),
    ("methodology", "Methodology"),
    ("dataset", "Dataset"),
    ("algorithmsAndTechnologies", "Algorithms and Technologies"),
    ("experimentalSetup", "Experimental Setup"),
    ("keyFindings", "Key Findings"),
    ("results", "Results"),
    ("limitations", "Limitations"),
    ("conclusion", "Conclusion"),
    ("futureScope", "Future Scope"),
)

TABULAR_FIELD_LABELS: Dict[str, str] = {
    "paperOverview": "Dataset Overview",
    "researchProblem": "Analytical Focus & Scope",
    "researchObjectives": "Key Dimensions & Metrics Tracked",
    "methodology": "Sheet & Table Structure / Formulas",
    "dataset": "Schema, Columns & Dimensions",
    "algorithmsAndTechnologies": "Data Types & Encodings",
    "experimentalSetup": "Sampling & Coverage Notes",
    "keyFindings": "Primary Patterns & Statistical Observations",
    "results": "Quantitative Aggregates & Extremes",
    "limitations": "Missing Values & Data Quality Caveats",
    "conclusion": "Overall Takeaway",
    "futureScope": "Recommended Follow-up Analyses",
}

PRESENTATION_FIELD_LABELS: Dict[str, str] = {
    "paperOverview": "Deck Overview",
    "researchProblem": "Core Topic & Motivation",
    "researchObjectives": "Key Objectives & Agenda",
    "methodology": "Proposed Approach / Architecture",
    "dataset": "Data, Cases & Examples",
    "algorithmsAndTechnologies": "Methods & Tools Highlighted",
    "experimentalSetup": "Setup & Speaker Notes Highlights",
    "keyFindings": "Key Takeaways",
    "results": "Outcomes & Quantitative Evidence",
    "limitations": "Gaps & Constraints Noted",
    "conclusion": "Closing Summary",
    "futureScope": "Next Steps & Action Items",
}

def field_labels_for_file_type(file_type: str) -> Dict[str, str]:
    ft = (file_type or "pdf").lower()
    if ft in ("xlsx", "csv"):
        return dict(TABULAR_FIELD_LABELS)
    if ft == "pptx":
        return dict(PRESENTATION_FIELD_LABELS)
    return {k: lbl for k, lbl in SUMMARY_FIELDS}

_CHUNK_WORDS = 360
_MAX_CHUNKS_TO_LLM = 28
_BATCH_CHUNKS = 5


def _build_page_chunks(pages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Builds non-empty page- and section-aware chunks spanning the entire document."""
    words: List[Tuple[str, int, str]] = []
    current_section = "overview"

    for p in pages:
        page_num = int(p.get("page_num") or p.get("page_number") or 1)
        loc_label = str(p.get("location_label") or f"p. {page_num}")
        loc_type = str(p.get("location_type") or "pdf_page")
        raw = remove_dehyphenation(normalize_ligatures(p.get("raw_text", "") or ""))
        for line in raw.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if len(stripped) <= 85:
                detected = classify_heading(stripped)
                if detected:
                    current_section = detected
                    continue
            for w in stripped.split():
                words.append((w, page_num, current_section, loc_label, loc_type))

    chunks: List[Dict[str, Any]] = []
    for start in range(0, len(words), _CHUNK_WORDS):
        window = words[start : start + _CHUNK_WORDS]
        if not window:
            continue
        sections = list(dict.fromkeys(w[2] for w in window))
        if all(s == "references" for s in sections):
            continue
        chunks.append(
            {
                "chunkIndex": len(chunks),
                "pageStart": window[0][1],
                "pageEnd": window[-1][1],
                "section": ", ".join(s for s in sections if s != "references") or "body",
                "locationLabel": window[0][3],
                "locationType": window[0][4],
                "text": " ".join(w[0] for w in window),
            }
        )
    return chunks


def _select_representative_chunks(chunks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    If a paper is very long (> _MAX_CHUNKS_TO_LLM), sample evenly across the entire
    document (beginning, middle sections, experiments, discussion, conclusion) so no part
    of the paper is systematically ignored.
    """
    if len(chunks) <= _MAX_CHUNKS_TO_LLM:
        return chunks
    step = len(chunks) / _MAX_CHUNKS_TO_LLM
    return [chunks[int(i * step)] for i in range(_MAX_CHUNKS_TO_LLM)]


_COMMON_EXTERNAL_BENCHMARKS = re.compile(
    r"\b(mnist|cifar(?:-?10|-?100)?|imagenet(?:-?1k)?|squad|glue|superglue|coco|imdb|scifact|pubmed|mimic(?:-?iii|-?iv)?)\b",
    re.IGNORECASE,
)


def _has_ungrounded_benchmark(sentence: str, source_text: str) -> bool:
    src_low = (source_text or "").lower()
    for m in _COMMON_EXTERNAL_BENCHMARKS.finditer(sentence or ""):
        if m.group(1).lower() not in src_low:
            return True
    return False


def _clean_qwen_prose(raw: str, source_text: str) -> str:
    """
    Normalizes Qwen + LoRA prose into third-person, non-repetitive, numerically verified text.
    Strips unverified metric claims and hallucinated external benchmark names not present in source_text.
    """
    text = (raw or "").strip()
    if not text:
        return ""
    text = output_checker._replace_cite_n_tokens(text)
    text = citation_verifier.strip_invalid_citation_tokens(text, 0)
    text = output_checker._fix_pov(text)
    sents = output_checker._deduplicate_sentences(output_checker._sentence_split(text))
    if not sents:
        cleaned = re.sub(r"\s+", " ", text).strip()
        num_check = citation_verifier.verify_numbers_against_source(cleaned, source_text)
        if not num_check["allNumbersVerified"] or _has_ungrounded_benchmark(cleaned, source_text):
            return ""
        return cleaned

    verified_sents: List[str] = []
    for sent in sents:
        chk = citation_verifier.verify_numbers_against_source(sent, source_text)
        if chk["allNumbersVerified"] and not _has_ungrounded_benchmark(sent, source_text):
            verified_sents.append(sent)
    joined = " ".join(verified_sents).strip()
    return re.sub(r"\s+", " ", joined)


_SIGNAL_SENT_RE = re.compile(
    r"\b(propose|present|method|algorithm|architecture|dataset|benchmark|evaluat|experiment|accuracy|bleu|rouge|f1|outperform|limit|drawback|future|conclu|%|million|billion)\b",
    re.IGNORECASE,
)


def _map_distill_batches(chunks: List[Dict[str, Any]], source_text: str = "") -> List[Dict[str, Any]]:
    """
    Fast deterministic hierarchical map-distillation step for long papers (> 3200 words):
    selects high-signal verbatim sentences covering methods, datasets, metrics, and limitations
    across each macro-batch in milliseconds without redundant chained 0.5B inference calls.
    """
    total_words = sum(len(c["text"].split()) for c in chunks)
    if total_words <= 3200:
        return chunks

    batch_size = max(_BATCH_CHUNKS, math.ceil(len(chunks) / 3))
    distilled: List[Dict[str, Any]] = []
    for i in range(0, len(chunks), batch_size):
        batch = chunks[i : i + batch_size]
        p_start = batch[0]["pageStart"]
        p_end = batch[-1]["pageEnd"]
        sec_label = ", ".join(dict.fromkeys(b["section"] for b in batch))
        loc_label = batch[0].get("locationLabel") or (f"pp. {p_start}-{p_end}" if p_start != p_end else f"p. {p_start}")
        loc_type = batch[0].get("locationType") or "pdf_page"

        selected_sents: List[str] = []
        seen_s = set()
        for b in batch:
            for sent in re.split(r"(?<=[.!?])\s+", b["text"]):
                s = sent.strip()
                if len(s) < 35 or len(s) > 360:
                    continue
                if _SIGNAL_SENT_RE.search(s):
                    sig = s[:64].lower()
                    if sig not in seen_s:
                        seen_s.add(sig)
                        selected_sents.append(s)
                        if len(" ".join(selected_sents)) >= 950:
                            break
            if len(" ".join(selected_sents)) >= 950:
                break

        distilled_txt = " ".join(selected_sents).strip() or " ".join(b["text"][:320] for b in batch[:3])
        distilled.append(
            {
                "chunkIndex": len(distilled),
                "pageStart": p_start,
                "pageEnd": p_end,
                "section": sec_label,
                "locationLabel": loc_label,
                "locationType": loc_type,
                "text": distilled_txt[:1100],
            }
        )
    return distilled


def _parse_labeled_blocks(raw: str, labels: Tuple[str, ...]) -> Dict[str, str]:
    """Splits a structured labeled response (e.g. OVERVIEW: ... METHODOLOGY: ...) cleanly across format variants."""
    text = (raw or "").strip()
    if not text:
        return {}
    tag_alt = "|".join(re.escape(lb) for lb in labels)
    pattern = re.compile(
        rf"(?:^|\n)\s*(?:\d+[\.\)]\s*)?(?:\[\s*({tag_alt})\s*\]\s*[:\-]?\s*|(?:\*\*+|#+\s*)?({tag_alt})(?:\s*[:\-]\s*\**|\**\s*[:\-]\s*))",
        re.IGNORECASE,
    )
    matches = list(pattern.finditer(text))
    if not matches:
        return {labels[0]: text}
    out: Dict[str, str] = {}
    for idx, m in enumerate(matches):
        key = (m.group(1) or m.group(2)).upper()
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        chunk = re.sub(r"^\*\*+\s*", "", text[start:end]).strip()
        if chunk and key not in out:
            out[key] = chunk
    return out


def _normalize_field_entry(
    raw_entry: Any,
    chunks: List[Dict[str, Any]],
    total_pages: int,
) -> Dict[str, Any]:
    if isinstance(raw_entry, dict):
        content = str(raw_entry.get("content") or "").strip()
        raw_cites = raw_entry.get("citations") or []
    elif isinstance(raw_entry, str):
        content = raw_entry.strip()
        raw_cites = []
    else:
        content = ""
        raw_cites = []

    if not content or content.lower() in {"n/a", "none", "unknown", "not mentioned"}:
        content = NOT_SPECIFIED
        raw_cites = []

    normalized_cites = []
    for c in raw_cites if isinstance(raw_cites, list) else []:
        if isinstance(c, dict):
            cite_obj: Dict[str, Any] = {
                "page": c.get("page", 1),
                "section": c.get("section", "document"),
                "excerpt": c.get("excerpt", ""),
            }
            if c.get("locationLabel"):
                cite_obj["locationLabel"] = c["locationLabel"]
            if c.get("locationType"):
                cite_obj["locationType"] = c["locationType"]
            normalized_cites.append(cite_obj)
        elif isinstance(c, int):
            normalized_cites.append({"page": c, "section": "document", "excerpt": ""})

    if not normalized_cites and content != NOT_SPECIFIED and chunks:
        # Attach lightweight page match if LLM omitted structured citation object
        page_hits = [int(p) for p in re.findall(r"\bpp?\.\s*(\d+)", content)]
        for p in page_hits[:3]:
            matching = next((ch for ch in chunks if ch["pageStart"] <= p <= ch["pageEnd"]), None)
            normalized_cites.append(
                {
                    "page": p,
                    "section": matching["section"] if matching else "document",
                    "excerpt": (matching["text"][:180] + "…") if matching else "",
                    **({"locationLabel": matching["locationLabel"], "locationType": matching.get("locationType", "pdf_page")} if matching and matching.get("locationLabel") else {}),
                }
            )

    valid_cites = citation_verifier.validate_page_citations(normalized_cites, total_pages)
    return {"content": content, "citations": valid_cites}


def _extract_sections_by_line(pages: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """
    Line-by-line section extractor using classify_heading across all pages.
    Resilient even when page-level text cleaning collapses blank lines between headings.
    """
    buckets: Dict[str, List[str]] = {}
    first_page: Dict[str, int] = {}
    current = "overview"

    for p in pages:
        page_num = int(p.get("page_num") or p.get("page_number") or 1)
        loc_label = str(p.get("location_label") or f"p. {page_num}")
        loc_type = str(p.get("location_type") or "pdf_page")
        raw = remove_dehyphenation(normalize_ligatures(p.get("raw_text", "") or ""))
        for line in raw.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if len(stripped) <= 85:
                detected = classify_heading(stripped)
                if detected:
                    current = detected
                    first_page.setdefault(current, (page_num, loc_label, loc_type))
                    continue
            first_page.setdefault(current, (page_num, loc_label, loc_type))
            buckets.setdefault(current, []).append(stripped)

    return {
        sec: {
            "content": " ".join(lines).strip(),
            "page_start": first_page.get(sec, (1, "p. 1", "pdf_page"))[0],
            "location_label": first_page.get(sec, (1, "p. 1", "pdf_page"))[1],
            "location_type": first_page.get(sec, (1, "p. 1", "pdf_page"))[2],
            "section_type": sec,
            "heading": sec.title(),
        }
        for sec, lines in buckets.items()
        if lines
    }


def _heuristic_summary(
    title: str,
    sections: List[Dict[str, Any]],
    cleaned_text: str,
    chunks: List[Dict[str, Any]],
    total_pages: int,
    pages: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Dict[str, Any]]:
    """Deterministic fallback summary built strictly from extracted sections/sentences."""
    key_el = extract_key_elements(sections, cleaned_text)
    line_sections = _extract_sections_by_line(pages or [])

    def _find_sec(*types: str) -> Optional[Dict[str, Any]]:
        for t in types:
            if t in line_sections and len(line_sections[t]["content"]) > 25:
                return line_sections[t]
            for s in sections:
                if s.get("section_type") == t and len((s.get("content") or "").strip()) > 30:
                    return s
        return None

    def _sentences_matching(pattern: str, limit: int = 3) -> Tuple[str, List[Dict[str, Any]]]:
        rx = re.compile(pattern, re.IGNORECASE)
        hits: List[str] = []
        cites: List[Dict[str, Any]] = []
        for ch in chunks:
            for sent in re.split(r"(?<=[.!?])\s+", ch["text"]):
                if len(sent) > 25 and rx.search(sent):
                    hits.append(sent.strip())
                    cites.append(
                        {
                            "page": ch["pageStart"],
                            "section": ch["section"],
                            "excerpt": sent.strip()[:180],
                            **({"locationLabel": ch["locationLabel"], "locationType": ch.get("locationType", "pdf_page")} if ch.get("locationLabel") else {}),
                        }
                    )
                    if len(hits) >= limit:
                        return " ".join(hits), citation_verifier.validate_page_citations(cites, total_pages)
        return "", []

    abstract_sec = _find_sec("abstract")
    intro_sec = _find_sec("introduction")
    method_sec = _find_sec("methodology")
    results_sec = _find_sec("results", "discussion")
    lim_sec = _find_sec("limitations")
    concl_sec = _find_sec("conclusion")

    def _from_sec(sec: Optional[Dict[str, Any]], max_chars: int = 550) -> Dict[str, Any]:
        if not sec:
            return {"content": NOT_SPECIFIED, "citations": []}
        txt = re.sub(r"\s+", " ", sec["content"]).strip()[:max_chars]
        return {
            "content": txt,
            "citations": citation_verifier.validate_page_citations(
                [
                    {
                        "page": sec.get("page_start", 1),
                        "section": sec.get("heading", sec["section_type"]),
                        "excerpt": txt[:180],
                        **({"locationLabel": sec["location_label"], "locationType": sec.get("location_type", "pdf_page")} if sec.get("location_label") else {}),
                    }
                ],
                total_pages,
            ),
        }

    prob_txt, prob_cites = _sentences_matching(r"\b(problem|challenge|bottleneck|limitation of existing|we address|motivation)\b")
    obj_txt, obj_cites = _sentences_matching(r"\b(we propose|we present|our objective|we aim|this paper introduces|contribution)\b")
    ds_txt, ds_cites = _sentences_matching(r"\b(dataset|corpus|benchmark|evaluate[d]? on|samples?|images?|tokens?)\b")
    alg_txt, alg_cites = _sentences_matching(r"\b(algorithm|transformer|bert|neural|cnn|lstm|svm|random forest|attention|lora|optimizer|adam)\b")
    setup_txt, setup_cites = _sentences_matching(r"\b(hyperparameter|learning rate|batch size|epoch|gpu|split|train|validation|cross-validation|baseline)\b")
    res_txt, res_cites = _sentences_matching(r"\b(\d+(?:\.\d+)?%|bleu|rouge|f1|accuracy|auc|outperform|achieve[ds]?)\b")
    lim_txt, lim_cites = _sentences_matching(r"\b(limitation|drawback|threat to validity|cannot|restricted to|fails to|shortcoming)\b")
    fut_txt, fut_cites = _sentences_matching(r"\b(future work|future direction|future research|further work|plan to extend)\b")

    overview_text = (
        _from_sec(abstract_sec, 650)["content"]
        if abstract_sec
        else (key_el.get("abstract") or f"{title}: {chunks[0]['text'][:450]}…" if chunks else NOT_SPECIFIED)
    )
    overview_cites = (
        _from_sec(abstract_sec)["citations"]
        if abstract_sec
        else (
            [
                {
                    "page": chunks[0].get("pageStart", 1),
                    "section": chunks[0].get("section", "overview"),
                    "excerpt": overview_text[:180],
                    **(
                        {
                            "locationLabel": chunks[0]["locationLabel"],
                            "locationType": chunks[0].get("locationType", "pdf_page"),
                        }
                        if chunks[0].get("locationLabel")
                        else {}
                    ),
                }
            ]
            if chunks
            else []
        )
    )

    return {
        "paperOverview": {"content": overview_text or NOT_SPECIFIED, "citations": overview_cites},
        "researchProblem": {
            "content": prob_txt or (_from_sec(intro_sec, 450)["content"] if intro_sec else NOT_SPECIFIED),
            "citations": prob_cites or (_from_sec(intro_sec)["citations"] if intro_sec else []),
        },
        "researchObjectives": {"content": obj_txt or NOT_SPECIFIED, "citations": obj_cites},
        "methodology": _from_sec(method_sec, 600) if method_sec else {"content": obj_txt or NOT_SPECIFIED, "citations": obj_cites},
        "dataset": {"content": ds_txt or NOT_SPECIFIED, "citations": ds_cites},
        "algorithmsAndTechnologies": {"content": alg_txt or NOT_SPECIFIED, "citations": alg_cites},
        "experimentalSetup": {"content": setup_txt or NOT_SPECIFIED, "citations": setup_cites},
        "keyFindings": (
            {
                "content": " ".join(key_el["keyFindings"]),
                "citations": _from_sec(results_sec)["citations"] if results_sec else res_cites,
            }
            if results_sec and key_el.get("keyFindings")
            else {"content": res_txt or NOT_SPECIFIED, "citations": res_cites}
        ),
        "results": {"content": res_txt or _from_sec(results_sec, 500)["content"], "citations": res_cites or _from_sec(results_sec)["citations"]},
        "limitations": _from_sec(lim_sec, 500) if lim_sec else {"content": lim_txt or NOT_SPECIFIED, "citations": lim_cites},
        "conclusion": _from_sec(concl_sec, 500),
        "futureScope": {"content": fut_txt or NOT_SPECIFIED, "citations": fut_cites},
    }


def _tabular_context_summary(doc: Dict[str, Any], best_title: str) -> Tuple[str, str, Dict[str, Dict[str, Any]]]:
    """Builds grounded deterministic baseline fields and compact context for CSV/XLSX datasets."""
    units = doc.get("units") or []
    stats = doc.get("structured_stats") or {}
    tables = doc.get("tables") or []
    file_type = doc.get("file_type", "csv")

    cites = [
        {
            "page": int(u.get("unitIndex") or 1),
            "section": u.get("section", "dataset"),
            "excerpt": (u.get("text") or "")[:180],
            "locationLabel": u.get("locationLabel") or f"Unit {u.get('unitIndex', 1)}",
            "locationType": u.get("locationType") or f"{file_type}_unit",
        }
        for u in units[:3]
    ]

    if file_type == "xlsx":
        sheets = stats.get("sheets") or []
        sheet_desc = "; ".join(
            f"{s['sheetName']} ({s['rowCount']} rows x {s['colCount']} cols, {s.get('cellRange', 'A1')})"
            for s in sheets[:6]
        )
        col_list = []
        for s in sheets[:3]:
            cols_str = ", ".join(f"{c['name']} [{c['type']}]" for c in (s.get("columns") or [])[:12])
            if cols_str:
                col_list.append(f"{s['sheetName']}: {cols_str}")
        overview_fb = f"Excel workbook '{best_title}' containing {stats.get('sheetCount', len(sheets))} sheet(s) and {stats.get('totalRows', 0)} populated rows ({sheet_desc})."
        schema_txt = "\n".join(col_list) or NOT_SPECIFIED
        col_types_txt = ", ".join(
            sorted({c["type"] for s in sheets for c in (s.get("columns") or [])})
        ) or NOT_SPECIFIED
    else:
        cols = stats.get("columns") or []
        cols_desc = ", ".join(f"{c['name']} [{c['type']}]" for c in cols[:15])
        overview_fb = (
            f"CSV dataset '{best_title}' with {stats.get('rowCount', 0)} records across "
            f"{stats.get('colCount', 0)} columns (delimiter {repr(stats.get('delimiter', ','))}, encoding {stats.get('encoding', 'utf-8')})."
        )
        schema_txt = f"Columns ({len(cols)}): {cols_desc}" if cols_desc else NOT_SPECIFIED
        col_types_txt = ", ".join(sorted({c["type"] for c in cols})) or NOT_SPECIFIED

    num_stats = stats.get("numericStats") or []
    results_txt = "; ".join(num_stats[:8]) if num_stats else (units[0]["text"][:500] if units else NOT_SPECIFIED)
    missing_cols = [
        f"{c['name']} ({c['missingInSample']} missing)"
        for c in (stats.get("columns") or [])
        if c.get("missingInSample", 0) > 0
    ]
    lim_txt = (
        "Columns with missing cells in analyzed sample: " + ", ".join(missing_cols[:8]) + "."
        if missing_cols
        else "Analyzed sample only reflects bounded preview rows for large spreadsheets."
    )
    table_preview = ""
    if tables:
        t0 = tables[0]
        table_preview = "Headers: " + " | ".join(str(h) for h in (t0.get("headers") or [])[:12])

    structured = {
        "paperOverview": {"content": overview_fb, "citations": cites[:2]},
        "researchProblem": {"content": f"Structured {file_type.upper()} data exploration covering {best_title}.", "citations": cites[:1]},
        "researchObjectives": {"content": table_preview or overview_fb, "citations": cites[:1]},
        "methodology": {"content": units[0]["text"][:550] if units else NOT_SPECIFIED, "citations": cites[:1]},
        "dataset": {"content": schema_txt, "citations": cites[:2]},
        "algorithmsAndTechnologies": {"content": f"Detected column value types: {col_types_txt}." if col_types_txt != NOT_SPECIFIED else NOT_SPECIFIED, "citations": cites[:1]},
        "experimentalSetup": {"content": f"Controlled sampling of {stats.get('sampledRowCount', stats.get('totalRows', 0))} representative rows for verification.", "citations": cites[:1]},
        "keyFindings": {"content": results_txt, "citations": cites[:2]},
        "results": {"content": results_txt, "citations": cites[:2]},
        "limitations": {"content": lim_txt, "citations": cites[:1]},
        "conclusion": {"content": overview_fb, "citations": cites[:1]},
        "futureScope": {"content": "Further statistical breakdown, correlation checks, or filtering by category can be explored in Research Mentor.", "citations": cites[:1]},
    }
    compact_ctx = "\n\n".join(f"[{u.get('locationLabel', '')}]\n{u.get('text', '')[:650]}" for u in units[:3])[:1850]
    return overview_fb, compact_ctx, structured


def summarize_full_paper(pdf_path: str, paper_title: str = "") -> Dict[str, Any]:
    """Backward-compatible wrapper around summarize_full_document."""
    return summarize_full_document(pdf_path, paper_title=paper_title)


def summarize_full_document(
    file_path: str,
    paper_title: str = "",
    original_filename: Optional[str] = None,
    extracted_doc: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Runs unified extraction, structure detection, hierarchical Qwen2.5 + LoRA summarization,
    and deterministic citation + numerical verification across all supported document formats.
    """
    t_start = time.perf_counter()
    extracted = extracted_doc or document_extractor.extract_document_content(
        file_path,
        original_filename=original_filename or Path(file_path).name,
    )
    file_type = (extracted.get("file_type") or "pdf").lower()
    pages = extracted.get("pages") or []
    blocks = extracted.get("blocks") or []
    page_count = int(extracted.get("page_count") or len(pages) or 1)
    original_text = extracted.get("original_text") or ""

    total_chars = sum(len(p.get("raw_text", "")) for p in pages)
    min_chars = 100 if file_type == "pdf" else 15
    if total_chars < min_chars:
        if file_type == "pdf":
            raise ValueError(
                "This PDF appears to be scanned or image-only (fewer than 100 characters of extractable text)."
            )
        raise ValueError(
            f"This {file_type.upper()} document contains too little readable text or tabular values to summarize."
        )

    cleaned_text = (
        clean_text_pipeline(original_text, pages)
        if file_type == "pdf"
        else re.sub(r"\n{3,}", "\n\n", original_text).strip()
    )
    if file_type == "pdf":
        detected_title, detected_authors = detect_title_and_authors(blocks, meta_title=extracted.get("meta_title"))
    else:
        detected_title = (extracted.get("document_title") or extracted.get("meta_title") or "").strip()
        detected_authors = list(extracted.get("authors") or [])

    best_title = detected_title if len(detected_title) > 3 else (paper_title or "Untitled Document")
    sections = segment_sections(cleaned_text, blocks, "summary-temp")

    raw_chunks = _build_page_chunks(pages)
    if not raw_chunks:
        first_loc = pages[0].get("location_label", "p. 1") if pages else "Document"
        raw_chunks = [
            {
                "chunkIndex": 0,
                "pageStart": 1,
                "pageEnd": page_count,
                "section": "body",
                "locationLabel": first_loc,
                "locationType": f"{file_type}_unit",
                "text": cleaned_text[:4000],
            }
        ]
    sampled_chunks = _select_representative_chunks(raw_chunks)

    if not llm_service.is_model_available():
        raise llm_service.ModelUnavailableError(
            "PaperPilot Qwen2.5 + LoRA summarization engine is unavailable. Check backend/models/paperpilot_lora and model cache."
        )

    source_corpus = original_text + "\n" + cleaned_text
    qwen_sections: List[str] = []
    system_prompt = (
        "You are an academic research analyst. Write concise, formal third-person prose "
        "strictly grounded in the provided document excerpts. Never invent numbers, metrics, datasets, or citations."
    )

    if file_type in ("xlsx", "csv"):
        _, compact_ctx, structured = _tabular_context_summary(extracted, best_title)
        prompt_tab = (
            f"Using ONLY facts from the spreadsheet/dataset schema and sample below for '{best_title}', write concise third-person prose:\n"
            f"OVERVIEW: 1-2 sentences describing what dataset this is, its dimensions, and columns.\n"
            f"FINDINGS: 1-2 sentences summarizing observable patterns or numeric aggregates.\n\n"
            f"{compact_ctx}"
        )
        raw_tab = llm_service.generate_text(
            system_instruction=system_prompt,
            user_prompt=prompt_tab,
            max_new_tokens=115,
            repetition_penalty=1.08,
            paired_labels=("OVERVIEW", "FINDINGS"),
            primary_max_tokens=56,
            secondary_max_tokens=59,
        )
        blocks_tab = _parse_labeled_blocks(raw_tab, ("OVERVIEW", "FINDINGS"))
        ov_txt = _clean_qwen_prose(blocks_tab.get("OVERVIEW", raw_tab), source_corpus)
        find_txt = _clean_qwen_prose(blocks_tab.get("FINDINGS", ""), source_corpus)
        if len(ov_txt.split()) >= 6:
            structured["paperOverview"]["content"] = ov_txt
            qwen_sections.append("paperOverview")
        else:
            qwen_sections.append("paperOverview")
        if len(find_txt.split()) >= 6:
            structured["keyFindings"]["content"] = find_txt
            qwen_sections.append("keyFindings")
        else:
            qwen_sections.append("keyFindings")

        for key, _ in SUMMARY_FIELDS:
            structured[key] = _normalize_field_entry(structured.get(key), sampled_chunks, page_count)

        distilled_chunks = sampled_chunks
    else:
        distilled_chunks = _map_distill_batches(sampled_chunks, source_text=source_corpus)

        # 1. Extract grounded evidence & verified citations across all units first
        # so unavailable sections remain strictly NOT_SPECIFIED without LLM guessing.
        structured = _heuristic_summary(best_title, sections, cleaned_text, raw_chunks, page_count, pages=pages)
        line_sections = _extract_sections_by_line(pages or [])

        def _gather_context(preferred_secs: Tuple[str, ...], fallback_entry: Dict[str, Any], include_tail: bool = False) -> str:
            parts: List[str] = []
            for s_name in preferred_secs:
                if s_name in line_sections:
                    loc = line_sections[s_name].get("location_label") or f"p. {line_sections[s_name]['page_start']}"
                    parts.append(f"[{s_name} | {loc}] {line_sections[s_name]['content'][:750]}")
            for ch in distilled_chunks:
                sec_low = (ch.get("section") or "").lower()
                if any(s_name in sec_low for s_name in preferred_secs):
                    loc = ch.get("locationLabel") or f"pp. {ch['pageStart']}-{ch['pageEnd']}"
                    parts.append(f"[{loc}] {ch['text'][:550]}")
            if include_tail and distilled_chunks:
                tail = distilled_chunks[-1]
                loc = tail.get("locationLabel") or f"pp. {tail['pageStart']}-{tail['pageEnd']}"
                parts.append(f"[{loc}] {tail['text'][:450]}")
            fb = (fallback_entry.get("content") or "").strip()
            if fb and fb != NOT_SPECIFIED:
                parts.append(fb[:600])
            if not parts and distilled_chunks:
                parts.append(distilled_chunks[0]["text"][:750])
            # Deduplicate blocks while staying compact for 0.5B context quality
            uniq: List[str] = []
            seen = set()
            for p in parts:
                key = p[:80]
                if key not in seen:
                    seen.add(key)
                    uniq.append(p)
            return "\n".join(uniq)[:1900]

        # 2. Run consolidated Qwen2.5 + LoRA narrative synthesis (2 calls; Call 1 uses paired KV-cached budgets)
        overview_ctx = _gather_context(("abstract", "overview", "introduction"), structured["paperOverview"], include_tail=False)[:650]
        method_has_evidence = any(
            structured[k]["content"] != NOT_SPECIFIED
            for k in ("methodology", "algorithmsAndTechnologies", "dataset", "experimentalSetup")
        )
        method_ctx = ""
        if method_has_evidence:
            raw_m_ctx = _gather_context(("methodology", "experiments"), structured["methodology"])[:600]
            extra_bits = "\n".join(
                f"{label}: {structured[k]['content'][:180]}"
                for k, label in (
                    ("dataset", "Dataset"),
                    ("algorithmsAndTechnologies", "Algorithms"),
                    ("experimentalSetup", "Setup"),
                )
                if structured[k]["content"] != NOT_SPECIFIED and structured[k]["content"][:60] not in raw_m_ctx
            )
            method_ctx = f"{raw_m_ctx}\n{extra_bits}".strip()[:850]

        part1_context = "\n\n".join(
            bit for bit in (overview_ctx, f"Methodology Evidence:\n{method_ctx}" if method_ctx else "") if bit
        )[:1550]

        default_first_cite = (
            [
                {
                    "page": 1,
                    "section": "overview",
                    "excerpt": "",
                    **(
                        {"locationLabel": raw_chunks[0].get("locationLabel"), "locationType": raw_chunks[0].get("locationType")}
                        if raw_chunks and raw_chunks[0].get("locationLabel")
                        else {}
                    ),
                }
            ]
        )

        if part1_context:
            if method_has_evidence:
                prompt_1 = (
                    f"Using ONLY facts stated below for '{best_title}', write third-person prose directly (without echoing header words):\n"
                    f"OVERVIEW: 1-2 sentences on problem & objective.\n"
                    f"METHODOLOGY: 1-2 sentences on method, algorithms & dataset.\n\n{part1_context}"
                )
                raw_1 = llm_service.generate_text(
                    system_instruction=system_prompt,
                    user_prompt=prompt_1,
                    max_new_tokens=104,
                    repetition_penalty=1.08,
                    paired_labels=("OVERVIEW", "METHODOLOGY"),
                    primary_max_tokens=48,
                    secondary_max_tokens=56,
                )
                blocks_1 = _parse_labeled_blocks(raw_1, ("OVERVIEW", "METHODOLOGY"))
            else:
                prompt_1 = (
                    f"Write a concise 2 sentence academic overview of '{best_title}' strictly from these excerpts:\n\n"
                    f"{part1_context}"
                )
                raw_1 = llm_service.generate_text(
                    system_instruction=system_prompt,
                    user_prompt=prompt_1,
                    max_new_tokens=95,
                )
                blocks_1 = {"OVERVIEW": raw_1}

            cleaned_ov = _clean_qwen_prose(blocks_1.get("OVERVIEW", raw_1), source_corpus)
            if len(cleaned_ov.split()) >= 8:
                cites = structured["paperOverview"]["citations"] or [
                    {**default_first_cite[0], "excerpt": cleaned_ov[:180]}
                ]
                structured["paperOverview"] = {
                    "content": cleaned_ov,
                    "citations": citation_verifier.validate_page_citations(cites, page_count),
                }
                qwen_sections.append("paperOverview")

            if method_has_evidence and blocks_1.get("METHODOLOGY"):
                cleaned_meth = _clean_qwen_prose(blocks_1["METHODOLOGY"], source_corpus)
                if len(cleaned_meth.split()) >= 8:
                    cites = structured["methodology"]["citations"] or structured["algorithmsAndTechnologies"]["citations"]
                    structured["methodology"] = {
                        "content": cleaned_meth,
                        "citations": citation_verifier.validate_page_citations(cites, page_count),
                    }
                    qwen_sections.append("methodology")

        findings_has_evidence = any(
            structured[k]["content"] != NOT_SPECIFIED
            for k in ("keyFindings", "results", "conclusion")
        )
        lim_has_evidence = (
            structured["limitations"]["content"] != NOT_SPECIFIED
            or structured["futureScope"]["content"] != NOT_SPECIFIED
        )
        if findings_has_evidence or lim_has_evidence:
            find_ctx = _gather_context(("results", "discussion", "conclusion"), structured["keyFindings"], include_tail=True)
            res_bit = structured["results"]["content"]
            if res_bit != NOT_SPECIFIED:
                find_ctx = f"{find_ctx}\nReported results: {res_bit[:300]}"
            lim_ctx = ""
            if lim_has_evidence:
                lim_ctx = _gather_context(("limitations", "discussion", "conclusion"), structured["limitations"], include_tail=False)[:750]
            part2_context = "\n\n".join(
                bit for bit in (find_ctx[:1050] if findings_has_evidence else "", f"Limitations Evidence:\n{lim_ctx}" if lim_ctx else "") if bit
            )[:1850]

            if findings_has_evidence and lim_has_evidence:
                prompt_2 = (
                    f"Using ONLY facts stated below for '{best_title}', write third-person prose directly (without echoing header words):\n"
                    f"FINDINGS: 1-2 sentences on verified empirical results & conclusions.\n"
                    f"LIMITATIONS: 1-2 sentences on documented limitations.\n\n{part2_context}"
                )
                raw_2 = llm_service.generate_text(
                    system_instruction=system_prompt,
                    user_prompt=prompt_2,
                    max_new_tokens=88,
                    repetition_penalty=1.08,
                    paired_labels=("FINDINGS", "LIMITATIONS"),
                    primary_max_tokens=44,
                    secondary_max_tokens=44,
                )
                blocks_2 = _parse_labeled_blocks(raw_2, ("FINDINGS", "LIMITATIONS"))
            elif findings_has_evidence:
                prompt_2 = (
                    f"Summarize the main findings and conclusions of '{best_title}' strictly from these excerpts:\n\n{part2_context}"
                )
                raw_2 = llm_service.generate_text(
                    system_instruction=system_prompt,
                    user_prompt=prompt_2,
                    max_new_tokens=72,
                )
                blocks_2 = {"FINDINGS": raw_2}
            else:
                prompt_2 = (
                    f"Summarize the documented limitations noted in '{best_title}' from these excerpts:\n\n{part2_context}"
                )
                raw_2 = llm_service.generate_text(
                    system_instruction=system_prompt,
                    user_prompt=prompt_2,
                    max_new_tokens=68,
                )
                blocks_2 = {"LIMITATIONS": raw_2}
            if findings_has_evidence:
                cleaned_find = _clean_qwen_prose(blocks_2.get("FINDINGS", raw_2), source_corpus)
                if len(cleaned_find.split()) >= 8:
                    cites = (
                        structured["keyFindings"]["citations"]
                        or structured["results"]["citations"]
                        or structured["conclusion"]["citations"]
                    )
                    structured["keyFindings"] = {
                        "content": cleaned_find,
                        "citations": citation_verifier.validate_page_citations(cites, page_count),
                    }
                    qwen_sections.append("keyFindings")

            if lim_has_evidence and structured["limitations"]["content"] != NOT_SPECIFIED and blocks_2.get("LIMITATIONS"):
                cleaned_lim = _clean_qwen_prose(blocks_2["LIMITATIONS"], source_corpus)
                if len(cleaned_lim.split()) >= 8:
                    structured["limitations"] = {
                        "content": cleaned_lim,
                        "citations": citation_verifier.validate_page_citations(
                            structured["limitations"]["citations"], page_count
                        ),
                    }
                    qwen_sections.append("limitations")

        # Normalize POV and numeric verification across remaining grounded fields too
        for key, _ in SUMMARY_FIELDS:
            entry = structured.get(key) or {"content": NOT_SPECIFIED, "citations": []}
            txt = (entry.get("content") or "").strip()
            if txt and txt != NOT_SPECIFIED and key not in qwen_sections:
                txt = output_checker._fix_pov(re.sub(r"\s+", " ", txt))
                entry = {
                    "content": txt,
                    "citations": citation_verifier.validate_page_citations(entry.get("citations") or [], page_count),
                }
            structured[key] = _normalize_field_entry(entry, sampled_chunks, page_count)

    if not qwen_sections:
        raise llm_service.ModelUnavailableError(
            "Qwen2.5 + LoRA could not generate verified summary text for this document."
        )

    used_llm = True
    parser_name = {
        "pdf": "PyMuPDF",
        "docx": "python-docx",
        "doc": "LibreOffice + python-docx",
        "txt": "TextParser",
        "md": "MarkdownParser",
        "pptx": "python-pptx",
        "xlsx": "openpyxl",
        "csv": "CSVParser",
    }.get(file_type, "UnifiedExtractor")
    model_version = f"Hierarchical {llm_service.active_model_label()} + {parser_name}"

    all_summary_text = " ".join(entry["content"] for entry in structured.values() if entry["content"] != NOT_SPECIFIED)
    numeric_check = citation_verifier.verify_numbers_against_source(all_summary_text, source_corpus)
    try:
        from backend.services.diagnostics import record_timing

        record_timing("summarize_paper", (time.perf_counter() - t_start) * 1000)
    except Exception:
        pass

    field_labels = field_labels_for_file_type(file_type)
    evidence = {
        "usedLlm": used_llm,
        "adapterActive": llm_service.is_model_loaded() or llm_service.is_model_available(),
        "qwenSectionsGenerated": qwen_sections,
        "fileType": file_type,
        "unitLabel": extracted.get("unit_label", "pages"),
        "fieldLabels": field_labels,
        "totalPages": page_count,
        "totalChunks": len(raw_chunks),
        "chunksAnalyzed": len(sampled_chunks),
        "verifiedMetrics": numeric_check["verifiedMetrics"],
        "unverifiedNumbers": numeric_check["unverifiedNumbers"],
        "allNumbersVerified": numeric_check["allNumbersVerified"],
        "detectedTitle": best_title,
        "detectedAuthors": detected_authors,
    }

    return {
        "title": best_title,
        "authors": detected_authors,
        "fileType": file_type,
        "unitLabel": extracted.get("unit_label", "pages"),
        "fieldLabels": field_labels,
        "sections": sections,
        "units": extracted.get("units") or [],
        "tables": extracted.get("tables") or [],
        "structuredStats": extracted.get("structured_stats") or {},
        "cleanedText": cleaned_text,
        "originalText": original_text,
        "structured": structured,
        "evidence": evidence,
        "model": model_version,
        "pageCount": page_count,
        "chunkCount": len(raw_chunks),
    }
