"""Offline smoke check for the script entry point."""

import json
import os
import runpy
import tempfile
import unittest
from unittest import mock

class EntryPointTests(unittest.TestCase):
    def test_main_module_holds_without_candidates_and_writes_report(self):
        with tempfile.TemporaryDirectory() as temp:
            report = os.path.join(temp, "report.json")
            with (
                mock.patch.dict(os.environ, {"FIVEJH_RUN_REPORT": report}, clear=True),
                mock.patch("os.listdir", return_value=[]),
                mock.patch("collector.collect_candidates", return_value=[], create=True) as collect,
            ):
                runpy.run_module("main", run_name="__main__")
            with open(report, encoding="utf-8") as stream:
                payload = json.load(stream)
            self.assertEqual(payload["status"], "held")
            self.assertIsNone(payload["category"])
            self.assertEqual(collect.call_count, 3)


if __name__ == "__main__":
    unittest.main()
