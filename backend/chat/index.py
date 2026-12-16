"""
Per-user paper index for retrieval: page-aware chunks plus embeddings, stored in SQLite.

- Chunks come from the user's own stored PDFs (PyMuPDF text, page by page), so every chunk
  carries real page numbers and a detected section name.
- Embeddings are computed once per paper and persisted; a paper is re-indexed only when its
  file signature (size, mtime, chunker version, embedding backend) changes. Deleting a paper cascades to its chunks.
- Only papers owned by the requesting user are ever indexed or searched.
"""
import logging
import re
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Collection, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pymupdf

from backend.chat import embeddings
from backend.chat.embeddings import EmbeddingsUnavailable  # re-exported for callers
from backend.db.database import get_db_connection
from backend.services.section_detector import classify_heading
from backend.services.text_cleaner import normalize_ligatures, remove_dehyphenation

logger = logging.getLogger(__name__)

CHUNKER_VERSION = "v1"
CHUNK_WORDS = 220
CHUNK_OVERLAP_WORDS = 40
MAX_PAGES_INDEXED = 120
# Chunks from these sections are kept out of retrieval; they add noise, not evidence.
EXCLUDED_SECTIONS = {"references"}
SECTION_SEPARATOR = "|"

STATUS_READY = "ready"
STATUS_NO_TEXT = "no_text"
STATUS_FAILED = "failed"


@dataclass
class Chunk:
    chunk_id: str
    paper_id: str
    paper_title: str
    section: str
    page_start: int
    page_end: int
    text: str
    score: float = 0.0
    location_label: str = ""
    location_type: str = "pdf_page"

    def formatted_location(self) -> str:
        if self.location_label:
            return self.location_label
        return f"p. {self.page_start}" if self.page_start == self.page_end else f"pp. {self.page_start}-{self.page_end}"


# ---------------------------------------------------------------------------
# Embeddings (backend chosen in backend/chat/embeddings.py)
# ---------------------------------------------------------------------------
def embed_texts(texts: Sequence[str]) -> np.ndarray:
    """L2-normalised embeddings of document chunks (a dot product is cosine similarity)."""
    return embeddings.embed_documents(texts)


# ---------------------------------------------------------------------------
# Chunking
# ---------------------------------------------------------------------------
_WORD_SPLIT = re.compile(r"\S+")


def _clean_page_text(text: str) -> str:
    return remove_dehyphenation(normalize_ligatures(text or ""))


def chunk_pdf(pdf_path: str) -> List[Dict[str, Any]]:
    """
    Splits a PDF into overlapping word-window chunks that keep page numbers and section names.
    Returns [] when the PDF has no extractable text (for example a scanned image).
    """
    doc = pymupdf.open(stream=Path(pdf_path).read_bytes(), filetype="pdf")
    words: List[Tuple[str, int, str]] = []  # (word, page_number, section)
    try:
        section = "body"
        for page_index in range(min(len(doc), MAX_PAGES_INDEXED)):
            page_no = page_index + 1
            text = _clean_page_text(doc[page_index].get_text("text"))
            for line in text.splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                if len(stripped) <= 80:
                    detected = classify_heading(stripped)
                    if detected:
                        section = detected
                        continue  # a heading line is a label, not body text
                for match in _WORD_SPLIT.finditer(stripped):
                    words.append((match.group(0), page_no, section))
    finally:
        doc.close()

    chunks: List[Dict[str, Any]] = []
    step = CHUNK_WORDS - CHUNK_OVERLAP_WORDS
    for start in range(0, len(words), step):
        window = words[start:start + CHUNK_WORDS]
        if len(window) < 25 and chunks:
            break  # a tiny tail adds nothing over the previous overlap
        # A chunk can straddle headings, so record every section it covers (in order).
        covered = list(dict.fromkeys(w[2] for w in window))
        if all(name in EXCLUDED_SECTIONS for name in covered):
            continue
        section_name = SECTION_SEPARATOR.join(n for n in covered if n not in EXCLUDED_SECTIONS)
        chunks.append(
            {
                "section": section_name,
                "page_start": window[0][1],
                "page_end": window[-1][1],
                "text": " ".join(w[0] for w in window),
                "location_label": f"p. {window[0][1]}" if window[0][1] == window[-1][1] else f"pp. {window[0][1]}-{window[-1][1]}",
                "location_type": "pdf_page",
            }
        )
        if start + CHUNK_WORDS >= len(words):
            break
    return chunks


