"""
One-Time Free Guest Summarization endpoints for PaperPilot.

Security model:
  - Cryptographically signed HMAC-SHA256 guest session tokens (stored in HttpOnly cookie
    plus returned as a header token for SPA/API resilience across proxy setups).
  - Server-side SQLite enforcement in `guest_sessions` with TTL expiration (24h).
  - Client IP + User-Agent fingerprint quota check prevents bypassing the 1-summary cap by
    clearing cookies/localStorage or calling the API directly in a loop.
  - Strictly isolates guest uploads under `backend/storage/guest/<session_id>/`.
  - Failed uploads and failed generations NEVER consume the guest's free allowance.
  - Authenticated users can explicitly migrate their completed guest paper + summary into
    their permanent personal library with consent.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import secrets
import shutil
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Deque, Dict, Optional, Tuple

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel

import backend.db.database as database
import backend.routers.papers as papers_router
from backend.auth.firebase_auth import get_current_user
from backend.services import document_extractor, export_service, hierarchical_summarizer, llm_service
from backend.services.pdf_extractor import read_basic_metadata

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/guest", tags=["guest"])

GUEST_COOKIE_NAME = "pp_guest"
GUEST_TTL_HOURS = int(os.getenv("PAPERPILOT_GUEST_TTL_HOURS", "24"))
GUEST_MAX_UPLOAD_MB = float(os.getenv("PAPERPILOT_GUEST_MAX_UPLOAD_MB", "15"))
GUEST_MAX_UPLOAD_BYTES = int(GUEST_MAX_UPLOAD_MB * 1024 * 1024)
GUEST_STORAGE_DIR = Path(__file__).resolve().parent.parent / "storage" / "guest"

_RATE_LOCK = threading.Lock()
_RATE_WINDOWS: Dict[str, Deque[float]] = defaultdict(deque)
_SESSION_LOCKS_GUARD = threading.Lock()
_SESSION_LOCKS: Dict[str, threading.Lock] = {}


def _safe_doc_filename(name: str) -> str:
    p = Path(name or "document.pdf")
    ext = p.suffix.lower() if p.suffix.lower() in document_extractor.SUPPORTED_EXTENSIONS else ".pdf"
    clean = "".join(c if c.isalnum() or c in "._-" else "_" for c in p.stem).strip("._-") or "document"
    return f"{clean[:80]}{ext}"


def _get_session_lock(session_id: str) -> threading.Lock:
    with _SESSION_LOCKS_GUARD:
        lock = _SESSION_LOCKS.get(session_id)
        if lock is None:
            lock = threading.Lock()
            _SESSION_LOCKS[session_id] = lock
        return lock


def _guest_secret() -> bytes:
    env_sec = (os.getenv("PAPERPILOT_GUEST_SECRET") or "").strip()
    if env_sec:
        return env_sec.encode("utf-8")
    secret_file = database.DATA_DIR / ".guest_secret"
    database.DATA_DIR.mkdir(parents=True, exist_ok=True)
    if secret_file.is_file():
        val = secret_file.read_text(encoding="utf-8").strip()
        if val:
            return val.encode("utf-8")
    generated = secrets.token_urlsafe(48)
    secret_file.write_text(generated, encoding="utf-8")
    return generated.encode("utf-8")


def _sign_session(session_id: str, expires_epoch: int) -> str:
    payload = f"{session_id}.{expires_epoch}"
    sig = hmac.new(_guest_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def _verify_token(token: Optional[str]) -> Optional[str]:
    if not token or not isinstance(token, str):
        return None
    parts = token.strip().split(".")
    if len(parts) != 3:
        return None
    sid, exp_str, sig = parts
    try:
        exp_epoch = int(exp_str)
    except ValueError:
        return None
    if exp_epoch <= int(time.time()):
        return None
    expected = hmac.new(_guest_secret(), f"{sid}.{exp_str}".encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    return sid


def _client_fingerprint(request: Request) -> str:
    fwd = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    host = fwd or (request.client.host if request.client else "unknown")
    ua = (request.headers.get("user-agent") or "")[:96]
    return hmac.new(_guest_secret(), f"{host}|{ua}".encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def _enforce_rate_limit(key: str, limit: int, window_sec: int = 60) -> None:
    now = time.monotonic()
    with _RATE_LOCK:
        dq = _RATE_WINDOWS[key]
        while dq and now - dq[0] > window_sec:
            dq.popleft()
        if len(dq) >= limit:
            raise HTTPException(status_code=429, detail="Rate limit exceeded. Please wait before trying again.")
        dq.append(now)


def _extract_raw_token(request: Request) -> Optional[str]:
    hdr = request.headers.get("x-guest-token") or request.headers.get("X-Guest-Token")
    if hdr:
        return hdr.strip()
    cookie_val = request.cookies.get(GUEST_COOKIE_NAME)
    if cookie_val:
        return cookie_val.strip()
    return None


def _is_expired(expires_at_iso: str) -> bool:
    try:
        exp = datetime.fromisoformat(expires_at_iso)
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        return exp <= datetime.now(timezone.utc)
    except Exception:
        return True


def _resolve_active_session(request: Request, *, allow_expired_error: bool = True) -> Optional[Dict[str, Any]]:
    raw = _extract_raw_token(request)
    if not raw:
        return None
    sid = _verify_token(raw)
    if not sid:
        if allow_expired_error:
            raise HTTPException(status_code=401, detail="Guest session expired or invalid. Please sign up to continue.")
        return None
    sess = database.get_guest_session(sid)
    if not sess or _is_expired(sess["expiresAt"]):
        if allow_expired_error:
            raise HTTPException(status_code=401, detail="Guest session expired. Please create a free account to continue.")
        return None
    return sess


def _public_session_payload(sess: Dict[str, Any], token: Optional[str] = None) -> Dict[str, Any]:
    remaining = 0 if sess["allowanceConsumed"] else 1
    out: Dict[str, Any] = {
        "sessionId": sess["id"],
        "status": sess["status"],
        "allowanceConsumed": bool(sess["allowanceConsumed"]),
        "remainingSummaries": remaining,
        "hasUploadedFile": bool(sess["filePath"] and Path(sess["filePath"]).is_file()),
        "paper": {
            "filename": sess["originalFilename"],
            "title": sess["paperTitle"] or sess["originalFilename"],
            "fileType": sess.get("fileType") or Path(sess["originalFilename"] or "").suffix.lstrip(".").lower() or "pdf",
            "authors": sess["authors"],
            "pageCount": sess["pageCount"],
            "sizeBytes": sess["sizeBytes"],
        }
        if sess["originalFilename"]
        else None,
        "summary": sess["summary"],
        "migrated": bool(sess["migratedUserId"]),
        "migratedPaperId": sess["migratedPaperId"] or None,
        "expiresAt": sess["expiresAt"],
    }
    if token:
        out["guestToken"] = token
    return out


def _set_guest_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=GUEST_COOKIE_NAME,
        value=token,
        max_age=GUEST_TTL_HOURS * 3600,
        httponly=True,
        samesite="lax",
        path="/",
    )


def _token_for_session(sess: Dict[str, Any]) -> str:
    try:
        exp_dt = datetime.fromisoformat(sess["expiresAt"])
        if exp_dt.tzinfo is None:
            exp_dt = exp_dt.replace(tzinfo=timezone.utc)
        exp_epoch = int(exp_dt.timestamp())
    except Exception:
        exp_epoch = int(time.time()) + GUEST_TTL_HOURS * 3600
    return _sign_session(sess["id"], exp_epoch)


class GuestMigrateRequest(BaseModel):
    consent: bool = False


class GuestDocxExportRequest(BaseModel):
    filename: str = "paperpilot-guest-summary.docx"


@router.post("/session")
def init_or_resume_guest_session(request: Request, response: Response):
    """
    Creates or safely resumes the caller's signed guest session.
    Resuming a consumed session (via cookie, token, or client fingerprint) returns the
    consumed session cleanly without granting another free summary.
    """
    database.purge_expired_guest_sessions()
    fp = _client_fingerprint(request)
    _enforce_rate_limit(f"gsess:{fp}", limit=30, window_sec=60)

    # 1. Resume existing valid signed token/cookie if present
    sess = _resolve_active_session(request, allow_expired_error=False)
    # 2. Prevent clearing cookies/localStorage or looping POST /session to bypass allowance
    if not sess:
        sess = database.find_guest_session_by_fingerprint(fp)

    if not sess:
        sid = f"gst-{uuid.uuid4().hex[:12]}"
        exp_dt = datetime.now(timezone.utc) + timedelta(hours=GUEST_TTL_HOURS)
        sess = database.create_guest_session(sid, fp, exp_dt.isoformat())

    token = _token_for_session(sess)
    _set_guest_cookie(response, token)
    return _public_session_payload(sess, token=token)


@router.get("/summary")
def get_guest_summary(request: Request):
    """Returns the guest's current summary status & completed summary report (if generated)."""
    sess = _resolve_active_session(request, allow_expired_error=True)
    if not sess:
        raise HTTPException(status_code=401, detail="No active guest session.")
    return _public_session_payload(sess)


