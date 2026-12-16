"""
Part 8 integration tests:
  - Background job management: duplicate active job guard, cancel, retry, rename/edit, delete
  - Unified Research History across reviews, comparisons, and gap reports
  - Paper processing state tracking & unchanged hash retry optimization
  - Protected Developer Diagnostics & online SQLite backup (admin-only, no secrets exposed)
  - Research Mentor persistent chat sessions, clear/delete, and paper-aware suggestions
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf
from fastapi.testclient import TestClient

import backend.db.database as database
import backend.routers.papers as papers_router
from backend.auth.firebase_auth import get_current_user, get_optional_current_user
from backend.main import app


def _make_pdf(title: str, body: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_textbox(pymupdf.Rect(50, 50, 545, 790), f"{title}\n\n{body}", fontsize=10)
    doc.set_metadata({"title": title, "author": "Ada Lovelace"})
    raw = doc.tobytes()
    doc.close()
    return raw


class TestPart8Workflows(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pp8-test-"))
        self._orig_db = database.DB_PATH
        self._orig_data = database.DATA_DIR
        self._orig_storage = papers_router.STORAGE_DIR

        database.DB_PATH = self.tmp / "pp8.db"
        database.DATA_DIR = self.tmp
        import backend.routers.admin as admin_router
        self._orig_admin_data = admin_router.DATA_DIR
        admin_router.DATA_DIR = self.tmp

        papers_router.STORAGE_DIR = self.tmp / "uploads"
        papers_router.STORAGE_DIR.mkdir(parents=True, exist_ok=True)

        database.init_db()
        database.seed_default_papers()

        # Primary user (id == 1 -> admin under local dev fallback)
        self.admin = database.get_or_create_user("uid-pp8-admin", "Admin", "admin@pp8.test")
        # Secondary user (id == 2 -> non-admin, must get 403 on /admin/*)
        self.bob = database.get_or_create_user("uid-pp8-bob", "Bob", "bob@pp8.test")

        self.active_user = self.admin
        self.client = TestClient(app)
        app.dependency_overrides[get_current_user] = lambda: self.active_user
        app.dependency_overrides[get_optional_current_user] = lambda: self.active_user

    def tearDown(self):
        import backend.routers.admin as admin_router

        app.dependency_overrides.clear()
        database.DB_PATH = self._orig_db
        database.DATA_DIR = self._orig_data
        admin_router.DATA_DIR = self._orig_admin_data
        papers_router.STORAGE_DIR = self._orig_storage
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _upload_sample(self, name: str = "paper1.pdf", title: str = "Sparse Transformer Indexing") -> dict:
        pdf = _make_pdf(
            title,
            (
                "Abstract\nWe propose sparse dense retrieval for long scientific documents on 4,500 articles.\n\n"
                "1. Methodology\nWe train MiniLM retrieval with LoRA rank 16.\n\n"
                "2. Limitations\nLatency increases on scanned documents lacking embedded text."
            ),
        )
        res = self.client.post(
            "/api/v1/papers/upload?deduplicate=true",
            files=[("files", (name, pdf, "application/pdf"))],
        )
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["papers"][0]

    def test_studio_job_dedup_cancel_retry_edit_delete_and_history(self):
        p1 = self._upload_sample("p1.pdf", "Paper Alpha")
        p2 = self._upload_sample("p2.pdf", "Paper Beta")

        # Duplicate active job prevention before background worker finishes
        with patch("backend.services.review_engine.execute_general_review_job", return_value=None):
            first = self.client.post(
                "/api/v1/studio/reviews",
                json={"paper_ids": [p1["id"]], "topic": "RAG reliability", "instructions": "Be concise"},
            )
            self.assertEqual(first.status_code, 200, first.text)
            job1 = first.json()
            self.assertEqual(job1["status"], "queued")

            dup = self.client.post(
                "/api/v1/studio/reviews",
                json={"paper_ids": [p1["id"]], "topic": "RAG reliability", "instructions": "Be concise"},
            )
            self.assertEqual(dup.status_code, 200)
            self.assertEqual(dup.json()["id"], job1["id"])

            # Cancel active job
            cancelled = self.client.post(f"/api/v1/studio/reviews/{job1['id']}/cancel")
            self.assertEqual(cancelled.status_code, 200)
            self.assertEqual(cancelled.json()["status"], "cancelled")

        # Retry creates a new job that runs Qwen + LoRA (mocked for CPU speed)
        with (
            patch("backend.services.llm_service.is_model_available", return_value=True),
            patch(
                "backend.services.llm_service.generate_text",
                return_value="Paper Alpha [1] evaluates sparse retrieval on 4,500 articles with documented latency limitations.",
            ),
        ):
            retried = self.client.post(f"/api/v1/studio/reviews/{job1['id']}/retry")
            self.assertEqual(retried.status_code, 200, retried.text)
            job2_id = retried.json()["id"]
            self.assertNotEqual(job2_id, job1["id"])

        completed = self.client.get(f"/api/v1/studio/reviews/{job2_id}").json()
        self.assertEqual(completed["status"], "completed")

        # Rename & edit completed report
        patched = self.client.patch(
            f"/api/v1/studio/reviews/{job2_id}",
            json={"title": "Edited RAG Synthesis", "sections": completed["result"]["sections"]},
        )
        self.assertEqual(patched.status_code, 200)
        self.assertEqual(patched.json()["title"], "Edited RAG Synthesis")

        # Unified Research History returns review + gap report (also test gap report lifecycle)
        with (
            patch("backend.services.llm_service.is_model_available", return_value=True),
            patch("backend.services.llm_service.generate_text", return_value="Key methodological limitation involves scanned PDFs."),
        ):
            # Create a comparison job too
            cmp_res = self.client.post(
                "/api/v1/studio/comparisons",
                json={"paper_ids": [p1["id"], p2["id"]], "objective": "Compare retrieval speed", "criteria": []},
            )
            self.assertEqual(cmp_res.status_code, 200, cmp_res.text)
            cmp_id = cmp_res.json()["id"]

            gap_res = self.client.post("/api/v1/studio/gap-jobs", json={"force": True})
            self.assertEqual(gap_res.status_code, 200, gap_res.text)

        history = self.client.get("/api/v1/studio/history")
        self.assertEqual(history.status_code, 200)
        kinds = {item["kind"] for item in history.json()}
        self.assertIn("review", kinds)
        self.assertIn("comparison", kinds)
        self.assertIn("gaps", kinds)

        # Rename & delete comparison
        self.assertEqual(
            self.client.patch(f"/api/v1/studio/comparisons/{cmp_id}", json={"title": "Speed Comparison"}).json()["title"],
            "Speed Comparison",
        )
        self.assertEqual(self.client.delete(f"/api/v1/studio/comparisons/{cmp_id}").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/v1/studio/reviews/{job2_id}").status_code, 200)

    def test_paper_pipeline_status_and_retry_skip(self):
        paper = self._upload_sample("pipeline.pdf", "Pipeline Status Check")
        self.assertIn(paper["status"], ("Indexed", "Uploaded", "Extracted", "Summary generated"))

        # Retrying schedules background re-check (skipping unchanged hash work) and finishes as Indexed
        retried = self.client.post(f"/api/v1/papers/{paper['id']}/retry")
        self.assertEqual(retried.status_code, 200, retried.text)
        self.assertIn(retried.json()["status"], ("Extracting", "Indexed"))
        refetched = self.client.get(f"/api/v1/papers/{paper['id']}")
        self.assertEqual(refetched.status_code, 200)
        self.assertEqual(refetched.json()["status"], "Indexed")

    def test_admin_diagnostics_permissions_no_secrets_and_backup(self):
        # Non-admin user gets 403
        self.active_user = self.bob
        self.assertEqual(self.client.get("/api/v1/admin/diagnostics").status_code, 403)
        self.assertEqual(self.client.post("/api/v1/admin/backup").status_code, 403)

        # Admin user gets 200 without leaking secrets
        self.active_user = self.admin
        diag = self.client.get("/api/v1/admin/diagnostics")
        self.assertEqual(diag.status_code, 200, diag.text)
        payload = diag.json()
        self.assertIn("models", payload)
        self.assertIn("runtime", payload)
        self.assertIn("system", payload)
        serialized = json.dumps(payload)
        self.assertNotIn("AIza", serialized)
        self.assertNotIn("PRIVATE KEY", serialized)

        # Trigger safe SQLite online backup
        bkp = self.client.post("/api/v1/admin/backup")
        self.assertEqual(bkp.status_code, 200, bkp.text)
        bkp_path = self.tmp / "backups" / bkp.json()["filename"]
        self.assertTrue(bkp_path.is_file())
        conn = sqlite3.connect(str(bkp_path))
        try:
            row = conn.execute("SELECT COUNT(*) FROM users").fetchone()
            self.assertGreaterEqual(row[0], 2)
        finally:
            conn.close()

    def test_mentor_persistent_sessions_and_suggestions(self):
        paper = self._upload_sample("mentor.pdf", "Persistent Mentor Paper")

        # Suggestions dynamically inspect user library
        sugg = self.client.get(f"/api/v1/chat/suggestions?paper_ids={paper['id']}")
        self.assertEqual(sugg.status_code, 200)
        self.assertIsInstance(sugg.json(), list)
        self.assertGreaterEqual(len(sugg.json()), 3)

        # Create session & send message with mocked Gemini Flash
        sess_res = self.client.post("/api/v1/chat/sessions", json={"paper_ids": [paper["id"]]})
        self.assertEqual(sess_res.status_code, 200, sess_res.text)
        sid = sess_res.json()["id"]

        with (
            patch("backend.chat.llm.is_configured", return_value=True),
            patch("backend.chat.llm.generate_answer", return_value="The paper evaluates sparse dense retrieval [1]."),
            patch("backend.chat.llm.model_name", return_value="gemini-3.5-flash-lite"),
        ):
            chat_res = self.client.post(
                "/api/v1/chat",
                json={"message": "What does this paper propose?", "paper_ids": [paper["id"]], "session_id": sid},
            )
            self.assertEqual(chat_res.status_code, 200, chat_res.text)

        # Session persisted both user and assistant messages
        detail = self.client.get(f"/api/v1/chat/sessions/{sid}").json()
        self.assertEqual(len(detail["messages"]), 2)
        self.assertEqual(detail["messages"][0]["role"], "user")
        self.assertEqual(detail["messages"][1]["role"], "assistant")

        # Clear session empties messages without deleting session
        cleared = self.client.post(f"/api/v1/chat/sessions/{sid}/clear").json()
        self.assertEqual(len(cleared["messages"]), 0)

        # Ownership check: Bob cannot open or delete Admin's chat session
        self.active_user = self.bob
        self.assertEqual(self.client.get(f"/api/v1/chat/sessions/{sid}").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/v1/chat/sessions/{sid}").status_code, 404)

        self.active_user = self.admin
        self.assertEqual(self.client.delete(f"/api/v1/chat/sessions/{sid}").status_code, 200)
