"""Operations commands: monitoring (slo-report, alerts, traffic, status-page), tickets, kb and eval."""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from . import config


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


def _write_json(path: str | None, obj) -> None:
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(obj, indent=2, default=str), encoding="utf-8")


def _rel(p) -> str:
    try:
        return Path(p).resolve().relative_to(config.ROOT).as_posix()
    except ValueError:
        return Path(p).as_posix()


def _now(args) -> datetime:
    from .monitoring import parse_ts
    return parse_ts(args.now) if getattr(args, "now", None) else datetime.now(UTC)


def _freshness(args) -> dict:
    from . import monitoring
    if args.newest_load:
        return {"source": "argument", "newest_load": args.newest_load}
    if args.no_freshness:
        return {"source": "disabled", "newest_load": None}
    try:
        return monitoring.freshness_from_registry()
    except Exception as exc:          # registry unreachable -> report NO_DATA / stale, never crash the run
        return {"source": "error", "error": f"{type(exc).__name__}: {exc}"[:200], "newest_load": None}


def _records(args) -> list[dict]:
    from . import monitoring
    files = [Path(p) for p in args.files] if args.files else monitoring.log_files(args.logs, args.instance)
    return monitoring.read_logs(files)


# --------------------------------------------------------------------------
# monitoring
# --------------------------------------------------------------------------
def slo_report(args) -> int:
    from . import monitoring
    rep = monitoring.slo_report(_records(args), now=_now(args), fresh=_freshness(args))
    _write_json(args.json, rep)
    print(monitoring.format_slo_table(rep))
    return 1 if args.strict and rep["failed"] else 0


def alerts(args) -> int:
    from . import monitoring
    now = _now(args)
    fresh = _freshness(args)
    res = monitoring.evaluate_alerts(_records(args), now=now, fresh=fresh)
    if args.cloudwatch:
        monitoring.ensure_cloudwatch_alerting()
        res["cloudwatch"] = monitoring.apply_to_cloudwatch(
            res, monitoring.freshness_hours(fresh.get("newest_load"), now))
    _write_json(args.json, res)
    print(monitoring.format_alerts(res))
    for a in res.get("cloudwatch", []):
        print(f"  cloudwatch {a['alarm']}: {a['state']}")
    return 1 if args.fail_on_firing and res["firing"] else 0


def traffic_mix(args) -> int:
    from . import traffic
    _print(traffic.synthetic_mix(args.base.rstrip("/"), args.n))
    return 0


def _evaluation() -> dict | None:
    path = config.ROOT / "eval" / "results" / "headline.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def deploy_event(args) -> int:
    from . import status_page as sp
    canary, drill = (json.loads(Path(p).read_text(encoding="utf-8")) for p in (args.canary, args.drill))
    at = args.at or datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    sp.build(Path(args.history_in), None, Path(args.out), args.repo_url, Path(args.events_in),
             sp.deploy_events(args.version, at, args.url, canary, drill), _evaluation())
    print(f"status page: deploy of {args.version} recorded -> {Path(args.out) / 'index.html'}")
    return 0


def status_page(args) -> int:
    from . import status_page as sp
    checks = sp.parse_probe_lines(Path(args.probe).read_text(encoding="utf-8")) if args.probe else []
    slo = json.loads(Path(args.slo).read_text(encoding="utf-8"))
    al = json.loads(Path(args.alerts).read_text(encoding="utf-8"))
    run = sp.make_run(args.run_id, args.at or datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
                      checks, slo, al, url=args.url or "", faults=args.faults or "", mode=args.mode)
    history = sp.build(Path(args.history_in) if args.history_in else None, run, Path(args.out), args.repo_url or "",
                       Path(args.events_in) if args.events_in else None, None, _evaluation())
    print(f"status page: {len(history)} run(s) -> {Path(args.out) / 'index.html'}")
    return 0


# --------------------------------------------------------------------------
# tickets
# --------------------------------------------------------------------------
def _fmt_ticket_row(t: dict) -> str:
    return (f"{t['id']:9} {t['priority'] or '-':3} {t['status']:11} {t['category'] or '-':9} "
            f"{t['kb_id'] or '-':7} due {t['resolve_due'] or '-':20} {t['text'][:60]}")


