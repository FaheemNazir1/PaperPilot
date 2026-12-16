import hashlib
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel
from fastapi.responses import FileResponse

from backend.auth.firebase_auth import get_current_user, get_optional_current_user
from backend.db.database import (
    DATA_DIR,
    _sha256_file,
    create_summary_job,
    delete_paper,
    find_paper_by_hash,
    get_all_papers,
    get_owned_file_path,
    get_paper,
    get_paper_sections,
    get_paper_summary,
    get_summary_job,
    list_paper_summaries,
    list_user_file_paths,
    save_paper,
    save_paper_summary,
    update_paper_processing_state,
    update_paper_storage_metadata,
    update_summary_job,
    _fetch_sections_by_paper_id,
)
from backend.services.pdf_extractor import extract_pdf_content, read_basic_metadata
from backend.services.text_cleaner import clean_text_pipeline
from backend.services.section_detector import detect_title_and_authors, extract_key_elements, segment_sections
from backend.services import document_extractor, hierarchical_summarizer, llm_service, summarizer

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/papers", tags=["papers"])

STORAGE_DIR = DATA_DIR / "storage" / "uploads"
STORAGE_DIR.mkdir(parents=True, exist_ok=True)

# Per-file upload limit, configurable via PAPERPILOT_MAX_UPLOAD_MB (default 25 MB).
MAX_UPLOAD_MB = float(os.getenv("PAPERPILOT_MAX_UPLOAD_MB", "25"))
MAX_UPLOAD_BYTES = int(MAX_UPLOAD_MB * 1024 * 1024)
_READ_CHUNK = 1024 * 1024


def _preindex_uploaded_pdf(
    paper_id: str,
    user_id: int,
    file_path: str,
    force: bool = False,
    extracted_doc: Optional[Dict[str, Any]] = None,
) -> None:
    """
    Runs the full incremental document processing pipeline in the background:
      Extracting -> Extracted -> Embedding generation -> Indexed (or Summary generated if summary exists)
    Supports PDF, DOCX, DOC, TXT, MD, PPTX, XLSX, and CSV cleanly and reuses pre-extracted content
    when passed from `/upload` to avoid duplicate disk reads and PyMuPDF parsing.
    """
    try:
        paper = get_paper(paper_id, user_id=user_id, include_sections=False)
        if not paper:
            return
        file_hash = paper.get("contentHash") or _sha256_file(Path(file_path)) or ""
        if (
            not force
            and file_hash
            and paper.get("processedHash") == file_hash
            and paper.get("status") in ("Indexed", "Summary generated")
        ):
            return

        update_paper_processing_state(paper_id, user_id, "Extracting", processing_error="")
        extracted = extracted_doc or document_extractor.extract_document_content(
            file_path,
            original_filename=paper.get("originalFilename") or Path(file_path).name,
        )
        file_type = extracted["file_type"]
        pages = extracted["pages"]
        total_chars = sum(len(p.get("raw_text", "")) for p in pages)
        min_chars = 100 if file_type == "pdf" else 15
        if total_chars < min_chars:
            err_msg = (
                "Scanned or image-only PDF (fewer than 100 extractable characters)."
                if file_type == "pdf"
                else f"The {file_type.upper()} document has insufficient extractable text or cells."
            )
            update_paper_processing_state(paper_id, user_id, "Failed", processing_error=err_msg)
            return

        cleaned_text = (
            clean_text_pipeline(extracted["original_text"], pages)
            if file_type == "pdf"
            else re.sub(r"\n{3,}", "\n\n", extracted["original_text"]).strip()
        )
        sections = segment_sections(cleaned_text, extracted["blocks"], paper_id)
        page_1_text = (pages[0].get("raw_text") or "") if pages else ""
        if file_type == "pdf":
            detected_title, detected_authors = detect_title_and_authors(
                extracted["blocks"],
                meta_title=extracted.get("meta_title"),
                page_1_text=page_1_text,
            )
        else:
            detected_title = (extracted.get("document_title") or extracted.get("meta_title") or "").strip()
            detected_authors = list(extracted.get("authors") or [])
        key_el = extract_key_elements(sections, cleaned_text)
        best_title = detected_title if len(detected_title) > 3 else paper.get("title", "Untitled Document")
        from backend.services.paper_profiler import extract_bibliographic_metadata
        bib = extract_bibliographic_metadata(
            {
                **paper,
                "title": best_title,
                "authors": detected_authors or paper.get("authors", []),
                "filename": paper.get("originalFilename") or paper.get("file_path") or "",
            },
            raw_text=extracted["original_text"],
            blocks=extracted.get("blocks"),
            meta_creation_date=str(extracted.get("meta_creation_date") or ""),
        )

        save_paper(
            {
                **paper,
                "title": bib["title"],
                "authors": bib["authors"],
                "year": bib["year"],
                "venue": bib["venue"],
                "doi": None if bib["doi"] == "Unavailable" else bib["doi"],
                "abstract": paper.get("abstract") or key_el.get("abstract", ""),
                "status": "Extracted",
                "original_text": extracted["original_text"],
                "cleaned_text": cleaned_text,
                "file_path": file_path,
                "fileType": file_type,
                "mimeType": extracted.get("mime_type", document_extractor.MIME_BY_TYPE.get(file_type, "application/octet-stream")),
                "unitLabel": extracted.get("unit_label", "pages"),
                "pageCount": extracted.get("page_count") or paper.get("pageCount") or 1,
                "units": extracted.get("units") or [],
                "tables": extracted.get("tables") or [],
                "structuredStats": extracted.get("structured_stats") or {},
            },
            sections,
            user_id=user_id,
            is_demo=False,
        )

        update_paper_processing_state(paper_id, user_id, "Embedding generation", processing_error="")
        from backend.chat import index as paper_index

        state = paper_index.ensure_paper_indexed(paper_id, file_path, file_type=file_type, extracted_doc=extracted)
        if state["status"] == paper_index.STATUS_READY:
            existing_sum = get_paper_summary(paper_id, user_id)
            final_status = "Summary generated" if existing_sum else "Indexed"
            update_paper_processing_state(paper_id, user_id, final_status, processing_error="", processed_hash=file_hash)
        elif state["status"] == paper_index.STATUS_NO_TEXT:
            update_paper_processing_state(paper_id, user_id, "Failed", processing_error=state.get("detail") or "No extractable text.")
        else:
            update_paper_processing_state(paper_id, user_id, "Failed", processing_error=state.get("detail") or "Indexing failed.")
    except Exception as exc:
        logger.debug("Background pipeline failed for %s: %s", paper_id, exc)
        try:
            update_paper_processing_state(paper_id, user_id, "Failed", processing_error=str(exc)[:300])
        except Exception:
            pass


