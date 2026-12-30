# RB-deploy-rollback - A release misbehaves

Use when: errors or latency go up after a deploy, a canary job failed, or a rollback did not finish.
Related: [docs/deploy.md](../deploy.md), INC-007.

## 1. Did the canary already roll back? (1 min)
Open the *Canary* job of the deploy run, or `canary.json` in its artifact.

| `outcome` | Meaning | Do |
|---|---|---|
| `promoted` | the new version is live | go to step 2 if users report problems |
| `rolled_back` | the previous version serves 100% | nothing urgent; go to step 4 with `reason` |
| `rollback_failed` | the previous version does not answer correctly either | step 3 now, P1 |

## 2. Confirm that the release is the cause
```bash
scripts/oncall/probe.sh -u http://127.0.0.1:8080
scripts/oncall/log_triage.sh -d logs --last 15            # did errors start at the deploy time?
docker compose ps --format '{{.Service}} {{.Image}} {{.Health}}'
```
Errors on both versions point to a dependency, not to the release: use [RB-network-connectivity](RB-network-connectivity.md).

## 3. Go back to the previous image
```bash
export COMPOSE_FILE=docker-compose.yml:docker-compose.canary.yml
export IMAGE=ghcr.io/sinchana-gowda10/support-incident-triage-lab:2.0.0      # last good version
printf 'split_clients "$request_id" $release {\n  * api;\n}\n' > deploy/edge/release/split.conf
docker compose exec -T edge nginx -s reload               # all traffic to the stable service
docker compose --profile canary rm -sf api-canary
docker compose up -d --wait --no-build api
scripts/oncall/probe.sh -u http://127.0.0.1:8080          # must pass before you close
```
Use a version tag or `sha-` tag, never `latest`: `latest` may already be the bad release.
Data needs no rollback: releases do not change the tables.

## 4. Close
Record the version, `reason` and `time_to_rollback`. Open a bug for the release with the canary artifact attached,
and add a regression test before the next attempt.