def tickets(args) -> int:
    from .tickets import escalation, store
    conn = store.connect()
    try:
        if args.tcmd == "ingest":
            _print(store.ingest_feedback(conn, Path(args.csv) if args.csv else None, use_llm=args.llm))
        elif args.tcmd == "new":
            t = store.add(conn, args.text, firm=args.firm, channel=args.channel, customer_severity=args.severity or "")
            t = store.auto_triage(conn, t["id"], use_llm=args.llm)
            print(f"{t['id']} {t['status']} {t['priority']} {t['category']} kb={t['kb_id'] or '-'} "
                  f"owner={t['owner_team']} escalate={'yes' if t['escalate'] else 'no'} path={t['triage_path']}\n"
                  f"rule: {t['triage_rule']}\nack due {t['ack_due']}, resolve due {t['resolve_due']}\n")
            print(t["first_response"])
        elif args.tcmd == "show":
            t = store.get(conn, args.id)
            events = [dict(e) for e in conn.execute("SELECT at, from_status, to_status, note FROM ticket_events "
                                                    "WHERE ticket_id = ? ORDER BY id", (args.id,))]
            _print({**t, "events": events, "sla": store.sla_status(t, datetime.now(UTC))})
        elif args.tcmd == "queue":
            rows = store.queue(conn, args.status)
            for t in rows[: args.limit]:
                print(_fmt_ticket_row(t))
            print(f"{len(rows)} ticket(s) in queue" + (f" (showing {args.limit})" if len(rows) > args.limit else ""))
        elif args.tcmd == "start":
            print(_fmt_ticket_row(store.start(conn, args.id, note=args.note or "")))
        elif args.tcmd == "resolve":
            print(_fmt_ticket_row(store.resolve(conn, args.id, args.note)))
        elif args.tcmd == "escalate":
            _print(escalation.escalate(conn, args.id, args.reason, use_llm=args.llm))
        elif args.tcmd == "sla-report":
            rep = store.sla_report(conn)
            _write_json(args.json, rep)
            _print(rep)
        elif args.tcmd == "metrics":
            rep = store.accuracy(conn)
            _write_json(args.json, rep)
            _print(rep)
    except (KeyError, store.LifecycleError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        conn.close()
    return 0


# --------------------------------------------------------------------------
# kb
# --------------------------------------------------------------------------
def kb(args) -> int:
    from . import faults, kbgen
    incidents = sorted(faults.INCIDENTS) if args.all else [args.incident.upper()]
    results, comparisons = [], []
    for inc in incidents:
        r = kbgen.generate(inc, out_dir=args.out, review_dir=args.reviews, use_llm=not args.no_llm)
        results.append(r)
        comparisons.append(kbgen.compare(inc, r["kb_draft"]))
        print(f"{inc}: {_rel(r['kb_draft'])} + {_rel(r['review'])} "
              f"sections={r['parsed_sections']} llm={'ran' if r['llm']['ran'] else 'skipped'}")
    summary = {"drafts": len(results), "llm_ran": any(r["llm"]["ran"] for r in results),
               "llm": [r["llm"] for r in results][:1],
               "mean_section_coverage": round(sum(c["section_coverage"] for c in comparisons) / len(comparisons), 4),
               "comparisons": comparisons}
    _write_json(args.json, summary)
    for c in comparisons:
        print(f"  {c['incident']} vs {c['hand_written']}: sections {c['sections_covered']}/{c['sections_hand']}, "
              f"mean similarity {c['mean_similarity']}, key facts {len(c['key_facts_in_draft'])}/"
              f"{len(c['key_facts_hand'])}")
    return 0


# --------------------------------------------------------------------------
# eval
# --------------------------------------------------------------------------
def eval_cmd(args) -> int:
    from . import evaluate, llm_client
    if args.ecmd in ("run", "kb") and args.mode == "llm" and not llm_client.enabled():
        print("error: --mode llm needs LLM_BASE_URL (for Ollama: http://127.0.0.1:11434/v1)", file=sys.stderr)
        return 2
    if args.ecmd == "run":
        print(_rel(evaluate.run_triage(args.set, args.mode, Path(args.out), args.shard, args.prompt, args.limit)))
    elif args.ecmd == "kb":
        print(_rel(evaluate.run_kb(args.mode, args.incidents.upper().split(","), Path(args.out), args.prompt)))
    else:
        summary = evaluate.summarise(Path(args.raw), args.set)
        _write_json(args.json, summary)
        if args.headline:
            _write_json(args.headline, evaluate.headline(summary))
        print(evaluate.table(summary))
    return 0


# --------------------------------------------------------------------------
# canary
# --------------------------------------------------------------------------
def canary_cmd(args) -> int:
    from . import canary
    rollout = canary.Rollout(canary.Compose(args.stable, args.candidate), canary.Traffic(args.base),
                             requests_per_step=args.requests)
    result = rollout.run()
    _write_json(args.json, result)
    _print({k: result.get(k) for k in ("outcome", "reason", "serving_image", "seconds")})
    return 0 if result["outcome"] == args.expect else 1


# --------------------------------------------------------------------------
# argparse
# --------------------------------------------------------------------------
def _log_args(p) -> None:
    p.add_argument("--logs", default=None, help=f"log directory (default {config.LOG_DIR})")
    p.add_argument("--instance", default=None, help="only logs/api_<instance>.jsonl")
    p.add_argument("--now", default=None, help="evaluation time, ISO-8601 (default: now)")
    p.add_argument("--newest-load", default=None, help="freshness: newest successful load time (skips DynamoDB)")
    p.add_argument("--no-freshness", action="store_true", help="do not read the file registry")
    p.add_argument("--json", default=None, help="also write the result as JSON")
    p.add_argument("files", nargs="*", help="explicit log files (override --logs)")


def register(sub) -> None:
    p = sub.add_parser("slo-report", aliases=["slo_report"], help="SLIs, error budgets and pass/fail per SLO")
    _log_args(p)
    p.add_argument("--strict", action="store_true", help="exit 1 when an SLO fails")
    p.set_defaults(func=slo_report)

    p = sub.add_parser("alerts", help="evaluate alert rules (optionally set CloudWatch alarm states)")
    _log_args(p)
    p.add_argument("--cloudwatch", action="store_true", help="create metric filters/alarms and set alarm states")
    p.add_argument("--fail-on-firing", action="store_true")
    p.set_defaults(func=alerts)

    p = sub.add_parser("traffic", help="send a synthetic client traffic mix to an API")
    p.add_argument("--base", default=f"http://{config.API_HOST}:{config.API_PORT}")
    p.add_argument("--n", type=int, default=40)
    p.set_defaults(func=traffic_mix)

    p = sub.add_parser("status-page", help="append a monitoring run and rebuild the static status page")
    p.add_argument("--run-id", required=True)
    p.add_argument("--url", default="")
    p.add_argument("--at", default=None)
    p.add_argument("--mode", default="scheduled")
    p.add_argument("--faults", default="")
    p.add_argument("--probe", default=None, help="probe.sh output file")
    p.add_argument("--slo", required=True, help="slo-report --json output")
    p.add_argument("--alerts", required=True, help="alerts --json output")
    p.add_argument("--history-in", default=None)
    p.add_argument("--events-in", default=None, help="events.json of the live page (deploys and rollbacks)")
    p.add_argument("--repo-url", default="")
    p.add_argument("--out", required=True)
    p.set_defaults(func=status_page)

    p = sub.add_parser("deploy-event", help="add a deploy and its rollback drill to the status page")
    p.add_argument("--version", required=True)
    p.add_argument("--canary", required=True, help="canary --json output of the release")
    p.add_argument("--drill", required=True, help="canary --json output of the rollback drill")
    p.add_argument("--history-in", required=True)
    p.add_argument("--events-in", required=True)
    p.add_argument("--at", default=None)
    p.add_argument("--url", default="")
    p.add_argument("--repo-url", default="")
    p.add_argument("--out", required=True)
    p.set_defaults(func=deploy_event)

    p = sub.add_parser("tickets", help="ticket intake, auto-triage, lifecycle and SLA")
    tsub = p.add_subparsers(dest="tcmd", required=True)
    t = tsub.add_parser("ingest", help="load + triage the feedback tickets (data/feedback/user_feedback.csv)")
    t.add_argument("--csv", default=None)
    t.add_argument("--llm", action="store_true", help="use the LLM at LLM_BASE_URL; falls back to the rules")
    t = tsub.add_parser("new", help="open and auto-triage a new ticket")
    t.add_argument("--text", required=True)
    t.add_argument("--firm", default="")
    t.add_argument("--channel", default="Support ticket")
    t.add_argument("--severity", default=None)
    t.add_argument("--llm", action="store_true", help="use the LLM at LLM_BASE_URL; falls back to the rules")
    t = tsub.add_parser("show")
    t.add_argument("id")
    t = tsub.add_parser("queue", help="open tickets by priority and due time")
    t.add_argument("--status", default=None)
    t.add_argument("--limit", type=int, default=25)
    t = tsub.add_parser("start", help="TRIAGED -> IN_PROGRESS")
    t.add_argument("id")
    t.add_argument("--note", default="")
    t = tsub.add_parser("resolve", help="-> RESOLVED")
    t.add_argument("id")
    t.add_argument("--note", required=True)
    t = tsub.add_parser("escalate", help="-> ESCALATED and write an ADO-style escalation record")
    t.add_argument("id")
    t.add_argument("--reason", default="Confirm the defect, provide a fix or workaround within the SLA target.")
    t.add_argument("--llm", action="store_true", help="use the LLM at LLM_BASE_URL; falls back to the template")
    t = tsub.add_parser("sla-report")
    t.add_argument("--json", default=None)
    t = tsub.add_parser("metrics", help="triage accuracy vs the generator's hidden labels")
    t.add_argument("--json", default=None)
    p.set_defaults(func=tickets)

    p = sub.add_parser("kb", help="knowledge-base generation")
    ksub = p.add_subparsers(dest="kcmd", required=True)
    k = ksub.add_parser("generate", help="draft KB article + post-incident review from the records")
    g = k.add_mutually_exclusive_group(required=True)
    g.add_argument("incident", nargs="?")
    g.add_argument("--all", action="store_true")
    k.add_argument("--out", default=None)
    k.add_argument("--reviews", default=None)
    k.add_argument("--no-llm", action="store_true")
    k.add_argument("--json", default=None)
    p.set_defaults(func=kb)

    p = sub.add_parser("eval", help="evaluate the rules classifier and the LLM on labelled tickets")
    esub = p.add_subparsers(dest="ecmd", required=True)
    e = esub.add_parser("run", help="predict every ticket of a set; writes raw JSON lines, resumable")
    e.add_argument("--set", choices=["dev", "test"], required=True)
    e.add_argument("--mode", choices=["rules", "llm"], required=True)
    e.add_argument("--shard", default="0/1", help="INDEX/TOTAL, to split a run over machines")
    e.add_argument("--prompt", default=None, help="triage prompt version (default: prompts/active.json)")
    e.add_argument("--limit", type=int, default=None)
    e.add_argument("--out", default="eval/results/raw")
    e = esub.add_parser("kb", help="draft KB articles and measure how many claims the records support")
    e.add_argument("--mode", choices=["rules", "llm"], required=True)
    e.add_argument("--incidents", required=True, help="comma-separated, e.g. INC-003,INC-004")
    e.add_argument("--prompt", default=None)
    e.add_argument("--out", default="eval/results/raw")
    e = esub.add_parser("report", help="score the raw files and print the comparison table")
    e.add_argument("--raw", default="eval/results/raw")
    e.add_argument("--set", choices=["dev", "test"], required=True)
    e.add_argument("--json", default=None)
    e.add_argument("--headline", default=None, help="also write the short form used by the status page")
    p.set_defaults(func=eval_cmd)

    p = sub.add_parser("canary", help="canary release with SLO check and automatic rollback (compose stack)")
    p.add_argument("--stable", required=True, help="image of the running release")
    p.add_argument("--candidate", required=True, help="image of the new release")
    p.add_argument("--base", default="http://127.0.0.1:8080", help="edge proxy URL")
    p.add_argument("--requests", type=int, default=60, help="requests per traffic step")
    p.add_argument("--expect", choices=["promoted", "rolled_back"], default="promoted",
                   help="exit 0 only for this outcome (rolled_back for the drill)")
    p.add_argument("--json", default=None)
    p.set_defaults(func=canary_cmd)
