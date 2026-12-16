# PaperPilot Real-World Testing & Validation Report

## 1. Curated RAG Research Collection

**Folder Location:** `C:\Users\Anshuman singh\Downloads\PaperPilot_RAG_Research_Collection\`  
*(Kept separate from `PaperPilot_Test_Papers\`; includes `PDFs/`, `Metadata/`, `README.md`, and `paper_catalog.csv`)*  
**Domain:** Retrieval-Augmented Generation (RAG), Information Retrieval, and LLM-based Question Answering  
**Total Verified Papers:** **19/19 PDFs** (verified readable with selectable text via PyMuPDF)

| # | Title | Year | Venue | Status | arXiv ID | DOI | Subtopic | Pages | File |
|---:|---|---:|---|---|---|---|---|---:|---|
| 01 | Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks | 2020 | NeurIPS 2020 | peer-reviewed | `2005.11401` | `N/A` | Foundational RAG Architectures | 19 | `paper_01_2005_11401.pdf` |
| 02 | Dense Passage Retrieval for Open-Domain Question Answering | 2020 | EMNLP 2020 | peer-reviewed | `2004.04906` | `10.18653/v1/2020.emnlp-main.550` | Dense & Sparse Retrieval | 13 | `paper_02_2004_04906.pdf` |
| 03 | ColBERT: Efficient and Effective Passage Search via Contextualized Late Interaction over BERT | 2020 | SIGIR 2020 | peer-reviewed | `2004.12832` | `N/A` | Late Interaction Retrieval | 10 | `paper_03_2004_12832.pdf` |
| 04 | REALM: Retrieval-Augmented Language Model Pre-Training | 2020 | ICML 2020 | peer-reviewed | `2002.08909` | `N/A` | Foundational Retrieval Pretraining | 12 | `paper_04_2002_08909.pdf` |
| 05 | Leveraging Passage Retrieval with Generative Models for Open Domain Question Answering (FiD) | 2021 | EACL 2021 | peer-reviewed | `2007.01282` | `10.18653/v1/2021.eacl-main.74` | Fusion-in-Decoder RAG | 6 | `paper_05_2007_01282.pdf` |
| 06 | BEIR: A Heterogenous Benchmark for Zero-shot Evaluation of Information Retrieval Models | 2021 | NeurIPS 2021 Datasets & Benchmarks | peer-reviewed | `2104.08663` | `N/A` | RAG/IR Evaluation | 24 | `paper_06_2104_08663.pdf` |
| 07 | SPLADE: Sparse Lexical and Expansion Model for First Stage Ranking | 2021 | SIGIR 2021 | peer-reviewed | `2107.05720` | `10.1145/3404835.3463098` | Hybrid & Sparse Neural Retrieval | 5 | `paper_07_2107_05720.pdf` |
| 08 | Improving language models by retrieving from trillions of tokens (RETRO) | 2022 | ICML 2022 | peer-reviewed | `2112.04426` | `N/A` | Long-Context Retrieval | 43 | `paper_08_2112_04426.pdf` |
| 09 | Unsupervised Dense Information Retrieval with Contrastive Learning (Contriever) | 2022 | TMLR 2022 | peer-reviewed | `2112.09118` | `N/A` | Embedding Models & Semantic Search | 21 | `paper_09_2112_09118.pdf` |
| 10 | Precise Zero-Shot Dense Retrieval without Relevance Labels (HyDE) | 2023 | ACL 2023 | peer-reviewed | `2212.10496` | `10.18653/v1/2023.acl-long.99` | Query Expansion / Rewriting | 11 | `paper_10_2212_10496.pdf` |
| 11 | Interleaving Retrieval with Chain-of-Thought Reasoning for Knowledge-Intensive Multi-Step Questions (IRCoT) | 2023 | ACL 2023 | peer-reviewed | `2212.10509` | `10.18653/v1/2023.acl-long.557` | Multi-Hop Question Answering | 22 | `paper_11_2212_10509.pdf` |
| 12 | Query Rewriting for Retrieval-Augmented Large Language Models | 2023 | EMNLP 2023 | peer-reviewed | `2305.14283` | `N/A` | Query Rewriting | 13 | `paper_12_2305_14283.pdf` |
| 13 | Lost in the Middle: How Language Models Use Long Contexts | 2024 | TACL 2024 | peer-reviewed | `2307.03172` | `10.1162/tacl_a_00638` | Reranking & Long-Context Ordering | 18 | `paper_13_2307_03172.pdf` |
| 14 | Benchmarking Large Language Models in Retrieval-Augmented Generation | 2024 | AAAI 2024 | peer-reviewed | `2309.01431` | `10.1609/aaai.v38i16.29728` | RAG Evaluation & Benchmarking | 9 | `paper_14_2309_01431.pdf` |
| 15 | Self-RAG: Learning to Retrieve, Generate, and Critique through Self-Reflection | 2024 | ICLR 2024 | peer-reviewed | `2310.11511` | `N/A` | Advanced RAG & Hallucination Reduction | 30 | `paper_15_2310_11511.pdf` |
| 16 | Retrieval-Augmented Generation for Large Language Models: A Survey | 2023 | AIxSET / arXiv | preprint | `2312.10997` | `10.1109/aixset62544.2024.00030` | Limitations & Future Directions | 21 | `paper_16_2312_10997.pdf` |
| 17 | Corrective Retrieval Augmented Generation (CRAG) | 2024 | arXiv Preprint | preprint | `2401.15884` | `10.2139/ssrn.5267341` | Hallucination Reduction & Grounding | 16 | `paper_17_2401_15884.pdf` |
| 18 | RAPTOR: Recursive Abstractive Processing for Tree-Organized Retrieval | 2024 | ICLR 2024 | peer-reviewed | `2401.18059` | `N/A` | Long-Context Hierarchical Retrieval | 23 | `paper_18_2401_18059.pdf` |
| 19 | From Local to Global: A Graph RAG Approach to Query-Focused Summarization | 2024 | arXiv Preprint | preprint | `2404.16130` | `N/A` | Graph-Based RAG | 26 | `paper_19_2404_16130.pdf` |

---

## 2. Functional & Quality Verification on Curated RAG Collection

Tested end-to-end in `rag_collection_e2e.py` (→ `rag_collection_e2e_results.json`) with isolated SQLite + storage:

### A. Research Library, Ownership & Persistence
- Uploaded all `19` curated RAG PDFs (`65.22s`); `19/19` persisted in SQLite with status `Indexed` after MiniLM embedding.
- Re-uploading `paper_01` detected duplicate by SHA-256 and returned the accessible existing paper ID cleanly.
- Cross-user ownership checks enforced: isolated user `Bob` saw `0` papers and received HTTP `404` when requesting `Alice`'s paper ID.

### B. Multi-Format Upload & Extraction (`test_multiformat_documents.py` + prior `real_world_e2e_results.json`)
- Verified `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.csv`, `.md`, and `.txt` upload, format signature validation, structural extraction, download, MiniLM retrieval, and authentic format citations (`p. 1`, `Heading ...`, `Slide ...`, `Sheet ...`).
- `.doc` returns an explicit conversion message requiring LibreOffice headless (`soffice`); mocked `soffice` path verified cleanly in `test_multiformat_documents.py`.

### C. Qwen2.5-0.5B-Instruct + PaperPilot LoRA Workflows
1. **Individual Summaries (`paper_01`, `paper_02`, `paper_03`, `paper_13`):**
   - Generated grounded overviews & methodologies (parametric/non-parametric memory for RAG `paper_01`, dual question/passage encoders for DPR `paper_02`, late-interaction layer for ColBERT `paper_03`, 30+ model context evaluation for Lost in the Middle `paper_13`).
   - `allNumbersVerified: true` on `3/4`; `paper_13` triggered `allNumbersVerified: false` on a small-model numeric phrase mismatch.
2. **Multi-Paper Literature Review (`5` RAG papers — `RAG`, `DPR`, `ColBERT`, `Lost in the Middle`, `Self-RAG`):**
   - Research Question: *"How have retrieval architectures, embedding strategies and reranking methods evolved to improve factual accuracy and retrieval quality in Retrieval-Augmented Generation systems?"*
   - Completed all **`13` structured sections** (plus Bibliography Section `14`) in **`43.20s`** (`1,651 → 195` Qwen tokens, **`allCitationsValid: true`**, `citedIndices: [1, 2, 3, 4, 5]`).
   - Cross-paper prose synthesized retrieval evolution, dense bi-encoder vs late-interaction architectures, Wikipedia vs multi-dataset protocols, and documented limitations (`contradictions` flagged `5` differing dataset profiles preventing blind numeric comparisons).
   - *Small-model observations:* Numeric verifier flagged `["7B", "13B", "4K"]` (`allNumbersVerified: false`) and Qwen occasionally shortened/altered an acronym (`DARG`) or emitted an extraction math marker (`@math`) inside gap synthesis; PaperPilot surfaced notices accurately rather than hiding them.
3. **Multi-Paper Comparison (`5` RAG papers):**
   - Completed **`14` dimensions** in **`13.874s`**; deterministic top ranked paper: *Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks* (`93.6`) with explicit dataset comparability warning across `5` distinct dataset profiles.
4. **Research Gaps (`Qwen2.5 + LoRA`):**
   - Completed in **`16.629s`** (`1` documented limitation, `4` inferred gaps grounded across the uploaded library).
5. **Research Mentor (`gemini-3.5-flash-lite` + MiniLM):**
   - Answered cross-paper Self-RAG vs DPR & Lost-in-the-Middle question in **`4.486s`** with `4` grounded PDF page citations (`p. 1`, `p. 2`, `pp. 8-9` of Self-RAG; `p. 3` of Lost in the Middle).

### D. Document-Only A4 PDF Export & Job Reliability
- `POST /api/v1/studio/export/pdf` generated an **`8`-page A4 PDF** (`418,133` bytes, `595.0 × 842.0 pt`, valid `%PDF-` signature) from the 5-paper RAG review containing title, research question, all 13 headings (note PyMuPDF extracts `fi` ligature in `"11. Identiﬁed Research Gaps"`), Tables/References, clickable URI links, and `Page 1 of 8` footers — with **zero** web UI chrome (`noUiChromeLeak: true`).
- `POST /api/v1/studio/export/docx` generated a valid `44,259`-byte Word document (`PK` signature).
- Background cancellation (`rev-cancel-test` → `cancelled`), stale-job timeout recovery, startup crash recovery, and resilient frontend polling verified cleanly.

---

## 3. Automated Test & Build Results

| Check | Scope / Timing | Result |
|---|---|---|
| `pytest backend/tests/test_paperpilot_2.py -v` | PDF export, stale recovery, startup recovery, telemetry, workflows | **12 passed** (`22.31s`) |
| `pytest backend/tests/test_qwen_architecture.py -v` | Unmocked Qwen2.5+LoRA dual-model E2E (`HF_HUB_OFFLINE=1`) | **4 passed** (in prior full 107-passed run; unmocked E2E) |
| `pytest backend/tests/ --ignore=backend/tests/test_qwen_architecture.py -v` | Post-final-edit backend regression suite | **103 passed, 2 skipped** (`35.09s`) |
| `unittest` across 8 root modules (`test_chat`..`test_summarizer`) | Auth, config, embeddings, Gemini integration, PDF view, upload, ownership | **114 run: 113 passed, 1 skipped** (`52.70s`; T5 test skipped without legacy model dir) |
| `npm run lint` (`oxlint`) | Frontend TypeScript/React + workspace scripts | **0 errors**, `128` pre-existing warnings (`263 ms`) |
| `npm run build` (`tsc -b && vite build`) | Production bundle & TypeScript check | **PASS** (`2.52s`) |

---

## 4. Remaining Limitations

1. **Legacy `.doc` Binary Conversion Blocked on Host:** Requires LibreOffice (`soffice`) on `PATH`, absent on this Windows workstation (mocked conversion tested cleanly).
2. **0.5B Model Generation Imperfections:** `Qwen2.5-0.5B-Instruct + LoRA` can still emit occasional small-model artifacts (e.g., `"DARG"`, `"@math"` in gap text, or unverified `7B/13B/4K` scale labels); PaperPilot's verification layer explicitly flags unverified claims and numbers.
3. **Live Server Verification:** Live `uvicorn` server restarted cleanly after final edits so all HTTP requests serve the latest code (`http://127.0.0.1:8000/api/health` → `200`).
