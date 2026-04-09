#!/bin/bash
set -e

FFUF_VERSION=$(curl -s https://api.github.com/repos/ffuf/ffuf/releases/latest | grep '"tag_name"' | cut -d'"' -f4 | tr -d 'v')
curl -fsSL "https://github.com/ffuf/ffuf/releases/latest/download/ffuf_${FFUF_VERSION}_linux_amd64.tar.gz" \
  | tar -xz -C /usr/local/bin ffuf
chmod +x /usr/local/bin/ffuf

NUCLEI_VERSION=$(curl -s https://api.github.com/repos/projectdiscovery/nuclei/releases/latest | grep '"tag_name"' | cut -d'"' -f4 | tr -d 'v')
curl -fsSL "https://github.com/projectdiscovery/nuclei/releases/latest/download/nuclei_${NUCLEI_VERSION}_linux_amd64.zip" \
  -o /tmp/nuclei.zip
unzip -q /tmp/nuclei.zip -d /usr/local/bin nuclei
chmod +x /usr/local/bin/nuclei
rm /tmp/nuclei.zip

NUCLEI_TEMPLATES_VERSION=$(curl -s https://api.github.com/repos/projectdiscovery/nuclei-templates/releases/latest | grep '"tag_name"' | cut -d'"' -f4 | tr -d 'v')
curl -fsSL "https://github.com/projectdiscovery/nuclei-templates/archive/refs/tags/v${NUCLEI_TEMPLATES_VERSION}.zip" \
  -o /tmp/nuclei-templates.zip
unzip -q /tmp/nuclei-templates.zip -d /opt
mv /opt/nuclei-templates-* /opt/nuclei-templates
rm /tmp/nuclei-templates.zip

HTTPX_VERSION=$(curl -s https://api.github.com/repos/projectdiscovery/httpx/releases/latest | grep '"tag_name"' | cut -d'"' -f4 | tr -d 'v')
curl -fsSL "https://github.com/projectdiscovery/httpx/releases/latest/download/httpx_${HTTPX_VERSION}_linux_amd64.zip" \
  -o /tmp/httpx.zip
unzip -q /tmp/httpx.zip -d /usr/local/bin httpx
chmod +x /usr/local/bin/httpx
rm /tmp/httpx.zip

FEROXBUSTER_VERSION=$(curl -s https://api.github.com/repos/epi052/feroxbuster/releases/latest | grep '"tag_name"' | cut -d'"' -f4 | tr -d 'v')
curl -fsSL "https://github.com/epi052/feroxbuster/releases/latest/download/x86_64-linux-feroxbuster.zip" \
  -o /tmp/feroxbuster.zip
unzip -q /tmp/feroxbuster.zip -d /usr/local/bin feroxbuster
chmod +x /usr/local/bin/feroxbuster
rm /tmp/feroxbuster.zip

KATANA_VERSION=$(curl -s https://api.github.com/repos/projectdiscovery/katana/releases/latest | grep '"tag_name"' | cut -d'"' -f4 | tr -d 'v')
curl -fsSL "https://github.com/projectdiscovery/katana/releases/download/v${KATANA_VERSION}/katana_${KATANA_VERSION}_linux_amd64.zip" \
  -o /tmp/katana.zip
unzip -q /tmp/katana.zip -d /usr/local/bin katana
chmod +x /usr/local/bin/katana
rm /tmp/katana.zip

if ! command -v go &> /dev/null; then
    GO_VERSION=$(curl -s https://go.dev/VERSION?m=text | head -n1)
    curl -fsSL "https://go.dev/dl/${GO_VERSION}.linux-amd64.tar.gz" | tar -xz -C /usr/local
fi

export PATH=$PATH:/usr/local/go/bin:$HOME/go/bin
export GOPATH=/tmp/go-build
go install github.com/bitquark/shortscan/cmd/shortscan@latest
mv /tmp/go-build/bin/shortscan /usr/local/bin/
chmod +x /usr/local/bin/shortscan
rm -rf /tmp/go-build