def _recover_orphaned_user_pdfs(user_id: int) -> None:
    """
    Safely recovers valid supported documents inside STORAGE_DIR/<user_id>/ whose database record is missing.
    Fast-paths cleanly when all disk files are already tracked in SQLite.
    """
    user_dir = STORAGE_DIR / str(user_id)
    if not user_dir.is_dir():
        return

    disk_files = sorted(
        p for p in user_dir.iterdir()
        if p.is_file() and p.suffix.lower() in document_extractor.SUPPORTED_EXTENSIONS
    )
    if not disk_files:
        return

    known_paths = {str(Path(p).resolve()) for p in list_user_file_paths(user_id)}
    missing_from_db = []
    for doc_path in disk_files:
        try:
            resolved = str(doc_path.resolve())
        except OSError:
            continue
        if resolved not in known_paths:
            missing_from_db.append(doc_path)

    if not missing_from_db:
        return

    for doc_path in missing_from_db:
        try:
            if not doc_path.is_file() or doc_path.stat().st_size == 0:
                continue
            extracted = document_extractor.extract_document_content(doc_path, doc_path.name)
            content_hash = _sha256_file(doc_path)
            if not content_hash:
                continue
        except Exception:
            continue

        ext = doc_path.suffix.lower()
        stem = doc_path.stem
        prefix_match = re.match(r"^(paper-[0-9a-fA-F]{6,16})_(.+)$", stem)
        recovered_id = prefix_match.group(1) if prefix_match else f"paper-{uuid.uuid4().hex[:8]}"
        if get_paper(recovered_id, user_id=None, include_sections=False) is not None:
            recovered_id = f"paper-{uuid.uuid4().hex[:8]}"
        display_name = (f"{prefix_match.group(2)}{ext}" if prefix_match else doc_path.name)
        size_bytes = doc_path.stat().st_size
        now = datetime.fromtimestamp(doc_path.stat().st_mtime, tz=timezone.utc)
        title = extracted.get("document_title") or Path(display_name).stem.replace("_", " ").strip() or display_name
        from backend.services.paper_profiler import extract_bibliographic_metadata
        bib = extract_bibliographic_metadata(
            {
                "filename": display_name,
                "title": title,
                "authors": extracted.get("authors") or [],
            },
            raw_text=extracted.get("original_text", ""),
            blocks=extracted.get("blocks"),
            meta_creation_date=str(extracted.get("meta_creation_date") or ""),
        )
        save_paper(
            {
                "id": recovered_id,
                "title": bib["title"],
                "authors": bib["authors"],
                "year": bib["year"],
                "venue": bib["venue"],
                "doi": None if bib["doi"] == "Unavailable" else bib["doi"],
                "status": "Uploaded",
                "pdfSize": _format_size(size_bytes),
                "addedAt": now.strftime("%Y-%m-%d"),
                "file_path": str(doc_path),
                "originalFilename": display_name,
                "sizeBytes": size_bytes,
                "pageCount": extracted.get("page_count") or 1,
                "uploadedAt": now.isoformat(),
                "contentHash": content_hash,
                "fileType": extracted["file_type"],
                "mimeType": extracted.get("mime_type", "application/octet-stream"),
                "unitLabel": extracted.get("unit_label", "pages"),
                "units": extracted.get("units") or [],
                "tables": extracted.get("tables") or [],
                "structuredStats": extracted.get("structured_stats") or {},
            },
            [],
            user_id=user_id,
            is_demo=False,
        )
        known_paths.add(resolved)


