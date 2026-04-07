---
name: wable
description: Serverless parallel execution. Split input files and run commands across hundreds of cloud workers.
---

# Wable - Run Command in Parallel

**WARNING: This tool can cost money. Always confirm with user before using. Notify user via Telegram/WhatsApp before and after execution.**

Split input files and fan out execution across hundreds of cloud workers.

## Usage

```bash
# Run with input file (splits by default)
wable run -i targets.txt -c "COMMAND"

# Run without splitting (broadcast mode - same file to all workers)
wable run -i file.txt --no-split -c "COMMAND"

# Control chunk size (lines per chunk)
wable run -i targets.txt --split 100 -c "COMMAND"
```

## Examples

```bash
# Port scan a list of hosts in parallel
wable run -i hosts.txt -c "masscan -p 80,443"

# Nmap scan in parallel
wable run -i ips.txt -c "nmap -Pn -sV"

# Subdomain enumeration in parallel
wable run -i domains.txt -c "subfinder"

# Send same file to all workers (no splitting)
wable run -i wordlist.txt --no-split -c "COMMAND"
```

## Options

| Option | Description |
|--------|-------------|
| `-i`, `--input` | Input file (one target per line) |
| `-c`, `--command` | Command to run on each chunk |
| `--no-split` | Send entire file to all workers (no splitting) |
| `--split N` | Lines per chunk (default: auto) |
