# wable (وابل)

> Serverless downpour for pentesting at scale

Wable distributes pentesting workloads across ephemeral cloud functions in parallel. Feed it a wordlist, a list of targets, or any line-delimited input and it fans out the work across N cloud workers simultaneously — inspired by [ShadowClone](https://github.com/fyoorer/ShadowClone), redesigned for multi-cloud support.

**Provider support:** GCP Cloud Functions (MVP) — AWS/Azure extensible via the provider abstraction layer.

---

## Install

```bash
uv pip install -e .
```

**Requirements:**
- Python 3.10+
- [Terraform](https://developer.hashicorp.com/terraform/install) >= 1.3
- [Docker](https://docs.docker.com/get-docker/) (for `wable build`)
- [gcloud CLI](https://cloud.google.com/sdk/docs/install) + `gcloud auth application-default login`

---

## Quickstart

### 1. Provision resources

```bash
wable init --project my-gcp-project-id
```

Creates GCS bucket, service account, and Artifact Registry repository via Terraform. Writes `~/.lithops/config`.

Options:
- `--region` — GCP region (default: `us-central1`)
- `--bucket` — GCS bucket name (default: auto-generated `wable-<random>`)

### 2. Build and push the runtime image

```bash
wable build
```

Builds a Docker image with ffuf, nuclei, httpx, subfinder, dnsx, and feroxbuster pre-installed and pushes it to Artifact Registry. Re-run this whenever you update `docker/Dockerfile`.

### 3. Run a command

**Single command (no input):**
```bash
wable run --cmd "whoami"
```

**Distribute a wordlist across 20 workers:**
```bash
wable run --cmd "subfinder -dL {INPUT} -silent" --input targets.txt --workers 20
```

**DNS bruteforce with fixed chunk size:**
```bash
wable run --cmd "dnsx -l {INPUT} -silent" --input wordlist.txt --split 500
```

**Directory brute-force with feroxbuster:**
```bash
wable run --cmd "feroxbuster -u https://{INPUT} -w /usr/share/wordlists/dirb/common.txt -q" \
  --input hosts.txt -w 20
```

**Save aggregated output:**
```bash
wable run --cmd "httpx -l {INPUT} -silent" --input hosts.txt -w 50 --output alive.txt
```

`{INPUT}` in the command template is replaced with the path to a temp file containing that worker's chunk of the input.

### 4. Destroy resources

```bash
wable clean
```

---

## Command Reference

```
wable init   --project PROJECT [--region REGION] [--bucket BUCKET] [--provider PROVIDER]
wable build  [--provider PROVIDER]
wable run    --cmd CMD [-i INPUT] [-s LINES_PER_CHUNK] [-w WORKERS] [-o OUTPUT]
wable clean  [--provider PROVIDER]
```

---

## Project Structure

```
wable/
├── docker/
│   └── Dockerfile              # Cloud Functions 2nd gen runtime (ffuf, nuclei, httpx, subfinder, dnsx, feroxbuster)
├── src/wable/
│   ├── cli.py                  # Click CLI entry point
│   ├── config.py               # State + Lithops config management
│   ├── core/
│   │   ├── runner.py           # Lithops executor + streaming results
│   │   └── splitter.py         # Input chunking + GCS upload
│   └── providers/
│       ├── base.py             # Abstract Provider interface
│       └── gcp.py              # GCP implementation (Terraform + Lithops)
└── terraform/
    ├── main.tf                 # GCS bucket, SA, Artifact Registry repo, APIs
    ├── variables.tf
    └── outputs.tf
```

## Adding a Provider

Implement `src/wable/providers/base.py`:

```python
class MyProvider(Provider):
    def init(self, project_id, region, bucket_name) -> dict: ...
    def clean(self, state) -> None: ...
    def lithops_config(self, state) -> dict: ...
```

Register it in `cli.py`'s `PROVIDERS` dict.