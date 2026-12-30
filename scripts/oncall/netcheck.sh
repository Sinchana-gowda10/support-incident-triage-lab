#!/usr/bin/env bash
# netcheck.sh - network diagnosis per service: DNS, TCP connect, HTTP status + latency, TLS expiry.
#
# Usage: scripts/oncall/netcheck.sh [options] [NAME=URL ...]
#   NAME=URL            target; URL is http://host[:port][/path], https://... or tcp://host:port
#   --stack             the compose services by their service names (run inside the compose network)
#   (no target)         the compose services on their published localhost ports
#   --edge              with --stack or no target: also check the canary edge proxy (https, port 8443)
#   -t SECONDS          timeout per check (default 5)
#   --max-latency-ms N  an HTTP answer slower than this fails (default 2000)
#   --min-cert-days N   a certificate that expires sooner fails (default 14)
# Output: one line per service, then a diagnosis line for every failure:
#   service=api dns=PASS(172.18.0.5) tcp=PASS(1ms) http=PASS(200,12.3ms) tls=SKIP(plain) result=PASS
# HTTP passes on any status below 500 (a 401 or 404 proves the service answers). Certificates are
# checked for expiry, not for trust: the lab's edge certificate is self-signed.
# Exit:  0 every service passed, 1 at least one failed, 2 usage error, 3 curl or openssl missing
set -euo pipefail

usage() { sed -n '2,18p' "$0"; }

TIMEOUT=5
MAX_MS=2000
CERT_DAYS=14
MODE=host
EDGE=0
TARGETS=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --stack) MODE=stack; shift ;;
    --edge) EDGE=1; shift ;;
    -t) TIMEOUT="${2:?-t needs seconds}"; shift 2 ;;
    --max-latency-ms) MAX_MS="${2:?--max-latency-ms needs a number}"; shift 2 ;;
    --min-cert-days) CERT_DAYS="${2:?--min-cert-days needs a number}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *=*://*) TARGETS+=("$1"); shift ;;
    *) echo "netcheck: unknown argument $1" >&2; usage >&2; exit 2 ;;
  esac
done
for n in "$TIMEOUT" "$MAX_MS" "$CERT_DAYS"; do
  [[ "$n" =~ ^[0-9]+$ ]] || { echo "netcheck: numbers expected for -t, --max-latency-ms, --min-cert-days" >&2; exit 2; }
done
command -v curl >/dev/null 2>&1 || { echo "netcheck: curl not found" >&2; exit 3; }