@router.post("/upload")
async def upload_guest_pdf(request: Request, response: Response, file: UploadFile = File(...)):
    """
    Accepts 1 valid research PDF for the guest's free trial.
    Failed uploads never consume the guest's free allowance.
    """
    fp = _client_fingerprint(request)
    _enforce_rate_limit(f"gup:{fp}", limit=10, window_sec=300)

    sess = _resolve_active_session(request, allow_expired_error=False)
    if not sess:
        # Also honor fingerprint lock: do not allow fresh upload after allowance consumed
        fp_sess = database.find_guest_session_by_fingerprint(fp)
        if fp_sess:
            sess = fp_sess
        else:
            raise HTTPException(status_code=401, detail="Guest session expired or missing. Please refresh or sign up.")

    if sess["allowanceConsumed"]:
        raise HTTPException(
            status_code=403,
            detail="Your free guest summary has already been used. Create a free account to summarize more papers.",
        )
    if sess["status"] == "summarizing":
        raise HTTPException(status_code=409, detail="Summarization is already in progress for your guest paper.")

    filename = Path(file.filename or "document.pdf").name or "document.pdf"
    if not document_extractor.is_supported_filename(filename):
        allowed = ", ".join(e.upper().lstrip(".") for e in document_extractor.SUPPORTED_EXTENSIONS)
        raise HTTPException(status_code=400, detail=f"Unsupported file format. Supported formats: {allowed}.")

    session_dir = GUEST_STORAGE_DIR / sess["id"]
    session_dir.mkdir(parents=True, exist_ok=True)
    safe_name = _safe_doc_filename(filename)
    dest_path = session_dir / safe_name

    # Remove prior un-summarized guest file if guest replaces document before consuming allowance
    if sess["filePath"] and Path(sess["filePath"]).resolve() != dest_path.resolve():
        try:
            Path(sess["filePath"]).unlink(missing_ok=True)
        except OSError:
            pass

    try:
        total_bytes, sha256_hex = papers_router._store_upload(file, dest_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    # Duplicate content hash in the same guest session returns immediately without rewriting
    if sess["fileHash"] and sess["fileHash"] == sha256_hex and sess["filePath"] and Path(sess["filePath"]).is_file():
        token = _token_for_session(sess)
        _set_guest_cookie(response, token)
        return _public_session_payload(sess, token=token)

    try:
        extracted = document_extractor.extract_document_content(
            dest_path,
            original_filename=filename,
            declared_mime=file.content_type,
        )
    except (document_extractor.DocumentValidationError, document_extractor.DocumentExtractionError) as exc:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="This document appears corrupted or unreadable.")

    updated = database.update_guest_session(
        sess["id"],
        status="uploaded",
        file_path=str(dest_path),
        file_type=extracted["file_type"],
        original_filename=filename,
        file_hash=sha256_hex,
        size_bytes=total_bytes,
        page_count=int(extracted.get("page_count") or 1),
        paper_title=extracted.get("document_title") or filename.rsplit(".", 1)[0],
    )
    token = _token_for_session(updated)
    _set_guest_cookie(response, token)
    return _public_session_payload(updated, token=token)


