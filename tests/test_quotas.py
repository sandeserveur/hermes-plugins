import subprocess
import time
import unittest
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

    def test_timeout_below_ui_limit(self):
        self.assertLess(api.COMMAND_TIMEOUT, 40)
        with mock.patch.object(api.subprocess, "run", return_value=completed("{}")) as run:
            api._run_json(["x"])
        self.assertEqual(run.call_args.kwargs["timeout"], api.COMMAND_TIMEOUT)


class CollectTest(unittest.TestCase):
    def setUp(self):
        api._cache.update({"at": 0.0, "data": None, "ttl": api.CACHE_SECONDS})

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

    def test_antigravity(self):
        payload = {"command": {"data": {"groups": [{"name": "Gemini Pro", "buckets": [
            {"window": "7d", "remaining_fraction": 0.5, "reset_time": "1970-01-01T00:00:00Z"},
            {"window": "5h", "remaining_fraction": 0.75, "resets_at": "2026-01-01T00:00:00Z"}]}]}}}
        with mock.patch.object(api, "_run_json", return_value=payload):
            group = api._antigravity()[0]
        self.assertEqual(group["id"], "gemini")
        self.assertEqual(group["windows"][0], {"window": "5h", "used": 25, "resets_at": "2026-01-01T00:00:00Z"})
        self.assertIsNone(group["windows"][1]["resets_at"])


if __name__ == "__main__":
    unittest.main()
