import os
import tarfile
import pandas as pd
import glob
import re

# Dynamic configuration variables
METADATA_DIR = "./vanga_bulk/metadata"
TAR_DIR = "./vanga_bulk/tar_files"
EXTRACT_OUTPUT_DIR = "./raw_judgments" # Your compiler script reads from this folder

# Define the thematic anchors you want to capture
CRIMINAL_KEYWORDS = [
    "custodial", "torture", "illegal detention", "handcuffing",  # Custodial Rights
    "bail", "anticipatory bail", "438", "439", "437",           # Bail Jurisprudence
    "quash", "quashing", "482", "bhajan lal", "frivolous fir"   # FIR Quashing
]

def normalize_name(name):
    """Normalize file name by taking its basename, removing extension and language suffix."""
    base = os.path.basename(name).lower()
    # Strip extension (e.g. .pdf, .txt, .json)
    base = os.path.splitext(base)[0]
    # Strip common language suffixes like _en or _hin if present
    if base.endswith('_en'):
        base = base[:-3]
    elif base.endswith('_hin'):
        base = base[:-4]
    return base

def find_columns(df):
    """Dynamically identify filename/path and text columns in a DataFrame."""
    cols = [c.lower() for c in df.columns]
    
    # Detect filename column - prioritize 'path' for S3 Indian Supreme Court dataset
    filename_col = None
    for target in ['path', 'filename', 'file_name', 'id', 'case_id', 'name', 'judgment_id']:
        if target in cols:
            filename_col = df.columns[cols.index(target)]
            break
            
    # Detect text column - prioritize 'raw_html' for this metadata dataset
    text_col = None
    for target in ['raw_html', 'text', 'content', 'judgment', 'judgment_text', 'raw_text', 'body']:
        if target in cols:
            text_col = df.columns[cols.index(target)]
            break
            
    # Fallbacks
    if not text_col:
        # First column with object/string dtype
        for col in df.columns:
            if df[col].dtype == object or str(df[col].dtype) == 'string':
                text_col = col
                break
                
    if not filename_col:
        filename_col = df.columns[0]
        
    return filename_col, text_col

def filter_jurisprudence():
    os.makedirs(EXTRACT_OUTPUT_DIR, exist_ok=True)
    
    # Step 1: Scan downloaded parquet metadata files using pandas
    parquet_files = glob.glob(os.path.join(METADATA_DIR, "**/*.parquet"), recursive=True)
    target_filenames = set()
    
    print(f"🔍 Analyzing {len(parquet_files)} metadata parquet sectors...")
    
    total_cases_evaluated = 0
    total_cases_matched = 0
    
    # Build regex pattern with word boundaries for numbers to avoid partial matches
    keywords_pattern_parts = []
    for kw in CRIMINAL_KEYWORDS:
        if kw.isdigit():
            keywords_pattern_parts.append(rf"\b{kw}\b")
        else:
            keywords_pattern_parts.append(re.escape(kw))
    regex_pattern = "|".join(keywords_pattern_parts)
    
    # To map normalized names to original metadata values
    normalized_to_original = {}
    
    for pq_file in sorted(parquet_files):
        print(f" Reading metadata sheet: {pq_file}")
        try:
            df = pd.read_parquet(pq_file)
            total_cases_evaluated += len(df)
            
            filename_col, text_col = find_columns(df)
            if not text_col or not filename_col:
                print(f"⚠️ Warning: Could not determine column mappings in {pq_file}")
                continue
                
            print(f"   Mapping columns: filename -> '{filename_col}', text -> '{text_col}'")
            
            # Apply keyword filter
            df[text_col] = df[text_col].fillna("").astype(str)
            match_mask = df[text_col].str.contains(regex_pattern, case=False, na=False, regex=True)
            matched_df = df[match_mask]
            
            for _, row in matched_df.iterrows():
                fname = row[filename_col]
                if pd.isna(fname) or not fname:
                    continue
                target_filenames.add(str(fname))
                normalized_to_original[normalize_name(str(fname))] = str(fname)
                total_cases_matched += 1
                
        except Exception as e:
            print(f"❌ Error processing metadata file {pq_file}: {e}")
            
    print(f"🎯 Total evaluated: {total_cases_evaluated} cases.")
    print(f"🎯 Total matched: {len(target_filenames)} unique cases.")
    
    if not target_filenames:
        print("⚠️ No matching cases found in metadata. Extraction skipped.")
        return
        
    # Step 2: Open target tar archives and extract matched judgments
    tar_files = glob.glob(os.path.join(TAR_DIR, "**/*.tar"), recursive=True)
    print(f"📦 Scanning {len(tar_files)} raw text tar archives for extraction...")
    
    total_extracted = 0
    normalized_targets = set(normalized_to_original.keys())
    
    for tar_path in sorted(tar_files):
        print(f" Reading archive: {tar_path}")
        try:
            with tarfile.open(tar_path, 'r') as tar:
                # To support memory safety and speed, we stream files
                for member in tar.getmembers():
                    if not member.isreg():
                        continue
                    
                    norm_name = normalize_name(member.name)
                    if norm_name in normalized_targets:
                        # Extract the file to unified output folder
                        f_in = tar.extractfile(member)
                        if f_in:
                            out_filename = os.path.basename(member.name)
                            out_path = os.path.join(EXTRACT_OUTPUT_DIR, out_filename)
                            with open(out_path, 'wb') as f_out:
                                f_out.write(f_in.read())
                            total_extracted += 1
                            
                            # Remove from targets to speed up subsequent archives
                            normalized_targets.remove(norm_name)
                            
        except Exception as e:
            print(f"❌ Error reading archive {tar_path}: {e}")
            
    # Calculate output folder size
    total_size_bytes = 0
    for root, dirs, files in os.walk(EXTRACT_OUTPUT_DIR):
        for f in files:
            fp = os.path.join(root, f)
            total_size_bytes += os.path.getsize(fp)
            
    total_size_mb = total_size_bytes / (1024 * 1024)
    
    print("\n==================================================")
    print("📋 SUMMARY METRICS")
    print("==================================================")
    print(f"Total Cases Evaluated:   {total_cases_evaluated}")
    print(f"Total Cases Matched:     {len(target_filenames)}")
    print(f"Total Cases Extracted:   {total_extracted}")
    print(f"Output Directory Size:   {total_size_mb:.2f} MB")
    print(f"Unified Output Path:     {EXTRACT_OUTPUT_DIR}")
    print("==================================================")

if __name__ == "__main__":
    filter_jurisprudence()
