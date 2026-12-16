from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("paperpilot.profiler")

# Transparent documented weights when the user explicitly selects
# "Overall research contribution" as an evaluation criterion.
OVERALL_CONTRIBUTION_WEIGHTS: Dict[str, float] = {
    "Technical contribution": 0.25,
    "Methodological novelty": 0.20,
    "Experimental strength": 0.20,
    "Performance": 0.15,
    "Efficiency": 0.10,
    "Reproducibility": 0.10,
}

SUGGESTED_COMPARISON_CRITERIA: List[str] = [
    "Technical contribution",
    "Methodological novelty",
    "Experimental strength",
    "Performance",
    "Efficiency",
    "Practical impact",
    "Reproducibility",
    "Overall research contribution",
]

_QUALITATIVE_CRITERIA = {
    "technical contribution",
    "methodological novelty",
    "practical impact",
    "overall research contribution",
    "novelty",
    "impact",
}

_AMBIGUOUS_OBJECTIVE_TOKENS = {
    "best", "better", "top", "rank", "ranking", "winner", "winning",
    "prefer", "preferred", "recommend", "recommended", "choose",
    "pick", "select", "good", "great", "superior", "paper", "papers",
    "which", "one", "what", "is", "are", "the", "a", "an", "most",
    "overall", "vs", "versus", "compare", "comparison",
}

_SPECIFIC_METRIC_OR_TASK_CUES = re.compile(
    r"\b(accuracy|f1|auroc|auc|bleu|rouge|perplexity|latency|throughput|memory|"
    r"vram|speedup|efficiency|cost|flops|tokens?/s|gsm8k|mmlu|math|humaneval|"
    r"mt-bench|rlhf|lora|peft|quantization|serving|kv[\s-]*cache|pagedattention|"
    r"alignment|fine[\s-]*tun\w*|pre[\s-]*train\w*|rag|retrieval|hallucinat\w*|"
    r"clinical|biomedical|code|reasoning|scal\w*|ablation|reproduc\w*|"
    r"dataset|benchmark|parameter|architecture|safety|bias|robustness)\b",
    re.I,
)


def _clean_whitespace(text: str) -> str:
    text = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text or "")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _is_noisy_line(line: str) -> bool:
    s = line.strip()
    if len(s) < 18:
        return True
    # Drop raw URLs / emails / arXiv watermarks / copyright headers / page numbers
    if re.match(r"^(arXiv:\d|https?://|doi:\s*10\.|preprint|copyright|\d+$|page\s+\d+)", s, re.I):
        return True
    # Drop figure / chart axis ticks & table rows with mostly numbers/symbols
    alpha_chars = sum(c.isalpha() for c in s)
    digit_chars = sum(c.isdigit() for c in s)
    if alpha_chars < 10 or (alpha_chars / max(len(s), 1)) < 0.42:
        return True
    if digit_chars > alpha_chars * 0.9:
        return True
    # Drop lines cluttered with OCR axis fragments like "1 2 4 8 16 Parameters (B)"
    tokens = s.split()
    short_num_tokens = sum(1 for t in tokens if re.fullmatch(r"[\d.,%+-]+", t))
    if len(tokens) >= 6 and short_num_tokens / len(tokens) > 0.55:
        return True
    # Drop author affiliation/email lines and raw reference headers
    if "@" in s or re.search(r"(?:\buniversity\b|\binstitute\b|∗|†|‡)", s, re.I) and (
        "@" in s or re.search(r"\d\s*(?:DeepSeek|Tsinghua|Peking|University|Institute)", s)
    ):
        return True
    if re.match(r"^(Figure|Fig\.|Table|Algorithm)\s*\d+\s*[:.]", s, re.I) and len(s) < 75:
        return True
    # Drop bibliographic reference lines
    if re.match(r"^\[\d+\]\s*[A-Z]", s) or re.search(r"\b(et al\.|In Proceedings of|arXiv preprint arXiv:)\b", s) and len(re.findall(r"\b(19|20)\d{2}\b", s)) >= 1 and len(s) < 180 and "." in s[:40]:
        return True
    return False


