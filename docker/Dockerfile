FROM python:3.13-slim

USER root

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    unzip \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv

ARG TARGETARCH=amd64

RUN FFUF_VERSION=$(curl -s https://api.github.com/repos/ffuf/ffuf/releases/latest | grep '"tag_name"' | cut -d'"' -f4 | tr -d 'v') && \
    curl -fsSL "https://github.com/ffuf/ffuf/releases/latest/download/ffuf_${FFUF_VERSION}_linux_amd64.tar.gz" \
    | tar -xz -C /usr/local/bin ffuf && \
    chmod +x /usr/local/bin/ffuf

RUN NUCLEI_VERSION=$(curl -s https://api.github.com/repos/projectdiscovery/nuclei/releases/latest | grep '"tag_name"' | cut -d'"' -f4 | tr -d 'v') && \
    curl -fsSL "https://github.com/projectdiscovery/nuclei/releases/latest/download/nuclei_${NUCLEI_VERSION}_linux_amd64.zip" \
    -o /tmp/nuclei.zip && \
    unzip -q /tmp/nuclei.zip -d /usr/local/bin nuclei && \
    chmod +x /usr/local/bin/nuclei && \
    rm /tmp/nuclei.zip

RUN HTTPX_VERSION=$(curl -s https://api.github.com/repos/projectdiscovery/httpx/releases/latest | grep '"tag_name"' | cut -d'"' -f4 | tr -d 'v') && \
    curl -fsSL "https://github.com/projectdiscovery/httpx/releases/latest/download/httpx_${HTTPX_VERSION}_linux_amd64.zip" \
    -o /tmp/httpx.zip && \
    unzip -q /tmp/httpx.zip -d /usr/local/bin httpx && \
    chmod +x /usr/local/bin/httpx && \
    rm /tmp/httpx.zip

RUN SUBFINDER_VERSION=$(curl -s https://api.github.com/repos/projectdiscovery/subfinder/releases/latest | grep '"tag_name"' | cut -d'"' -f4 | tr -d 'v') && \
    curl -fsSL "https://github.com/projectdiscovery/subfinder/releases/latest/download/subfinder_${SUBFINDER_VERSION}_linux_amd64.zip" \
    -o /tmp/subfinder.zip && \
    unzip -q /tmp/subfinder.zip -d /usr/local/bin subfinder && \
    chmod +x /usr/local/bin/subfinder && \
    rm /tmp/subfinder.zip

RUN DNSX_VERSION=$(curl -s https://api.github.com/repos/projectdiscovery/dnsx/releases/latest | grep '"tag_name"' | cut -d'"' -f4 | tr -d 'v') && \
    curl -fsSL "https://github.com/projectdiscovery/dnsx/releases/latest/download/dnsx_${DNSX_VERSION}_linux_amd64.zip" \
    -o /tmp/dnsx.zip && \
    unzip -q /tmp/dnsx.zip -d /usr/local/bin dnsx && \
    chmod +x /usr/local/bin/dnsx && \
    rm /tmp/dnsx.zip

RUN FEROXBUSTER_VERSION=$(curl -s https://api.github.com/repos/epi052/feroxbuster/releases/latest | grep '"tag_name"' | cut -d'"' -f4 | tr -d 'v') && \
    curl -fsSL "https://github.com/epi052/feroxbuster/releases/latest/download/x86_64-linux-feroxbuster.zip" \
    -o /tmp/feroxbuster.zip && \
    unzip -q /tmp/feroxbuster.zip -d /usr/local/bin feroxbuster && \
    chmod +x /usr/local/bin/feroxbuster && \
    rm /tmp/feroxbuster.zip

RUN uv pip install --system \
    google-cloud-storage \
    lithops[gcp] \
    pyyaml
