import json
import logging
import re
import threading
import time
import uuid
from collections import defaultdict, deque
from typing import Any, Deque, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.auth.firebase_auth import get_current_user
from backend.chat import embeddings
from backend.chat import index as paper_index
from backend.chat import intent, llm, topic
from backend.db.database import (
    append_chat_message,
    clear_chat_session,
    create_chat_session,
    delete_chat_session,
    get_all_papers,
    get_chat_session,
    get_owned_papers_with_paths,
    list_chat_sessions,
)
from backend.services import diagnostics

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])

MAX_MESSAGE_CHARS = 2000
MAX_HISTORY_TURNS = 8
MAX_HISTORY_CHARS = 1500
MAX_PAPERS_PER_QUESTION = 8
# Relevance thresholds live with each embedding backend (backend/chat/embeddings.py): cosine scores
# from different embedding models are not comparable.
RATE_LIMIT_PER_MINUTE = 20

# Categories whose answers must rest on the user's papers; without evidence we say so
# instead of letting the model fill the gap from memory.
PAPER_GROUNDED = {
    intent.PAPER_UNDERSTANDING,
    intent.PAPER_COMPARISON,
    intent.LITERATURE_SURVEY,
    intent.RESEARCH_GAPS,
    intent.DATASETS_AND_EXPERIMENTS,
    intent.RESULTS_AND_LIMITATIONS,
}

NO_PAPERS_MESSAGE = (
    "I need papers to analyze before I can answer this. Upload a paper to your library (and select it here) "
    "and I'll ground my answer in its actual text. I won't invent findings or citations."
)
INSUFFICIENT_EVIDENCE_MESSAGE = (
    "I couldn't find sufficient information about this in your uploaded research papers. "
    "Upload a relevant paper or select additional studies; I won't invent findings or citations."
)


class ChatTurn(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=10_000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    paper_ids: Optional[List[str]] = Field(default=None, max_length=50)
    history: List[ChatTurn] = Field(default_factory=list, max_length=50)
    session_id: Optional[str] = Field(default=None, max_length=64)


class CreateSessionRequest(BaseModel):
    title: str = Field(default="New Research Chat", max_length=160)
    paper_ids: List[str] = Field(default_factory=list, max_length=50)


_rate_lock = threading.Lock()
_recent_requests: Dict[int, Deque[float]] = defaultdict(deque)


def _check_rate_limit(user_id: int) -> None:
    now = time.monotonic()
    with _rate_lock:
        window = _recent_requests[user_id]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= RATE_LIMIT_PER_MINUTE:
            raise HTTPException(status_code=429, detail="You're sending messages too quickly. Please wait a moment.")
        window.append(now)


def _clean_history(history: List[ChatTurn]) -> List[Dict[str, str]]:
    return [
        {"role": t.role, "content": t.content.strip()[:MAX_HISTORY_CHARS]}
        for t in history[-MAX_HISTORY_TURNS:]
        if t.content.strip()
    ]


def _previous_category(history: List[Dict[str, str]]) -> Optional[str]:
    """Last in-scope category among earlier user messages (derived server-side, never trusted from the client)."""
    for turn in reversed(history):
        if turn["role"] == "user":
            result = intent.classify_intent(turn["content"])
            if result.in_scope:
                return result.category
    return None


def _reply(category: str, answer: str, status: str, **extra: Any) -> Dict[str, Any]:
    base: Dict[str, Any] = {
        "category": category,
        "status": status,  # answered | refused | clarify | no_papers | insufficient_evidence
        "answer": answer,
        "citations": [],
        "evidence": {"papersSearched": [], "papersUnavailable": []},
        "model": None,
    }
    base.update(extra)
    return base


# Words in a question that name the part of a paper it is about -> section labels to favour.
_SECTION_HINTS = (
    (re.compile(r"\bmethod(s|ology|ologies)?\b|\bapproach\b|\bhow did (the )?(authors|they)\b|\balgorithm\b|\barchitecture\b", re.I), {"methodology"}),
    (re.compile(r"\blimitations?\b|\bweakness(es)?\b|\bfuture work\b|\bgaps?\b|\bshortcomings?\b", re.I), {"limitations", "discussion", "conclusion"}),
    (re.compile(r"\babstract\b|\bsummari[sz]e\b|\bcontributions?\b|\bmain idea\b|\bresearch problem\b|\bmotivation\b|\boverview\b", re.I), {"abstract", "introduction", "body"}),
    (re.compile(r"\bresults?\b|\bfindings?\b|\bperformance\b|\baccuracy\b|\bevaluation\b|\bmetrics?\b", re.I), {"results", "discussion"}),
    (re.compile(r"\bdatasets?\b|\bexperiment(s|al)?\b|\bsetup\b|\bbaselines?\b", re.I), {"methodology", "results"}),
    (re.compile(r"\bconclusions?\b", re.I), {"conclusion"}),
    (re.compile(r"\bintroduction\b|\bbackground\b|\brelated work\b", re.I), {"introduction"}),
)


def _section_hints(message: str) -> set:
    hints: set = set()
    for pattern, sections in _SECTION_HINTS:
        if pattern.search(message):
            hints |= sections
    return hints


def _owned_papers(user_id: int, requested_ids: Optional[List[str]]) -> List[Dict[str, Any]]:
    """Single-query lookup of caller's own uploaded papers that have a stored PDF."""
    return get_owned_papers_with_paths(user_id, requested_ids)


def _citations_used(answer: str, chunks: List[paper_index.Chunk]) -> List[Dict[str, Any]]:
    used = sorted({int(n) for n in re.findall(r"\[(\d{1,2})\]", answer) if 1 <= int(n) <= len(chunks)})
    citations = []
    for n in used:
        c = chunks[n - 1]
        loc_type = getattr(c, "location_type", "pdf_page") or "pdf_page"
        loc_label = c.formatted_location() if hasattr(c, "formatted_location") else (
            f"p. {c.page_start}" if c.page_start == c.page_end else f"pp. {c.page_start}-{c.page_end}"
        )
        citations.append(
            {
                "ref": n,
                "paperId": c.paper_id,
                "paperTitle": c.paper_title,
                "section": c.section.replace("|", ", "),
                "pageStart": c.page_start,
                "pageEnd": c.page_end,
                "locationLabel": loc_label,
                "locationType": loc_type,
                "chunkId": c.chunk_id,
                "excerpt": c.text[:260] + ("…" if len(c.text) > 260 else ""),
            }
        )
    return citations


def _prepare_chat_turn(user_id: int, body: ChatRequest) -> Dict[str, Any]:
    """
    Shared gate, single-query ownership lookup, MiniLM retrieval & topic verification.
    Returns either {"early": dict_reply} or {"message", "history", "category", "chunks", "evidence", "unavailable"}.
    """
    _check_rate_limit(user_id)

    message = body.message.strip()
    history = _clean_history(body.history)

    result = intent.classify_intent(message, previous_category=_previous_category(history))
    if result.category == intent.OUT_OF_SCOPE:
        return {"early": _reply(result.category, intent.REFUSAL_MESSAGE, "refused")}
    if result.category == intent.UNCLEAR:
        return {"early": _reply(result.category, intent.CLARIFY_MESSAGE, "clarify")}

    papers = _owned_papers(user_id, body.paper_ids)
    truncated = len(papers) > MAX_PAPERS_PER_QUESTION
    papers = papers[:MAX_PAPERS_PER_QUESTION]

    if not papers and (result.category in PAPER_GROUNDED or body.paper_ids):
        return {"early": _reply(result.category, NO_PAPERS_MESSAGE, "no_papers")}

    if not llm.is_configured():
        raise HTTPException(status_code=503, detail="The Research Mentor's language model is not configured on this server.")

    searched: List[Dict[str, Any]] = []
    unavailable: List[Dict[str, Any]] = []
    chunks: List[paper_index.Chunk] = []
    try:
        states_by_id = paper_index.ensure_papers_indexed_batch(papers)
        for paper in papers:
            state = states_by_id.get(paper["id"], {"status": paper_index.STATUS_FAILED, "detail": "Index state unavailable"})
            if state["status"] == paper_index.STATUS_READY:
                searched.append({"id": paper["id"], "title": paper["title"]})
            else:
                unavailable.append({"id": paper["id"], "title": paper["title"], "reason": state["detail"]})
        if searched:
            t_ret = time.perf_counter()
            per_paper = 4 if len(searched) == 1 else 3
            found = paper_index.search(
                message, searched, per_paper_k=per_paper, total_k=6, section_hints=_section_hints(message)
            )
            profile = embeddings.profile()
            chunks = [c for c in found if c.score >= profile.min_relevance]
            terms = topic.topic_terms(message)
            if chunks and terms:
                if not paper_index.is_topic_supported(terms, searched, profile.topic_semantic_min):
                    chunks = []
            diagnostics.record_timing("mentor_retrieval", (time.perf_counter() - t_ret) * 1000)
    except paper_index.EmbeddingsUnavailable as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))

    evidence = {
        "papersSearched": searched,
        "papersUnavailable": unavailable,
        "paperSetTruncated": truncated,
    }

    if result.category in PAPER_GROUNDED and not chunks:
        if not searched and unavailable:
            reasons = "; ".join(f'"{u["title"]}": {u["reason"]}' for u in unavailable)
            return {
                "early": _reply(
                    result.category,
                    f"I couldn't read the text of your selected paper(s), so I can't analyze them. {reasons}",
                    "insufficient_evidence",
                    evidence=evidence,
                )
            }
        return {
            "early": _reply(result.category, INSUFFICIENT_EVIDENCE_MESSAGE, "insufficient_evidence", evidence=evidence)
        }

    return {
        "message": message,
        "history": history,
        "category": result.category,
        "chunks": chunks,
        "evidence": evidence,
        "unavailable_strs": [f'"{u["title"]}" ({u["reason"]})' for u in unavailable],
    }


