import uuid
from pathlib import Path

from lithops import Storage

CHUNK_PREFIX = "wable-chunks"
LARGE_FILE_THRESHOLD = 5 * 1024 * 1024


def _make_storage(config: dict) -> Storage:
    return Storage(config=config)


def _chunk_key(run_id: str, idx: int) -> str:
    return f"{CHUNK_PREFIX}/{run_id}/chunk_{idx:04d}.txt"


def split_and_upload(
    input_file: Path,
    bucket_name: str,
    config: dict,
    lines_per_chunk: int = 100,
) -> tuple[str, list[str]]:
    run_id = uuid.uuid4().hex[:8]
    storage = _make_storage(config)
    keys: list[str] = []
    chunk_size = max(1, lines_per_chunk)
    chunk_lines: list[str] = []
    chunk_idx = 0

    with input_file.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            stripped = line.rstrip("\n")
            if stripped.strip():
                chunk_lines.append(stripped)

            if len(chunk_lines) >= chunk_size:
                key = _chunk_key(run_id, chunk_idx)
                storage.put_object(bucket_name, key, body="\n".join(chunk_lines))
                keys.append(key)
                chunk_lines = []
                chunk_idx += 1

        if chunk_lines:
            key = _chunk_key(run_id, chunk_idx)
            storage.put_object(bucket_name, key, body="\n".join(chunk_lines))
            keys.append(key)

    if not keys:
        raise ValueError(f"Input file '{input_file}' is empty.")

    return run_id, keys


def upload_file(
    input_file: Path,
    bucket_name: str,
    config: dict,
) -> tuple[str, str]:
    run_id = uuid.uuid4().hex[:8]
    key = f"{CHUNK_PREFIX}/{run_id}/{input_file.name}"
    storage = _make_storage(config)
    if input_file.stat().st_size >= LARGE_FILE_THRESHOLD:
        with input_file.open("rb") as f:
            storage.put_object(bucket_name, key, body=f)
    else:
        storage.put_object(bucket_name, key, body=input_file.read_bytes())
    return run_id, key


def delete_chunks(bucket_name: str, keys: list[str], config: dict) -> None:
    if not keys:
        return
    _make_storage(config).delete_objects(bucket_name, keys)
