"""Central configuration for the Support Incident Triage Lab.

Everything is driven by environment variables so the same code can target:
  * the local moto server (default for the lab), or
  * real AWS: set TRIAGE_LAB_TARGET=aws and remove AWS_ENDPOINT_URL, then use
    normal AWS credentials. No code changes are required.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# ---- AWS (emulated locally by moto in server mode) -------------------------
LOCAL_AWS_DEFAULTS = {
    "AWS_ENDPOINT_URL": "http://127.0.0.1:5001",
    "AWS_DEFAULT_REGION": "ap-south-1",
    "AWS_REGION": "ap-south-1",
    "AWS_ACCESS_KEY_ID": "testing",
    "AWS_SECRET_ACCESS_KEY": "testing",
}

EMPLOYEES_TABLE = os.environ.get("EMPLOYEES_TABLE", "triage-lab-employees")
TRAVEL_TABLE = os.environ.get("TRAVEL_TABLE", "triage-lab-travel")
FILE_REGISTRY_TABLE = os.environ.get("FILE_REGISTRY_TABLE", "triage-lab-file-registry")
TRAVEL_GSI = "firm-employee-index"   # HASH firm_employee ("ALD#E00003"), RANGE start_date
FIRM_GSI = "firm-index"              # HASH firm_id (firm-level reports)
BUCKET = os.environ.get("DATA_BUCKET", "triage-lab-data")
LOG_GROUP = os.environ.get("LOG_GROUP", "/triage-lab/api")

# ---- Local services --------------------------------------------------------
API_HOST = os.environ.get("API_HOST", "127.0.0.1")        # where clients reach the API
API_BIND = os.environ.get("API_BIND", API_HOST)           # interface the API listens on (0.0.0.0 in a container)
API_PORT = int(os.environ.get("API_PORT", "8000"))
DRILL_API_PORT = int(os.environ.get("DRILL_API_PORT", "8100"))
MOTO_PORT = 5001
SFTP_HOST = os.environ.get("SFTP_HOST", "127.0.0.1")      # where the feed client connects
SFTP_BIND = os.environ.get("SFTP_BIND", SFTP_HOST)        # interface the SFTP server listens on
SFTP_PORT = int(os.environ.get("SFTP_PORT", "3373"))
SFTP_USER = os.environ.get("SFTP_USER", "travelfeed")
SFTP_PASSWORD = os.environ.get("SFTP_PASSWORD", "local-demo-only")

# ---- Paths -----------------------------------------------------------------
DATA_DIR = ROOT / "data"
SFTP_ROOT = DATA_DIR / "sftp_root"
SEED_DIR = DATA_DIR / "seed"
PGDATA_DIR = DATA_DIR / "pgdata"
ATHENA_CACHE = DATA_DIR / "athena_cache"
LOG_DIR = ROOT / "logs"
RUN_DIR = ROOT / "run"
EVIDENCE_DIR = ROOT / "evidence"
SQL_DIR = ROOT / "sql"

# ---- Auth ------------------------------------------------------------------
# Demo-only signing key for locally issued bearer tokens.
TOKEN_SIGNING_KEY = os.environ.get("TOKEN_SIGNING_KEY", "local-dev-signing-key-not-for-production")
TOKEN_TTL_SECONDS = 3600

# Fictional client firms (synthetic data only).
FIRMS = {
    "ALD": "Aldervale Consulting (fictional)",
    "BRM": "Brightmoor Engineering (fictional)",
    "CDP": "Cedarpoint Analytics (fictional)",
}

# Demo API clients: client_id -> (secret, firm_id, role)
CLIENTS = {
    "ald-admin": ("ald-admin-demo", "ALD", "firm_admin"),
    "ald-viewer": ("ald-viewer-demo", "ALD", "tier1_viewer"),
    "brm-admin": ("brm-admin-demo", "BRM", "firm_admin"),
    "brm-viewer": ("brm-viewer-demo", "BRM", "tier1_viewer"),
    "brm-hr-integration": ("brm-integration-demo", "BRM", "firm_admin"),
    "cdp-admin": ("cdp-admin-demo", "CDP", "firm_admin"),
    "cdp-viewer": ("cdp-viewer-demo", "CDP", "tier1_viewer"),
    "cdp-hr-feed": ("cdp-feed-demo", "CDP", "firm_admin"),
}

COUNTRIES = ["IN", "US", "GB", "DE", "SG", "AE", "JP", "FR", "NL", "AU", "CA", "CH"]
THRESHOLD_DAYS = 183
REPORT_YEAR = 2026


def apply_local_defaults() -> None:
    """Point boto3 at the local moto server unless TRIAGE_LAB_TARGET=aws."""
    if os.environ.get("TRIAGE_LAB_TARGET", "local").lower() == "aws":
        return
    for key, value in LOCAL_AWS_DEFAULTS.items():
        os.environ.setdefault(key, value)


def aws_region() -> str:
    return os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "ap-south-1"


def aws_endpoint() -> str | None:
    """Endpoint override. None means 'use the real AWS endpoint'."""
    value = os.environ.get("AWS_ENDPOINT_URL", "").strip()
    return value or None
