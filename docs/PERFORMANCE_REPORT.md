# PaperPilot Performance Optimization & Benchmark Report

## 1. Hardware & Software Environment

Measured on the local Windows workstation across both the 3-paper baseline/optimized comparison (`baseline_before.json` → `baseline_after.json`) and the 19-paper curated RAG Research Collection E2E benchmark (`rag_collection_e2e_results.json`):

| Component | Specification / Version |
|---|---|
| Operating System | `Windows-11-10.0.26300-SP0` |
| CPU | `AMD64 Family 25 Model 124 Stepping 0, AuthenticAMD` (`6` physical cores, `12` logical cores) |
| System RAM | `15.26 GB` |
| GPU / Accelerator | None (`cuda: False`; CPU FP32 inference) |
| Python | `3.14.11` (`.venv`) |
| ML Stack | `torch 2.15.0+cpu` (`6` threads, `interop=1`), `transformers 5.27.1`, `peft 0.22.0`, `sentence-transformers 6.3.0` |
| Primary Generation Model | `Qwen/Qwen2.5-0.5B-Instruct` + `backend/models/paperpilot_lora/` (merged into base on CPU, loaded once per process) |
| Retrieval / Embeddings Model | `sentence-transformers/all-MiniLM-L6-v2` |
| Research Mentor Model | Google Gemini Flash (`gemini-3.5-flash-lite`) via `google-genai` |
| PDF Export Renderer | `pymupdf` (`Story` + `DocumentWriter`, A4 HTML/CSS pagination + running footers & links) |
| Frontend Toolchain | `Node.js v26.15.0`, `npm 11.21.3`, Vite `8.3.0` |

---

## 2. Optimizations Implemented

