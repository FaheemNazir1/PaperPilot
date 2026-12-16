"""
Literature Review Studio, Comparative Research Analysis, Research Gaps, History, and DOCX Export endpoints.
"""
from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend.auth.firebase_auth import get_current_user
from backend.db.database import (
    cancel_comparison_job,
    cancel_gap_report,
    cancel_review_job,
    create_comparison_job,
    create_gap_report,
    create_review_job,
    delete_comparison_job,
    delete_gap_report,
    delete_review_job,
    find_active_comparison_job,
    find_active_gap_report,
    find_active_review_job,
    get_comparison_job,
    get_gap_report,
    get_paper,
    get_review_job,
    list_comparison_jobs,
    list_gap_reports,
    list_review_jobs,
    list_studio_history,
    update_comparison_job_title,
    update_gap_report,
    update_review_job_report,
)
from backend.services import export_service, llm_service, review_engine

router = APIRouter(prefix="/studio", tags=["studio"])


class GeneralReviewJobRequest(BaseModel):
    paper_ids: List[str] = Field(..., min_length=1, max_length=12)
    topic: str = Field(default="", max_length=500)
    instructions: str = Field(default="", max_length=1500)


class ComparisonJobRequest(BaseModel):
    paper_ids: List[str] = Field(..., min_length=2, max_length=10)
    objective: str = Field(..., min_length=3, max_length=500)
    criteria: List[str] = Field(default_factory=list, max_length=12)


class GapJobRequest(BaseModel):
    force: bool = False


class RenameOrEditReviewRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=300)
    sections: Optional[List[Dict[str, Any]]] = None


class RenameReportRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)


class EditGapReportRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=300)
    synthesis: Optional[str] = None


class DocxExportRequest(BaseModel):
    kind: str = Field(default="general_review")
    title: str = Field(..., min_length=1, max_length=300)
    subtitle: str = Field(default="")
    topic: str = Field(default="")
    selectedPapers: List[str] = Field(default_factory=list)
    generatedAt: str = Field(default="")
    sections: List[Dict[str, str]] = Field(default_factory=list)
    table: Dict[str, Any] | None = None
    references: List[Any] = Field(default_factory=list)
    filename: str = Field(default="paperpilot-report.docx")


def _validate_paper_access(paper_ids: List[str], user_id: int) -> List[str]:
    deduped = list(dict.fromkeys(paper_ids))
    missing = [pid for pid in deduped if not get_paper(pid, user_id=user_id, include_sections=False)]
    if missing:
        raise HTTPException(
            status_code=404,
            detail=f"Paper(s) not found or not accessible: {', '.join(missing)}",
        )
    return deduped


@router.get("/history")
def get_studio_history(current_user: Dict[str, Any] = Depends(get_current_user)):
    """Unified Research History across generated reviews, comparisons, and gap reports."""
    return list_studio_history(current_user["id"])


