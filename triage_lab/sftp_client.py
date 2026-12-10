"""Upstream feed simulator: uploads daily CSV batches over SFTP with paramiko."""
from __future__ import annotations

from pathlib import Path

import paramiko

from . import config


def upload(files: list[Path], remote_dir: str = "/inbound") -> list[str]:
    transport = paramiko.Transport((config.SFTP_HOST, config.SFTP_PORT))
    try:
        transport.connect(username=config.SFTP_USER, password=config.SFTP_PASSWORD)
        sftp = paramiko.SFTPClient.from_transport(transport)
        uploaded = []
        for f in files:
            remote = f"{remote_dir}/{f.name}"
            sftp.put(str(f), remote)
            uploaded.append(remote)
        sftp.close()
        return uploaded
    finally:
        transport.close()


def list_dir(remote_dir: str = "/inbound") -> list[str]:
    transport = paramiko.Transport((config.SFTP_HOST, config.SFTP_PORT))
    try:
        transport.connect(username=config.SFTP_USER, password=config.SFTP_PASSWORD)
        sftp = paramiko.SFTPClient.from_transport(transport)
        names = sorted(sftp.listdir(remote_dir))
        sftp.close()
        return names
    finally:
        transport.close()
