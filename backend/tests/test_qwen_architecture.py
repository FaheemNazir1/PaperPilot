"""
End-to-end integration tests verifying PaperPilot 2.1's Dual-Model AI Architecture:
  1. Primary Research Generation Engine = Qwen/Qwen2.5-0.5B-Instruct + PaperPilot LoRA
     (adapter loading, actual unmocked CPU inference on real multi-page PDFs,
      strict 503/failure behavior with NO silent Gemini substitution).
  2. Research Mentor Chatbot = MiniLM dense retrieval + Gemini Flash ONLY.
"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf
from fastapi.testclient import TestClient

import backend.db.database as database
import backend.routers.papers as papers_router
from backend.auth.firebase_auth import get_current_user, get_optional_current_user
from backend.chat.index import STATUS_READY, ensure_paper_indexed
from backend.main import app
from backend.services import llm_service


def _build_pdf(title: str, pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(50, 50, 545, 790), text, fontsize=10)
    doc.set_metadata({"title": title, "author": "Dr. Grace Hopper; Dr. Fei-Fei Li"})
    raw = doc.tobytes()
    doc.close()
    return raw


_SPARSE_ESSAY_PAGES = [
    (
        "Philosophical Perspectives on Open Science\n"
        "Abstract\n"
        "Open science promotes transparent scholarly communication and shared dissemination norms across disciplines.\n\n"
        "1. Introduction\n"
        "Institutions debate incentives for open data sharing across humanities and social sciences."
    ),
]

_STUDY_A_PAGES = [
    (
        "Clinical Document Classification via Domain-Adapted Transformers\n"
        "Abstract\n"
        "We investigate clinical note classification under label scarcity. "
        "We propose ClinBERT-LoRA using rank-8 low-rank adapters for clinical phenotyping.\n\n"
        "1. Introduction\n"
        "Hospital discharge summaries exhibit specialized terminology and long multi-page structures."
    ),
    (
        "2. Methodology & Dataset\n"
        "Our pipeline applies hierarchical section segmentation followed by BioClinicalBERT with LoRA rank 8, "
        "AdamW optimizer, learning rate 3e-4, and batch size 16. We evaluate on MIMIC-Clinical (18,400 samples) "
        "measuring macro-F1 and AUROC across five hospital splits."
    ),
    (
        "3. Results & Limitations\n"
        "ClinBERT-LoRA achieves 84.6% macro-F1 and 0.912 AUROC on MIMIC-Clinical.\n\n"
        "4. Limitations\n"
        "Performance degrades on de-identified abbreviations and external non-US hospital EHR schemas.\n\n"
        "5. Conclusion & Future Work\n"
        "Future work will test cross-hospital federated evaluation."
    ),
]

_STUDY_B_PAGES = [
    (
        "Sparse Biomedical Information Extraction with Contrastive Retrieval\n"
        "Abstract\n"
        "Biomedical systematic reviews require exact passage grounding to avoid fabricated findings. "
        "We propose BioRetrive combining all-MiniLM-L6-v2 retrieval with verifier rules.\n\n"
        "1. Introduction\n"
        "Unverified generative abstracts often conflate distinct benchmark splits."
    ),
    (
        "2. Methodology & Dataset\n"
        "We combine BM25 + all-MiniLM-L6-v2 bi-encoder retrieval with rule-based extraction on PubMedQA-Ext "
        "(6,200 examples) evaluated using Exact Match, Precision, and Recall metrics."
    ),
    (
        "3. Results & Limitations\n"
        "BioRetrive achieves 78.2% precision and reduces unsupported numeric claims by 64%.\n\n"
        "4. Limitations\n"
        "Limited to English PubMed abstracts and sensitive to scanned PDF table layouts.\n\n"
        "5. Future Directions\n"
        "Future directions include multilingual clinical corpora and automated table extraction."
    ),
]


class TestQwenDualArchitecture(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = Path(tempfile.mkdtemp(prefix="pp_qwen_test_"))
        self._orig_db = database.DB_PATH
        self._orig_data = database.DATA_DIR
        self._orig_storage = papers_router.STORAGE_DIR

        database.DATA_DIR = self._tmp
        database.DB_PATH = self._tmp / "test_qwen.db"
        papers_router.STORAGE_DIR = self._tmp / "uploads"
        papers_router.STORAGE_DIR.mkdir(parents=True, exist_ok=True)
        database.init_db()

        self.alice = database.get_or_create_user("alice-qwen-uid", "Alice Researcher", "alice@example.edu")
        self.bob = database.get_or_create_user("bob-qwen-uid", "Bob Reviewer", "bob@example.edu")

        app.dependency_overrides[get_current_user] = lambda: self.alice
        app.dependency_overrides[get_optional_current_user] = lambda: self.alice
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        database.DB_PATH = self._orig_db
        database.DATA_DIR = self._orig_data
        papers_router.STORAGE_DIR = self._orig_storage
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _upload(self, filename: str, raw: bytes) -> dict:
        res = self.client.post(
            "/api/v1/papers/upload",
            files=[("files", (filename, raw, "application/pdf"))],
        )
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["papers"][0]

    def test_health_exposes_qwen_status_without_secrets(self):
        res = self.client.get("/api/health")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        qwen = body["features"]["qwenEngine"]
        self.assertTrue(qwen["adapterConfigured"])
        self.assertIsInstance(qwen["modelAvailable"], bool)
        self.assertNotIn("AIza", res.text)

    def test_no_silent_gemini_fallback_when_qwen_unavailable(self):
        p1 = self._upload("s1.pdf", _build_pdf("Study A", _STUDY_A_PAGES))
        p2 = self._upload("s2.pdf", _build_pdf("Study B", _STUDY_B_PAGES))

        with patch("backend.services.llm_service.is_model_available", return_value=False):
            sum_res = self.client.post(f"/api/v1/papers/{p1['id']}/summarize")
            self.assertEqual(sum_res.status_code, 503)

            rev_res = self.client.post(
                "/api/v1/studio/reviews",
                json={"paper_ids": [p1["id"]], "topic": "Clinical NLP", "instructions": ""},
            )
            self.assertEqual(rev_res.status_code, 200)
            rev_job = self.client.get(f"/api/v1/studio/reviews/{rev_res.json()['id']}").json()
            self.assertEqual(rev_job["status"], "failed")
            self.assertIn("Qwen", rev_job["error"])

            cmp_res = self.client.post(
                "/api/v1/studio/comparisons",
                json={"paper_ids": [p1["id"], p2["id"]], "objective": "Clinical NLP", "criteria": []},
            )
            self.assertEqual(cmp_res.status_code, 200)
            cmp_job = self.client.get(f"/api/v1/studio/comparisons/{cmp_res.json()['id']}").json()
            self.assertEqual(cmp_job["status"], "failed")
            self.assertIn("Qwen", cmp_job["error"])

            syn_res = self.client.post("/api/v1/studio/research-gaps/synthesize")
            self.assertEqual(syn_res.status_code, 503)

    def test_research_mentor_uses_minilm_and_gemini_only_and_enforces_insufficient_evidence(self):
        sparse = self._upload("essay.pdf", _build_pdf("Open Science Essay", _SPARSE_ESSAY_PAGES))
        study_a = self._upload("clin.pdf", _build_pdf("Clinical Transformer", _STUDY_A_PAGES))
        for pid in (sparse["id"], study_a["id"]):
            fp = database.get_owned_file_path(pid, self.alice["id"])
            self.assertIsNotNone(fp)
            idx_state = ensure_paper_indexed(pid, str(fp))
            self.assertEqual(idx_state["status"], STATUS_READY, idx_state)

        # 1. Off-topic non-research question refused
        off_topic = self.client.post("/api/v1/chat", json={"message": "What is the best recipe for chocolate cake?"})
        self.assertEqual(off_topic.status_code, 200, off_topic.text)
        self.assertEqual(off_topic.json()["status"], "refused")

        # 2. Research question without matching evidence returns exact insufficient-evidence message cleanly
        res = self.client.post(
            "/api/v1/chat",
            json={"message": "What hyperparameter accuracy was achieved on MIMIC-Clinical?", "paper_ids": [sparse["id"]]},
        )
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertEqual(body["status"], "insufficient_evidence")
        self.assertIn("I couldn't find sufficient information about this in your uploaded research papers", body["answer"])

        # 3. Grounded question calls Gemini Flash exclusively (never Qwen)
        with (
            patch("backend.chat.llm.is_configured", return_value=True),
            patch(
                "backend.chat.llm.generate_answer",
                return_value="The authors evaluate BioClinicalBERT with LoRA rank 8 on MIMIC-Clinical (18,400 samples) [1].",
            ) as mock_gemini_chat,
            patch("backend.services.llm_service.generate_text") as mock_qwen_gen,
        ):
            chat_ok = self.client.post(
                "/api/v1/chat",
                json={"message": "Which dataset and methodology were implemented in this paper?", "paper_ids": [study_a["id"]]},
            )
            self.assertEqual(chat_ok.status_code, 200, chat_ok.text)
            ok_body = chat_ok.json()
            self.assertEqual(ok_body["status"], "answered")
            self.assertTrue(mock_gemini_chat.called)
            self.assertFalse(mock_qwen_gen.called)
            self.assertGreaterEqual(len(ok_body["citations"]), 1)

    def test_real_qwen_lora_end_to_end_summarizer_review_compare_and_gaps(self):
        if not llm_service.is_model_available():
            self.skipTest("Local Qwen2.5 + LoRA model not cached in this environment.")

        # 1. Verify base Qwen + PaperPilot LoRA adapter actually loads cleanly (merged for CPU speed or PeftModel)
        model, _tok = llm_service.get_model_and_tokenizer()
        is_merged_lora = bool(getattr(llm_service, "_adapter_merged", False))
        has_peft = hasattr(model, "peft_config") and "default" in model.peft_config
        self.assertTrue(is_merged_lora or has_peft, "Expected PaperPilot LoRA adapter to be merged or loaded as PeftModel")

        # Check real multi-page scientific PDF from workspace storage if available, plus two synthetic multi-page papers
        real_pdfs = list((Path("backend/storage/uploads")).glob("*/*.pdf")) if Path("backend/storage/uploads").exists() else []
        if real_pdfs:
            real_bytes = real_pdfs[0].read_bytes()
            real_paper = self._upload("EJ1172284.pdf", real_bytes)
            sum_real = self.client.post(f"/api/v1/papers/{real_paper['id']}/summarize")
            self.assertEqual(sum_real.status_code, 200, sum_real.text)
            real_body = sum_real.json()
            self.assertIn("Qwen2.5", real_body["model"])
            self.assertIn("LoRA", real_body["model"])
            self.assertGreaterEqual(real_body["pageCount"], 5)
            self.assertTrue(real_body["evidence"]["usedLlm"])
            self.assertTrue(real_body["evidence"]["adapterActive"])
            self.assertGreater(len(real_body["evidence"]["qwenSectionsGenerated"]), 0)

        # 2. Sparse paper missing dataset & limitations preserves honest NOT_SPECIFIED
        sparse = self._upload("sparse.pdf", _build_pdf("Open Science Essay", _SPARSE_ESSAY_PAGES))
        sum_sparse = self.client.post(f"/api/v1/papers/{sparse['id']}/summarize")
        self.assertEqual(sum_sparse.status_code, 200, sum_sparse.text)
        self.assertIn(
            sum_sparse.json()["structured"]["limitations"]["content"],
            ("Not clearly specified in the uploaded document.", "Not clearly specified in the uploaded paper."),
        )

        # 3. Full multi-paper Qwen + LoRA workflow: Summarizer -> Review -> Compare -> Gaps
        # Wrap Gemini generation paths to prove zero Gemini substitution occurs anywhere here.
        with (
            patch("backend.services.gemini_client.generate_json") as spy_gemini_json,
            patch("backend.chat.llm.generate_answer") as spy_chat_gemini,
        ):
            p1 = self._upload("study_a.pdf", _build_pdf("Clinical Transformer", _STUDY_A_PAGES))
            p2 = self._upload("study_b.pdf", _build_pdf("Biomedical Retrieval", _STUDY_B_PAGES))

            s1 = self.client.post(f"/api/v1/papers/{p1['id']}/summarize")
            s2 = self.client.post(f"/api/v1/papers/{p2['id']}/summarize")
            self.assertEqual(s1.status_code, 200, s1.text)
            self.assertEqual(s2.status_code, 200, s2.text)
            self.assertIn("Qwen2.5", s1.json()["model"])

            rev = self.client.post(
                "/api/v1/studio/reviews",
                json={
                    "paper_ids": [p1["id"], p2["id"]],
                    "topic": "Grounded clinical and biomedical NLP",
                    "instructions": "Contrast methodologies and datasets.",
                },
            )
            self.assertEqual(rev.status_code, 200, rev.text)
            rev_job = self.client.get(f"/api/v1/studio/reviews/{rev.json()['id']}").json()
            self.assertEqual(rev_job["status"], "completed", rev_job.get("error"))
            self.assertIn("Qwen2.5", rev_job["modelVersion"])
            self.assertTrue(rev_job["result"]["verification"]["allCitationsValid"])
            self.assertEqual(len(rev_job["result"]["sections"]), 13)

            cmp_res = self.client.post(
                "/api/v1/studio/comparisons",
                json={
                    "paper_ids": [p1["id"], p2["id"]],
                    "objective": "Clinical note classification with high F1 and AUROC",
                    "criteria": ["Methodological quality", "Dataset suitability"],
                },
            )
            self.assertEqual(cmp_res.status_code, 200, cmp_res.text)
            cmp_job = self.client.get(f"/api/v1/studio/comparisons/{cmp_res.json()['id']}").json()
            self.assertEqual(cmp_job["status"], "completed", cmp_job.get("error"))
            self.assertIn("Qwen2.5", cmp_job["modelVersion"])
            self.assertEqual(len(cmp_job["result"]["comparisonMatrix"]), 14)
            self.assertTrue(cmp_job["result"]["ranking"]["sufficientEvidence"])
            self.assertEqual(len(cmp_job["result"]["ranking"]["rankedPapers"]), 2)
            self.assertIn("differ", cmp_job["result"]["ranking"]["metricComparabilityWarning"].lower())

            syn_res = self.client.post("/api/v1/studio/research-gaps/synthesize")
            self.assertEqual(syn_res.status_code, 200, syn_res.text)
            syn_body = syn_res.json()
            self.assertIsNotNone(syn_body.get("synthesizedOverview"))
            self.assertIn("Qwen2.5", syn_body["synthesizedOverview"]["modelVersion"])
            self.assertGreaterEqual(len(syn_body.get("datasetLimitations", [])), 1)
            self.assertGreaterEqual(len(syn_body.get("methodologicalGaps", [])), 1)

            self.assertFalse(spy_gemini_json.called)
            self.assertFalse(spy_chat_gemini.called)


if __name__ == "__main__":
    unittest.main()