if [[ ${#TARGETS[@]} -eq 0 ]]; then
  if [[ "$MODE" == stack ]]; then
    TARGETS=(api=http://api:8000/health moto=http://moto:5001/moto-api/ postgres=tcp://postgres:5432 sftp=tcp://sftp:3373)
    [[ $EDGE -eq 1 ]] && TARGETS+=(edge=https://edge:8443/edge-health)
  else
    TARGETS=(api=http://127.0.0.1:8000/health moto=http://127.0.0.1:5001/moto-api/ postgres=tcp://127.0.0.1:5432
             sftp=tcp://127.0.0.1:3373)
    [[ $EDGE -eq 1 ]] && TARGETS+=(edge=https://127.0.0.1:8443/edge-health)
  fi
fi

# resolve HOST ; prints the first address, fails when the name does not resolve
resolve() {
  local host="$1" addr=""
  if [[ "$host" =~ ^[0-9]+(\.[0-9]+){3}$ ]]; then echo "$host"; return 0; fi
  if command -v getent >/dev/null 2>&1; then
    addr="$(timeout "$TIMEOUT" getent hosts "$host" | awk 'NR==1 {print $1}')" || true
  else                                   # e.g. Git Bash on Windows
    addr="$("${PYTHON:-python}" -c 'import socket,sys; print(socket.gethostbyname(sys.argv[1]))' "$host" 2>/dev/null)" || true
    addr="${addr%$'\r'}"
  fi
  [[ -n "$addr" ]] && echo "$addr"
}

ms_since() { awk -v a="$1" -v b="${EPOCHREALTIME/,/.}" 'BEGIN { printf "%d", (b - a) * 1000 }'; }

FAILED=0
check_target() {
  local name="${1%%=*}" url="${1#*=}"
  local proto="${url%%://*}" rest="${url#*://}"
  local hostport="${rest%%/*}"
  local host="${hostport%%:*}" port="${hostport##*:}"
  local dns="SKIP" tcp="SKIP" http="SKIP" tls="SKIP" result=PASS why="" addr start rc out code secs ms cert end
  if [[ "$port" == "$hostport" ]]; then
    case "$proto" in http) port=80 ;; https) port=443 ;; *) port="" ;; esac
  fi
  if [[ ! "$proto" =~ ^(http|https|tcp)$ || ! "$port" =~ ^[0-9]+$ || -z "$host" ]]; then
    echo "netcheck: bad target $name=$url" >&2; exit 2
  fi

  if addr="$(resolve "$host")"; then
    dns="PASS($addr)"
    start="${EPOCHREALTIME/,/.}"; rc=0
    # shellcheck disable=SC2016  # $0 and $1 belong to the inner shell
    timeout "$TIMEOUT" bash -c 'exec 3<>"/dev/tcp/$0/$1"' "$host" "$port" 2>/dev/null || rc=$?
    if [[ $rc -eq 0 ]]; then
      tcp="PASS($(ms_since "$start")ms)"
    elif [[ $rc -eq 124 ]]; then
      tcp="FAIL(timeout)"
      why="$host:$port does not answer within ${TIMEOUT}s: a firewall or network policy drops the traffic, or the wrong address"
    else
      tcp="FAIL(refused)"
      why="$host is known but nothing accepts connections on port $port: service stopped, wrong port or port not published"
    fi
  else
    dns="FAIL(no address)"
    why="the name '$host' does not resolve: wrong service hostname, service not started, or a different compose network"
  fi

  if [[ "$tcp" == PASS* && "$proto" != tcp ]]; then
    rc=0
    out="$(curl -ksS -o /dev/null -w '%{http_code} %{time_total}' --max-time "$TIMEOUT" "$url" 2>/dev/null)" || rc=$?
    read -r code secs <<<"${out:-000 0}"
    ms="$(awk -v s="$secs" 'BEGIN { printf "%.1f", s * 1000 }')"
    if [[ $rc -ne 0 || "$code" == 000 ]]; then
      http="FAIL(no answer,curl $rc)"; why="the port is open but does not speak ${proto^^}, or the service hangs"
    elif [[ "$code" -ge 500 ]]; then
      http="FAIL($code,${ms}ms)"; why="the service answers with a server error: check its own dependencies and logs"
    elif awk -v m="$ms" -v x="$MAX_MS" 'BEGIN { exit !(m > x) }'; then
      http="FAIL($code,${ms}ms)"; why="the answer took ${ms} ms, more than ${MAX_MS} ms"
    else
      http="PASS($code,${ms}ms)"
    fi
  fi

  if [[ "$proto" == http || "$proto" == tcp ]]; then
    tls="SKIP(plain)"
  elif [[ "$tcp" == PASS* ]]; then
    command -v openssl >/dev/null 2>&1 || { echo "netcheck: openssl not found" >&2; exit 3; }
    cert="$(timeout "$TIMEOUT" openssl s_client -connect "$host:$port" -servername "$host" </dev/null 2>/dev/null \
            | openssl x509 2>/dev/null)" || true
    if [[ -z "$cert" ]]; then
      tls="FAIL(no certificate)"; why="${why:-no TLS certificate was presented on port $port}"
    else
      end="$(openssl x509 -noout -enddate <<<"$cert")"; end="${end#notAfter=}"
      if openssl x509 -noout -checkend $((CERT_DAYS * 86400)) <<<"$cert" >/dev/null; then
        tls="PASS(until $end)"
      else
        tls="FAIL(until $end)"; why="${why:-the certificate expires within $CERT_DAYS days or has expired: renew it}"
      fi
    fi
  fi

  if [[ "$dns$tcp$http$tls" == *FAIL* ]]; then result=FAIL; FAILED=$((FAILED + 1)); fi
  echo "service=$name dns=$dns tcp=$tcp http=$http tls=$tls result=$result"
  if [[ -n "$why" ]]; then echo "  diagnosis: $why"; fi
}

for t in "${TARGETS[@]}"; do check_target "$t"; done
if [[ $FAILED -gt 0 ]]; then
  echo "netcheck: FAIL ($FAILED of ${#TARGETS[@]} services)"
  exit 1
fi
echo "netcheck: all ${#TARGETS[@]} services passed"
