import time
from pathlib import Path

import lithops

from .patches import patch_image_name_format
from .runtime import _patch_gcp_cloudrun_backend




def _worker(cmd_template: str, gcs_path: str | None) -> str:
    import subprocess
    import tempfile

    if gcs_path is None:
        cmd = cmd_template
    else:
        from google.cloud import storage

        gcs_path = gcs_path.removeprefix("gs://")
        bucket_name, blob_name = gcs_path.split("/", 1)
        client = storage.Client()
        bucket = client.bucket(bucket_name)
        blob = bucket.blob(blob_name)

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".txt", delete=False
        ) as tmp:
            tmp.write(blob.download_as_text())
            tmp_path = tmp.name

        cmd = cmd_template.replace("{INPUT}", tmp_path)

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
    gcs_paths: list[str] | None,
    output_file: Path | None,
    config: dict | None = None,
) -> None:
    # Apply monkey patches for Artifact Registry image name format and deploy_runtime error handling
    _patch_gcp_cloudrun_backend()
    patch_image_name_format()
    
    fexec = lithops.FunctionExecutor(config=config)

    iterdata = [
        {"cmd_template": cmd, "gcs_path": p}
        for p in (gcs_paths or [None])
    ]

    try:
        futures = fexec.map(_worker, iterdata)

        out_lines: list[str] = []
        pending = list(futures)

        while pending:
            fs_done, pending = fexec.wait(
                pending,
                throw_except=False,
                return_when=1,  # 1 = FIRST_COMPLETED in Lithops wait module
            )
            for fut in fs_done:
                try:
                    result = fut.result(throw_except=False)
                except Exception as exc:
                    result = f"[ERROR] {exc}"
                if result:
                    print(result)
                    out_lines.append(result)
            if pending:
                time.sleep(0.2)

        if output_file and out_lines:
            output_file.write_text("\n".join(out_lines) + "\n")
    finally:
        # Clean up Lithops resources
        fexec.clean(clean_cloudobjects=False, on_exit=True)
