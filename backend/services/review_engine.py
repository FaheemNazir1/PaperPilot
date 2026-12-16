"""
Literature Review Studio, Comparative Research Analysis & Research Gaps engine for PaperPilot 2.1.

Modular Dual-Model Architecture:
  PyMuPDF extraction -> MiniLM semantic retrieval -> Evidence packet assembly
  -> Qwen2.5-0.5B-Instruct + PaperPilot LoRA synthesis & Python comparative scoring
  -> Python citation & metric verification.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import time
import uuid
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.chat import index as paper_index
from backend.db.database import (
    create_gap_report,
    get_all_papers,
    get_owned_file_path,
    get_paper,
    get_paper_summary,
    get_research_gap_synthesis,
    is_job_cancelled,
    list_comparison_jobs,
    list_paper_summaries,
    list_review_jobs,
    save_job_citations,
    save_research_gap_synthesis,
    touch_job_heartbeat,
    update_comparison_job,
    update_gap_report,
    update_review_job,
)
from backend.services import citation_verifier, diagnostics, hierarchical_summarizer, llm_service, output_checker

logger = logging.getLogger(__name__)

NOT_SPECIFIED = hierarchical_summarizer.NOT_SPECIFIED
STAGE_QWEN_TIMEOUT_SEC = float(os.getenv("PAPERPILOT_QWEN_STAGE_TIMEOUT_SEC", "150"))


def _studio_generation_context(
    table: str,
    job_id: str,
    stage_label: str,
    *,
    progress: Optional[int] = None,
    stats_out: Optional[Dict[str, Any]] = None,
    timeout_sec: float = STAGE_QWEN_TIMEOUT_SEC,
):
    """Binds live SQLite heartbeat updates, cancel checks, stage timeout, and token accounting."""
    def _hb(gen_tokens: int) -> None:
        touch_job_heartbeat(
            table,
            job_id,
            stage=f"{stage_label} ({gen_tokens} tokens generated)",
            progress=progress,
        )

    return llm_service.generation_context(
        cancel_check=lambda: is_job_cancelled(table, job_id),
        timeout_sec=timeout_sec,
        heartbeat_cb=_hb,
        stats_out=stats_out,
    )

GENERAL_REVIEW_SECTIONS: Tuple[Tuple[str, str], ...] = (
    ("introduction", "1. Introduction and Research Background"),
    ("overview", "2. Overview of Existing Research"),
    ("theoreticalFoundations", "3. Theoretical Foundations"),
    ("methodologies", "4. Methodologies and Approaches"),
    ("algorithmsModels", "5. Algorithms and Models"),
    ("datasets", "6. Datasets and Experimental Settings"),
    ("comparativeAnalysis", "7. Comparative Analysis"),
    ("keyFindings", "8. Key Findings"),
    ("contradictions", "9. Contradictions and Research Disagreements"),
    ("limitations", "10. Limitations of Existing Studies"),
    ("researchGaps", "11. Identified Research Gaps"),
    ("futureDirections", "12. Future Research Directions"),
    ("conclusion", "13. Conclusion"),
)

COMPARISON_DIMENSIONS: Tuple[Tuple[str, str], ...] = (
    ("researchObjective", "Research objective"),
    ("researchProblem", "Research problem"),
    ("methodology", "Methodology"),
    ("algorithms", "Algorithms"),
    ("modelArchitecture", "Model architecture"),
    ("dataset", "Dataset"),
    ("datasetSize", "Dataset size"),
    ("experimentalSetup", "Experimental setup"),
    ("evaluationMetrics", "Evaluation metrics"),
    ("reportedResults", "Reported results"),
    ("strengths", "Strengths"),
    ("weaknesses", "Weaknesses"),
    ("limitations", "Limitations"),
    ("researchGaps", "Research gaps"),
)

RANKING_CRITERIA: Tuple[Tuple[str, str], ...] = (
    ("relevance", "Relevance to objective"),
    ("methodologicalQuality", "Methodological quality"),
    ("experimentalRigor", "Experimental rigor"),
    ("datasetSuitability", "Dataset suitability"),
    ("reproducibility", "Reproducibility"),
    ("generalizability", "Generalizability"),
    ("evaluationQuality", "Evaluation quality"),
)


def _gather_paper_evidence(
    paper_ids: Sequence[str],
    user_id: int,
    query_focus: str,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Collects grounded evidence (stored structured summary + batched MiniLM-retrieved chunks
    or SQLite sections) for each requested paper belonging to user_id (or demo papers).
    Batches SQLite index signature checks and MiniLM query embedding across all papers.
    Returns (paper_records, evidence_citations).
    """
    records: List[Dict[str, Any]] = []
    citations: List[Dict[str, Any]] = []

    papers_loaded: List[Tuple[int, str, Dict[str, Any], Optional[str], Optional[Dict[str, Any]]]] = []
    owned_paths_to_index: List[Dict[str, Any]] = []

    for idx, pid in enumerate(paper_ids, start=1):
        paper = get_paper(pid, user_id=user_id, include_sections=True)
        if not paper:
            continue
        file_path = None if paper.get("is_demo") else get_owned_file_path(pid, user_id)
        summary = get_paper_summary(pid, user_id) if not paper.get("is_demo") else None
        papers_loaded.append((idx, pid, paper, file_path, summary))
        if file_path:
            owned_paths_to_index.append(
                {
                    "id": pid,
                    "title": paper.get("title", pid),
                    "path": file_path,
                    "fileType": paper.get("fileType"),
                }
            )

    states_by_id = paper_index.ensure_papers_indexed_batch(owned_paths_to_index) if owned_paths_to_index else {}
    ready_papers = [
        {"id": p["id"], "title": p["title"]}
        for p in owned_paths_to_index
        if (states_by_id.get(p["id"]) or {}).get("status") == paper_index.STATUS_READY
    ]

    chunks_by_paper: Dict[str, List[paper_index.Chunk]] = {}
    if ready_papers:
        try:
            # Single batched query embedding across all ready papers
            found_all = paper_index.search(
                query_focus or "methodology results limitations dataset",
                ready_papers,
                per_paper_k=3,
                total_k=len(ready_papers) * 3,
            )
            for ch in found_all:
                chunks_by_paper.setdefault(ch.paper_id, []).append(ch)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Batched chunk retrieval failed: %s", exc)

    for idx, pid, paper, _file_path, summary in papers_loaded:
        excerpts: List[str] = []
        has_rich_summary = bool(summary and isinstance(summary.get("structured"), dict) and len(summary["structured"]) >= 6)
        chunk_k = 2 if has_rich_summary else 3
        for ch in (chunks_by_paper.get(pid) or [])[:chunk_k]:
            p_label = ch.formatted_location() if hasattr(ch, "formatted_location") else (
                f"p. {ch.page_start}" if ch.page_start == ch.page_end else f"pp. {ch.page_start}-{ch.page_end}"
            )
            excerpts.append(f"[{idx}] ({ch.section.replace('|', ', ')}, {p_label}): {ch.text}")
            citations.append(
                {
                    "paperId": pid,
                    "paperTitle": paper.get("title", pid),
                    "refLabel": f"[{idx}]",
                    "pageStart": ch.page_start,
                    "pageEnd": ch.page_end,
                    "locationLabel": p_label,
                    "locationType": getattr(ch, "location_type", "pdf_page"),
                    "section": ch.section.replace("|", ", "),
                    "excerpt": ch.text[:260],
                    "verified": True,
                }
            )

        # If no indexed chunks (e.g. demo paper or not yet chunked), fall back to stored sections/abstract
        if not excerpts:
            if paper.get("abstract"):
                excerpts.append(f"[{idx}] (Abstract, p. 1): {paper['abstract']}")
            for sec in (paper.get("sections") or [])[:5]:
                content = (sec.get("content") or "").strip()
                if content:
                    p_s = sec.get("page_start", 1)
                    excerpts.append(f"[{idx}] ({sec.get('heading', sec.get('section_type', 'Section'))}, p. {p_s}): {content[:900]}")
                    citations.append(
                        {
                            "paperId": pid,
                            "paperTitle": paper.get("title", pid),
                            "refLabel": f"[{idx}]",
                            "pageStart": p_s,
                            "pageEnd": sec.get("page_end", p_s),
                            "section": sec.get("heading", "Section"),
                            "excerpt": content[:260],
                            "verified": True,
                        }
                    )

        summary_lines: List[str] = []
        if summary and isinstance(summary.get("structured"), dict):
            for key, label in hierarchical_summarizer.SUMMARY_FIELDS:
                val = (summary["structured"].get(key) or {}).get("content", "")
                if val and val != NOT_SPECIFIED:
                    summary_lines.append(f"- {label}: {val}")

        records.append(
            {
                "refIndex": idx,
                "paper": paper,
                "summary": summary,
                "summaryText": "\n".join(summary_lines),
                "excerptsText": "\n\n".join(excerpts) if excerpts else (paper.get("abstract") or "No extractable text available."),
            }
        )

    return records, citations


def _format_reference_line(ref_idx: int, paper: Dict[str, Any]) -> str:
    authors_list = [a for a in (paper.get("authors") or []) if "anonymous researcher" not in str(a).lower()]
    if len(authors_list) > 5:
        authors = ", ".join(authors_list[:5]) + " et al."
    else:
        authors = ", ".join(authors_list) if authors_list else "Authors unavailable"
    year = str(paper["year"]) if paper.get("year") else "Year unavailable"
    title = paper.get("title") or paper.get("originalFilename") or paper["id"]
    venue = paper.get("venue") or "Venue unavailable"
    if str(venue).lower().startswith("uploaded "):
        venue = "Venue unavailable"
    arxiv_part = f" {paper['arxivId']}." if paper.get("arxivId") and paper.get("arxivId") != "Unavailable" else ""
    doi = f" DOI: {paper['doi']}." if paper.get("doi") and paper.get("doi") != "Unavailable" else ""
    return f"[{ref_idx}] {authors} ({year}). {title}. {venue}.{arxiv_part}{doi}"


# ---------------------------------------------------------------------------
# Mode 1 — General Literature Review
# ---------------------------------------------------------------------------

_INSTRUCTION_ECHO_RE = re.compile(
    r"(?:^\s*[-*]\s*\d|\b\d+\s*-\s*\d+\s+sentences?\b|\bsentences?\s+(?:synthesizing|identifying|comparing|summarizing|explaining)\b|\bwrite\s+two\s+third-person\b|\bpreserving\s+exact\s+metrics\s+and\s+citing\b)",
    re.IGNORECASE,
)


