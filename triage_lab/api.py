"""MobilityTrack API (fictional): international business travel days per country."""
from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from . import api_logging, auth, config, faults, help_center, repository
from .dates import parse_travel_date
from .errors import ApiError

STATIC = Path(__file__).resolve().parent / "static"

app = FastAPI(title="MobilityTrack API (fictional)", version="2.0.0")


# --------------------------------------------------------------------------
# Middleware: request id, latency, structured log line per request
# --------------------------------------------------------------------------
@app.middleware("http")
async def request_logger(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
    request.state.request_id = request_id
    request.state.log = {}
    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
    except Exception as exc:
        request.state.log["error_code"] = "INTERNAL_ERROR"
        # server-side log only, never in the response: without it INC-007 showed a bare INTERNAL_ERROR
        request.state.log["error_detail"] = f"{type(exc).__name__}: {exc}"[:200]
        response = JSONResponse(
            {"error": {"code": "INTERNAL_ERROR", "message": "Unexpected error", "request_id": request_id}},
            status_code=500,
        )
    latency_ms = round((time.perf_counter() - start) * 1000, 2)
    route = request.scope.get("route")
    record = {
        "level": "ERROR" if status >= 500 else "WARN" if status >= 400 else "INFO",
        "request_id": request_id,
        "method": request.method,
        "route": getattr(route, "path", request.url.path),
        "status": status,
        "latency_ms": latency_ms,
        "firm_id": request.state.log.get("firm_id"),
        "client_id": request.state.log.get("client_id"),
        "error_code": request.state.log.get("error_code"),
        "user_agent": request.headers.get("user-agent", "")[:80],
        "faults": sorted(faults.active()),
    }
    for extra in ("error_detail", "ddb_op", "ddb_scanned", "ddb_returned", "rows_returned", "cross_firm_rows"):
        if extra in request.state.log:
            record[extra] = request.state.log[extra]
    if not request.url.path.startswith("/ui"):
        api_logging.emit(record)
    response.headers["x-request-id"] = request_id
    return response


@app.exception_handler(ApiError)
async def api_error_handler(request: Request, exc: ApiError):
    request.state.log["error_code"] = exc.error_code
    headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
    return JSONResponse(
        {"error": {"code": exc.error_code, "message": exc.message, "request_id": request.state.request_id}},
        status_code=exc.status,
        headers=headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    request.state.log["error_code"] = "VALIDATION_ERROR"
    return JSONResponse(
        {
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()),
                "request_id": request.state.request_id,
            }
        },
        status_code=422,
    )


def principal(request: Request) -> auth.Principal:
    p = auth.parse_authorization(request.headers.get("authorization"))
    request.state.log.update({"firm_id": p.firm_id, "client_id": p.client_id})
    return p


# --------------------------------------------------------------------------
# Models
# --------------------------------------------------------------------------
class TokenRequest(BaseModel):
    client_id: str
    client_secret: str
    expires_in: int | None = Field(default=None, ge=1, le=86400)


class TravelIn(BaseModel):
    employee_id: str = Field(min_length=1, max_length=20)
    country: str = Field(min_length=2, max_length=2)
    start_date: str
    end_date: str
    purpose: str = Field(default="client meeting", max_length=80)


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------
@app.get("/health")
def health():
    return {"status": "ok", "service": "mobilitytrack-api", "faults_active": sorted(faults.active())}


@app.post("/auth/token")
def token(body: TokenRequest, request: Request):
    request.state.log["client_id"] = body.client_id
    result = auth.issue_token(body.client_id, body.client_secret, body.expires_in)
    request.state.log["firm_id"] = result["firm_id"]
    return result


def _own_employee(p: auth.Principal, employee_id: str) -> dict:
    emp = repository.get_employee(employee_id)
    # Same response for "missing" and "other firm" so tenants cannot probe ids.
    if not emp or emp["firm_id"] != p.firm_id:
        raise ApiError(404, "NOT_FOUND", f"Employee {employee_id} not found")
    return emp


@app.get("/employees/{employee_id}")
def get_employee(employee_id: str, p: auth.Principal = Depends(principal)):
    return _own_employee(p, employee_id)


@app.get("/employees/{employee_id}/travel")
def get_employee_travel(employee_id: str, request: Request, year: int = config.REPORT_YEAR,
                        p: auth.Principal = Depends(principal)):
    _own_employee(p, employee_id)
    stats: dict = {}
    records = repository.travel_for_employee(p.firm_id, employee_id, stats)
    request.state.log.update(stats)
    totals = repository.days_by_country(records, year)
    days = {country: d for (_, _, country), d in sorted(totals.items())}
    return {
        "employee_id": employee_id,
        "year": year,
        "records": records,
        "days_by_country": days,
        "flags_183": sorted(c for c, d in days.items() if d >= config.THRESHOLD_DAYS),
    }


