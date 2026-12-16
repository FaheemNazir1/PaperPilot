"""
Tests for Part 9 optimizations:
  - Hierarchical label parsing & graceful single-label fallback
  - Cached summary reuse on unchanged /summarize (force=false vs force=true)
  - Lexical-first Mentor topic verification avoiding redundant MiniLM query encodes
  - Batched paper_similarities single-query embedding in comparison scoring
"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pymupdf
from fastapi.testclient import TestClient

import backend.db.database as database
import backend.routers.papers as papers_router
from backend.auth.firebase_auth import get_current_user, get_optional_current_user
from backend.chat import embeddings, index as paper_index
from backend.main import app
from backend.services import hierarchical_summarizer, llm_service


def _pdf(title: str, body: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_textbox(pymupdf.Rect(50, 50, 545, 790), f"{title}\n\n{body}", fontsize=10)
    doc.set_metadata({"title": title, "author": "Ada Lovelace"})
    raw = doc.tobytes()
    doc.close()
    return raw


class TestPart9Optimizations(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pp9-opt-"))
        self._orig_db, self._orig_storage = database.DB_PATH, papers_router.STORAGE_DIR
        database.DB_PATH = self.tmp / "pp9.db"
        papers_router.STORAGE_DIR = self.tmp / "uploads"
        papers_router.STORAGE_DIR.mkdir(parents=True, exist_ok=True)
        database.init_db()
        self.user = database.get_or_create_user("uid-pp9", "Opt User", "opt@pp9.test")
        self.client = TestClient(app)
        app.dependency_overrides[get_current_user] = lambda: self.user
        app.dependency_overrides[get_optional_current_user] = lambda: self.user

    def tearDown(self):
        app.dependency_overrides.clear()
        database.DB_PATH, papers_router.STORAGE_DIR = self._orig_db, self._orig_storage
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_parse_labeled_blocks(self):
        raw = "OVERVIEW: Paper studies sparse retrieval.\nMETHODOLOGY: Uses MiniLM + LoRA rank 16."
        parsed = hierarchical_summarizer._parse_labeled_blocks(raw, ("OVERVIEW", "METHODOLOGY"))
        self.assertEqual(parsed["OVERVIEW"], "Paper studies sparse retrieval.")
        self.assertEqual(parsed["METHODOLOGY"], "Uses MiniLM + LoRA rank 16.")

        # Markdown / numbered header variants parse cleanly
        variants = hierarchical_summarizer._parse_labeled_blocks(
            "1. **Overview:** Sparse attention summary.\n[METHODOLOGY] Trained with LoRA rank 16 on PubMed-Long.",
            ("OVERVIEW", "METHODOLOGY"),
        )
        self.assertEqual(variants["OVERVIEW"], "Sparse attention summary.")
        self.assertEqual(variants["METHODOLOGY"], "Trained with LoRA rank 16 on PubMed-Long.")

        # Sentence-end trimmer preserves complete sentences without discarding short strings
        self.assertEqual(
            llm_service._complete_sentence_end(
                "This work evaluates sparse attention on long biomedical manuscripts across multiple benchmarks. It also studies truncation"
            ),
            "This work evaluates sparse attention on long biomedical manuscripts across multiple benchmarks.",
        )

        # Single unlabeled fallback populates primary block while preserving deterministic methodology
        fallback = hierarchical_summarizer._parse_labeled_blocks("Just a plain paragraph.", ("OVERVIEW", "METHODOLOGY"))
        self.assertEqual(fallback, {"OVERVIEW": "Just a plain paragraph."})

    def test_summarize_reuses_unchanged_cached_summary_unless_forced(self):
        up = self.client.post(
            "/api/v1/papers/upload?deduplicate=true",
            files=[("files", ("p.pdf", _pdf(
                "HierSumm",
                "Abstract\nWe evaluate HierSumm, a hierarchical sparse-attention Transformer trained with LoRA rank 16 on PubMed-Long achieving 44.2 ROUGE-1 and 21.8 ROUGE-L.\n\n"
                "1. Methodology\nWe use section-aware 300-word chunking and AdamW optimization on 12,000 full-text biomedical manuscripts.\n\n"
                "2. Limitations\nPerformance degrades on scanned PDFs without optical character recognition.",
            ), "application/pdf"))],
        ).json()
        pid = up["papers"][0]["id"]

        with (
            patch("backend.services.llm_service.is_model_available", return_value=True),
            patch(
                "backend.services.llm_service.generate_text",
                return_value="OVERVIEW: Evaluates HierSumm.\nMETHODOLOGY: Uses LoRA rank 16.",
            ) as mock_gen,
        ):
            r1 = self.client.post(f"/api/v1/papers/{pid}/summarize")
            self.assertEqual(r1.status_code, 200, r1.text)
            calls_after_first = mock_gen.call_count
            self.assertGreaterEqual(calls_after_first, 1)

            # Second call with force=false returns cached summary with ZERO Qwen calls
            r2 = self.client.post(f"/api/v1/papers/{pid}/summarize")
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(mock_gen.call_count, calls_after_first)

            # Explicit force=true regenerates cleanly
            r3 = self.client.post(f"/api/v1/papers/{pid}/summarize?force=true")
            self.assertEqual(r3.status_code, 200)
            self.assertGreater(mock_gen.call_count, calls_after_first)

    def test_lexical_first_topic_support_skips_redundant_embed_query(self):
        up = self.client.post(
            "/api/v1/papers/upload?deduplicate=true",
            files=[("files", ("t.pdf", _pdf(
                "HierSumm",
                "Abstract\nHierSumm uses sparse attention mechanisms evaluated on the PubMed-Long benchmark achieving 44.2 ROUGE-1 and 21.8 ROUGE-L across 12,000 biomedical documents.",
            ), "application/pdf"))],
        ).json()
        pid = up["papers"][0]["id"]
        fp = database.get_owned_file_path(pid, self.user["id"])
        paper_index.ensure_paper_indexed(pid, fp)
        papers_meta = [{"id": pid, "title": "HierSumm"}]

        # Lexical hit on 'hiersumm' & 'pubmed-long' avoids embed_query completely
        with patch("backend.chat.embeddings.embed_query", side_effect=AssertionError("Should not embed on lexical match")):
            self.assertTrue(paper_index.is_topic_supported(["hiersumm", "pubmed-long"], papers_meta, semantic_min=0.25))

        # Unrelated topic falls back cleanly to semantic embed_query and rejects with low cosine
        with patch("backend.chat.embeddings.embed_query", return_value=np.zeros(384, dtype=np.float32)) as mock_q:
            self.assertFalse(paper_index.is_topic_supported(["protein", "folding"], papers_meta, semantic_min=0.25))
            mock_q.assert_called_once()

        # Batched similarities calls embed_query at most once for multiple papers
        with patch("backend.chat.embeddings.embed_query", return_value=np.ones(384, dtype=np.float32) / np.sqrt(384)) as mock_q:
            sims = paper_index.paper_similarities("sparse attention retrieval", [{"id": pid, "title": "HierSumm"}, {"id": pid, "title": "Dup"}])
            self.assertEqual(mock_q.call_count, 1)
            self.assertIn(pid, sims)
