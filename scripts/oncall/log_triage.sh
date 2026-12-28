#!/usr/bin/env bash
# log_triage.sh - summarise the API's JSON request logs for a time window.
#
# Usage: scripts/oncall/log_triage.sh [options] [LOG_FILE ...]
#   -d DIR          log directory (default: $LOG_DIR or ./logs); reads DIR/api_*.jsonl
#   --since TS      window start, ISO-8601 UTC (e.g. 2026-12-10T12:00:00Z)
#   --until TS      window end,   ISO-8601 UTC (default: no upper bound)
#   --last MIN      window = the last MIN minutes (overrides --since)
#   --route PREFIX  only routes starting with PREFIX (e.g. /employees)
#   --top N         rows per section (default 5)
# Sections: totals, top error codes, 4xx/5xx per route, p95 latency per route (nearest rank),
#           most recent request_ids per error code (for CloudWatch / x-request-id lookups).
# Exit:  0 report printed, no 5xx in window
#        1 report printed, 5xx responses present in window
#        2 usage error
#        3 no log files / no JSON parser available
#        4 no requests in the window
# Needs: awk, sort, and jq (falls back to python3/python for the JSON -> TSV step when jq is
#        missing, e.g. Git Bash on Windows).
set -euo pipefail
export LC_ALL=C

usage() { sed -n '2,22p' "$0"; }

LOG_DIR_ARG="${LOG_DIR:-logs}"
SINCE="" UNTIL="" LAST="" ROUTE="" TOP=5
FILES=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    -d) LOG_DIR_ARG="${2:?-d needs a directory}"; shift 2 ;;
    --since) SINCE="${2:?--since needs a timestamp}"; shift 2 ;;
    --until) UNTIL="${2:?--until needs a timestamp}"; shift 2 ;;
    --last) LAST="${2:?--last needs minutes}"; shift 2 ;;
    --route) ROUTE="${2:?--route needs a prefix}"; shift 2 ;;
    --top) TOP="${2:?--top needs a number}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    -*) echo "log_triage: unknown option $1" >&2; usage >&2; exit 2 ;;
    *) FILES+=("$1"); shift ;;
  esac
done
[[ "$TOP" =~ ^[0-9]+$ ]] || { echo "log_triage: --top must be a number" >&2; exit 2; }
if [[ -n "$LAST" ]]; then
  [[ "$LAST" =~ ^[0-9]+$ ]] || { echo "log_triage: --last must be minutes" >&2; exit 2; }
  SINCE="$(date -u -d "-${LAST} minutes" +%Y-%m-%dT%H:%M:%SZ)"
fi