@app.post("/travel", status_code=201)
def create_travel(body: TravelIn, request: Request, p: auth.Principal = Depends(principal)):
    if p.role != "firm_admin":
        raise ApiError(403, "FORBIDDEN_ROLE", "firm_admin role required to create travel records")
    start = parse_travel_date(body.start_date, "start_date")
    end = parse_travel_date(body.end_date, "end_date")
    if end < start:
        raise ApiError(422, "VALIDATION_TRIP_LENGTH", "end_date is before start_date")
    if (end - start).days + 1 > 366:
        raise ApiError(422, "VALIDATION_TRIP_LENGTH", "trip longer than 366 days")
    country = body.country.upper()
    if country not in config.COUNTRIES:
        raise ApiError(422, "VALIDATION_COUNTRY", f"unsupported country code {country}")
    _own_employee(p, body.employee_id)
    item = {
        "record_id": repository.natural_key_id(body.employee_id, country, start.isoformat(), end.isoformat()),
        "firm_id": p.firm_id,
        "employee_id": body.employee_id,
        "firm_employee": repository.firm_employee_key(p.firm_id, body.employee_id),
        "country": country,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "purpose": body.purpose,
        "source": "api",
        "source_file": "",
        "loaded_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    repository.put_travel(item)
    return item


@app.get("/reports/days-in-country")
def days_in_country(request: Request, firm: str | None = Query(default=None),
                    year: int = config.REPORT_YEAR, min_days: int = Query(default=150, ge=0),
                    p: auth.Principal = Depends(principal)):
    if faults.is_active("INC-005"):
        # Defect: trusts the ?firm= parameter (or none at all) and skips the role check.
        target_firm = firm.upper() if firm else None
    else:
        if p.role != "firm_admin":
            raise ApiError(403, "FORBIDDEN_ROLE", "firm_admin role required for reports")
        if firm and firm.upper() != p.firm_id:
            raise ApiError(403, "FORBIDDEN_TENANT", "You can only report on your own firm")
        target_firm = p.firm_id
    records = repository.travel_for_firm(target_firm)
    totals = repository.days_by_country(records, year)
    rows = [
        {"firm_id": f, "employee_id": e, "country": c, "days": d, "flag_183": d >= config.THRESHOLD_DAYS}
        for (f, e, c), d in sorted(totals.items())
        if d >= min_days
    ]
    cross = sum(1 for r in rows if r["firm_id"] != p.firm_id)
    request.state.log.update({"rows_returned": len(rows), "cross_firm_rows": cross})
    return {
        "firm_id": target_firm or "ALL",
        "year": year,
        "threshold_days": config.THRESHOLD_DAYS,
        "min_days": min_days,
        "employees_flagged": len({(r["firm_id"], r["employee_id"]) for r in rows if r["flag_183"]}),
        "rows": rows,
    }


# --------------------------------------------------------------------------
# UI
# --------------------------------------------------------------------------
@app.get("/ui", include_in_schema=False)
def ui_index():
    return FileResponse(STATIC / "index.html", media_type="text/html")


@app.get("/ui/app.js", include_in_schema=False)
def ui_js():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    if faults.is_active("INC-004"):
        # Reproduces the bad release: the script looks up a non-existent element id.
        js = js.replace('getElementById("submit-btn")', 'getElementById("submitBtn")')
    return Response(js, media_type="application/javascript", headers={"Cache-Control": "no-store"})


@app.get("/ui/styles.css", include_in_schema=False)
def ui_css():
    return FileResponse(STATIC / "styles.css", media_type="text/css")


@app.get("/ui/help.js", include_in_schema=False)
def ui_help_js():
    return FileResponse(STATIC / "help.js", media_type="application/javascript")


@app.get("/ui/help", include_in_schema=False)
def ui_help():
    return HTMLResponse(help_center.help_index_html())


@app.get("/ui/help/{kb_id}", include_in_schema=False)
def ui_help_article(kb_id: str):
    a = help_center.article(kb_id)
    if a is None:
        return HTMLResponse(help_center.help_not_found_html(kb_id), status_code=404)
    return HTMLResponse(help_center.help_article_html(a))


@app.get("/ui/known-issues", include_in_schema=False)
def ui_known_issues():
    return HTMLResponse(help_center.known_issues_html())