- **CPU PyTorch Thread Tuning** ([`backend/services/llm_service.py`](file:///c:/Users/Anshuman%20singh/Desktop/Faheem%20Project/PaperPilot/backend/services/llm_service.py)): Tuned intra-op threads to physical cores (`min(6, physical_cores)`, `interop=1`), merged LoRA weights once on CPU, and bound `generation_context` (`StoppingCriteria`, cooperative `_infer_lock` acquisition, stage timeout, 8-token SQLite heartbeats, and token-level telemetry).
- **Single-Pass Extraction & Batched Retrieval** ([`backend/routers/papers.py`](file:///c:/Users/Anshuman%20singh/Desktop/Faheem%20Project/PaperPilot/backend/routers/papers.py), [`backend/chat/index.py`](file:///c:/Users/Anshuman%20singh/Desktop/Faheem%20Project/PaperPilot/backend/chat/index.py), [`backend/routers/chat.py`](file:///c:/Users/Anshuman%20singh/Desktop/Faheem%20Project/PaperPilot/backend/routers/chat.py)): Passed extracted document objects directly into MiniLM pre-indexing and batched SQLite index signature queries via `ensure_papers_indexed_batch`.
- **Extractive Summarizer Distillation + Paired KV-Cache Synthesis** ([`backend/services/hierarchical_summarizer.py`](file:///c:/Users/Anshuman%20singh/Desktop/Faheem%20Project/PaperPilot/backend/services/hierarchical_summarizer.py), [`backend/services/review_engine.py`](file:///c:/Users/Anshuman%20singh/Desktop/Faheem%20Project/PaperPilot/backend/services/review_engine.py)): Replaced multi-call LLM map distillation with sub-5 ms Python extractive signal selection while keeping Qwen2.5 + LoRA KV-cached paired generation across `METHODOLOGY + COMPARATIVE` and `FINDINGS + GAPS` for richer 13-section reviews.
- **On-Demand Frontend Chunk Splitting & Resilient Polling** ([`src/components/papers/PaperDetailsModal.tsx`](file:///c:/Users/Anshuman%20singh/Desktop/Faheem%20Project/PaperPilot/src/components/papers/PaperDetailsModal.tsx), [`src/hooks/useStudioJobPolling.ts`](file:///c:/Users/Anshuman%20singh/Desktop/Faheem%20Project/PaperPilot/src/hooks/useStudioJobPolling.ts)): Lazy-loaded `PdfViewer` (`434.12 kB`) and `DocumentContentPreview` (`5.75 kB`), and eliminated silent polling stops on transient errors or hidden tabs.

---

## 3. 3-Paper Identical BEFORE vs AFTER Benchmark

Tested on `2004.04906` (13 pp), `2005.11401` (19 pp), and `2401.15884` (16 pp) (`48` pages total, `141` chunks):

| Workload / Metric | BEFORE | AFTER | Change |
|---|---:|---:|---:|
| PDF Extraction (3 papers, 48 pp) | `0.377s` | `0.376s` | `-0.3%` |
| MiniLM Embedding + Pre-index (141 chunks) | `0.828s` | **`0.601s`** | **`-27.4%`** |
| Upload-to-Library-Ready Total (3 PDFs) | `6.113s` | **`5.345s`** | **`-12.6%`** |
| Individual Summary (`2004.04906`, Qwen+LoRA) | `64.552s` | **`30.258s`** | **`-53.1%` (`2.13×`)** |
| General Literature Review (3 papers, prior 12-sec) | `56.356s` | **`20.661s`** | **`-63.3%` (`2.73×`)** |
| Comparative Analysis (3 papers, 14 dims) | `29.187s` | **`10.907s`** | **`-62.6%` (`2.68×`)** |
| Research Gaps Synthesis (Qwen+LoRA) | `9.707s` | `13.982s` | `+44.0%` (eliminated early truncation + hallucinations) |
| Research Mentor Streaming (`gemini-3.5-flash-lite`) | `6970.7 ms` | **`3373.6 ms`** | **`-51.6%`** (`20.38 ms` retrieval, `2214.5 ms` TTFT) |
| Peak Process RSS | `2850.3 MB` | **`2759.5 MB`** | **`-90.8 MB`** |
| `PapersPage` Initial JS Chunk (`vite build`) | `467.67 kB` (`138.63 kB` gz) | **`29.14 kB`** (`7.84 kB` gz) | **`-93.8%`** |

---

## 4. Expanded 14-Section Review, 1-Paper Live Check & 19-Paper RAG Collection Timings

### A. Single-Paper Instrumented Verification (`paper-afff9e2b` — *PagedAttention*, `topic=""`)
- **Total Wall Time:** **`18.215s`** (`totalMs: 18120.21 ms` inside job)
- Stage breakdown: `modelCheckMs: 8.43 ms` | `paperRetrievalMs: 56.06 ms` | `contextPrepMs: 8.80 ms` | **`qwenInferenceMs: 18003.65 ms`** (`durationMs: 17982.45 ms`, **`362` input → `86` output tokens**, **`4.78 tok/s`**) | `outputParseMs: 0.14 ms` | `citationVerificationMs: 18.43 ms` | `dbPersistenceMs: 6.21 ms`.

### B. 19-Paper Curated RAG Collection E2E (`rag_collection_e2e.py`)

| Stage / Operation | Measured Performance | Token / Quality Details |
|---|---:|---|
| Upload & MiniLM Index (`19` RAG PDFs) | **`65.220s`** | `19/19` `Indexed` (`842.5 MB` RSS after index) |
| Qwen2.5 + LoRA Cold Model Load | **`2.797s`** | Cached once in process |
| Individual Summaries (`paper_01`, `paper_02`, `paper_03`, `paper_13`) | `34.16s` – `35.03s` per paper | `allNumbersVerified: true` on 3/4 papers; `false` on `paper_13` |
| **5-Paper Expanded 13-Section Literature Review** (`RAG`, `DPR`, `ColBERT`, `Lost in Middle`, `Self-RAG`) | **`43.200s`** (`totalMs: 43112.96 ms`) | `3` Qwen calls; **`1,651` in → `195` out tokens (`4.55 tok/s`)**; `allCitationsValid: true`; `citedIndices: [1,2,3,4,5]` |
| ↳ Review Stage Breakdown | `modelCheck: 5.14 ms`, `retrieval: 86.97 ms`, `contextPrep: 15.50 ms`, **`qwen: 42939.94 ms`**, `parse: 27.54 ms`, `citeVerify: 22.36 ms`, `dbPersist: 4.82 ms` | Detailed 13-section + Bibliography academic output |
| **5-Paper Comparative Analysis** (14 dimensions + 7 criteria) | **`13.874s`** | Top ranked: *Retrieval-Augmented Generation...* (`93.6`) with dataset/metric warning |
| **Research Gaps Synthesis** (`Qwen2.5 + LoRA`) | **`16.629s`** | `1` documented limitation, `4` inferred gaps |
| **Document-Only A4 PDF Export** (`5` papers, `13` sections) | `< 0.1s` | `8` A4 pages (`595×842 pt`), `418,133` bytes |
| **Research Mentor Multi-Paper Q&A** (`gemini-3.5-flash-lite`) | **`4.486s`** | `4` verified page citations across *Self-RAG* & *Lost in the Middle* |
| **Peak Process RSS (19 PDFs + MiniLM + Qwen)** | **`2718.3 MB`** | Start RSS: `130.3 MB` |

---

## 5. Remaining Bottlenecks

1. **CPU FP32 Single-Decode Throughput (~4.35–6.5 tok/s):** Qwen2.5-0.5B inference accounts for >99% of Literature Review job wall time (`42.94s` of `43.11s` on 5-paper expanded review). Running on a CUDA GPU or verified quantized runtime would accelerate decoding further.
2. **External Gemini Network Round-Trip:** Research Mentor retrieval takes `< 100 ms`; nearly all of the `4.486s` response time is external Gemini Flash API latency.
3. **Host LibreOffice Absence:** Legacy `.doc` conversion requires LibreOffice headless (`soffice`), which is absent on this Windows machine.
