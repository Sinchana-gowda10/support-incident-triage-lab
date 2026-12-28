"""Single entry point: python -m triage_lab <command>."""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys

from . import config


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


def check_env(_args) -> int:
    from importlib.metadata import PackageNotFoundError, version

    report = {"python": sys.version.split()[0], "platform": platform.platform(),
              "venv": sys.prefix != sys.base_prefix, "PYTHONUTF8": os.environ.get("PYTHONUTF8")}
    pkgs = {}
    for name in ("boto3", "moto", "fastapi", "uvicorn", "paramiko", "sftpserver", "duckdb", "pgserver",
                 "psycopg", "pytest", "playwright"):
        try:
            pkgs[name] = version(name)
        except PackageNotFoundError:
            pkgs[name] = "MISSING"
    report["packages"] = pkgs
    node = shutil.which("node")
    report["node"] = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip() if node else "MISSING"
    newman_bin = config.ROOT / "node_modules" / ".bin" / ("newman.cmd" if os.name == "nt" else "newman")
    report["newman_local"] = newman_bin.exists()
    report["aws_target"] = os.environ.get("TRIAGE_LAB_TARGET", "local")
    report["ok"] = "MISSING" not in pkgs.values() and node is not None
    _print(report)
    return 0 if report["ok"] else 1


def start_services(args) -> int:
    from . import services
    _print(services.start(with_api=not args.no_api))
    return 0


def stop_services(_args) -> int:
    from . import services
    _print(services.stop())
    return 0


def seed(_args) -> int:
    from . import pipeline
    _print(pipeline.seed())
    return 0


def ingest(_args) -> int:
    from . import pipeline
    _print(pipeline.ingest())
    return 0


def serve(args) -> int:
    import uvicorn
    uvicorn.run("triage_lab.api:app", host=config.API_BIND, port=args.port, log_level="info")
    return 0


def drill(args) -> int:
    from . import drill as drill_mod
    from . import faults
    incidents = sorted(faults.INCIDENTS) if args.all else [args.incident.upper()]
    summary = drill_mod.run(incidents)
    _print(summary)
    return 0 if all(summary[i]["validation_passed"] for i in incidents) else 2


def report(_args) -> int:
    from . import report as report_mod
    _print(report_mod.build())
    return 0


def sync(_args) -> int:
    from . import replica
    _print(replica.sync())
    return 0


def main(argv: list[str] | None = None) -> int:
    config.apply_local_defaults()
    parser = argparse.ArgumentParser(prog="python -m triage_lab", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check-env", help="verify Python packages, node/newman").set_defaults(func=check_env)
    p = sub.add_parser("start-services", help="start moto, PostgreSQL, SFTP and the API in the background")
    p.add_argument("--no-api", action="store_true")
    p.set_defaults(func=start_services)
    sub.add_parser("seed", help="reset lab data and load the seeded dataset").set_defaults(func=seed)
    sub.add_parser("ingest", help="SFTP upload daily batches -> loader -> replica sync").set_defaults(func=ingest)
    p = sub.add_parser("serve", help="run the API in the foreground")
    p.add_argument("--port", type=int, default=config.API_PORT)
    p.set_defaults(func=serve)
    p = sub.add_parser("drill", help="run incident drills")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--incident", help="e.g. INC-003")
    g.add_argument("--all", action="store_true")
    p.set_defaults(func=drill)
    sub.add_parser("sync", help="refresh the PostgreSQL reporting replica").set_defaults(func=sync)
    sub.add_parser("report", help="collect measured metrics into evidence/report").set_defaults(func=report)
    sub.add_parser("stop-services", help="stop background services").set_defaults(func=stop_services)
    from . import cli_v2
    cli_v2.register(sub)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
