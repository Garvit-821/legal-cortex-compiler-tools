# ⚖️ Legal-Cortex Bundles: Compiler Tools: Pre-Vectorization, Chunking & Ingestion Pipelines

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Status: Active](https://img.shields.io/badge/Status-Active-brightgreen.svg)]()
[![Model: nomic--embed--text](https://img.shields.io/badge/Model-nomic--embed--text-orange.svg)]()
[![Dimensions: 768](https://img.shields.io/badge/Dimensions-768-blueviolet.svg)]()

**Pre-chunked, pre-vectorized dataset bundles of landmark Indian judgments, statutes, and legal frameworks.**  
Built to extend the knowledge base of the [Legal-Cortex Workstation](https://github.com/Garvit-821/Private-Legal-Research-Agent) completely offline.

---

## 📖 Table of Contents
- [Why Pre-Vectorized Bundles?](#-why-pre-vectorized-bundles)
- [Repository Structure](#-repository-structure)
- [System Architecture & Data Flows](#-system-architecture--data-flows)
  - [Pipeline 1: Single Large PDF Ingestion](#pipeline-1-single-large-pdf-ingestion)
  - [Pipeline 2: High-Volume S3 Judgment Pipeline](#pipeline-2-high-volume-s3-judgment-pipeline)
- [Pipeline Deep-Dives](#-pipeline-deep-dives)
  - [Pipeline 1: Page-Line Offset & Adaptive Sliding Window](#pipeline-1-page-line-offset--adaptive-sliding-window)
  - [Pipeline 2: High-Volume S3 Pipeline & Memory-Safe Cache Compilation](#pipeline-2-high-volume-s3-pipeline--memory-safe-cache-compilation)
- [Manifest & Vector Schemas](#-manifest--vector-schemas)
- [Getting Started](#-getting-started)
  - [Prerequisites](#prerequisites)
  - [Running Pipeline 1 (Constitution of India)](#running-pipeline-1-constitution-of-india)
  - [Running Pipeline 2 (SC Criminal Judgments)](#running-pipeline-2-sc-criminal-judgments)
  - [Validating Bundle Ingestion](#validating-bundle-ingestion)
- [Performance & Design Comparison](#-performance--design-comparison)
- [Data Sanitization & Compliance](#-data-sanitization--compliance)
- [License](#-license)

---

## 💡 Why Pre-Vectorized Bundles?

On-device AI agents run into computational bottlenecks when indexing large collections of documents. Generating embeddings for thousands of pages on standard consumer CPUs or entry-level GPUs consumes significant power and takes a long time. 

**Legal-Cortex Bundles** solves this by shifting the ingestion, chunking, and embedding workloads upstream. By distributing pre-computed vector indexes using a fixed model standard (`nomic-embed-text` with `768` dimensions):
1. **Zero Client CPU/GPU Overhead**: The end-user downloads a pre-packaged ZIP bundle. The workstation simply hot-loads the vectors directly into its active hybrid search index.
2. **Deterministic & Reproducible Chunking**: Highly optimized chunk boundaries are pre-calculated using advanced sliding-window logic rather than simple character-splitting.
3. **Rich Citation Mapping**: Chunks maintain exact physical page numbers and source lines, ensuring RAG citations are precise.

---

## 📂 Repository Structure

This repository provides standalone scripts and tools for preprocessing and compiler workflows:

```
Legal-Cortex-Bundles-compilertools/
├── README.md                                   # Main repository documentation (this file)
│
├── For Single Large PDF/                       # Pipeline 1: Single Document Compiler
│   └── Local-Cortex-Bundles/
│       ├── Data/
│       │   └── Constitution Of India.pdf       # Target raw document (426 pages)
│       ├── scripts/
│       │   ├── compile_bundle.py               # Adaptive chunking and single PDF compiler
│       │   └── test_ingest.py                  # Mock ingestion test framework for workstation
│       └── requirements.txt                    # Single-bundle dependencies
│
└── For Multiple Documents (PDFs)/              # Pipeline 2: High-Volume S3 Dataset Compiler
    └── Data/
        ├── fetch_data.py                       # Public AWS S3 unsigned downloader
        ├── filter_and_extract.py               # Parquet keyword filter & TAR extractor
        ├── scripts/
        │   └── compile_large_bundle.py         # Memory-safe streaming batch compiler
        └── raw_judgments/                      # Extracted matching judgments (intermediate)
```

---

## 🏗️ System Architecture & Data Flows

### Pipeline 1: Single Large PDF Ingestion
Tailored for highly structured, long-form legal documents (like the 426-page Constitution of India) where maintaining document page structures and line offsets is critical.

```mermaid
graph TD
    PDF[Constitution of India PDF] -->|pypdf Page-by-Page Extraction| PAGE_EXT[Page Text Extractor]
    PAGE_EXT -->|Offset Tracking| AGG[Aggregated Text & Character Offsets Map]
    AGG -->|Adaptive Sliding Window Chunker| CHUNKER[Chunk Builder]
    CHUNKER -->|Snap chunk end backward| B_SNAP_E[Boundary Snap: \n\n, \n, Sentence End]
    CHUNKER -->|Map overlapping page ranges| PAGE_MAP[Page Mapping]
    CHUNKER -->|Track exact line numbers| LINE_TRACK[Line Number Offset Calc]
    CHUNKER -->|Snap overlapping start forward| B_SNAP_S[Start Snap: \n\n, \n, Space]
    CHUNKER -->|Vector generation| OLLAMA[Ollama API: nomic-embed-text]
    OLLAMA -->|Serialize manifest & vectors| BUILD[JSON Manifest & Vectors]
    BUILD -->|Package to zip| ZIP[coi-baseline.zip]
```

### Pipeline 2: High-Volume S3 Judgment Pipeline
Tailored for multi-document, high-volume ingestion (like 298 criminal judgments) where S3 retrieval, metadata filtering, error tolerance, and RAM safety are primary concerns.

```mermaid
graph TD
    S3[S3 Bucket: indian-supreme-court-judgments] -->|fetch_data.py| M_PQ[Local Parquet Metadata]
    S3 -->|fetch_data.py| T_AR[Local TAR Archives]
    M_PQ & T_AR -->|filter_and_extract.py| FILTER[Pandas Metadata Filter]
    FILTER -->|Thematic Keyword Regex Matching| MATCHES[Matched Case Names]
    MATCHES -->|TAR Streaming Extraction| RAW_JDG[Unified ./raw_judgments Directory]
    RAW_JDG -->|compile_large_bundle.py| TITLE[Resolve Titles from Parquet Metadata]
    TITLE -->|Adaptive Text Chunker| CHUNKS[Text Chunks]
    CHUNKS -->|Ollama API Call with Retry-Backoff| EMBED[Embeddings Generator]
    EMBED -->|Incremental Stream-Writer| TEMP_L[Temp JSONL Caches]
    TEMP_L -->|Final Sequential Assembly| ZIP_PKG[Package to ZIP: sc-criminal-1990.zip]
```

---

## 🛠️ Pipeline Deep-Dives

### Pipeline 1: Page-Line Offset & Adaptive Sliding Window
Managed by `compile_bundle.py`, this pipeline compiles a single long-form, highly structured document.

#### 1. Page-by-Page Offset Mapping
To map text chunks back to their exact physical pages, the script extracts text page-by-page. For each page, it registers the cumulative start and end character offsets in the aggregated document text:
```python
page_offsets.append({
    "page_num": page_num,
    "start": start_offset,
    "end": end_offset
})
```

#### 2. Adaptive Sliding Window Chunking
Instead of arbitrary splits that break sentences mid-word, the chunker uses an adaptive sliding window (target size: `1200` characters, overlap: `250` characters):
* **End Boundary Snapping:** The window's tentative end is snapped backward (searching up to 150 characters) to split at a clean boundary. It prioritizes `\n\n` (paragraphs), `\n` (lines), and sentence endings (`. `, `? `, `! `).
* **Start Boundary Snapping:** To prevent next chunks from starting with partial words or truncated sentence fragments, the next window start (calculated as `end - overlap`) snaps forward (up to 100 characters) to a clean boundary (`\n\n`, `\n`, ` `).
* **Physical Page Resolution:** Character offsets `[start, end]` are cross-referenced with the page offset map. If a chunk overlaps multiple pages, the compiler generates formatted citations (e.g., `"Pages 12-13"`).
* **Line Number Calculation:** The script counts the frequency of newline characters (`\n`) from the beginning of the document up to the chunk's start and end offsets to compute the exact start and end line numbers.

#### 3. Pre-Vectorization
For each chunk, the script requests a 768-dimension embedding vector from Ollama (`nomic-embed-text`) running locally on port `11434`. It queries the primary `/api/embeddings` endpoint and falls back to `/api/embed` if necessary.

---

### Pipeline 2: High-Volume S3 Pipeline & Memory-Safe Cache Compilation
Built to download, filter, and vectorize **298 landmark Supreme Court criminal judgments** from 1990 to 2000.

#### 1. AWS S3 Public Downloader (`fetch_data.py`)
Sets up a `boto3` client with `UNSIGNED` signature config to communicate anonymously with the public S3 bucket `indian-supreme-court-judgments`. It streams metadata Parquet sheets and raw text TAR archives for the target years (1990–2000) using 1MB chunks to ensure memory safety.

#### 2. Thematic Ingestion Filter (`filter_and_extract.py`)
Scans the Parquet sheets via Pandas to locate judgments matching specific criminal law keyword anchors (e.g., *custodial*, *torture*, *illegal detention*, *bail*, *quashing*, *482*, *Bhajan Lal*). It matches normalized S3 paths and extracts only matching judgments from the local TAR archives, streaming them into a unified `./raw_judgments` directory.

#### 3. Memory-Safe Incremental Compiling (`compile_large_bundle.py`)
Processing hundreds of court cases creates thousands of chunks. Keeping all chunks, metadata, and 768-dimensional float arrays in RAM risks running out of memory (OOM errors). The compiler bypasses this with two key patterns:
* **Incremental Cache Writing:** As the compiler iterates through PDFs, it segments text (using a sliding window of `650` characters, `120` character overlap, and 50-character boundary snapping) and requests embeddings. It immediately flushes results to temporary JSON Lines files:
  ```python
  # Save vector arrays to temp_vectors.jsonl
  f_vec.write(json.dumps({"vector_id": vector_id, "vector": vector}) + "\n")
  # Save metadata to temp_manifest.jsonl
  f_man.write(json.dumps(chunk_entry) + "\n")
  ```
* **Ollama Retry-Backoff Loop:** To survive transient local Ollama server crashes or request rate-limits, requests are wrapped in a 5-attempt retry loop with exponential backoff:
  ```python
  for attempt in range(retries):
      try:
          res = requests.post(OLLAMA_URL, json=payload, timeout=30)
          if res.status_code == 200:
              return res.json()["embedding"]
      except Exception as e:
          time.sleep(backoff)
  ```
* **Sequential Stream Assembly:** Once all files are vectorized, the compiler streams the temporary JSONL caches line-by-line to build the final `manifest.json` and `vectors.json` files. This avoids loading any large arrays back into RAM.

---

## 🗃️ Manifest & Vector Schemas

A compiled bundle ZIP contains two core files: `manifest.json` and `vectors.json`.

### `manifest.json` Schema
```json
{
  "bundle_id": "sc-criminal-1990",
  "title": "Supreme Court Criminal Judgments (1990-2000)",
  "document_count": 298,
  "embedding_model": "nomic-embed-text",
  "dimensions": 768,
  "categories": ["Criminal Jurisprudence"],
  "index_mapping": [
    {
      "vector_id": "vec_sc-criminal-1990_000001",
      "source_file": "1992_L0025.pdf",
      "title": "Supreme Court — 1992 — State of Haryana v. Bhajan Lal",
      "chunk_index": 0,
      "text_content": "The High Court can exercise its inherent powers under Section 482 of the CrPC to prevent abuse of the process..."
    }
  ]
}
```

### `vectors.json` Schema
```json
{
  "vec_sc-criminal-1990_000001": [
    0.014285714,
    -0.089234512,
    0.003412556,
    ...
  ]
}
```

---

## 🚀 Getting Started

### Prerequisites
1. **Ollama Setup:** Install Ollama and pull the embedding model:
   ```bash
   ollama pull nomic-embed-text
   ```
2. **Python Dependencies:** Install the required libraries:
   ```bash
   pip3 install pypdf requests pandas pyarrow boto3 botocore
   ```

---

### Running Pipeline 1 (Constitution of India)
1. **Navigate** to the bundle directory:
   ```bash
   cd "For Single Large PDF/Local-Cortex-Bundles"
   ```
2. **Compile the Bundle:** Extracts, chunks, and vectorizes the Constitution PDF:
   ```bash
   python3 scripts/compile_bundle.py
   ```
3. **Output:** The compiled ZIP is located at `build/coi-baseline.zip`.

---

### Running Pipeline 2 (SC Criminal Judgments)
1. **Navigate** to the bundle directory:
   ```bash
   cd "For Multiple Documents (PDFs)/Data"
   ```
2. **Download Dataset:** Downloads Parquet metadata and raw English text TAR files for years 1990–2000 from public S3:
   ```bash
   python3 fetch_data.py
   ```
3. **Filter and Extract:** Scans metadata parquet sheets for thematic keywords and extracts matching files into `./raw_judgments`:
   ```bash
   python3 filter_and_extract.py
   ```
4. **Compile and Pre-Vectorize:** Runs the incremental compiler with Ollama retry-backoff:
   ```bash
   python3 scripts/compile_large_bundle.py
   ```
   *Tip: Use `--limit <number>` to perform a trial run on a subset of files (e.g. `python3 scripts/compile_large_bundle.py --limit 10`).*
5. **Output:** The compiled ZIP is located at `build/sc-criminal-1990.zip`.

---

### Validating Bundle Ingestion
Verify how a compiled bundle is consumed by the workstation database engine:
1. Navigate to the verification workspace:
   ```bash
   cd "For Single Large PDF/Local-Cortex-Bundles"
   ```
2. Run the mock integration test script:
   ```bash
   python3 scripts/test_ingest.py
   ```
This script acts as a test harness, checking chunk parsing, dimensionality assertions (768 dimensions), metadata integrity, citation mappings, and baseline query matching.

---

## 📊 Performance & Design Comparison

| Engineering Metric | Pipeline 1 (Single Long PDF) | Pipeline 2 (High-Volume S3 Dataset) |
| :--- | :--- | :--- |
| **Ingestion Type** | Single long-form, highly structured document | Bulk, semi-structured judicial cases |
| **Target Document Count** | 1 PDF (~426 pages) | 298 judgments (filtered from thousands) |
| **Memory Strategy** | In-memory dict structures | Incremental JSONL stream-writing cache |
| **Chunking Focus** | Page & line offset indexing | Keyword filtering & context matching |
| **Chunk Size & Overlap** | 1200 / 250 characters | 650 / 120 characters |
| **Ollama Resilience** | Standard request with fallback | 5x retry loop with exponential backoff & fallback |
| **Output Package Size** | ~6.5 MB | ~45 MB |
| **Primary Limitation** | Not suitable for bulk file directories | Processing runtime depends on local Ollama speed |

---

## 🛡️ Data Sanitization & Compliance

To comply with the **Digital Personal Data Protection (DPDP) Act, 2023** and secure advocate-client confidentiality:
* Lower court datasets must be passed through a local Named Entity Recognition (NER) model to anonymize telephone numbers, bank identifiers, and physical addresses prior to vectorization.
* In compliance with **Section 228A of the IPC** (and its BNSS equivalent), case files involving sensitive identifiers are excluded or redacted.
* This repository is designed for educational research and professional legal research assistance under fair-use standards.

---
## Contributors
- **[RUDRA-PRATAP-SINGH01](https://github.com/RUDRA-PRATAP-SINGH01)** 
---

## ⚖️ License

The compilation scripts, manifest schemas, and processing configurations are distributed under the [MIT License](LICENSE).  
The underlying statutory texts and public legal opinions remain under public domain, compiled for non-commercial educational and research assistance.
