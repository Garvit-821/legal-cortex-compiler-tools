#!/usr/bin/env python3
import os
import sys
import glob
import json
import time
import zipfile
import argparse
import requests
import pandas as pd
from pypdf import PdfReader

# Configuration
INPUT_DIR = "./raw_judgments"
METADATA_DIR = "./vanga_bulk/metadata"
BUILD_DIR = "./build"
EMBEDDING_MODEL = "nomic-embed-text"
OLLAMA_URL = "http://localhost:11434/api/embeddings"
OLLAMA_EMBED_FALLBACK_URL = "http://localhost:11434/api/embed"
CHUNK_SIZE = 650
OVERLAP = 120

def normalize_name(name):
    """Normalize file name by taking its basename, removing extension and language suffix."""
    base = os.path.basename(name).lower()
    base = os.path.splitext(base)[0]
    if base.endswith('_en'):
        base = base[:-3]
    elif base.endswith('_hin'):
        base = base[:-4]
    return base

def load_title_mapping():
    """Load title mappings from metadata parquet sheets."""
    print("🔍 Loading title mappings from metadata parquet sectors...")
    mapping = {}
    parquet_files = glob.glob(os.path.join(METADATA_DIR, "**/*.parquet"), recursive=True)
    
    for pq_file in parquet_files:
        try:
            df = pd.read_parquet(pq_file)
            cols = [c.lower() for c in df.columns]
            
            path_col = df.columns[cols.index('path')] if 'path' in cols else None
            title_col = df.columns[cols.index('title')] if 'title' in cols else None
            year_col = df.columns[cols.index('year')] if 'year' in cols else None
            
            if not path_col or not title_col:
                continue
                
            for _, row in df.iterrows():
                path_val = row[path_col]
                title_val = row[title_col]
                year_val = row[year_col] if year_col and not pd.isna(row[year_col]) else None
                
                if pd.isna(path_val) or pd.isna(title_val):
                    continue
                    
                norm_key = normalize_name(str(path_val))
                title_str = str(title_val).strip()
                
                if year_val:
                    mapping[norm_key] = f"Supreme Court — {int(year_val)} — {title_str}"
                else:
                    mapping[norm_key] = f"Supreme Court — {title_str}"
                    
        except Exception as e:
            print(f"⚠️ Warning: Could not parse metadata file {pq_file}: {e}")
            
    print(f"🎯 Loaded {len(mapping)} title mappings from metadata.")
    return mapping

def request_embedding(text, retries=5, backoff=2.0):
    """Request embedding vector with backoff-retry from local Ollama instance."""
    last_error = None
    
    # Try primary endpoint /api/embeddings
    payload = {"model": EMBEDDING_MODEL, "prompt": text}
    for attempt in range(retries):
        try:
            res = requests.post(OLLAMA_URL, json=payload, timeout=30)
            if res.status_code == 200:
                return res.json()["embedding"]
            else:
                last_error = f"HTTP {res.status_code}: {res.text}"
        except Exception as e:
            last_error = str(e)
            
        if attempt < retries - 1:
            print(f"\n⚠️ Ollama API warning (attempt {attempt + 1}/{retries}): {last_error}. Retrying in {backoff}s...")
            time.sleep(backoff)
            
    # Try fallback endpoint /api/embed
    payload_fallback = {"model": EMBEDDING_MODEL, "input": [text]}
    for attempt in range(retries):
        try:
            res = requests.post(OLLAMA_EMBED_FALLBACK_URL, json=payload_fallback, timeout=30)
            if res.status_code == 200:
                return res.json()["embeddings"][0]
            else:
                last_error = f"HTTP {res.status_code}: {res.text}"
        except Exception as e:
            last_error = str(e)
            
        if attempt < retries - 1:
            print(f"\n⚠️ Ollama Fallback API warning (attempt {attempt + 1}/{retries}): {last_error}. Retrying in {backoff}s...")
            time.sleep(backoff)
            
    raise RuntimeError(f"Ollama embedding failure after {retries} retries: {last_error}")

