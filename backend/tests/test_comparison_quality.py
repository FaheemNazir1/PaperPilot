"""
Regression tests for PaperPilot Multi-Paper Comparative Analysis quality fixes:
  1. Ambiguous objective gating ('Best paper?' without criteria -> no arbitrary ranking)
  2. Transparent weighted ranking with criteria + documented 'Overall research contribution' weights
  3. Independent paper-specific evidence profiles even without prior /summarize calls
  4. Zero duplicated generic Strengths or fake 'model overfitting' gap hallucinations
  5. Accurate bibliographic metadata extraction (authors, real year, venue, DOI/arXiv; never upload year)
  6. Heterogeneous vs homogeneous domain comparability detection
  7. 4-part Research Gap Analysis separation (author limitations, future work, contradictions, hypotheses)
  8. Landscape A4 PDF export for readable multi-column comparison matrices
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
from backend.services import export_service, llm_service, paper_profiler, review_engine, section_detector


def _make_pdf(title: str, pages_text: list[str], author: str = "", creation_date: str = "") -> bytes:
    doc = pymupdf.open()
    for text in pages_text:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(50, 50, 545, 790), text, fontsize=10)
    meta = {"title": title}
    if author:
        meta["author"] = author
    if creation_date:
        meta["creationDate"] = creation_date
    doc.set_metadata(meta)
    data = doc.tobytes()
    doc.close()
    return data


_SYNTH_PAPERS = [
    (
        "phi3.pdf",
        "Phi-3 Technical Report: A Highly Capable Language Model Locally on Your Phone",
        "Microsoft",
        "D:20240904000000Z",
        [
            "arXiv:2404.14219v3 [cs.CL] 30 Aug 2024\nPhi-3 Technical Report: A Highly Capable Language Model Locally on Your Phone\nMicrosoft\nAbstract\nWe introduce phi-3-mini, a 3.8 billion parameter language model trained on 3.3 trillion tokens to achieve 69% accuracy on MMLU and 8.38 on MT-bench. Our goal is to deploy compact high-reasoning SLMs locally on mobile hardware.",
            "Methodology & Training Procedure\nWe combine heavily filtered web corpora with synthetic data and apply two-stage pre-training plus supervised fine-tuning (SFT) and DPO alignment across Transformer decoder-only layers.\nResults & Limitations\nOn GSM8K it reaches 82.5% accuracy while fitting in 4-bit quantized phone memory; however, multilingual knowledge outside English remains constrained by the 3.8B parameter capacity.",
        ],
    ),
    (
        "instructgpt.pdf",
        "Training language models to follow instructions with human feedback",
        "",
        "D:20220307000000Z",
        [
            "arXiv:2203.02155v1 [cs.CL] 4 Mar 2022\nTraining language models to follow instructions with human feedback\nLong Ouyang∗, Jeff Wu∗, Xu Jiang∗, Diogo Almeida∗, Carroll L. Wainwright∗, Amanda Askell\nPeter Welinder, Christiano Paul\nOpenAI\nAbstract\nWe align language models with user intent using reinforcement learning from human feedback (RLHF) and PPO on GPT-3 baselines.",
            "Methodology & Experimental Setup\nWe collect 13k human labeler demonstrations for supervised fine-tuning, train a reward model on 33k prompt comparison pairs, and optimize with PPO.\nResults & Limitations\n1.3B InstructGPT outputs are preferred over 175B GPT-3 outputs 85% of the time in human evaluations. As a limitation, models still generate toxic or biased text when explicitly prompted and reflect English-speaking labeler biases.",
        ],
    ),
    (
        "deepseekmath.pdf",
        "DeepSeekMath: Pushing the Limits of Mathematical Reasoning in Open Language Models",
        "",
        "D:20240430000000Z",
        [
            "arXiv:2402.03300v3 [cs.CL] 27 Apr 2024\nDeepSeekMath: Pushing the Limits of Mathematical Reasoning in Open Language Models\nZhihong Shao1,2∗†, Peiyi Wang1,3∗†, Qihao Zhu1∗, Runxin Xu1, Junxiao Song1, Xiao Bi1\n1DeepSeek-AI, 2Tsinghua University\nAbstract\nWe introduce DeepSeekMath 7B, pretrained on 120B math-related CommonCrawl tokens and optimized with Group Relative Policy Optimization (GRPO).",
            "Methodology & Results\nGRPO eliminates the critic value model required in PPO to cut memory cost while improving mathematical reasoning. DeepSeekMath 7B scores 51.7% on the competition-level MATH benchmark and 88.2% on GSM8K without external tools. Limitations include difficulty with formal theorem proving in Lean compared to larger proprietary models; future work will explore verifier-guided self-improvement.",
        ],
    ),
    (
        "pagedattention.pdf",
        "Efficient Memory Management for Large Language Model Serving with PagedAttention",
        "",
        "D:20230913000000Z",
        [
            "arXiv:2309.06180v1 [cs.LG] 12 Sep 2023\nPublished in SOSP 2023\nEfficient Memory Management for Large Language Model Serving with PagedAttention\nWoosuk Kwon1,∗ Zhuohan Li1,2 Siyuan Zhuang1,∗ Ying Sheng1\nAbstract\nHigh-throughput LLM serving is bottlenecked by dynamic KV cache memory fragmentation wasting 60%-80% of GPU memory. We propose PagedAttention, inspired by OS virtual memory paging, partitioning KV caches into non-contiguous fixed-size blocks inside vLLM.",
            "Experimental Setup & Results\nEvaluated on ShareGPT and Alpaca serving traces using LLaMA-13B on NVIDIA A100 40GB GPUs against FasterTransformer and Orca baselines, vLLM achieves 2-4x higher request throughput with near-zero KV waste. As a limitation, PagedAttention optimizes inference serving memory management and assumes block-table lookup overhead remains small for long shared prefixes.",
        ],
    ),
    (
        "lora.pdf",
        "LoRA: Low-Rank Adaptation of Large Language Models",
        "Edward Hu; Yelong Shen; Phillip Wallis",
        "D:20211019000000Z",
        [
            "arXiv:2106.09685v2 [cs.CL] 16 Oct 2021\nPublished as a conference paper at ICLR 2022\nLoRA: Low-Rank Adaptation of Large Language Models\nEdward J. Hu∗, Yelong Shen∗, Phillip Wallis, Zeyuan Allen-Zhu, Yuanzhi Li\nAbstract\nFull fine-tuning of GPT-3 175B is prohibitively expensive. We propose Low-Rank Adaptation (LoRA), freezing pretrained weights and injecting trainable rank-decomposition matrices r=4 into Transformer attention layers.",
            "Experiments & Limitations\nLoRA reduces trainable parameters by 10,000x and GPU memory by 3x compared to full fine-tuning on GLUE MNLI, E2E NLG, and WikiSQL with zero inference latency after merging weights. As future work, the authors highlight combining LoRA with orthogonal adaptation methods and studying rank selection dynamically across tasks.",
        ],
    ),
]


class TestComparisonQualityFixes(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pp-cmp-qual-"))
        self._orig_db = database.DB_PATH
        self._orig_storage = papers_router.STORAGE_DIR
        database.DB_PATH = self.tmp / "cmp.db"
        papers_router.STORAGE_DIR = self.tmp / "uploads"
        papers_router.STORAGE_DIR.mkdir()
        database.init_db()
        self.user = database.get_or_create_user("uid-cmp-reg", "Researcher", "res@paperpilot.test")
        self.client = TestClient(app)
        app.dependency_overrides[get_current_user] = lambda: self.user
        app.dependency_overrides[get_optional_current_user] = lambda: self.user

    def tearDown(self):
        app.dependency_overrides.clear()
        database.DB_PATH = self._orig_db
        papers_router.STORAGE_DIR = self._orig_storage
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _upload_five_regression_papers(self) -> list[dict]:
        files = []
        for fname, title, author, cdate, pages in _SYNTH_PAPERS:
            files.append(("files", (fname, _make_pdf(title, pages, author=author, creation_date=cdate), "application/pdf")))
        res = self.client.post("/api/v1/papers/upload", files=files)
        self.assertEqual(res.status_code, 200, res.text)
        uploaded = res.json()["papers"]
        self.assertEqual(len(uploaded), 5)
        return uploaded

    def test_bibliographic_metadata_and_no_upload_year(self):
        uploaded = self._upload_five_regression_papers()
        by_name = {p["originalFilename"]: p for p in uploaded}

        self.assertEqual(by_name["phi3.pdf"]["year"], 2024)
        self.assertIn("Microsoft", by_name["phi3.pdf"]["authors"])

        self.assertEqual(by_name["instructgpt.pdf"]["year"], 2022)
        for auth in by_name["instructgpt.pdf"]["authors"]:
            self.assertNotIn("AskellPeter", auth)
            self.assertNotEqual(auth.lower(), "openai")

        self.assertEqual(by_name["deepseekmath.pdf"]["year"], 2024)
        self.assertIn("Zhihong Shao", by_name["deepseekmath.pdf"]["authors"])
        for auth in by_name["deepseekmath.pdf"]["authors"]:
            self.assertFalse(auth.endswith(","))

        self.assertEqual(by_name["pagedattention.pdf"]["year"], 2023)
        self.assertTrue(any("Woosuk Kwon" in a for a in by_name["pagedattention.pdf"]["authors"]))

        self.assertIn(by_name["lora.pdf"]["year"], (2021, 2022))
        self.assertNotIn("Anonymous Researcher(s)", by_name["lora.pdf"]["authors"])
        self.assertIn("ICLR", by_name["lora.pdf"]["venue"])

    def test_author_cleaning_handles_glued_superscripts_and_hyphens(self):
        title, authors = section_detector.detect_title_and_authors(
            [],
            meta_title="DeepSeekMath Technical Report:A Compact LAN- GUAGE Model",
            page_1_text=(
                "arXiv:2402.03300v3 [cs.CL] 27 Apr 2024\n"
                "DeepSeekMath Technical Report: A Compact Language Model\n"
                "Zhihong Shao1,2∗†, Peiyi Wang1,3∗†, Qihao Zhu1∗\n"
                "Abstract\nWe study math."
            ),
        )
        self.assertIn("Report: A", title)
        self.assertIn("LANGUAGE", title)
        self.assertEqual(authors, ["Zhihong Shao", "Peiyi Wang", "Qihao Zhu"])

    def test_ambiguous_best_paper_withholds_ranking_and_requires_criteria(self):
        uploaded = self._upload_five_regression_papers()
        pids = [p["id"] for p in uploaded]

        # Even if Qwen emits a generic overfitting hallucination, it must be blocked cleanly!
        fake_qwen_out = (
            "STRENGTHS: [1] reaches 69% MMLU, [2] uses RLHF, [3] scores 51.7% on MATH, [4] improves vLLM throughput 2-4x, and [5] applies LoRA.\n"
            "GAPS: All models suffer from model overfitting on small datasets and limited evaluations."
        )
        with (
            patch.object(llm_service, "is_model_available", return_value=True),
            patch.object(llm_service, "generate_text", return_value=fake_qwen_out),
            patch.object(review_engine.paper_index, "ensure_papers_indexed_batch", return_value={}),
            patch.object(review_engine.paper_index, "search", return_value=[]),
        ):
            job_res = self.client.post(
                "/api/v1/studio/comparisons",
                json={"paper_ids": pids, "objective": "Best paper?", "criteria": []},
            )
        self.assertEqual(job_res.status_code, 200, job_res.text)
        job = self.client.get(f"/api/v1/studio/comparisons/{job_res.json()['id']}").json()
        self.assertEqual(job["status"], "completed", job)
        res = job["result"]

        # 1. Ranking withheld on vague 'Best paper?' with empty criteria
        ranking = res["ranking"]
        self.assertFalse(ranking["sufficientEvidence"])
        self.assertTrue(ranking["rankingSkipped"])
        self.assertTrue(ranking["clarificationRequired"])
        self.assertEqual(ranking["rankedPapers"], [])
        self.assertIn("Overall research contribution", ranking["suggestedCriteria"])

        # 2. All 5 unsummarized papers still get concrete, distinct, page-cited matrix cells
        matrix = {row["key"]: row["values"] for row in res["comparisonMatrix"]}
        self.assertEqual(len(matrix), 14)
        for pid in pids:
            self.assertNotIn("Not clearly specified in the uploaded document", matrix["researchObjective"][pid])
            self.assertNotIn("Not clearly specified in the uploaded document", matrix["methodology"][pid])

        # Strengths are NEVER duplicated verbatim across papers
        strengths_vals = [matrix["strengths"][pid] for pid in pids]
        self.assertEqual(len(set(strengths_vals)), 5, strengths_vals)

        # 3. Heterogeneous comparability detected + LoRA vs PagedAttention distinction noted
        comp = res["comparability"]
        self.assertEqual(comp["heterogeneityLevel"], "heterogeneous")
        self.assertTrue(comp["heterogeneityWarning"])
        joined_notes = " ".join(comp["pairwiseNotes"]).lower()
        self.assertIn("lora", joined_notes)
        self.assertIn("pagedattention", joined_notes)

        # 4. Anti-hallucination guard blocked 'model overfitting' and separated 4 gap parts
        gaps = res["researchGapAnalysis"]
        self.assertTrue(len(gaps["authorReportedLimitations"]) >= 3)
        self.assertTrue(len(gaps["explicitFutureWork"]) >= 1)
        self.assertTrue(len(gaps["crossPaperContradictions"]) >= 1)
        inferred_blob = " ".join(item["limitation"].lower() for item in gaps["inferredHypotheses"])
        self.assertNotIn("overfitting", inferred_blob)

    def test_explicit_overall_criteria_produces_transparent_weighted_ranking_and_landscape_pdf(self):
        uploaded = self._upload_five_regression_papers()
        pids = [p["id"] for p in uploaded]

        with (
            patch.object(llm_service, "is_model_available", return_value=True),
            patch.object(
                llm_service,
                "generate_text",
                return_value=(
                    "STRENGTHS: [1] focuses on 3.8B local inference, [2] introduces RLHF alignment, [3] advances MATH reasoning via GRPO, [4] eliminates KV waste via vLLM, and [5] freezes base weights with LoRA.\n"
                    "GAPS: Cross-paper evaluations in [1]..[5] span distinct model scales and task benchmarks."
                ),
            ),
            patch.object(review_engine.paper_index, "ensure_papers_indexed_batch", return_value={}),
            patch.object(review_engine.paper_index, "search", return_value=[]),
        ):
            job_res = self.client.post(
                "/api/v1/studio/comparisons",
                json={
                    "paper_ids": pids,
                    "objective": "Best paper?",
                    "criteria": ["Overall research contribution"],
                },
            )
        self.assertEqual(job_res.status_code, 200, job_res.text)
        res = self.client.get(f"/api/v1/studio/comparisons/{job_res.json()['id']}").json()["result"]

        ranking = res["ranking"]
        self.assertTrue(ranking["sufficientEvidence"])
        self.assertFalse(ranking["clarificationRequired"])
        self.assertEqual(len(ranking["rankedPapers"]), 5)
        self.assertAlmostEqual(sum(c["weight"] for c in ranking["criteriaWeights"]), 100.0, places=1)
        for rp in ranking["rankedPapers"]:
            self.assertEqual(len(rp["breakdown"]), 6)
            self.assertIn("= " + str(rp["overallScore"]), rp["formulaSummary"])

        # Export Landscape A4 PDF & verify page orientation + content
        headers = ["Criteria"] + [f"[{p['refIndex']}] {p['title']}" for p in res["papers"]]
        rows = [[row["label"]] + [row["values"][p["paperId"]] for p in res["papers"]] for row in res["comparisonMatrix"]]
        pdf_bytes = export_service.build_pdf_bytes({
            "kind": "comparative_analysis",
            "title": "Comparative Research Analysis",
            "subtitle": f"Objective: {res['objective']}",
            "topic": res["objective"],
            "selectedPapers": [f"[{p['refIndex']}] {p['title']}" for p in res["papers"]],
            "sections": [{"title": "Methodology Rubric", "content": ranking["scoringMethodology"]}],
            "table": {"headers": headers, "rows": rows},
            "references": [r["text"] for r in res["references"]],
        })
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        try:
            self.assertGreater(len(doc), 0)
            self.assertGreater(doc[0].rect.width, doc[0].rect.height)  # Landscape A4!
            full_pdf_text = "\n".join(pg.get_text("text") for pg in doc)
            self.assertIn("Comparison Matrix", full_pdf_text)
            self.assertIn("MMLU", full_pdf_text)
            self.assertIn("PagedAttention", full_pdf_text)
        finally:
            doc.close()

    def test_homogeneous_papers_no_heterogeneous_warning(self):
        p1 = {
            "id": "r1",
            "title": "Dense Passage Retrieval for RAG",
            "filename": "dpr_2023.pdf",
            "original_text": "--- Page 1 ---\nPublished at EMNLP 2023\nDense Passage Retrieval for Retrieval-Augmented Generation\nWe train dual encoders on NaturalQuestions and TriviaQA datasets to improve RAG recall.",
        }
        p2 = {
            "id": "r2",
            "title": "Adaptive Chunking in RAG Systems",
            "filename": "chunk_rag_2024.pdf",
            "original_text": "--- Page 1 ---\nPublished at ACL 2024\nAdaptive Chunking for Retrieval-Augmented Generation\nWe evaluate semantic chunking for RAG pipelines on NaturalQuestions using F1 and recall@k.",
        }
        profs = [
            paper_profiler.build_paper_evidence_profile(p1, ref_number=1),
            paper_profiler.build_paper_evidence_profile(p2, ref_number=2),
        ]
        comp = paper_profiler.analyze_domain_comparability(profs, "Compare RAG retrieval recall")
        self.assertEqual(comp["heterogeneityLevel"], "homogeneous")
        self.assertEqual(comp["heterogeneityWarning"], "")
