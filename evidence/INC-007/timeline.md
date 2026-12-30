| Step | Time (UTC) | Note |
|---|---|---|
| fault_enabled | 2026-12-30T05:36:22Z | API redeployed with AWS_ENDPOINT_URL=http://moto-aws:5001 |
| detected | 2026-12-30T05:36:29Z | probe.sh: check=read_travel http=500 latency_ms=263.1 curl_exit=0 result=FAIL |
| diagnosed | 2026-12-30T05:36:43Z | netcheck.sh: all services pass by name, the configured name moto-aws does not resolve |
| fix_started | 2026-12-30T05:36:43Z | redeploy with AWS_ENDPOINT_URL=http://moto:5001 |
| validated | 2026-12-30T05:36:51Z | probe: all checks passed (http://127.0.0.1:8000) |
