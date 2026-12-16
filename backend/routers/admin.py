"""
Protected Developer Diagnostics & Backup endpoints for PaperPilot administrators.

Never exposes API keys, Firebase private keys, raw tokens, or user document contents.
"""
from __future__ import annotations

import os
from typing import Any, Dict, Set

from fastapi import APIRouter, Depends, HTTPException

from backend.auth.firebase_auth import get_current_user
from backend.chat import embeddings, llm
from backend.db.database import DATA_DIR, create_database_backup, get_db_connection, list_failed_jobs
from backend.services import diagnostics, llm_service

router = APIRouter(prefix="/admin", tags=["admin"])


def _csv_env(name: str) -> Set[str]:
    return {item.strip().lower() for item in os.getenv(name, "").split(",") if item.strip()}


def require_admin(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    """
    Restricts diagnostics & backups to configured admins (ADMIN_EMAILS / ADMIN_UIDS).
    When no explicit admin list is configured in local development, permits only the
    workspace's primary user account (user_id == 1) unless PAPERPILOT_REQUIRE_EXPLICIT_ADMIN=true.
    """
    admin_emails = _csv_env("ADMIN_EMAILS")
    admin_uids = {item.strip() for item in os.getenv("ADMIN_UIDS", "").split(",") if item.strip()}
    email = (current_user.get("email") or "").strip().lower()
    uid = (current_user.get("uid") or "").strip()

    if admin_emails or admin_uids:
        if (email and email in admin_emails) or (uid and uid in admin_uids):
            return current_user
        raise HTTPException(status_code=403, detail="Administrator access required.")

    if os.getenv("PAPERPILOT_REQUIRE_EXPLICIT_ADMIN", "").lower() == "true":
        raise HTTPException(status_code=403, detail="Administrator access required.")

    # Local dev fallback: permit only the primary account (id == 1) or lowest-ID user
    if int(current_user.get("id") or 0) == 1:
        return current_user
    raise HTTPException(status_code=403, detail="Administrator access required.")


@router.get("/diagnostics")
def get_admin_diagnostics(_admin: Dict[str, Any] = Depends(require_admin)):
    with get_db_connection() as conn:
        counts = {
            "users": conn.execute("SELECT COUNT(*) FROM users").fetchone()[0],
            "papers": conn.execute("SELECT COUNT(*) FROM papers WHERE is_demo = 0 OR is_demo IS NULL").fetchone()[0],
            "summaries": conn.execute("SELECT COUNT(*) FROM paper_summaries").fetchone()[0],
            "reviewJobs": conn.execute("SELECT COUNT(*) FROM review_jobs").fetchone()[0],
            "comparisonJobs": conn.execute("SELECT COUNT(*) FROM comparison_jobs").fetchone()[0],
            "gapReports": conn.execute("SELECT COUNT(*) FROM research_gap_reports").fetchone()[0],
            "chatSessions": conn.execute("SELECT COUNT(*) FROM chat_sessions").fetchone()[0],
        }

    backup_dir = DATA_DIR / "backups"
    backups = (
        sorted(
            [
                {"filename": p.name, "sizeBytes": p.stat().st_size}
                for p in backup_dir.glob("paperpilot_*.db")
            ],
            key=lambda x: x["filename"],
            reverse=True,
        )[:5]
        if backup_dir.is_dir()
        else []
    )

    return {
        "models": {
            "qwen": {
                "baseModel": llm_service.BASE_MODEL_ID,
                "available": llm_service.is_model_available(),
                "loaded": llm_service.is_model_loaded(),
                "loadError": llm_service.get_load_error(),
            },
            "loraAdapter": {
                "configured": llm_service.LORA_PATH.is_dir(),
                "weightsPresent": (llm_service.LORA_PATH / "adapter_model.safetensors").is_file(),
            },
            "minilm": {
                "backend": embeddings.backend_name(),
                "modelName": embeddings.LOCAL_MODEL_NAME if embeddings.backend_name() == "local" else embeddings.gemini_model(),
                "loaded": embeddings._local_model is not None,
            },
            "gemini": {
                "configured": llm.is_configured(),
                "primaryModel": llm.model_name(),
                "fallbackModel": llm.fallback_model_name(),
            },
        },
        "runtime": diagnostics.get_runtime_metrics(),
        "system": diagnostics.get_system_usage(),
        "database": {
            "counts": counts,
            "recentBackups": backups,
        },
        "failedJobs": list_failed_jobs(),
    }


@router.post("/backup")
def trigger_database_backup(_admin: Dict[str, Any] = Depends(require_admin)):
    """Creates a safe online SQLite backup inside DATA_DIR/backups/."""
    return create_database_backup(reason="admin_manual")
