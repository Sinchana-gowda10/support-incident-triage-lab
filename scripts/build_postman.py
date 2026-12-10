"""Generate the Postman v2.1 collection + local environment for the MobilityTrack API.

Run: .venv\\Scripts\\python scripts\\build_postman.py
Outputs postman/MobilityTrack.postman_collection.json and
postman/MobilityTrack.local.postman_environment.json (both committed).
"""
from __future__ import annotations

import csv
import json
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "postman"
NS = uuid.UUID("6f1c2a52-8d0e-4c1b-9a43-1d2f6b7e9a10")


def first_employee(firm: str) -> str:
    path = ROOT / "data" / "seed" / "employees.csv"
    if path.exists():
        with open(path, encoding="utf-8") as fh:
            return next(r["employee_id"] for r in csv.DictReader(fh) if r["firm_id"] == firm)
    return {"ALD": "E00003", "BRM": "E00002"}[firm]


def lines(text: str) -> list[str]:
    return text.strip("\n").split("\n")


def request(name, method, path, tests, body=None, auth="{{accessToken}}", scheme="Bearer", prerequest=None,
            query=None):
    headers = [{"key": "Content-Type", "value": "application/json"}] if body is not None else []
    if auth:
        headers.append({"key": "Authorization", "value": f"{scheme} {auth}"})
    raw_url = "{{baseUrl}}" + path + ("?" + "&".join(f"{k}={v}" for k, v in query) if query else "")
    item = {
        "id": str(uuid.uuid5(NS, name)),
        "name": name,
        "request": {
            "auth": {"type": "noauth"},
            "method": method,
            "header": headers,
            "url": {
                "raw": raw_url,
                "host": ["{{baseUrl}}"],
                "path": [p for p in path.strip("/").split("/")],
                **({"query": [{"key": k, "value": v} for k, v in query]} if query else {}),
            },
        },
        "event": [{"listen": "test", "script": {"type": "text/javascript", "exec": lines(tests)}}],
    }
    if body is not None:
        item["request"]["body"] = {"mode": "raw", "raw": json.dumps(body, indent=2),
                                   "options": {"raw": {"language": "json"}}}
    if prerequest:
        item["event"].insert(0, {"listen": "prerequest",
                                 "script": {"type": "text/javascript", "exec": lines(prerequest)}})
    return item


ERROR_SCHEMA = """
const errorSchema = {
  type: "object", required: ["error"],
  properties: { error: { type: "object", required: ["code", "message", "request_id"],
    properties: { code: { type: "string" }, message: { type: "string" }, request_id: { type: "string" } } } }
};
"""

COLLECTION_PREREQUEST = """
// Collection-level pre-request: fetch (or refresh) a bearer token into a collection variable.
const exp = Number(pm.collectionVariables.get("tokenExpiresAt") || 0);
if (!pm.collectionVariables.get("accessToken") || Date.now() > exp - 30000) {
  pm.sendRequest({
    url: pm.environment.get("baseUrl") + "/auth/token",
    method: "POST",
    header: { "Content-Type": "application/json" },
    body: { mode: "raw", raw: JSON.stringify({
      client_id: pm.environment.get("clientId"),
      client_secret: pm.environment.get("clientSecret") }) }
  }, function (err, res) {
    if (err || res.code !== 200) { console.error("token fetch failed", err || res.code); return; }
    const body = res.json();
    pm.collectionVariables.set("accessToken", body.access_token);
    pm.collectionVariables.set("tokenExpiresAt", Date.now() + body.expires_in * 1000);
  });
}
"""

VIEWER_TOKEN = """
pm.sendRequest({
  url: pm.environment.get("baseUrl") + "/auth/token", method: "POST",
  header: { "Content-Type": "application/json" },
  body: { mode: "raw", raw: JSON.stringify({ client_id: pm.environment.get("viewerClientId"),
                                             client_secret: pm.environment.get("viewerClientSecret") }) }
}, function (err, res) { pm.collectionVariables.set("viewerToken", res.json().access_token); });
"""

