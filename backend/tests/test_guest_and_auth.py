"""
Tests for PaperPilot Professional Authentication & One-Time Free Guest Summarization:
  - Username availability, registration profile sync, zero-enumeration username sign-in
  - Signed HMAC guest session cookies/tokens & TTL expiration
  - Failed upload / failed generation does NOT consume guest free allowance
  - First successful summary consumes allowance & persists for download/export (DOCX)
  - 2nd upload/summary attempt blocked (403), browser refresh & cookie-wipe bypass blocked
  - Account-only endpoints remain 401 for guest sessions
  - Consented guest-to-account migration creates owned permanent library paper + summary safely
"""
from __future__ import annotations

import io
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pymupdf
from docx import Document
from fastapi.testclient import TestClient

import backend.db.database as database
import backend.routers.guest as guest_router
import backend.routers.papers as papers_router
from backend.auth.firebase_auth import get_current_user, get_optional_current_user
from backend.main import app


def _make_pdf(title: str, body: str) -> bytes:
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_textbox(pymupdf.Rect(50, 50, 545, 790), f"{title}\n\n{body}", fontsize=10)
    doc.set_metadata({"title": title, "author": "Ada Lovelace"})
    raw = doc.tobytes()
    doc.close()
    return raw


class TestAuthAndGuestSummarization(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pp-guest-auth-"))
        self._orig_db = database.DB_PATH
        self._orig_data = database.DATA_DIR
        self._orig_storage = papers_router.STORAGE_DIR
        self._orig_guest_dir = guest_router.GUEST_STORAGE_DIR

        database.DB_PATH = self.tmp / "auth_guest.db"
        database.DATA_DIR = self.tmp
        papers_router.STORAGE_DIR = self.tmp / "uploads"
        guest_router.GUEST_STORAGE_DIR = self.tmp / "guest"
        papers_router.STORAGE_DIR.mkdir(parents=True, exist_ok=True)
        guest_router.GUEST_STORAGE_DIR.mkdir(parents=True, exist_ok=True)

        database.init_db()
        database.seed_default_papers()

        self.alice = database.get_or_create_user("uid-auth-alice", "Alice", "alice@univ.edu")
        self.bob = database.get_or_create_user("uid-auth-bob", "Bob", "bob@univ.edu")

        self.client = TestClient(app)
        app.dependency_overrides.clear()

    def tearDown(self):
        app.dependency_overrides.clear()
        database.DB_PATH = self._orig_db
        database.DATA_DIR = self._orig_data
        papers_router.STORAGE_DIR = self._orig_storage
        guest_router.GUEST_STORAGE_DIR = self._orig_guest_dir
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_username_registration_uniqueness_and_signin_verification(self):
        # Availability check handles invalid format and free username
        bad = self.client.get("/api/v1/auth/username-available?username=a")
        self.assertFalse(bad.json()["valid"])
        self.assertFalse(bad.json()["available"])

        ok_avail = self.client.get("/api/v1/auth/username-available?username=ada_research")
        self.assertTrue(ok_avail.json()["available"])

        # Alice registers username
        app.dependency_overrides[get_current_user] = lambda: self.alice
        reg = self.client.post("/api/v1/auth/register-profile", json={"name": "Alice Smith", "username": "ada_research"})
        self.assertEqual(reg.status_code, 200, reg.text)
        self.assertEqual(reg.json()["username"], "ada_research")

        # Bob cannot steal Alice's username
        app.dependency_overrides[get_current_user] = lambda: self.bob
        clash = self.client.post("/api/v1/auth/register-profile", json={"username": "ADA_RESEARCH"})
        self.assertEqual(clash.status_code, 409)
        app.dependency_overrides.clear()

        # Unknown username returns generic 401 without revealing non-existence
        with patch("backend.routers.auth._resolve_web_api_key", return_value="test-web-key"):
            r_unknown = self.client.post("/api/v1/auth/username-signin", json={"username": "no_such_user", "password": "secret"})
            self.assertEqual(r_unknown.status_code, 401)
            self.assertEqual(r_unknown.json()["detail"], "Invalid username or password.")

            # Valid username with wrong password returns identical generic 401
            class FakeResp:
                def __init__(self, status_code, payload):
                    self.status_code = status_code
                    self._payload = payload
                    self.headers = {"content-type": "application/json"}

                def json(self):
                    return self._payload

            with patch("backend.routers.auth.requests.post", return_value=FakeResp(400, {"error": {"message": "INVALID_LOGIN_CREDENTIALS"}})):
                r_wrong = self.client.post("/api/v1/auth/username-signin", json={"username": "ada_research", "password": "wrong"})
                self.assertEqual(r_wrong.status_code, 401)
                self.assertEqual(r_wrong.json()["detail"], r_unknown.json()["detail"])

            # Valid username + password verified via Firebase REST API succeeds
            with patch("backend.routers.auth.requests.post", return_value=FakeResp(200, {"email": "alice@univ.edu"})):
                r_ok = self.client.post("/api/v1/auth/username-signin", json={"username": "ada_research", "password": "correct-password"})
                self.assertEqual(r_ok.status_code, 200)
                self.assertTrue(r_ok.json()["verified"])
                self.assertEqual(r_ok.json()["email"], "alice@univ.edu")

    def test_guest_lifecycle_allowance_enforcement_export_and_migration(self):
        # 1. Start guest session
        s_res = self.client.post("/api/v1/guest/session")
        self.assertEqual(s_res.status_code, 200, s_res.text)
        s_body = s_res.json()
        self.assertEqual(s_body["remainingSummaries"], 1)
        self.assertFalse(s_body["allowanceConsumed"])
        token = s_body["guestToken"]
        headers = {"X-Guest-Token": token}

        # Account-only features stay locked (401) even with a valid guest token
        for protected_call in (
            lambda: self.client.post("/api/v1/studio/reviews", json={"paper_ids": ["paper-01"], "topic": "test"}, headers=headers),
            lambda: self.client.post("/api/v1/studio/comparisons", json={"paper_ids": ["paper-01", "paper-02"], "objective": "test"}, headers=headers),
            lambda: self.client.get("/api/v1/studio/research-gaps", headers=headers),
            lambda: self.client.post("/api/v1/chat", json={"message": "Summarize"}, headers=headers),
            lambda: self.client.get("/api/v1/studio/history", headers=headers),
        ):
            self.assertEqual(protected_call().status_code, 401)

        # 2. Failed/unsupported upload does not consume guest allowance
        bad_up = self.client.post(
            "/api/v1/guest/upload",
            files={"file": ("notes.exe", b"MZ\x90\x00not valid", "application/x-msdownload")},
            headers=headers,
        )
        self.assertEqual(bad_up.status_code, 400)
        corrupt_up = self.client.post(
            "/api/v1/guest/upload",
            files={"file": ("broken.pdf", b"not_a_pdf", "application/pdf")},
            headers=headers,
        )
        self.assertEqual(corrupt_up.status_code, 400)
        self.assertEqual(self.client.get("/api/v1/guest/summary", headers=headers).json()["remainingSummaries"], 1)

        # 3. Valid PDF upload succeeds
        pdf = _make_pdf(
            "Guest Sparse Summarizer",
            (
                "Abstract\nWe evaluate a sparse transformer for literature synthesis across 1,200 full-text papers.\n\n"
                "1. Methodology\nWe use section-aware chunking with LoRA rank 16 on PubMed articles.\n\n"
                "2. Results\nAchieves 44.2 ROUGE-1.\n\n3. Limitations\nRequires clean digital text without OCR noise."
            ),
        )
        up = self.client.post(
            "/api/v1/guest/upload",
            files={"file": ("guest_paper.pdf", pdf, "application/pdf")},
            headers=headers,
        )
        self.assertEqual(up.status_code, 200, up.text)
        self.assertTrue(up.json()["hasUploadedFile"])

        # 4. Failed generation does NOT consume guest allowance
        with patch("backend.services.llm_service.is_model_available", return_value=False):
            fail_sum = self.client.post("/api/v1/guest/summarize", headers=headers)
            self.assertEqual(fail_sum.status_code, 503)
        after_fail = self.client.get("/api/v1/guest/summary", headers=headers).json()
        self.assertFalse(after_fail["allowanceConsumed"])
        self.assertEqual(after_fail["remainingSummaries"], 1)

        # 5. Successful generation consumes allowance & persists structured summary
        with (
            patch("backend.services.llm_service.is_model_available", return_value=True),
            patch(
                "backend.services.llm_service.generate_text",
                return_value="OVERVIEW: Evaluates sparse transformer summarization.\nMETHODOLOGY: Uses section-aware chunking with LoRA rank 16.",
            ),
        ):
            ok_sum = self.client.post("/api/v1/guest/summarize", headers=headers)
        self.assertEqual(ok_sum.status_code, 200, ok_sum.text)
        body = ok_sum.json()
        self.assertTrue(body["allowanceConsumed"])
        self.assertEqual(body["remainingSummaries"], 0)
        self.assertIsNotNone(body["summary"])
        self.assertEqual(len(body["summary"]["structured"]), 12)

        # 6. Second generation OR second upload is strictly rejected (403)
        second_sum = self.client.post("/api/v1/guest/summarize", headers=headers)
        self.assertEqual(second_sum.status_code, 403)
        second_up = self.client.post("/api/v1/guest/upload", files={"file": ("another.pdf", pdf, "application/pdf")}, headers=headers)
        self.assertEqual(second_up.status_code, 403)

        # 7. Clearing cookies/headers (browser refresh/new anonymous API call from same fingerprint) CANNOT bypass limit
        fresh_client = TestClient(app)
        reinit = fresh_client.post("/api/v1/guest/session")
        self.assertEqual(reinit.status_code, 200)
        self.assertTrue(reinit.json()["allowanceConsumed"])
        self.assertEqual(reinit.json()["remainingSummaries"], 0)
        self.assertEqual(fresh_client.post("/api/v1/guest/summarize").status_code, 403)

        # 8. DOCX download works for guest's completed summary
        docx_res = self.client.post("/api/v1/guest/export/docx", json={"filename": "guest.docx"}, headers=headers)
        self.assertEqual(docx_res.status_code, 200)
        doc = Document(io.BytesIO(docx_res.content))
        self.assertIn("Guest Sparse Summarizer", "\n".join(p.text for p in doc.paragraphs))

        # 9. Consented migration into Alice's personal library
        app.dependency_overrides[get_current_user] = lambda: self.alice
        app.dependency_overrides[get_optional_current_user] = lambda: self.alice

        # Refuses migration without explicit consent
        no_consent = self.client.post("/api/v1/guest/migrate", json={"consent": False}, headers=headers)
        self.assertEqual(no_consent.status_code, 400)

        mig = self.client.post("/api/v1/guest/migrate", json={"consent": True}, headers=headers)
        self.assertEqual(mig.status_code, 200, mig.text)
        paper_id = mig.json()["paperId"]
        self.assertFalse(mig.json()["alreadyExisted"])

        # Persisted summary & library item accessible to Alice, isolated from Bob
        self.assertEqual(self.client.get("/api/v1/papers").json()[0]["id"], paper_id)
        self.assertEqual(self.client.get(f"/api/v1/papers/{paper_id}/structured-summary").status_code, 200)

        app.dependency_overrides[get_current_user] = lambda: self.bob
        app.dependency_overrides[get_optional_current_user] = lambda: self.bob
        self.assertEqual(self.client.get(f"/api/v1/papers/{paper_id}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/v1/papers/{paper_id}/structured-summary").status_code, 404)

    def test_tampered_and_expired_guest_tokens_rejected(self):
        s_res = self.client.post("/api/v1/guest/session").json()
        tok = s_res["guestToken"]
        tampered = tok[:-4] + ("0000" if not tok.endswith("0000") else "1111")
        self.assertEqual(self.client.get("/api/v1/guest/summary", headers={"X-Guest-Token": tampered}).status_code, 401)

        # Force session expiration in SQLite and confirm 401
        past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        with database.get_db_connection() as conn:
            conn.execute("UPDATE guest_sessions SET expires_at = ? WHERE id = ?", (past, s_res["sessionId"]))
            conn.commit()
        self.assertEqual(self.client.get("/api/v1/guest/summary", headers={"X-Guest-Token": tok}).status_code, 401)