@router.post("/summarize")
def summarize_guest_pdf(request: Request, response: Response):
    """
    Runs PaperPilot's Qwen2.5-0.5B-Instruct + PaperPilot LoRA hierarchical summarizer
    once per guest session. Only marks allowance_consumed=1 after successful completion.
    """
    sess = _resolve_active_session(request, allow_expired_error=True)
    if not sess:
        raise HTTPException(status_code=401, detail="Guest session expired or invalid.")

    fp = _client_fingerprint(request)
    _enforce_rate_limit(f"gsum:{fp}", limit=6, window_sec=300)

    lock = _get_session_lock(sess["id"])
    if not lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Summary generation is already in progress for this session.")

    try:
        # Re-read fresh DB row inside lock to prevent parallel race bypass
        fresh = database.get_guest_session(sess["id"])
        if not fresh or _is_expired(fresh["expiresAt"]):
            raise HTTPException(status_code=401, detail="Guest session expired.")
        if fresh["allowanceConsumed"]:
            raise HTTPException(
                status_code=403,
                detail="Your one-time free guest summary has been used. Please create a free account to continue.",
            )
        fp_existing = database.find_guest_session_by_fingerprint(fp)
        if fp_existing and fp_existing["allowanceConsumed"] and fp_existing["id"] != fresh["id"]:
            raise HTTPException(
                status_code=403,
                detail="A free guest summary has already been generated from this browser/network. Create an account to continue.",
            )

        stored_file = fresh["filePath"]
        if not stored_file or not Path(stored_file).is_file():
            raise HTTPException(status_code=400, detail="Please upload a supported research document before generating a summary.")

        database.update_guest_session(fresh["id"], status="summarizing")
        try:
            result = hierarchical_summarizer.summarize_full_document(
                stored_file,
                paper_title=fresh["paperTitle"] or fresh["originalFilename"],
                original_filename=fresh["originalFilename"],
            )
        except llm_service.ModelUnavailableError as exc:
            database.update_guest_session(fresh["id"], status="uploaded")
            raise HTTPException(status_code=503, detail=str(exc))
        except ValueError as exc:
            database.update_guest_session(fresh["id"], status="uploaded")
            raise HTTPException(status_code=422, detail=str(exc))
        except Exception:
            logger.exception("Guest summarization failed for session %s", fresh["id"])
            database.update_guest_session(fresh["id"], status="uploaded")
            raise HTTPException(status_code=500, detail="Could not summarize this document. Your free trial allowance was not consumed.")

        summary_payload = {
            "paperId": fresh["id"],
            "paperTitle": result["title"],
            "fileType": result.get("fileType") or fresh.get("fileType") or "pdf",
            "unitLabel": result.get("unitLabel") or "pages",
            "fieldLabels": result.get("fieldLabels"),
            "authors": result["authors"],
            "modelVersion": result["model"],
            "structured": result["structured"],
            "evidence": result["evidence"],
            "pageCount": result["pageCount"],
            "chunkCount": result["chunkCount"],
            "generatedAt": datetime.now(timezone.utc).isoformat(),
        }

        completed = database.update_guest_session(
            fresh["id"],
            status="completed",
            allowance_consumed=1,
            paper_title=result["title"],
            authors=result["authors"],
            page_count=result["pageCount"],
            cleaned_text=result["cleanedText"],
            original_text=result["originalText"],
            sections=result["sections"],
            summary=summary_payload,
        )
        token = _token_for_session(completed)
        _set_guest_cookie(response, token)
        return _public_session_payload(completed, token=token)
    finally:
        lock.release()


