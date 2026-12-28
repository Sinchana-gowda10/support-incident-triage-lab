#!/usr/bin/env bash
# probe.sh - synthetic checks against the MobilityTrack API with curl.
#
# Usage: scripts/oncall/probe.sh [options]
#   -u URL            base URL (default: $PROBE_BASE_URL or http://127.0.0.1:8000)
#   -c CLIENT_ID      client used for the token + read checks (default: brm-hr-integration)
#   -s SECRET         its secret (default: $PROBE_CLIENT_SECRET or the lab's demo value)
#   -e EMPLOYEE_ID    employee read by the read check (default: E00002, a BRM employee in the seed data)
#   -t SECONDS        curl timeout per request (default 15)
#   --max-latency-ms  a check slower than this fails (default 2000)
#   --scheme WORD     Authorization scheme sent on the read check (default "bearer", lower case,
#                     as the HR integrations send it; RFC 7235 schemes are case-insensitive)
# Checks: health (GET /health), auth_token (POST /auth/token), read_travel
#         (GET /employees/{id}/travel with the token). One line per check:
#         check=<name> http=<code> latency_ms=<ms> curl_exit=<rc> result=PASS|FAIL
# Exit:  0 all checks passed, 1 at least one check failed, 2 usage error, 3 curl missing
set -euo pipefail

usage() { sed -n '2,20p' "$0"; }

BASE="${PROBE_BASE_URL:-http://127.0.0.1:8000}"
CLIENT="${PROBE_CLIENT_ID:-brm-hr-integration}"
SECRET="${PROBE_CLIENT_SECRET:-brm-integration-demo}"   # lab demo credential (triage_lab/config.py CLIENTS)
EMPLOYEE="${PROBE_EMPLOYEE_ID:-E00002}"
TIMEOUT=15
MAX_MS=2000
SCHEME="bearer"
while [[ $# -gt 0 ]]; do
  case "$1" in
    -u) BASE="${2:?-u needs a URL}"; shift 2 ;;
    -c) CLIENT="${2:?-c needs a client id}"; shift 2 ;;
    -s) SECRET="${2:?-s needs a secret}"; shift 2 ;;
    -e) EMPLOYEE="${2:?-e needs an employee id}"; shift 2 ;;
    -t) TIMEOUT="${2:?-t needs seconds}"; shift 2 ;;
    --max-latency-ms) MAX_MS="${2:?--max-latency-ms needs a number}"; shift 2 ;;
    --scheme) SCHEME="${2:?--scheme needs a word}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "probe: unknown argument $1" >&2; usage >&2; exit 2 ;;
  esac
done
[[ "$TIMEOUT" =~ ^[0-9]+$ && "$MAX_MS" =~ ^[0-9]+$ ]] || { echo "probe: -t and --max-latency-ms must be numbers" >&2; exit 2; }
command -v curl >/dev/null 2>&1 || { echo "probe: curl not found" >&2; exit 3; }
BASE="${BASE%/}"

BODY="$(mktemp)"
trap 'rm -f "$BODY"' EXIT
FAILED=0

# run_check NAME EXPECTED_HTTP curl-args... ; sets LAST_HTTP
run_check() {
  local name="$1" expect="$2"; shift 2
  local out rc=0 http=0 secs=0 ms result=PASS
  out="$(curl -sS -o "$BODY" -w '%{http_code} %{time_total}' --max-time "$TIMEOUT" \
         -H 'User-Agent: oncall-probe/1.0' "$@" 2>/dev/null)" || rc=$?
  if [[ -n "$out" ]]; then read -r http secs <<<"$out"; fi
  ms="$(awk -v s="$secs" 'BEGIN { printf "%.1f", s * 1000 }')"
  if [[ $rc -ne 0 || "$http" != "$expect" ]] || awk -v m="$ms" -v x="$MAX_MS" 'BEGIN { exit !(m > x) }'; then
    result=FAIL
    FAILED=1
  fi
  echo "check=${name} http=${http} latency_ms=${ms} curl_exit=${rc} result=${result}"
  LAST_HTTP="$http"
}

LAST_HTTP=0
run_check health 200 "${BASE}/health"

run_check auth_token 200 -X POST -H 'Content-Type: application/json' \
  --data "{\"client_id\":\"${CLIENT}\",\"client_secret\":\"${SECRET}\"}" "${BASE}/auth/token"
bearer_value=""
if [[ "$LAST_HTTP" == "200" ]]; then
  bearer_value="$(sed -n 's/.*"access_token" *: *"\([^"]*\)".*/\1/p' "$BODY")"
fi

if [[ -n "$bearer_value" ]]; then
  run_check read_travel 200 -H "Authorization: ${SCHEME} ${bearer_value}" "${BASE}/employees/${EMPLOYEE}/travel"
else
  echo "check=read_travel http=0 latency_ms=0.0 curl_exit=0 result=FAIL reason=no_token"
  FAILED=1
fi

if [[ $FAILED -ne 0 ]]; then
  echo "probe: FAIL (${BASE})"
  exit 1
fi
echo "probe: all checks passed (${BASE})"
exit 0
