import json
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from tests.helpers import load_plugin_api

api = load_plugin_api("team")

TASKS = ("create table tasks (id text primary key, title text not null, assignee text, status text not null, "
         "created_at integer not null, started_at integer, completed_at integer, result text)")
RUNS = "create table task_runs (id integer primary key, task_id text, summary text)"


class TeamStatusTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        for name in ("developpeur", "chercheur"):
            (self.home / "profiles" / name).mkdir(parents=True)
            (self.home / "profiles" / name / "config.yaml").write_text("")
        patcher = mock.patch.object(api, "_home", return_value=self.home)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        roles = mock.patch.object(api, "_role_overrides", return_value={})
        roles.start()
        self.addCleanup(roles.stop)

    def kanban(self, rows, runs=()):
        with sqlite3.connect(self.home / "kanban.db") as c:
            c.execute(TASKS)
            c.execute(RUNS)
            c.executemany("insert into tasks values (?,?,?,?,?,?,?,?)", rows)
            c.executemany("insert into task_runs (task_id, summary) values (?,?)", runs)

    def state(self, profile, session_started, tool_calls):
        with sqlite3.connect(self.home / "profiles" / profile / "state.db") as c:
            c.execute("create table sessions (id text, model text, started_at real, source text)")
            c.execute("create table messages (id integer primary key, session_id text, tool_calls text)")
            c.execute("insert into sessions values ('s1', 'opus', ?, 'kanban')", (session_started,))
            c.execute("insert into messages (session_id, tool_calls) values ('s1', ?)", (tool_calls,))

    def role(self, data, profile):
        return next(r for r in data["roles"] if r["profile"] == profile)

    def test_missing_kanban_db(self):
        data = api.status()
        self.assertEqual({r["state"] for r in data["roles"]}, {"idle"})

    def test_last_sorted_by_completed_at(self):
        self.kanban([
            ("a", "old created, finished last", "developpeur", "done", 1, 2, 300, None),
            ("b", "new created, finished first", "developpeur", "done", 50, 51, 100, "result b"),
        ], runs=[("a", "summary a")])
        last = self.role(api.status(), "developpeur")["last"]
        self.assertEqual(last["title"], "old created, finished last")
        self.assertEqual(last["summary"], "summary a")

    def test_review_and_scheduled_are_queued(self):
        self.kanban([
            ("a", "in review", "developpeur", "review", 1, None, None, None),
            ("b", "scheduled", "chercheur", "scheduled", 2, None, None, None),
        ])
        data = api.status()
        for profile in ("developpeur", "chercheur"):
            role = self.role(data, profile)
            self.assertEqual((role["state"], role["queued"]), ("queued", 1))

    def test_active_tasks_not_truncated(self):
        rows = [(f"d{i}", f"done {i}", "chercheur", "done", 1000 + i, 1, 2, None) for i in range(400)]
        rows.append(("r", "running", "developpeur", "running", 1, None, None, None))
        self.kanban(rows)
        role = self.role(api.status(), "developpeur")
        self.assertEqual(role["state"], "working")
        self.assertGreaterEqual(role["task"]["elapsed"], 0)

    def test_blocked_reason_is_the_latest_one(self):
        self.kanban([("b", "needs you", "developpeur", "blocked", 1, 2, None, None)])
        events = [("b", "blocked", json.dumps({"reason": "old question"})),
                  ("b", "unblocked", None),
                  ("b", "blocked", json.dumps({"reason": "May I delete\n  indexer 8?"}))]
        with sqlite3.connect(self.home / "kanban.db") as c:
            c.execute("create table task_events (id integer primary key, task_id text, kind text, payload text)")
            c.executemany("insert into task_events (task_id, kind, payload) values (?,?,?)", events)
        blocked = self.role(api.status(), "developpeur")["blocked"]
        self.assertEqual(blocked["reason"], "May I delete indexer 8?")

    def test_blocked_without_events_table(self):
        self.kanban([("b", "needs you", "developpeur", "blocked", 1, 2, None, None)])
        role = self.role(api.status(), "developpeur")
        self.assertEqual(role["state"], "blocked")
        self.assertIsNone(role["blocked"]["reason"])

    def test_null_session_started_at(self):
        now = int(time.time())
        self.kanban([("r", "run", "developpeur", "running", now, now, None, None)])
        self.state("developpeur", None, "[]")
        role = self.role(api.status(), "developpeur")
        self.assertIsNone(role["action"])

    def test_command_is_not_returned_raw(self):
        now = int(time.time())
        self.kanban([("r", "run", "developpeur", "running", now, now, None, None)])
        call = [{"function": {"name": "terminal", "arguments": json.dumps({"command": "/usr/bin/curl -H 'Authorization: secret' x"})}}]
        self.state("developpeur", now, json.dumps(call))
        role = self.role(api.status(), "developpeur")
        self.assertEqual(role["action"], "terminal · curl")
        self.assertEqual(role["model"], "opus")


class RoleOverridesTest(unittest.TestCase):
    def test_invalid_roles_file_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "profiles" / "dev").mkdir(parents=True)
            (home / "profiles" / "dev" / "config.yaml").write_text("")
            for content in ('["dev"]', '{"dev": "x"}', '{"dev": {"emoji": 3, "label": null}}'):
                with mock.patch.object(api.Path, "read_text", return_value=content):
                    self.assertEqual(api._roles(home), [("dev", "🤖", "Dev")])

    def test_roles_file_lives_in_hermes_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / api.ROLES_FILE).write_text('{"dev": {"emoji": "x", "label": "Dev X"}}', encoding="utf-8")
            self.assertEqual(api._role_overrides(home), {"dev": {"emoji": "x", "label": "Dev X"}})
            self.assertEqual(api._roles_file(home), home / api.ROLES_FILE)

    def test_legacy_roles_file_used_when_home_file_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            legacy = Path(tmp) / "plugin" / "roles.json"
            legacy.parent.mkdir()
            legacy.write_text('{"dev": {"emoji": "y"}}', encoding="utf-8")
            with mock.patch.object(api, "__file__", str(legacy.with_name("plugin_api.py"))):
                self.assertEqual(api._role_overrides(home), {"dev": {"emoji": "y"}})
                (home / api.ROLES_FILE).write_text('{"dev": {"emoji": "z"}}', encoding="utf-8")
                self.assertEqual(api._role_overrides(home), {"dev": {"emoji": "z"}})

    def test_unreadable_profiles_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "profiles").mkdir()
            with mock.patch.object(api.Path, "iterdir", side_effect=PermissionError):
                self.assertEqual(api._roles(Path(tmp)), [])

    def test_db_path_is_uri_encoded(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "a #b?c" / "kanban.db"
            db.parent.mkdir()
            with closing(sqlite3.connect(db)) as c:
                c.execute(TASKS)
                c.execute(RUNS)
                c.execute("insert into tasks values ('t1','T','dev','running',1,1,null,null)")
                c.commit()
            active, _ = api._load_tasks(db)
        self.assertEqual([t["id"] for t in active], ["t1"])


class DescribeCallTest(unittest.TestCase):
    def test_malformed_tool_calls(self):
        for raw in ("{", "123", '"text"', "[]", '["x"]', '{"function": "x"}', '[{"function": {"name": "a", "arguments": "[1]"}}]'):
            self.assertIsInstance(api._describe_call(raw), str)

    def test_dict_tool_call(self):
        raw = json.dumps({"name": "read_file", "arguments": {"path": "/tmp/a"}})
        self.assertEqual(api._describe_call(raw), "read_file · /tmp/a")


if __name__ == "__main__":
    unittest.main()
