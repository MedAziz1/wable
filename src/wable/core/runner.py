import sys
from dataclasses import dataclass
from pathlib import Path

import cloudpickle
from lithops import FunctionExecutor

# Ship this module's objects (_worker, WorkerArgs) pickled BY VALUE — code inline
# in the job payload — so workers need no wable package installed or uploaded.
# Job payloads stay a few KB; no module bundle is transmitted at all.
cloudpickle.register_pickle_by_value(sys.modules[__name__])


class CloudRunInvokeError(RuntimeError):
    """Non-2xx response from the Cloud Run job proxy."""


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

    tmp_paths: list[str] = []

    def _materialize(data: bytes) -> str:
        with tempfile.NamedTemporaryFile(mode="wb", suffix=".txt", delete=False) as tmp:
            tmp.write(data)
        tmp_paths.append(tmp.name)
        return tmp.name

    if args.chunk_data is not None:
        cmd = args.cmd_template.replace("{INPUT}", _materialize(args.chunk_data))
    elif args.chunk_key is not None:
        data = storage.get_object(args.bucket_name, args.chunk_key)
        cmd = args.cmd_template.replace("{INPUT}", _materialize(data))
    else:
        cmd = args.cmd_template

    if args.nosplit_data is not None:
        cmd = cmd.replace("{NOSPLIT}", _materialize(args.nosplit_data))

    # Warm Lambda containers are reused across invocations; leftover chunk
    # files would grow /tmp until the ephemeral cap.
    try:
        result = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        import os

        for path in tmp_paths:
            try:
                os.unlink(path)
            except OSError:
                pass

    output = result.stdout
    if result.stderr:
        output += result.stderr
    return output.strip()


def _patch_invoke_timeout(config: dict | None) -> None:
    """Align the gcp_cloudrun client invoke timeout with the runtime timeout.

    lithops 3.7.0 hardcodes timeout=120 in GCPCloudRunBackend.invoke(), but the
    proxy runs the job synchronously inside the request — any chunk longer than
    120s false-fails client-side with ReadTimeout while completing server-side.
    The invoke must out-wait the longest legal job: runtime_timeout + buffer.
    """
    if not config or config.get("lithops", {}).get("backend") != "gcp_cloudrun":
        return
    timeout = int(config.get("gcp_cloudrun", {}).get("runtime_timeout", 900)) + 30
    from lithops.serverless.backends.gcp_cloudrun import cloudrun

    if getattr(cloudrun.GCPCloudRunBackend.invoke, "_wable_patched", False):
        return

    def invoke(self, runtime_name, runtime_memory, payload, return_result=False):
        # lithops 3.7.0 invoke() (pinned dependency), only the timeout differs
        import json as _json

        import requests as _requests

        route = payload.get("service_route", "/")
        img_name = self._format_image_name(runtime_name)
        service_name = self._format_service_name(img_name, runtime_memory)
        service_url, id_token = self._get_url_and_token(service_name)
        headers = {
            "Authorization": f"Bearer {id_token}",
            "Content-Type": "application/json",
        }
        response = _requests.post(
            service_url + route,
            data=_json.dumps(payload, default=str),
            headers=headers,
            timeout=timeout,
        )
        if response.status_code in (200, 202):
            data = response.json()
            return data if return_result else data["activationId"]
        raise CloudRunInvokeError(response.text)

    invoke._wable_patched = True
    cloudrun.GCPCloudRunBackend.invoke = invoke


def run_command(
    cmd: str,
    output_file: Path | None,
    config: dict | None = None,
    chunks: list[bytes] | None = None,
    bucket_name: str | None = None,
    chunk_keys: list[str] | None = None,
    nosplit_data: bytes | None = None,
    no_cleanup: bool = False,
    # None (default): upload no modules — _worker ships by value. Pass ["wable"]
    # to fall back to a whitelisted module upload if by-value ever breaks.
    include_modules: list[str] | None = None,
) -> None:
    _patch_invoke_timeout(config)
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
        fexec.map(_worker, iterdata, include_modules=include_modules)
        results = fexec.get_result()
        out_lines = [r for r in results if r]

        for line in out_lines:
            print(line)

        if output_file and out_lines:
            output_file.write_text("\n".join(out_lines) + "\n")
    finally:
        fexec.clean(clean_cloudobjects=not no_cleanup, on_exit=True)