@router.get("", response_model=List[Dict[str, Any]])
def list_papers(
    include_demo: bool = Query(False, description="Include public benchmark/demo papers in results"),
    search: Optional[str] = Query(None, description="Search term for title/abstract/authors"),
    category: Optional[str] = Query(None, description="Filter by category"),
    current_user: Optional[Dict[str, Any]] = Depends(get_optional_current_user),
):
    """
    Retrieves papers with strict user ownership isolation:
    - Authenticated user without include_demo -> ONLY their own private papers.
    - Authenticated user with include_demo=true -> their papers PLUS clearly marked demo papers.
    - Unauthenticated request with include_demo=true -> public benchmark/demo papers only.
    - Unauthenticated request with include_demo=false -> 401 Unauthorized (never silently returns demo papers).
    """
    if not include_demo and current_user is None:
        raise HTTPException(
            status_code=401,
            detail="Authentication required to view your research papers.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user_id = current_user["id"] if current_user else None
    if user_id is not None:
        _recover_orphaned_user_pdfs(user_id)
    return get_all_papers(
        user_id=user_id,
        include_demo=include_demo,
        search=search,
        category=category,
    )


@router.get("/summaries", response_model=List[Dict[str, Any]])
def list_user_summaries(current_user: Dict[str, Any] = Depends(get_current_user)):
    """Returns all structured summaries owned by the authenticated user."""
    return list_paper_summaries(current_user["id"])


@router.get("/{paper_id}")
def get_paper_by_id(
    paper_id: str,
    current_user: Optional[Dict[str, Any]] = Depends(get_optional_current_user),
):
    """
    Retrieves a single paper with its sections, original_text, and cleaned_text.
    Strictly enforces ownership: private papers are only accessible to their owner.
    Unauthorized requests return 404 Not Found to prevent leaking paper existence.
    """
    user_id = current_user["id"] if current_user else None
    paper = get_paper(paper_id, user_id=user_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    return paper


@router.get("/{paper_id}/sections", response_model=List[Dict[str, Any]])
def get_sections(
    paper_id: str,
    current_user: Optional[Dict[str, Any]] = Depends(get_optional_current_user),
):
    """
    Retrieves parsed structured sections for a paper.
    Enforces user ownership: private paper sections are only accessible to their owner.
    """
    user_id = current_user["id"] if current_user else None
    sections = get_paper_sections(paper_id, user_id=user_id)
    if not sections:
        paper = get_paper(paper_id, user_id=user_id)
        if not paper:
            raise HTTPException(status_code=404, detail="Paper not found")
    return sections


@router.delete("/{paper_id}")
def remove_paper(
    paper_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Deletes paper from database.
    Requires authentication. Only allows deleting papers owned by the authenticated user.
    """
    stored_file = get_owned_file_path(paper_id, current_user["id"])
    success = delete_paper(paper_id, user_id=current_user["id"])
    if not success:
        raise HTTPException(status_code=404, detail="Paper not found or unauthorized")
    try:
        from backend.chat import index as paper_index

        paper_index.invalidate_paper_cache(paper_id)
    except Exception:
        pass
    if stored_file:
        try:
            Path(stored_file).unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not remove stored file for deleted paper %s", paper_id)
    return {"message": "Paper successfully deleted", "id": paper_id}


@router.get("/{paper_id}/pdf")
def get_paper_pdf(
    paper_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Streams the original uploaded PDF to its owner. Requires authentication; other users'
    papers, demo papers and papers with no stored file all return 404. The stored path is
    looked up from the database by ownership and never taken from the request.
    """
    stored_file = get_owned_file_path(paper_id, current_user["id"])
    if not stored_file:
        raise HTTPException(status_code=404, detail="Paper not found")
    path = Path(stored_file)
    try:
        inside_storage = path.resolve().is_relative_to(STORAGE_DIR.resolve())
    except OSError:
        inside_storage = False
    if not inside_storage or not path.is_file():
        raise HTTPException(status_code=404, detail="The original PDF is no longer available on the server.")
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=f"{paper_id}.pdf",
        content_disposition_type="inline",
        headers={"Cache-Control": "private, no-store"},
    )


@router.get("/{paper_id}/download")
def download_paper_file(
    paper_id: str,
    inline: bool = Query(False),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """Streams the original uploaded document in any supported format strictly to its authenticated owner."""
    paper = get_paper(paper_id, user_id=current_user["id"], include_sections=False)
    stored_file = get_owned_file_path(paper_id, current_user["id"])
    if not paper or not stored_file:
        raise HTTPException(status_code=404, detail="Document not found")
    path = Path(stored_file)
    try:
        inside_storage = path.resolve().is_relative_to(STORAGE_DIR.resolve())
    except OSError:
        inside_storage = False
    if not inside_storage or not path.is_file():
        raise HTTPException(status_code=404, detail="The original document is no longer available on the server.")
    file_type = (paper.get("fileType") or path.suffix.lstrip(".") or "pdf").lower()
    media_type = paper.get("mimeType") or document_extractor.MIME_BY_TYPE.get(file_type, "application/octet-stream")
    download_name = Path(paper.get("originalFilename") or f"{paper_id}.{file_type}").name
    return FileResponse(
        path,
        media_type=media_type,
        filename=download_name,
        content_disposition_type="inline" if inline else "attachment",
        headers={"Cache-Control": "private, no-store"},
    )


@router.get("/{paper_id}/content")
def get_document_preview_content(
    paper_id: str,
    current_user: Optional[Dict[str, Any]] = Depends(get_optional_current_user),
):
    """
    Returns extracted text, structural units, tables, and statistics for any owned document
    (or public demo paper), populating extracted-text previews when PDF iframe rendering is unavailable.
    """
    user_id = current_user["id"] if current_user else None
    paper = get_paper(paper_id, user_id=user_id, include_sections=True)
    if not paper:
        raise HTTPException(status_code=404, detail="Document not found")

    units = paper.get("units") or []
    tables = paper.get("tables") or []
    stats = paper.get("structuredStats") or {}
    file_type = (paper.get("fileType") or "pdf").lower()
    if not units and not paper.get("is_demo") and user_id is not None:
        stored_file = get_owned_file_path(paper_id, user_id)
        if stored_file and Path(stored_file).is_file():
            try:
                extracted = document_extractor.extract_document_content(
                    stored_file, paper.get("originalFilename") or Path(stored_file).name
                )
                units = extracted.get("units") or []
                tables = extracted.get("tables") or []
                stats = extracted.get("structured_stats") or {}
                if not paper.get("original_text"):
                    paper["original_text"] = extracted.get("original_text", "")
            except Exception:
                pass

    return {
        "id": paper["id"],
        "title": paper["title"],
        "fileType": file_type,
        "mimeType": paper.get("mimeType") or document_extractor.MIME_BY_TYPE.get(file_type, "application/octet-stream"),
        "unitLabel": paper.get("unitLabel") or document_extractor.UNIT_LABELS.get(file_type, "pages"),
        "pageCount": paper.get("pageCount") or max(1, len(units)),
        "originalFilename": paper.get("originalFilename"),
        "originalText": paper.get("original_text", ""),
        "cleanedText": paper.get("cleaned_text", ""),
        "units": units,
        "tables": tables,
        "structuredStats": stats,
        "sections": paper.get("sections") or [],
    }


@router.post("/{paper_id}/summary")
def summarize_paper(
    paper_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Generates a summary of one of the caller's own uploaded PDFs with the fine-tuned T5-small model.
    Requires authentication; demo papers and other users' papers return 404. Nothing is stored.
    Only the first 512 tokens of the paper are read (see inputTokens/totalTokens/truncated).
    """
    stored_file = get_owned_file_path(paper_id, current_user["id"])
    if not stored_file or not Path(stored_file).is_file():
        raise HTTPException(status_code=404, detail="Paper not found")
    try:
        return summarizer.summarize_pdf(stored_file)
    except summarizer.SummarizerUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except summarizer.UnreadablePdf as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception:
        logger.exception("Summarization failed for paper %s", paper_id)
        raise HTTPException(status_code=500, detail="Summary generation failed. Please try again.")


@router.get("/{paper_id}/structured-summary")
def get_structured_summary(
    paper_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """Returns the persisted 12-section structured summary for an owned paper."""
    paper = get_paper(paper_id, user_id=current_user["id"], include_sections=False)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    summary = get_paper_summary(paper_id, current_user["id"])
    if not summary:
        raise HTTPException(status_code=404, detail="No structured summary has been generated for this paper yet.")
    return summary


def _execute_summary_job_bg(job_id: str, paper_id: str, user_id: int) -> None:
    try:
        update_summary_job(job_id, status="processing", stage="Step 1/2 · Extracting document structure")
        paper = get_paper(paper_id, user_id=user_id, include_sections=False)
        stored_file = get_owned_file_path(paper_id, user_id)
        if not paper or not stored_file or not Path(stored_file).is_file():
            update_summary_job(job_id, status="failed", stage="Failed", error="Document file is missing on the server.")
            return
        update_summary_job(job_id, status="processing", stage="Step 2/2 · Synthesizing summary with Qwen2.5 + LoRA")
        result = hierarchical_summarizer.summarize_full_document(
            stored_file,
            paper_title=paper.get("title", ""),
            original_filename=paper.get("originalFilename"),
        )
        _persist_summary_result(paper_id, user_id, paper, stored_file, result)
        update_summary_job(job_id, status="completed", stage="Completed", model_version=result["model"])
    except Exception as exc:
        logger.exception("Background summary job %s failed for %s", job_id, paper_id)
        update_summary_job(job_id, status="failed", stage="Failed", error=str(exc))


def _persist_summary_result(
    paper_id: str,
    user_id: int,
    paper: Dict[str, Any],
    stored_file: str,
    result: Dict[str, Any],
) -> Dict[str, Any]:
    sections = [
        {**sec, "id": f"{paper_id}-sec-{idx}", "paper_id": paper_id}
        for idx, sec in enumerate(result["sections"])
    ]
    overview = (result["structured"].get("paperOverview") or {}).get("content", "")
    methodology = (result["structured"].get("methodology") or {}).get("content", "")
    dataset = (result["structured"].get("dataset") or {}).get("content", "N/A")
    model_str = (result["structured"].get("algorithmsAndTechnologies") or {}).get("content", "N/A")
    limitations_txt = (result["structured"].get("limitations") or {}).get("content", "")
    findings_txt = (result["structured"].get("keyFindings") or {}).get("content", "")

    updated_paper = {
        **paper,
        "title": result["title"],
        "authors": result["authors"] or paper.get("authors", []),
        "abstract": paper.get("abstract") or (overview if overview != hierarchical_summarizer.NOT_SPECIFIED else ""),
        "summary": overview[:400] if overview != hierarchical_summarizer.NOT_SPECIFIED else "",
        "methodology": methodology if methodology != hierarchical_summarizer.NOT_SPECIFIED else "",
        "dataset": dataset[:200] if dataset != hierarchical_summarizer.NOT_SPECIFIED else "N/A",
        "model": model_str[:200] if model_str != hierarchical_summarizer.NOT_SPECIFIED else "N/A",
        "keyFindings": [findings_txt] if findings_txt and findings_txt != hierarchical_summarizer.NOT_SPECIFIED else [],
        "limitations": [limitations_txt] if limitations_txt and limitations_txt != hierarchical_summarizer.NOT_SPECIFIED else [],
        "status": "Summary generated",
        "original_text": result["originalText"],
        "cleaned_text": result["cleanedText"],
        "file_path": stored_file,
        "file_type": result.get("fileType") or paper.get("fileType") or "pdf",
        "fileType": result.get("fileType") or paper.get("fileType") or "pdf",
        "unitLabel": result.get("unitLabel") or paper.get("unitLabel") or "pages",
        "units": result.get("units") or paper.get("units") or [],
        "tables": result.get("tables") or paper.get("tables") or [],
        "structuredStats": result.get("structuredStats") or paper.get("structuredStats") or {},
    }
    save_paper(updated_paper, sections, user_id=user_id, is_demo=False)
    update_paper_processing_state(
        paper_id,
        user_id,
        "Summary generated",
        processing_error="",
        processed_hash=paper.get("contentHash") or _sha256_file(Path(stored_file)) or "",
    )

    return save_paper_summary(
        paper_id=paper_id,
        user_id=user_id,
        model_version=result["model"],
        structured=result["structured"],
        evidence=result["evidence"],
        page_count=result["pageCount"],
        chunk_count=result["chunkCount"],
    )


@router.get("/summarize-jobs/{job_id}")
def get_summary_job_status(job_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    job = get_summary_job(job_id, current_user["id"])
    if not job:
        raise HTTPException(status_code=404, detail="Summary job not found.")
    return job


@router.post("/{paper_id}/summarize-job")
def start_summary_job(
    paper_id: str,
    background_tasks: BackgroundTasks,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    user_id = current_user["id"]
    paper = get_paper(paper_id, user_id=user_id, include_sections=False)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    job_id = f"sum-{uuid.uuid4().hex[:10]}"
    job = create_summary_job(job_id, paper_id, user_id)
    background_tasks.add_task(_execute_summary_job_bg, job_id, paper_id, user_id)
    return job


@router.post("/{paper_id}/retry")
def retry_paper_processing(
    paper_id: str,
    background_tasks: BackgroundTasks,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """Retries PDF extraction and MiniLM embedding for a failed or partially processed paper."""
    user_id = current_user["id"]
    paper = get_paper(paper_id, user_id=user_id, include_sections=False)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    stored_file = get_owned_file_path(paper_id, user_id)
    if not stored_file or not Path(stored_file).is_file():
        update_paper_processing_state(paper_id, user_id, "Failed", processing_error="Original PDF missing from disk.")
        raise HTTPException(status_code=422, detail="Original PDF is missing from the server.")
    update_paper_processing_state(paper_id, user_id, "Extracting", processing_error="")
    background_tasks.add_task(_preindex_uploaded_pdf, paper_id, user_id, stored_file, True)
    return get_paper(paper_id, user_id=user_id, include_sections=False)


@router.post("/{paper_id}/summarize")
def generate_structured_summary(
    paper_id: str,
    force: bool = Query(False, description="Force re-summarization even when an unchanged cached summary exists"),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Runs full-document PyMuPDF extraction, section detection, hierarchical summarization,
    and evidence validation on an owned PDF, storing the 12-section result in SQLite.
    Reuses persisted summary immediately when PDF content hash is unchanged and force=False.
    """
    user_id = current_user["id"]
    paper = get_paper(paper_id, user_id=user_id, include_sections=False)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    stored_file = get_owned_file_path(paper_id, user_id)
    if not stored_file or not Path(stored_file).is_file():
        raise HTTPException(status_code=422, detail="The original PDF is missing from the server.")

    if not force and paper.get("status") == "Summary generated" and paper.get("processedHash"):
        existing_summary = get_paper_summary(paper_id, user_id)
        if existing_summary:
            return existing_summary

    try:
        result = hierarchical_summarizer.summarize_full_document(
            stored_file,
            paper_title=paper.get("title", ""),
            original_filename=paper.get("originalFilename"),
        )
    except llm_service.ModelUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except (ValueError, document_extractor.DocumentValidationError, document_extractor.DocumentExtractionError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception:
        logger.exception("Hierarchical summarization failed for paper %s", paper_id)
        raise HTTPException(status_code=500, detail="Could not summarize this document. Please check if the file is readable.")

    return _persist_summary_result(paper_id, user_id, paper, stored_file, result)


def _format_size(num_bytes: int) -> str:
    if num_bytes < 1024 * 1024:
        return f"{max(1, round(num_bytes / 1024))} KB"
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def _error_item(name: str, message: str) -> Dict[str, Any]:
    return {"id": f"up-{uuid.uuid4().hex[:8]}", "name": name, "status": "error", "error": message}


def _store_upload(file: UploadFile, destination: Path, enforce_pdf_header: bool = False) -> Tuple[int, str]:
    """
    Streams the upload safely to destination, enforcing MAX_UPLOAD_BYTES and non-empty check.
    Returns (byte_count, sha256_hex). Cleans partial files on any rejection.
    """
    total = 0
    digest = hashlib.sha256()
    try:
        with destination.open("wb") as buffer:
            while True:
                chunk = file.file.read(_READ_CHUNK)
                if not chunk:
                    break
                if enforce_pdf_header and total == 0 and not chunk.lstrip().startswith(b"%PDF-"):
                    raise ValueError("This file is not a valid PDF document.")
                total += len(chunk)
                if total > MAX_UPLOAD_BYTES:
                    raise ValueError(f"File is larger than the {MAX_UPLOAD_MB:g} MB limit.")
                digest.update(chunk)
                buffer.write(chunk)
        if total == 0:
            raise ValueError("The file is empty.")
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return total, digest.hexdigest()


def _verify_stored_document(stored_file: Optional[str], original_filename: str = "") -> bool:
    if not stored_file:
        return False
    path = Path(stored_file)
    try:
        inside_storage = path.resolve().is_relative_to(STORAGE_DIR.resolve())
    except OSError:
        inside_storage = False
    if not inside_storage or not path.is_file() or path.stat().st_size == 0:
        return False
    try:
        document_extractor.validate_file_format(path, original_filename or path.name)
        return True
    except Exception:
        return False


def _verify_stored_pdf(stored_file: Optional[str]) -> bool:
    return _verify_stored_document(stored_file)


@router.post("/upload")
async def upload_pdf_papers(
    background_tasks: BackgroundTasks,
    files: List[UploadFile] = File(...),
    deduplicate: bool = Query(False, description="Skip files whose SHA-256 content hash already exists in the user's library"),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Validates, extracts, stores one or more supported documents (PDF, DOCX, DOC, TXT, MD, PPTX, XLSX, CSV)
    for the authenticated user, and records them cleanly in SQLite with SHA-256 duplicate protection.
    """
    user_id = current_user["id"]
    user_storage_dir = STORAGE_DIR / str(user_id)
    user_storage_dir.mkdir(parents=True, exist_ok=True)

    uploaded_items: List[Dict[str, Any]] = []
    saved_papers: List[Dict[str, Any]] = []
    existing_papers: List[Dict[str, Any]] = []

    for file in files:
        display_name = Path(file.filename or "").name
        if not display_name or not document_extractor.is_supported_filename(display_name):
            allowed = ", ".join(e.upper().lstrip(".") for e in document_extractor.SUPPORTED_EXTENSIONS)
            uploaded_items.append(
                _error_item(display_name or "unknown", f"Unsupported file type. Supported formats: {allowed}.")
            )
            continue

        ext = document_extractor.normalize_extension(display_name)
        paper_id = f"paper-{uuid.uuid4().hex[:8]}"
        safe_stem = document_extractor.sanitize_filename_stem(display_name)
        file_path = user_storage_dir / f"{paper_id}_{safe_stem}{ext}"

        try:
            size_bytes, content_hash = _store_upload(file, file_path)
        except ValueError as e:
            uploaded_items.append(_error_item(display_name, str(e)))
            continue
        except Exception:
            logger.exception("Failed to store upload %s", display_name)
            uploaded_items.append(_error_item(display_name, "The server could not save this file. Please try again."))
            continue

        # Strictly validate format signature, MIME match, and readable extraction BEFORE dedup or DB commit.
        try:
            extracted = document_extractor.extract_document_content(
                file_path,
                original_filename=display_name,
                declared_mime=file.content_type,
            )
        except (document_extractor.DocumentValidationError, document_extractor.DocumentExtractionError) as exc:
            file_path.unlink(missing_ok=True)
            uploaded_items.append(_error_item(display_name, str(exc)))
            continue
        except Exception:
            logger.exception("Document validation/extraction failed for %s", display_name)
            file_path.unlink(missing_ok=True)
            uploaded_items.append(_error_item(display_name, f"This {ext.upper().lstrip('.')} document could not be opened or is corrupted."))
            continue

        file_type = extracted["file_type"]
        unit_count = int(extracted.get("page_count") or 1)

        if deduplicate:
            existing = find_paper_by_hash(user_id, content_hash)
            if existing:
                existing_file = existing.get("file_path") or get_owned_file_path(existing["id"], user_id)
                if _verify_stored_document(existing_file, existing.get("originalFilename") or display_name):
                    file_path.unlink(missing_ok=True)
                    accessible = get_paper(existing["id"], user_id=user_id, include_sections=False) or existing
                    existing_papers.append(accessible)
                    uploaded_items.append(
                        {
                            "id": f"dup-{accessible['id']}",
                            "name": display_name,
                            "fileType": accessible.get("fileType") or file_type,
                            "size": _format_size(size_bytes),
                            "pages": accessible.get("pageCount") or unit_count,
                            "status": "duplicate",
                            "paperId": accessible["id"],
                            "title": accessible["title"],
                            "paper": accessible,
                            "fileVerified": True,
                            "recovered": False,
                            "error": f"Already in your library as '{accessible['title']}'.",
                        }
                    )
                    continue

                healed = update_paper_storage_metadata(
                    existing["id"],
                    user_id,
                    file_path=str(file_path),
                    size_bytes=size_bytes,
                    page_count=unit_count,
                    pdf_size=_format_size(size_bytes),
                    content_hash=content_hash,
                )
                if healed and healed.get("id"):
                    existing_papers.append(healed)
                    uploaded_items.append(
                        {
                            "id": f"dup-{healed['id']}",
                            "name": display_name,
                            "fileType": healed.get("fileType") or file_type,
                            "size": _format_size(size_bytes),
                            "pages": unit_count,
                            "status": "duplicate",
                            "paperId": healed["id"],
                            "title": healed["title"],
                            "paper": healed,
                            "fileVerified": True,
                            "recovered": True,
                            "error": f"Restored missing file for existing document '{healed['title']}'.",
                        }
                    )
                    continue
                file_path.unlink(missing_ok=True)
                uploaded_items.append(_error_item(display_name, "Existing document record could not be restored. Please retry."))
                continue

        now = datetime.now(timezone.utc)
        title = (extracted.get("document_title") or "").strip() or Path(display_name).stem.replace("_", " ").strip() or display_name
        authors = list(extracted.get("authors") or [])
        if not authors and extracted.get("meta_author"):
            authors = [a.strip() for a in re.split(r"[;,]", str(extracted["meta_author"])) if a.strip()]

        from backend.services.paper_profiler import extract_bibliographic_metadata
        bib = extract_bibliographic_metadata(
            {
                "filename": display_name,
                "title": title,
                "authors": authors,
            },
            raw_text=extracted.get("original_text", ""),
            blocks=extracted.get("blocks"),
            meta_creation_date=str(extracted.get("meta_creation_date") or ""),
        )

        paper_data = {
            "id": paper_id,
            "title": bib["title"],
            "authors": bib["authors"],
            "year": bib["year"],
            "venue": bib["venue"],
            "doi": None if bib["doi"] == "Unavailable" else bib["doi"],
            "status": "Uploaded",
            "pdfSize": _format_size(size_bytes),
            "addedAt": now.strftime("%Y-%m-%d"),
            "file_path": str(file_path),
            "originalFilename": display_name,
            "sizeBytes": size_bytes,
            "pageCount": unit_count,
            "uploadedAt": now.isoformat(),
            "contentHash": content_hash,
            "fileType": file_type,
            "mimeType": extracted.get("mime_type") or document_extractor.MIME_BY_TYPE.get(file_type, "application/octet-stream"),
            "unitLabel": extracted.get("unit_label") or document_extractor.UNIT_LABELS.get(file_type, "pages"),
            "original_text": extracted.get("original_text", ""),
            "cleaned_text": extracted.get("cleaned_text") or extracted.get("original_text", ""),
            "units": extracted.get("units") or [],
            "tables": extracted.get("tables") or [],
            "structuredStats": extracted.get("structured_stats") or {},
        }

        try:
            saved = save_paper(paper_data, [], user_id=user_id, is_demo=False)
            if not saved or not saved.get("id") or not file_path.is_file():
                raise RuntimeError("Document persistence verification failed")
        except Exception:
            logger.exception("Failed to record upload %s", display_name)
            file_path.unlink(missing_ok=True)
            uploaded_items.append(_error_item(display_name, "The document could not be saved. Please try again."))
            continue

        saved_papers.append(saved)
        if not os.getenv("PYTEST_CURRENT_TEST"):
            background_tasks.add_task(_preindex_uploaded_pdf, paper_id, user_id, str(file_path), False, extracted)
        uploaded_items.append(
            {
                "id": f"up-{paper_id}",
                "name": display_name,
                "fileType": file_type,
                "unitLabel": extracted.get("unit_label", "pages"),
                "size": _format_size(size_bytes),
                "status": "uploaded",
                "pages": unit_count,
                "paperId": paper_id,
                "title": title,
                "paper": saved,
                "fileVerified": True,
            }
        )

    return {
        "success": any(i["status"] == "uploaded" for i in uploaded_items),
        "maxUploadMb": MAX_UPLOAD_MB,
        "items": uploaded_items,
        "papers": saved_papers,
        "existingPapers": existing_papers,
    }


# ---------------------------------------------------------------------------
# Text extraction / analysis endpoint
# ---------------------------------------------------------------------------

class AnalyzeResult(BaseModel):
    paper_id: str
    title: str
    abstract: str
    status: str


@router.post("/{paper_id}/analyze", response_model=AnalyzeResult)
def analyze_paper(
    paper_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Runs PyMuPDF text extraction, cleaning, section detection, and abstract
    extraction on a stored PDF.  Updates the paper record in SQLite.

    Only works on PDFs owned by the authenticated user (not demo papers).
    Returns the extracted abstract so the frontend can let the user edit it.

    Raises:
        404  – paper not found or not owned by the caller
        422  – PDF file missing from disk
        500  – extraction failed (scanned/image-only PDF, corrupt file, etc.)
    """
    user_id = current_user["id"]
    paper = get_paper(paper_id, user_id=user_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")

    file_path = get_owned_file_path(paper_id, user_id)
    if not file_path or not Path(file_path).exists():
        raise HTTPException(
            status_code=422,
            detail="PDF file not found on disk. The paper record exists but the file is missing.",
        )

    # ----- extraction -----
    try:
        extracted = document_extractor.extract_document_content(
            file_path,
            original_filename=paper.get("originalFilename") or Path(file_path).name,
        )
    except Exception as exc:
        logger.exception("Document extraction failed for %s", paper_id)
        raise HTTPException(
            status_code=500,
            detail=f"Could not extract text from this document: {exc}.",
        )

    original_text: str = extracted["original_text"]
    pages = extracted["pages"]
    blocks = extracted["blocks"]
    meta_title: str = extracted.get("meta_title") or ""
    file_type = extracted["file_type"]

    # Check minimum readable characters
    total_chars = sum(len(p.get("raw_text", "")) for p in pages)
    min_chars = 100 if file_type == "pdf" else 15
    if total_chars < min_chars:
        raise HTTPException(
            status_code=422,
            detail=(
                "This PDF appears to be scanned or image-only (fewer than 100 characters of extractable text)."
                if file_type == "pdf"
                else f"This {file_type.upper()} document contains too little extractable text."
            ),
        )

    cleaned_text = (
        clean_text_pipeline(original_text, pages)
        if file_type == "pdf"
        else re.sub(r"\n{3,}", "\n\n", original_text).strip()
    )

    page_1_text = (pages[0].get("raw_text") or "") if pages else original_text[:3000]
    if file_type == "pdf":
        detected_title, detected_authors = detect_title_and_authors(
            blocks, meta_title=meta_title, page_1_text=page_1_text
        )
    else:
        detected_title = (extracted.get("document_title") or meta_title or "").strip()
        detected_authors = list(extracted.get("authors") or [])
    best_title = detected_title if len(detected_title) > 3 else paper.get("title", "Untitled")
    from backend.services.paper_profiler import extract_bibliographic_metadata
    bib = extract_bibliographic_metadata(
        {
            **paper,
            "title": best_title,
            "authors": detected_authors or paper.get("authors", []),
            "filename": paper.get("originalFilename") or file_path,
        },
        raw_text=original_text,
        blocks=blocks,
        meta_creation_date=str(extracted.get("meta_creation_date") or ""),
    )

    sections = segment_sections(cleaned_text, blocks, paper_id)
    key_elements = extract_key_elements(sections, cleaned_text)

    abstract = key_elements.get("abstract", "").strip()
    if not abstract or len(abstract) < 40:
        # fallback: first substantive paragraph
        paras = [p.strip() for p in cleaned_text.split("\n\n") if len(p.strip()) > 80]
        abstract = paras[0][:1500] if paras else "Abstract could not be extracted."

    # Persist enriched data
    updated_data = {
        **paper,
        "title": bib["title"],
        "authors": bib["authors"],
        "year": bib["year"],
        "venue": bib["venue"],
        "doi": None if bib["doi"] == "Unavailable" else bib["doi"],
        "abstract": abstract,
        "summary": abstract[:300],
        "methodology": key_elements.get("methodology", ""),
        "keyFindings": key_elements.get("keyFindings", []),
        "limitations": key_elements.get("limitations", []),
        "dataset": key_elements.get("dataset", "N/A"),
        "model": key_elements.get("model", "N/A"),
        "status": "Indexed",
        "original_text": original_text,
        "cleaned_text": cleaned_text,
        "file_path": file_path,
    }

    save_paper(updated_data, sections, user_id=user_id, is_demo=False)

    return AnalyzeResult(
        paper_id=paper_id,
        title=best_title,
        abstract=abstract,
        status="Indexed",
    )


@router.patch("/{paper_id}/abstract")
def update_abstract(
    paper_id: str,
    body: Dict[str, Any],
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Lets the user correct the extracted abstract before generating a review.
    Only updates the abstract field; all other paper data is untouched.
    """
    user_id = current_user["id"]
    paper = get_paper(paper_id, user_id=user_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")

    new_abstract = (body.get("abstract") or "").strip()
    if len(new_abstract) < 30:
        raise HTTPException(status_code=422, detail="Abstract must be at least 30 characters.")
    if len(new_abstract) > 4000:
        raise HTTPException(status_code=422, detail="Abstract must not exceed 4000 characters.")

    paper["abstract"] = new_abstract
    existing_sections = _fetch_sections_by_paper_id(paper_id)
    save_paper(paper, existing_sections, user_id=user_id, is_demo=False)
    return {"paper_id": paper_id, "abstract": new_abstract}