def extract_text_from_pdf(pdf_path):
    """Extract text from the PDF file page-by-page."""
    try:
        reader = PdfReader(pdf_path)
        text = ""
        for page in reader.pages:
            page_text = page.extract_text()
            if page_text:
                text += page_text + "\n"
        return text.strip()
    except Exception as e:
        print(f"⚠️ Exception during PDF text extraction of {pdf_path}: {e}")
        return None

def chunk_text(text, chunk_size=CHUNK_SIZE, overlap=OVERLAP):
    """Sliding-window chunker with overlap and boundary snapping."""
    chunks = []
    text_len = len(text)
    start = 0
    
    while start < text_len:
        end = min(start + chunk_size, text_len)
        
        # Snap end to clean boundary if possible
        if end < text_len:
            search_range_start = max(start, end - 50)
            search_range = text[search_range_start:end]
            boundary = -1
            for pattern in ["\n\n", "\n", ". ", "? ", "! ", " "]:
                idx = search_range.rfind(pattern)
                if idx != -1:
                    boundary = search_range_start + idx + len(pattern)
                    break
            if boundary != -1:
                end = boundary
                
        chunk_content = text[start:end].strip()
        if chunk_content:
            chunks.append(chunk_content)
            
        if end >= text_len:
            break
            
        # Determine next start position
        next_start = max(0, end - overlap)
        if next_start < end:
            search_range = text[next_start:min(next_start + 50, end)]
            for pattern in ["\n\n", "\n", " "]:
                idx = search_range.find(pattern)
                if idx != -1:
                    next_start = next_start + idx + len(pattern)
                    break
        start = next_start
        
    return chunks