if [[ ${#FILES[@]} -eq 0 ]]; then
  shopt -s nullglob
  FILES=("$LOG_DIR_ARG"/api_*.jsonl)
  shopt -u nullglob
fi
if [[ ${#FILES[@]} -eq 0 ]]; then
  echo "log_triage: no log files (looked for $LOG_DIR_ARG/api_*.jsonl)" >&2
  exit 3
fi

# JSON lines -> TSV: ts route status latency_ms error_code request_id
to_tsv() {
  if command -v jq >/dev/null 2>&1; then
    jq -r 'select(type == "object" and .ts and .status)
           | [.ts, .route, (.status | tostring), (.latency_ms // 0 | tostring),
              (.error_code // "-"), (.request_id // "-")] | @tsv' "$@" 2>/dev/null
  else
    local py="" cand
    for cand in "${PYTHON:-}" python3 python; do   # skip stubs that exist but do not run (Windows Store alias)
      if [[ -n "$cand" ]] && "$cand" -c 'import json' >/dev/null 2>&1; then py="$cand"; break; fi
    done
    [[ -n "$py" ]] || { echo "log_triage: needs jq or python" >&2; return 3; }
    "$py" -c '
import json, sys
for name in sys.argv[1:]:
    for line in open(name, encoding="utf-8"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict) and r.get("ts") and r.get("status") is not None:
            print("\t".join(str(x) for x in (r["ts"], r.get("route"), r["status"], r.get("latency_ms") or 0,
                                             r.get("error_code") or "-", r.get("request_id") or "-")))
' "$@" | tr -d '\r'
  fi
}

if ! command -v jq >/dev/null 2>&1; then
  found=""
  for cand in "${PYTHON:-}" python3 python; do
    if [[ -n "$cand" ]] && "$cand" -c 'import json' >/dev/null 2>&1; then found=1; break; fi
  done
  [[ -n "$found" ]] || { echo "log_triage: needs jq (or python as a fallback)" >&2; exit 3; }
fi

TMP="$(mktemp)"
trap 'rm -f "$TMP"' EXIT
to_tsv "${FILES[@]}" \
  | awk -F'\t' -v since="$SINCE" -v until="$UNTIL" -v route="$ROUTE" '
      (since == "" || $1 >= since) && (until == "" || $1 <= until) &&
      (route == "" || index($2, route) == 1)' > "$TMP"

TOTAL="$(wc -l < "$TMP" | tr -d ' ')"
echo "== log triage: ${#FILES[@]} file(s), window ${SINCE:-start}..${UNTIL:-end}${ROUTE:+, routes ${ROUTE}*}"
if [[ "$TOTAL" -eq 0 ]]; then
  echo "no requests in window"
  exit 4
fi

awk -F'\t' '
  { n++; c = int($3 / 100); cls[c]++; if (NR == 1) first = $1; last = $1 }
  END { printf "requests=%d 2xx=%d 3xx=%d 4xx=%d 5xx=%d first=%s last=%s\n",
        n, cls[2], cls[3], cls[4], cls[5], first, last }' "$TMP"

echo
echo "== top error codes"
awk -F'\t' '$5 != "-" { print $5 "\t" $3 }' "$TMP" | sort | uniq -c | sort -k1,1nr -k2 | head -n "$TOP" \
  | awk '{ printf "%6d  %-28s http %s\n", $1, $2, $3 } END { if (NR == 0) print "   (none)" }'

echo
echo "== responses per route (4xx / 5xx)"
printf '%-36s %8s %6s %6s\n' route requests 4xx 5xx
awk -F'\t' '{ t[$2]++; if ($3 >= 400 && $3 < 500) c4[$2]++; if ($3 >= 500) c5[$2]++ }
  END { for (r in t) printf "%-36s %8d %6d %6d\n", r, t[r], c4[r], c5[r] }' "$TMP" | sort -k2,2nr

echo
echo "== latency per route (ms, nearest-rank percentiles)"
printf '%-36s %8s %9s %9s %9s\n' route requests p50 p95 max
sort -t $'\t' -k2,2 -k4,4g "$TMP" | awk -F'\t' '
  function flush(   i50, i95) {
    if (n == 0) return
    i50 = int((50 * n + 99) / 100); i95 = int((95 * n + 99) / 100)
    if (i50 < 1) i50 = 1; if (i95 < 1) i95 = 1
    printf "%-36s %8d %9.2f %9.2f %9.2f\n", cur, n, v[i50], v[i95], v[n]
  }
  $2 != cur { flush(); cur = $2; n = 0; delete v }
  { v[++n] = $4 + 0 }
  END { flush() }' | sort -k4,4gr

echo
echo "== most recent request_ids per error code"
awk -F'\t' '$5 != "-" { ids[$5] = $6 " " ids[$5]; cnt[$5]++ }
  END { for (e in ids) { split(ids[e], a, " "); out = "";
          for (i = 1; i <= '"$TOP"' && a[i] != ""; i++) out = out (i > 1 ? "," : "") a[i];
          printf "%6d  %-28s %s\n", cnt[e], e, out } }' "$TMP" | sort -k1,1nr | head -n "$TOP" \
  | awk '{ print } END { if (NR == 0) print "   (none)" }'

FIVEXX="$(awk -F'\t' '$3 >= 500' "$TMP" | wc -l | tr -d ' ')"
if [[ "$FIVEXX" -gt 0 ]]; then
  echo
  echo "RESULT: ${FIVEXX} server error(s) (5xx) in window"
  exit 1
fi
echo
echo "RESULT: no 5xx in window"
exit 0