def split_clean_pages(raw_text: str) -> List[Tuple[int, str]]:
    """Parse stored original_text into clean (page_number, text) tuples, excluding trailing References."""
    if not raw_text:
        return []

    pages: List[Tuple[int, str]] = []
    markers = list(re.finditer(r"---\s*(?:Page|Slide|Sheet)\s+(\d+)[^-]*---", raw_text, re.I))
    if markers:
        for idx, m in enumerate(markers):
            pnum = int(m.group(1))
            start = m.end()
            end = markers[idx + 1].start() if idx + 1 < len(markers) else len(raw_text)
            chunk = raw_text[start:end].strip()
            if chunk:
                pages.append((pnum, chunk))
    else:
        # Fallback chunking for plain text / Markdown / DOCX without page markers
        chunk_size = 2400
        for idx in range(0, len(raw_text), chunk_size):
            chunk = raw_text[idx:idx + chunk_size].strip()
            if chunk:
                pages.append((idx // chunk_size + 1, chunk))

    if not pages:
        return []

    # Detect start of main References / Bibliography section and exclude reference tails
    cleaned_pages: List[Tuple[int, str]] = []
    ref_started = False
    for pnum, text in pages:
        if ref_started:
            # Allow appendices after references only if clearly labeled Appendix
            if not re.search(r"(?m)^(?:[A-Z]\.\d*\s+|Appendix\s+[A-Z])", text):
                continue
            ref_started = False
        ref_match = re.search(r"(?im)^\s*(?:\d+\.?\s*)?(?:References|Bibliography)\s*$", text)
        if ref_match and pnum >= 3:
            text_before = text[:ref_match.start()].strip()
            if len(text_before) > 80:
                cleaned_pages.append((pnum, text_before))
            ref_started = True
            continue
        cleaned_pages.append((pnum, text))

    return cleaned_pages or pages


def _split_sentences(page_text: str) -> List[str]:
    # Join wrapped lines cleanly first while keeping paragraph breaks as sentence boundaries
    lines = [ln.strip() for ln in page_text.splitlines()]
    clean_lines: List[str] = []
    for ln in lines:
        if not ln:
            clean_lines.append("")
            continue
        if _is_noisy_line(ln):
            continue
        clean_lines.append(ln)

    merged = "\n".join(clean_lines)
    merged = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", merged)
    # Turn single newlines into spaces, double newlines into period separators
    merged = re.sub(r"\n{2,}", ". ", merged)
    merged = re.sub(r"\n", " ", merged)
    merged = _clean_whitespace(merged)
    # Protect common abbreviations before splitting
    merged = re.sub(r"\b(e\.g|i\.e|et al|Fig|Eq|Sec|vs|cf|No)\.", r"\1<DOT>", merged)
    raw_sents = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\(])", merged)
    sents: List[str] = []
    for s in raw_sents:
        s = s.replace("<DOT>", ".").strip()
        # Trim leftover figure/table prefixes cleanly
        s = re.sub(r"^(?:Figure|Fig\.|Table)\s*\d+[:.\s-]+", "", s).strip()
        if 35 <= len(s) <= 360 and not _is_noisy_line(s):
            # Reject fragments that end abruptly in formulas or citations
            if re.search(r"[A-Za-z]{3,}", s):
                sents.append(s)
    return sents


def _extract_year_from_pdf_date(date_str: str) -> Optional[int]:
    if not date_str:
        return None
    m = re.search(r"(?:D:)?((?:19|20)\d{2})", str(date_str))
    if not m:
        return None
    yr = int(m.group(1))
    current_yr = datetime.now(timezone.utc).year
    if 1990 <= yr <= current_yr:
        return yr
    return None


def extract_bibliographic_metadata(
    paper: Dict[str, Any],
    raw_text: str = "",
    blocks: Optional[List[Dict[str, Any]]] = None,
    meta_creation_date: str = "",
) -> Dict[str, Any]:
    """
    Extract verified bibliographic metadata (authors, publication year, venue, DOI, arXiv ID).
    Never assigns datetime.now().year as a paper's publication year.
    """
    from backend.services.section_detector import detect_title_and_authors

    current_yr = datetime.now(timezone.utc).year
    pages = split_clean_pages(raw_text) if raw_text else []
    front_text = "\n".join(txt for _, txt in pages[:2]) if pages else raw_text[:5000]
    page_1_text = pages[0][1] if pages else raw_text[:3000]

    # 1. arXiv ID
    arxiv_id: Optional[str] = None
    m_arxiv = re.search(r"\barXiv:\s*(\d{4}\.\d{4,5}(?:v\d+)?)\b", front_text or "", re.I)
    if not m_arxiv and blocks:
        blk_front = " ".join(
            str(b.get("text", "") if isinstance(b, dict) else getattr(b, "text", "") or "")
            for b in blocks[:25]
        )
        m_arxiv = re.search(r"\barXiv:\s*(\d{4}\.\d{4,5}(?:v\d+)?)\b", blk_front, re.I)
    if m_arxiv:
        arxiv_id = f"arXiv:{m_arxiv.group(1)}"

    # 2. DOI
    doi: Optional[str] = None
    m_doi = re.search(r"\b(10\.\d{4,9}/[^\s,;\]\)>\"]+)", front_text or "")
    if m_doi:
        cand_doi = m_doi.group(1).rstrip(".")
        if len(cand_doi) > 8 and not cand_doi.lower().startswith("10.48550/arxiv"):
            doi = cand_doi
        elif cand_doi.lower().startswith("10.48550/arxiv"):
            doi = cand_doi

    # 3. Publication Year (strictly verified; NEVER default to current upload year)
    verified_year: Optional[int] = None
    # Priority A: explicit publication / conference / copyright / preprint year in front matter
    pub_year_patterns = [
        r"(?:published\s+(?:as\s+a\s+conference\s+paper\s+)?at|accepted\s+(?:at|to)|proceedings\s+of|in\s+proceedings\s+of)\s+[^\n]{0,60}?\b((?:19|20)\d{2})\b",
        r"\b(?:ICLR|NeurIPS|ICML|ACL|EMNLP|NAACL|CVPR|ICCV|ECCV|AAAI|IJCAI|SOSP|OSDI|KDD|WWW|SIGIR)\s*['’]?\s*((?:19|20)\d{2})\b",
        r"©\s*((?:19|20)\d{2})\b",
        r"\[\s*(?:cs|stat|math|q-bio|physics)\.[A-Z]{2}\s*\]\s*\d{1,2}\s+[A-Z][a-z]{2,8}\s+((?:19|20)\d{2})\b",
    ]
    for pat in pub_year_patterns:
        m_yr = re.search(pat, front_text or "", re.I)
        if m_yr:
            yr_val = int(m_yr.group(1))
            if 1990 <= yr_val <= current_yr:
                verified_year = yr_val
                break

    # Priority B: arXiv YYMM prefix (2404.14219 -> 2024, 2106.09685 -> 2021)
    if verified_year is None and arxiv_id:
        m_yymm = re.search(r"arXiv:(\d{2})(\d{2})\.", arxiv_id)
        if m_yymm:
            yy = int(m_yymm.group(1))
            mm = int(m_yymm.group(2))
            if 1 <= mm <= 12:
                cand = 2000 + yy if yy <= 70 else 1900 + yy
                if 1991 <= cand <= current_yr:
                    verified_year = cand

    # Priority C: explicit PDF CreationDate metadata
    if verified_year is None and meta_creation_date:
        verified_year = _extract_year_from_pdf_date(meta_creation_date)

    # Priority D: explicit year in filename (e.g. rag_survey_2023.pdf)
    if verified_year is None:
        fname = str(paper.get("filename") or "")
        m_fn = re.search(r"(?:^|[_\-\s.])((?:19|20)\d{2})(?:[_\-\s.]|$)", fname)
        if m_fn:
            yr_val = int(m_fn.group(1))
            if 1995 <= yr_val <= current_yr:
                verified_year = yr_val
        if verified_year is None:
            m_fn_arxiv = re.search(r"\b(\d{2})(0[1-9]|1[0-2])\.\d{4,5}\b", fname)
            if m_fn_arxiv:
                cand = 2000 + int(m_fn_arxiv.group(1))
                if 1995 <= cand <= current_yr:
                    verified_year = cand

    # Priority E: keep existing stored year ONLY if not a dubious placeholder upload year
    stored_year = paper.get("year")
    stored_venue = str(paper.get("venue") or "").strip()
    if verified_year is None and isinstance(stored_year, int) and 1990 <= stored_year <= current_yr:
        if stored_year < current_yr or (stored_venue and not stored_venue.lower().startswith("uploaded ")):
            verified_year = stored_year

    # 4. Venue & publication status
    venue: Optional[str] = None
    pub_status = "Unavailable"
    m_conf = re.search(
        r"(?:Published\s+as\s+a\s+conference\s+paper\s+at\s+|Accepted\s+(?:at|to)\s+|Proceedings\s+of\s+(?:the\s+)?)([A-Z][A-Za-z0-9\s\-&,]{3,55}?(?:19|20)\d{2})",
        front_text or "",
        re.I,
    )
    if m_conf:
        venue = _clean_whitespace(m_conf.group(1))
        pub_status = "Peer-reviewed / Conference / Journal"
    elif re.search(r"\b(ICLR|NeurIPS|ICML|ACL|EMNLP|NAACL|CVPR|SOSP|OSDI|SIGIR|KDD)\b", front_text or ""):
        m_abbr = re.search(r"\b(ICLR|NeurIPS|ICML|ACL|EMNLP|NAACL|CVPR|SOSP|OSDI|SIGIR|KDD)(?:\s*['’]?\s*(?:20)?\d{2})?", front_text or "")
        if m_abbr:
            venue = m_abbr.group(0).strip()
            pub_status = "Conference / Workshop"
    elif re.search(r"\bTechnical\s+Report\b", front_text or "", re.I):
        if "microsoft" in (front_text or "").lower():
            venue = "Microsoft Technical Report"
        elif "openai" in (front_text or "").lower():
            venue = "OpenAI Technical Report"
        elif "deepseek" in (front_text or "").lower():
            venue = "DeepSeek Technical Report"
        else:
            venue = "Technical Report"
        pub_status = "Technical Report"
    elif arxiv_id:
        venue = f"arXiv Preprint ({arxiv_id})"
        pub_status = "Preprint (arXiv)"
    elif stored_venue and not stored_venue.lower().startswith("uploaded "):
        venue = stored_venue
        pub_status = "Reported in source record"
    elif doi:
        venue = f"DOI {doi}"
        pub_status = "Published (DOI)"

    # 5. Clean Title & Authors using improved detector when blocks or page_1_text exist
    title = _clean_whitespace(str(paper.get("title") or ""))
    authors = [
        _clean_whitespace(str(a)).strip(",")
        for a in (paper.get("authors") or [])
        if str(a).strip() and "anonymous researcher" not in str(a).lower()
    ]
    needs_redetect = (
        not authors
        or any(
            len(a) > 45
            or re.search(r"[a-z][A-Z]{2,}|∗|†|‡|\d", a)
            or a.endswith(",")
            for a in authors
        )
        or not title
        or "- " in title
    )
    if needs_redetect and (blocks or page_1_text):
        detected_title, detected_authors = detect_title_and_authors(
            blocks or [],
            meta_title=title,
            page_1_text=page_1_text,
        )
        if detected_title and (not title or "- " in title or len(detected_title) > len(title) * 0.6):
            title = _clean_whitespace(detected_title)
        if detected_authors:
            authors = detected_authors

    # De-duplicate authors cleanly preserving order
    seen_auth: set[str] = set()
    clean_authors: List[str] = []
    for a in authors:
        a_norm = _clean_whitespace(a).strip(" ,.;")
        if not a_norm or "anonymous" in a_norm.lower():
            continue
        if a_norm.lower() not in seen_auth:
            seen_auth.add(a_norm.lower())
            clean_authors.append(a_norm)

    if not clean_authors:
        if "microsoft" in (front_text or "").lower() and "phi-3" in (title + front_text).lower():
            clean_authors = ["Microsoft"]
        elif "deepseek" in (front_text or "").lower() and "deepseek" in (title + front_text).lower() and not authors:
            pass

    return {
        "title": title or paper.get("filename") or "Untitled Document",
        "authors": clean_authors,
        "authorsDisplay": ", ".join(clean_authors[:6]) + (f" et al. ({len(clean_authors)} total)" if len(clean_authors) > 6 else "") if clean_authors else "Unavailable in document metadata",
        "year": verified_year,
        "yearDisplay": str(verified_year) if verified_year else "Unavailable",
        "venue": venue or "Unavailable in uploaded document",
        "doi": doi or "Unavailable",
        "arxivId": arxiv_id or "Unavailable",
        "publicationStatus": pub_status,
    }


def assess_comparison_objective(objective: str, criteria: Optional[List[str]] = None) -> Dict[str, Any]:
    """
    Detect vague or underspecified comparison objectives like 'Best paper?' when no evaluation
    criteria are chosen, and prevent ungrounded arbitrary rankings.
    """
    clean_obj = _clean_whitespace(objective or "")
    clean_criteria = [c.strip() for c in (criteria or []) if c and c.strip()]

    # Explicit "Overall research contribution" criterion provides documented weights
    has_overall = any(c.lower() == "overall research contribution" for c in clean_criteria)

    words = [w.lower() for w in re.findall(r"[A-Za-z0-9\-]+", clean_obj)]
    informative_words = [w for w in words if w not in _AMBIGUOUS_OBJECTIVE_TOKENS and len(w) > 1]
    has_specific_cue = bool(_SPECIFIC_METRIC_OR_TASK_CUES.search(clean_obj))
    asks_best_without_basis = bool(
        re.search(r"\b(best|better|winner|top|rank|recommend|which\s+(?:one|paper)|prefer)\b", clean_obj, re.I)
    )

    is_ambiguous = False
    reason = ""
    if not clean_criteria and not has_overall:
        if not clean_obj or (asks_best_without_basis and not has_specific_cue and len(informative_words) <= 2):
            is_ambiguous = True
            reason = (
                f"The objective \"{clean_obj or 'unspecified'}\" asks which paper is \"best\" without defining "
                "what \"best\" means (e.g., technical novelty, empirical performance, serving efficiency, "
                "or practical impact). Scoring heterogeneous papers arbitrarily would be ungrounded."
            )
        elif len(informative_words) <= 1 and not has_specific_cue:
            is_ambiguous = True
            reason = (
                f"The objective \"{clean_obj}\" is too broad to rank papers objectively without "
                "selected evaluation criteria."
            )

    return {
        "clarificationRequired": is_ambiguous,
        "ambiguousReason": reason,
        "clarificationPrompt": (
            "Clarification needed before ranking: select one or more evaluation criteria below "
            "(or choose 'Overall research contribution' to apply documented multi-criteria weights)."
        ) if is_ambiguous else "",
        "suggestedCriteria": SUGGESTED_COMPARISON_CRITERIA,
        "overallContributionWeights": OVERALL_CONTRIBUTION_WEIGHTS,
        "hasExplicitCriteria": bool(clean_criteria),
    }


def _classify_lifecycle_and_domain(title: str, full_text_head: str) -> Tuple[str, str]:
    blob = f"{title}\n{full_text_head[:5000]}".lower()
    if any(k in blob for k in ("kv cache", "kv-cache", "pagedattention", "vllm", "serving", "throughput", "memory fragmentation")):
        return ("LLM Inference Serving & Memory Management", "Large Language Models (LLMs)")
    if any(k in blob for k in ("low-rank adaptation", "lora", "parameter-efficient", "peft", "adapter weights")):
        return ("Parameter-Efficient Fine-Tuning (PEFT)", "Large Language Models (LLMs)")
    if any(k in blob for k in ("rlhf", "human feedback", "instructgpt", "ppo", "reward model", "follow instructions")):
        return ("Post-Training Alignment & Instruction Following (RLHF)", "Large Language Models (LLMs)")
    if any(k in blob for k in ("deepseekmath", "mathematical reasoning", "gsm8k", "math benchmark", "grpo", "group relative policy")):
        return ("Domain Reasoning & Math Pre-Training / RL", "Large Language Models (LLMs)")
    if any(k in blob for k in ("phi-3", "technical report", "small language model", "phi-3-mini", "3.8b")):
        return ("Compact Pre-Training & Small Language Models", "Large Language Models (LLMs)")
    if any(k in blob for k in (
        "retrieval-augmented", "rag", "passage retrieval", "dense retrieval",
        "colbert", "open-domain question answering", "knowledge-intensive",
        "fusion-in-decoder", "reader-retriever", "realm", "dpr", "retriever",
        "vector index", "rerank",
    )):
        return ("Passage Retrieval & Open-Domain QA / RAG", "Information Retrieval & RAG")
    if any(k in blob for k in ("clinical", "patient", "ehr", "medical", "icd", "biomedical")):
        return ("Clinical / Biomedical NLP", "Biomedical & Clinical AI")
    if any(k in blob for k in ("transformer", "attention is all you need", "encoder-decoder")):
        return ("Core Neural Sequence Architecture", "Deep Learning & NLP")
    return ("General AI / Research Method", "Computer Science & AI")


_FIELD_SPECS: Dict[str, Dict[str, Any]] = {
    "researchProblem": {
        "summary_keys": ("overview", "problem_statement", "research_problem"),
        "section_types": ("introduction", "abstract"),
        "cues": (
            r"\b(problem|challenge|bottleneck|struggle|fail|expensive|prohibitively|unaligned|"
            r"memory fragmentation|waste|limitation|drawback|gap|difficult to)\b",
        ),
        "anti_cues": (r"\b(in section \d|the rest of this paper|table \d shows)\b",),
    },
    "researchObjective": {
        "summary_keys": ("overview", "objective"),
        "section_types": ("abstract", "introduction"),
        "cues": (
            r"\b(we propose|we introduce|we present|in this paper|this work|our goal|"
            r"we aim|we investigate|we develop|we study|we design|objective)\b",
        ),
        "anti_cues": (r"\b(the rest of this paper is organized)\b",),
    },
    "mainContribution": {
        "summary_keys": ("overview", "contributions", "key_findings"),
        "section_types": ("abstract", "introduction", "conclusion"),
        "cues": (
            r"\b(our contributions|we summarize our contributions|main contribution|key contribution|"
            r"we introduce|we propose|first to|achieves? state-of-the-art|reduces?.*by)\b",
        ),
        "anti_cues": (),
    },
    "methodology": {
        "summary_keys": ("methodology",),
        "section_types": ("methodology", "architecture", "introduction"),
        "cues": (
            r"\b(method|approach|framework|mechanism|algorithm|pipeline|we partition|we freeze|"
            r"we train|fine-tun|reward model|policy optimization|attention|low-rank|distill)\b",
        ),
        "anti_cues": (),
    },
    "algorithms": {
        "summary_keys": ("algorithms", "methodology"),
        "section_types": ("methodology", "architecture", "experiments"),
        "cues": (
            r"\b(adam|adamw|ppo|grpo|lora|pagedattention|flashattention|beam search|"
            r"cosine|reinforce|cross-entropy|kl penalty|bfloat16|fp16|algorithm)\b",
        ),
        "anti_cues": (),
    },
    "modelArchitecture": {
        "summary_keys": ("architecture", "model_architecture", "methodology"),
        "section_types": ("architecture", "methodology", "experiments", "abstract"),
        "cues": (
            r"\b(transformer|decoder-only|encoder|layers?|heads?|parameters?|\d+\.?\d*[bm]\b|"
            r"gpt-3|llama|qwen|mistral|phi-3|deepseek|roberta|deberta|hidden size|context length|block)\b",
        ),
        "anti_cues": (),
    },
    "trainingProcedure": {
        "summary_keys": ("training_procedure", "methodology", "experimental_setup"),
        "section_types": ("methodology", "experiments"),
        "cues": (
            r"\b(pre-?train|supervised fine-?tuning|sft|rlhf|learning rate|batch size|"
            r"epochs?|warmup|tokens? trained|rank r=|lora|stage|optimizer|schedule)\b",
        ),
        "anti_cues": (),
    },
    "datasets": {
        "summary_keys": ("datasets", "experimental_setup"),
        "section_types": ("datasets", "experiments", "abstract"),
        "cues": (
            r"\b(dataset|corpus|benchmark|mmlu|gsm8k|math|humaneval|mbpp|hellaswag|arc|"
            r"truthfulqa|glue|mnli|squad|e2e|webnlg|sharegpt|alpaca|prompts?|wikipedia|arxiv)\b",
        ),
        "anti_cues": (),
    },
    "datasetSize": {
        "summary_keys": ("dataset_size", "datasets"),
        "section_types": ("datasets", "experiments", "methodology"),
        "cues": (
            r"\b(\d+(?:\.\d+)?\s*(?:k|m|b|billion|million|thousand)?\s*"
            r"(?:tokens|samples|examples|prompts|demonstrations|pairs|problems|questions|tasks|pages))\b",
        ),
        "anti_cues": (),
    },
    "experimentalSetup": {
        "summary_keys": ("experimental_setup",),
        "section_types": ("experiments", "datasets", "methodology"),
        "cues": (
            r"\b(a100|h100|v100|gpu|tpu|batch size|temperature|top-p|zero-shot|few-shot|"
            r"hyperparameter|evaluate|hardware|vllm|deepspeed|tensor parallelism|baseline)\b",
        ),
        "anti_cues": (),
    },
    "evaluationMetrics": {
        "summary_keys": ("evaluation_metrics", "results"),
        "section_types": ("experiments", "results", "abstract"),
        "cues": (
            r"\b(accuracy|f1|auroc|bleu|rouge|meteor|throughput|latency|requests per second|"
            r"ttft|win rate|preference|pass@|perplexity|memory utilization|fragmentation|score)\b",
        ),
        "anti_cues": (),
    },
    "baselines": {
        "summary_keys": ("baselines", "experimental_setup", "results"),
        "section_types": ("experiments", "results", "introduction"),
        "cues": (
            r"\b(baseline|compared (?:to|with|against)|outperforms?|fastertransformer|"
            r"huggingface|orca|gpt-4|gpt-3|sft|prefix-?tuning|adapter|full fine-?tuning|minerva)\b",
        ),
        "anti_cues": (),
    },
    "reportedResults": {
        "summary_keys": ("results", "key_findings"),
        "section_types": ("results", "experiments", "abstract", "conclusion"),
        "cues": (
            r"(\d+(?:\.\d+)?\s*%|(?:\d+(?:\.\d+)?x\s*(?:higher|faster|lower|smaller|reduction))|"
            r"\b(?:achieves?|improves?|outperforms?|reaches?|scores?|reduces?)\b[^.]{0,80}\d)",
        ),
        "anti_cues": (),
    },
    "authorStrengths": {
        "summary_keys": ("strengths",),
        "section_types": ("abstract", "introduction", "results", "conclusion"),
        "cues": (
            r"\b(advantage|benefit|effective|efficient|significant(?:ly)?|without (?:additional|extra)|"
            r"zero inference latency|drop-in|high throughput|strong performance|generalizes?)\b",
        ),
        "anti_cues": (),
    },
    "authorLimitations": {
        "summary_keys": ("limitations",),
        "section_types": ("limitations", "conclusion", "results"),
        "cues": (
            r"\b(limitations?|drawbacks?|weakness(?:es)?|fail\w*|hallucinat\w*|toxic\w*|bias(?:ed|es)?|"
            r"overheads?|constrain\w*|does not|cannot|unable to|difficult(?:y|ies)|"
            r"remain[s]?\s+(?:limited|challenging|constrained|unclear|open)|sensitive to|"
            r"caveats?|shortcomings?|trade[\s-]*offs?|however,)\b",
        ),
        "anti_cues": (),
    },
    "futureWork": {
        "summary_keys": ("future_work",),
        "section_types": ("conclusion", "limitations"),
        "cues": (
            r"\b(future work|future research|future direction|we leave|promising direction|"
            r"next step|extend(?:ing)?|remain[s]? to be explored|in the future|open question)\b",
        ),
        "anti_cues": (),
    },
}


def _score_sentence(sentence: str, cues: Tuple[str, ...], anti_cues: Tuple[str, ...], section_hint: str, target_sections: Tuple[str, ...], is_serving_only: bool) -> float:
    score = 0.0
    for c in cues:
        matches = re.findall(c, sentence, re.I)
        if matches:
            score += 2.5 + min(len(matches) - 1, 3) * 0.8
    if score == 0.0:
        return 0.0
    for ac in anti_cues:
        if re.search(ac, sentence, re.I):
            score -= 2.0
    if section_hint in target_sections:
        score += 1.5
    if 65 <= len(sentence) <= 230:
        score += 0.8
    # Penalize sentences that are mostly parenthetical citations or author lists
    if sentence.count("[") > 3 or sentence.count("(") > 3:
        score -= 0.7
    if re.search(r"\d+(?:\.\d+)?\s*(?:%|x\b)", sentence, re.I):
        score += 0.6
    return score


def _infer_section_hint(page_text: str, page_num: int, total_pages: int) -> str:
    head = page_text[:600].lower()
    if page_num == 1:
        return "abstract" if "abstract" in head else "introduction"
    if re.search(r"(?m)^\s*(?:\d+\.?\s*)?(?:limitation|ethical|broader impact)", head):
        return "limitations"
    if re.search(r"(?m)^\s*(?:\d+\.?\s*)?(?:conclusion|summary|future work)", head):
        return "conclusion"
    if re.search(r"(?m)^\s*(?:\d+\.?\s*)?(?:experiment|evaluation|empirical)", head):
        return "experiments"
    if re.search(r"(?m)^\s*(?:\d+\.?\s*)?(?:result|finding|ablation)", head):
        return "results"
    if re.search(r"(?m)^\s*(?:\d+\.?\s*)?(?:method|approach|architecture|system|design|training|algorithm)", head):
        return "methodology"
    if re.search(r"(?m)^\s*(?:\d+\.?\s*)?(?:dataset|data\s+collection|benchmark)", head):
        return "datasets"
    if total_pages > 4 and page_num >= total_pages - 1:
        return "conclusion"
    return "body"


_STRUCTURED_CAMEL_MAP: Dict[str, Tuple[str, ...]] = {
    "researchProblem": ("researchProblem", "researchObjectives"),
    "researchObjective": ("researchObjectives", "researchProblem"),
    "mainContribution": ("keyFindings", "researchObjectives"),
    "methodology": ("methodology",),
    "algorithms": ("algorithmsAndTechnologies", "methodology"),
    "modelArchitecture": ("algorithmsAndTechnologies", "methodology"),
    "trainingProcedure": ("experimentalSetup", "methodology"),
    "datasets": ("dataset", "experimentalSetup"),
    "datasetSize": ("dataset", "experimentalSetup"),
    "experimentalSetup": ("experimentalSetup",),
    "evaluationMetrics": ("results", "experimentalSetup"),
    "baselines": ("experimentalSetup", "results"),
    "reportedResults": ("results", "keyFindings"),
    "authorStrengths": ("keyFindings",),
    "authorLimitations": ("limitations",),
    "futureWork": ("futureScope",),
}


def _extract_summary_field(
    summary: Optional[Dict[str, Any]],
    keys: Tuple[str, ...],
    field_name: str = "",
) -> Optional[Tuple[str, Optional[int]]]:
    if not summary:
        return None
    structured = summary.get("structured") or {}
    sections = summary.get("sections") or {}

    # Check camelCase summary["structured"] entries first (from HierarchicalSummarizer / DB)
    for k in _STRUCTURED_CAMEL_MAP.get(field_name, ()):
        entry = structured.get(k)
        if not entry:
            continue
        txt = _clean_whitespace(str(entry.get("content") if isinstance(entry, dict) else entry))
        if not txt or len(txt) < 25:
            continue
        lower = txt.lower()
        if any(p in lower for p in ("not clearly specified", "insufficient evidence", "not reported in")):
            continue
        m_page = re.search(r"\(p\.?\s*(\d+)\)", txt, re.I)
        pnum = int(m_page.group(1)) if m_page else None
        sents = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", txt)
        concise = " ".join(sents[:2]).strip()
        if len(concise) > 280:
            concise = concise[:277].rsplit(" ", 1)[0].rstrip(".,;:") + "..."
        return concise, pnum

    for k in keys:
        val = sections.get(k)
        if not val:
            continue
        if isinstance(val, dict):
            txt = _clean_whitespace(str(val.get("text") or val.get("summary") or val.get("content") or ""))
        else:
            txt = _clean_whitespace(str(val))
        if not txt or len(txt) < 25:
            continue
        lower = txt.lower()
        if any(p in lower for p in ("not clearly specified", "insufficient evidence", "not reported in")):
            continue
        m_page = re.search(r"\(p\.?\s*(\d+)\)", txt, re.I)
        pnum = int(m_page.group(1)) if m_page else None
        # Strip inline raw refs like [1, p. 2] or noise if overly verbose, take crisp first 2 sentences
        sents = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", txt)
        concise = " ".join(sents[:2]).strip()
        if len(concise) > 280:
            concise = concise[:277].rsplit(" ", 1)[0].rstrip(".,;:") + "..."
        return concise, pnum
    return None


def _ensure_citation(text: str, page: Optional[int]) -> str:
    clean = _clean_whitespace(text)
    if not clean:
        return clean
    if page and not re.search(rf"\bp\.?\s*{page}\b", clean, re.I):
        clean = clean.rstrip(".") + f" (p. {page})."
    return clean


def build_paper_evidence_profile(
    record: Dict[str, Any],
    ref_number: int = 1,
    objective: str = "",
    summary: Optional[Dict[str, Any]] = None,
    excerpts_text: str = "",
) -> Dict[str, Any]:
    """
    Independently build a rich, concise, page-cited evidence profile for a single paper
    from pre-computed summaries (if any) AND full extracted pages/sections.
    Never leaves papers blank just because /summarize was not run first.
    """
    from backend.db.database import get_paper_summary

    paper_id = str(record.get("id") or "")
    raw_text = str(record.get("original_text") or record.get("cleaned_text") or "").strip()
    secs = record.get("sections") or []
    units = record.get("units") or []
    if len(raw_text) < 400 and units:
        unit_blocks: List[str] = []
        for u in units:
            pstart = u.get("pageStart") or u.get("unitIndex") or 1
            utxt = str(u.get("text") or "").strip()
            if utxt:
                unit_blocks.append(f"--- Page {pstart} ---\n{utxt}")
        if unit_blocks:
            raw_text = "\n\n".join(unit_blocks)
    if len(raw_text) < 400 and secs:
        sec_blocks: List[str] = []
        for sec in secs:
            pstart = sec.get("page_start") or 1
            heading = sec.get("heading") or sec.get("section_type") or ""
            content = str(sec.get("content") or "").strip()
            if content:
                sec_blocks.append(f"--- Page {pstart} ---\n{heading}\n{content}")
        if sec_blocks:
            raw_text = "\n\n".join(sec_blocks)
    if len(raw_text) < 200:
        extra = "\n".join(
            part for part in (
                str(record.get("abstract") or "").strip(),
                str(record.get("methodology") or "").strip(),
                " ".join(record.get("limitations") or []),
                " ".join(record.get("keyFindings") or []),
                excerpts_text.strip(),
            )
            if part
        )
        if extra:
            raw_text = f"--- Page 1 ---\n{extra}"
    user_id = record.get("userId")
    if summary is None and paper_id and user_id is not None:
        summary = get_paper_summary(paper_id, user_id)

    bib = extract_bibliographic_metadata(record, raw_text=raw_text)
    title = bib["title"]
    pages = split_clean_pages(raw_text)
    total_pages = len(pages)

    head_text = "\n".join(txt for _, txt in pages[:2]) if pages else raw_text[:4000]
    lifecycle_stage, primary_domain = _classify_lifecycle_and_domain(title, head_text)
    is_serving_only = "serving" in lifecycle_stage.lower() or "memory management" in lifecycle_stage.lower()

    # Build sentence index across all non-reference pages
    sentence_bank: List[Tuple[int, str, str]] = []
    for pnum, ptxt in pages:
        sec_hint = _infer_section_hint(ptxt, pnum, total_pages)
        for sent in _split_sentences(ptxt):
            sentence_bank.append((pnum, sec_hint, sent))

    fields: Dict[str, Dict[str, Any]] = {}
    used_sentences: set[str] = set()

    for field_name, spec in _FIELD_SPECS.items():
        # Handle genuinely inapplicable fields cleanly
        if is_serving_only and field_name == "trainingProcedure":
            # Double check if paper actually trains anything
            has_train = any(re.search(r"\b(we fine-?tune|we pre-?train|our training)\b", s, re.I) for _, _, s in sentence_bank[:40])
            if not has_train:
                fields[field_name] = {
                    "text": "Not applicable (inference-time serving system; optimizes KV-cache memory without model training).",
                    "page": 1 if pages else None,
                    "origin": "not_applicable",
                }
                continue

        # Score candidate sentences from actual paper text first so every paper gets rich, distinct, page-cited facts
        ranked_sents: List[Tuple[float, int, str, str]] = []
        for pnum, sec_hint, sent in sentence_bank:
            raw_sc = _score_sentence(
                sent,
                spec["cues"],
                spec["anti_cues"],
                sec_hint,
                spec["section_types"],
                is_serving_only,
            )
            if raw_sc >= 2.2:
                rank_sc = raw_sc * 0.55 if sent in used_sentences else raw_sc
                ranked_sents.append((rank_sc, pnum, sec_hint, sent))
        ranked_sents.sort(key=lambda x: (-x[0], x[1]))

        best_from_text: Optional[Tuple[str, int, str]] = None
        if ranked_sents:
            chosen: List[Tuple[int, str]] = []
            for _, pnum, _, s in ranked_sents:
                if any(s[:40].lower() == prev[1][:40].lower() for prev in chosen):
                    continue
                chosen.append((pnum, s))
                used_sentences.add(s)
                if len(chosen) >= 2 or len(" ".join(c[1] for c in chosen)) > 210:
                    break
            combined = " ".join(c[1].rstrip(".") + "." for c in chosen).strip()
            if len(combined) > 280:
                combined = combined[:277].rsplit(" ", 1)[0].rstrip(".,;:") + "..."
            best_from_text = (_ensure_citation(combined, chosen[0][0]), chosen[0][0], "author_reported")

        # Also check pre-computed summary if text extraction wasn't strong enough
        summary_hit = _extract_summary_field(summary, spec["summary_keys"], field_name)

        if best_from_text and (not summary_hit or len(best_from_text[0]) >= 55):
            txt, pg, orig = best_from_text
            fields[field_name] = {"text": txt, "page": pg, "origin": orig}
        elif summary_hit:
            stxt, spg = summary_hit
            fields[field_name] = {
                "text": _ensure_citation(stxt, spg or (1 if pages else None)),
                "page": spg or (1 if pages else None),
                "origin": "extracted_summary",
            }
        elif best_from_text:
            txt, pg, orig = best_from_text
            fields[field_name] = {"text": txt, "page": pg, "origin": orig}
        else:
            # Explicit absence check after scanning relevant sections
            if field_name in ("futureWork", "authorLimitations") and len(pages) > 0:
                fields[field_name] = {
                    "text": "Not reported in the paper.",
                    "page": None,
                    "origin": "not_reported",
                }
            elif is_serving_only and field_name in ("datasetSize",):
                fields[field_name] = {
                    "text": "Not applicable (uses serving workload traces rather than a training corpus).",
                    "page": None,
                    "origin": "not_applicable",
                }
            else:
                fields[field_name] = {
                    "text": "Not reported in the paper.",
                    "page": None,
                    "origin": "not_reported",
                }

    # Extract compact paper strengths specifically without borrowing from other papers
    # Ensure authorStrengths differs clearly from weaknesses/limitations
    if fields["authorStrengths"]["origin"] == "not_reported" and fields["reportedResults"]["origin"] != "not_reported":
        fields["authorStrengths"] = {
            "text": fields["reportedResults"]["text"],
            "page": fields["reportedResults"]["page"],
            "origin": "author_reported",
        }

    # Count factual numeric statements and evidence density for ranking grounding
    numeric_claims = sum(
        1
        for f in fields.values()
        if f["origin"] in ("author_reported", "extracted_summary")
        and re.search(r"\d+(?:\.\d+)?\s*(?:%|x\b|ms\b|gb\b|b\b|m\b|k\b)", f["text"], re.I)
    )
    reported_count = sum(1 for f in fields.values() if f["origin"] in ("author_reported", "extracted_summary"))

    return {
        "paperId": paper_id,
        "refNumber": ref_number,
        "title": title,
        "bibliographic": bib,
        "lifecycleStage": lifecycle_stage,
        "primaryDomain": primary_domain,
        "isServingOnly": is_serving_only,
        "pageCount": total_pages,
        "fields": fields,
        "evidenceCoverage": round(reported_count / max(len(fields), 1), 3),
        "numericClaimCount": numeric_claims,
        "sentenceBankSize": len(sentence_bank),
    }


def analyze_domain_comparability(profiles: List[Dict[str, Any]], objective: str = "") -> Dict[str, Any]:
    """
    Determine whether the selected papers share the same task/metrics or span heterogeneous
    lifecycle stages, and document fair vs non-comparable dimensions clearly.
    """
    if not profiles:
        return {
            "sharedDomain": "No papers selected",
            "heterogeneityLevel": "unknown",
            "heterogeneityWarning": "",
            "fairComparisonDimensions": [],
            "nonComparableDimensions": [],
            "pairwiseNotes": [],
        }

    domains = {p["primaryDomain"] for p in profiles}
    stages = [p["lifecycleStage"] for p in profiles]
    unique_stages = list(dict.fromkeys(stages))

    if len(domains) == 1 and len(unique_stages) <= 2:
        shared_domain = next(iter(domains))
        if len(unique_stages) == 1:
            het_level = "homogeneous"
            warning = ""
        else:
            het_level = "partially_related"
            warning = (
                f"The selected papers share the {shared_domain} domain but target somewhat different sub-problems "
                f"({'; '.join(unique_stages)}). Compare task-specific metrics cautiously."
            )
    elif len(domains) == 1:
        shared_domain = next(iter(domains))
        het_level = "heterogeneous"
        warning = (
            f"Heterogeneous corpus within {shared_domain}: these {len(profiles)} papers solve distinct problems "
            f"across different stages of the model lifecycle ({'; '.join(unique_stages)}). "
            "Direct head-to-head benchmark score comparisons are invalid because each paper evaluates a different task or system layer."
        )
    else:
        shared_domain = "Mixed Research Domains (" + ", ".join(sorted(domains)[:3]) + ")"
        het_level = "heterogeneous"
        warning = (
            "Selected papers span distinct research domains and evaluation tasks. "
            "Only high-level methodology rigor, reproducibility, and target-domain impact can be compared directly."
        )

    fair_dims = [
        "Research problem, lifecycle target, and stated objective",
        "Methodological mechanism and engineering/algorithmic novelty",
        "Experimental rigor (baselines, ablations, and reproducibility detail)",
        "Author-reported limitations and deployment constraints",
    ]
    non_comparable_dims: List[str] = []
    pairwise_notes: List[str] = []

    has_peft = any("fine-tuning" in s.lower() or "peft" in s.lower() for s in stages)
    has_serving = any("serving" in s.lower() for s in stages)
    has_rlhf = any("alignment" in s.lower() or "rlhf" in s.lower() for s in stages)
    has_math = any("math" in s.lower() for s in stages)
    has_pretrain = any("pre-training" in s.lower() for s in stages)

    if has_peft and has_serving:
        pairwise_notes.append(
            "Efficiency comparison note: LoRA reduces training-time optimizer memory and trainable weights via low-rank adapters, "
            "whereas PagedAttention eliminates inference-time KV-cache fragmentation in serving engines. They optimize complementary stages rather than competing on the same benchmark."
        )
    if has_math:
        pairwise_notes.append(
            "Benchmark scope note: Mathematical reasoning evaluations (e.g., MATH / GSM8K / GRPO gains in DeepSeekMath) "
            "measure domain-specialized reasoning and should not be compared against general human-preference win rates or serving throughput."
        )
    if has_rlhf and has_pretrain:
        pairwise_notes.append(
            "Lifecycle distinction: Pre-training / compact-model reports focus on base capability scaling per parameter, "
            "whereas RLHF alignment work optimizes human instruction-following quality and harmlessness after pre-training."
        )

    if het_level == "heterogeneous":
        non_comparable_dims.extend([
            "Raw quantitative benchmark scores across different tasks (e.g., GSM8K accuracy vs. serving throughput vs. human win-rate)",
            "Training dataset sizes when comparing model-training papers against inference-only serving systems",
        ])

    return {
        "sharedDomain": shared_domain,
        "lifecycleStages": unique_stages,
        "heterogeneityLevel": het_level,
        "heterogeneityWarning": warning,
        "fairComparisonDimensions": fair_dims,
        "nonComparableDimensions": non_comparable_dims,
        "pairwiseNotes": pairwise_notes,
    }


def _normalize_criterion_weights(criteria: List[str]) -> Tuple[List[Dict[str, Any]], bool]:
    """Return explicit normalized criterion definitions summing to 100%."""
    clean = [c.strip() for c in criteria if c and c.strip()]
    if any(c.lower() == "overall research contribution" for c in clean) and len(clean) == 1:
        specs = []
        for name, wt in OVERALL_CONTRIBUTION_WEIGHTS.items():
            specs.append({
                "criterion": name,
                "weight": round(wt * 100, 1),
                "weightFraction": wt,
                "assessmentType": "qualitative_assessment" if name.lower() in _QUALITATIVE_CRITERIA else "evidence_metric",
            })
        return specs, False

    if not clean:
        # Objective-driven default criteria when objective is concrete (e.g. "Clinical note classification with high F1 and AUROC")
        defaults = [
            ("Objective alignment", 0.35, "evidence_metric"),
            ("Experimental strength", 0.30, "evidence_metric"),
            ("Methodological quality", 0.20, "qualitative_assessment"),
            ("Practical applicability", 0.15, "qualitative_assessment"),
        ]
        return [
            {"criterion": c, "weight": round(w * 100, 1), "weightFraction": w, "assessmentType": t}
            for c, w, t in defaults
        ], True

    n = len(clean)
    base_w = round(100.0 / n, 1)
    specs = []
    for idx, c in enumerate(clean):
        w_pct = base_w if idx < n - 1 else round(100.0 - base_w * (n - 1), 1)
        is_qual = c.lower() in _QUALITATIVE_CRITERIA
        specs.append({
            "criterion": c,
            "weight": w_pct,
            "weightFraction": round(w_pct / 100.0, 4),
            "assessmentType": "qualitative_assessment" if is_qual else "evidence_metric",
        })
    return specs, False


def _score_single_criterion(
    profile: Dict[str, Any],
    criterion: str,
    objective_tokens: set[str],
) -> Tuple[float, str, Optional[int]]:
    f = profile["fields"]
    clow = criterion.lower()
    blob_all = " ".join(v["text"] for v in f.values() if v["origin"] in ("author_reported", "extracted_summary")).lower()

    if "efficiency" in clow or "resource" in clow or "cost" in clow or "speed" in clow or "memory" in clow:
        cand = f["reportedResults"] if re.search(r"(memory|throughput|vram|parameter|latency|speedup|reduction|smaller|\dx\b)", f["reportedResults"]["text"], re.I) else f["methodology"]
        hits = len(re.findall(r"\b(memory|throughput|latency|efficiency|parameter|low-rank|paged|vram|cost|compact|3\.8b|\d+x|0\.\d+%|reduction)\b", blob_all))
        score = min(94.0, 45.0 + min(hits, 7) * 6.5 + (6.0 if cand["origin"] != "not_reported" else 0.0))
        pg = cand["page"]
        just = f"Resource/efficiency evidence cited ({cand['text'][:125]})"
        return round(score, 1), just, pg

    if "experiment" in clow or "rigor" in clow or "evaluation" in clow:
        has_ds = f["datasets"]["origin"] in ("author_reported", "extracted_summary")
        has_base = f["baselines"]["origin"] in ("author_reported", "extracted_summary")
        has_met = f["evaluationMetrics"]["origin"] in ("author_reported", "extracted_summary")
        has_res = f["reportedResults"]["origin"] in ("author_reported", "extracted_summary")
        score = 32.0 + (15.0 if has_ds else 0.0) + (15.0 if has_base else 0.0) + (14.0 if has_met else 0.0) + (16.0 if has_res else 0.0) + min(profile["numericClaimCount"], 4) * 1.5
        cand = f["reportedResults"] if has_res else f["experimentalSetup"]
        just = f"Datasets/baselines/metrics coverage: {int(has_ds)+int(has_base)+int(has_met)+int(has_res)}/4 ({cand['text'][:115]})"
        return round(min(score, 96.0), 1), just, cand["page"]

    if "performance" in clow or "accuracy" in clow or "metric" in clow or "result" in clow:
        res = f["reportedResults"]
        has_res = res["origin"] in ("author_reported", "extracted_summary")
        score = 42.0 + (28.0 if has_res else 0.0) + min(profile["numericClaimCount"], 5) * 4.5
        just = f"Quantitative outcomes within its task ({res['text'][:120]})" if has_res else "Limited reported benchmark numbers in extracted text."
        return round(min(score, 95.0), 1), just, res["page"]

    if "reproduc" in clow or "open" in clow or "availability" in clow:
        has_setup = f["experimentalSetup"]["origin"] in ("author_reported", "extracted_summary")
        has_ds = f["datasets"]["origin"] in ("author_reported", "extracted_summary")
        has_alg = f["algorithms"]["origin"] in ("author_reported", "extracted_summary")
        code_hit = 10.0 if re.search(r"\b(github|open[- ]?source|publicly available|weights|hyperparameter|checkpoint)\b", blob_all) else 0.0
        score = 35.0 + (18.0 if has_setup else 0.0) + (16.0 if has_ds else 0.0) + (12.0 if has_alg else 0.0) + code_hit
        cand = f["experimentalSetup"] if has_setup else f["datasets"]
        just = f"Setup & artifact transparency ({cand['text'][:115]})"
        return round(min(score, 95.0), 1), just, cand["page"]

    if "novelty" in clow or "method" in clow or "contribution" in clow or "impact" in clow:
        has_m = f["methodology"]["origin"] in ("author_reported", "extracted_summary")
        has_c = f["mainContribution"]["origin"] in ("author_reported", "extracted_summary")
        has_alg = f["algorithms"]["origin"] in ("author_reported", "extracted_summary")
        score = 48.0 + (16.0 if has_m else 0.0) + (16.0 if has_c else 0.0) + (8.0 if has_alg else 0.0) + min(profile["numericClaimCount"], 4) * 1.2
        cand = f["mainContribution"] if has_c else f["methodology"]
        just = f"Qualitative synthesis of reported contribution & method ({cand['text'][:115]})"
        return round(min(score, 93.0), 1), just, cand["page"]

    # Default: objective alignment or custom user criterion
    crit_tokens = {w.lower() for w in re.findall(r"[A-Za-z0-9\-]{3,}", criterion)}
    target_tokens = objective_tokens | crit_tokens
    overlap = sum(1 for t in target_tokens if t in blob_all)
    overlap_ratio = overlap / max(len(target_tokens), 1)
    base_cov = profile["evidenceCoverage"] * 45.0
    score = 38.0 + base_cov + min(overlap_ratio * 35.0, 30.0) + min(profile["numericClaimCount"], 3) * 2.0
    cand = f["researchObjective"] if f["researchObjective"]["origin"] != "not_reported" else f["methodology"]
    just = f"Term & evidence match against '{criterion}' ({cand['text'][:110]})"
    return round(min(score, 95.0), 1), just, cand["page"]


def score_papers_with_criteria(
    profiles: List[Dict[str, Any]],
    objective: str,
    criteria: Optional[List[str]] = None,
    comparability: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Transparently rank papers ONLY when objective is non-ambiguous (or criteria are supplied)
    and sufficient evidence exists. Every score documents its criterion, % weight, calculation,
    supporting page citation, and metric vs qualitative nature.
    """
    assessment = assess_comparison_objective(objective, criteria)
    if assessment["clarificationRequired"]:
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
                "Ranking withheld because no evaluation criteria were defined for a broad objective. "
                "Please select concrete criteria or choose 'Overall research contribution'."
            ),
            "rankedPapers": [],
        }

    if not profiles:
        return {
            "sufficientEvidence": False,
            "rankingSkipped": True,
            "clarificationRequired": False,
            "insufficientReason": "No papers were available to evaluate.",
            "criteriaWeights": [],
            "scoringMethodology": "",
            "rankedPapers": [],
        }

    avg_coverage = sum(p["evidenceCoverage"] for p in profiles) / len(profiles)
    if avg_coverage < 0.25:
        return {
            "sufficientEvidence": False,
            "rankingSkipped": True,
            "clarificationRequired": False,
            "insufficientReason": (
                "Insufficient extracted evidence across the selected papers (average structured coverage "
                f"{round(avg_coverage * 100)}%). Re-extract papers before ranking."
            ),
            "criteriaWeights": [],
            "scoringMethodology": "",
            "rankedPapers": [],
        }

    criteria_specs, inferred_from_objective = _normalize_criterion_weights(criteria or [])
    obj_tokens = {
        w.lower()
        for w in re.findall(r"[A-Za-z0-9\-]{3,}", objective or "")
        if w.lower() not in _AMBIGUOUS_OBJECTIVE_TOKENS
    }

    ranked: List[Dict[str, Any]] = []
    for prof in profiles:
        breakdown: List[Dict[str, Any]] = []
        weighted_total = 0.0
        metric_scores: List[float] = []
        qual_scores: List[float] = []

        for cspec in criteria_specs:
            raw_score, justification, page = _score_single_criterion(prof, cspec["criterion"], obj_tokens)
            contrib = round(raw_score * cspec["weightFraction"], 2)
            weighted_total += contrib
            if cspec["assessmentType"] == "evidence_metric":
                metric_scores.append(raw_score)
            else:
                qual_scores.append(raw_score)
            breakdown.append({
                "criterion": cspec["criterion"],
                "weightPct": cspec["weight"],
                "score": raw_score,
                "weightedContribution": contrib,
                "assessmentType": cspec["assessmentType"],
                "justification": _ensure_citation(justification, page),
                "page": page,
            })

        total_score = round(weighted_total, 1)
        f = prof["fields"]
        ranked.append({
            "paperId": prof["paperId"],
            "refNumber": prof["refNumber"],
            "title": prof["title"],
            "lifecycleStage": prof["lifecycleStage"],
            "overallScore": total_score,
            "evidenceScore": round(sum(metric_scores) / len(metric_scores), 1) if metric_scores else total_score,
            "qualitativeScore": round(sum(qual_scores) / len(qual_scores), 1) if qual_scores else total_score,
            "breakdown": breakdown,
            "formulaSummary": " + ".join(f"{b['weightPct']}%*{b['score']}" for b in breakdown) + f" = {total_score}",
            "justification": (
                f"[{prof['refNumber']}] ({prof['lifecycleStage']}) scored {total_score}/100 across "
                f"{len(breakdown)} weighted criteria. Objective match: {f['researchObjective']['text'][:115]}"
            ),
            "strengthsSummary": f["authorStrengths"]["text"],
            "gapsSummary": f["authorLimitations"]["text"],
        })

    ranked.sort(key=lambda r: (-r["overallScore"], r["refNumber"]))
    for idx, item in enumerate(ranked, 1):
        item["rank"] = idx

    het_note = ""
    if comparability and comparability.get("heterogeneityLevel") == "heterogeneous":
        het_note = (
            " Note: Because selected papers target different research tasks/lifecycle stages, "
            "scores reflect within-task experimental rigor and alignment with selected criteria rather than direct cross-benchmark dominance."
        )

    mode_desc = (
        "criteria derived from the specific research objective"
        if inferred_from_objective
        else "user-selected criteria with normalized documented weights"
    )
    return {
        "sufficientEvidence": True,
        "rankingSkipped": False,
        "clarificationRequired": False,
        "insufficientReason": "",
        "criteriaWeights": criteria_specs,
        "scoringMethodology": (
            f"Transparent weighted rubric ({mode_desc}): "
            + ", ".join(f"{c['criterion']} ({c['weight']}% — {c['assessmentType'].replace('_', ' ')})" for c in criteria_specs)
            + "." + het_note
        ),
        "rankedPapers": ranked,
    }


def extract_author_limitations_and_future_work(profiles: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """
    Separate author-documented limitations and explicit future work strictly from paper text,
    with page citations and zero fabricated generic clichés.
    """
    author_limits: List[Dict[str, Any]] = []
    explicit_future: List[Dict[str, Any]] = []

    for prof in profiles:
        ref = prof["refNumber"]
        title = prof["title"]
        lim = prof["fields"]["authorLimitations"]
        fut = prof["fields"]["futureWork"]
        if lim["origin"] in ("author_reported", "extracted_summary"):
            author_limits.append({
                "refNumber": ref,
                "paperId": prof["paperId"],
                "paperTitle": title,
                "statement": lim["text"],
                "page": lim["page"],
                "origin": "author_reported",
            })
        if fut["origin"] in ("author_reported", "extracted_summary"):
            explicit_future.append({
                "refNumber": ref,
                "paperId": prof["paperId"],
                "paperTitle": title,
                "statement": fut["text"],
                "page": fut["page"],
                "origin": "author_reported",
            })

    return {
        "authorReportedLimitations": author_limits,
        "explicitFutureWork": explicit_future,
    }
