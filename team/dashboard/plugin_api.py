"""Team board backend: live status of every Hermes profile working the kanban board. Read-only."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from fastapi import APIRouter

router = APIRouter()
ROLES_FILE = "team_roles.json"


def _home() -> Path:
    try:
        from hermes_constants import get_hermes_home
        return Path(get_hermes_home())
    except ImportError:
        return Path.home() / ".hermes"


def _roles_file(home: Path) -> Path:
    path = home / ROLES_FILE
    legacy = Path(__file__).with_name("roles.json")
    return legacy if not path.exists() and legacy.exists() else path


def _role_overrides(home: Path) -> dict:
    try:
        data = json.loads(_roles_file(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {name: entry for name, entry in data.items() if isinstance(entry, dict)}


def _text(value, default: str) -> str:
    return value if isinstance(value, str) and value else default


def _roles(home: Path):
    overrides = _role_overrides(home)
    order = list(overrides)
    profiles = home / "profiles"
    try:
        names = [p.name for p in profiles.iterdir() if (p / "config.yaml").exists()] if profiles.is_dir() else []
    except OSError:
        names = []
    names.sort(key=lambda n: (order.index(n) if n in order else len(order), n))
    return [(n, _text(overrides.get(n, {}).get("emoji"), "🤖"), _text(overrides.get(n, {}).get("label"), n.capitalize()))
            for n in names]


def _ro(path: Path):
    return closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=3))


def _describe_call(raw: str) -> str:
    try:
        calls = json.loads(raw)
    except (TypeError, ValueError):
        return ""
    call = calls[0] if isinstance(calls, list) and calls else calls
    if not isinstance(call, dict):
        return ""
    fn = call.get("function", call)
    if not isinstance(fn, dict):
        return ""
    args = fn.get("arguments") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {}
    if not isinstance(args, dict):
        args = {}
    command = args.get("command")
    if isinstance(command, str) and command.strip():
        detail = command.split()[0].rsplit("/", 1)[-1]
    else:
        detail = args.get("path") or args.get("name") or args.get("query") or ""
    return f"{fn.get('name', '?')} · {str(detail)[:90]}".strip(" ·")


def _current_action(home: Path, profile: str, started_at: float | None):
    db = home / "profiles" / profile / "state.db"
    if not db.exists():
        return None, None
    try:
        with _ro(db) as c:
            row = c.execute("select id, model, started_at from sessions where source='kanban' "
                            "order by started_at desc limit 1").fetchone()
            if not row or (started_at and (row[2] is None or row[2] < started_at - 5)):
                return None, None
            call = c.execute("select tool_calls from messages where session_id=? and tool_calls is not null "
                             "and tool_calls != '' order by id desc limit 1", (row[0],)).fetchone()
    except sqlite3.Error:
        return None, None
    return (_describe_call(call[0]) if call else ""), row[1]


QUEUED = ("ready", "todo", "triage", "review", "scheduled")
ACTIVE = ("running", "blocked") + QUEUED
SUMMARY = ("coalesce((select summary from task_runs r where r.task_id = t.id and summary is not null "
           "order by r.id desc limit 1), result) as summary")


def _load_tasks(db: Path):
    if not db.exists():
        return [], {}
    try:
        with _ro(db) as c:
            c.row_factory = sqlite3.Row
            active = c.execute(
                f"select id, title, assignee, status, started_at from tasks t where status in ({','.join('?' * len(ACTIVE))}) "
                "order by created_at desc", ACTIVE).fetchall()
            done = c.execute(
                f"select id, title, assignee, completed_at, {SUMMARY} from tasks t "
                "where status = 'done' and id = (select id from tasks d where d.assignee = t.assignee "
                "and d.status = 'done' order by coalesce(d.completed_at, 0) desc, d.created_at desc limit 1)"
            ).fetchall()
    except sqlite3.Error:
        return [], {}
    return active, {t["assignee"]: t for t in done}


def _block_reasons(db: Path, task_ids) -> dict:
    if not task_ids:
        return {}
    marks = ",".join("?" * len(task_ids))
    try:
        with _ro(db) as c:
            rows = c.execute(
                f"select task_id, payload from task_events where kind = 'blocked' and task_id in ({marks}) "
                "order by id", list(task_ids)).fetchall()
    except sqlite3.Error:
        return {}
    reasons = {}
    for task_id, payload in rows:
        try:
            reason = json.loads(payload or "{}").get("reason")
        except (ValueError, AttributeError):
            continue
        if isinstance(reason, str) and reason.strip():
            reasons[task_id] = " ".join(reason.split())[:300]
    return reasons


@router.get("/status")
def status():
    home = _home()
    now = time.time()
    tasks, last_done = _load_tasks(home / "kanban.db")
    reasons = _block_reasons(home / "kanban.db", [t["id"] for t in tasks if t["status"] == "blocked"])
    roles = []
    for profile, emoji, label in _roles(home):
        own = [t for t in tasks if t["assignee"] == profile]
        running = next((t for t in own if t["status"] == "running"), None)
        blocked = next((t for t in own if t["status"] == "blocked"), None)
        queued = sum(1 for t in own if t["status"] in QUEUED)
        last = last_done.get(profile)
        action, model = _current_action(home, profile, running["started_at"]) if running else (None, None)
        state = "working" if running else "blocked" if blocked else "queued" if queued else "idle"
        roles.append({
            "profile": profile, "emoji": emoji, "label": label, "state": state,
            "task": {"id": running["id"], "title": running["title"],
                     "elapsed": int(now - (running["started_at"] or now))} if running else None,
            "action": action, "model": model,
            "blocked": {"id": blocked["id"], "title": blocked["title"],
                        "reason": reasons.get(blocked["id"])} if blocked else None,
            "queued": queued,
            "last": {"title": last["title"], "ago": int(now - (last["completed_at"] or now)),
                     "summary": (last["summary"] or "")[:200]} if last else None,
        })
    return {"roles": roles, "now": int(now)}
