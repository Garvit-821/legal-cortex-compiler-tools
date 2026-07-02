# ⚖️ Legal-Cortex Bundles Embedding, Vectorization and Chunking.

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
  - [Pipeline 1: Adaptive Sliding Window & Page-Line Mapping](#pipeline-1-adaptive-sliding-window--page-line-mapping)
  - [Pipeline 2: Memory-Safe Streaming & Retry-Backoff Compiler](#pipeline-2-memory-safe-streaming--retry-backoff-compiler)
- [Manifest & Vector Schemas](#-manifest--vector-schemas)
- [Getting Started](#-getting-started)
  - [Prerequisites](#prerequisites)
  - [Running Pipeline 1 (Constitution Baseline)](#running-pipeline-1-constitution-baseline)
  - [Running Pipeline 2 (SC Criminal Judgments)](#running-pipeline-2-sc-criminal-judgments)
  - [Validating Bundle Ingestion](#validating-bundle-ingestion)
- [Performance & Design Trade-offs](#-performance--design-trade-offs)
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

The repository organizes pipelines into standalone directory structures:

```
Legal-Cortex-Bundles/
├── README.md                              # Main repository documentation (this file)
├── Bundle-1 ConstOfIndia/                 # Single Large PDF Pipeline (Constitution of India)
│   └── Local-Cortex-Bundles/
│       ├── Data/
│       │   └── Constitution Of India.pdf  # Target raw document (426 pages)
│       ├── scripts/
│       │   ├── compile_bundle.py          # Adaptive chunking and single PDF compiler
│       │   └── test_ingest.py             # Mock ingestion test framework for workstation
│       └── Readme.md                      # Bundle-1 specific overview
│
└── Bundle-2 Supreme Court (1990–2000)/    # High-Volume Pipeline (298 Criminal Cases)
    └── Data/
        ├── fetch_data.py                  # Public AWS S3 unsigned downloader
        ├── filter_and_extract.py          # Parquet keyword filter & TAR extractor
        ├── scripts/
        │   └── compile_large_bundle.py    # Memory-safe streaming batch compiler
        └── raw_judgments/                 # Extracted matching judgments (intermediate)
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

### Pipeline 1: Adaptive Sliding Window & Page-Line Mapping
Managed by `compile_bundle.py`, this pipeline processes the **Constitution of India (426 pages)**.

1. **Ollama Status Verification**: Validates connection to local port `11434` and verifies `nomic-embed-text` is loaded.
2. **Page-by-Page Offset Mapping**: Extracts text page-by-page. For each page, it registers the cumulative start and end character indices in `aggregated_text`:
   ```python
   page_offsets.append({
       "page_num": page_num,
       "start": start_offset,
       "end": end_offset
   })
   ```
3. **Adaptive Sliding Window Chunker**:
   - **Chunk Boundary Snapping**: Using a target `chunk_size` of 1200 characters, the window's end is snapped backward (up to 150 characters) to avoid splitting semantic sentences or paragraphs. It checks for `\n\n`, `\n`, `. `, `? `, or `! `.
   - **Physical Page Resolution**: Intersects the chunk character offsets `[start, end]` with the page offset map. If a chunk spans multiple pages, it assigns citations like `"Pages 12-13"`.
   - **Line Number Tracking**: Computes the exact starting and ending line within the document by counting newline `\n` frequencies up to the character offsets.
   - **Start Boundary Snapping**: Overlaps by 250 characters, then snaps the next window's start position forward (up to 100 characters) to start cleanly at a paragraph, newline, or word boundary.

---

### Pipeline 2: Memory-Safe Streaming & Retry-Backoff Compiler
Built to download, filter, and vectorize **298 landmark Supreme Court criminal judgments** from 1990 to 2000.

#### Step 1: AWS S3 Public Downloader (`fetch_data.py`)
- Sets up an unsigned boto3 client to communicate with the public S3 bucket `indian-supreme-court-judgments`.
- Downloads Parquet metadata and raw English text TAR archives in 1MB memory-safe chunks for each year.

#### Step 2: Thematic Keyword Filter (`filter_and_extract.py`)
- Uses Pandas to scan parquet metadata files.
- Filters entries by searching for criminal jurisprudence keyword anchors:
  ```python
  CRIMINAL_KEYWORDS = [
      "custodial", "torture", "illegal detention", "handcuffing",
      "bail", "anticipatory bail", "438", "439", "437",
      "quash", "quashing", "482", "bhajan lal", "frivolous fir"
  ]
  ```
- Normalizes S3 paths and filenames to extract matching judgments from the local TAR files, saving them to the unified `./raw_judgments` directory.

#### Step 3: Stream-Based Bundle Builder (`compile_large_bundle.py`)
Processing 298 case files generates thousands of chunks. Keeping all chunks, metadata, and 768-dimensional float arrays in memory risks running out of RAM (OOM errors).
- **Incremental Cache Writing**: As the compiler processes each judgment, it calls Ollama and immediately writes the generated chunks to temporary JSON Lines files:
  ```python
  # Save vector arrays to temp_vectors.jsonl
  f_vec.write(json.dumps({"vector_id": vector_id, "vector": vector}) + "\n")
  # Save metadata to temp_manifest.jsonl
  f_man.write(json.dumps(chunk_entry) + "\n")
  ```
- **Robust Ollama Retry Logic**: To handle transient errors or rate limits, the Ollama request is wrapped in a 5-attempt retry loop with exponential backoff:
  ```python
  for attempt in range(retries):
      try:
          res = requests.post(OLLAMA_URL, json=payload, timeout=30)
          if res.status_code == 200:
              return res.json()["embedding"]
      except Exception as e:
          time.sleep(backoff)
  ```
- **Sequential Stream Compilation**: Rather than loading the JSON lines back into memory, the script streams them line-by-line directly into the final `manifest.json` and `vectors.json` using formatted string templates.

---

## 🗃️ Manifest & Vector Schemas

A compiled bundle ZIP contains two core files: `manifest.json` and `vectors.json`.

### `manifest.json` Format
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

### `vectors.json` Format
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

1. **Install Ollama & Get Model**:
   Install Ollama on your system and download the embedding model:
   ```bash
   ollama pull nomic-embed-text
   ```

2. **Python Dependencies**:
   Install the required libraries:
   ```bash
   pip3 install pypdf requests pandas pyarrow boto3 botocore
   ```

---

### Running Pipeline 1 (Constitution Baseline)

1. Ensure the source PDF is present: `Bundle-1 ConstOfIndia/Local-Cortex-Bundles/Data/Constitution Of India.pdf`
2. Run the compiler:
   ```bash
   cd "Bundle-1 ConstOfIndia/Local-Cortex-Bundles"
   python3 scripts/compile_bundle.py
   ```
3. Find the compiled ZIP package at `build/coi-baseline.zip`.

---

### Running Pipeline 2 (SC Criminal Judgments)

1. Navigate to the Bundle 2 directory:
   ```bash
   cd "Bundle-2 Supreme Court (1990–2000)/Data"
   ```
2. **Download Datasets**:
   Downloads parquet sheets and raw TAR files for years 1990-2000 from public S3 storage:
   ```bash
   python3 fetch_data.py
   ```
3. **Filter and Extract**:
   Applies key jurisprudence filters to parquet sheets and extracts matched case files to `./raw_judgments`:
   ```bash
   python3 filter_and_extract.py
   ```
4. **Compile and Pre-Vectorize**:
   Pre-vectorizes chunks with retry logic and stream-writes the final zip bundle:
   ```bash
   python3 scripts/compile_large_bundle.py
   ```
   *(Optional: Pass `--limit <N>` to run a test compile on a subset of files)*
5. Find the compiled ZIP package at `build/sc-criminal-1990.zip`.

---

### Validating Bundle Ingestion

Use the provided integration testing script to verify how a bundle is consumed by the workstation's database engine:
```bash
cd "Bundle-1 ConstOfIndia/Local-Cortex-Bundles"
python3 scripts/test_ingest.py
```
This runs the ingestion checks (marching through chunk parsing, dimension assertion, metadata fields, text snippet validation) on the built packages.

---

## 📊 Performance & Design Trade-offs

| Engineering Metric | Pipeline 1 (Single Long PDF) | Pipeline 2 (High-Volume S3 Dataset) |
| :--- | :--- | :--- |
| **Ingestion Type** | Single long-form, highly structured document | Bulk, semi-structured judicial cases |
| **Target Document Count** | 1 PDF (~426 pages) | 298 judgments (filtered from thousands) |
| **Memory Strategy** | In-memory dict structures | Incremental JSONL stream-writing cache |
| **Chunking Focus** | Page & line offset indexing | Keyword filtering & context matching |
| **Ollama Resilience** | Standard request | 5x retry loop with exponential backoff |
| **Output Package Size** | ~6.5 MB | ~45 MB |
| **Primary Limitation** | Not suitable for bulk file directories | Processing runtime depends on local Ollama speed |

---

## 🛡️ Data Sanitization & Compliance

To comply with the **Digital Personal Data Protection (DPDP) Act, 2023** and secure advocate-client confidentiality:
- Lower court datasets must be passed through a local Named Entity Recognition (NER) model to anonymize telephone numbers, bank identifiers, and physical addresses prior to vectorization.
- In compliance with **Section 228A of the IPC** (and its BNSS equivalent), case files involving sensitive identifiers are excluded or redacted.
- This repository is designed for educational research and professional legal research assistance under fair-use standards.

---

## ⚖️ License

The compilation scripts, manifest schemas, and processing configurations are distributed under the [MIT License](LICENSE).  
The underlying statutory texts and public legal opinions remain under public domain, compiled for non-commercial educational and research assistance.