@router.post("/reviews")
def start_general_review_job(
    body: GeneralReviewJobRequest,
    background_tasks: BackgroundTasks,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    user_id = current_user["id"]
    paper_ids = _validate_paper_access(body.paper_ids, user_id)
    topic = body.topic.strip()
    instructions = body.instructions.strip()

    # Prevent duplicate concurrent jobs for the exact same papers + topic + instructions
    existing = find_active_review_job(user_id, paper_ids, topic, instructions)
    if existing:
        return existing

    job_id = f"rev-{uuid.uuid4().hex[:10]}"
    job = create_review_job(
        job_id=job_id,
        user_id=user_id,
        mode="general",
        topic=topic,
        instructions=instructions,
        paper_ids=paper_ids,
    )
    background_tasks.add_task(
        review_engine.execute_general_review_job,
        job_id,
        user_id,
        paper_ids,
        topic,
        instructions,
    )
    return job


@router.get("/reviews")
def get_review_jobs_list(current_user: Dict[str, Any] = Depends(get_current_user)):
    return list_review_jobs(current_user["id"])


@router.get("/reviews/{job_id}")
def get_review_job_status(job_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    job = get_review_job(job_id, current_user["id"])
    if not job:
        raise HTTPException(status_code=404, detail="Literature review job not found.")
    return job


@router.post("/reviews/{job_id}/cancel")
def cancel_review_job_endpoint(job_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    job = cancel_review_job(job_id, current_user["id"])
    if not job:
        raise HTTPException(status_code=404, detail="Literature review job not found.")
    return job


@router.post("/reviews/{job_id}/retry")
def retry_review_job_endpoint(
    job_id: str,
    background_tasks: BackgroundTasks,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    user_id = current_user["id"]
    old = get_review_job(job_id, user_id)
    if not old:
        raise HTTPException(status_code=404, detail="Literature review job not found.")
    paper_ids = _validate_paper_access(old["paperIds"], user_id)
    new_id = f"rev-{uuid.uuid4().hex[:10]}"
    job = create_review_job(
        job_id=new_id,
        user_id=user_id,
        mode=old["mode"],
        topic=old["topic"],
        instructions=old["instructions"],
        paper_ids=paper_ids,
    )
    background_tasks.add_task(
        review_engine.execute_general_review_job,
        new_id,
        user_id,
        paper_ids,
        old["topic"],
        old["instructions"],
    )
    return job


@router.patch("/reviews/{job_id}")
def update_review_report_endpoint(
    job_id: str,
    body: RenameOrEditReviewRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    updated = update_review_job_report(
        job_id,
        current_user["id"],
        title=body.title,
        sections=body.sections,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Literature review job not found.")
    return updated


@router.delete("/reviews/{job_id}")
def delete_review_job_endpoint(job_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    if not delete_review_job(job_id, current_user["id"]):
        raise HTTPException(status_code=404, detail="Literature review job not found.")
    return {"deleted": True, "id": job_id}


@router.post("/comparisons")
def start_comparison_job(
    body: ComparisonJobRequest,
    background_tasks: BackgroundTasks,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    user_id = current_user["id"]
    paper_ids = _validate_paper_access(body.paper_ids, user_id)
    if len(paper_ids) < 2:
        raise HTTPException(status_code=422, detail="Select at least 2 distinct papers to compare.")
    objective = body.objective.strip()

    existing = find_active_comparison_job(user_id, paper_ids, objective, body.criteria)
    if existing:
        return existing

    job_id = f"cmp-{uuid.uuid4().hex[:10]}"
    job = create_comparison_job(
        job_id=job_id,
        user_id=user_id,
        objective=objective,
        criteria=body.criteria,
        paper_ids=paper_ids,
    )
    background_tasks.add_task(
        review_engine.execute_comparison_job,
        job_id,
        user_id,
        paper_ids,
        objective,
        body.criteria,
    )
    return job


@router.get("/comparisons")
def get_comparison_jobs_list(current_user: Dict[str, Any] = Depends(get_current_user)):
    return list_comparison_jobs(current_user["id"])


@router.get("/comparisons/{job_id}")
def get_comparison_job_status(job_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    job = get_comparison_job(job_id, current_user["id"])
    if not job:
        raise HTTPException(status_code=404, detail="Comparison job not found.")
    return job


@router.post("/comparisons/{job_id}/cancel")
def cancel_comparison_job_endpoint(job_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    job = cancel_comparison_job(job_id, current_user["id"])
    if not job:
        raise HTTPException(status_code=404, detail="Comparison job not found.")
    return job


@router.post("/comparisons/{job_id}/retry")
def retry_comparison_job_endpoint(
    job_id: str,
    background_tasks: BackgroundTasks,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    user_id = current_user["id"]
    old = get_comparison_job(job_id, user_id)
    if not old:
        raise HTTPException(status_code=404, detail="Comparison job not found.")
    paper_ids = _validate_paper_access(old["paperIds"], user_id)
    new_id = f"cmp-{uuid.uuid4().hex[:10]}"
    job = create_comparison_job(
        job_id=new_id,
        user_id=user_id,
        objective=old["objective"],
        criteria=old["criteria"],
        paper_ids=paper_ids,
    )
    background_tasks.add_task(
        review_engine.execute_comparison_job,
        new_id,
        user_id,
        paper_ids,
        old["objective"],
        old["criteria"],
    )
    return job


@router.patch("/comparisons/{job_id}")
def rename_comparison_job_endpoint(
    job_id: str,
    body: RenameReportRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    updated = update_comparison_job_title(job_id, current_user["id"], body.title)
    if not updated:
        raise HTTPException(status_code=404, detail="Comparison job not found.")
    return updated


@router.delete("/comparisons/{job_id}")
def delete_comparison_job_endpoint(job_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    if not delete_comparison_job(job_id, current_user["id"]):
        raise HTTPException(status_code=404, detail="Comparison job not found.")
    return {"deleted": True, "id": job_id}


@router.get("/research-gaps")
def get_research_gaps(current_user: Dict[str, Any] = Depends(get_current_user)):
    return review_engine.aggregate_library_research_gaps(current_user["id"])


@router.post("/research-gaps/synthesize")
def synthesize_research_gaps(
    refresh: bool = False,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """Runs Qwen2.5 + PaperPilot LoRA to synthesize cross-library research gaps (uses signature-validated cache unless refresh=true)."""
    try:
        return review_engine.synthesize_library_research_gaps(current_user["id"], force=refresh)
    except llm_service.ModelUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/gap-jobs")
def start_gap_report_job(
    body: GapJobRequest,
    background_tasks: BackgroundTasks,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    user_id = current_user["id"]
    existing = find_active_gap_report(user_id)
    if existing:
        return existing
    agg = review_engine.aggregate_library_research_gaps(user_id)
    paper_ids = list({d["paperId"] for d in agg["documentedLimitations"] if d.get("paperId")})
    rep_id = f"gap-{uuid.uuid4().hex[:10]}"
    rep = create_gap_report(
        report_id=rep_id,
        user_id=user_id,
        title=f"Research Gaps Synthesis ({agg['summarizedPapers']} summaries)",
        objective="Cross-library research gaps & future directions",
        paper_ids=paper_ids,
        status="queued",
        stage="Queued",
    )
    background_tasks.add_task(review_engine.execute_gap_report_job, rep_id, user_id, body.force)
    return rep


@router.get("/gap-reports")
def list_gap_reports_endpoint(current_user: Dict[str, Any] = Depends(get_current_user)):
    return list_gap_reports(current_user["id"])


@router.get("/gap-reports/{report_id}")
def get_gap_report_endpoint(report_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    rep = get_gap_report(report_id, current_user["id"])
    if not rep:
        raise HTTPException(status_code=404, detail="Research gap report not found.")
    return rep


@router.post("/gap-jobs/{report_id}/cancel")
def cancel_gap_report_endpoint(report_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    rep = cancel_gap_report(report_id, current_user["id"])
    if not rep:
        raise HTTPException(status_code=404, detail="Research gap report not found.")
    return rep


@router.post("/gap-jobs/{report_id}/retry")
def retry_gap_report_endpoint(
    report_id: str,
    background_tasks: BackgroundTasks,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    user_id = current_user["id"]
    old = get_gap_report(report_id, user_id)
    if not old:
        raise HTTPException(status_code=404, detail="Research gap report not found.")
    new_id = f"gap-{uuid.uuid4().hex[:10]}"
    rep = create_gap_report(
        report_id=new_id,
        user_id=user_id,
        title=old["title"],
        objective=old["objective"],
        paper_ids=old["paperIds"],
        status="queued",
        stage="Queued",
    )
    background_tasks.add_task(review_engine.execute_gap_report_job, new_id, user_id, True)
    return rep


@router.patch("/gap-reports/{report_id}")
def edit_gap_report_endpoint(
    report_id: str,
    body: EditGapReportRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    user_id = current_user["id"]
    existing = get_gap_report(report_id, user_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Research gap report not found.")
    result = dict(existing["result"]) if existing.get("result") else None
    if body.synthesis is not None and result is not None and result.get("synthesizedOverview"):
        result["synthesizedOverview"] = {
            **result["synthesizedOverview"],
            "synthesis": body.synthesis,
        }
    update_gap_report(report_id, title=body.title, result=result)
    return get_gap_report(report_id, user_id)


@router.delete("/gap-reports/{report_id}")
def delete_gap_report_endpoint(report_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    if not delete_gap_report(report_id, current_user["id"]):
        raise HTTPException(status_code=404, detail="Research gap report not found.")
    return {"deleted": True, "id": report_id}


def _safe_export_filename(raw: str, ext: str, fallback: str) -> str:
    safe_name = "".join(c if c.isalnum() or c in "._-" else "_" for c in (raw or "")).strip("_") or fallback
    if not safe_name.lower().endswith(ext):
        safe_name += ext
    return safe_name


@router.post("/export/docx")
def export_docx(
    body: DocxExportRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """Generates and downloads a valid .docx report preserving headings, tables, and citations."""
    _ = current_user
    data = export_service.build_docx_bytes(body.model_dump())
    safe_name = _safe_export_filename(body.filename, ".docx", "paperpilot-report.docx")
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@router.post("/export/pdf")
def export_pdf(
    body: DocxExportRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """Generates and downloads a clean, searchable A4 PDF containing ONLY the research report document."""
    _ = current_user
    data = export_service.build_pdf_bytes(body.model_dump())
    safe_name = _safe_export_filename(body.filename, ".pdf", "PaperPilot_Literature_Review.pdf")
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )
