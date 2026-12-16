"""
Comprehensive tests for PaperPilot 2.0 features:
  - SHA-256 duplicate PDF detection
  - Full-document hierarchical 12-section paper summarizer (beyond 512 tokens)
  - Citation & numerical metric verification
  - Literature Review Studio Mode 1 (single-paper & multi-paper)
  - Literature Review Studio Mode 2 (14-dimension Comparative Analysis)
  - Library-wide Research Gaps aggregation
  - Valid DOCX export via python-docx
"""
from __future__ import annotations

import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf
from docx import Document
from fastapi.testclient import TestClient

import backend.db.database as database
import backend.routers.papers as papers_router
from backend.auth.firebase_auth import get_current_user, get_optional_current_user
from backend.main import app
from backend.services import citation_verifier


def _make_multipage_pdf(title: str, pages_text: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in pages_text:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(50, 50, 545, 790), text, fontsize=10)
    doc.set_metadata({"title": title, "author": "Ada Lovelace; Alan Turing"})
    data = doc.tobytes()
    doc.close()
    return data


_PAPER_1_PAGES = [
    (
        "Attention-Guided Scientific Summarization\n"
        "Abstract\n"
        "We address the problem of summarizing long scientific manuscripts beyond short 512-token limits. "
        "Our objective is to preserve section structure and verifiable page citations across multi-page PDFs.\n\n"
        "1. Introduction\n"
        "Standard sequence-to-sequence models truncate documents after 512 tokens and lose experimental details."
    ),
    (
        "2. Methodology\n"
        "We propose HierSumm, a hierarchical sparse-attention Transformer trained with LoRA rank 16 and AdamW "
        "(learning rate 2e-4, batch size 16, 3 epochs on 2 GPUs). We evaluate on the PubMed-Long dataset "
        "containing 12,000 full-text biomedical articles."
    ),
    (
        "3. Results\n"
        "HierSumm achieves 44.2 ROUGE-1 and 21.8 ROUGE-L on PubMed-Long, outperforming flat T5-small by 5.1 points.\n\n"
        "4. Limitations\n"
        "The model struggles on scanned PDFs without OCR and assumes English-language section headings.\n\n"
        "5. Conclusion & Future Work\n"
        "Future work will investigate multimodal table parsing and cross-lingual scientific summarization."
    ),
]

_PAPER_2_PAGES = [
    (
        "Retrieval-Grounded Fact Verification for Literature Surveys\n"
        "Abstract\n"
        "Hallucinated metrics and fabricated citations remain a critical barrier in automated literature reviews. "
        "We propose CiteGuard, combining all-MiniLM-L6-v2 dense retrieval with deterministic numeric validation.\n\n"
        "1. Introduction\n"
        "Small generative models frequently copy query abstracts or emit out-of-range citation indices."
    ),
    (
        "2. Methodology\n"
        "CiteGuard indexes 220-word overlapping chunks in SQLite and verifies every percentage and metric against source pages. "
        "Evaluated on SciFact-Bench (3,500 expert-annotated scientific queries) with precision and recall."
    ),
    (
        "3. Results\n"
        "CiteGuard reduces unsupported citation errors by 81% and achieves 91.4% citation precision.\n\n"
        "4. Limitations\n"
        "Verification adds 1.4x latency and depends on clean PyMuPDF text extraction.\n\n"
        "5. Conclusion\n"
        "Future directions include automated dataset-size normalization across heterogeneous benchmarks."
    ),
]


class TestCitationVerifier(unittest.TestCase):
    def test_verify_numbers_against_source(self):
        src = "The model achieved 91.4% accuracy and 44.2 ROUGE-1 on 12,000 samples."
        good = "Reported accuracy was 91.4% with 44.2 ROUGE-1."
        bad = "Reported accuracy was 99.9% with 88.0 BLEU."
        self.assertTrue(citation_verifier.verify_numbers_against_source(good, src)["allNumbersVerified"])
        res_bad = citation_verifier.verify_numbers_against_source(bad, src)
        self.assertFalse(res_bad["allNumbersVerified"])
        self.assertIn("99.9%", res_bad["unverifiedNumbers"])

    def test_verify_and_strip_paper_citations(self):
        text = "Method [1] outperforms baseline [2] while [9] is unsupported."
        res = citation_verifier.verify_paper_citations(text, ["p1", "p2"], ["Paper 1", "Paper 2"])
        self.assertFalse(res["allCitationsValid"])
        self.assertEqual(res["invalidIndices"], [9])
        cleaned = citation_verifier.strip_invalid_citation_tokens(text, 2)
        self.assertIn("[1]", cleaned)
        self.assertIn("[2]", cleaned)
        self.assertNotIn("[9]", cleaned)


class TestPaperPilot2Workflows(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pp2-test-"))
        self._orig_db = database.DB_PATH
        self._orig_storage = papers_router.STORAGE_DIR
        database.DB_PATH = self.tmp / "pp2.db"
        papers_router.STORAGE_DIR = self.tmp / "uploads"
        papers_router.STORAGE_DIR.mkdir()

        database.init_db()
        database.seed_default_papers()

        self.alice = database.get_or_create_user("uid-pp2-alice", "Alice", "alice@pp2.test")
        self.bob = database.get_or_create_user("uid-pp2-bob", "Bob", "bob@pp2.test")

        self.client = TestClient(app)
        app.dependency_overrides[get_current_user] = lambda: self.alice
        app.dependency_overrides[get_optional_current_user] = lambda: self.alice

    def tearDown(self):
        app.dependency_overrides.clear()
        database.DB_PATH = self._orig_db
        papers_router.STORAGE_DIR = self._orig_storage
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _upload(self, filename: str, pdf_bytes: bytes, deduplicate: bool = True) -> dict:
        res = self.client.post(
            f"/api/v1/papers/upload?deduplicate={'true' if deduplicate else 'false'}",
            files=[("files", (filename, pdf_bytes, "application/pdf"))],
        )
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_duplicate_prevention_by_content_hash(self):
        pdf = _make_multipage_pdf("HierSumm", _PAPER_1_PAGES)
        first = self._upload("p1.pdf", pdf, deduplicate=True)
        self.assertEqual(first["items"][0]["status"], "uploaded")

        second = self._upload("p1_copy.pdf", pdf, deduplicate=True)
        self.assertEqual(second["items"][0]["status"], "duplicate")
        self.assertEqual(len(second["papers"]), 0)
        self.assertEqual(self.client.get("/api/v1/stats").json()["personalPapers"], 1)

    def test_hierarchical_summarizer_and_ownership(self):
        pdf = _make_multipage_pdf("HierSumm", _PAPER_1_PAGES)
        paper = self._upload("hiersumm.pdf", pdf)["papers"][0]

        with (
            patch("backend.services.llm_service.is_model_available", return_value=True),
            patch(
                "backend.services.llm_service.generate_text",
                return_value="HierSumm evaluates a hierarchical sparse-attention summarizer on PubMed-Long achieving 44.2 ROUGE-1 and 21.8 ROUGE-2.",
            ),
        ):
            res = self.client.post(f"/api/v1/papers/{paper['id']}/summarize")
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertEqual(body["paperId"], paper["id"])
        self.assertEqual(body["pageCount"], 3)
        self.assertEqual(len(body["structured"]), 12)
        self.assertIn("44.2", body["structured"]["results"]["content"])

        # Persisted summary is retrievable via GET
        get_res = self.client.get(f"/api/v1/papers/{paper['id']}/structured-summary")
        self.assertEqual(get_res.status_code, 200)

        # Stats reflect processed paper & generated summary
        stats = self.client.get("/api/v1/stats").json()
        self.assertEqual(stats["summariesGenerated"], 1)
        self.assertEqual(stats["processedPapers"], 1)

        # Ownership check: Bob gets 404
        app.dependency_overrides[get_current_user] = lambda: self.bob
        self.assertEqual(self.client.get(f"/api/v1/papers/{paper['id']}/structured-summary").status_code, 404)
        self.assertEqual(self.client.post(f"/api/v1/papers/{paper['id']}/summarize").status_code, 404)

    def test_studio_general_review_single_and_multi_paper(self):
        p1 = self._upload("p1.pdf", _make_multipage_pdf("HierSumm", _PAPER_1_PAGES))["papers"][0]
        p2 = self._upload("p2.pdf", _make_multipage_pdf("CiteGuard", _PAPER_2_PAGES))["papers"][0]

        with (
            patch("backend.services.llm_service.is_model_available", return_value=True),
            patch(
                "backend.services.llm_service.generate_text",
                return_value="Studies [1] and [2] examine grounded scientific summarization with hierarchical chunking and citation filtering.",
            ),
            patch(
                "backend.services.llm_service.generate_related_work",
                return_value="Recent approaches combine hierarchical encoders [1] with post-generation citation verification [2] to mitigate unsupported academic claims.",
            ),
        ):
            single_res = self.client.post(
                "/api/v1/studio/reviews",
                json={"paper_ids": [p1["id"]], "topic": "Long-document summarization", "instructions": ""},
            )
            self.assertEqual(single_res.status_code, 200, single_res.text)
            single_job = self.client.get(f"/api/v1/studio/reviews/{single_res.json()['id']}").json()
            self.assertEqual(single_job["status"], "completed")
            self.assertTrue(single_job["result"]["isSinglePaper"])
            self.assertEqual(single_job["result"]["reportType"], "single_paper_draft")

            multi_res = self.client.post(
                "/api/v1/studio/reviews",
                json={"paper_ids": [p1["id"], p2["id"]], "topic": "Grounded summarization", "instructions": ""},
            )
            self.assertEqual(multi_res.status_code, 200, multi_res.text)
            multi_job = self.client.get(f"/api/v1/studio/reviews/{multi_res.json()['id']}").json()
            self.assertEqual(multi_job["status"], "completed")
            self.assertFalse(multi_job["result"]["isSinglePaper"])
            self.assertEqual(len(multi_job["result"]["sections"]), 13)
            self.assertTrue(multi_job["result"]["verification"]["allCitationsValid"])

    def test_studio_comparative_analysis_and_research_gaps(self):
        p1 = self._upload("p1.pdf", _make_multipage_pdf("HierSumm", _PAPER_1_PAGES))["papers"][0]
        p2 = self._upload("p2.pdf", _make_multipage_pdf("CiteGuard", _PAPER_2_PAGES))["papers"][0]

        def _cmp_mock_generate(*args, **kwargs):
            prompt = str(kwargs.get("user_prompt") or (args[1] if len(args) > 1 else ""))
            if "CiteGuard" in prompt and "HierSumm" not in prompt:
                return (
                    "OVERVIEW: CiteGuard combines dense retrieval with deterministic claim verification on SciFact-Bench.\n"
                    "METHODOLOGY: The system indexes 220-word overlapping chunks in SQLite and checks percentages."
                )
            if "HierSumm" in prompt and "CiteGuard" not in prompt:
                return (
                    "OVERVIEW: HierSumm addresses summarizing manuscripts beyond 512-token limits while preserving structure.\n"
                    "METHODOLOGY: It applies hierarchical sparse-attention Transformers trained with LoRA rank 16 on PubMed-Long."
                )
            return "Paper [1] focuses on hierarchical sparse attention while Paper [2] introduces deterministic claim grounding over PubMed-Long and SciFact."

        with (
            patch("backend.services.llm_service.is_model_available", return_value=True),
            patch("backend.services.llm_service.generate_text", side_effect=_cmp_mock_generate),
        ):
            s1 = self.client.post(f"/api/v1/papers/{p1['id']}/summarize")
            s2 = self.client.post(f"/api/v1/papers/{p2['id']}/summarize")
            self.assertEqual(s1.status_code, 200, s1.text)
            self.assertEqual(s2.status_code, 200, s2.text)

            # <2 papers fails validation
            bad = self.client.post(
                "/api/v1/studio/comparisons",
                json={"paper_ids": [p1["id"]], "objective": "Compare", "criteria": []},
            )
            self.assertEqual(bad.status_code, 422)

            cmp_res = self.client.post(
                "/api/v1/studio/comparisons",
                json={
                    "paper_ids": [p1["id"], p2["id"]],
                    "objective": "Grounded scientific summarization",
                    "criteria": ["Methodology & Architecture", "Datasets & Scale"],
                },
            )
            self.assertEqual(cmp_res.status_code, 200, cmp_res.text)
            job = self.client.get(f"/api/v1/studio/comparisons/{cmp_res.json()['id']}").json()
            self.assertEqual(job["status"], "completed")
            self.assertEqual(len(job["result"]["comparisonMatrix"]), 14)
            self.assertEqual(len(job["result"]["papers"]), 2)

            gaps = self.client.get("/api/v1/studio/research-gaps").json()
            self.assertEqual(gaps["summarizedPapers"], 2)
            self.assertGreaterEqual(len(gaps["documentedLimitations"]), 2)

            syn_gaps = self.client.post("/api/v1/studio/research-gaps/synthesize")
            self.assertEqual(syn_gaps.status_code, 200, syn_gaps.text)
            self.assertIsNotNone(syn_gaps.json().get("synthesizedOverview"))

    def test_research_gaps_caching_and_invalidation(self):
        p1 = self._upload("p1.pdf", _make_multipage_pdf("HierSumm", _PAPER_1_PAGES))["papers"][0]
        p2 = self._upload("p2.pdf", _make_multipage_pdf("CiteGuard", _PAPER_2_PAGES))["papers"][0]

        with (
            patch("backend.services.llm_service.is_model_available", return_value=True),
            patch(
                "backend.services.llm_service.generate_text",
                return_value="Studies highlight OCR sensitivity [1] and extraction latency constraints [2] across biomedical benchmarks.",
            ) as mock_gen,
        ):
            self.client.post(f"/api/v1/papers/{p1['id']}/summarize")
            calls_before = mock_gen.call_count

            # First synthesis calls Qwen once
            r1 = self.client.post("/api/v1/studio/research-gaps/synthesize")
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(mock_gen.call_count, calls_before + 1)
            self.assertFalse(r1.json().get("synthesisStale"))

            # Repeating synthesis when nothing changed hits cache without calling Qwen
            r2 = self.client.post("/api/v1/studio/research-gaps/synthesize")
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(mock_gen.call_count, calls_before + 1)

            # Summarizing a second paper invalidates sourceSignature -> synthesisStale=True
            self.client.post(f"/api/v1/papers/{p2['id']}/summarize")
            stale_agg = self.client.get("/api/v1/studio/research-gaps").json()
            self.assertTrue(stale_agg.get("synthesisStale"))

            # Subsequent synthesize detects changed signature and re-runs Qwen once
            calls_mid = mock_gen.call_count
            r3 = self.client.post("/api/v1/studio/research-gaps/synthesize")
            self.assertEqual(r3.status_code, 200)
            self.assertEqual(mock_gen.call_count, calls_mid + 1)
            self.assertFalse(r3.json().get("synthesisStale"))

    def test_papers_list_omits_heavy_full_text_blobs(self):
        p1 = self._upload("p1.pdf", _make_multipage_pdf("HierSumm", _PAPER_1_PAGES))["papers"][0]
        with (
            patch("backend.services.llm_service.is_model_available", return_value=True),
            patch(
                "backend.services.llm_service.generate_text",
                return_value="HierSumm evaluates a hierarchical sparse-attention summarizer on PubMed-Long achieving 44.2 ROUGE-1 and 21.8 ROUGE-L.",
            ),
        ):
            sum_res = self.client.post(f"/api/v1/papers/{p1['id']}/summarize")
            self.assertEqual(sum_res.status_code, 200, sum_res.text)

        list_item = self.client.get("/api/v1/papers").json()[0]
        self.assertEqual(list_item["original_text"], "")
        self.assertEqual(list_item["cleaned_text"], "")
        detail_item = self.client.get(f"/api/v1/papers/{p1['id']}").json()
        self.assertGreater(len(detail_item["cleaned_text"]), 100)

    def test_chat_stream_sse_events(self):
        p1 = self._upload("p1.pdf", _make_multipage_pdf("HierSumm", _PAPER_1_PAGES))["papers"][0]
        # Early out-of-scope SSE frame returns refused immediately without model call
        r_off = self.client.post("/api/v1/chat/stream", json={"message": "What is the best recipe for pasta?"})
        self.assertEqual(r_off.status_code, 200)
        self.assertIn("event: done", r_off.text)
        self.assertIn('"status": "refused"', r_off.text)

        # Streaming grounded response yields delta + final done payload with verified citations
        from backend.chat import index as paper_index
        fp = database.get_owned_file_path(p1["id"], self.alice["id"])
        paper_index.ensure_paper_indexed(p1["id"], fp)
        with (
            patch("backend.chat.llm.is_configured", return_value=True),
            patch(
                "backend.chat.llm.generate_answer_stream",
                return_value=iter(["HierSumm achieves 44.2 ROUGE-1 ", "using hierarchical sparse attention [1]."]),
            ),
        ):
            r_ok = self.client.post(
                "/api/v1/chat/stream",
                json={"message": "What dataset and methodology did HierSumm evaluate?", "paper_ids": [p1["id"]]},
            )
            self.assertEqual(r_ok.status_code, 200)
            self.assertIn("event: delta", r_ok.text)
            self.assertIn("event: done", r_ok.text)
            self.assertIn("HierSumm achieves 44.2 ROUGE-1 using hierarchical sparse attention [1].", r_ok.text)

    def test_docx_export_produces_valid_word_document(self):
        res = self.client.post(
            "/api/v1/studio/export/docx",
            json={
                "kind": "comparative_analysis",
                "title": "Test Export Report",
                "subtitle": "PaperPilot 2.0",
                "sections": [{"title": "Overview", "content": "Grounded claim [1]."}],
                "table": {"headers": ["Criteria", "Paper 1"], "rows": [["Dataset", "PubMed-Long"]]},
                "references": ["[1] Lovelace (2026). HierSumm."],
                "filename": "test-export.docx",
            },
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn("wordprocessingml.document", res.headers["content-type"])
        self.assertTrue(res.content.startswith(b"PK"))
        doc = Document(io.BytesIO(res.content))
        text = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("Test Export Report", text)
        self.assertIn("Grounded claim [1].", text)
        self.assertEqual(len(doc.tables), 1)
        self.assertEqual(doc.tables[0].rows[1].cells[1].text, "PubMed-Long")

    def test_pdf_export_contains_only_document_with_a4_and_references(self):
        long_para = (
            "Retrieval-Augmented Generation combines parametric sequence-to-sequence models "
            "with non-parametric dense Wikipedia indices to improve factual accuracy on open-domain QA [1, 2]. "
        ) * 14
        res = self.client.post(
            "/api/v1/studio/export/pdf",
            json={
                "kind": "general_review",
                "title": "Evolution of RAG Retrieval & Reranking",
                "subtitle": "Multi-Paper Literature Synthesis (3 papers)",
                "topic": "How retrieval and reranking improve factual accuracy in RAG",
                "selectedPapers": ["[1] RAG (Lewis et al.)", "[2] DPR (Karpukhin et al.)"],
                "generatedAt": "2026-12-16 12:00",
                "sections": [
                    {"title": "1. Introduction and Research Background", "content": long_para},
                    {"title": "2. Overview of Existing Research", "content": long_para},
                    {"title": "8. Key Findings", "content": "Dense retrieval reaches 78.4% Top-20 accuracy on NQ [2]."},
                ],
                "table": {
                    "headers": ["Dimension", "[1] RAG", "[2] DPR"],
                    "rows": [["Retriever", "DPR + BART", "Dual-Encoder BERT"], ["Metric", "EM / F1", "Top-K Accuracy"]],
                },
                "references": [
                    "[1] Lewis et al. (2020). Retrieval-Augmented Generation. https://arxiv.org/abs/2005.11401",
                    "[2] Karpukhin et al. (2020). Dense Passage Retrieval. https://arxiv.org/abs/2004.04906",
                ],
                "filename": "PaperPilot_Literature_Review.pdf",
            },
        )
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.headers["content-type"], "application/pdf")
        self.assertIn("PaperPilot_Literature_Review.pdf", res.headers.get("content-disposition", ""))
        self.assertTrue(res.content.startswith(b"%PDF-"))

        with pymupdf.open(stream=res.content, filetype="pdf") as pdf:
            self.assertGreaterEqual(len(pdf), 2)
            # Standard A4 dimensions (595 x 842 pt)
            self.assertAlmostEqual(pdf[0].rect.width, 595.0, delta=2.0)
            self.assertAlmostEqual(pdf[0].rect.height, 842.0, delta=2.0)
            full_txt = "\n".join(page.get_text("text") for page in pdf)
            self.assertIn("Evolution of RAG Retrieval & Reranking", full_txt)
            self.assertIn("1. Introduction and Research Background", full_txt)
            self.assertIn("78.4%", full_txt)
            self.assertIn("Dual-Encoder BERT", full_txt)
            self.assertIn("Page 1 of", full_txt)
            self.assertIn("Page 2 of", full_txt)
            # Verify no application chrome leaked into exported PDF
            for ui_chrome in ("Include Demo Library", "Configure Synthesis", "Research Mentor", "Sign in"):
                self.assertNotIn(ui_chrome, full_txt)
            # Verify clickable links on bibliography URLs
            all_links = [lnk for page in pdf for lnk in page.get_links()]
            uris = {lnk.get("uri") for lnk in all_links if lnk.get("uri")}
            self.assertIn("https://arxiv.org/abs/2005.11401", uris)

    def test_review_job_stale_recovery_restart_and_telemetry(self):
        from datetime import datetime, timedelta, timezone

        p1 = self._upload("p1.pdf", _make_multipage_pdf("HierSumm", _PAPER_1_PAGES))["papers"][0]
        stale_ts = (datetime.now(timezone.utc) - timedelta(seconds=600)).isoformat()
        database.create_review_job("rev-stale-1", self.alice["id"], "general", "Test", "", [p1["id"]])
        with database.get_db_connection() as conn:
            conn.execute(
                "UPDATE review_jobs SET status = 'processing', stage = 'Step 3/6 · Stuck', updated_at = ? WHERE id = ?",
                (stale_ts, "rev-stale-1"),
            )
            conn.commit()

        # Polling a job whose heartbeat stalled >180s transitions it cleanly to failed instead of spinning forever
        polled = self.client.get("/api/v1/studio/reviews/rev-stale-1")
        self.assertEqual(polled.status_code, 200)
        body = polled.json()
        self.assertEqual(body["status"], "failed")
        self.assertEqual(body["stage"], "Timed out")
        self.assertIn("stalled", (body.get("error") or "").lower())

        # Startup recovery cleans up interrupted active jobs
        database.create_review_job("rev-orphan-1", self.alice["id"], "general", "Orphan", "", [p1["id"]])
        recovered = database.fail_interrupted_jobs()
        self.assertGreaterEqual(recovered, 1)
        orphan = self.client.get("/api/v1/studio/reviews/rev-orphan-1").json()
        self.assertEqual(orphan["status"], "failed")
        self.assertEqual(orphan["stage"], "Interrupted by restart")

        # Cooperative generation cancellation aborts cleanly and preserves telemetry on completion
        from backend.services import llm_service
        with (
            patch("backend.services.llm_service.is_model_available", return_value=True),
            patch("backend.services.llm_service.generate_text", side_effect=llm_service.GenerationCancelledError("cancelled")),
        ):
            r_can = self.client.post(
                "/api/v1/studio/reviews",
                json={"paper_ids": [p1["id"]], "topic": "Cancel Test", "instructions": ""},
            )
            self.assertEqual(r_can.status_code, 200)

        with (
            patch("backend.services.llm_service.is_model_available", return_value=True),
            patch(
                "backend.services.llm_service.generate_text",
                return_value=(
                    "ABSTRACT: HierSumm evaluates a hierarchical sparse-attention summarizer on PubMed-Long achieving 44.2 ROUGE-1 across multi-page benchmarks.\n"
                    "METHODOLOGY: It applies 220-word overlapping chunking and deterministic citation verification."
                ),
            ),
        ):
            r_ok = self.client.post(
                "/api/v1/studio/reviews",
                json={"paper_ids": [p1["id"]], "topic": "Telemetry Check", "instructions": ""},
            )
            self.assertEqual(r_ok.status_code, 200)
            job = self.client.get(f"/api/v1/studio/reviews/{r_ok.json()['id']}").json()
            self.assertEqual(job["status"], "completed")
            self.assertEqual(job["progress"], 100)
            telemetry = job["result"].get("telemetry", {})
            timings = telemetry.get("stageTimingsMs", {})
            for key in ("modelCheckMs", "paperRetrievalMs", "contextPrepMs", "qwenInferenceMs", "outputParseMs", "citationVerificationMs", "dbPersistenceMs", "totalMs"):
                self.assertIn(key, timings)


if __name__ == "__main__":
    unittest.main()
