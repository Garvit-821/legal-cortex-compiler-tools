#!/usr/bin/env python3
import os
import json
import zipfile
import sys
import time
import requests
from pypdf import PdfReader

# Configuration
PDF_PATH = "Data/Constitution Of India.pdf"
BUNDLE_ID = "coi-baseline"
BUNDLE_TITLE = "Constitution of India Baseline"
EMBEDDING_MODEL = "nomic-embed-text"
OLLAMA_URL = "http://localhost:11434/api/embeddings"
OLLAMA_EMBED_FALLBACK_URL = "http://localhost:11434/api/embed"
BUILD_DIR = "build"
CHUNK_SIZE = 1200
OVERLAP = 250

def check_ollama():
    """Check if Ollama is running and has the required model."""
    print("Checking Ollama status...")
    try:
        # Check if Ollama service is reachable
        tags_url = "http://localhost:11434/api/tags"
        res = requests.get(tags_url, timeout=5)
        res.raise_for_status()
        models = [m["name"] for m in res.json().get("models", [])]
        
        # Check if nomic-embed-text is available
        has_model = False
        for m in models:
            if EMBEDDING_MODEL in m or m.startswith(EMBEDDING_MODEL):
                has_model = True
                break
        
        if not has_model:
            print(f"WARNING: Model '{EMBEDDING_MODEL}' not found in local Ollama models.")
            print(f"Please run: ollama pull {EMBEDDING_MODEL}")
            print(f"Available models: {models}")
            # We don't exit here in case tags name matching is slightly off, but we notify
        else:
            print(f"Ollama is running and '{EMBEDDING_MODEL}' is pulled.")
    except Exception as e:
        print(f"ERROR: Could not connect to local Ollama instance at http://localhost:11434.")
        print(f"Details: {e}")
        print("Please ensure Ollama is installed and running.")
        sys.exit(1)

def extract_pdf_pages(pdf_path):
    """Extract text from the PDF page-by-page."""
    if not os.path.exists(pdf_path):
        print(f"ERROR: PDF file not found at {pdf_path}")
        sys.exit(1)
        
    print(f"Extracting text from '{pdf_path}'...")
    reader = PdfReader(pdf_path)
    pages = []
    total_pages = len(reader.pages)
    
    for idx, page in enumerate(reader.pages):
        page_num = idx + 1
        text = page.extract_text() or ""
        pages.append((page_num, text))
        if page_num % 50 == 0 or page_num == total_pages:
            print(f"  Extracted page {page_num}/{total_pages}")
            
    return pages

def adaptive_chunking(pages, chunk_size=CHUNK_SIZE, overlap=OVERLAP):
    """Chunk the aggregated text with an adaptive sliding window."""
    print("Aggregating text and tracking page offsets...")
    aggregated_text = ""
    page_offsets = []
    
    for page_num, text in pages:
        start_offset = len(aggregated_text)
        aggregated_text += text + "\n"
        end_offset = len(aggregated_text)
        page_offsets.append({
            "page_num": page_num,
            "start": start_offset,
            "end": end_offset
        })
        
    text_len = len(aggregated_text)
    print(f"Total aggregated text length: {text_len} characters.")
    
    chunks = []
    start = 0
    chunk_index = 0
    
    while start < text_len:
        # Tentative end
        end = min(start + chunk_size, text_len)
        
        # Snap end to sentence or paragraph boundary if possible
        if end < text_len:
            boundary = -1
            # Search backward in the last 150 characters of the chunk
            search_range_start = max(start, end - 150)
            search_range = aggregated_text[search_range_start:end]
            
            # Snap to double newline, single newline, or sentence end
            for pattern in ["\n\n", "\n", ". ", "? ", "! "]:
                idx = search_range.rfind(pattern)
                if idx != -1:
                    boundary = search_range_start + idx + len(pattern)
                    break
            
            if boundary != -1:
                end = boundary
                
        chunk_text = aggregated_text[start:end]
        
        # Calculate start and end line numbers
        start_line = aggregated_text[:start].count("\n") + 1
        end_line = aggregated_text[:end].count("\n") + 1
        
        # Determine overlapping page numbers
        overlapping_pages = []
        for p in page_offsets:
            if max(start, p["start"]) < min(end, p["end"]):
                overlapping_pages.append(p["page_num"])
                
        if len(overlapping_pages) == 1:
            page_source = f"Page {overlapping_pages[0]}"
        elif len(overlapping_pages) > 1:
            page_source = f"Pages {min(overlapping_pages)}-{max(overlapping_pages)}"
        else:
            page_source = "Unknown"
            
        chunks.append({
            "vector_id": f"chunk_{chunk_index}",
            "text": chunk_text,
            "page_source": page_source,
            "start_line": start_line,
            "end_line": end_line,
            "filename": os.path.basename(PDF_PATH),
            "metadata": {
                "pages": overlapping_pages,
                "start_char": start,
                "end_char": end
            }
        })
        
        chunk_index += 1
        if end >= text_len:
            break
            
        # Determine next start position: end - overlap
        next_start = max(0, end - overlap)
        
        # Snap next start forward to a clean word or paragraph boundary if possible
        if next_start < end:
            search_range = aggregated_text[next_start:min(next_start + 100, end)]
            for pattern in ["\n\n", "\n", " "]:
                idx = search_range.find(pattern)
                if idx != -1:
                    next_start = next_start + idx + len(pattern)
                    break
        
        start = next_start
        
    print(f"Created {len(chunks)} chunks using adaptive sliding window.")
    return chunks

