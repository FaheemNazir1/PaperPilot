"""
Comprehensive tests for paper upload reliability, SHA-256 duplicate handling,
SQLite/filesystem consistency, orphan recovery, failure rollbacks, and ownership isolation.

All tests run against isolated temporary SQLite databases and storage directories.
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
from backend.main import app


def _make_pdf(title: str, body: str = "Abstract\nExperimental scientific evaluation.", pages: int = 2) -> bytes:
    doc = pymupdf.open()
    for i in range(pages):
        doc.new_page().insert_text((72, 72), f"{title}\n{body}\nPage {i + 1}")
    doc.set_metadata({"title": title, "author": "Ada Lovelace"})
    data = doc.tobytes()
    doc.close()
    return data


def _make_image_only_pdf() -> bytes:
    doc = pymupdf.open()
    doc.new_page()  # blank page, zero extractable text
    data = doc.tobytes()
    doc.close()
    return data


class TestUploadAndLibraryConsistency(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pp-upload-consistency-"))
        self._orig_db = database.DB_PATH
        self._orig_storage = papers_router.STORAGE_DIR
        database.DB_PATH = self.tmp / "consistency.db"
        papers_router.STORAGE_DIR = self.tmp / "uploads"
        papers_router.STORAGE_DIR.mkdir()

        database.init_db()
        database.seed_default_papers()

        self.alice = database.get_or_create_user("uid-cons-alice", "Alice", "alice@cons.test")
        self.bob = database.get_or_create_user("uid-cons-bob", "Bob", "bob@cons.test")
        self.client = TestClient(app)
        self._as_user(self.alice)

    def tearDown(self):
        app.dependency_overrides.clear()
        database.DB_PATH = self._orig_db
        papers_router.STORAGE_DIR = self._orig_storage
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _as_user(self, user):
        app.dependency_overrides[get_current_user] = lambda: user
        app.dependency_overrides[get_optional_current_user] = lambda: user

    def _upload(self, filename: str, data: bytes, deduplicate: bool = True) -> dict:
        res = self.client.post(
            f"/api/v1/papers/upload?deduplicate={'true' if deduplicate else 'false'}",
            files=[("files", (filename, data, "application/pdf"))],
        )
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_first_time_upload_persists_db_storage_and_library(self):
        pdf = _make_pdf("First Upload Paper")
        body = self._upload("first.pdf", pdf)
        self.assertTrue(body["success"])
        item = body["items"][0]
        self.assertEqual(item["status"], "uploaded")
        self.assertTrue(item["paperId"])
        self.assertTrue(item["fileVerified"])
        self.assertEqual(item["paper"]["id"], item["paperId"])

        # Visible immediately in My Research Papers & persisted across reloads
        listed = self.client.get("/api/v1/papers").json()
        self.assertEqual([p["id"] for p in listed], [item["paperId"]])
        self.assertEqual(self.client.get("/api/v1/stats").json()["personalPapers"], 1)

        # Simulated page reload (fresh TestClient against the same DB/storage)
        reloaded_client = TestClient(app)
        self._as_user(self.alice)
        listed_after_reload = reloaded_client.get("/api/v1/papers").json()
        self.assertEqual([p["id"] for p in listed_after_reload], [item["paperId"]])

        # PDF file exists on disk and streams cleanly
        pdf_res = reloaded_client.get(f"/api/v1/papers/{item['paperId']}/pdf")
        self.assertEqual(pdf_res.status_code, 200)
        self.assertEqual(pdf_res.content, pdf)

    def test_same_user_duplicate_returns_accessible_existing_paper(self):
        pdf = _make_pdf("Duplicate Study")
        first = self._upload("dup.pdf", pdf)
        first_id = first["items"][0]["paperId"]

        second = self._upload("dup_renamed.pdf", pdf, deduplicate=True)
        dup_item = second["items"][0]
        self.assertEqual(dup_item["status"], "duplicate")
        self.assertEqual(dup_item["paperId"], first_id)
        self.assertTrue(dup_item["fileVerified"])
        self.assertFalse(dup_item["recovered"])
        self.assertIsNotNone(dup_item["paper"])
        self.assertEqual(dup_item["paper"]["id"], first_id)
        self.assertEqual(len(second["existingPapers"]), 1)
        self.assertEqual(second["existingPapers"][0]["id"], first_id)

        # Only 1 record and 1 physical file exist; user can access the existing paper & PDF
        self.assertEqual(len(self.client.get("/api/v1/papers").json()), 1)
        stored_files = list((papers_router.STORAGE_DIR / str(self.alice["id"])).glob("*.pdf"))
        self.assertEqual(len(stored_files), 1)
        self.assertEqual(self.client.get(f"/api/v1/papers/{first_id}/pdf").status_code, 200)

    def test_same_filename_different_contents_creates_separate_papers(self):
        pdf_a = _make_pdf("Version One", body="Completely distinct content alpha")
        pdf_b = _make_pdf("Version Two", body="Completely distinct content beta")

        first = self._upload("manuscript.pdf", pdf_a)
        second = self._upload("manuscript.pdf", pdf_b)

        self.assertEqual(first["items"][0]["status"], "uploaded")
        self.assertEqual(second["items"][0]["status"], "uploaded")
        id_a = first["items"][0]["paperId"]
        id_b = second["items"][0]["paperId"]
        self.assertNotEqual(id_a, id_b)
        self.assertEqual(len(self.client.get("/api/v1/papers").json()), 2)

    def test_different_users_can_upload_identical_pdf_with_strict_isolation(self):
        pdf = _make_pdf("Shared Benchmark PDF")

        self._as_user(self.alice)
        alice_up = self._upload("shared.pdf", pdf)
        self.assertEqual(alice_up["items"][0]["status"], "uploaded")
        alice_id = alice_up["items"][0]["paperId"]

        self._as_user(self.bob)
        bob_up = self._upload("shared.pdf", pdf, deduplicate=True)
        # Must NOT be blocked as duplicate of Alice's file or leak Alice's ID
        self.assertEqual(bob_up["items"][0]["status"], "uploaded")
        bob_id = bob_up["items"][0]["paperId"]
        self.assertNotEqual(bob_id, alice_id)

        # Bob cannot access Alice's paper
        self.assertEqual(self.client.get(f"/api/v1/papers/{alice_id}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/v1/papers/{alice_id}/pdf").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/v1/papers/{alice_id}").status_code, 404)

    def test_duplicate_record_with_missing_physical_file_heals_storage(self):
        pdf = _make_pdf("Missing File Recovery")
        first = self._upload("recover_me.pdf", pdf)
        paper_id = first["items"][0]["paperId"]

        # Remove the physical PDF on disk to simulate an orphaned DB record
        stored_path = database.get_owned_file_path(paper_id, self.alice["id"])
        self.assertIsNotNone(stored_path)
        Path(stored_path).unlink()
        self.assertEqual(self.client.get(f"/api/v1/papers/{paper_id}/pdf").status_code, 404)

        # Re-uploading the same PDF must restore the stored PDF rather than claiming unusable duplicate
        second = self._upload("recover_me.pdf", pdf, deduplicate=True)
        item = second["items"][0]
        self.assertEqual(item["status"], "duplicate")
        self.assertEqual(item["paperId"], paper_id)
        self.assertTrue(item["recovered"])
        self.assertTrue(item["fileVerified"])

        # PDF is now accessible again
        pdf_res = self.client.get(f"/api/v1/papers/{paper_id}/pdf")
        self.assertEqual(pdf_res.status_code, 200)
        self.assertEqual(pdf_res.content, pdf)

    def test_physical_file_with_missing_db_record_is_recovered(self):
        # Drop a valid PDF directly into Alice's upload directory with no SQLite record
        user_dir = papers_router.STORAGE_DIR / str(self.alice["id"])
        user_dir.mkdir(parents=True, exist_ok=True)
        orphan_path = user_dir / "paper-deadbeef_Recovered_Article.pdf"
        pdf_bytes = _make_pdf("Orphaned On Disk Paper")
        orphan_path.write_bytes(pdf_bytes)

        listed = self.client.get("/api/v1/papers").json()
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["id"], "paper-deadbeef")
        self.assertEqual(listed[0]["title"], "Orphaned On Disk Paper")
        self.assertTrue(listed[0]["contentHash"])
        self.assertEqual(self.client.get("/api/v1/papers/paper-deadbeef/pdf").status_code, 200)

        # Subsequent upload of the same content matches the recovered record as duplicate
        dup = self._upload("Recovered_Article.pdf", pdf_bytes, deduplicate=True)
        self.assertEqual(dup["items"][0]["status"], "duplicate")
        self.assertEqual(dup["items"][0]["paperId"], "paper-deadbeef")

    def test_database_insertion_failure_rolls_back_file_and_returns_error(self):
        pdf = _make_pdf("DB Failure Paper")
        with patch("backend.routers.papers.save_paper", side_effect=RuntimeError("SQLite disk full")):
            body = self._upload("dbfail.pdf", pdf)
        self.assertFalse(body["success"])
        self.assertEqual(body["items"][0]["status"], "error")
        self.assertEqual(body["papers"], [])
        self.assertEqual(list((papers_router.STORAGE_DIR / str(self.alice["id"])).glob("*.pdf")), [])
        self.assertEqual(self.client.get("/api/v1/papers").json(), [])

    def test_upload_response_missing_paper_id_rolls_back_file(self):
        pdf = _make_pdf("Missing ID Paper")
        with patch("backend.routers.papers.save_paper", return_value={"title": "No ID"}):
            body = self._upload("noid.pdf", pdf)
        self.assertFalse(body["success"])
        self.assertEqual(body["items"][0]["status"], "error")
        self.assertEqual(body["papers"], [])
        self.assertEqual(list((papers_router.STORAGE_DIR / str(self.alice["id"])).glob("*.pdf")), [])

    def test_file_storage_failure_creates_no_db_record(self):
        pdf = _make_pdf("Storage Failure Paper")
        with patch("backend.routers.papers._store_upload", side_effect=OSError("Permission denied")):
            body = self._upload("iofail.pdf", pdf)
        self.assertFalse(body["success"])
        self.assertEqual(body["items"][0]["status"], "error")
        self.assertEqual(body["papers"], [])
        self.assertEqual(self.client.get("/api/v1/papers").json(), [])

    def test_failed_pdf_extraction_reports_error_and_preserves_uploaded_state(self):
        # Image-only PDF stores cleanly on upload, then fails extraction transparently on /analyze and /summarize
        img_pdf = _make_image_only_pdf()
        body = self._upload("scanned.pdf", img_pdf)
        paper_id = body["items"][0]["paperId"]

        analyze_res = self.client.post(f"/api/v1/papers/{paper_id}/analyze")
        self.assertEqual(analyze_res.status_code, 422)

        sum_res = self.client.post(f"/api/v1/papers/{paper_id}/summarize")
        self.assertEqual(sum_res.status_code, 422)

        # Status remains 'Uploaded' (not falsely marked Indexed or Analyzed)
        paper = self.client.get(f"/api/v1/papers/{paper_id}").json()
        self.assertEqual(paper["status"], "Uploaded")

    def test_unauthenticated_personal_library_returns_401_not_demo_papers(self):
        app.dependency_overrides.clear()
        res = self.client.get("/api/v1/papers")
        self.assertEqual(res.status_code, 401)
        # Explicitly requesting demo papers still works for public browsing
        demo_res = self.client.get("/api/v1/papers?include_demo=true")
        self.assertEqual(demo_res.status_code, 200)
        self.assertTrue(all(p["is_demo"] for p in demo_res.json()))

    def test_save_paper_update_does_not_cascade_delete_summaries(self):
        pdf = _make_pdf("Summary Preservation", body="Abstract\nWe evaluate LoRA achieving 91.2% accuracy across 5000 examples.")
        paper = self._upload("preserve.pdf", pdf)["papers"][0]
        with (
            patch("backend.services.llm_service.is_model_available", return_value=True),
            patch(
                "backend.services.llm_service.generate_text",
                return_value="This paper evaluates LoRA fine-tuning, reporting 91.2% accuracy across 5000 examples.",
            ),
        ):
            sum_res = self.client.post(f"/api/v1/papers/{paper['id']}/summarize")
        self.assertEqual(sum_res.status_code, 200)

        # Updating abstract via save_paper must NOT wipe paper_summaries via ON DELETE CASCADE
        patch_res = self.client.patch(
            f"/api/v1/papers/{paper['id']}/abstract",
            json={"abstract": "Updated abstract text with more than thirty characters for validation."},
        )
        self.assertEqual(patch_res.status_code, 200)
        self.assertEqual(self.client.get(f"/api/v1/papers/{paper['id']}/structured-summary").status_code, 200)


if __name__ == "__main__":
    unittest.main()
