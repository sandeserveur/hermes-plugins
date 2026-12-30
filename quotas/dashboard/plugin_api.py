"""Quota bar backend: remaining subscription quota (Anthropic OAuth and Google Antigravity), cached for 2 minutes."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

from fastapi import APIRouter

router = APIRouter()
log = logging.getLogger(__name__)

WINDOWS = {"5h": "5h", "weekly": "7d", "7d": "7d"}
CACHE_SECONDS = 120
FAILURE_CACHE_SECONDS = 15
COMMAND_TIMEOUT = 35
STALE_SECONDS = 1800
# `hermes usage` reads any utilization <= 1 as a fraction, so 1% used is reported as 100%.
ANTHROPIC_USAGE_SCRIPT = """
import json
from agent import account_usage as usage
build = usage._usage_windows
usage._usage_windows = lambda *args, **kwargs: build(*args, **{**kwargs, "fraction": False})
snapshot = usage.fetch_account_usage("anthropic")
print(json.dumps({"windows": [{"label": w.label, "used_percent": w.used_percent,
                               "resets_at": w.reset_at.isoformat() if w.reset_at else None}
                              for w in snapshot.windows]}))
"""
_cache = {"at": 0.0, "data": None, "ttl": CACHE_SECONDS}
_last_good = {}
_lock = threading.Lock()


def _home() -> str:
    try:
        from hermes_constants import get_hermes_home
        return str(get_hermes_home())
    except ImportError:
        return os.path.expanduser("~/.hermes")


def _run_json(cmd):
    home = _home()
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=COMMAND_TIMEOUT, cwd=home,
                          env={**os.environ, "HOME": home})
    if proc.returncode != 0:
        raise RuntimeError(f"{cmd[0]} exited with code {proc.returncode}")
    out = proc.stdout or ""
    decoder = json.JSONDecoder()
    start = out.find("{")
    while start >= 0:
        try:
            data, _ = decoder.raw_decode(out, start)
        except ValueError:
            start = out.find("{", start + 1)
            continue
        if isinstance(data, dict):
            return data
        start = out.find("{", start + 1)
    raise ValueError(f"{cmd[0]} returned no JSON")


def _anthropic_usage():
    try:
        return _run_json([sys.executable, "-c", ANTHROPIC_USAGE_SCRIPT])
    except (RuntimeError, ValueError) as exc:
        log.warning("quotas: direct usage read failed, falling back to hermes usage: %s", exc)
        return _run_json(["hermes", "usage", "--provider", "anthropic", "--json"])


def _anthropic():
    data = _anthropic_usage()
    windows = {w["label"]: w for w in data.get("windows", [])}
    out = []
    for key, label in (("Current session", "5h"), ("Current week", "7d")):
        if key in windows:
            out.append({"window": label, "used": round(windows[key]["used_percent"]),
                        "resets_at": windows[key].get("resets_at")})
    return [{"id": "claude", "name": "Claude", "subscription": "Claude (Anthropic)", "windows": out}]


def _antigravity():
    data = _run_json(["agy", "-p", "/usage", "--output-format", "json", "--print-timeout", "20s"])
    groups = []
    for group in data["command"]["data"]["groups"]:
        is_gemini = "gemini" in group["name"].lower()
        windows = []
        for bucket in group["buckets"]:
            window = WINDOWS.get(bucket.get("window"))
            if not window:
                continue
            reset = bucket.get("resets_at") or bucket.get("reset_time")
            windows.append({"window": window,
                            "used": min(100, max(0, round((1 - bucket["remaining_fraction"]) * 100))),
                            "resets_at": None if not reset or reset.startswith("1970") else reset})
        windows.sort(key=lambda w: w["window"] != "5h")
        groups.append({"id": "gemini" if is_gemini else "antigravity-other",
                       "name": "Gemini" if is_gemini else group["name"],
                       "subscription": f"{group['name']} (Antigravity)", "windows": windows})
    return groups


def _collect():
    groups, errors = [], []
    sources = (("Anthropic", _anthropic), ("Antigravity", _antigravity))
    pool = ThreadPoolExecutor(max_workers=len(sources))
    try:
        futures = [(name, pool.submit(fetch)) for name, fetch in sources]
        deadline = time.monotonic() + COMMAND_TIMEOUT + 3
        for name, future in futures:
            try:
                result = future.result(timeout=max(0.0, deadline - time.monotonic()))
            except FutureTimeout:
                errors.append(f"{name}: TimeoutError")
                log.warning("quotas: %s timed out", name)
            except Exception as exc:
                errors.append(f"{name}: {type(exc).__name__}")
                log.warning("quotas: %s failed: %s: %s", name, type(exc).__name__, exc)
            else:
                groups.extend(result)
                _last_good[name] = (time.time(), result)
                continue
            at, last = _last_good.get(name, (0.0, []))
            if time.time() - at < STALE_SECONDS:
                groups.extend(last)
    finally:
        pool.shutdown(wait=False)
    return {"groups": groups, "errors": errors, "fetched_at": int(time.time())}


@router.get("/quotas")
def quotas(force: int = 0):
    with _lock:
        if force or not _cache["data"] or time.time() - _cache["at"] > _cache["ttl"]:
            data = _collect()
            _cache["data"] = data
            _cache["at"] = time.time()
            _cache["ttl"] = FAILURE_CACHE_SECONDS if data["errors"] or not data["groups"] else CACHE_SECONDS
        return _cache["data"]
