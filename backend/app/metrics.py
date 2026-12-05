"""Metrics as log lines: one JSON line per API request and per business event.

CloudWatch Logs Insights reads them for the dashboard, so there are no paid custom metrics. The lines
never hold names, emails, private links, IP addresses or ids: only routes, status codes, timings,
error codes and counts.
"""
from __future__ import annotations

import json
import time
from typing import Any


def emit(line_type: str, /, **fields: Any) -> None:
    print(json.dumps({"t": line_type, **fields}, separators=(",", ":"), default=str), flush=True)


def event(name: str, /, **fields: Any) -> None:
    """Something happened that matters to the site: a party hosted, a letter sent, a draw."""
    emit("biz", e=name, **fields)


def request(route: str, status: int, error: str, started: float) -> None:
    emit("req", route=route, status=status, ms=round((time.perf_counter() - started) * 1000),
         **({"err": error} if error else {}))