def chunk_document(
    file_path: str,
    file_type: Optional[str] = None,
    extracted_doc: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Chunks any supported document format cleanly into overlapping chunks preserving format-specific
    locations (PDF pages, DOCX headings/paragraphs, PPTX slides, XLSX sheet cell ranges, CSV rows, MD/TXT sections).
    Reuses already-extracted units/pages when `extracted_doc` is supplied to avoid redundant file reads.
    """
    detected_type = (file_type or Path(file_path).suffix.lstrip(".") or "pdf").lower()
    if detected_type == "pdf":
        if extracted_doc and extracted_doc.get("pages"):
            words: List[Tuple[str, int, str]] = []
            section = "body"
            for page in extracted_doc["pages"][:MAX_PAGES_INDEXED]:
                page_no = int(page.get("page_num") or page.get("page_number") or 1)
                text = _clean_page_text(page.get("raw_text") or "")
                for line in text.splitlines():
                    stripped = line.strip()
                    if not stripped:
                        continue
                    if len(stripped) <= 80:
                        detected = classify_heading(stripped)
                        if detected:
                            section = detected
                            continue
                    for match in _WORD_SPLIT.finditer(stripped):
                        words.append((match.group(0), page_no, section))
            chunks: List[Dict[str, Any]] = []
            step = CHUNK_WORDS - CHUNK_OVERLAP_WORDS
            for start in range(0, len(words), step):
                window = words[start : start + CHUNK_WORDS]
                if len(window) < 25 and chunks:
                    break
                covered = list(dict.fromkeys(w[2] for w in window))
                if all(name in EXCLUDED_SECTIONS for name in covered):
                    continue
                section_name = SECTION_SEPARATOR.join(n for n in covered if n not in EXCLUDED_SECTIONS)
                chunks.append(
                    {
                        "section": section_name,
                        "page_start": window[0][1],
                        "page_end": window[-1][1],
                        "text": " ".join(w[0] for w in window),
                        "location_label": f"p. {window[0][1]}" if window[0][1] == window[-1][1] else f"pp. {window[0][1]}-{window[-1][1]}",
                        "location_type": "pdf_page",
                    }
                )
                if start + CHUNK_WORDS >= len(words):
                    break
            return chunks
        return chunk_pdf(file_path)

    doc_bundle = extracted_doc
    if doc_bundle is None:
        from backend.services.document_extractor import extract_document_content

        doc_bundle = extract_document_content(file_path, original_filename=Path(file_path).name)

    units = doc_bundle.get("units") or []
    chunks: List[Dict[str, Any]] = []
    for unit in units:
        sec_name = (unit.get("section") or "body").lower()
        if sec_name in EXCLUDED_SECTIONS:
            continue
        loc_label = str(unit.get("locationLabel") or f"Section {unit.get('unitIndex', 1)}")
        loc_type = str(unit.get("locationType") or f"{detected_type}_unit")
        u_idx = int(unit.get("pageStart") or unit.get("unitIndex") or 1)
        txt = _clean_page_text(unit.get("text") or "")
        words = [m.group(0) for m in _WORD_SPLIT.finditer(txt)]
        if not words:
            continue
        if len(words) <= CHUNK_WORDS:
            chunks.append(
                {
                    "section": sec_name,
                    "page_start": u_idx,
                    "page_end": u_idx,
                    "text": " ".join(words),
                    "location_label": loc_label,
                    "location_type": loc_type,
                }
            )
            continue
        step = CHUNK_WORDS - CHUNK_OVERLAP_WORDS
        for start in range(0, len(words), step):
            window = words[start : start + CHUNK_WORDS]
            if len(window) < 20 and chunks and chunks[-1].get("location_label") == loc_label:
                break
            chunks.append(
                {
                    "section": sec_name,
                    "page_start": u_idx,
                    "page_end": u_idx,
                    "text": " ".join(window),
                    "location_label": loc_label,
                    "location_type": loc_type,
                }
            )
            if start + CHUNK_WORDS >= len(words):
                break
    return chunks


# ---------------------------------------------------------------------------
# Indexing
# ---------------------------------------------------------------------------
def _signature(path: Path) -> str:
    stat = path.stat()
    return f"{CHUNKER_VERSION}:{embeddings.profile().id}:{stat.st_size}:{stat.st_mtime_ns}"


def ensure_papers_indexed_batch(papers: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """
    Batch-checks SQLite `paper_index` signatures in a single query before falling back
    to `ensure_paper_indexed` only for stale/unindexed documents.
    """
    out: Dict[str, Dict[str, Any]] = {}
    if not papers:
        return out
    pids = [p["id"] for p in papers]
    placeholders = ",".join("?" for _ in pids)
    rows_by_id: Dict[str, Dict[str, Any]] = {}
    with get_db_connection() as conn:
        for r in conn.execute(
            f"SELECT paper_id, signature, status, chunk_count, detail FROM paper_index WHERE paper_id IN ({placeholders})",
            pids,
        ).fetchall():
            rows_by_id[r["paper_id"]] = dict(r)

    for p in papers:
        pid = p["id"]
        fp = p.get("path")
        path = Path(fp) if fp else None
        if not path or not path.is_file():
            out[pid] = {"status": STATUS_FAILED, "chunk_count": 0, "detail": "The original document is no longer on the server."}
            continue
        sig = _signature(path)
        cached_row = rows_by_id.get(pid)
        if cached_row and cached_row["signature"] == sig:
            out[pid] = {
                "status": cached_row["status"],
                "chunk_count": cached_row["chunk_count"],
                "detail": cached_row["detail"],
            }
        else:
            out[pid] = ensure_paper_indexed(pid, fp, file_type=p.get("fileType"))
    return out


def ensure_paper_indexed(
    paper_id: str,
    pdf_path: Optional[str],
    file_type: Optional[str] = None,
    extracted_doc: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Makes sure a document's chunks are indexed and current. Returns {"status", "chunk_count", "detail"}.
    Does nothing (no embedding work) when the stored signature already matches the file.
    """
    path = Path(pdf_path) if pdf_path else None
    if not path or not path.is_file():
        return {"status": STATUS_FAILED, "chunk_count": 0, "detail": "The original document is no longer on the server."}

    signature = _signature(path)
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT signature, status, chunk_count, detail FROM paper_index WHERE paper_id = ?", (paper_id,)
        ).fetchone()
        if row and row["signature"] == signature:
            return {"status": row["status"], "chunk_count": row["chunk_count"], "detail": row["detail"]}

    detected_type = (file_type or path.suffix.lstrip(".") or "pdf").lower()
    status, detail, rows = STATUS_READY, None, []
    try:
        chunks = chunk_document(str(path), file_type=detected_type, extracted_doc=extracted_doc)
        if not chunks:
            status, detail = (
                STATUS_NO_TEXT,
                "No readable text was found (the PDF may be a scanned image)."
                if detected_type == "pdf"
                else f"No readable text or tabular content was found in this {detected_type.upper()} file.",
            )
        else:
            vectors = embed_texts([c["text"] for c in chunks])
            for i, (chunk, vector) in enumerate(zip(chunks, vectors)):
                rows.append(
                    (
                        f"chk-{uuid.uuid4().hex[:12]}",
                        paper_id,
                        i,
                        chunk["section"],
                        chunk["page_start"],
                        chunk["page_end"],
                        chunk["text"],
                        vector.tobytes(),
                        chunk.get("location_label", ""),
                        chunk.get("location_type", f"{detected_type}_unit"),
                    )
                )
    except EmbeddingsUnavailable:
        raise
    except Exception:
        logger.exception("Indexing failed for paper %s (%s)", paper_id, detected_type)
        status, detail = STATUS_FAILED, f"The {detected_type.upper()} document could not be read for analysis."

    _invalidate_cache(paper_id)
    with get_db_connection() as conn:
        conn.execute("DELETE FROM paper_chunks WHERE paper_id = ?", (paper_id,))
        if rows:
            conn.executemany(
                "INSERT INTO paper_chunks (id, paper_id, chunk_index, section, page_start, page_end, text, embedding, location_label, location_type) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
        conn.execute(
            "INSERT INTO paper_index (paper_id, signature, status, chunk_count, detail) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(paper_id) DO UPDATE SET signature = excluded.signature, status = excluded.status, "
            "chunk_count = excluded.chunk_count, detail = excluded.detail",
            (paper_id, signature, status, len(rows), detail),
        )
        conn.commit()
    return {"status": status, "chunk_count": len(rows), "detail": detail}


# ---------------------------------------------------------------------------
# In-memory chunk & matrix cache (keyed by paper_id + current index signature)
# ---------------------------------------------------------------------------
_CACHE_LOCK = threading.Lock()
_CHUNK_CACHE: Dict[str, Tuple[str, List[Tuple[str, str, int, int, str, str, str]], np.ndarray]] = {}
_MAX_CACHED_PAPERS = 64


def invalidate_paper_cache(paper_id: str) -> None:
    _invalidate_cache(paper_id)


def _invalidate_cache(paper_id: str) -> None:
    with _CACHE_LOCK:
        _CHUNK_CACHE.pop(paper_id, None)


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------
def _load_paper_chunks(paper_id: str, title: str) -> Tuple[List[Chunk], Optional[np.ndarray]]:
    with get_db_connection() as conn:
        sig_row = conn.execute("SELECT signature FROM paper_index WHERE paper_id = ?", (paper_id,)).fetchone()
        sig = sig_row["signature"] if sig_row else ""
        with _CACHE_LOCK:
            cached = _CHUNK_CACHE.get(paper_id)
            if cached and cached[0] == sig:
                raw_meta, matrix = cached[1], cached[2]
                chunks = [
                    Chunk(cid, paper_id, title, sec, ps, pe, txt, 0.0, loc_lbl, loc_type)
                    for cid, sec, ps, pe, txt, loc_lbl, loc_type in raw_meta
                ]
                return chunks, matrix

        rows = conn.execute(
            "SELECT id, section, page_start, page_end, text, embedding, "
            "COALESCE(location_label, '') AS location_label, COALESCE(location_type, 'pdf_page') AS location_type "
            "FROM paper_chunks WHERE paper_id = ? ORDER BY chunk_index",
            (paper_id,),
        ).fetchall()
    if not rows:
        return [], None
    raw_meta = [
        (r["id"], r["section"], r["page_start"], r["page_end"], r["text"], r["location_label"], r["location_type"])
        for r in rows
    ]
    matrix = np.vstack([np.frombuffer(r["embedding"], dtype=np.float32) for r in rows])
    with _CACHE_LOCK:
        if len(_CHUNK_CACHE) >= _MAX_CACHED_PAPERS:
            _CHUNK_CACHE.clear()
        _CHUNK_CACHE[paper_id] = (sig, raw_meta, matrix)
    chunks = [
        Chunk(cid, paper_id, title, sec, ps, pe, txt, 0.0, loc_lbl, loc_type)
        for cid, sec, ps, pe, txt, loc_lbl, loc_type in raw_meta
    ]
    return chunks, matrix


def search(
    query: str,
    papers: Sequence[Dict[str, Any]],
    per_paper_k: int,
    total_k: int,
    section_hints: Optional[Collection[str]] = None,
) -> List[Chunk]:
    """
    Cosine-similarity search over the given papers (each {"id", "title"}); all must already be
    indexed. Takes the top per_paper_k chunks from each paper so comparisons see every paper,
    then keeps the best total_k overall. Scores are attached to each chunk.

    Structural questions ("what are the limitations?") barely resemble the text of the section
    they ask about, so chunks whose detected section is in section_hints get the backend's section_boost added.
    """
    query_vec = embeddings.embed_query(query)
    boost = embeddings.profile().section_boost
    hints = set(section_hints or ())
    picked: List[Chunk] = []
    for paper in papers:
        chunks, matrix = _load_paper_chunks(paper["id"], paper["title"])
        if matrix is None:
            continue
        scores = matrix @ query_vec
        if hints:
            scores = scores + np.array(
                    [boost if hints & set(c.section.split(SECTION_SEPARATOR)) else 0.0 for c in chunks],
                    dtype=np.float32,
                )
        for idx in np.argsort(-scores)[:per_paper_k]:
            chunk = chunks[int(idx)]
            chunk.score = float(scores[int(idx)])
            picked.append(chunk)
    picked.sort(key=lambda c: c.score, reverse=True)
    return picked[:total_k]


def topic_support_inputs(topical_phrase: str, papers: Sequence[Dict[str, Any]]) -> Tuple[str, float]:
    """
    For the topic-support check: the lower-cased text of the given (already indexed) papers and the
    best cosine similarity between the topical phrase and any of their chunks.
    """
    phrase_vec = embeddings.embed_query(topical_phrase)
    texts: List[str] = []
    best = 0.0
    for paper in papers:
        chunks, matrix = _load_paper_chunks(paper["id"], paper["title"])
        if matrix is None:
            continue
        texts.extend(c.text for c in chunks)
        best = max(best, float((matrix @ phrase_vec).max()))
    return " ".join(texts).lower(), best


def is_topic_supported(terms: Sequence[str], papers: Sequence[Dict[str, Any]], semantic_min: float) -> bool:
    """
    Fast lexical-first topic verification: checks lexical coverage over cached chunks first
    and only invokes MiniLM phrase embedding when literal coverage is below threshold.
    """
    from backend.chat import topic

    if not terms:
        return True
    texts: List[str] = []
    matrices: List[np.ndarray] = []
    for paper in papers:
        chunks, matrix = _load_paper_chunks(paper["id"], paper["title"])
        if matrix is None:
            continue
        texts.extend(c.text for c in chunks)
        matrices.append(matrix)
    corpus = " ".join(texts).lower()
    if topic.lexical_coverage(terms, corpus) > topic.LEXICAL_COVERAGE_MIN:
        return True
    if not matrices:
        return False
    phrase_vec = embeddings.embed_query(" ".join(terms))
    best = max(float((m @ phrase_vec).max()) for m in matrices)
    return best >= semantic_min


def paper_similarities(query: str, papers: Sequence[Dict[str, Any]]) -> Dict[str, float]:
    """Computes max cosine similarity per paper using a single query embedding call."""
    out: Dict[str, float] = {p["id"]: 0.0 for p in papers}
    if not papers or not (query or "").strip():
        return out
    q_vec = embeddings.embed_query(query)
    for p in papers:
        _, matrix = _load_paper_chunks(p["id"], p["title"])
        if matrix is not None:
            out[p["id"]] = float((matrix @ q_vec).max())
    return out