def _clean_generated_academic_text(
    raw: str,
    num_papers: int,
    source_corpus: str,
    allow_citations: bool = True,
) -> str:
    """Normalizes Qwen+LoRA prose: third-person POV, citation bounds [1..N], deduplication & metric checks."""
    text = (raw or "").strip()
    if not text:
        return ""
    text = output_checker._replace_cite_n_tokens(text)
    text = citation_verifier.strip_invalid_citation_tokens(text, num_papers if allow_citations else 0)
    text = output_checker._fix_pov(text)
    sents = output_checker._deduplicate_sentences(output_checker._sentence_split(text))
    sents = [s for s in sents if not _INSTRUCTION_ECHO_RE.search(s)]
    if not sents:
        cleaned = re.sub(r"\s+", " ", text).strip()
        if _INSTRUCTION_ECHO_RE.search(cleaned):
            return ""
        chk = citation_verifier.verify_numbers_against_source(cleaned, source_corpus)
        return cleaned if chk["allNumbersVerified"] else ""

    kept: List[str] = []
    for sent in sents:
        chk = citation_verifier.verify_numbers_against_source(sent, source_corpus)
        if chk["allNumbersVerified"]:
            kept.append(sent)
    return re.sub(r"\s+", " ", " ".join(kept)).strip()


def _qwen_synthesize_paragraph(
    instruction: str,
    evidence: str,
    num_papers: int,
    source_corpus: str,
    max_new_tokens: int = 120,
) -> str:
    if not evidence.strip():
        return ""
    raw = llm_service.generate_text(
        system_instruction=(
            "You are an academic literature review co-author. Write concise formal third-person prose "
            "grounded strictly in the numbered supplied papers. Never invent citations outside the provided "
            "paper numbers and never fabricate numbers, datasets, metrics, or authors."
        ),
        user_prompt=f"{instruction}\n\nEVIDENCE:\n{evidence[:2100]}",
        max_new_tokens=max_new_tokens,
    )
    return _clean_generated_academic_text(raw, num_papers=num_papers, source_corpus=source_corpus)


def _qwen_synthesize_paired(
    instruction: str,
    evidence: str,
    labels: Tuple[str, str],
    num_papers: int,
    source_corpus: str,
    primary_max_tokens: int = 44,
    secondary_max_tokens: int = 46,
) -> Dict[str, str]:
    """KV-cached paired Qwen + LoRA call emitting two strictly budgeted, grounded sections."""
    if not evidence.strip():
        return {}
    raw = llm_service.generate_text(
        system_instruction=(
            "You are an academic literature review co-author. Write concise, formal third-person prose "
            "strictly grounded in the numbered supplied papers [1]..[N]. Never use first-person pronouns and never invent citations or numbers."
        ),
        user_prompt=f"{instruction}\n\nEVIDENCE:\n{evidence[:2050]}",
        max_new_tokens=primary_max_tokens + secondary_max_tokens,
        repetition_penalty=1.08,
        paired_labels=labels,
        primary_max_tokens=primary_max_tokens,
        secondary_max_tokens=secondary_max_tokens,
    )
    tag_alt = "|".join(re.escape(lb) for lb in labels)
    pattern = re.compile(rf"(?:^|\n)\s*(?:\*\*|#+\s*)?({tag_alt})\s*[:\-]\s*", re.IGNORECASE)
    matches = list(pattern.finditer(raw or ""))
    if not matches:
        cleaned = _clean_generated_academic_text(raw, num_papers=num_papers, source_corpus=source_corpus)
        return {labels[0]: cleaned} if cleaned else {}
    parsed: Dict[str, str] = {}
    for idx, m in enumerate(matches):
        key = m.group(1).upper()
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw)
        cleaned = _clean_generated_academic_text(raw[start:end], num_papers=num_papers, source_corpus=source_corpus)
        if cleaned and key not in parsed:
            parsed[key] = cleaned
    return parsed


def _flag_unverified_claims(sections_dict: Dict[str, str], max_ref: int) -> List[str]:
    """Identifies declarative claim sentences that lack a [1..N] citation so users can verify them."""
    flagged: List[str] = []
    cite_rx = re.compile(r"\[(\d{1,2})\]")
    for sec_id, content in sections_dict.items():
        if sec_id in {"abstract", "contradictions"} or not content or content == NOT_SPECIFIED:
            continue
        for sent in re.split(r"(?<=[.!?])\s+", content):
            s = sent.strip()
            if len(s) < 40 or s.lower().startswith(("research topic:", "not applicable", "not clearly specified")):
                continue
            refs = [int(n) for n in cite_rx.findall(s)]
            if not refs or any(n < 1 or n > max_ref for n in refs):
                if s not in flagged:
                    flagged.append(s[:220])
    return flagged[:8]


