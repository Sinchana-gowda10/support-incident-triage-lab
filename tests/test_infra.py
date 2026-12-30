"""Terraform, compose and drill configuration stay consistent with the application's own names."""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml
from botocore.exceptions import EndpointConnectionError

from conftest import token_for
from triage_lab import config, infra, monitoring, repository

ROOT = Path(__file__).resolve().parent.parent
TF = "\n".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "infra").glob("*.tf")))


def _compose(name: str) -> dict:
    return yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))["services"]


def test_terraform_defines_the_tables_bucket_and_indexes_the_app_uses():
    names = set(re.findall(r'"\$\{var\.name_prefix\}-([\w-]+)"', TF))
    assert {f"triage-lab-{n}" for n in names} == {config.EMPLOYEES_TABLE, config.TRAVEL_TABLE,
                                                  config.FILE_REGISTRY_TABLE, config.BUCKET}
    assert set(re.findall(r'name\s+= "([\w-]+-index)"', TF)) == {config.TRAVEL_GSI, config.FIRM_GSI}
    assert f'default     = "{config.LOG_GROUP}"' in TF


def test_terraform_covers_every_alert_rule():
    rules = {r["id"] for r in monitoring.load_spec()["alerts"]}
    assert rules == set(re.findall(r'local\.rules\["([\w-]+)"\]', TF)) | set(
        re.findall(r'"([\w-]+)"\s+= \{ metric = ', TF))
    patterns = {name: pattern for name, pattern, _ in infra.METRIC_FILTERS}
    for name in ("api-401-count", "api-5xx-count"):
        assert f'filter = "{name}", pattern = "{patterns[name]}"' in TF


def test_terraform_never_targets_real_aws():
    assert 'access_key                  = "test"' in TF
    assert "amazonaws.com" in TF.split("validation {")[1].split("}")[0]


def test_inc007_drill_uses_a_hostname_that_is_not_a_service():
    services = set(_compose("docker-compose.yml"))
    override = _compose("deploy/incidents/INC-007.yml")["api"]["environment"]["AWS_ENDPOINT_URL"]
    host = re.match(r"http://([\w-]+):5001", override).group(1)
    assert host not in services


def test_compose_configuration_only_names_existing_services():
    """Regression check for INC-007: every hostname the app is given must be a compose service."""
    services = _compose("docker-compose.yml")
    canary = _compose("docker-compose.canary.yml")
    known = set(services) | set(canary)
    for name, svc in {**services, **canary}.items():
        for key, value in (svc.get("environment") or {}).items():
            for host in re.findall(r"://(?:[^@/\s]*@)?([\w-]+):\d+", str(value)):
                assert host in known, f"{name}.{key} points at unknown host {host}"
            if key == "SFTP_HOST":
                assert value in known


def test_broken_release_breaks_an_existing_name():
    text = (ROOT / "deploy" / "broken-release" / "Dockerfile").read_text(encoding="utf-8")
    assert f'"{config.TRAVEL_GSI}"' in text


def test_inc007_cause_is_in_the_request_log_but_not_in_the_response(client, monkeypatch):
    def unreachable(*args, **kwargs):
        raise EndpointConnectionError(endpoint_url="http://moto-aws:5001/")

    monkeypatch.setattr(repository, "travel_for_employee", unreachable)
    r = client.get("/employees/E00001/travel", headers={"Authorization": f"Bearer {token_for(client, 'ald-admin')}"})
    assert r.status_code == 500 and r.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "moto-aws" not in r.text
    last = json.loads((config.LOG_DIR / "api_main.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert last["error_detail"].startswith("EndpointConnectionError")
    assert "http://moto-aws:5001/" in last["error_detail"]
