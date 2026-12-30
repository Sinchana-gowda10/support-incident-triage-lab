# Test release that is broken on purpose, for the rollback drill. Never published.
# It carries a typo in the name of the DynamoDB index, so travel lookups answer 500 while /health
# stays green: the container health check cannot see it, the canary SLO check must.
ARG BASE=triage-lab:local
FROM ${BASE}
USER root
RUN sed -i 's/"firm-employee-index"/"firm-employee-idx"/' triage_lab/config.py \
 && grep -q '"firm-employee-idx"' triage_lab/config.py
USER app
