"""
Comprehensive real-sample tests for PaperPilot Phase 2 Multi-Format Document Support.

Covers:
  - PDF, DOCX, DOC (unavailable LibreOffice + mocked soffice conversion), TXT, MD, PPTX, XLSX, CSV
  - Corrupted documents, unsupported extensions, MIME & magic-byte/OOXML signature mismatches
  - Batch multi-format upload, SHA-256 deduplication, user ownership & download/content isolation
  - Unified chunking & MiniLM/retrieval with authentic format-specific source locations
  - Structured summarization across prose, presentation, and tabular documents (Qwen2.5 + LoRA pipeline)
  - Research Mentor retrieval + citations across mixed formats (never inventing PDF pages for non-PDFs)
  - Guest 1-document trial support & security enforcement for non-PDF formats
"""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import docx
import openpyxl
import pymupdf
from fastapi.testclient import TestClient
from pptx import Presentation

os.environ.setdefault("HF_HUB_OFFLINE", "1")

from backend.auth import firebase_auth
from backend.chat import index as paper_index
from backend.chat import llm as chat_llm
from backend.db import database
from backend.main import app
from backend.routers import guest as guest_router
from backend.routers import papers as papers_router
from backend.services import document_extractor, hierarchical_summarizer, llm_service, review_engine


def _make_pdf_bytes(text: str = "Transformer Neural Networks for Scientific Summarization.\nMethodology: We train a LoRA adapter.\nLimitations: Small batch size on CPU.") -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text, fontsize=11)
    p2 = doc.new_page()
    p2.insert_text((72, 72), "Results: Achieved 88.4% accuracy on SciFact-Bench and 41.2 ROUGE-L.\nConclusion: Reliable grounding reduces hallucinations.", fontsize=11)
    raw = doc.tobytes()
    doc.close()
    return raw


