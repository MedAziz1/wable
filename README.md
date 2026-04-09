# wable (وابل)

> Serverless downpour for pentesting at scale

Wable distributes workloads across hundreds of ephemeral cloud functions in parallel. Feed it any command and an input file -- wable splits it into chunks, fans them out across cloud workers, and aggregates the results. It can also broadcast a file to all workers without splitting for tools that need the full input.

Heavily inspired by [ShadowClone](https://github.com/fyoorer/ShadowClone) by [@fyoorer](https://github.com/fyoorer) -- I basically took that project and built upon it using the same core idea with a user-friendly CLI, Terraform-managed infrastructure, and a provider abstraction layer for multi-cloud support.

---

## Features

- **Massively parallel execution** -- split any input file and run commands across hundreds of cloud workers simultaneously via AWS Lambda or GCP Cloud Run
- **Docker-based runtime** -- deploy the tools you need using Docker
- **Chunk-based splitting** -- control granularity with `--split` (lines per chunk); Lithops handles concurrency
- **Broadcast mode** -- send the same file to all workers without splitting via `--no-split`
- **Extensible** -- add new cloud providers by implementing the `Provider` interface; Azure and others may be added in the future

---

## How It Works

1. **`wable init`** provisions cloud infrastructure via Terraform
2. **`wable config`** tunes performance settings (memory, workers, timeout) and configures Docker files
3. **`wable build`** builds a Docker container and pushes it to the cloud registry
4. **`wable deploy`** deploys the container as a serverless runtime (GCP Cloud Run or AWS Lambda)
5. **`wable run`** splits your input file into chunks and fans out execution:
   - Chunks are sent to cloud workers (inline for smaller runs, cloud storage fallback for larger runs)
   - Workers run the command and return output
   - Results are aggregated and printed or saved to a file
   - Bucket data is cleaned after execution by default (unless `--no-cleanup`)
6. **`wable clean`** removes deployments or destroys all cloud resources

All orchestration is handled by [Lithops](https://github.com/lithops-cloud/lithops), which manages worker invocation, concurrency limits, and progress tracking.

---

## Free Tiers

Wable attempts to leverage the free tiers of the supported providers whenever possible. However, this does not guarantee you won't incur any charges. In fact, heavy workloads will definetly incur charges over time. Running cloud functions involves additional resources beyond the free tier allowances, such as:

- **GCP**: Artifact Registry storage for Docker images and Cloud Storage
- **AWS**: ECR (Elastic Container Registry) storage for Docker images and S3 

Always monitor your usage and check the up-to-date free tier details for each cloud provider before running workloads.

### GCP Cloud Run

GCP Cloud Run offers a [free tier](https://cloud.google.com/run/pricing) that includes:

- **2 million requests/month**
- **360,000 GB-seconds of memory**
- **180,000 vCPU-seconds of compute**

GCP Cloud Storage offers a [free tier](https://cloud.google.com/storage/pricing#cloud-storage-always-free) that includes:

- **5 GB-months of Standard storage**
- **5,000 Class A operations/month** (write operations like PUT, COPY, LIST)
- **50,000 Class B operations/month** (read operations like GET, SELECT)
- **100 GB data transfer out/month** to GCP destinations

Monitor usage in the [GCP Console](https://console.cloud.google.com/billing).

### AWS Lambda

AWS Lambda offers a [free tier](https://aws.amazon.com/lambda/pricing/) that includes:

- **1 million requests/month**
- **400,000 GB-seconds of compute**

Monitor usage in the [AWS Console](https://console.aws.amazon.com/billing).

---

## Install

```bash
uv pip install -e ".[gcp]"      # For GCP Cloud Run
uv pip install -e ".[aws]"      # For AWS Lambda
uv pip install -e ".[gcp,aws]"  # For both GCP and AWS
```

**Requirements:**
- Python 3.13
- [Terraform](https://developer.hashicorp.com/terraform/install) >= 1.3
- [Docker](https://docs.docker.com/get-docker/) (for `wable build`)

**GCP-specific:**
- [gcloud CLI](https://cloud.google.com/sdk/docs/install) + `gcloud auth application-default login`

Before running wable with GCP, ensure the following APIs are enabled in your project:

- **Cloud Run API** (`run.googleapis.com`) -- Serverless compute
- **Artifact Registry API** (`artifactregistry.googleapis.com`) -- Container registry
- **Cloud Build API** (`cloudbuild.googleapis.com`) -- Docker image builds

You can enable these via the GCP Console or using gcloud:

```bash
gcloud services enable run.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com
```


**AWS-specific:**
- [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) + `aws configure`

---

## Configuration

### Performance Tuning

**Default settings:**
- GCP Cloud Run: 0.5 CPU, 512 MB memory, 400 workers, 900s timeout
- AWS Lambda: 512 MB memory, 1000 workers, 900s timeout

**Note:** GCP Cloud Run has concurrent request limits that vary by CPU allocation:
- 0.25 CPU: max 80 concurrent requests per instance, ~400 max workers recommended
- 0.5 CPU: max 80 concurrent requests per instance, ~400 max workers recommended
- 1+ CPU: higher limits possible

AWS Lambda has a maximum timeout of 15 minutes (900s). GCP Cloud Run supports timeouts up to 1 hour.

**Note:** `max_workers` limits the number of concurrent workers, not the total workers created. For large workloads, Lithops may create more instances over time, but never more than this limit simultaneously.

```bash
wable config --gcp --memory 1024 --workers 100 --timeout 1800  # Adjust settings
wable config --gcp --reset                                     # Restore defaults
```

**Note:** When config is changed (memory, workers, timeout), you only need to redeploy:
```bash
wable clean --gcp --deployments
wable deploy --gcp
```

For changes to the Dockerfile or tools script, rebuild the image first:
```bash
wable build --gcp
wable clean --gcp --deployments
wable deploy --gcp
```

### GCP Cloud Run CPU and Memory

GCP Cloud Run enforces strict CPU/memory combinations. You must match the memory to the CPU allocation:

| CPU | Minimum Memory | Maximum Memory | Free Tier Impact |
|-----|---------------|---------------|-----------------|
| 0.25 | 128 MiB | 512 MiB | 2x compute time |
| 0.5 | 256 MiB | 1 GiB | 1x compute time |
| 1 | 512 MiB | 2 GiB | 2x compute time |
| 2 | 1 GiB | 4 GiB | 4x compute time |

**Examples:**
```bash
# Light workload (default: 0.5 CPU, 512 MB)
wable config --gcp --memory 512

# Medium workload requiring more memory (e.g., dirb, zaproxy)
wable config --gcp --cpu 0.5 --memory 1024

# Heavy workload requiring even more memory
wable config --gcp --cpu 1 --memory 2048
```

After changing CPU, you must rebuild and redeploy:
```bash
wable build --gcp
wable clean --gcp --deployments
wable deploy --gcp
```

### Custom Dockerfile

You can provide your own Dockerfile or just customize the tools script:

```bash
wable config --gcp --dockerfile ./MyDockerfile
wable config --gcp --reset-dockerfile  # Revert to default
wable config --gcp --tools-script ./my-tools.sh
wable config --gcp --reset-tools-script  # Revert to default
wable config --gcp --show              # See which Dockerfile is active
```

**Dockerfile priority:**
1. Custom Dockerfile — uses your Dockerfile as-is
2. Custom tools script — bundled Dockerfile + your tools.sh
3. Default — bundled docker/ directory with default tools.sh

Custom Dockerfiles are validated for required Lithops components (lithops, gunicorn, lithops_cloudrun.zip for GCP; lithops, awslambdaric, lithops_lambda.zip for AWS).

---

## Quickstart

### GCP

```bash
wable init --gcp --id my-gcp-project-id
wable build --gcp
wable deploy --gcp
wable status --gcp
```

Options:
- `--region` -- GCP region (default: `us-central1`)
- `--bucket` -- bucket name (default: auto-generated `wable-<random>`)

### AWS

```bash
wable init --aws --id my-aws-account-id
wable build --aws
wable deploy --aws
wable status --aws
```

Options:
- `--region` -- AWS region (default: `us-east-1`)
- `--bucket` -- S3 bucket name (default: auto-generated `wable-<random>`)

### What each command does

- `wable init` creates a storage bucket, IAM roles, and container registry via Terraform
- `wable build` builds the runtime container containing the required tools and pushes it to the registry
- `wable deploy` deploys the runtime to the cloud (optional -- see note below)
- `wable status` checks if the runtime is deployed and active

**Note on auto-deployment:** The `wable run` command automatically deploys the runtime if one doesn't exist. This means you can skip `wable deploy` and go directly from `wable build` to `wable run`. 

---

## Cloud Services Used

### AWS
- **S3** - Storage for input chunks and scan results
- **ECR** - Container registry for runtime images
- **Lambda** - Serverless compute workers
- **IAM** - Access control and execution roles

### GCP
- **Cloud Storage** - Storage for input chunks and scan results
- **Artifact Registry** - Container registry for runtime images
- **Cloud Run** - Serverless compute workers
- **IAM** - Access control and service accounts

---

### 2. Ongoing workflow

**After changing the Dockerfile:**
```bash
wable build --gcp
wable clean --gcp --deployments
wable deploy --gcp
```

**Tune performance:**
```bash
wable config --gcp --memory 512 --workers 200 --timeout 1800
wable clean --gcp --deployments
wable deploy --gcp
```

---

## Running Commands

**Directory brute-force:**
```bash
wable run --gcp -c "ffuf -u https://example.com/FUZZ -w {INPUT}" -i wordlist.txt -s 500
```

**Vulnerability scanning:**
```bash
wable run --gcp -c "nuclei -u {INPUT} -silent" -i urls.txt -o findings.txt
```

**HTTP probing:**
```bash
wable run --gcp -c "httpx -l {INPUT} -silent" -i urls.txt -s 200 -o alive.txt
```

`{INPUT}` is replaced with the path to a temp file containing that worker's chunk. Use `-s` to control how many lines each worker gets (default: 100).

**Splitting:**
- `-s 1` means 1 line per chunk (e.g., 54 URLs with `-s 1` creates 54 chunks, one per worker)
- `-s 200` means 200 lines per chunk
- Default is 100 lines per chunk

**Example with 1 URL per worker:**
```bash
wable run --gcp -c "httpx -l {INPUT} -silent" -i urls.txt -s 1 -o alive.txt
```

**Broadcast mode (no splitting):**
```bash
wable run --gcp -i wordlist.txt -c "dnsx -w {INPUT} -r {NOSPLIT} -d example.com -resp -silent" --no-split resolvers.txt -w 50
```

`--no-split` broadcasts a file to all workers without splitting (e.g., resolvers). Use `{NOSPLIT}` in the command to reference the full file. Requires `-w` to set the number of workers.

---

## Cleanup

```bash
wable clean --gcp --deployments  # Remove Lithops deployments only
wable clean --aws --data          # Clean ALL data from storage (chunks, metadata, results)
wable clean --aws                 # Destroy all cloud resources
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
