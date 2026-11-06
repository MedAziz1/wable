# wable

> Serverless downpour for pentesting at scale

Wable distributes workloads across hundreds of cloud functions in parallel. Feed it any command and an input file -- it will be split into chunks, fanned out across cloud workers, and aggregats the results will be aggregated. It can also broadcast a file to all workers without splitting for tools that need the full input.

Heavily inspired by [ShadowClone](https://github.com/fyoorer/ShadowClone) by [@fyoorer](https://github.com/fyoorer) -- I basically took that project and built upon it using the same core idea with a user-friendly CLI, Terraform-managed infrastructure, and a provider abstraction layer for multi-cloud support.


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

## Install

```bash
uv tool install "wable[gcp] @ git+https://github.com/MedAziz1/wable.git"      # For GCP Cloud Run
uv tool install "wable[aws] @ git+https://github.com/MedAziz1/wable.git"      # For AWS Lambda
uv tool install "wable[gcp,aws] @ git+https://github.com/MedAziz1/wable.git"  # For both
```

**Development install:**
```bash
git clone https://github.com/MedAziz1/wable.git && cd wable
uv pip install -e ".[gcp]"      # For GCP Cloud Run
uv pip install -e ".[aws]"      # For AWS Lambda
uv pip install -e ".[gcp,aws]"  # For both
```

**Requirements:**
- Python 3.10–3.14
- [Terraform](https://developer.hashicorp.com/terraform/install) >= 1.3
- [Docker](https://docs.docker.com/get-docker/) (for `wable build`)

**GCP-specific:**
- [gcloud CLI](https://cloud.google.com/sdk/docs/install) + `gcloud auth application-default login`
- A user with sufficient permissions to create service accounts, assign IAM roles, and manage Cloud Run, Artifact Registry, and Cloud Storage resources
- Enable required APIs: `gcloud services enable run.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com`

**AWS-specific:**
- [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) + `aws configure`
- A user with sufficient permissions to create IAM users/roles with **inline** policies (no `iam:CreatePolicy` needed), S3 buckets, ECR repositories, and Lambda functions. Avoid using the root account.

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
wable init --aws
wable build --aws
wable deploy --aws
wable status --aws
```

Options:
- `--region` -- AWS region (default: `us-east-1`)
- `--bucket` -- S3 bucket name (default: auto-generated `wable-<random>`)
- `--profile` -- AWS shared credentials profile to provision with (AWS only)
- `--id` -- optional, informational only; wable operates in whatever account your credentials resolve to

**AWS profiles:** by default wable uses your machine's default credential chain. To target a specific named profile, pass it at init:

```bash
wable init --aws --profile my-profile
```

The profile is saved in `~/.wable/state.json` and reused automatically by `wable clean` (terraform destroy + boto3 cleanup), so later commands don't need it. Precedence: saved profile > `AWS_PROFILE` env var > default chain. Note this only affects *provisioning* — worker execution always runs as the dedicated `wable-runner` IAM user that `wable init` creates, regardless of profile.

### What each command does

- `wable init` creates a storage bucket, IAM roles, and container registry via Terraform
- `wable build` builds the runtime container containing the required tools and pushes it to the registry
- `wable deploy` deploys the runtime to the cloud
- `wable status` checks if the runtime is deployed and active

## Running Commands

**Directory brute-force:**
```bash
wable run --gcp -c "ffuf -u https://example.com/FUZZ -w {INPUT}" -i wordlist.txt -s 500
```

**Vulnerability scanning:**
```bash
wable run --gcp -c "nuclei -u {INPUT}" -i urls.txt -o findings.txt
```

**HTTP probing:**
```bash
wable run --gcp -c "httpx -l {INPUT}" -i urls.txt -s 200 -o alive.txt
```

`{INPUT}` is replaced with the path to a temp file containing that worker's chunk. Use `-s` to control how many lines each worker gets (default: 100).

**Broadcast mode (no splitting):**
```bash
wable run --gcp -i wordlist.txt -c "dnsx -w {INPUT} -r {NOSPLIT} -d example.com -resp" --no-split resolvers.txt -w 50
```

`--no-split` broadcasts a file to all workers without splitting (e.g., resolvers). Use `{NOSPLIT}` in the command to reference the full file. Use `-w` to cap the number of concurrent workers.

---

## Configuration

### Performance Tuning

**Default settings:**
- GCP Cloud Run: 0.5 CPU, 512 MB memory, 400 workers, 900s timeout
- AWS Lambda: 512 MB memory, 1000 workers, 900s timeout

```bash
wable config --gcp --memory 1024 --workers 100 --timeout 1800  # Adjust settings
wable config --gcp --cpu 0.5 --memory 1024                     # Set CPU (GCP only)
wable config --gcp --show                                      # View current config
```

After changing config, redeploy the runtime:
```bash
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
```



## Cleanup

```bash
wable clean --gcp --deployments  # Remove Lithops deployments only
wable clean --aws --data          # Clean ALL data from storage (chunks, metadata, results)
wable clean --aws                 # Destroy all cloud resources
```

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

## Free Tiers

Wable attempts to leverage the free tiers of the supported providers whenever possible. However, heavy workloads will incur charges. Always monitor your usage:

- **GCP**: [Cloud Run pricing](https://cloud.google.com/run/pricing) | [Cloud Storage pricing](https://cloud.google.com/storage/pricing#cloud-storage-always-free)
- **AWS**: [Lambda pricing](https://aws.amazon.com/lambda/pricing/)


## Credits

- Credits to [ShadowClone](https://github.com/fyoorer/ShadowClone) by [@fyoorer](https://github.com/fyoorer)
- [Lithops](https://github.com/lithops-cloud/lithops) -- the multi-cloud serverless computing framework that powers wable's execution engine


## Disclaimer

This tool is provided for **authorized security testing and educational purposes only**. You are solely responsible for ensuring you have explicit permission to test any target. Unauthorized use of this tool against systems you do not own or have written authorization to test is illegal and unethical. The authors assume no liability for misuse or damage caused by this tool.
