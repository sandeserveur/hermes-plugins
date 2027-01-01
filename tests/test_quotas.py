import os
import subprocess
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from tests.helpers import load_plugin_api

api = load_plugin_api("quotas")


def completed(stdout="", returncode=0):
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr="")


class RunJsonTest(unittest.TestCase):
    def test_parses_json_after_noise(self):
        with mock.patch.object(api.subprocess, "run", return_value=completed('warning\n{"a": 1}')):
            self.assertEqual(api._run_json(["x"]), {"a": 1})

    def test_rejects_non_zero_exit(self):
        with mock.patch.object(api.subprocess, "run", return_value=completed('{"a": 1}', 2)):
            with self.assertRaises(RuntimeError):
                api._run_json(["x"])

    def test_rejects_output_without_json(self):
        with mock.patch.object(api.subprocess, "run", return_value=completed("boom")):
            with self.assertRaises(ValueError):
                api._run_json(["x"])

    def test_ignores_text_after_json_and_braces_before_it(self):
        out = 'note {not json}\n{"a": {"b": 1}}\ndone {x}'
        with mock.patch.object(api.subprocess, "run", return_value=completed(out)):
            self.assertEqual(api._run_json(["x"]), {"a": {"b": 1}})

    def test_timeout_below_ui_limit(self):
        self.assertLess(api.COMMAND_TIMEOUT, 40)
        with mock.patch.object(api.subprocess, "run", return_value=completed("{}")) as run:
            api._run_json(["x"])
        self.assertEqual(run.call_args.kwargs["timeout"], api.COMMAND_TIMEOUT)


class CollectTest(unittest.TestCase):
    def setUp(self):
        api._cache.update({"at": 0.0, "data": None, "ttl": api.CACHE_SECONDS})
        api._last_good.clear()

    def test_sources_run_in_parallel(self):
        def slow():
            time.sleep(0.4)
            return [{"id": "x"}]

        with mock.patch.object(api, "_anthropic", slow), mock.patch.object(api, "_antigravity", slow):
            start = time.monotonic()
            data = api._collect()
            elapsed = time.monotonic() - start
        self.assertEqual(len(data["groups"]), 2)
        self.assertLess(elapsed, 0.75)

    def test_error_is_reported_and_cached_briefly(self):
        def fail():
            raise RuntimeError("down")

        with mock.patch.object(api, "_anthropic", fail), mock.patch.object(api, "_antigravity", lambda: []):
            data = api.quotas()
        self.assertEqual(data["errors"], ["Anthropic: RuntimeError"])
        self.assertEqual(api._cache["ttl"], api.FAILURE_CACHE_SECONDS)

    def test_success_is_cached_long(self):
        with mock.patch.object(api, "_anthropic", lambda: [{"id": "claude"}]), \
                mock.patch.object(api, "_antigravity", lambda: [{"id": "gemini"}]):
            api.quotas()
        self.assertEqual(api._cache["ttl"], api.CACHE_SECONDS)

    def test_last_good_value_kept_on_failure(self):
        def fail():
            raise RuntimeError("down")

        with mock.patch.object(api, "_anthropic", lambda: [{"id": "claude"}]), \
                mock.patch.object(api, "_antigravity", lambda: [{"id": "gemini"}]):
            api._collect()
        with mock.patch.object(api, "_anthropic", fail), mock.patch.object(api, "_antigravity", lambda: []):
            data = api._collect()
        self.assertEqual(data["groups"], [{"id": "claude"}])
        self.assertEqual(data["errors"], ["Anthropic: RuntimeError"])

    def test_last_good_value_expires(self):
        def fail():
            raise RuntimeError("down")

        api._last_good["Anthropic"] = (time.time() - api.STALE_SECONDS - 1, [{"id": "claude"}])
        with mock.patch.object(api, "_anthropic", fail), mock.patch.object(api, "_antigravity", lambda: []):
            data = api._collect()
        self.assertEqual(data["groups"], [])

    def test_last_good_window_dropped_after_reset(self):
        def fail():
            raise RuntimeError("down")

        past = "2020-01-01T00:00:00+00:00"
        future = "2999-01-01T00:00:00Z"
        api._last_good["Anthropic"] = (time.time() - 60, [{"id": "claude", "windows": [
            {"window": "5h", "used": 90, "resets_at": past}, {"window": "7d", "used": 20, "resets_at": future}]}])
        with mock.patch.object(api, "_anthropic", fail), mock.patch.object(api, "_antigravity", lambda: []):
            data = api._collect()
        self.assertEqual([w["window"] for w in data["groups"][0]["windows"]], ["7d"])

    def test_projection_at_reset(self):
        now = 1_800_000_000
        reset = datetime.fromtimestamp(now + 3.5 * 86400, timezone.utc).isoformat()
        groups = [{"id": "claude", "windows": [{"window": "7d", "used": 30, "resets_at": reset}]}]
        self.assertEqual(api._with_projection(groups, now)[0]["windows"][0]["projected"], 60)
        self.assertNotIn("projected", groups[0]["windows"][0])

    def test_no_projection_early_in_window_or_without_reset(self):
        now = 1_800_000_000
        early = datetime.fromtimestamp(now + 5 * 3600 - 60, timezone.utc).isoformat().replace("+00:00", "Z")
        groups = [{"id": "c", "windows": [{"window": "5h", "used": 1, "resets_at": early},
                                          {"window": "7d", "used": 5, "resets_at": None},
                                          {"window": "7d", "used": 5, "resets_at": "garbage"}]}]
        windows = api._with_projection(groups, now)[0]["windows"]
        self.assertFalse(any("projected" in w for w in windows))

    def test_failed_cache_expires_quickly(self):
        calls = []

        def fetch():
            calls.append(1)
            return []

        with mock.patch.object(api, "_anthropic", fetch), mock.patch.object(api, "_antigravity", fetch):
            api.quotas()
            api._cache["at"] -= api.FAILURE_CACHE_SECONDS + 1
            api.quotas()
        self.assertEqual(len(calls), 4)


