#!/usr/bin/env bash
# sysinfo.sh - process, port, disk and memory checks for the lab's services.
#
# Usage: scripts/oncall/sysinfo.sh [options]
#   --host HOST          host to check ports on (default 127.0.0.1)
#   --ports LIST         name:port list (default api:8000,moto:5001,sftp:3373,postgres:5432)
#   --disk-path PATH     filesystem to check (default: current directory)
#   --disk-max-pct N     fail when that filesystem is fuller than N% (default 90)
#   --mem-min-mb N       fail when available memory is below N MB (default 256; skipped without /proc)
#   --logs DIR           log directory to size (default ./logs)
# Exit:  0 all checks passed, 1 a port is closed or a threshold is breached, 2 usage error
set -euo pipefail

usage() { sed -n '2,13p' "$0"; }

HOST=127.0.0.1
PORTS="api:8000,moto:5001,sftp:3373,postgres:5432"
DISK_PATH="."
DISK_MAX=90
MEM_MIN=256
LOGS="logs"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --host) HOST="${2:?--host needs a value}"; shift 2 ;;
    --ports) PORTS="${2:?--ports needs a list}"; shift 2 ;;
    --disk-path) DISK_PATH="${2:?--disk-path needs a path}"; shift 2 ;;
    --disk-max-pct) DISK_MAX="${2:?--disk-max-pct needs a number}"; shift 2 ;;
    --mem-min-mb) MEM_MIN="${2:?--mem-min-mb needs a number}"; shift 2 ;;
    --logs) LOGS="${2:?--logs needs a directory}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "sysinfo: unknown argument $1" >&2; usage >&2; exit 2 ;;
  esac
done
[[ "$DISK_MAX" =~ ^[0-9]+$ && "$MEM_MIN" =~ ^[0-9]+$ ]] || { echo "sysinfo: thresholds must be numbers" >&2; exit 2; }
[[ -d "$DISK_PATH" ]] || { echo "sysinfo: no such directory $DISK_PATH" >&2; exit 2; }

FAILED=0
fail() { echo "  FAIL $*"; FAILED=1; }

echo "== host: $(uname -srm) at $(date -u +%Y-%m-%dT%H:%M:%SZ), uptime: $(uptime 2>/dev/null | sed 's/^ *//' || echo n/a)"

echo
echo "== service processes"
if ps -eo pid,pcpu,pmem,etime,args >/dev/null 2>&1; then
  # shellcheck disable=SC2009  # ps (not pgrep) to show %CPU, %MEM and elapsed time per process
  procs="$(ps -eo pid,pcpu,pmem,etime,args | grep -E 'uvicorn|moto|sftp_server|postgres|triage_lab' \
           | grep -v -E 'grep|sysinfo\.sh' || true)"
  if [[ -n "$procs" ]]; then
    printf '%s\n' "  PID  %CPU %MEM     ELAPSED COMMAND"
    echo "$procs" | cut -c1-150 | sed 's/^/  /'
  else
    echo "  (no lab processes visible on this host; in Docker run: docker compose ps)"
  fi
else
  echo "  ps -eo not supported here (e.g. Git Bash); ports below are the source of truth"
fi

echo
echo "== ports on ${HOST}"
IFS=',' read -r -a entries <<<"$PORTS"
for entry in "${entries[@]}"; do
  name="${entry%%:*}" port="${entry##*:}"
  [[ "$port" =~ ^[0-9]+$ ]] || { echo "sysinfo: bad port entry '$entry'" >&2; exit 2; }
  if timeout 2 bash -c "exec 3<>/dev/tcp/${HOST}/${port}" 2>/dev/null; then
    echo "  OK   ${name} ${HOST}:${port} accepting connections"
  else
    fail "${name} ${HOST}:${port} not reachable"
  fi
done

echo
echo "== disk (${DISK_PATH})"
read -r fs size used avail pct mount < <(df -Pk "$DISK_PATH" | awk 'NR == 2 { print $1, $2, $3, $4, $5, $6 }')
pct_num="${pct%\%}"
echo "  ${mount} on ${fs}: $((used / 1024)) MB used, $((avail / 1024)) MB free of $((size / 1024)) MB (${pct})"
if [[ "$pct_num" -gt "$DISK_MAX" ]]; then fail "disk ${pct} used > ${DISK_MAX}%"; fi
if [[ -d "$LOGS" ]]; then
  echo "  logs: $(du -sk "$LOGS" | awk '{ printf "%.1f MB", $1 / 1024 }') in ${LOGS} ($(find "$LOGS" -type f | wc -l | tr -d ' ') files)"
fi

echo
echo "== memory"
if [[ -r /proc/meminfo ]]; then
  total_kb="$(awk '/^MemTotal:/ { print $2 }' /proc/meminfo)"
  avail_kb="$(awk '/^MemAvailable:/ { print $2; found = 1 } END { if (!found) print "" }' /proc/meminfo)"
  [[ -n "$avail_kb" ]] || avail_kb="$(awk '/^MemFree:/ { print $2 }' /proc/meminfo)"   # older kernels / MSYS
  echo "  $((avail_kb / 1024)) MB available of $((total_kb / 1024)) MB"
  if [[ $((avail_kb / 1024)) -lt "$MEM_MIN" ]]; then fail "available memory below ${MEM_MIN} MB"; fi
else
  echo "  /proc/meminfo not available on this host; memory check skipped"
fi

echo
if [[ $FAILED -ne 0 ]]; then
  echo "RESULT: FAIL"
  exit 1
fi
echo "RESULT: all checks passed"
exit 0
