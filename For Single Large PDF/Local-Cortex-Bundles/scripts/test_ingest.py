import sys
import os
import shutil
import json

# Add backend path to sys.path
backend_dir = "/mnt/Garvit Prakash/Projects/Project - Legal Cortex/Legal Cortex/v1/Legal Cortex - Private-Legal-Research-Agent"
sys.path.append(backend_dir)

# Change Cwd to backend_dir so paths are relative to backend
os.chdir(backend_dir)

from session import runtime

# Copy the compiled zip to a separate source path to avoid truncation/race condition during download
os.makedirs("./Data/Bundles", exist_ok=True)
shutil.copy(
    "/mnt/Garvit Prakash/Projects/Project - Legal Cortex/Legal-Cortex-Bundles/Bundle-1 ConstOfIndia/Local-Cortex-Bundles/build/coi-baseline.zip",
    "./Data/Bundles/coi-baseline-src.zip"
)

# Mock httpx.Client stream method
class MockResponse:
    def __init__(self, file_path):
        self.file_path = file_path
    def __enter__(self):
        return self
    def __exit__(self, exc_type, exc_val, exc_tb):
        pass
    def raise_for_status(self):
        pass
    def iter_bytes(self, chunk_size=8192):
        with open(self.file_path, "rb") as f:
            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                yield chunk

class MockClient:
    def __init__(self, *args, **kwargs):
        pass
    def __enter__(self):
        return self
    def __exit__(self, exc_type, exc_val, exc_tb):
        pass
    def stream(self, method, url, *args, **kwargs):
        # Return the separate source zip file path
        return MockResponse("./Data/Bundles/coi-baseline-src.zip")


import httpx
httpx.Client = MockClient

# Import the backend function
from backend import process_bundle_download

print("Running process_bundle_download with mocked client...")
process_bundle_download("coi-baseline", "http://mock-url/coi-baseline.zip")

# Verify runtime.documents
print("\n=== Verification ===")
print(f"Loaded documents: {list(runtime.documents.keys())}")
if "Constitution Of India.pdf" in runtime.documents:
    doc = runtime.documents["Constitution Of India.pdf"]
    print(f"Total chunks loaded: {len(doc['chunks'])}")
    print(f"Total chars: {doc['metrics']['chars']}")
    print(f"Total words: {doc['metrics']['words']}")
    print(f"Total lines: {doc['metrics']['lines']}")
    
    # Check if a few chunks have embeddings and check their length
    embedding_sample = [c.get("embedding") is not None for c in doc["chunks"]]
    all_have_embeddings = all(embedding_sample)
    print(f"All chunks have embeddings: {all_have_embeddings}")
    if doc["chunks"]:
        first_chunk = doc["chunks"][0]
        print(f"First chunk snippet: {first_chunk['text'][:100]}...")
        print(f"First chunk vector length: {len(first_chunk['embedding'])}")
        print(f"First chunk page source: {first_chunk.get('page_source')}")
        print(f"First chunk lines: {first_chunk.get('start_line')} to {first_chunk.get('end_line')}")
else:
    print("FAILED: Constitution Of India.pdf was not loaded into runtime.documents")
