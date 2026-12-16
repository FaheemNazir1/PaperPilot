"""
Deterministic Python validation for citations, page bounds, and numerical metrics.

Ensures that generated summaries, literature reviews, and comparisons do not invent
citations, out-of-range page numbers, or unsupported numerical accuracy/metric claims.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Sequence, Set

_METRIC_NUMBER_RE = re.compile(
    r"\b\d+(?:,\d{3})*(?:\.\d+)?\s*(?:%|percent|bleu|rouge(?:-[l12])?|f1(?:-score)?|auc|roc-auc|rmse|mae|ms|gb|mb|m|b|k|documents|samples|articles|queries|papers|records|instances|examples)(?!\w)",
    re.IGNORECASE,
)
_NUMERIC_TOKEN_RE = re.compile(r"\b\d+(?:,\d{3})*(?:\.\d+)?\b")
_CITATION_RE = re.compile(r"\[(\d{1,2})\]")


def extract_numbers_in_source(source_text: str) -> Set[str]:
    return {tok.replace(",", "") for tok in _NUMERIC_TOKEN_RE.findall(source_text or "")}


def verify_numbers_against_source(generated_text: str, source_text: str) -> Dict[str, Any]:
    """
    Checks metric-like numbers and dataset counts in generated_text against numbers present in source_text.
    Returns verified_metrics and unverified_numbers.
    """
    source_nums = extract_numbers_in_source(source_text)
    verified: List[str] = []
    unverified: List[str] = []

    for match in _METRIC_NUMBER_RE.finditer(generated_text or ""):
        phrase = match.group(0).strip()
        nums = [n.replace(",", "") for n in _NUMERIC_TOKEN_RE.findall(phrase)]
        if nums and all(n in source_nums for n in nums):
            if phrase not in verified:
                verified.append(phrase)
        else:
            if phrase not in unverified:
                unverified.append(phrase)

    return {
        "verifiedMetrics": verified,
        "unverifiedNumbers": unverified,
        "allNumbersVerified": len(unverified) == 0,
    }


def validate_page_citations(
    citations: Sequence[Dict[str, Any]],
    total_pages: int,
) -> List[Dict[str, Any]]:
    """Filters and normalizes page/unit citations to valid [1..total_pages] bounds while preserving locationLabel."""
    valid: List[Dict[str, Any]] = []
    seen = set()
    max_page = max(1, total_pages or 1)
    for item in citations or []:
        try:
            page = int(item.get("page", 1))
        except (TypeError, ValueError):
            continue
        if page < 1 or page > max_page:
            continue
        section = str(item.get("section") or "document").strip()
        excerpt = str(item.get("excerpt") or "").strip()[:240]
        loc_label = str(item.get("locationLabel") or "").strip()[:100]
        loc_type = str(item.get("locationType") or "").strip()[:40]
        key = (page, section.lower(), loc_label.lower())
        if key in seen:
            continue
        seen.add(key)
        entry: Dict[str, Any] = {"page": page, "section": section, "excerpt": excerpt}
        if loc_label:
            entry["locationLabel"] = loc_label
        if loc_type:
            entry["locationType"] = loc_type
        valid.append(entry)
    return valid


def verify_paper_citations(
    text: str,
    paper_ids: Sequence[str],
    paper_titles: Sequence[str],
) -> Dict[str, Any]:
    """
    Verifies every [N] citation token in text maps to a real supplied paper index [1..len(paper_ids)].
    Returns citedIndices, invalidIndices, and citationMap.
    """
    found = sorted({int(n) for n in _CITATION_RE.findall(text or "")})
    valid_map: Dict[str, Dict[str, str]] = {}
    invalid: List[int] = []

    for n in found:
        if 1 <= n <= len(paper_ids):
            valid_map[str(n)] = {
                "paperId": paper_ids[n - 1],
                "title": paper_titles[n - 1] if n - 1 < len(paper_titles) else paper_ids[n - 1],
            }
        else:
            invalid.append(n)

    return {
        "citedIndices": [int(k) for k in valid_map],
        "invalidIndices": invalid,
        "citationMap": valid_map,
        "allCitationsValid": len(invalid) == 0,
    }


def strip_invalid_citation_tokens(text: str, max_valid: int) -> str:
    """Removes out-of-range [N] citation tokens without touching valid ones."""
    def _replace(match: re.Match) -> str:
        n = int(match.group(1))
        return match.group(0) if 1 <= n <= max_valid else ""

    cleaned = _CITATION_RE.sub(_replace, text or "")
    return re.sub(r"[ \t]{2,}", " ", cleaned).strip()
