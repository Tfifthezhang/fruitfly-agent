"""Explicit connection checks that never send inference requests or service credentials."""
from dataclasses import dataclass
import time
from typing import Mapping

import httpx

from .policy import Route


@dataclass(frozen=True)
class ConnectionCheck:
    mode: str
    seconds: float
    result: str


def check_http(route: Route, url: str, environment: Mapping[str, str] | None = None) -> ConnectionCheck:
    started = time.monotonic()
    try:
        with httpx.Client(timeout=3, follow_redirects=False, **route.client_options(environment)) as client:
            with client.stream('HEAD', url) as response:
                result = f'HTTP {response.status_code}'
    except httpx.ProxyError:
        result = 'proxy connection failed'
    except httpx.TimeoutException:
        result = 'connection check timed out'
    except (httpx.HTTPError, ValueError, OSError):
        result = 'connection failed'
    return ConnectionCheck(route.mode, time.monotonic() - started, result)
