#!/usr/bin/env bash
# dev_cert.sh - throwaway self-signed certificate for the edge proxy (run/tls, never committed).
# Usage: scripts/dev_cert.sh [DAYS]     default 30 days
set -euo pipefail
cd "$(dirname "$0")/.."
DAYS="${1:-30}"
[[ "$DAYS" =~ ^[0-9]+$ ]] || { echo "dev_cert: DAYS must be a number" >&2; exit 2; }
mkdir -p run/tls
openssl req -x509 -newkey rsa:2048 -nodes -days "$DAYS" -keyout run/tls/edge.key -out run/tls/edge.crt \
  -subj "/CN=edge" -addext "subjectAltName=DNS:edge,DNS:localhost,IP:127.0.0.1" 2>/dev/null
chmod 644 run/tls/edge.key    # read by the nginx container user; the key protects nothing real
openssl x509 -noout -enddate -in run/tls/edge.crt
