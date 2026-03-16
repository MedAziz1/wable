import math
import uuid
from pathlib import Path

from google.cloud import storage


def split_and_upload(
    input_file: Path,
    bucket_name: str,
    workers: int,
    lines_per_chunk: int | None = None,
) -> list[str]:
    lines = input_file.read_text().splitlines()
    lines = [line for line in lines if line.strip()]

    if not lines:
        raise ValueError(f"Input file '{input_file}' is empty.")

    if lines_per_chunk:
        chunk_size = lines_per_chunk
    else:
        chunk_size = max(1, math.ceil(len(lines) / workers))

    chunks = [lines[i : i + chunk_size] for i in range(0, len(lines), chunk_size)]

    run_id = uuid.uuid4().hex[:8]
    client = storage.Client()
    bucket = client.bucket(bucket_name)
    gcs_paths: list[str] = []

    for idx, chunk in enumerate(chunks):
        blob_name = f"wable-chunks/{run_id}/chunk_{idx:04d}.txt"
        blob = bucket.blob(blob_name)
        blob.upload_from_string("\n".join(chunk))
        gcs_paths.append(f"gs://{bucket_name}/{blob_name}")

    return gcs_paths


def delete_chunks(gcs_paths: list[str]) -> None:
    if not gcs_paths:
        return
    client = storage.Client()
    for path in gcs_paths:
        path = path.removeprefix("gs://")
        bucket_name, blob_name = path.split("/", 1)
        bucket = client.bucket(bucket_name)
        blob = bucket.blob(blob_name)
        try:
            blob.delete()
        except Exception:
            pass
