"""Local SFTP endpoint (real SSH/SFTP protocol) on 127.0.0.1:3373.

Uses the `sftpserver` package's paramiko SFTP handler (StubSFTPServer) rooted
at data/sftp_root, plus password authentication for the upstream feed user.
If the package cannot be imported, a minimal paramiko SFTPServerInterface
implementation is used instead. The RSA host key is generated at runtime under
run/ and is never committed.
"""
from __future__ import annotations

import logging
import os
import socket
import threading

import paramiko

from . import config

log = logging.getLogger("sftp")

try:
    from sftpserver.stub_sftp import StubSFTPServer as _Base  # type: ignore
    IMPLEMENTATION = "sftpserver.stub_sftp.StubSFTPServer"
except Exception:  # pragma: no cover - fallback path
    _Base = None
    IMPLEMENTATION = "paramiko SFTPServerInterface (fallback)"


def _make_sftp_handler(root: str):
    if _Base is not None:
        class RootedSFTP(_Base):
            ROOT = root
        return RootedSFTP

    class MinimalSFTP(paramiko.SFTPServerInterface):  # pragma: no cover
        ROOT = root

        def _real(self, path):
            return os.path.join(self.ROOT, self.canonicalize(path).lstrip("/"))

        def list_folder(self, path):
            real = self._real(path)
            out = []
            for name in os.listdir(real):
                attr = paramiko.SFTPAttributes.from_stat(os.stat(os.path.join(real, name)))
                attr.filename = name
                out.append(attr)
            return out

        def stat(self, path):
            return paramiko.SFTPAttributes.from_stat(os.stat(self._real(path)))

        lstat = stat

        def open(self, path, flags, attr):
            mode = "wb" if flags & os.O_WRONLY else "rb"
            fh = open(self._real(path), mode)
            handle = paramiko.SFTPHandle(flags)
            handle.filename = self._real(path)
            handle.readfile = fh
            handle.writefile = fh
            return handle

        def remove(self, path):
            os.remove(self._real(path))
            return paramiko.SFTP_OK

        def mkdir(self, path, attr):
            os.makedirs(self._real(path), exist_ok=True)
            return paramiko.SFTP_OK

    return MinimalSFTP


class FeedAuth(paramiko.ServerInterface):
    def check_auth_password(self, username, password):
        if username == config.SFTP_USER and password == config.SFTP_PASSWORD:
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def get_allowed_auths(self, username):
        return "password"

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED


def host_key() -> paramiko.RSAKey:
    path = config.RUN_DIR / "sftp_host_rsa.key"
    config.RUN_DIR.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        paramiko.RSAKey.generate(2048).write_private_key_file(str(path))
    return paramiko.RSAKey(filename=str(path))


def _handle(conn: socket.socket, key: paramiko.RSAKey, handler) -> None:
    transport = paramiko.Transport(conn)
    transport.add_server_key(key)
    transport.set_subsystem_handler("sftp", paramiko.SFTPServer, handler)
    try:
        transport.start_server(server=FeedAuth())
        channel = transport.accept(30)
        while transport.is_active() and channel is not None:
            transport.join(1)
    except Exception as exc:
        log.warning("sftp session error: %r", exc)
    finally:
        transport.close()


def serve(host: str = config.SFTP_HOST, port: int = config.SFTP_PORT) -> None:
    root = config.SFTP_ROOT
    for sub in ("inbound", "processed", "rejected"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    handler = _make_sftp_handler(str(root))
    key = host_key()
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    sock.listen(16)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log.info("SFTP listening on %s:%s root=%s impl=%s", host, port, root, IMPLEMENTATION)
    while True:
        conn, _ = sock.accept()
        threading.Thread(target=_handle, args=(conn, key, handler), daemon=True).start()


if __name__ == "__main__":
    serve()
