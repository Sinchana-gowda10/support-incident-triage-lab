#!/usr/bin/env bash
# Secret scan for tracked files and for the commits about to be pushed.
#
# Usage: scripts/secret_scan.sh [git-range]     default range: origin/main..HEAD (or all history if no upstream)
#        scripts/secret_scan.sh --all-history
# Exit:  0 clean, 1 findings, 2 usage error
#
# Patterns: AWS access-key ids (AKIA...), aws_secret_access_key, private-key blocks, password=, token=.
# Allow-list (known demo values, not credentials):
#   - password=config.SFTP_PASSWORD : the variable holding the local demo SFTP server password
#     (value "local-demo-only", the SFTP server only listens on localhost / the compose network).
#   - a pattern name quoted in backticks, e.g. `password=` : documentation describing this scan.
#   - moto's dummy AWS keys are the literal "testing" and are set via upper-case env names,
#     so they never match the lower-case aws_secret_access_key pattern.
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

PATTERN='AKIA[0-9A-Z]{16}|aws_secret_access_key|PRIVATE KEY|password=|token='
# shellcheck disable=SC2016  # backticks are literal regex characters, not command substitution
ALLOW='password=config\.SFTP_PASSWORD|`(AKIA|aws_secret_access_key|PRIVATE KEY|password=|token=)[^`]*`'
SELF='scripts/secret_scan.sh'

case "${1:-}" in
  -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
  --all-history) RANGE="--all" ;;
  "") if git rev-parse --verify -q origin/main >/dev/null; then RANGE="origin/main..HEAD"; else RANGE="--all"; fi ;;
  -*) echo "unknown option: $1" >&2; exit 2 ;;
  *) RANGE="$1" ;;
esac

file_hits="$(git ls-files -z | grep -zv "^${SELF}\$" | xargs -0 grep -nIE "$PATTERN" -- 2>/dev/null \
  | grep -vE "$ALLOW" || true)"
commit_hits="$(git log -p --format='commit %h' "$RANGE" -- . ":(exclude)${SELF}" \
  | grep -E '^\+' | grep -vE '^\+\+\+' | grep -E "$PATTERN" | grep -vE "$ALLOW" || true)"
commits_scanned="$(git rev-list --count "${RANGE/--all/--all}" 2>/dev/null || echo 0)"

echo "secret scan: $(git ls-files | wc -l | tr -d ' ') tracked files, ${commits_scanned} commits in range ${RANGE}"
status=0
if [[ -n "$file_hits" ]]; then
  echo "FINDINGS in tracked files:"; echo "$file_hits"; status=1
fi
if [[ -n "$commit_hits" ]]; then
  echo "FINDINGS in commit diffs:"; echo "$commit_hits"; status=1
fi
if [[ $status -eq 0 ]]; then echo "secret scan: 0 findings"; fi
exit "$status"