EXPIRED_TOKEN = """
// Get a token that lives 1 second, then wait for it to expire.
pm.sendRequest({
  url: pm.environment.get("baseUrl") + "/auth/token", method: "POST",
  header: { "Content-Type": "application/json" },
  body: { mode: "raw", raw: JSON.stringify({ client_id: pm.environment.get("clientId"),
                                             client_secret: pm.environment.get("clientSecret"),
                                             expires_in: 1 }) }
}, function (err, res) {
  pm.collectionVariables.set("expiredToken", res.json().access_token);
});
setTimeout(function () {}, 2500);
"""


def build() -> tuple[dict, dict]:
    own, other = first_employee("ALD"), first_employee("BRM")
    auth = [
        request("Get token - firm admin", "POST", "/auth/token", ERROR_SCHEMA + """
pm.test("status 200", () => pm.response.to.have.status(200));
pm.test("token schema", () => pm.response.to.have.jsonSchema({
  type: "object", required: ["access_token", "token_type", "expires_in", "firm_id", "role"],
  properties: { access_token: { type: "string", minLength: 20 }, token_type: { const: "Bearer" },
                expires_in: { type: "integer" }, firm_id: { type: "string" }, role: { enum: ["firm_admin", "tier1_viewer"] } } }));
pm.test("role is firm_admin", () => pm.expect(pm.response.json().role).to.eql("firm_admin"));
""", body={"client_id": "{{clientId}}", "client_secret": "{{clientSecret}}"}, auth=None),
        request("Get token - wrong secret returns 401", "POST", "/auth/token", ERROR_SCHEMA + """
pm.test("status 401", () => pm.response.to.have.status(401));
pm.test("error schema", () => pm.response.to.have.jsonSchema(errorSchema));
pm.test("code AUTH_INVALID_CLIENT", () => pm.expect(pm.response.json().error.code).to.eql("AUTH_INVALID_CLIENT"));
""", body={"client_id": "{{clientId}}", "client_secret": "not-the-secret"}, auth=None),
        request("Lowercase bearer scheme accepted (INC-001 regression)", "GET", f"/employees/{own}", """
pm.test("status 200 with 'bearer' scheme (RFC 7235: case-insensitive)", () => pm.response.to.have.status(200));
""", scheme="bearer"),
    ]
    employees = [
        request("Get own employee", "GET", "/employees/{{ownEmployeeId}}", """
pm.test("status 200", () => pm.response.to.have.status(200));
pm.test("employee schema", () => pm.response.to.have.jsonSchema({
  type: "object", required: ["employee_id", "firm_id", "full_name", "home_country", "status"],
  properties: { employee_id: { type: "string", pattern: "^E\\\\d{5}$" }, firm_id: { type: "string" } } }));
pm.test("belongs to caller firm", () => pm.expect(pm.response.json().firm_id).to.eql(pm.environment.get("ownFirm")));
pm.test("has x-request-id header", () => pm.response.to.have.header("x-request-id"));
"""),
        request("Get own employee travel + days per country", "GET", "/employees/{{ownEmployeeId}}/travel", """
pm.test("status 200", () => pm.response.to.have.status(200));
pm.test("travel schema", () => pm.response.to.have.jsonSchema({
  type: "object", required: ["employee_id", "year", "records", "days_by_country", "flags_183"],
  properties: { records: { type: "array", items: { type: "object",
    required: ["record_id", "country", "start_date", "end_date"],
    properties: { start_date: { type: "string", pattern: "^\\\\d{4}-\\\\d{2}-\\\\d{2}$" } } } },
    days_by_country: { type: "object" }, flags_183: { type: "array" } } }));
pm.test("responds under 3 s", () => pm.expect(pm.response.responseTime).to.be.below(3000));
"""),
        request("Employee of another firm returns 404", "GET", "/employees/{{otherFirmEmployeeId}}", ERROR_SCHEMA + """
pm.test("status 404 (no cross-firm existence leak)", () => pm.response.to.have.status(404));
pm.test("error schema", () => pm.response.to.have.jsonSchema(errorSchema));
"""),
    ]
    travel = [
        request("Create travel - ISO 8601 dates", "POST", "/travel", """
pm.test("status 201", () => pm.response.to.have.status(201));
pm.test("record schema", () => pm.response.to.have.jsonSchema({
  type: "object", required: ["record_id", "firm_id", "employee_id", "country", "start_date", "end_date"] }));
pm.test("firm taken from token", () => pm.expect(pm.response.json().firm_id).to.eql(pm.environment.get("ownFirm")));
""", body={"employee_id": "{{ownEmployeeId}}", "country": "SG", "start_date": "2026-12-20",
           "end_date": "2026-12-21", "purpose": "newman regression"}),
        request("Create travel - partner DD-MM-YYYY dates normalised (INC-002)", "POST", "/travel", """
pm.test("status 201 for partner date format", () => pm.response.to.have.status(201));
pm.test("dates normalised to ISO 8601", () => {
  pm.expect(pm.response.json().start_date).to.eql("2026-12-26");
  pm.expect(pm.response.json().end_date).to.eql("2026-12-27");
});
""", body={"employee_id": "{{ownEmployeeId}}", "country": "DE", "start_date": "26-12-2026",
           "end_date": "27-12-2026", "purpose": "partner feed format"}),
        request("Create travel - invalid date returns 422", "POST", "/travel", ERROR_SCHEMA + """
pm.test("status 422", () => pm.response.to.have.status(422));
pm.test("code VALIDATION_DATE_FORMAT", () => pm.expect(pm.response.json().error.code).to.eql("VALIDATION_DATE_FORMAT"));
pm.test("error schema", () => pm.response.to.have.jsonSchema(errorSchema));
""", body={"employee_id": "{{ownEmployeeId}}", "country": "DE", "start_date": "2026-13-45",
           "end_date": "2026-12-27"}),
        request("Create travel - end before start returns 422", "POST", "/travel", """
pm.test("status 422", () => pm.response.to.have.status(422));
pm.test("code VALIDATION_TRIP_LENGTH", () => pm.expect(pm.response.json().error.code).to.eql("VALIDATION_TRIP_LENGTH"));
""", body={"employee_id": "{{ownEmployeeId}}", "country": "DE", "start_date": "2026-12-27",
           "end_date": "2026-12-20"}),
    ]
    reports = [
        request("Days-in-country report - own firm", "GET", "/reports/days-in-country", """
pm.test("status 200", () => pm.response.to.have.status(200));
const body = pm.response.json();
pm.test("report schema", () => pm.response.to.have.jsonSchema({
  type: "object", required: ["firm_id", "year", "threshold_days", "employees_flagged", "rows"],
  properties: { threshold_days: { const: 183 }, rows: { type: "array", items: { type: "object",
    required: ["firm_id", "employee_id", "country", "days", "flag_183"] } } } }));
pm.test("only caller firm rows (tenant isolation)", () => {
  const own = pm.environment.get("ownFirm");
  pm.expect(body.rows.filter(r => r.firm_id !== own).length).to.eql(0);
});
pm.test("flag_183 consistent with days", () => body.rows.forEach(r => pm.expect(r.flag_183).to.eql(r.days >= 183)));
""", query=[("year", "2026"), ("min_days", "183")]),
    ]
    negative = [
        request("Missing token returns 401", "GET", "/employees/{{ownEmployeeId}}", ERROR_SCHEMA + """
pm.test("status 401", () => pm.response.to.have.status(401));
pm.test("code AUTH_MISSING", () => pm.expect(pm.response.json().error.code).to.eql("AUTH_MISSING"));
pm.test("WWW-Authenticate header", () => pm.response.to.have.header("WWW-Authenticate"));
""", auth=None),
        request("Expired token returns 401", "GET", "/employees/{{ownEmployeeId}}", """
pm.test("status 401", () => pm.response.to.have.status(401));
pm.test("code AUTH_EXPIRED", () => pm.expect(pm.response.json().error.code).to.eql("AUTH_EXPIRED"));
""", auth="{{expiredToken}}", prerequest=EXPIRED_TOKEN),
        request("Wrong scheme (Basic) returns 401", "GET", "/employees/{{ownEmployeeId}}", """
pm.test("status 401", () => pm.response.to.have.status(401));
pm.test("code AUTH_INVALID_SCHEME", () => pm.expect(pm.response.json().error.code).to.eql("AUTH_INVALID_SCHEME"));
""", scheme="Basic"),
        request("Tampered token returns 401", "GET", "/employees/{{ownEmployeeId}}", """
pm.test("status 401", () => pm.response.to.have.status(401));
pm.test("code AUTH_INVALID_TOKEN", () => pm.expect(pm.response.json().error.code).to.eql("AUTH_INVALID_TOKEN"));
""", auth="{{accessToken}}x"),
        request("Cross-firm report request denied (INC-005)", "GET", "/reports/days-in-country", ERROR_SCHEMA + """
pm.test("status 403", () => pm.response.to.have.status(403));
pm.test("code FORBIDDEN_TENANT", () => pm.expect(pm.response.json().error.code).to.eql("FORBIDDEN_TENANT"));
pm.test("no other-firm rows in body", () => pm.expect(pm.response.json().rows).to.be.undefined);
""", query=[("firm", "{{otherFirm}}"), ("min_days", "0")]),
        request("Tier 1 viewer cannot run firm report (INC-005)", "GET", "/reports/days-in-country", """
pm.test("status 403", () => pm.response.to.have.status(403));
pm.test("code FORBIDDEN_ROLE", () => pm.expect(pm.response.json().error.code).to.eql("FORBIDDEN_ROLE"));
""", auth="{{viewerToken}}", prerequest=VIEWER_TOKEN, query=[("min_days", "0")]),
        request("Tier 1 viewer cannot create travel", "POST", "/travel", """
pm.test("status 403", () => pm.response.to.have.status(403));
pm.test("code FORBIDDEN_ROLE", () => pm.expect(pm.response.json().error.code).to.eql("FORBIDDEN_ROLE"));
""", auth="{{viewerToken}}", prerequest=VIEWER_TOKEN,
                body={"employee_id": "{{ownEmployeeId}}", "country": "SG", "start_date": "2026-12-20",
                      "end_date": "2026-12-21"}),
    ]

    def folder(name, items, desc):
        return {"name": name, "description": desc, "item": items}

    collection = {
        "info": {
            "_postman_id": str(uuid.uuid5(NS, "collection")),
            "name": "MobilityTrack API (fictional) - Tier 1.5 regression",
            "description": "Regression and negative tests for the MobilityTrack support lab. Synthetic data only.",
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
        },
        "event": [{"listen": "prerequest", "script": {"type": "text/javascript", "exec": lines(COLLECTION_PREREQUEST)}}],
        "variable": [{"key": "accessToken", "value": ""}, {"key": "tokenExpiresAt", "value": "0"},
                     {"key": "viewerToken", "value": ""}, {"key": "expiredToken", "value": ""}],
        "item": [
            folder("Auth", auth, "Token issuance and bearer scheme handling."),
            folder("Employees", employees, "Employee and travel lookups (tenant scoped)."),
            folder("Travel", travel, "Travel record creation incl. partner date format."),
            folder("Reports", reports, "183-day report for the caller's own firm."),
            folder("Negative Tests", negative, "Missing/expired/wrong-scheme tokens, cross-firm and role denial."),
        ],
    }
    env = {
        "id": str(uuid.uuid5(NS, "env-local")),
        "name": "MobilityTrack local",
        "values": [
            {"key": "baseUrl", "value": "http://127.0.0.1:8000", "enabled": True},
            {"key": "clientId", "value": "ald-admin", "enabled": True},
            {"key": "clientSecret", "value": "ald-admin-demo", "enabled": True},
            {"key": "viewerClientId", "value": "ald-viewer", "enabled": True},
            {"key": "viewerClientSecret", "value": "ald-viewer-demo", "enabled": True},
            {"key": "ownFirm", "value": "ALD", "enabled": True},
            {"key": "otherFirm", "value": "BRM", "enabled": True},
            {"key": "ownEmployeeId", "value": own, "enabled": True},
            {"key": "otherFirmEmployeeId", "value": other, "enabled": True},
        ],
        "_postman_variable_scope": "environment",
    }
    return collection, env


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    col, env = build()
    (OUT / "MobilityTrack.postman_collection.json").write_text(json.dumps(col, indent=2) + "\n", encoding="utf-8", newline="\n")
    (OUT / "MobilityTrack.local.postman_environment.json").write_text(json.dumps(env, indent=2) + "\n", encoding="utf-8", newline="\n")
    n = sum(len(f["item"]) for f in col["item"])
    print(f"wrote collection with {n} requests in {len(col['item'])} folders")
