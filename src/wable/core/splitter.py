import uuid
from pathlib import Path

from lithops import Storage

CHUNK_PREFIX = "wable-chunks"
LARGE_FILE_THRESHOLD = 5 * 1024 * 1024


def split_and_upload(
    input_file: Path,
    bucket_name: str,
    config: dict,
    lines_per_chunk: int = 100,
) -> tuple[str, list[str]]:
    run_id = uuid.uuid4().hex[:8]
    storage = Storage(config=config)
    keys: list[str] = []
    chunk_lines: list[str] = []
    chunk_idx = 0

    def _flush_chunk():
        nonlocal chunk_idx
        key = f"{CHUNK_PREFIX}/{run_id}/chunk_{chunk_idx:04d}.txt"
        storage.put_object(bucket_name, key, body="\n".join(chunk_lines))
        keys.append(key)
        chunk_idx += 1

    with input_file.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            stripped = line.rstrip("\n")
            if stripped.strip():
                chunk_lines.append(stripped)

            if len(chunk_lines) >= lines_per_chunk:
                _flush_chunk()
                chunk_lines = []

        if chunk_lines:
            _flush_chunk()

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
    is_large = input_file.stat().st_size >= LARGE_FILE_THRESHOLD
    body = input_file.open("rb") if is_large else input_file.read_bytes()
    Storage(config=config).put_object(bucket_name, key, body=body)
    return run_id, key


def split_file(input_file: Path, lines_per_chunk: int = 100) -> list[bytes]:
    chunks: list[bytes] = []
    chunk_lines: list[str] = []

    with input_file.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            stripped = line.rstrip("\n")
            if stripped.strip():
                chunk_lines.append(stripped)
            if len(chunk_lines) >= lines_per_chunk:
                chunks.append("\n".join(chunk_lines).encode())
                chunk_lines = []
        if chunk_lines:
            chunks.append("\n".join(chunk_lines).encode())

    if not chunks:
        raise ValueError(f"Input file '{input_file}' is empty.")
    return chunks


def read_file_bytes(input_file: Path) -> bytes:
    return input_file.read_bytes()


def delete_chunks(bucket_name: str, keys: list[str], config: dict) -> None:
    if keys:
        Storage(config=config).delete_objects(bucket_name, keys)