class ParsersTest(unittest.TestCase):
    def test_anthropic(self):
        payload = {"windows": [{"label": "Current session", "used_percent": 12.6, "resets_at": "2026-01-01T00:00:00Z"},
                               {"label": "Current week", "used_percent": 40}]}
        with mock.patch.object(api, "_run_json", return_value=payload):
            group = api._anthropic()[0]
        self.assertEqual([w["window"] for w in group["windows"]], ["5h", "7d"])
        self.assertEqual(group["windows"][0]["used"], 13)

    def test_one_percent_is_not_read_as_a_full_quota(self):
        fake = (
            "from types import SimpleNamespace\n"
            "def _usage_windows(value, *, fraction=False):\n"
            "    used = value * 100 if fraction and value <= 1 else value\n"
            "    return [SimpleNamespace(label='Current session', used_percent=used, reset_at=None)]\n"
            "def fetch_account_usage(provider):\n"
            "    return SimpleNamespace(windows=_usage_windows(1.0, fraction=True))\n")
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "agent").mkdir()
            (Path(root) / "agent" / "__init__.py").write_text("")
            (Path(root) / "agent" / "account_usage.py").write_text(fake)
            with mock.patch.dict(os.environ, {"PYTHONPATH": root}), \
                    mock.patch.object(api, "_home", return_value=root):
                group = api._anthropic()[0]
        self.assertEqual(group["windows"][0]["used"], 1)

    def test_falls_back_to_hermes_usage(self):
        payload = {"windows": [{"label": "Current week", "used_percent": 40}]}
        with mock.patch.object(api, "_run_json", side_effect=[RuntimeError("changed"), payload]) as run, \
                self.assertLogs(api.log, "WARNING"):
            group = api._anthropic()[0]
        self.assertEqual(run.call_args.args[0][:2], ["hermes", "usage"])
        self.assertEqual(group["windows"][0]["used"], 40)

    def test_antigravity(self):
        payload = {"command": {"data": {"groups": [{"name": "Gemini Pro", "buckets": [
            {"window": "7d", "remaining_fraction": 0.5, "reset_time": "1970-01-01T00:00:00Z"},
            {"window": "5h", "remaining_fraction": 0.75, "resets_at": "2026-01-01T00:00:00Z"}]}]}}}
        with mock.patch.object(api, "_run_json", return_value=payload):
            group = api._antigravity()[0]
        self.assertEqual(group["id"], "gemini")
        self.assertEqual(group["windows"][0], {"window": "5h", "used": 25, "resets_at": "2026-01-01T00:00:00Z"})
        self.assertIsNone(group["windows"][1]["resets_at"])

    def test_antigravity_window_names_and_bounds(self):
        payload = {"command": {"data": {"groups": [{"name": "Other", "buckets": [
            {"window": "weekly", "remaining_fraction": 1.2},
            {"window": "daily", "remaining_fraction": 0.5},
            {"window": "5h", "remaining_fraction": -0.1}]}]}}}
        with mock.patch.object(api, "_run_json", return_value=payload):
            group = api._antigravity()[0]
        self.assertEqual([(w["window"], w["used"]) for w in group["windows"]], [("5h", 100), ("7d", 0)])

    def test_failure_is_logged(self):
        def fail():
            raise RuntimeError("down")

        with mock.patch.object(api, "_anthropic", fail), mock.patch.object(api, "_antigravity", lambda: []), \
                self.assertLogs(api.log, "WARNING") as logs:
            api._collect()
        self.assertIn("Anthropic", logs.output[0])


if __name__ == "__main__":
    unittest.main()
