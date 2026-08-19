from dataclasses import dataclass
from pathlib import Path

from lithops import FunctionExecutor


@dataclass(slots=True)
class WorkerArgs:
    cmd_template: str
    chunk_data: bytes | None = None
    bucket_name: str | None = None
    chunk_key: str | None = None
    nosplit_data: bytes | None = None


def _worker(args: WorkerArgs, storage) -> str:
    import subprocess
    import tempfile

    if args.chunk_data is not None:
        with tempfile.NamedTemporaryFile(mode="wb", suffix=".txt", delete=False) as tmp:
            tmp.write(args.chunk_data)
            tmp_path = tmp.name
        cmd = args.cmd_template.replace("{INPUT}", tmp_path)
    elif args.chunk_key is not None:
        data = storage.get_object(args.bucket_name, args.chunk_key)
        with tempfile.NamedTemporaryFile(mode="wb", suffix=".txt", delete=False) as tmp:
            tmp.write(data)
            tmp_path = tmp.name
        cmd = args.cmd_template.replace("{INPUT}", tmp_path)
    else:
        cmd = args.cmd_template

    if args.nosplit_data is not None:
        with tempfile.NamedTemporaryFile(mode="wb", suffix=".txt", delete=False) as tmp:
            tmp.write(args.nosplit_data)
            nosplit_path = tmp.name
        cmd = cmd.replace("{NOSPLIT}", nosplit_path)

    result = subprocess.run(
        cmd,
        shell=True,
        capture_output=True,
        text=True,
        check=False,
    )
    output = result.stdout
    if result.stderr:
        output += result.stderr
    return output.strip()


def run_command(
    cmd: str,
    output_file: Path | None,
    config: dict | None = None,
    chunks: list[bytes] | None = None,
    bucket_name: str | None = None,
    chunk_keys: list[str] | None = None,
    nosplit_data: bytes | None = None,
    no_cleanup: bool = False,
) -> None:
    fexec = FunctionExecutor(config=config)

    if chunks is not None:
        iterdata = [
            {
                "args": WorkerArgs(
                    cmd_template=cmd, chunk_data=c, nosplit_data=nosplit_data
                )
            }
            for c in chunks
        ]
    elif chunk_keys is not None:
        iterdata = [
            {
                "args": WorkerArgs(
                    cmd_template=cmd,
                    bucket_name=bucket_name,
                    chunk_key=k,
                    nosplit_data=nosplit_data,
                )
            }
            for k in chunk_keys
        ]
    else:
        iterdata = [{"args": WorkerArgs(cmd_template=cmd, nosplit_data=nosplit_data)}]

    try:
        fexec.map(_worker, iterdata)
        results = fexec.get_result()
        out_lines = [r for r in results if r]

        for line in out_lines:
            print(line)

        if output_file and out_lines:
            output_file.write_text("\n".join(out_lines) + "\n")
    finally:
        fexec.clean(clean_cloudobjects=not no_cleanup, on_exit=True)
