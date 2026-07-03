import os
import sys
import boto3
from botocore.config import Config
from botocore import UNSIGNED

# Dynamic configuration variables
METADATA_DIR = "./vanga_bulk/metadata"
TAR_DIR = "./vanga_bulk/tar_files"
BUCKET_NAME = "indian-supreme-court-judgments"
START_YEAR = 1990
END_YEAR = 2000

def get_s3_client():
    """Create an unsigned S3 client for public bucket access."""
    return boto3.client('s3', config=Config(signature_version=UNSIGNED))

def download_file(s3_client, bucket, key, local_path):
    """Download a single S3 object to local path in a memory-safe, chunked manner."""
    os.makedirs(os.path.dirname(local_path), exist_ok=True)
    temp_local_path = local_path + ".tmp"
    try:
        print(f"📥 Downloading: s3://{bucket}/{key}")
        response = s3_client.get_object(Bucket=bucket, Key=key)
        total_length = response.get('ContentLength', 0)
        downloaded = 0
        
        with open(temp_local_path, 'wb') as f:
            for chunk in response['Body'].iter_chunks(chunk_size=1024 * 1024):  # 1MB chunks
                f.write(chunk)
                downloaded += len(chunk)
                if total_length:
                    percent = (downloaded / total_length) * 100
                    sys.stdout.write(f"\r   Progress: {percent:.1f}% ({downloaded / (1024*1024):.1f}/{total_length / (1024*1024):.1f} MB)")
                    sys.stdout.flush()
        print(f"\n   Saved to {local_path}")
        os.rename(temp_local_path, local_path)
    except Exception as e:
        if os.path.exists(temp_local_path):
            os.remove(temp_local_path)
        print(f"\n❌ Error downloading s3://{bucket}/{key}: {e}")
        raise e

def fetch_year_data(year):
    """Fetch raw tar files and metadata parquet files for a specific year."""
    print(f"\n--- Processing Year {year} ---")
    s3 = get_s3_client()
    
    # 1. Download Parquet metadata
    metadata_prefix = f"metadata/parquet/year={year}/"
    print(f"Listing metadata under prefix: {metadata_prefix}")
    metadata_paginator = s3.get_paginator('list_objects_v2')
    metadata_pages = metadata_paginator.paginate(Bucket=BUCKET_NAME, Prefix=metadata_prefix)
    
    metadata_keys = []
    for page in metadata_pages:
        if 'Contents' in page:
            for obj in page['Contents']:
                if not obj['Key'].endswith('/'):
                    metadata_keys.append(obj['Key'])
                    
    print(f"Found {len(metadata_keys)} metadata parquet file(s).")
    for key in metadata_keys:
        # Reconstruct path inside local metadata directory
        rel_path = key[len("metadata/parquet/"):]
        local_path = os.path.join(METADATA_DIR, rel_path)
        download_file(s3, BUCKET_NAME, key, local_path)

    # 2. Download Raw tar files
    tar_prefix = f"data/tar/year={year}/english/"
    print(f"Listing raw text tars under prefix: {tar_prefix}")
    tar_paginator = s3.get_paginator('list_objects_v2')
    tar_pages = tar_paginator.paginate(Bucket=BUCKET_NAME, Prefix=tar_prefix)
    
    tar_keys = []
    for page in tar_pages:
        if 'Contents' in page:
            for obj in page['Contents']:
                if not obj['Key'].endswith('/'):
                    tar_keys.append(obj['Key'])
                    
    print(f"Found {len(tar_keys)} raw text tar file(s).")
    for key in tar_keys:
        # Reconstruct path inside local tar_files directory
        rel_path = key[len("data/tar/"):]
        local_path = os.path.join(TAR_DIR, rel_path)
        download_file(s3, BUCKET_NAME, key, local_path)

def main():
    print(f"Starting bulk download for years {START_YEAR} to {END_YEAR}...")
    for year in range(START_YEAR, END_YEAR + 1):
        fetch_year_data(year)
    print("\n✅ Bulk download completed successfully!")

if __name__ == "__main__":
    main()