def main():
    parser = argparse.ArgumentParser(description="High-Volume Multi-PDF Bundle Compiler & Index Builder")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of PDFs processed (for testing)")
    args = parser.parse_args()
    
    print("=== sc-criminal-1990 Bundle Compiler ===")
    start_time = time.time()
    
    # 1. Load Title Mappings
    title_mapping = load_title_mapping()
    
    # 2. Get Input PDF list
    pdf_files = glob.glob(os.path.join(INPUT_DIR, "*.pdf"))
    if not pdf_files:
        print(f"❌ Error: No PDFs found in directory {INPUT_DIR}.")
        sys.exit(1)
        
    print(f"Found {len(pdf_files)} PDF documents in input directory.")
    if args.limit:
        pdf_files = sorted(pdf_files)[:args.limit]
        print(f"⚠️ Test Mode Active: Slicing dataset to first {len(pdf_files)} files.")
        
    # 3. Create incremental JSON lines temp caches
    temp_vectors_path = "temp_vectors.jsonl"
    temp_manifest_path = "temp_manifest.jsonl"
    
    total_docs_parsed = 0
    total_chunks_generated = 0
    total_raw_string_chars = 0
    anomalous_files = []
    
    # Process files and write to cache incrementally
    with open(temp_vectors_path, "w", encoding="utf-8") as f_vec, open(temp_manifest_path, "w", encoding="utf-8") as f_man:
        global_chunk_count = 0
        for idx, pdf_path in enumerate(pdf_files):
            filename = os.path.basename(pdf_path)
            print(f"[{idx+1}/{len(pdf_files)}] Processing: {filename}")
            
            # Extract PDF text
            text = extract_text_from_pdf(pdf_path)
            if not text or len(text.strip()) == 0:
                print(f"⚠️ Anomaly: No selectable text layer or parse failed for {filename}")
                anomalous_files.append(filename)
                continue
                
            total_docs_parsed += 1
            total_raw_string_chars += len(text)
            
            # Resolve descriptive title
            norm_key = normalize_name(filename)
            title = title_mapping.get(norm_key, f"Supreme Court — {filename}")
            
            # Segment into chunks
            chunks = chunk_text(text)
            
            # Process chunks
            for chunk_idx, chunk_text_content in enumerate(chunks):
                global_chunk_count += 1
                vector_id = f"vec_sc-criminal-1990_{global_chunk_count:06d}"
                
                # Fetch embedding from Ollama
                try:
                    vector = request_embedding(chunk_text_content)
                except Exception as e:
                    print(f"\n❌ Embedding failure on chunk {chunk_idx} of {filename}: {e}")
                    # Cleanup and abort
                    f_vec.close()
                    f_man.close()
                    if os.path.exists(temp_vectors_path):
                        os.remove(temp_vectors_path)
                    if os.path.exists(temp_manifest_path):
                        os.remove(temp_manifest_path)
                    sys.exit(1)
                    
                # Incrementally cache vectors
                f_vec.write(json.dumps({"vector_id": vector_id, "vector": vector}) + "\n")
                
                # Incrementally cache manifest chunks
                chunk_entry = {
                    "vector_id": vector_id,
                    "source_file": filename,
                    "title": title,
                    "chunk_index": chunk_idx,
                    "text_content": chunk_text_content
                }
                f_man.write(json.dumps(chunk_entry, ensure_ascii=False) + "\n")
                total_chunks_generated += 1
                
            print(f"   -> Generated {len(chunks)} chunks.")
            
    print(f"\n✅ Finished processing and embedding documents.")
    print(f"Evaluating {len(anomalous_files)} anomalies: {anomalous_files}")
    
    # 4. Stream temporary JSON lines files into final files
    os.makedirs(BUILD_DIR, exist_ok=True)
    manifest_path = os.path.join(BUILD_DIR, "manifest.json")
    vectors_path = os.path.join(BUILD_DIR, "vectors.json")
    zip_path = os.path.join(BUILD_DIR, "sc-criminal-1990.zip")
    
    print(f"Streaming final vectors.json to {vectors_path}...")
    with open(vectors_path, "w", encoding="utf-8") as f_out:
        f_out.write("{\n")
        first = True
        with open(temp_vectors_path, "r", encoding="utf-8") as f_in:
            for line in f_in:
                if not line.strip():
                    continue
                data = json.loads(line)
                vector_id = data["vector_id"]
                vector = data["vector"]
                if not first:
                    f_out.write(",\n")
                first = False
                f_out.write(f'  "{vector_id}": {json.dumps(vector)}')
        f_out.write("\n}")
        
    print(f"Streaming final manifest.json to {manifest_path}...")
    manifest_header = {
        "bundle_id": "sc-criminal-1990",
        "title": "Supreme Court Criminal Judgments (1990-2000)",
        "document_count": total_docs_parsed,
        "embedding_model": EMBEDDING_MODEL,
        "dimensions": 768,
        "categories": ["Criminal Jurisprudence"]
    }
    
    with open(manifest_path, "w", encoding="utf-8") as f_out:
        f_out.write("{\n")
        for k, v in manifest_header.items():
            f_out.write(f'  "{k}": {json.dumps(v)},\n')
        f_out.write('  "index_mapping": [\n')
        
        first = True
        with open(temp_manifest_path, "r", encoding="utf-8") as f_in:
            for line in f_in:
                if not line.strip():
                    continue
                chunk_data = json.loads(line)
                if not first:
                    f_out.write(",\n")
                first = False
                f_out.write("    " + json.dumps(chunk_data, ensure_ascii=False))
        f_out.write("\n  ]\n}")
        
    # 5. Compress into ZIP package
    print(f"Packaging vectors.json and manifest.json into {zip_path}...")
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zip_file:
        zip_file.write(manifest_path, arcname="manifest.json")
        zip_file.write(vectors_path, arcname="vectors.json")
        
    # Clean up temporary files
    os.remove(temp_vectors_path)
    os.remove(temp_manifest_path)
    os.remove(manifest_path)
    os.remove(vectors_path)
    
    elapsed_time = time.time() - start_time
    
    # 6. Report Execution Metrics
    print("\n==================================================")
    print("📋 COMPILATION METRICS SUMMARY")
    print("==================================================")
    print(f"Total Documents Parsed:      {total_docs_parsed}")
    print(f"Total Chunks Generated:      {total_chunks_generated}")
    print(f"Total Raw String Characters: {total_raw_string_chars}")
    print(f"Anomalous Files Excluded:    {len(anomalous_files)}")
    print(f"Final Bundle File Path:      {zip_path}")
    print(f"Final Bundle Zip Size:       {os.path.getsize(zip_path) / (1024*1024):.2f} MB")
    print(f"Compilation Runtime:         {elapsed_time / 60:.2f} minutes")
    print("==================================================")

if __name__ == "__main__":
    main()