def request_embedding(text):
    """Obtain embedding vector from local Ollama instance."""
    # Try /api/embeddings first
    try:
        payload = {"model": EMBEDDING_MODEL, "prompt": text}
        res = requests.post(OLLAMA_URL, json=payload, timeout=30)
        if res.status_code == 200:
            return res.json()["embedding"]
    except Exception:
        pass
        
    # Fallback to /api/embed
    try:
        payload = {"model": EMBEDDING_MODEL, "input": [text]}
        res = requests.post(OLLAMA_EMBED_FALLBACK_URL, json=payload, timeout=30)
        res.raise_for_status()
        return res.json()["embeddings"][0]
    except Exception as e:
        print(f"\nERROR: Failed to generate embedding for text snippet: {text[:50]}...")
        print(f"Details: {e}")
        raise e

def generate_embeddings(chunks):
    """Request embeddings for all chunks."""
    print(f"Requesting embeddings for {len(chunks)} chunks using model '{EMBEDDING_MODEL}'...")
    vectors = {}
    total = len(chunks)
    
    start_time = time.time()
    for idx, chunk in enumerate(chunks):
        vector_id = chunk["vector_id"]
        # Print progress
        if idx % 10 == 0 or idx + 1 == total:
            elapsed = time.time() - start_time
            rate = elapsed / (idx + 1) if idx > 0 else 0
            eta = rate * (total - idx - 1)
            print(f"  Embedding progress: {idx + 1}/{total} ({elapsed:.1f}s elapsed, ETA: {eta:.1f}s)", end="\r")
            
        vector = request_embedding(chunk["text"])
        vectors[vector_id] = vector
        
    print(f"\nSuccessfully generated {len(vectors)} embeddings.")
    return vectors

def compile_bundle():
    print("=== Legal-Cortex Bundle Compiler ===")
    check_ollama()
    
    # 1. Extract text page-by-page
    pages = extract_pdf_pages(PDF_PATH)
    
    # 2. Chunk text using adaptive sliding window
    chunks = adaptive_chunking(pages)
    
    # 3. Generate embeddings
    try:
        vectors = generate_embeddings(chunks)
    except Exception as e:
        print(f"Compilation aborted due to embedding generation failure: {e}")
        sys.exit(1)
        
    # 4. Write manifest.json and vectors.json
    manifest = {
        "bundle_id": BUNDLE_ID,
        "title": BUNDLE_TITLE,
        "document_count": 1,
        "embedding_model": EMBEDDING_MODEL,
        "dimensions": len(next(iter(vectors.values()))),
        "categories": ["Constitutional Law"],
        "index_mapping": chunks
    }
    
    os.makedirs(BUILD_DIR, exist_ok=True)
    manifest_path = os.path.join(BUILD_DIR, "manifest.json")
    vectors_path = os.path.join(BUILD_DIR, "vectors.json")
    zip_path = os.path.join(BUILD_DIR, f"{BUNDLE_ID}.zip")
    
    print(f"Writing manifest to {manifest_path}...")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
        
    print(f"Writing vectors to {vectors_path}...")
    with open(vectors_path, "w", encoding="utf-8") as f:
        json.dump(vectors, f, indent=2, ensure_ascii=False)
        
    # 5. Package into .zip inside /build
    print(f"Packaging artifacts into {zip_path}...")
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zip_file:
        zip_file.write(manifest_path, arcname="manifest.json")
        zip_file.write(vectors_path, arcname="vectors.json")
        
    # Clean up temporary JSON files
    os.remove(manifest_path)
    os.remove(vectors_path)
    
    print("=== Compilation Completed Successfully ===")
    print(f"Output package: {zip_path}")
    print(f"Package size: {os.path.getsize(zip_path) / 1024:.1f} KB")

if __name__ == "__main__":
    compile_bundle()