@router.post("/export/docx")
def export_guest_docx(body: GuestDocxExportRequest, request: Request):
    """Downloads a valid .docx document for the visitor's completed guest summary."""
    sess = _resolve_active_session(request, allow_expired_error=True)
    if not sess or not sess.get("summary"):
        raise HTTPException(status_code=404, detail="No completed guest summary found for this session.")

    summary = sess["summary"]
    structured = summary.get("structured") or {}
    sections = []
    custom_labels = summary.get("fieldLabels") or (summary.get("evidence") or {}).get("fieldLabels") or {}
    for key, label in hierarchical_summarizer.SUMMARY_FIELDS:
        entry = structured.get(key) or {}
        content = entry.get("content") or hierarchical_summarizer.NOT_SPECIFIED
        cites = entry.get("citations") or []
        locs = ", ".join(str(c.get("locationLabel") or f"p. {c.get('page', 1)}") for c in cites)
        cite_str = f" ({locs})" if locs else ""
        sections.append({"title": custom_labels.get(key, label), "content": f"{content}{cite_str}"})

    data = export_service.build_docx_bytes(
        {
            "kind": "summary",
            "title": summary.get("paperTitle") or sess["paperTitle"] or "Research Paper Summary",
            "subtitle": summary.get("modelVersion") or "PaperPilot Guest Summary",
            "sections": sections,
            "references": [],
        }
    )
    safe_name = "".join(c if c.isalnum() or c in "._-" else "_" for c in body.filename).strip("_") or "paperpilot-guest-summary.docx"
    if not safe_name.lower().endswith(".docx"):
        safe_name += ".docx"
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@router.post("/migrate")
def migrate_guest_summary_to_account(
    body: GuestMigrateRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Imports a guest's uploaded PDF and completed summary into their newly created or
    signed-in PaperPilot personal library, only when explicit consent=true is supplied.
    """
    if not body.consent:
        raise HTTPException(status_code=400, detail="Explicit user consent is required to import your guest paper.")

    sess = _resolve_active_session(request, allow_expired_error=True)
    if not sess:
        raise HTTPException(status_code=401, detail="Guest session not found or expired.")
    if not sess.get("summary") or not sess["filePath"] or not Path(sess["filePath"]).is_file():
        raise HTTPException(status_code=404, detail="No completed guest paper/summary available to import.")

    user_id = current_user["id"]
    if sess["migratedUserId"] == user_id and sess["migratedPaperId"]:
        existing = database.get_paper(sess["migratedPaperId"], user_id=user_id, include_sections=False)
        if existing:
            return {"paperId": existing["id"], "alreadyExisted": True, "paper": existing}

    # Check if user already uploaded an identical content hash in their library
    if sess["fileHash"]:
        dup = database.find_paper_by_hash(user_id, sess["fileHash"])
        if dup and dup.get("file_path") and Path(dup["file_path"]).is_file():
            database.update_guest_session(sess["id"], migrated_user_id=user_id, migrated_paper_id=dup["id"])
            return {"paperId": dup["id"], "alreadyExisted": True, "paper": dup}

    paper_id = f"paper-{uuid.uuid4().hex[:8]}"
    user_dir = papers_router.STORAGE_DIR / str(user_id) / paper_id
    user_dir.mkdir(parents=True, exist_ok=True)
    safe_name = _safe_doc_filename(sess["originalFilename"] or "document.pdf")
    dest_path = user_dir / safe_name
    shutil.copy2(sess["filePath"], dest_path)

    summary = sess["summary"]
    file_type = (summary.get("fileType") or sess.get("fileType") or Path(safe_name).suffix.lstrip(".") or "pdf").lower()
    result_for_persist = {
        "title": summary.get("paperTitle") or sess["paperTitle"] or safe_name,
        "authors": summary.get("authors") or sess["authors"] or [],
        "fileType": file_type,
        "unitLabel": summary.get("unitLabel") or document_extractor.UNIT_LABELS.get(file_type, "pages"),
        "sections": sess["sections"] or [],
        "cleanedText": sess["cleanedText"],
        "originalText": sess["originalText"],
        "structured": summary["structured"],
        "evidence": summary["evidence"],
        "model": summary["modelVersion"],
        "pageCount": summary.get("pageCount") or sess["pageCount"] or 1,
        "chunkCount": summary.get("chunkCount") or 1,
    }
    base_paper = {
        "id": paper_id,
        "title": result_for_persist["title"],
        "authors": result_for_persist["authors"],
        "year": datetime.now(timezone.utc).year,
        "venue": "Imported from Guest Trial",
        "abstract": (result_for_persist["structured"].get("paperOverview") or {}).get("content", ""),
        "status": "Summary generated",
        "pdfSize": papers_router._format_size(sess["sizeBytes"] or dest_path.stat().st_size),
        "addedAt": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "originalFilename": sess["originalFilename"] or safe_name,
        "sizeBytes": sess["sizeBytes"] or dest_path.stat().st_size,
        "pageCount": result_for_persist["pageCount"],
        "uploadedAt": datetime.now(timezone.utc).isoformat(),
        "contentHash": sess["fileHash"],
        "file_path": str(dest_path),
        "fileType": file_type,
        "mimeType": document_extractor.MIME_BY_TYPE.get(file_type, "application/octet-stream"),
        "unitLabel": result_for_persist["unitLabel"],
    }
    papers_router._persist_summary_result(paper_id, user_id, base_paper, str(dest_path), result_for_persist)
    database.update_guest_session(sess["id"], migrated_user_id=user_id, migrated_paper_id=paper_id)
    background_tasks.add_task(papers_router._preindex_uploaded_pdf, paper_id, user_id, str(dest_path))

    saved_paper = database.get_paper(paper_id, user_id=user_id, include_sections=False)
    return {"paperId": paper_id, "alreadyExisted": False, "paper": saved_paper}