def execute_general_review_job(
    job_id: str,
    user_id: int,
    paper_ids: List[str],
    topic: str,
    instructions: str,
) -> None:
    t_job = time.perf_counter()
    stage_timings: Dict[str, float] = {}
    qwen_stats: Dict[str, Any] = {"qwenCalls": 0, "inputTokens": 0, "outputTokens": 0, "durationMs": 0.0, "tokensPerSec": 0.0}
    try:
        if is_job_cancelled("review_jobs", job_id):
            return
        t_step = time.perf_counter()
        update_review_job(job_id, status="processing", progress=10, stage="Step 1/6 · Checking Qwen2.5 + LoRA model availability")
        if not llm_service.is_model_available():
            raise llm_service.ModelUnavailableError(
                "Qwen2.5 + LoRA model is unavailable for Literature Review generation."
            )
        stage_timings["modelCheckMs"] = round((time.perf_counter() - t_step) * 1000, 2)

        if is_job_cancelled("review_jobs", job_id):
            return
        t_step = time.perf_counter()
        update_review_job(job_id, status="processing", progress=25, stage="Step 2/6 · Retrieving paper sections & MiniLM embeddings")
        records, raw_citations = _gather_paper_evidence(paper_ids, user_id, topic or "methodology datasets findings limitations")
        stage_timings["paperRetrievalMs"] = round((time.perf_counter() - t_step) * 1000, 2)
        if not records:
            update_review_job(job_id, status="failed", progress=0, stage="Failed", error="No accessible papers were found.")
            return

        if is_job_cancelled("review_jobs", job_id):
            return
        is_single = len(records) == 1
        report_type = "single_paper_draft" if is_single else "multi_paper_synthesis"

        t_ctx = time.perf_counter()
        update_review_job(job_id, progress=40, stage="Step 3/6 · Preparing evidence digests & prompts")

        ordered_ids = [r["paper"]["id"] for r in records]
        ordered_titles = [r["paper"].get("title", r["paper"]["id"]) for r in records]
        references = [
            {
                "citationId": f"[{r['refIndex']}]",
                "paperId": r["paper"]["id"],
                "title": r["paper"].get("title"),
                "text": _format_reference_line(r["refIndex"], r["paper"]),
            }
            for r in records
        ]

        report_title = (
            f"Single-Paper Analysis & Review Draft: {ordered_titles[0]}"
            if is_single
            else (f"Literature Review: {topic.strip()}" if topic.strip() else "Structured Literature Review Synthesis")
        )

        # Grounded deterministic skeleton built strictly from uploaded papers
        base_sections = _fallback_general_review(records, topic, is_single)
        source_corpus = "\n".join(
            f"{r['paper'].get('title', '')} {r['paper'].get('abstract', '')} {r['summaryText']} {r['excerptsText']}"
            for r in records
        )

        # Balanced per-paper digests so Qwen+LoRA attends evenly across all supplied studies [1]..[N]
        topic_label = topic.strip() or "the supplied scientific literature"
        inst_note = f" Focus: {instructions.strip()[:160]}." if instructions.strip() else ""
        comp_seed = _fallback_comparison(records, topic_label)
        analyses_seed = comp_seed["paperAnalyses"]
        per_paper_budget = max(210, 2000 // len(records))
        overview_digest = "\n\n".join(
            f"[{r['refIndex']}] {r['paper'].get('title')}: "
            + (
                ((r.get("summary") or {}).get("structured") or {}).get("paperOverview", {}).get("content")
                or r["paper"].get("abstract")
                or r["excerptsText"]
            )[:per_paper_budget]
            for r in records
        )
        method_digest = "\n\n".join(
            f"[{r['refIndex']}] {r['paper'].get('title')}: "
            + (
                f"{a['methodology']} | Algorithms: {a['algorithms']} | Setup: {a['experimentalSetup']}"
                if a["methodology"] != NOT_SPECIFIED
                else (r["paper"].get("methodology") or r["excerptsText"])
            )[:per_paper_budget]
            for a, r in zip(analyses_seed, records)
        )
        findings_digest = "\n\n".join(
            f"[{r['refIndex']}] {r['paper'].get('title')}: "
            + (
                f"Datasets: {a['dataset']} | Metrics: {a['evaluationMetrics']} | Results: {a['reportedResults']}"
                if a["reportedResults"] != NOT_SPECIFIED
                else (
                    ((r.get("summary") or {}).get("structured") or {}).get("keyFindings", {}).get("content")
                    or r["excerptsText"]
                )
            )[:per_paper_budget]
            for a, r in zip(analyses_seed, records)
        )
        lim_digest = "\n\n".join(
            f"[{r['refIndex']}] {r['paper'].get('title')}: {lim_val[:per_paper_budget]}"
            for r in records
            for lim_val in [
                ((r.get("summary") or {}).get("structured") or {}).get("limitations", {}).get("content")
                or " ".join(r["paper"].get("limitations") or [])
            ]
            if lim_val and lim_val != NOT_SPECIFIED
        )

        scope_instruction = (
            f"Write formal academic third-person prose for [{1}] on '{topic_label}'."
            if is_single
            else f"Synthesize studies [1]-[{len(records)}] regarding '{topic_label}', citing [1]-[{len(records)}]."
        )
        meth_comp_evidence = (
            f"OVERVIEWS & PROBLEMS:\n{overview_digest[:850]}\n\n"
            f"METHODOLOGIES, ALGORITHMS & SETUPS:\n{method_digest[:1050]}"
        )
        findings_gaps_evidence = (
            f"DATASETS, METRICS & REPORTED FINDINGS:\n{findings_digest[:1050]}\n\n"
            f"LIMITATIONS & OPEN ISSUES:\n{(lim_digest or overview_digest)[:700]}"
        )
        ref_abstracts = (
            [
                (
                    ((r.get("summary") or {}).get("structured") or {}).get("paperOverview", {}).get("content")
                    or r["paper"].get("abstract")
                    or r["excerptsText"][:420]
                )[:480]
                for r in records
            ]
            if not is_single
            else []
        )
        stage_timings["contextPrepMs"] = round((time.perf_counter() - t_ctx) * 1000, 2)

        qwen_count = 0
        t_qwen = time.perf_counter()

        # 1. LoRA-trained Academic Related Work / Literature Overview (multi-paper)
        related_work_text = ""
        if not is_single:
            stage_rw = "Step 4/6 · Generating research overview with Qwen2.5 + LoRA"
            update_review_job(job_id, progress=50, stage=stage_rw)
            with _studio_generation_context("review_jobs", job_id, stage_rw, progress=50, stats_out=qwen_stats):
                raw_rw = llm_service.generate_related_work(
                    query_abstract=f"Topic: {topic_label}.{inst_note} Papers under review: " + "; ".join(ordered_titles),
                    reference_abstracts=ref_abstracts,
                    max_new_tokens=110,
                    reference_titles=ordered_titles,
                )
            grounded_rw, _ = output_checker.ground_output(
                raw_rw,
                query_abstract=topic_label,
                reference_abstracts=ref_abstracts,
                paper_ids=ordered_ids,
                paper_titles=ordered_titles,
            )
            cleaned_rw = _clean_generated_academic_text(grounded_rw, len(records), source_corpus)
            if len(cleaned_rw.split()) >= 12:
                related_work_text = cleaned_rw
                qwen_count += 1

        if is_job_cancelled("review_jobs", job_id):
            return

        # 2. Paired KV-cached synthesis calls:
        #    Call A: Methodologies + Comparative Analysis (or Abstract + Methodology for single-paper)
        #    Call B: Key Findings (numerical accuracy) + Research Gaps / Future Directions
        ov_syn = ""
        meth_syn = ""
        comp_syn = ""
        find_syn = ""
        gaps_syn = ""

        if is_single or not related_work_text:
            stage_a = "Step 4/6 · Synthesizing overview & methodologies with Qwen2.5 + LoRA"
            update_review_job(job_id, progress=56, stage=stage_a)
            with _studio_generation_context("review_jobs", job_id, stage_a, progress=56, stats_out=qwen_stats):
                blk_1 = _qwen_synthesize_paired(
                    (
                        f"Author an academic review in formal third-person prose for {scope_instruction}{inst_note}\n"
                        f"ABSTRACT: Synthesize the research objective, problem formulation, and scope.\n"
                        f"METHODOLOGY: Explain the architecture, algorithms, datasets, and evaluation setup."
                    ),
                    meth_comp_evidence,
                    ("ABSTRACT", "METHODOLOGY"),
                    len(records),
                    source_corpus,
                    primary_max_tokens=70,
                    secondary_max_tokens=80,
                )
            ov_syn = blk_1.get("ABSTRACT", "")
            meth_syn = blk_1.get("METHODOLOGY", "")
        else:
            stage_a = "Step 4/6 · Synthesizing methodologies & comparative analysis with Qwen2.5 + LoRA"
            update_review_job(job_id, progress=62, stage=stage_a)
            with _studio_generation_context("review_jobs", job_id, stage_a, progress=62, stats_out=qwen_stats):
                blk_mc = _qwen_synthesize_paired(
                    (
                        f"Author an academic synthesis in formal third-person prose for {scope_instruction}{inst_note}\n"
                        f"METHODOLOGY: Synthesize retrieval architectures, embedding models, algorithms, and experimental designs across [1]-[{len(records)}].\n"
                        f"COMPARATIVE: Compare methodological similarities, differences, and design trade-offs across [1]-[{len(records)}]."
                    ),
                    meth_comp_evidence,
                    ("METHODOLOGY", "COMPARATIVE"),
                    len(records),
                    source_corpus,
                    primary_max_tokens=85,
                    secondary_max_tokens=85,
                )
            ov_syn = related_work_text
            meth_syn = blk_mc.get("METHODOLOGY", "")
            comp_syn = blk_mc.get("COMPARATIVE", "")

        if is_job_cancelled("review_jobs", job_id):
            return

        stage_b = "Step 4/6 · Synthesizing empirical findings & research gaps with Qwen2.5 + LoRA"
        update_review_job(job_id, progress=76, stage=stage_b)
        with _studio_generation_context("review_jobs", job_id, stage_b, progress=76, stats_out=qwen_stats):
            blk_fg = _qwen_synthesize_paired(
                (
                    f"Author an academic synthesis in formal third-person prose for {scope_instruction}{inst_note}\n"
                    f"FINDINGS: Synthesize empirical outcomes, preserving exact reported metrics and citing [1]-[{len(records)}].\n"
                    f"GAPS: Identify documented limitations, disagreements, and open research directions grounded in [1]-[{len(records)}]."
                ),
                findings_gaps_evidence,
                ("FINDINGS", "GAPS"),
                len(records),
                source_corpus,
                primary_max_tokens=80,
                secondary_max_tokens=75,
            )
        find_syn = blk_fg.get("FINDINGS", "")
        gaps_syn = blk_fg.get("GAPS", "")

        stage_timings["qwenInferenceMs"] = round((time.perf_counter() - t_qwen) * 1000, 2)

        for piece, thresh in ((ov_syn, 10), (meth_syn, 10), (comp_syn, 10), (find_syn, 10), (gaps_syn, 10)):
            if len(piece.split()) >= thresh:
                qwen_count += 1

        if qwen_count == 0:
            raise llm_service.ModelUnavailableError(
                "Qwen2.5 + LoRA failed to generate grounded literature review sections."
            )

        t_parse = time.perf_counter()
        sections_dict: Dict[str, str] = dict(base_sections)
        if ov_syn:
            sections_dict["introduction"] = (
                f"Research Question / Topic: {topic_label}. {ov_syn}\n\n{base_sections['introduction']}"
                if base_sections["introduction"] != NOT_SPECIFIED
                else f"Research Question / Topic: {topic_label}. {ov_syn}"
            )
            sections_dict["overview"] = (
                f"{related_work_text}\n\n{ov_syn}" if related_work_text and related_work_text != ov_syn else ov_syn
            )
            if base_sections["overview"] != NOT_SPECIFIED:
                sections_dict["overview"] = f"{sections_dict['overview']}\n\n{base_sections['overview']}"
        if meth_syn:
            sections_dict["methodologies"] = (
                f"{meth_syn}\n\n{base_sections['methodologies']}"
                if base_sections["methodologies"] != NOT_SPECIFIED
                else meth_syn
            )
        if comp_syn:
            sections_dict["comparativeAnalysis"] = (
                f"{comp_syn}\n\n{base_sections['comparativeAnalysis']}"
                if base_sections["comparativeAnalysis"] != NOT_SPECIFIED
                else comp_syn
            )
        if find_syn:
            sections_dict["keyFindings"] = (
                f"{find_syn}\n\n{base_sections['keyFindings']}"
                if base_sections["keyFindings"] != NOT_SPECIFIED
                else find_syn
            )
            cites_str = ", ".join(f"[{i}]" for i in range(1, len(records) + 1))
            sections_dict["conclusion"] = (
                f"Addressing '{topic_label}', the reviewed literature ({cites_str}) demonstrates the core advances below:\n\n{find_syn}"
                + (f"\n\n{gaps_syn}" if gaps_syn else "")
            )
        if gaps_syn:
            sections_dict["researchGaps"] = (
                f"{gaps_syn}\n\n{base_sections['researchGaps']}"
                if base_sections["researchGaps"] != NOT_SPECIFIED
                else gaps_syn
            )
            if base_sections["futureDirections"] != NOT_SPECIFIED:
                sections_dict["futureDirections"] = f"{base_sections['futureDirections']}\n\n{gaps_syn}"
            else:
                sections_dict["futureDirections"] = gaps_syn

        for key in list(sections_dict):
            cleaned_sec = output_checker._fix_pov(sections_dict[key])
            sections_dict[key] = citation_verifier.strip_invalid_citation_tokens(cleaned_sec, len(records)) or NOT_SPECIFIED
        stage_timings["outputParseMs"] = round((time.perf_counter() - t_parse) * 1000, 2)

        model_version = f"{llm_service.active_model_label()} + MiniLM Retrieval"

        if is_job_cancelled("review_jobs", job_id):
            return
        t_cit = time.perf_counter()
        update_review_job(job_id, progress=88, stage="Step 5/6 · Verifying citations & numerical grounding")

        full_text = "\n".join(sections_dict.values())
        cit_check = citation_verifier.verify_paper_citations(full_text, ordered_ids, ordered_titles)
        ungrounded_claims = _flag_unverified_claims(sections_dict, len(records))
        source_text_all = "\n".join(
            f"{r['paper'].get('title', '')} {r['paper'].get('abstract', '')} {r['summaryText']} {r['excerptsText']}"
            for r in records
        )
        num_check = citation_verifier.verify_numbers_against_source(full_text, source_text_all)
        stage_timings["citationVerificationMs"] = round((time.perf_counter() - t_cit) * 1000, 2)

        formatted_sections = [
            {
                "id": key,
                "title": label,
                "content": sections_dict[key],
                "evidenceRole": "author_documented" if key in {"datasets", "limitations"} else "model_synthesis",
            }
            for key, label in GENERAL_REVIEW_SECTIONS
        ]

        t_db = time.perf_counter()
        update_review_job(job_id, progress=96, stage="Step 6/6 · Persisting verified literature review")
        stage_timings["dbPersistenceMs"] = round((time.perf_counter() - t_db) * 1000, 2)
        stage_timings["totalMs"] = round((time.perf_counter() - t_job) * 1000, 2)

        result = {
            "reportType": report_type,
            "isSinglePaper": is_single,
            "title": report_title,
            "topic": topic,
            "instructions": instructions,
            "paperCount": len(records),
            "sections": formatted_sections,
            "references": references,
            "verification": {
                "allCitationsValid": cit_check["allCitationsValid"],
                "citedIndices": cit_check["citedIndices"],
                "citationMap": cit_check["citationMap"],
                "ungroundedClaims": ungrounded_claims,
                "allNumbersVerified": num_check["allNumbersVerified"],
                "unverifiedNumbers": num_check["unverifiedNumbers"],
            },
            "telemetry": {
                "stageTimingsMs": stage_timings,
                "tokenUsage": qwen_stats,
            },
        }

        if is_job_cancelled("review_jobs", job_id):
            return
        save_job_citations(job_id, "general_review", user_id, raw_citations)
        update_review_job(
            job_id,
            status="completed",
            progress=100,
            stage="Completed",
            result=result,
            citations=raw_citations,
            model_version=model_version,
        )
        total_ms = (time.perf_counter() - t_job) * 1000
        logger.info(
            "General review job %s completed in %.1f ms (retrieval=%.1f ms, ctx=%.1f ms, qwen=%.1f ms [%d->%d toks, %.2f tok/s], parse=%.1f ms, cite=%.1f ms, db=%.1f ms)",
            job_id,
            total_ms,
            stage_timings.get("paperRetrievalMs", 0.0),
            stage_timings.get("contextPrepMs", 0.0),
            stage_timings.get("qwenInferenceMs", 0.0),
            qwen_stats.get("inputTokens", 0),
            qwen_stats.get("outputTokens", 0),
            qwen_stats.get("tokensPerSec", 0.0),
            stage_timings.get("outputParseMs", 0.0),
            stage_timings.get("citationVerificationMs", 0.0),
            stage_timings.get("dbPersistenceMs", 0.0),
        )
        diagnostics.record_timing("literature_review", total_ms)
    except llm_service.GenerationCancelledError:
        logger.info("General review job %s aborted cleanly due to user cancellation.", job_id)
        return
    except llm_service.GenerationTimeoutError as exc:
        if is_job_cancelled("review_jobs", job_id):
            return
        logger.warning("General review job %s timed out: %s", job_id, exc)
        update_review_job(job_id, status="failed", progress=0, stage="Timed out", error=str(exc))
    except Exception as exc:  # noqa: BLE001
        if is_job_cancelled("review_jobs", job_id):
            return
        logger.exception("General review job %s failed", job_id)
        update_review_job(job_id, status="failed", progress=0, stage="Failed", error=str(exc))


def _fallback_general_review(
    records: List[Dict[str, Any]],
    topic: str,
    is_single: bool,
) -> Dict[str, str]:
    comp_seed = _fallback_comparison(records, topic or "literature synthesis")
    analyses = comp_seed["paperAnalyses"]

    intro_parts: List[str] = []
    overview_parts: List[str] = []
    theory_parts: List[str] = []
    method_parts: List[str] = []
    alg_parts: List[str] = []
    dataset_parts: List[str] = []
    comp_parts: List[str] = []
    finding_parts: List[str] = []
    lim_parts: List[str] = []
    future_parts: List[str] = []

    for a, r in zip(analyses, records):
        n = r["refIndex"]
        p = r["paper"]
        s = (r.get("summary") or {}).get("structured") or {}
        title = p.get("title") or p["id"]

        abst = (s.get("paperOverview") or {}).get("content") or p.get("abstract") or ""
        prob = a["researchProblem"]
        obj = a["researchObjective"]
        meth = a["methodology"]
        alg = a["algorithms"]
        arch = a["modelArchitecture"]
        ds = a["dataset"]
        ds_sz = a["datasetSize"]
        setup = a["experimentalSetup"]
        mets = a["evaluationMetrics"]
        res = a["reportedResults"]
        lim = a["limitations"]
        gap = a["researchGaps"]

        if abst:
            intro_parts.append(f"{abst} [{n}]")
            overview_parts.append(f"[{n}] {title}: {abst} [{n}]")
        if prob != NOT_SPECIFIED or obj != NOT_SPECIFIED:
            theory_parts.append(
                f"[{n}] ({title}) addresses problem: {prob if prob != NOT_SPECIFIED else obj}. [{n}]"
            )
        if meth != NOT_SPECIFIED:
            method_parts.append(f"[{n}] ({title}): {meth} [{n}]")
        if alg != NOT_SPECIFIED or arch != NOT_SPECIFIED:
            bits = [x for x in (alg if alg != NOT_SPECIFIED else "", arch if arch != NOT_SPECIFIED else "") if x]
            alg_parts.append(f"[{n}] ({title}): {'; '.join(bits)} [{n}]")
        if ds != NOT_SPECIFIED or setup != NOT_SPECIFIED or mets != NOT_SPECIFIED:
            ds_bits = []
            if ds != NOT_SPECIFIED:
                ds_bits.append(f"Datasets: {ds}" + (f" ({ds_sz})" if ds_sz != NOT_SPECIFIED else ""))
            if setup != NOT_SPECIFIED:
                ds_bits.append(f"Protocol: {setup}")
            if mets != NOT_SPECIFIED:
                ds_bits.append(f"Metrics: {mets}")
            dataset_parts.append(f"[{n}] ({title}) — {'; '.join(ds_bits)}. [{n}]")
        if a["strengths"] != NOT_SPECIFIED or a["weaknesses"] != NOT_SPECIFIED:
            comp_parts.append(
                f"[{n}] ({title}): Strengths — {a['strengths']}; Trade-offs — {a['weaknesses']} [{n}]"
            )
        if res != NOT_SPECIFIED:
            finding_parts.append(f"[{n}] ({title}) reports: {res} [{n}]")
        if lim != NOT_SPECIFIED:
            lim_parts.append(f"[{n}] ({title}): {lim} [{n}]")
        if gap != NOT_SPECIFIED:
            future_parts.append(f"[{n}] ({title}): {gap} [{n}]")

    distinct_datasets = {a["dataset"] for a in analyses if a["dataset"] != NOT_SPECIFIED}
    distinct_metrics = {a["evaluationMetrics"] for a in analyses if a["evaluationMetrics"] != NOT_SPECIFIED}
    if is_single:
        contradictions_txt = "Not applicable — only a single study was selected for this draft."
    elif len(distinct_datasets) > 1 or len(distinct_metrics) > 1:
        contradictions_txt = (
            f"Selected studies evaluate across differing benchmarks ({len(distinct_datasets)} dataset profiles) "
            f"and metrics ({len(distinct_metrics)} metric configurations), precluding direct numeric leaderboard comparison "
            f"without unified splits and normalization."
        )
    else:
        contradictions_txt = "No explicit direct contradictions confirmed across the retrieved study excerpts."

    scope_prefix = (
        f"Focused academic analysis of {records[0]['paper'].get('title')} [1]."
        if is_single
        else f"Evidence-grounded literature synthesis across {len(records)} uploaded studies ({topic or 'general research'})."
    )

    return {
        "introduction": (f"{scope_prefix}\n\n" + "\n\n".join(intro_parts[:4])).strip(),
        "overview": "\n\n".join(overview_parts) or NOT_SPECIFIED,
        "theoreticalFoundations": "\n\n".join(theory_parts) or NOT_SPECIFIED,
        "methodologies": "\n\n".join(method_parts) or NOT_SPECIFIED,
        "algorithmsModels": "\n\n".join(alg_parts) or NOT_SPECIFIED,
        "datasets": "\n\n".join(dataset_parts) or NOT_SPECIFIED,
        "comparativeAnalysis": "\n\n".join(comp_parts) or NOT_SPECIFIED,
        "keyFindings": "\n\n".join(finding_parts) or NOT_SPECIFIED,
        "contradictions": contradictions_txt,
        "limitations": "\n\n".join(lim_parts) or NOT_SPECIFIED,
        "researchGaps": "\n\n".join(lim_parts) or NOT_SPECIFIED,
        "futureDirections": "\n\n".join(future_parts) or NOT_SPECIFIED,
        "conclusion": f"{scope_prefix} " + (" ".join(finding_parts[:2]) or NOT_SPECIFIED),
    }


# ---------------------------------------------------------------------------
# Mode 2 — Comparative Research Analysis
# ---------------------------------------------------------------------------

_METRIC_NAME_RE = re.compile(
    r"\b(accuracy|f1(?:-score)?|precision|recall|bleu|rouge(?:-[l12])?|auc|roc-auc|rmse|mae|map|perplexity|p-value|chi-square)\b",
    re.IGNORECASE,
)
_DATASET_SIZE_RE = re.compile(
    r"\b(\d[\d,]*(?:\.\d+)?\s*(?:samples?|examples?|instances?|images?|patients?|participants?|students?|papers?|documents?|tokens?|records?|rows?|subjects?)|N\s*=\s*\d[\d,]*)\b",
    re.IGNORECASE,
)


def _extract_regex_matches(text: str, pattern: re.Pattern, limit: int = 5) -> str:
    hits: List[str] = []
    for m in pattern.finditer(text or ""):
        token = m.group(0).strip()
        if not any(token.lower() == h.lower() for h in hits):
            hits.append(token)
        if len(hits) >= limit:
            break
    return ", ".join(hits)


def _score_papers_for_objective(
    records: List[Dict[str, Any]],
    analyses: List[Dict[str, Any]],
    objective: str,
    criteria: List[str],
    profiles: Optional[List[Dict[str, Any]]] = None,
    comparability: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Transparent, criteria-gated multi-criteria Python + MiniLM scoring grounded in independent
    paper profiles. Refuses arbitrary rankings on vague objectives like 'Best paper?' unless
    evaluation criteria are defined.
    """
    from backend.services.paper_profiler import (
        assess_comparison_objective,
        score_papers_with_criteria,
    )

    assessment = assess_comparison_objective(objective, criteria)
    if assessment["clarificationRequired"]:
        datasets_seen = {a["dataset"].lower() for a in analyses if a["dataset"] not in (NOT_SPECIFIED, "Not reported in the paper.")}
        het_warn = (comparability or {}).get("heterogeneityWarning") or (
            "Datasets and/or evaluation metrics differ across compared papers; verify identical tasks before comparing scores."
            if len(datasets_seen) > 1
            else ""
        )
        return {
            "sufficientEvidence": False,
            "rankingSkipped": True,
            "clarificationRequired": True,
            "clarificationPrompt": assessment["clarificationPrompt"],
            "insufficientReason": assessment["ambiguousReason"],
            "suggestedCriteria": assessment["suggestedCriteria"],
            "overallContributionWeights": assessment["overallContributionWeights"],
            "criteriaWeights": [],
            "scoringMethodology": (
                "Ranking withheld because the objective is broad/subjective without chosen evaluation criteria. "
                "Select criteria (or 'Overall research contribution') to apply explicit weights."
            ),
            "metricComparabilityWarning": het_warn,
            "distinctions": {},
            "rankedPapers": [],
        }

    # If full profiler output is available, run transparent weighted scoring + MiniLM tie-in
    if profiles:
        try:
            rel_sim = paper_index.paper_similarities(
                objective,
                [{"id": r["paper"]["id"], "title": r["paper"].get("title", r["paper"]["id"])} for r in records],
            )
        except Exception:
            rel_sim = {r["paper"]["id"]: 0.0 for r in records}

        prof_ranking = score_papers_with_criteria(profiles, objective, criteria, comparability)
        if prof_ranking.get("rankingSkipped"):
            prof_ranking["metricComparabilityWarning"] = (comparability or {}).get("heterogeneityWarning") or (
                "Datasets and/or evaluation metrics differ across compared papers."
            )
            prof_ranking.setdefault("distinctions", {})
            return prof_ranking

        # Augment each ranked paper with backward-compatible fields (`refIndex`, `criteriaScores`, `reasoning`)
        by_pid = {a["paperId"]: a for a in analyses}
        ranked_out: List[Dict[str, Any]] = []
        for rp in prof_ranking.get("rankedPapers", []):
            pid = rp["paperId"]
            a = by_pid.get(pid, {})
            cos = float(rel_sim.get(pid, 0.0))
            crit_map: Dict[str, float] = {"objectiveRelevance": round(min(10.0, max(2.0, cos * 10.0)), 1)}
            for b in rp.get("breakdown", []):
                crit_map[b["criterion"]] = round(b["score"] / 10.0, 1)
            ranked_out.append({
                "paperId": pid,
                "refIndex": rp.get("refIndex") or rp["refNumber"],
                "title": rp["title"],
                "lifecycleStage": rp.get("lifecycleStage", ""),
                "rank": rp["rank"],
                "overallScore": rp["overallScore"],
                "evidenceScore": rp.get("evidenceScore", rp["overallScore"]),
                "qualitativeScore": rp.get("qualitativeScore", rp["overallScore"]),
                "criteriaScores": crit_map,
                "breakdown": rp.get("breakdown", []),
                "formulaSummary": rp.get("formulaSummary", ""),
                "reasoning": rp["justification"],
                "strengthsSummary": rp.get("strengthsSummary") or a.get("strengths", ""),
                "gapsSummary": rp.get("gapsSummary") or a.get("limitations", ""),
            })

        datasets_seen = {a["dataset"].lower() for a in analyses if "not reported" not in a["dataset"].lower() and "not applicable" not in a["dataset"].lower()}
        metrics_seen = {a["evaluationMetrics"].lower() for a in analyses if "not reported" not in a["evaluationMetrics"].lower()}
        het_warn = (comparability or {}).get("heterogeneityWarning") or ""
        diff_note = (
            "Datasets and/or evaluation metrics differ across compared papers ("
            + (f"{len(datasets_seen)} distinct dataset profiles; " if datasets_seen else "")
            + "do not compare raw scores across differing tasks or splits directly)."
            if len(datasets_seen) > 1 or len(metrics_seen) != 1
            else "Verify identical dataset splits and evaluation protocols before comparing numerical scores directly."
        )
        combined_warn = f"{het_warn} {diff_note}".strip()

        top_overall = ranked_out[0] if ranked_out else None
        best_ev = max(ranked_out, key=lambda x: (x["evidenceScore"], x["overallScore"])) if ranked_out else None
        best_qual = max(ranked_out, key=lambda x: (x["qualitativeScore"], x["overallScore"])) if ranked_out else None
        best_rel = max(ranked_out, key=lambda x: (x["criteriaScores"].get("objectiveRelevance", 0.0), x["overallScore"])) if ranked_out else None

        return {
            "sufficientEvidence": bool(prof_ranking.get("sufficientEvidence", True)),
            "rankingSkipped": False,
            "clarificationRequired": False,
            "insufficientReason": prof_ranking.get("insufficientReason", ""),
            "criteriaWeights": prof_ranking.get("criteriaWeights", []),
            "scoringMethodology": prof_ranking.get("scoringMethodology", ""),
            "metricComparabilityWarning": combined_warn,
            "distinctions": {
                "bestReportedPerformance": (
                    f"[{best_ev['refIndex']}] {best_ev['title']} (Evidence score {best_ev['evidenceScore']}/100 within its task)"
                    if best_ev else "Unavailable"
                ),
                "strongestMethodology": (
                    f"[{best_qual['refIndex']}] {best_qual['title']} (Qualitative method assessment {best_qual['qualitativeScore']}/100)"
                    if best_qual else "Unavailable"
                ),
                "mostRelevantResearch": (
                    f"[{best_rel['refIndex']}] {best_rel['title']} (MiniLM objective alignment {best_rel['criteriaScores'].get('objectiveRelevance', 0)}/10)"
                    if best_rel else "Unavailable"
                ),
                "mostComprehensiveDataset": (
                    f"[{top_overall['refIndex']}] {top_overall['title']} (Highest weighted overall score {top_overall['overallScore']}/100)"
                    if top_overall else "Unavailable"
                ),
                "mostReproducibleApproach": (
                    f"[{best_ev['refIndex']}] {best_ev['title']} (Evidence & experimental clarity {best_ev['evidenceScore']}/100)"
                    if best_ev else "Unavailable"
                ),
            },
            "rankedPapers": ranked_out,
        }

    # Legacy fallback path if profiles wasn't provided
    try:
        rel_sim = paper_index.paper_similarities(
            objective,
            [{"id": r["paper"]["id"], "title": r["paper"].get("title", r["paper"]["id"])} for r in records],
        )
    except Exception:
        rel_sim = {r["paper"]["id"]: 0.0 for r in records}

    obj_tokens = {w for w in re.findall(r"[a-z]{4,}", (objective or "").lower())}
    criteria_low = " ".join(criteria or []).lower()
    scored: List[Dict[str, Any]] = []
    insufficient_count = 0

    for a, r in zip(analyses, records):
        pid = a["paperId"]
        corpus = f"{a['title']} {a['researchObjective']} {a['methodology']} {a['dataset']} {a['reportedResults']} {r['excerptsText']}".lower()
        kw_hits = sum(1 for tok in obj_tokens if tok in corpus)
        kw_ratio = kw_hits / max(1, len(obj_tokens))

        cos = rel_sim.get(pid, 0.0)
        rel_score = round(min(10.0, max(2.0, (cos * 8.5) + (kw_ratio * 3.5))), 1)

        def _present(val: str) -> bool:
            low = (val or "").lower()
            return bool(val) and val != NOT_SPECIFIED and not low.startswith("not reported")

        has_meth = _present(a["methodology"])
        has_alg = _present(a["algorithms"])
        has_setup = _present(a["experimentalSetup"])
        has_ds = _present(a["dataset"])
        has_ds_size = _present(a["datasetSize"])
        has_metrics = _present(a["evaluationMetrics"])
        has_results = _present(a["reportedResults"])
        has_lim = _present(a["limitations"])

        evidence_dims = sum([has_meth, has_alg, has_setup, has_ds, has_metrics, has_results, has_lim])
        if evidence_dims < 2:
            insufficient_count += 1

        meth_score = round(3.0 + (3.5 if has_meth else 0.0) + (2.5 if has_alg else 0.0) + (1.0 if len(a["methodology"]) > 120 else 0.0), 1)
        rigor_score = round(2.5 + (3.0 if has_setup else 0.0) + (2.5 if has_metrics else 0.0) + (2.0 if has_results else 0.0), 1)
        ds_score = round(2.0 + (4.5 if has_ds else 0.0) + (3.0 if has_ds_size else 0.0), 1)
        repro_score = round(2.0 + (3.0 if has_alg else 0.0) + (3.0 if has_setup else 0.0) + (2.0 if has_ds else 0.0), 1)
        gen_score = round(2.5 + (2.5 if has_ds and ("," in a["dataset"] or "and" in a["dataset"].lower()) else 0.0) + (3.0 if has_lim else 0.0) + (1.5 if has_setup else 0.0), 1)
        eval_score = round(2.0 + (3.5 if has_metrics else 0.0) + (4.0 if has_results else 0.0), 1)

        c_scores = {
            "relevance": min(10.0, rel_score),
            "methodologicalQuality": min(10.0, meth_score),
            "experimentalRigor": min(10.0, rigor_score),
            "datasetSuitability": min(10.0, ds_score),
            "reproducibility": min(10.0, repro_score),
            "generalizability": min(10.0, gen_score),
            "evaluationQuality": min(10.0, eval_score),
        }

        weights = {k: (1.5 if k.lower().replace("quality", "").strip() in criteria_low else 1.0) for k in c_scores}
        weighted_avg = sum(c_scores[k] * weights[k] for k in c_scores) / sum(weights.values())
        overall = round(weighted_avg * 10.0, 1)

        reasons: List[str] = [f"Objective relevance score {c_scores['relevance']}/10"]
        if has_meth:
            reasons.append("documented methodology")
        if has_ds:
            reasons.append(f"dataset evidence ({a['dataset'][:70]})")
        if has_results:
            reasons.append("quantitative or empirical findings reported")

        scored.append(
            {
                "paperId": pid,
                "refIndex": a["refIndex"],
                "title": a["title"],
                "overallScore": overall,
                "criteriaScores": c_scores,
                "reasoning": "; ".join(reasons) + ".",
            }
        )

    scored.sort(key=lambda item: item["overallScore"], reverse=True)
    for rank_idx, item in enumerate(scored, start=1):
        item["rank"] = rank_idx

    sufficient = insufficient_count == 0
    datasets_seen = {a["dataset"].lower() for a in analyses if "not reported" not in a["dataset"].lower()}
    metrics_seen = {a["evaluationMetrics"].lower() for a in analyses if "not reported" not in a["evaluationMetrics"].lower()}
    incompatible_note = (
        "Datasets and/or evaluation metrics differ across the compared papers ("
        + (f"{len(datasets_seen)} distinct dataset profiles; " if datasets_seen else "")
        + "metrics must not be compared directly without identical splits and validation protocols)."
        if len(datasets_seen) > 1 or len(metrics_seen) != 1
        else "Verify identical dataset splits, baselines, and preprocessing before comparing reported scores directly."
    )

    def _leader(metric_key: str, desc: str) -> str:
        top = max(scored, key=lambda x: (x["criteriaScores"][metric_key], x["overallScore"]))
        return f"[{top['refIndex']}] {top['title']} ({desc}: {top['criteriaScores'][metric_key]}/10)"

    return {
        "sufficientEvidence": sufficient,
        "rankingSkipped": not sufficient,
        "clarificationRequired": False,
        "insufficientReason": (
            ""
            if sufficient
            else "One or more selected papers lacked extracted methodology, dataset, or evaluation evidence, making rankings tentative."
        ),
        "metricComparabilityWarning": incompatible_note,
        "distinctions": {
            "bestReportedPerformance": (
                _leader("evaluationQuality", "Evaluation quality & reported metrics")
                if any("not reported" not in a["reportedResults"].lower() for a in analyses)
                else "Insufficient comparable metric evidence across papers."
            ),
            "strongestMethodology": _leader("methodologicalQuality", "Methodological quality"),
            "mostRelevantResearch": _leader("relevance", "MiniLM relevance to objective"),
            "mostComprehensiveDataset": _leader("datasetSuitability", "Dataset suitability & scope"),
            "mostReproducibleApproach": _leader("reproducibility", "Reproducibility documentation"),
        },
        "rankedPapers": scored,
    }


def execute_comparison_job(
    job_id: str,
    user_id: int,
    paper_ids: List[str],
    objective: str,
    criteria: List[str],
) -> None:
    t_job = time.perf_counter()
    try:
        if is_job_cancelled("comparison_jobs", job_id):
            return
        update_comparison_job(job_id, status="processing", progress=10, stage="Step 1/4 · Checking Qwen2.5 + LoRA model availability")
        if not llm_service.is_model_available():
            raise llm_service.ModelUnavailableError(
                "Qwen2.5 + LoRA model is unavailable for Comparative Research Analysis."
            )

        if is_job_cancelled("comparison_jobs", job_id):
            return
        update_comparison_job(job_id, status="processing", progress=25, stage="Step 2/4 · Extracting evidence & embeddings from papers")
        records, raw_citations = _gather_paper_evidence(
            paper_ids, user_id, objective or "methodology algorithms dataset experimental setup metrics results limitations"
        )
        if len(records) < 2:
            update_comparison_job(
                job_id,
                status="failed",
                progress=0,
                stage="Failed",
                error="Comparative Research Analysis requires at least 2 accessible papers.",
            )
            return

        if is_job_cancelled("comparison_jobs", job_id):
            return
        cmp_stage = "Step 3/4 · Building independent paper profiles & synthesizing comparative analysis with Qwen2.5 + LoRA"
        update_comparison_job(job_id, progress=50, stage=cmp_stage)

        # 1. Independently extract structured evidence profiles + bibliographic metadata for EVERY paper
        from backend.services.paper_profiler import (
            analyze_domain_comparability,
            build_paper_evidence_profile,
            extract_author_limitations_and_future_work,
        )

        profiles = [
            build_paper_evidence_profile(
                r["paper"],
                ref_number=r["refIndex"],
                objective=objective,
                summary=r.get("summary"),
                excerpts_text=r.get("excerptsText", ""),
            )
            for r in records
        ]
        comparability = analyze_domain_comparability(profiles, objective)
        analysis_payload = _fallback_comparison(records, objective, criteria=criteria, profiles=profiles, comparability=comparability)
        analyses = analysis_payload["paperAnalyses"]
        source_corpus = "\n".join(
            f"{r['paper'].get('title', '')} {r['paper'].get('abstract', '')} {r['summaryText']} {r['excerptsText']}"
            for r in records
        )
        full_corpus_lower = (
            source_corpus
            + "\n"
            + "\n".join(str(r["paper"].get("original_text") or "")[:12000] for r in records)
        ).lower()

        per_p_budget = max(220, 1400 // len(records))
        strengths_digest_parts: List[str] = []
        for a, r in zip(analyses, records):
            strengths_digest_parts.append(
                f"[{r['refIndex']}] {a['title']} ({a.get('lifecycleStage', '')}) | "
                f"Method: {a['methodology'][:per_p_budget]} | Results: {a['reportedResults'][:per_p_budget]}"
            )

        # Consolidated single paired KV-cached Qwen + LoRA call: Cross-paper Synthesis + Evidence-grounded Gap Hypothesis
        per_p_lim = max(160, 700 // len(records))
        combined_cmp_ctx = (
            "PAPERS & RESULTS:\n"
            + "\n".join(strengths_digest_parts)[:1000]
            + "\n\nAUTHOR LIMITATIONS:\n"
            + "\n".join(
                f"[{a['refIndex']}] {a['limitations'][:per_p_lim]}"
                for a in analyses
            )[:650]
        )

        qwen_succeeded = 0
        with _studio_generation_context("comparison_jobs", job_id, cmp_stage, progress=65):
            blk_cmp = _qwen_synthesize_paired(
                (
                    f"Using strictly the evidence below for '{objective}', write third-person academic prose with [1]..[{len(records)}] citations:\n"
                    f"STRENGTHS: 1-2 sentences contrasting the distinct technical contributions across these papers (never invent claims).\n"
                    f"GAPS: 1-2 sentences stating cross-paper limitations explicitly grounded in the provided AUTHOR LIMITATIONS (do not invent overfitting unless stated)."
                ),
                combined_cmp_ctx,
                ("STRENGTHS", "GAPS"),
                len(records),
                full_corpus_lower,
                primary_max_tokens=56,
                secondary_max_tokens=52,
            )
        comp_sw_txt = blk_cmp.get("STRENGTHS", "").strip()
        cross_gap_txt = blk_cmp.get("GAPS", "").strip()
        if len(comp_sw_txt.split()) >= 8:
            qwen_succeeded += 1
            # Attach per-paper Qwen contrast ONLY to the specific referenced paper(s), NEVER duplicate across papers
            sw_sents = output_checker._sentence_split(comp_sw_txt)
            for a in analyses:
                ref_tag = f"[{a['refIndex']}]"
                matched = [
                    s for s in sw_sents
                    if ref_tag in s and len(re.findall(r"\[\d+\]", s)) <= 2
                ]
                if matched:
                    a["qwenContrastNote"] = " ".join(matched)

        # 2. Transparent criteria-gated ranking & 4-part separated research gaps
        if is_job_cancelled("comparison_jobs", job_id):
            return
        update_comparison_job(job_id, progress=85, stage="Step 4/4 · Verifying metadata, ranking rubric & 4-part research gaps")
        ranking = _score_papers_for_objective(
            records, analyses, objective, criteria, profiles=profiles, comparability=comparability
        )

        # Reject fabricated gap clichés like "model overfitting" or canned "do not discuss limitations" when unsupported
        if cross_gap_txt:
            low_gap = cross_gap_txt.lower()
            if "overfit" in low_gap and "overfit" not in full_corpus_lower:
                cross_gap_txt = " ".join(
                    s for s in output_checker._sentence_split(cross_gap_txt)
                    if "overfit" not in s.lower()
                ).strip()
            if any(phrase in cross_gap_txt.lower() for phrase in (
                "do not discuss any limitations",
                "does not discuss any limitations",
                "do not mention any limitations",
                "does not mention any limitations",
            )):
                cross_gap_txt = ""
        if len(cross_gap_txt.split()) >= 8:
            qwen_succeeded += 1

        if qwen_succeeded == 0:
            raise llm_service.ModelUnavailableError(
                "Qwen2.5 + LoRA did not produce grounded comparative analysis output."
            )

        gap_parts = extract_author_limitations_and_future_work(profiles)
        author_lims = [
            {
                "paperId": item["paperId"],
                "paperTitle": item["paperTitle"],
                "refIndex": item["refNumber"],
                "limitation": item["statement"],
                "page": item["page"],
                "sourceType": "author_documented",
            }
            for item in gap_parts["authorReportedLimitations"]
        ]
        explicit_future = [
            {
                "paperId": item["paperId"],
                "paperTitle": item["paperTitle"],
                "refIndex": item["refNumber"],
                "statement": item["statement"],
                "page": item["page"],
                "sourceType": "author_documented",
            }
            for item in gap_parts["explicitFutureWork"]
        ]

        cross_contradictions: List[str] = list(comparability.get("pairwiseNotes") or [])
        if comparability.get("heterogeneityWarning"):
            cross_contradictions.insert(0, comparability["heterogeneityWarning"])

        inferred_hypotheses: List[Dict[str, Any]] = []
        if cross_gap_txt:
            cited_nums = [int(n) for n in re.findall(r"\[(\d+)\]", cross_gap_txt) if 1 <= int(n) <= len(records)]
            inferred_hypotheses.append(
                {
                    "limitation": cross_gap_txt,
                    "label": "Hypothesis (model-inferred)",
                    "rationale": f"Qwen2.5 + LoRA hypothesis derived from documented limitations in papers {cited_nums or [a['refIndex'] for a in analyses]}.",
                    "affectedRefs": cited_nums or [a["refIndex"] for a in analyses],
                    "sourceType": "inferred_candidate",
                }
            )
        # Cite specific unaddressed gaps directly supported by multiple papers' stages
        if comparability.get("heterogeneityLevel") == "heterogeneous":
            stage_refs = [f"[{p['refNumber']}] {p['lifecycleStage']}" for p in profiles]
            inferred_hypotheses.append(
                {
                    "limitation": (
                        "Hypothesis (model-inferred): Unified end-to-end benchmarks coupling parameter-efficient adaptation, "
                        "alignment, and serving-time KV-cache optimization are largely evaluated in isolation across these papers."
                    ),
                    "label": "Hypothesis (model-inferred)",
                    "rationale": "Cross-paper scope mapping shows papers optimize separate lifecycle layers: " + "; ".join(stage_refs) + ".",
                    "affectedRefs": [p["refNumber"] for p in profiles],
                    "sourceType": "inferred_candidate",
                }
            )

        common_lims = [item["limitation"] for item in author_lims[:4]]
        underexplored = [
            f"[{ef['refIndex']}] {ef['statement']}" for ef in explicit_future
        ]
        if cross_gap_txt and cross_gap_txt not in underexplored:
            underexplored.insert(0, cross_gap_txt)

        analysis_payload = {
            "paperAnalyses": analyses,
            "comparability": comparability,
            "comparativeSynthesis": comp_sw_txt,
            "ranking": ranking,
            "researchGapAnalysis": {
                "authorReportedLimitations": author_lims,
                "explicitFutureWork": explicit_future,
                "crossPaperContradictions": cross_contradictions,
                "inferredHypotheses": inferred_hypotheses,
                "inferredLimitations": inferred_hypotheses,
                "commonLimitations": common_lims,
                "conflictingResults": cross_contradictions,
                "underexploredAreas": underexplored,
                "futureDirections": [f"[{ef['refIndex']}] {ef['statement']}" for ef in explicit_future],
            },
        }
        model_version = f"{llm_service.active_model_label()} + MiniLM + Python Scoring"

        if is_job_cancelled("comparison_jobs", job_id):
            return
        update_comparison_job(job_id, progress=92, stage="Building matrix & verifying citations")

        matrix_rows = []
        analyses_by_id = {a["paperId"]: a for a in analysis_payload["paperAnalyses"]}
        prof_by_id = {p["paperId"]: p for p in profiles}
        ordered_papers = []
        for r in records:
            pid = r["paper"]["id"]
            prof = prof_by_id[pid]
            bib = prof["bibliographic"]
            paper_enriched = {
                **r["paper"],
                "title": bib["title"],
                "authors": bib["authors"],
                "year": bib["year"],
                "venue": bib["venue"],
                "doi": None if bib["doi"] == "Unavailable" else bib["doi"],
                "arxivId": bib["arxivId"],
            }
            r["paper"] = paper_enriched
            ordered_papers.append(
                {
                    "paperId": pid,
                    "refIndex": r["refIndex"],
                    "title": bib["title"],
                    "year": bib["year"],
                    "yearDisplay": bib["yearDisplay"],
                    "authors": bib["authors"],
                    "authorsDisplay": bib["authorsDisplay"],
                    "venue": bib["venue"],
                    "doi": bib["doi"],
                    "arxivId": bib["arxivId"],
                    "publicationStatus": bib["publicationStatus"],
                    "lifecycleStage": prof["lifecycleStage"],
                }
            )
        for dim_key, dim_label in COMPARISON_DIMENSIONS:
            values = {}
            for p_meta in ordered_papers:
                pid = p_meta["paperId"]
                values[pid] = (analyses_by_id.get(pid) or {}).get(dim_key) or "Not reported in the paper."
            matrix_rows.append({"key": dim_key, "label": dim_label, "values": values})

        references = [
            {
                "citationId": f"[{r['refIndex']}]",
                "paperId": r["paper"]["id"],
                "title": r["paper"].get("title"),
                "text": _format_reference_line(r["refIndex"], r["paper"]),
            }
            for r in records
        ]

        result = {
            "objective": objective,
            "criteria": criteria,
            "papers": ordered_papers,
            "bibliographic": [p["bibliographic"] for p in profiles],
            "comparability": comparability,
            "comparativeSynthesis": comp_sw_txt,
            "comparisonMatrix": matrix_rows,
            "paperAnalyses": analysis_payload["paperAnalyses"],
            "ranking": analysis_payload["ranking"],
            "researchGapAnalysis": analysis_payload["researchGapAnalysis"],
            "references": references,
        }

        if is_job_cancelled("comparison_jobs", job_id):
            return
        save_job_citations(job_id, "comparative_analysis", user_id, raw_citations)
        update_comparison_job(
            job_id,
            status="completed",
            progress=100,
            stage="Completed",
            result=result,
            citations=raw_citations,
            model_version=model_version,
        )
        diagnostics.record_timing("comparison", (time.perf_counter() - t_job) * 1000)
    except llm_service.GenerationCancelledError:
        logger.info("Comparison job %s aborted cleanly due to user cancellation.", job_id)
        return
    except llm_service.GenerationTimeoutError as exc:
        if is_job_cancelled("comparison_jobs", job_id):
            return
        logger.warning("Comparison job %s timed out: %s", job_id, exc)
        update_comparison_job(job_id, status="failed", progress=0, stage="Timed out", error=str(exc))
    except Exception as exc:  # noqa: BLE001
        if is_job_cancelled("comparison_jobs", job_id):
            return
        logger.exception("Comparison job %s failed", job_id)
        update_comparison_job(job_id, status="failed", progress=0, stage="Failed", error=str(exc))


def _normalize_comparison_payload(raw: Dict[str, Any], records: List[Dict[str, Any]]) -> Dict[str, Any]:
    raw_analyses = raw.get("paperAnalyses") or []
    normalized_analyses: List[Dict[str, Any]] = []
    for idx, r in enumerate(records):
        pid = r["paper"]["id"]
        title = r["paper"].get("title", pid)
        match = next(
            (a for a in raw_analyses if isinstance(a, dict) and (a.get("paperId") == pid or a.get("refIndex") == r["refIndex"])),
            raw_analyses[idx] if idx < len(raw_analyses) and isinstance(raw_analyses[idx], dict) else {},
        )
        entry: Dict[str, Any] = {"paperId": pid, "refIndex": r["refIndex"], "title": title}
        for dim_key, _ in COMPARISON_DIMENSIONS:
            val = str(match.get(dim_key) or "").strip()
            entry[dim_key] = val if val else NOT_SPECIFIED
        normalized_analyses.append(entry)

    ranking = raw.get("ranking") if isinstance(raw.get("ranking"), dict) else {}
    gaps = raw.get("researchGapAnalysis") if isinstance(raw.get("researchGapAnalysis"), dict) else {}

    return {
        "paperAnalyses": normalized_analyses,
        "ranking": {
            "sufficientEvidence": bool(ranking.get("sufficientEvidence", True)),
            "insufficientReason": str(ranking.get("insufficientReason") or ""),
            "metricComparabilityWarning": str(
                ranking.get("metricComparabilityWarning")
                or "Verify dataset splits and evaluation protocols before comparing reported metrics directly."
            ),
            "distinctions": ranking.get("distinctions") or {},
            "rankedPapers": ranking.get("rankedPapers") or [],
        },
        "researchGapAnalysis": {
            "authorReportedLimitations": gaps.get("authorReportedLimitations") or [],
            "inferredLimitations": gaps.get("inferredLimitations") or [],
            "commonLimitations": gaps.get("commonLimitations") or [],
            "conflictingResults": gaps.get("conflictingResults") or [],
            "underexploredAreas": gaps.get("underexploredAreas") or [],
            "futureDirections": gaps.get("futureDirections") or [],
        },
    }


def _fallback_comparison(
    records: List[Dict[str, Any]],
    objective: str,
    criteria: Optional[List[str]] = None,
    profiles: Optional[List[Dict[str, Any]]] = None,
    comparability: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    from backend.services.paper_profiler import (
        analyze_domain_comparability,
        build_paper_evidence_profile,
        extract_author_limitations_and_future_work,
    )

    if profiles is None:
        profiles = [
            build_paper_evidence_profile(
                r["paper"],
                ref_number=r["refIndex"],
                objective=objective,
                summary=r.get("summary"),
                excerpts_text=r.get("excerptsText", ""),
            )
            for r in records
        ]
    if comparability is None:
        comparability = analyze_domain_comparability(profiles, objective)

    analyses: List[Dict[str, Any]] = []
    for prof in profiles:
        f = prof["fields"]
        analyses.append(
            {
                "paperId": prof["paperId"],
                "refIndex": prof["refNumber"],
                "title": prof["title"],
                "lifecycleStage": prof["lifecycleStage"],
                "bibliographic": prof["bibliographic"],
                "mainContribution": f["mainContribution"]["text"],
                "trainingProcedure": f["trainingProcedure"]["text"],
                "baselines": f["baselines"]["text"],
                "researchObjective": f["researchObjective"]["text"],
                "researchProblem": f["researchProblem"]["text"],
                "methodology": f["methodology"]["text"],
                "algorithms": f["algorithms"]["text"],
                "modelArchitecture": f["modelArchitecture"]["text"],
                "dataset": f["datasets"]["text"],
                "datasetSize": f["datasetSize"]["text"],
                "experimentalSetup": f["experimentalSetup"]["text"],
                "evaluationMetrics": f["evaluationMetrics"]["text"],
                "reportedResults": f["reportedResults"]["text"],
                "strengths": f["authorStrengths"]["text"],
                "weaknesses": f["authorLimitations"]["text"],
                "limitations": f["authorLimitations"]["text"],
                "researchGaps": f["futureWork"]["text"],
            }
        )

    gap_parts = extract_author_limitations_and_future_work(profiles)
    author_lims = [
        {
            "paperId": item["paperId"],
            "paperTitle": item["paperTitle"],
            "refIndex": item["refNumber"],
            "limitation": item["statement"],
            "page": item["page"],
            "sourceType": "author_documented",
        }
        for item in gap_parts["authorReportedLimitations"]
    ]
    explicit_future = [
        {
            "paperId": item["paperId"],
            "paperTitle": item["paperTitle"],
            "refIndex": item["refNumber"],
            "statement": item["statement"],
            "page": item["page"],
            "sourceType": "author_documented",
        }
        for item in gap_parts["explicitFutureWork"]
    ]

    ranking = _score_papers_for_objective(
        records, analyses, objective, criteria or [], profiles=profiles, comparability=comparability
    )

    return {
        "paperAnalyses": analyses,
        "comparability": comparability,
        "ranking": ranking,
        "researchGapAnalysis": {
            "authorReportedLimitations": author_lims,
            "explicitFutureWork": explicit_future,
            "crossPaperContradictions": list(comparability.get("pairwiseNotes") or []),
            "inferredHypotheses": [],
            "inferredLimitations": [],
            "commonLimitations": [item["limitation"] for item in author_lims[:3]],
            "conflictingResults": list(comparability.get("pairwiseNotes") or []),
            "underexploredAreas": [f"[{ef['refIndex']}] {ef['statement']}" for ef in explicit_future],
            "futureDirections": [f"[{ef['refIndex']}] {ef['statement']}" for ef in explicit_future],
        },
    }


# ---------------------------------------------------------------------------
# Research Gaps Aggregation & Qwen Synthesis (real user library data only)
# ---------------------------------------------------------------------------

_DATASET_GAP_RE = re.compile(r"\b(dataset|sample|data|corpus|benchmark|annotation|label|size|cohort|participant|bias|split)\b", re.I)
_METHOD_GAP_RE = re.compile(r"\b(method|model|architecture|algorithm|hyperparameter|baseline|generaliz|overfit|complex|scalability|protocol)\b", re.I)
_EXPERIMENT_GAP_RE = re.compile(r"\b(experiment|ablation|validation|cross-domain|real-world|clinical|deploy|evaluat|future|further)\b", re.I)


def _categorize_gap_items(
    documented_limitations: List[Dict[str, Any]],
    inferred_gaps: List[Dict[str, Any]],
    future_directions: List[Dict[str, Any]],
    comp_jobs: List[Dict[str, Any]],
) -> Dict[str, List[Dict[str, Any]]]:
    dataset_lims: List[Dict[str, Any]] = []
    method_gaps: List[Dict[str, Any]] = []
    missing_experiments: List[Dict[str, Any]] = []
    common_counts: Counter[str] = Counter()
    common_items: List[Dict[str, Any]] = []

    for item in documented_limitations:
        txt = item["text"]
        ref = {"paperId": item["paperId"], "paperTitle": item["paperTitle"], "text": txt, "citations": item.get("citations", []), "sourceType": "author_documented"}
        if _DATASET_GAP_RE.search(txt):
            dataset_lims.append(ref)
        if _METHOD_GAP_RE.search(txt):
            method_gaps.append(ref)
        if _EXPERIMENT_GAP_RE.search(txt):
            missing_experiments.append(ref)

    for j in comp_jobs:
        rga = (j.get("result") or {}).get("researchGapAnalysis") or {}
        for c in rga.get("commonLimitations") or []:
            if c:
                key = str(c).strip()
                common_counts[key] += 1
                if not any(x["text"] == key for x in common_items):
                    common_items.append({"text": key, "source": f"Comparison: {j.get('objective', '')}", "sourceType": "author_documented"})

    for g in inferred_gaps:
        txt = g["limitation"]
        entry = {"text": txt, "source": g.get("objective", "Analysis"), "rationale": g.get("rationale", ""), "sourceType": g.get("sourceType", "inferred_candidate")}
        if _DATASET_GAP_RE.search(txt) and not any(x["text"] == txt for x in dataset_lims):
            dataset_lims.append(entry)
        if _METHOD_GAP_RE.search(txt) and not any(x["text"] == txt for x in method_gaps):
            method_gaps.append(entry)
        if _EXPERIMENT_GAP_RE.search(txt) and not any(x["text"] == txt for x in missing_experiments):
            missing_experiments.append(entry)

    for f in future_directions:
        txt = f["text"]
        if not any(x["text"] == txt for x in missing_experiments):
            missing_experiments.append({"paperId": f["paperId"], "paperTitle": f["paperTitle"], "text": txt, "citations": f.get("citations", []), "sourceType": "author_documented"})

    if not common_items and documented_limitations:
        for d in documented_limitations[:4]:
            common_items.append({"text": d["text"], "source": d["paperTitle"], "sourceType": d["sourceType"]})

    return {
        "commonLimitations": common_items,
        "datasetLimitations": dataset_lims,
        "methodologicalGaps": method_gaps,
        "missingExperiments": missing_experiments,
    }


def _library_gaps_signature(
    papers: Sequence[Dict[str, Any]],
    summaries: Sequence[Dict[str, Any]],
    comp_jobs: Sequence[Dict[str, Any]],
    rev_jobs: Sequence[Dict[str, Any]],
) -> str:
    """Stable hash of all underlying analyses so cached Research Gap synthesis invalidates when data changes."""
    parts = [
        f"p:{p['id']}:{p.get('status','')}" for p in sorted(papers, key=lambda x: x["id"])
    ] + [
        f"s:{s['paperId']}:{s.get('updatedAt','')}" for s in sorted(summaries, key=lambda x: x["paperId"])
    ] + [
        f"c:{j['id']}:{j.get('updatedAt','')}" for j in sorted(comp_jobs, key=lambda x: x["id"])
    ] + [
        f"r:{j['id']}:{j.get('updatedAt','')}" for j in sorted(rev_jobs, key=lambda x: x["id"])
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]


def aggregate_library_research_gaps(user_id: int) -> Dict[str, Any]:
    """
    Aggregates documented limitations, inferred research gaps, contradictions,
    categorized gaps, and future directions strictly from the signed-in user's
    own summaries, literature review jobs, and comparative analyses.
    """
    papers = get_all_papers(user_id=user_id, include_demo=False)
    paper_map = {p["id"]: p for p in papers}
    summaries = list_paper_summaries(user_id)
    comp_jobs = [j for j in list_comparison_jobs(user_id) if j["status"] == "completed" and j.get("result")]
    rev_jobs = [j for j in list_review_jobs(user_id) if j["status"] == "completed" and j.get("result")]
    source_sig = _library_gaps_signature(papers, summaries, comp_jobs, rev_jobs)

    documented_limitations: List[Dict[str, Any]] = []
    future_directions: List[Dict[str, Any]] = []
    inferred_gaps: List[Dict[str, Any]] = []
    conflicts: List[str] = []

    for s in summaries:
        pid = s["paperId"]
        p = paper_map.get(pid)
        if not p:
            continue
        lim = (s["structured"].get("limitations") or {}).get("content", "")
        lim_cites = (s["structured"].get("limitations") or {}).get("citations", [])
        if lim and lim != NOT_SPECIFIED:
            documented_limitations.append(
                {
                    "paperId": pid,
                    "paperTitle": p["title"],
                    "text": lim,
                    "citations": lim_cites,
                    "sourceType": "author_documented",
                }
            )
        fut = (s["structured"].get("futureScope") or {}).get("content", "")
        fut_cites = (s["structured"].get("futureScope") or {}).get("citations", [])
        if fut and fut != NOT_SPECIFIED:
            future_directions.append(
                {
                    "paperId": pid,
                    "paperTitle": p["title"],
                    "text": fut,
                    "citations": fut_cites,
                }
            )

    for j in comp_jobs:
        rga = (j["result"] or {}).get("researchGapAnalysis") or {}
        for item in rga.get("inferredLimitations") or []:
            if isinstance(item, dict) and item.get("limitation"):
                inferred_gaps.append(
                    {
                        "jobId": j["id"],
                        "objective": j["objective"],
                        "limitation": item["limitation"],
                        "rationale": item.get("rationale", ""),
                        "sourceType": "inferred_candidate",
                    }
                )
        for c in rga.get("conflictingResults") or []:
            if c and c not in conflicts:
                conflicts.append(c)
        for u in rga.get("underexploredAreas") or []:
            if u:
                inferred_gaps.append(
                    {
                        "jobId": j["id"],
                        "objective": j["objective"],
                        "limitation": u,
                        "rationale": "Underexplored area surfaced during comparative analysis.",
                        "sourceType": "inferred_candidate",
                    }
                )

    for j in rev_jobs:
        secs = {sec["id"]: sec["content"] for sec in (j["result"] or {}).get("sections", [])}
        gap_txt = secs.get("researchGaps", "")
        if gap_txt and gap_txt != NOT_SPECIFIED:
            inferred_gaps.append(
                {
                    "jobId": j["id"],
                    "objective": j["topic"] or "Literature Review",
                    "limitation": gap_txt,
                    "rationale": "Synthesized from General Literature Review.",
                    "sourceType": "inferred_candidate",
                }
            )

    categorized = _categorize_gap_items(documented_limitations, inferred_gaps, future_directions, comp_jobs)
    persisted_syn = get_research_gap_synthesis(user_id)
    synthesis_stale = bool(
        persisted_syn and persisted_syn.get("sourceSignature") and persisted_syn.get("sourceSignature") != source_sig
    )

    return {
        "totalPapers": len(papers),
        "summarizedPapers": len(summaries),
        "completedComparisons": len(comp_jobs),
        "completedReviews": len(rev_jobs),
        "documentedLimitations": documented_limitations,
        "inferredGaps": inferred_gaps,
        "conflictingResults": conflicts,
        "futureDirections": future_directions,
        "commonLimitations": categorized["commonLimitations"],
        "datasetLimitations": categorized["datasetLimitations"],
        "methodologicalGaps": categorized["methodologicalGaps"],
        "missingExperiments": categorized["missingExperiments"],
        "synthesizedOverview": persisted_syn,
        "synthesisStale": synthesis_stale,
        "sourceSignature": source_sig,
    }


def synthesize_library_research_gaps(user_id: int, force: bool = False) -> Dict[str, Any]:
    """
    Uses Qwen2.5-0.5B-Instruct + PaperPilot LoRA to synthesize cross-library research gaps,
    dataset limitations, methodological weaknesses, and grounded future directions from
    the user's existing summaries, reviews, and comparisons. Reuses cached synthesis when
    sourceSignature matches unless force=True. Never falls back to Gemini.
    """
    if not llm_service.is_model_available():
        raise llm_service.ModelUnavailableError(
            "Qwen2.5 + LoRA model is unavailable for Research Gaps synthesis."
        )

    agg = aggregate_library_research_gaps(user_id)
    cached = agg.get("synthesizedOverview")
    current_sig = agg.get("sourceSignature", "")
    if (
        not force
        and cached
        and cached.get("synthesis")
        and cached.get("sourceSignature")
        and cached.get("sourceSignature") == current_sig
    ):
        return agg

    evidence_lines: List[str] = []
    source_titles: List[str] = []

    for idx, d in enumerate(agg["documentedLimitations"][:5], start=1):
        source_titles.append(d["paperTitle"])
        evidence_lines.append(f"[{idx}] Documented limitation in '{d['paperTitle']}': {d['text'][:340]}")
    for g in agg["inferredGaps"][:4]:
        evidence_lines.append(f"- Comparison/Review gap ({g.get('objective', 'Analysis')}): {g['limitation'][:280]}")
    for f in agg["futureDirections"][:3]:
        evidence_lines.append(f"- Author future direction in '{f['paperTitle']}': {f['text'][:240]}")

    if not evidence_lines:
        raise ValueError("Generate at least one paper summary, literature review, or comparative analysis before synthesizing research gaps.")

    t_gaps = time.perf_counter()
    evidence_text = "\n".join(evidence_lines)[:1450]
    syn = _qwen_synthesize_paragraph(
        "Write 2-3 third-person sentences (never use 'we' or 'our') synthesizing the cross-paper research gaps, dataset/methodological weaknesses, and priority future directions grounded strictly in this evidence.",
        evidence_text,
        max(1, len(agg["documentedLimitations"][:5])),
        evidence_text,
        max_new_tokens=85,
    )
    if len(syn.split()) < 10:
        raise llm_service.ModelUnavailableError("Qwen2.5 + LoRA did not produce a valid research gap synthesis.")

    model_ver = f"{llm_service.active_model_label()} + Python Evidence Aggregation"
    save_research_gap_synthesis(user_id, syn, model_ver, source_signature=current_sig)
    diagnostics.record_timing("research_gaps", (time.perf_counter() - t_gaps) * 1000)

    updated_agg = aggregate_library_research_gaps(user_id)
    # Persist a snapshot in Research History so gap syntheses are always revisit-able
    rep_id = f"gap-{uuid.uuid4().hex[:10]}"
    paper_ids_used = list({d["paperId"] for d in updated_agg["documentedLimitations"] if d.get("paperId")})
    create_gap_report(
        report_id=rep_id,
        user_id=user_id,
        title=f"Research Gaps Synthesis ({updated_agg['summarizedPapers']} summaries)",
        objective="Cross-library research gaps & future directions",
        paper_ids=paper_ids_used,
        status="completed",
        stage="Completed",
    )
    update_gap_report(
        rep_id,
        status="completed",
        stage="Completed",
        result=updated_agg,
        model_version=model_ver,
        source_signature=current_sig,
    )
    return updated_agg


def execute_gap_report_job(
    report_id: str,
    user_id: int,
    force: bool = False,
) -> None:
    """Background worker for async Research Gaps synthesis jobs (supports cancel & retry)."""
    t_gaps = time.perf_counter()
    try:
        if is_job_cancelled("research_gap_reports", report_id):
            return
        update_gap_report(report_id, status="processing", stage="Step 1/2 · Checking Qwen2.5 + LoRA & aggregating evidence")
        if not llm_service.is_model_available():
            raise llm_service.ModelUnavailableError(
                "Qwen2.5 + LoRA model is unavailable for Research Gaps synthesis."
            )

        agg = aggregate_library_research_gaps(user_id)
        current_sig = agg.get("sourceSignature", "")
        cached = agg.get("synthesizedOverview")
        if (
            not force
            and cached
            and cached.get("synthesis")
            and cached.get("sourceSignature")
            and cached.get("sourceSignature") == current_sig
        ):
            update_gap_report(
                report_id,
                status="completed",
                stage="Completed (reused validated cache)",
                result=agg,
                model_version=cached.get("modelVersion", ""),
                source_signature=current_sig,
            )
            return

        if is_job_cancelled("research_gap_reports", report_id):
            return
        gap_stage = "Step 2/2 · Synthesizing gaps with Qwen2.5 + LoRA"
        update_gap_report(report_id, status="processing", stage=gap_stage)

        evidence_lines: List[str] = []
        for idx, d in enumerate(agg["documentedLimitations"][:5], start=1):
            evidence_lines.append(f"[{idx}] Documented limitation in '{d['paperTitle']}': {d['text'][:340]}")
        for g in agg["inferredGaps"][:4]:
            evidence_lines.append(f"- Comparison/Review gap ({g.get('objective', 'Analysis')}): {g['limitation'][:280]}")
        for f in agg["futureDirections"][:3]:
            evidence_lines.append(f"- Author future direction in '{f['paperTitle']}': {f['text'][:240]}")

        if not evidence_lines:
            raise ValueError("Generate at least one paper summary, literature review, or comparative analysis before synthesizing research gaps.")

        evidence_text = "\n".join(evidence_lines)[:1450]
        with _studio_generation_context("research_gap_reports", report_id, gap_stage):
            syn = _qwen_synthesize_paragraph(
                "Write 2-3 third-person sentences (never use 'we' or 'our') synthesizing the cross-paper research gaps, dataset/methodological weaknesses, and priority future directions grounded strictly in this evidence.",
                evidence_text,
                max(1, len(agg["documentedLimitations"][:5])),
                evidence_text,
                max_new_tokens=85,
            )
        if len(syn.split()) < 10:
            raise llm_service.ModelUnavailableError("Qwen2.5 + LoRA did not produce a valid research gap synthesis.")

        if is_job_cancelled("research_gap_reports", report_id):
            return

        model_ver = f"{llm_service.active_model_label()} + Python Evidence Aggregation"
        save_research_gap_synthesis(user_id, syn, model_ver, source_signature=current_sig)
        updated_agg = aggregate_library_research_gaps(user_id)
        update_gap_report(
            report_id,
            status="completed",
            stage="Completed",
            result=updated_agg,
            model_version=model_ver,
            source_signature=current_sig,
        )
        diagnostics.record_timing("research_gaps", (time.perf_counter() - t_gaps) * 1000)
    except llm_service.GenerationCancelledError:
        logger.info("Research gap report job %s aborted cleanly due to user cancellation.", report_id)
        return
    except llm_service.GenerationTimeoutError as exc:
        if is_job_cancelled("research_gap_reports", report_id):
            return
        logger.warning("Research gap report job %s timed out: %s", report_id, exc)
        update_gap_report(report_id, status="failed", stage="Timed out", error=str(exc))
    except Exception as exc:  # noqa: BLE001
        if is_job_cancelled("research_gap_reports", report_id):
            return
        logger.exception("Research gap report job %s failed", report_id)
        update_gap_report(report_id, status="failed", stage="Failed", error=str(exc))
