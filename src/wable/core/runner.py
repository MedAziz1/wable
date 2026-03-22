from dataclasses import dataclass
from pathlib import Path

import lithops


@dataclass
class WorkerArgs:
    cmd_template: str
    bucket_name: str | None
    chunk_key: str | None


def _worker(args: WorkerArgs, storage) -> str:
    import subprocess
    import tempfile

    if args.chunk_key is None:
        cmd = args.cmd_template
    else:
        data = storage.get_object(args.bucket_name, args.chunk_key)
        with tempfile.NamedTemporaryFile(mode="wb", suffix=".txt", delete=False) as tmp:
            tmp.write(data)
            tmp_path = tmp.name
        cmd = args.cmd_template.replace("{INPUT}", tmp_path)

    result = subprocess.run(
        cmd,
        shell=True,
        capture_output=True,
        text=True,
    )
    output = result.stdout
    if result.stderr:
        output += result.stderr
    return output.strip()


def run_command(
    cmd: str,
    bucket_name: str | None,
    chunk_keys: list[str] | None,
    output_file: Path | None,
    config: dict | None = None,
) -> None:
    fexec = lithops.FunctionExecutor(config=config)

    iterdata = [
        {"args": WorkerArgs(cmd_template=cmd, bucket_name=bucket_name, chunk_key=k)}
        for k in (chunk_keys or [None])
    ]

    try:
        fexec.map(_worker, iterdata)
        results = fexec.get_result()

        if not isinstance(results, list):
            results = [results]

        out_lines = [r for r in results if r]

        for line in out_lines:
            print(line)

        if output_file and out_lines:
            output_file.write_text("\n".join(out_lines) + "\n")
    finally:
        fexec.clean(clean_cloudobjects=False, on_exit=True)
