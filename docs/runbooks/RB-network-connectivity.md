# RB-network-connectivity - A service cannot reach another service

Use when: `EndpointConnectionError`, "connection refused", "could not resolve host", or every data route returns 500
while `/health` is green. Related: INC-007, [RB-deploy-rollback](RB-deploy-rollback.md).

## 1. Check every service by name (1 min)
```bash
export COMPOSE_FILE=docker-compose.yml:docker-compose.canary.yml
docker compose run --rm netcheck --stack            # from inside the compose network; add --edge for the proxy
scripts/oncall/netcheck.sh                          # from the host, on the published ports
```

| Result | Meaning | Next |
|---|---|---|
| `dns=FAIL(no address)` | the name does not exist on this network | service name changed, service not started, or wrong network |
| `tcp=FAIL(refused)` | the host exists, nothing listens on the port | service down, wrong port, port not published |
| `tcp=FAIL(timeout)` | packets are dropped | firewall, security group, wrong address |
| `http=FAIL(5xx)` | it answers but is broken | look at that service's own dependencies |
| `tls=FAIL(until ...)` | certificate expires within 14 days or has expired | renew; lab: `scripts/dev_cert.sh` |
| all pass | the services are fine | step 2: the caller may use a different address |

## 2. Check the address the caller is configured with
All services can be healthy while one client points at the wrong name (INC-007).
```bash
url=$(docker compose exec -T api printenv AWS_ENDPOINT_URL | tr -d '\r')
docker compose run --rm netcheck "api-uses-aws=$url/moto-api/"
docker compose exec -T api printenv SFTP_HOST
```
Do not paste `REPLICA_URI` into a ticket: it contains a password.

## 3. Fix
* Wrong name or port: correct the value in the compose file (or remove the override) and redeploy only that service:
  `docker compose up -d --wait --no-build api`.
* Service down: `docker compose up -d --wait <service>`, then read its log.
* It started with a deploy: roll back first ([RB-deploy-rollback](RB-deploy-rollback.md)), investigate after.

## 4. Validate and close
`scripts/oncall/probe.sh` passes, netcheck passes for the stack **and** for the configured address. Attach both outputs.
