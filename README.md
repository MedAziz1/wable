# wable (وابل)

> Serverless downpour for pentesting at scale

Wable distributes workloads across hundreds of ephemeral cloud functions in parallel. Feed it any command and an input file -- wable splits it into chunks, fans them out across cloud workers, and aggregates the results. It can also broadcast a file to all workers without splitting for tools that need the full input.

Heavily inspired by [ShadowClone](https://github.com/fyoorer/ShadowClone) by [@fyoorer](https://github.com/fyoorer) -- I basically took that project and built upon it using the same core idea with a user-friendly CLI, Terraform-managed infrastructure, and a provider abstraction layer for multi-cloud support.

---

## Features

- **Massively parallel execution** -- split any input file and run commands across hundreds of cloud workers simultaneously
- **Pre-installed pentesting tools** -- ffuf, nuclei, httpx, feroxbuster baked into the runtime container
- **Chunk-based splitting** -- control granularity with `--split` (lines per chunk); Lithops handles concurrency
- **Broadcast mode** -- send the same file to all workers without splitting via `--no-split`
- **Provider-agnostic core** -- storage, runner, and runtime logic are decoupled from any specific cloud provider
- **GCP Cloud Run** -- first-class support with Terraform-managed infrastructure
- **AWS Lambda** -- first-class support with Terraform-managed infrastructure
- **Extensible** -- add new cloud providers by implementing the `Provider` interface

---

## How It Works

1. **`wable init`** provisions cloud infrastructure (storage bucket, service account, container registry) via Terraform
2. **`wable build`** builds a Docker container with pentesting tools and pushes it to the cloud registry
3. **`wable deploy`** deploys the container as a serverless runtime (GCP Cloud Run or AWS Lambda)
4. **`wable run`** splits your input file into chunks, uploads them to cloud storage, and fans out execution:
   - Each chunk is sent to a separate cloud worker
   - Workers download their chunk, run the command, and return output
   - Results are aggregated and printed or saved to a file
   - Chunks are cleaned up automatically after execution

All orchestration is handled by [Lithops](https://github.com/lithops-cloud/lithops), which manages worker invocation, concurrency limits, and progress tracking.

---

## Free Tiers

### GCP Cloud Run

GCP Cloud Run offers a generous [free tier](https://cloud.google.com/run/pricing) that includes:

- **2 million requests/month**
- **360,000 GB-seconds of memory**
- **180,000 vCPU-seconds of compute**

Monitor usage in the [GCP Console](https://console.cloud.google.com/billing).

### AWS Lambda

AWS Lambda offers a [free tier](https://aws.amazon.com/lambda/pricing/) that includes:

- **1 million requests/month**
- **400,000 GB-seconds of compute**

Monitor usage in the [AWS Console](https://console.aws.amazon.com/billing).

---

## Install

```bash
uv pip install -e ".[gcp]"   # For GCP Cloud Run
uv pip install -e ".[aws]"   # For AWS Lambda
```

**Requirements:**
- Python 3.10-3.13
- [Terraform](https://developer.hashicorp.com/terraform/install) >= 1.3
- [Docker](https://docs.docker.com/get-docker/) (for `wable build`)

**GCP-specific:**
- [gcloud CLI](https://cloud.google.com/sdk/docs/install) + `gcloud auth application-default login`

**AWS-specific:**
- [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) + `aws configure`

---

## Configuration

### Performance Tuning

**Default settings:** 512 MB memory, 800 workers, 900s timeout

```bash
wable config --memory 1024 --workers 100 --timeout 1800  # Max memory/timeout, min workers
wable config --reset                                     # Restore defaults (512/800/900)
```

### Custom Dockerfile

You can provide your own Dockerfile for the runtime container:

```bash
wable config --dockerfile ./MyDockerfile
wable config --reset-dockerfile  # Revert to default
wable config --show              # See which Dockerfile is active
```

The custom Dockerfile will be validated for required Lithops components (lithops, gunicorn, lithops_cloudrun.zip).

### Custom Lithops Config

You can also provide your own `~/.lithops/config` file. Wable will merge its settings with your existing configuration, allowing you to:

- Set custom storage backends (S3, Azure, etc.)
- Override Lithops behavior
- Use multiple compute backends

---

## Quickstart

### GCP

```bash
wable init --project my-gcp-project-id
wable build
wable deploy
wable status
```

Options:
- `--region` -- GCP region (default: `us-central1`)
- `--bucket` -- bucket name (default: auto-generated `wable-<random>`)

### AWS

```bash
wable init --provider aws --project my-aws-account
wable build --provider aws
wable deploy --provider aws
wable status --provider aws
```

Options:
- `--region` -- AWS region (default: `us-east-1`)
- `--bucket` -- S3 bucket name (default: auto-generated `wable-<random>`)

### What each command does

- `wable init` creates a storage bucket, IAM roles, and container registry via Terraform
- `wable build` builds the runtime container containing the required tools and pushes it to the registry
- `wable deploy` deploys the runtime to the cloud
- `wable status` checks if the runtime is deployed and active

### 2. Ongoing workflow

**After changing the Dockerfile:**
```bash
wable build
wable clean --deployments
wable deploy
```

**Tune performance:**
```bash
wable config --memory 512 --workers 200 --timeout 1800
wable clean --deployments
wable deploy
```

---

## Running Commands

**Directory brute-force:**
```bash
wable run -c "ffuf -u https://example.com/FUZZ -w {INPUT}" -i wordlist.txt -s 500
```

**Vulnerability scanning:**
```bash
wable run -c "nuclei -u {INPUT} -silent" -i urls.txt -o findings.txt
```

**HTTP probing:**
```bash
wable run -c "httpx -l {INPUT} -silent" -i urls.txt -s 200 -o alive.txt
```

`{INPUT}` is replaced with the path to a temp file containing that worker's chunk. Use `-s` to control how many lines each worker gets (default: 100).

**Broadcast mode (no splitting):**
```bash
wable run -c "hashcat -m 0 {INPUT} -a 0" --no-split rockyou.txt -w 50
```

`--no-split` uploads the file once and gives every worker the full file. Requires `-w` to set the number of workers.

---

## Cleanup

```bash
wable clean --deployments  # Remove Lithops deployments only
wable clean                # Destroy all cloud resources
```

---

## Command Reference

```
wable init   --project PROJECT [--region REGION] [--bucket BUCKET] [--provider PROVIDER]
wable build  [--provider PROVIDER]
wable deploy [--provider PROVIDER]
wable status [--provider PROVIDER]
wable run    --cmd CMD [-i INPUT] [-s LINES_PER_CHUNK] [--no-split FILE] [-w WORKERS] [-o OUTPUT]
wable config [--memory MB] [--timeout SEC] [--workers NUM] [--log-level LEVEL] [--dockerfile PATH] [--reset-dockerfile] [--reset] [--show]
wable clean  [--provider PROVIDER] [--deployments] [--chunks]
```

---

## Adding a Provider

Implement the `Provider` interface in `src/wable/providers/base.py`:

```python
class MyProvider(Provider):
    def init(self, project_id, region, bucket_name) -> dict: ...
    def clean(self, state) -> None: ...
    def lithops_config(self, state) -> dict: ...
    def apply_patches(self) -> None: ...
    def build_image(self, state) -> str: ...
    def push_image(self, state) -> None: ...
```

Register it in `cli.py`'s `PROVIDERS` dict.

---

## Credits

- Credits to [ShadowClone](https://github.com/fyoorer/ShadowClone) by [@fyoorer](https://github.com/fyoorer)
- [Lithops](https://github.com/lithops-cloud/lithops) -- the multi-cloud serverless computing framework that powers wable's execution engine


## Disclaimer

This tool is provided for **authorized security testing and educational purposes only**. You are solely responsible for ensuring you have explicit permission to test any target. Unauthorized use of this tool against systems you do not own or have written authorization to test is illegal and unethical. The authors assume no liability for misuse or damage caused by this tool.
