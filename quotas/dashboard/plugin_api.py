"""Quota bar backend: remaining subscription quota (Anthropic OAuth and Google Antigravity), cached for 2 minutes."""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time

from fastapi import APIRouter

router = APIRouter()

CACHE_SECONDS = 120
_cache = {"at": 0.0, "data": None}
_lock = threading.Lock()


def _home() -> str:
    try:
        from hermes_constants import get_hermes_home
        return str(get_hermes_home())
    except ImportError:
        return os.path.expanduser("~/.hermes")


def _run_json(cmd):
    home = _home()
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=60, cwd=home,
                         env={**os.environ, "HOME": home}).stdout
    return json.loads(out[out.index("{"):])


def _anthropic():
    data = _run_json(["hermes", "usage", "--provider", "anthropic", "--json"])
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
            reset = bucket.get("resets_at") or bucket.get("reset_time")
            windows.append({"window": "5h" if bucket["window"] == "5h" else "7d",
                            "used": round((1 - bucket["remaining_fraction"]) * 100),
                            "resets_at": None if not reset or reset.startswith("1970") else reset})
        windows.sort(key=lambda w: w["window"] != "5h")
        groups.append({"id": "gemini" if is_gemini else "antigravity-other",
                       "name": "Gemini" if is_gemini else group["name"],
                       "subscription": f"{group['name']} (Antigravity)", "windows": windows})
    return groups


def _collect():
    groups, errors = [], []
    for name, fetch in (("Anthropic", _anthropic), ("Antigravity", _antigravity)):
        try:
            groups.extend(fetch())
        except Exception as exc:
            errors.append(f"{name}: {type(exc).__name__}")
    return {"groups": groups, "errors": errors, "fetched_at": int(time.time())}


@router.get("/quotas")
def quotas(force: int = 0):
    with _lock:
        if force or not _cache["data"] or time.time() - _cache["at"] > CACHE_SECONDS:
            _cache["data"] = _collect()
            _cache["at"] = time.time()
        return _cache["data"]
