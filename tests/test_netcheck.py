"""scripts/oncall/netcheck.sh: DNS, TCP, HTTP and TLS checks, exit codes and diagnosis lines."""
from __future__ import annotations

import datetime
import http.server
import ipaddress
import shutil
import ssl
import threading

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from test_oncall_scripts import BASH, free_port, run

pytestmark = pytest.mark.skipif(BASH is None, reason="bash not available")
SCRIPT = "scripts/oncall/netcheck.sh"


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(int(self.path.strip("/") or 200))
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


def serve(context: ssl.SSLContext | None = None):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    if context:
        srv.socket = context.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture
def web():
    srv = serve()
    yield f"127.0.0.1:{srv.server_port}"
    srv.shutdown()


def tls_server(tmp_path, days: int):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "edge")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now - datetime.timedelta(days=30))
            .not_valid_after(now + datetime.timedelta(days=days))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False)
            .sign(key, hashes.SHA256()))
    pem = tmp_path / f"edge{days}.pem"
    pem.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()) + cert.public_bytes(serialization.Encoding.PEM))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(pem)
    return serve(ctx)


def test_netcheck_passes_for_http_and_tcp(web):
    r = run(SCRIPT, f"api=http://{web}/200", f"auth=http://{web}/401", f"db=tcp://{web}")
    assert r.returncode == 0, r.stdout + r.stderr
    api, auth, db = r.stdout.splitlines()[:3]
    assert "dns=PASS(127.0.0.1)" in api and "tcp=PASS(" in api and "http=PASS(200," in api and "tls=SKIP" in api
    assert "http=PASS(401," in auth                 # it answers, so the network path is fine
    assert "http=SKIP" in db and "all 3 services passed" in r.stdout


def test_netcheck_names_the_failing_layer(web):
    r = run(SCRIPT, "-t", "4", "aws=http://moto-aws.invalid:5001/", f"port=tcp://127.0.0.1:{free_port()}",
            f"app=http://{web}/503")
    assert r.returncode == 1
    out = r.stdout
    assert "service=aws dns=FAIL(no address) tcp=SKIP" in out and "wrong service hostname" in out
    assert "service=port dns=PASS(127.0.0.1) tcp=FAIL(" in out
    assert "http=FAIL(503," in out and "server error" in out
    assert "netcheck: FAIL (3 of 3 services)" in out


def test_netcheck_latency_limit(web):
    r = run(SCRIPT, "--max-latency-ms", "0", f"api=http://{web}/200")
    assert r.returncode == 1 and "more than 0 ms" in r.stdout


@pytest.mark.skipif(shutil.which("openssl") is None and BASH is None, reason="openssl not available")
@pytest.mark.parametrize("days,ok", [(60, True), (5, False), (-1, False)])
def test_netcheck_tls_expiry(tmp_path, days, ok):
    srv = tls_server(tmp_path, days)
    r = run(SCRIPT, f"edge=https://127.0.0.1:{srv.server_port}/200")
    srv.shutdown()
    assert r.returncode == (0 if ok else 1), r.stdout + r.stderr
    assert ("tls=PASS(until " if ok else "tls=FAIL(until ") in r.stdout
    assert ("renew it" in r.stdout) == (not ok)


def test_netcheck_usage_errors():
    assert run(SCRIPT, "--nope").returncode == 2
    assert run(SCRIPT, "-t", "abc").returncode == 2
    assert run(SCRIPT, "x=ftp://host:21").returncode == 2
    assert run(SCRIPT, "x=tcp://host").returncode == 2
    assert run(SCRIPT, "--help").returncode == 0