def _persist_chat_turn(
    session_id: Optional[str],
    user_id: int,
    user_text: str,
    reply_obj: Dict[str, Any],
    paper_ids: Optional[List[str]],
) -> None:
    if not session_id:
        return
    try:
        sess = get_chat_session(session_id, user_id)
        if not sess:
            return
        append_chat_message(
            f"u-{uuid.uuid4().hex[:10]}",
            session_id,
            user_id,
            "user",
            user_text,
            paper_ids=paper_ids,
            auto_title=user_text[:72],
        )
        append_chat_message(
            f"a-{uuid.uuid4().hex[:10]}",
            session_id,
            user_id,
            "assistant",
            reply_obj.get("answer", ""),
            reply=reply_obj,
        )
    except Exception:
        logger.debug("Could not persist chat turn to session %s", session_id)


@router.get("/sessions")
def get_chat_sessions_list(current_user: Dict[str, Any] = Depends(get_current_user)):
    return list_chat_sessions(current_user["id"])


@router.post("/sessions")
def create_chat_session_endpoint(
    body: CreateSessionRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    sid = f"chat-{uuid.uuid4().hex[:10]}"
    return create_chat_session(sid, current_user["id"], title=body.title, paper_ids=body.paper_ids)


@router.get("/sessions/{session_id}")
def get_chat_session_endpoint(session_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    sess = get_chat_session(session_id, current_user["id"])
    if not sess:
        raise HTTPException(status_code=404, detail="Chat session not found.")
    return sess


@router.post("/sessions/{session_id}/clear")
def clear_chat_session_endpoint(session_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    if not clear_chat_session(session_id, current_user["id"]):
        raise HTTPException(status_code=404, detail="Chat session not found.")
    return get_chat_session(session_id, current_user["id"])


@router.delete("/sessions/{session_id}")
def delete_chat_session_endpoint(session_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    if not delete_chat_session(session_id, current_user["id"]):
        raise HTTPException(status_code=404, detail="Chat session not found.")
    return {"deleted": True, "id": session_id}


@router.get("/suggestions")
def get_mentor_suggestions(
    paper_ids: Optional[str] = Query(default=None),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """Generates paper-specific suggested research questions from the caller's uploaded papers."""
    user_id = current_user["id"]
    selected = [p.strip() for p in paper_ids.split(",") if p.strip()] if paper_ids else None
    all_mine = get_all_papers(user_id=user_id, include_demo=False)
    target = [p for p in all_mine if not selected or p["id"] in selected][:3]
    if not target:
        return [
            "Explain the methodology of my selected paper",
            "What datasets and evaluation metrics were used?",
            "What limitations did the authors acknowledge?",
        ]
    suggestions: List[str] = []
    p0 = target[0]
    t0 = p0.get("title", "this paper")[:70]
    suggestions.append(f'What is the main objective and proposed methodology of "{t0}"?')
    if p0.get("dataset") and p0["dataset"] != "N/A":
        suggestions.append(f'How was "{t0}" evaluated on {p0["dataset"][:45]}?')
    else:
        suggestions.append(f'Which datasets, evaluation metrics, and experimental results are reported in "{t0}"?')
    suggestions.append(f'What limitations and future work did the authors of "{t0}" document?')
    if len(target) >= 2:
        t1 = target[1].get("title", "the second paper")[:60]
        suggestions.append(f'Compare the methodology and findings of "{t0}" and "{t1}".')
    return suggestions[:5]


@router.post("")
def chat(
    body: ChatRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Research Mentor. Requires authentication and only ever reads the caller's own papers.
    """
    user_id = current_user["id"]
    prep = _prepare_chat_turn(user_id, body)
    if "early" in prep:
        _persist_chat_turn(body.session_id, user_id, body.message.strip(), prep["early"], body.paper_ids)
        return prep["early"]

    t_llm = time.perf_counter()
    try:
        answer = llm.generate_answer(
            prep["message"],
            prep["chunks"],
            prep["history"],
            prep["unavailable_strs"],
        )
    except llm.LlmUnavailable as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except Exception:
        logger.exception("Research Mentor generation failed")
        raise HTTPException(status_code=500, detail="Something went wrong generating an answer. Please try again.")
    diagnostics.record_timing("gemini_response", (time.perf_counter() - t_llm) * 1000)

    if answer.strip().strip(".").upper() == llm.OUT_OF_SCOPE_TOKEN:
        ref = _reply(intent.OUT_OF_SCOPE, intent.REFUSAL_MESSAGE, "refused")
        _persist_chat_turn(body.session_id, user_id, prep["message"], ref, body.paper_ids)
        return ref

    out = _reply(
        prep["category"],
        answer,
        "answered",
        citations=_citations_used(answer, prep["chunks"]),
        evidence=prep["evidence"],
        model=llm.used_model(),
    )
    _persist_chat_turn(body.session_id, user_id, prep["message"], out, body.paper_ids)
    return out


def _sse(event: str, data: Dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post("/stream")
def chat_stream(
    body: ChatRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Streaming SSE Research Mentor endpoint. Emits retrieval status, incremental text deltas,
    and a final grounded `done` payload matching POST /api/v1/chat.
    """
    user_id = current_user["id"]
    prep = _prepare_chat_turn(user_id, body)

    def _events():
        if "early" in prep:
            _persist_chat_turn(body.session_id, user_id, body.message.strip(), prep["early"], body.paper_ids)
            yield _sse("done", prep["early"])
            return

        yield _sse("status", {"stage": "Streaming grounded answer…"})
        chunks = prep["chunks"]
        acc: List[str] = []
        buffered_prefix: List[str] = []
        prefix_checked = False
        t_stream = time.perf_counter()
        first_token_recorded = False
        try:
            for piece in llm.generate_answer_stream(
                prep["message"],
                chunks,
                prep["history"],
                prep["unavailable_strs"],
            ):
                if not first_token_recorded and piece:
                    first_token_recorded = True
                    diagnostics.record_timing("mentor_ttft", (time.perf_counter() - t_stream) * 1000)
                acc.append(piece)
                if not prefix_checked:
                    buffered_prefix.append(piece)
                    joined_prefix = "".join(buffered_prefix).strip()
                    if len(joined_prefix) >= len(llm.OUT_OF_SCOPE_TOKEN) + 2:
                        prefix_checked = True
                        if joined_prefix.strip(".").upper() == llm.OUT_OF_SCOPE_TOKEN:
                            ref = _reply(intent.OUT_OF_SCOPE, intent.REFUSAL_MESSAGE, "refused")
                            _persist_chat_turn(body.session_id, user_id, prep["message"], ref, body.paper_ids)
                            yield _sse("done", ref)
                            return
                        for bp in buffered_prefix:
                            yield _sse("delta", {"text": bp})
                else:
                    yield _sse("delta", {"text": piece})

            full = "".join(acc)
            if full.strip().strip(".").upper() == llm.OUT_OF_SCOPE_TOKEN:
                ref = _reply(intent.OUT_OF_SCOPE, intent.REFUSAL_MESSAGE, "refused")
                _persist_chat_turn(body.session_id, user_id, prep["message"], ref, body.paper_ids)
                yield _sse("done", ref)
                return
            if not prefix_checked and full:
                yield _sse("delta", {"text": full})

            diagnostics.record_timing("gemini_response", (time.perf_counter() - t_stream) * 1000)
            done_payload = _reply(
                prep["category"],
                full,
                "answered",
                citations=_citations_used(full, chunks),
                evidence=prep["evidence"],
                model=llm.used_model(),
            )
            _persist_chat_turn(body.session_id, user_id, prep["message"], done_payload, body.paper_ids)
            yield _sse("done", done_payload)
        except llm.LlmUnavailable as exc:
            yield _sse("error", {"detail": str(exc), "statusCode": exc.status_code})
        except Exception:
            logger.exception("Research Mentor streaming failed")
            yield _sse("error", {"detail": "Something went wrong generating an answer. Please try again.", "statusCode": 500})

    return StreamingResponse(
        _events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
