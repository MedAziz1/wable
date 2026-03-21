# wable (وابل)

> Serverless downpour for pentesting at scale

Wable distributes pentesting workloads across ephemeral cloud functions in parallel. Feed it a wordlist, a list of targets, or any line-delimited input and it fans out the work across N cloud workers simultaneously — inspired by [ShadowClone](https://github.com/fyoorer/ShadowClone), redesigned for multi-cloud support.

**Provider support:** GCP Cloud Run with GCP SDK integration — AWS/Azure extensible via the provider abstraction layer.

---

## Install

```bash
uv pip install -e .
```

**Requirements:**
- Python 3.10-3.13
- [Terraform](https://developer.hashicorp.com/terraform/install) >= 1.3
- [Docker](https://docs.docker.com/get-docker/) (for `wable build`)
- [gcloud CLI](https://cloud.google.com/sdk/docs/install) + `gcloud auth application-default login`

---

## Quickstart

### 1. First-time setup

```bash
# Install Wable
uv pip install -e .

# Provision cloud infrastructure (one-time)
wable init --project my-gcp-project-id

# Build and push the runtime container
wable build

# Deploy the runtime to the cloud
wable deploy

# Check runtime status
wable status

# Run commands across workers
wable run --cmd "curl -s {INPUT}" --input targets.txt --workers 100
```

**What happens:**
- `wable init` creates GCS bucket, service account, and Artifact Registry via Terraform
- `wable build` builds container with pentesting tools and pushes to cloud registry
- `wable deploy` deploys the runtime container to Cloud Run (ready to receive work)
- `wable status` checks if the runtime is deployed and active
- All steps generate/update `~/.lithops/config` for Lithops

Options:
- `--region` — GCP region (default: `us-central1`)
- `--bucket` — GCS bucket name (default: auto-generated `wable-<random>`)

### 2. Run commands

**Distribute a wordlist across workers:**
```bash
wable run --cmd "ffuf -u https://{INPUT}/FUZZ -w /usr/share/wordlists/common.txt" --input targets.txt --workers 20
```

**Vulnerability scanning:**
```bash
wable run --cmd "nuclei -u {INPUT} -silent" --input urls.txt --workers 10
```

**HTTP probing:**
```bash
wable run --cmd "httpx -l {INPUT} -silent" --input urls.txt --workers 50 --output alive.txt
```

**Directory brute-force with feroxbuster:**
```bash
wable run --cmd "feroxbuster -u https://{INPUT} -w /usr/share/wordlists/common.txt -q" \
  --input hosts.txt -w 20
```

`{INPUT}` in the command template is replaced with the path to a temp file containing that worker's chunk of the input.

### 3. Ongoing workflow

**After changing Dockerfile:**
```bash
wable build                    # Rebuild container with new tools
wable clean --deployments      # Remove old deployment
wable deploy                   # Deploy new runtime
```

**After changing performance settings:**
```bash
wable config --memory 512 --workers 200  # Tune performance
wable build                              # Apply config changes
wable clean --deployments                # Remove old deployment  
wable deploy                             # Deploy new runtime
```

**Run more commands:**
```bash
wable run --cmd "nuclei -u {INPUT}" -i targets.txt
```

### 4. Cleanup

```bash
wable clean --deployments  # Only remove Lithops deployments (keep infrastructure)
wable clean                # Destroy all cloud resources
```

> **Important:** After rebuilding the container image (`wable build`), you must clean the old deployment with `wable clean --deployments` before redeploying. This ensures the new image is used instead of the cached deployment.

---

## Configuration

### Performance Tuning

Adjust Cloud Run worker settings for different scanning scenarios:

```bash
# Light scanning (more workers, less memory)
wable config --memory 256 --workers 800

# Heavy scanning (fewer workers, more memory) 
wable config --memory 512 --workers 200

# Memory-intensive tools
wable config --memory 1024 --workers 100
```

### Reset Configuration
```bash
wable config --reset  # Restore default settings
```

---

## Command Reference

```
wable init   --project PROJECT [--region REGION] [--bucket BUCKET] [--provider PROVIDER]
wable build  [--provider PROVIDER]
wable run    --cmd CMD [-i INPUT] [-s LINES_PER_CHUNK] [-w WORKERS] [-o OUTPUT]
wable config [--memory MB] [--timeout SEC] [--workers NUM] [--log-level LEVEL] [--reset]
wable clean  [--provider PROVIDER] [--deployments]
```

---

## Adding a Provider

Implement `src/wable/providers/base.py`:

```python
class MyProvider(Provider):
    def init(self, project_id, region, bucket_name) -> dict: ...
    def clean(self, state) -> None: ...
    def lithops_config(self, state) -> dict: ...
```

Register it in `cli.py`'s `PROVIDERS` dict.