def _make_docx_bytes() -> bytes:
    doc = docx.Document()
    doc.core_properties.title = "Adaptive Graph Retrieval for Biomedical QA"
    doc.core_properties.author = "A. Sharma, R. Patel"
    doc.add_heading("Introduction", level=1)
    doc.add_paragraph("We investigate graph-guided passage retrieval over biomedical literature corpora containing 12,400 clinical abstracts.")
    doc.add_heading("Methodology", level=1)
    doc.add_paragraph("Our pipeline builds entity co-occurrence graphs and scores candidate passages with DensePassageRetriever and cross-encoders.")
    table = doc.add_table(rows=2, cols=3)
    table.cell(0, 0).text = "Model"
    table.cell(0, 1).text = "F1"
    table.cell(0, 2).text = "Latency"
    table.cell(1, 0).text = "GraphRAG-v2"
    table.cell(1, 1).text = "86.5%"
    table.cell(1, 2).text = "42 ms"
    doc.add_heading("Limitations", level=1)
    doc.add_paragraph("Graph construction assumes clean named-entity recognition and degrades slightly on rare acronyms.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_pptx_bytes() -> bytes:
    prs = Presentation()
    prs.core_properties.title = "Edge Vision Optimization Talk"
    prs.core_properties.author = "K. Lee"

    slide1 = prs.slides.add_slide(prs.slide_layouts[1])
    slide1.shapes.title.text = "Problem Statement and Quantization Goal"
    slide1.placeholders[1].text = "Deploy 4-bit INT4 quantized vision transformers on 8 GB edge GPUs without losing recall."
    slide1.notes_slide.notes_text_frame.text = "Emphasize strict 15 ms per frame latency budget for medical robotics."

    slide2 = prs.slides.add_slide(prs.slide_layouts[1])
    slide2.shapes.title.text = "Experimental Results & Limitations"
    slide2.placeholders[1].text = "INT4 calibration retains 91.2% top-1 accuracy and trims memory by 63%."
    tbl_shape = slide2.shapes.add_table(2, 2, 1000000, 3500000, 4000000, 1000000)
    tbl_shape.table.cell(0, 0).text = "Precision"
    tbl_shape.table.cell(0, 1).text = "Accuracy"
    tbl_shape.table.cell(1, 0).text = "INT4"
    tbl_shape.table.cell(1, 1).text = "91.2%"

    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _make_xlsx_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "BenchmarkMetrics"
    ws1.append(["Model", "Dataset", "Accuracy", "LatencyMs", "MemoryGB"])
    ws1.append(["Baseline-BERT", "SciFact", 78.5, 110, 4.2])
    ws1.append(["PaperPilot-Qwen", "SciFact", 87.3, 64, 2.8])
    ws1.append(["SumCol", "FormulaCheck", "=C2+C3", "=SUM(D2:D3)", 7.0])

    ws2 = wb.create_sheet("AblationStudy")
    ws2.append(["RankLoRA", "ROUGE1", "VerifiedPct"])
    ws2.append([8, 39.4, 96.2])
    ws2.append([16, 42.1, 98.5])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_md_bytes() -> bytes:
    md = (
        "# Federated Clinical Outcome Modeling\n\n"
        "Multi-hospital mortality modeling without sharing raw patient records.\n\n"
        "## Methodology\n\n"
        "- Differential privacy noise calibration with epsilon 1.8.\n"
        "- Federated averaging every 5 epochs across 14 clinics.\n\n"
        "```python\n"
        "def fed_avg(weights):\n"
        "    return sum(weights) / len(weights)\n"
        "```\n\n"
        "| Cohort | AUC | SampleSize |\n"
        "| --- | --- | --- |\n"
        "| ICU-North | 0.89 | 4200 |\n\n"
        "## Limitations\n\n"
        "Asynchronous network drops reduced convergence speed in rural hospitals.\n"
    )
    return md.encode("utf-8")


def _make_txt_bytes() -> bytes:
    return (
        "Solar Desalination Membrane Durability Study\n\n"
        "Abstract\n"
        "This technical note evaluates hydrophobic PVDF membranes over 180 continuous hours of brackish water distillation.\n\n"
        "Methodology\n"
        "Testing used a solar simulator rated at 1000 W/m2 with NaCl feed concentration of 35 g/L.\n\n"
        "Results\n"
        "Flux stability stayed above 94.5% across 180 hours with salt rejection of 99.8%.\n\n"
        "Limitations\n"
        "Biofouling effects in real seawater still require long-term field trials beyond 30 days.\n"
    ).encode("utf-8")


def _make_csv_bytes(semicolon: bool = False, rows: int = 12) -> bytes:
    sep = ";" if semicolon else ","
    lines = [sep.join(["ExperimentID", "Optimizer", "LearningRate", "F1Score", "EpochTimeSec"])]
    for i in range(1, rows + 1):
        opt = "AdamW" if i % 2 == 0 else "Lion"
        f1 = f"{75.0 + (i % 15) * 0.9:.1f}"
        lines.append(sep.join([f"exp-{i:04d}", opt, "0.0003", f1, str(12 + (i % 9))]))
    payload = "\n".join(lines)
    return payload.encode("utf-8-sig" if semicolon else "cp1252")


class MultiFormatDocumentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="pp_multiformat_test_"))
        self.orig_db = database.DB_PATH
        self.orig_storage = papers_router.STORAGE_DIR
        self.orig_guest_storage = guest_router.GUEST_STORAGE_DIR

        database.DB_PATH = self.tmp_dir / "test_multiformat.db"
        papers_router.STORAGE_DIR = self.tmp_dir / "uploads"
        papers_router.STORAGE_DIR.mkdir(parents=True, exist_ok=True)
        guest_router.GUEST_STORAGE_DIR = self.tmp_dir / "guest"
        guest_router.GUEST_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
        guest_router._RATE_WINDOWS.clear()
        paper_index._CHUNK_CACHE.clear()
        database.init_db()

        self.user_a = database.get_or_create_user("uid-multiformat-a", "User A", "a@example.com")
        self.user_b = database.get_or_create_user("uid-multiformat-b", "User B", "b@example.com")
        self.active_user = self.user_a
        app.dependency_overrides[firebase_auth.get_current_user] = lambda: self.active_user
        app.dependency_overrides[firebase_auth.get_optional_current_user] = lambda: self.active_user
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        paper_index._CHUNK_CACHE.clear()
        database.DB_PATH = self.orig_db
        papers_router.STORAGE_DIR = self.orig_storage
        guest_router.GUEST_STORAGE_DIR = self.orig_guest_storage
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_all_supported_parsers_and_structure(self) -> None:
        samples = {
            "paper.pdf": (_make_pdf_bytes(), "pdf"),
            "biomed.docx": (_make_docx_bytes(), "docx"),
            "talk.pptx": (_make_pptx_bytes(), "pptx"),
            "benchmarks.xlsx": (_make_xlsx_bytes(), "xlsx"),
            "federated.md": (_make_md_bytes(), "md"),
            "membrane.txt": (_make_txt_bytes(), "txt"),
            "metrics_semi.csv": (_make_csv_bytes(semicolon=True, rows=12), "csv"),
            "metrics_large.csv": (_make_csv_bytes(semicolon=False, rows=1500), "csv"),
        }
        for name, (data, expected_type) in samples.items():
            fpath = self.tmp_dir / name
            fpath.write_bytes(data)
            ext = document_extractor.extract_document_content(fpath, name)
            self.assertEqual(ext["file_type"], expected_type)
            self.assertTrue(ext["units"])
            self.assertGreater(len(ext["original_text"]), 40)

            if expected_type == "docx":
                labels = [u["locationLabel"] for u in ext["units"]]
                self.assertTrue(any("Heading Methodology" in lbl for lbl in labels), labels)
                self.assertGreaterEqual(len(ext["tables"]), 1)
            elif expected_type == "pptx":
                labels = [u["locationLabel"] for u in ext["units"]]
                self.assertTrue(any(lbl.startswith("Slide 1") for lbl in labels), labels)
                self.assertTrue(any("medical robotics" in (u.get("notes") or "") for u in ext["units"]))
                self.assertGreaterEqual(len(ext["tables"]), 1)
            elif expected_type == "xlsx":
                self.assertEqual(ext["structured_stats"]["sheetCount"], 2)
                self.assertTrue(any("Sheet BenchmarkMetrics" in u["locationLabel"] for u in ext["units"]))
                self.assertIn("=C2+C3", ext["original_text"])
            elif expected_type == "csv":
                self.assertTrue(any("Rows" in u["locationLabel"] for u in ext["units"]))
                if "large" in name:
                    self.assertEqual(ext["structured_stats"]["rowCount"], 1500)
                    # Controlled sampling keeps extracted text bounded cleanly!
                    self.assertLess(len(ext["original_text"]), 12000)

    def test_02_doc_conversion_unavailable_and_mocked_soffice(self) -> None:
        ole2_bytes = b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1" + b"\x00" * 512
        doc_path = self.tmp_dir / "legacy.doc"
        doc_path.write_bytes(ole2_bytes)

        with patch("backend.services.document_extractor._find_soffice_executable", return_value=None):
            with self.assertRaises(document_extractor.DocumentExtractionError) as ctx:
                document_extractor.extract_document_content(doc_path, "legacy.doc")
            self.assertIn("LibreOffice", str(ctx.exception))

        # Mocked soffice converts .doc -> real .docx output safely
        real_docx = _make_docx_bytes()

        def _fake_soffice(cmd, **_kwargs):
            outdir = Path(cmd[cmd.index("--outdir") + 1])
            (outdir / "legacy.docx").write_bytes(real_docx)

            class _Res:
                returncode = 0
                stdout = ""
                stderr = ""

            return _Res()

        with (
            patch("backend.services.document_extractor._find_soffice_executable", return_value="soffice"),
            patch("backend.services.document_extractor.subprocess.run", side_effect=_fake_soffice),
        ):
            converted = document_extractor.extract_document_content(doc_path, "legacy.doc")
            self.assertEqual(converted["file_type"], "doc")
            self.assertEqual(converted["metadata"]["convertedVia"], "libreoffice_headless")
            self.assertTrue(any(u["locationType"] == "doc_heading" for u in converted["units"]))

    def test_03_security_validation_rejects_corrupted_mismatched_and_executables(self) -> None:
        bad_cases = [
            ("malware.exe", b"MZ\x90\x00binary", "application/x-msdownload"),
            ("disguised.pdf", b"MZ\x90\x00not_a_pdf", "application/pdf"),
            ("disguised.docx", _make_xlsx_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
            ("disguised.txt", _make_pdf_bytes(), "text/plain"),
            ("corrupt.xlsx", b"PK\x03\x04corrupted_zip_bytes", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            ("wrong_mime.csv", _make_csv_bytes(), "application/pdf"),
            ("bad_legacy.doc", b"%PDF-1.4 fake ole2", "application/msword"),
        ]
        files_payload = [("files", (name, data, mime)) for name, data, mime in bad_cases]
        resp = self.client.post("/api/v1/papers/upload", files=files_payload)
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertFalse(body["success"])
        self.assertEqual(len(body["papers"]), 0)
        for item in body["items"]:
            self.assertEqual(item["status"], "error", item)
            self.assertTrue(item["error"])
        # Ensure nothing persisted on disk or SQLite
        self.assertEqual(self.client.get("/api/v1/papers").json(), [])

    def test_04_multiformat_batch_upload_dedup_persistence_ownership_and_content(self) -> None:
        pptx_bytes = _make_pptx_bytes()
        batch = [
            ("paper.pdf", _make_pdf_bytes(), "application/pdf"),
            ("biomed.docx", _make_docx_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
            ("talk.pptx", pptx_bytes, "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
            ("benchmarks.xlsx", _make_xlsx_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            ("metrics.csv", _make_csv_bytes(), "text/csv"),
            ("notes.md", _make_md_bytes(), "text/markdown"),
            ("study.txt", _make_txt_bytes(), "text/plain"),
        ]
        res = self.client.post(
            "/api/v1/papers/upload?deduplicate=true",
            files=[("files", item) for item in batch],
        )
        self.assertEqual(res.status_code, 200)
        payload = res.json()
        self.assertTrue(payload["success"])
        self.assertEqual(len(payload["papers"]), 7)
        by_type = {p["fileType"]: p for p in payload["papers"]}
        self.assertEqual(set(by_type.keys()), {"pdf", "docx", "pptx", "xlsx", "csv", "md", "txt"})

        # Library persistence check (reload)
        lib = self.client.get("/api/v1/papers").json()
        self.assertEqual(len(lib), 7)

        # Download & content preview check for non-PDF formats
        docx_id = by_type["docx"]["id"]
        dl = self.client.get(f"/api/v1/papers/{docx_id}/download")
        self.assertEqual(dl.status_code, 200)
        self.assertIn("wordprocessingml", dl.headers["content-type"])

        preview = self.client.get(f"/api/v1/papers/{by_type['xlsx']['id']}/content").json()
        self.assertEqual(preview["fileType"], "xlsx")
        self.assertEqual(len(preview["tables"]), 2)
        self.assertIn("BenchmarkMetrics", preview["units"][0]["locationLabel"])

        # Duplicate detection returns existing accessible record
        dup_res = self.client.post(
            "/api/v1/papers/upload?deduplicate=true",
            files=[("files", ("talk_copy.pptx", pptx_bytes, "application/vnd.openxmlformats-officedocument.presentationml.presentation"))],
        ).json()
        self.assertEqual(dup_res["items"][0]["status"], "duplicate")
        self.assertEqual(dup_res["items"][0]["paperId"], by_type["pptx"]["id"])

        # Ownership isolation: User B cannot access, preview, or download User A's files
        self.active_user = self.user_b
        self.assertEqual(self.client.get(f"/api/v1/papers/{docx_id}/content").status_code, 404)
        self.assertEqual(self.client.get(f"/api/v1/papers/{docx_id}/download").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/v1/papers/{docx_id}").status_code, 404)

    def test_05_retrieval_mentor_citations_and_summarizer_across_formats(self) -> None:
        batch = [
            ("biomed.docx", _make_docx_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
            ("talk.pptx", _make_pptx_bytes(), "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
            ("metrics.csv", _make_csv_bytes(), "text/csv"),
        ]
        res = self.client.post("/api/v1/papers/upload", files=[("files", x) for x in batch]).json()
        papers_by_type = {p["fileType"]: p for p in res["papers"]}

        # Deterministic mock embeddings for fast hermetically sealed retrieval test
        def _fake_embed(texts):
            import numpy as np

            vecs = []
            for t in texts:
                v = np.zeros(8, dtype=np.float32)
                low = t.lower()
                if "graph" in low or "biomedical" in low or "acronym" in low:
                    v[0] = 1.0
                if "int4" in low or "quantiz" in low or "robotics" in low or "edge" in low:
                    v[1] = 1.0
                if "adamw" in low or "learningrate" in low or "f1score" in low or "csv" in low:
                    v[2] = 1.0
                if v.sum() == 0:
                    v[3] = 1.0
                v /= max(1e-6, float(np.linalg.norm(v)))
                vecs.append(v)
            return np.vstack(vecs)

        with (
            patch("backend.chat.index.embed_texts", side_effect=_fake_embed),
            patch("backend.chat.embeddings.embed_query", side_effect=lambda q: _fake_embed([q])[0]),
            patch.object(chat_llm, "is_configured", return_value=True),
            patch.object(chat_llm, "used_model", return_value="gemini-test"),
            patch.object(chat_llm, "generate_answer", return_value="Edge INT4 quantization preserves 91.2% accuracy with 63% memory savings [1]."),
        ):
            # Trigger pre-indexing manually on all 3 formats
            for ft, p in papers_by_type.items():
                papers_router._preindex_uploaded_pdf(p["id"], self.user_a["id"], database.get_owned_file_path(p["id"], self.user_a["id"]), force=True)

            chat_res = self.client.post(
                "/api/v1/chat",
                json={"message": "What quantization accuracy and robotics latency were shown in the presentation?", "paper_ids": [papers_by_type["pptx"]["id"]]},
            )
            self.assertEqual(chat_res.status_code, 200)
            chat_body = chat_res.json()
            self.assertEqual(chat_body["status"], "answered")
            self.assertTrue(chat_body["citations"])
            cit = chat_body["citations"][0]
            self.assertEqual(cit["locationType"], "pptx_slide")
            self.assertTrue(cit["locationLabel"].startswith("Slide "), cit)
            self.assertNotIn("p. ", cit["locationLabel"])

            # Verify DOCX location label uses Heading (not p.)
            with patch.object(chat_llm, "generate_answer", return_value="GraphRAG-v2 achieved 86.5% F1 at 42 ms latency [1]."):
                docx_chat = self.client.post(
                    "/api/v1/chat",
                    json={"message": "Explain the biomedical graph retrieval methodology and F1 score", "paper_ids": [papers_by_type["docx"]["id"]]},
                ).json()
                self.assertEqual(docx_chat["status"], "answered")
                dc = docx_chat["citations"][0]
                self.assertEqual(dc["locationType"], "docx_heading")
                self.assertIn("Heading", dc["locationLabel"])

        # Summarizer across CSV (tabular adaptive labels) and DOCX with Qwen mocked cleanly for fast unit test
        with (
            patch.object(llm_service, "is_model_available", return_value=True),
            patch.object(llm_service, "is_model_loaded", return_value=True),
            patch.object(llm_service, "active_model_label", return_value="Qwen2.5-0.5B-Instruct + PaperPilot LoRA"),
            patch.object(
                llm_service,
                "generate_text",
                side_effect=[
                    "OVERVIEW: This CSV dataset records 12 experimental runs comparing AdamW and Lion optimizers across 5 columns.\nFINDINGS: F1Score spans values measured with 0.0003 learning rate across runs.",
                    "OVERVIEW: The biomedical study evaluates graph-guided passage retrieval over 12,400 abstracts.\nMETHODOLOGY: The pipeline builds entity co-occurrence graphs scored by DensePassageRetriever.",
                    "FINDINGS: GraphRAG-v2 reached 86.5% F1 with 42 ms latency.\nLIMITATIONS: Graph construction depends on accurate entity recognition on rare acronyms.",
                ],
            ),
        ):
            csv_sum = self.client.post(f"/api/v1/papers/{papers_by_type['csv']['id']}/summarize").json()
            self.assertEqual(csv_sum["evidence"]["fileType"], "csv")
            self.assertIn("Schema, Columns", csv_sum["evidence"]["fieldLabels"]["dataset"])
            self.assertTrue(any("Rows" in c.get("locationLabel", "") for c in csv_sum["structured"]["paperOverview"]["citations"]))

            docx_sum = self.client.post(f"/api/v1/papers/{papers_by_type['docx']['id']}/summarize").json()
            self.assertEqual(docx_sum["evidence"]["fileType"], "docx")
            self.assertTrue(docx_sum["evidence"]["allNumbersVerified"])

    def test_06_guest_multiformat_one_file_allowance_enforcement(self) -> None:
        # Guest starts session, uploads PPTX, gets 1 free summary, then second attempt fails
        sess_res = self.client.post("/api/v1/guest/session", headers={"User-Agent": "GuestMultiFormat/1.0"})
        self.assertEqual(sess_res.status_code, 200)
        tok = sess_res.json()["guestToken"]

        # Reject corrupted PPTX without consuming allowance
        bad_up = self.client.post(
            "/api/v1/guest/upload",
            headers={"X-Guest-Token": tok, "User-Agent": "GuestMultiFormat/1.0"},
            files={"file": ("broken.pptx", b"not_a_pptx_zip", "application/vnd.openxmlformats-officedocument.presentationml.presentation")},
        )
        self.assertEqual(bad_up.status_code, 400)

        # Valid PPTX upload succeeds
        good_up = self.client.post(
            "/api/v1/guest/upload",
            headers={"X-Guest-Token": tok, "User-Agent": "GuestMultiFormat/1.0"},
            files={"file": ("talk.pptx", _make_pptx_bytes(), "application/vnd.openxmlformats-officedocument.presentationml.presentation")},
        )
        self.assertEqual(good_up.status_code, 200)
        self.assertEqual(good_up.json()["paper"]["fileType"], "pptx")

        with (
            patch.object(llm_service, "is_model_available", return_value=True),
            patch.object(llm_service, "is_model_loaded", return_value=True),
            patch.object(llm_service, "active_model_label", return_value="Qwen2.5-0.5B-Instruct + PaperPilot LoRA"),
            patch.object(
                llm_service,
                "generate_text",
                side_effect=[
                    "OVERVIEW: This presentation covers INT4 quantized vision transformers on 8 GB edge GPUs.\nMETHODOLOGY: Calibration evaluates quantized models under a 15 ms latency constraint.",
                    "FINDINGS: INT4 calibration preserves 91.2% accuracy with 63% memory savings.",
                ],
            ),
        ):
            sum_res = self.client.post("/api/v1/guest/summarize", headers={"X-Guest-Token": tok, "User-Agent": "GuestMultiFormat/1.0"})
            self.assertEqual(sum_res.status_code, 200)
            s_body = sum_res.json()
            self.assertTrue(s_body["allowanceConsumed"])
            self.assertEqual(s_body["summary"]["fileType"], "pptx")

        # Second summary attempt blocked with 403
        again = self.client.post("/api/v1/guest/summarize", headers={"X-Guest-Token": tok, "User-Agent": "GuestMultiFormat/1.0"})
        self.assertEqual(again.status_code, 403)


if __name__ == "__main__":
    unittest.main()
