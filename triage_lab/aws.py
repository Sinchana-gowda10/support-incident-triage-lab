"""boto3 factory. The only AWS-specific switch is the optional endpoint override."""
from __future__ import annotations

import threading

import boto3
from botocore.config import Config

from . import config

_local = threading.local()
_BOTO_CFG = Config(retries={"max_attempts": 3, "mode": "standard"})


def _cache() -> dict:
    if not hasattr(_local, "cache"):
        _local.cache = {}
    return _local.cache


def client(service: str):
    key = ("client", service, config.aws_endpoint())
    cache = _cache()
    if key not in cache:
        cache[key] = boto3.client(
            service,
            region_name=config.aws_region(),
            endpoint_url=config.aws_endpoint(),
            config=_BOTO_CFG,
        )
    return cache[key]


def resource(service: str):
    key = ("resource", service, config.aws_endpoint())
    cache = _cache()
    if key not in cache:
        cache[key] = boto3.resource(
            service,
            region_name=config.aws_region(),
            endpoint_url=config.aws_endpoint(),
            config=_BOTO_CFG,
        )
    return cache[key]


def table(name: str):
    return resource("dynamodb").Table(name)


def reset() -> None:
    """Drop cached clients (used by tests that switch moto contexts)."""
    _cache().clear()
