import uuid
from pathlib import Path

from lithops import Storage

CHUNK_PREFIX = "wable-chunks"


def split_and_upload(
    input_file: Path,
    bucket_name: str,
    config: dict,
    lines_per_chunk: int = 100,
) -> tuple[str, list[str]]:
    lines = input_file.read_text().splitlines()
    lines = [line for line in lines if line.strip()]

    if not lines:
        raise ValueError(f"Input file '{input_file}' is empty.")

    chunk_size = max(1, lines_per_chunk)
    chunks = [lines[i : i + chunk_size] for i in range(0, len(lines), chunk_size)]

    run_id = uuid.uuid4().hex[:8]
    storage = Storage(config=config)
    keys: list[str] = []

    for idx, chunk in enumerate(chunks):
        key = f"{CHUNK_PREFIX}/{run_id}/chunk_{idx:04d}.txt"
        storage.put_object(bucket_name, key, body="\n".join(chunk))
        keys.append(key)

    return run_id, keys


def upload_file(
    input_file: Path,
    bucket_name: str,
    config: dict,
) -> tuple[str, str]:
    run_id = uuid.uuid4().hex[:8]
    key = f"{CHUNK_PREFIX}/{run_id}/{input_file.name}"
    storage = Storage(config=config)
    storage.put_object(bucket_name, key, body=input_file.read_bytes())
    return run_id, key


def delete_chunks(bucket_name: str, keys: list[str], config: dict) -> None:
    if not keys:
        return
    storage = Storage(config=config)
    storage.delete_objects(bucket_name, keys)
