# Deploy and rollback

Workflow: [`deploy.yml`](../.github/workflows/deploy.yml). It starts on a version tag (`v3.0.0`) or by hand.
Staging and the canary are **simulated** with Docker Compose on the GitHub runner. "Production" means that the
image which passed is published to GHCR and the status page is updated; there is no server that runs it.

```mermaid
flowchart LR
    B[build<br/>release image +<br/>broken test image] --> S[staging<br/>netcheck, probe, newman]
    B --> C[canary: release<br/>20% - 50% - 100%<br/>must be promoted]
    B --> D[canary: rollback drill<br/>broken image<br/>must be rolled back]
    S & C & D --> A{manual approval<br/>environment: production}
    A --> P[publish the same image<br/>GHCR: version + git SHA]
    P --> W[status page]
```

## Deploy

```bash
# release candidate from main: does not move the "latest" tag
gh workflow run deploy.yml -f version=3.0.0-rc.1
# release: push the tag
git tag -a v3.0.0 -m "v3.0.0" && git push origin v3.0.0
```

1. Open the run and read the summaries of *Staging checks* and both *Canary* jobs.
2. Approve: **Review deployments > production > Approve and deploy**. Rejecting ends the run and publishes nothing.
3. Check the *Production* summary: tags, digest, `health: healthy`.
4. Check the [status page](https://sinchana-gowda10.github.io/support-incident-triage-lab/), section *Deploys and rollbacks*.

The image is built once. The later jobs load that same image from the run's artifact, so what is published is
what was tested.

## Canary

`python -m triage_lab canary` ([canary.py](../triage_lab/canary.py)) runs the new version next to the live one behind
an nginx edge proxy ([docker-compose.canary.yml](../docker-compose.canary.yml)).

| Step | What happens |
|---|---|
| start | the candidate container must pass its health check; it gets no traffic yet |
| 20%, 50%, 100% | 60 requests per step; the candidate is judged after every 10 |
| breach | error rate > 0.5% with at least 3 errors, or p95 > 1000 ms with at least 20 requests (limits from `monitoring/slo.yaml`) |
| rollback | all traffic back to the previous image, candidate removed, 20 requests must succeed |
| promotion | the api service is recreated with the new image, 20 requests must succeed |

A failed start, a proxy error or a failed promotion also ends in a rollback.

`time_to_rollback` runs from the detected breach to the 20 verified requests on the previous image.

## Roll back by hand

Runbook: [RB-deploy-rollback](runbooks/RB-deploy-rollback.md).
