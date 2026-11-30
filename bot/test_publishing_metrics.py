import unittest
from unittest.mock import patch

from publishing_metrics import finalize, month_range, run_event


class PublishingMetricsTest(unittest.TestCase):
    def test_generated_pr_is_published_only_after_merge(self):
        report = {"status": "generated", "category": "life"}
        self.assertEqual(finalize(report, "success", "success", "158")["status"], "published")
        self.assertEqual(finalize(report, "failure", "failure", "158")["status"], "failed")
        self.assertEqual(finalize(report, "success", "skipped", "")["status"], "failed")

    def test_rejected_candidate_is_not_counted_as_infrastructure_failure(self):
        event = finalize({"status": "held", "category": "it", "reason": "원문 없음"},
                         "success", "skipped", "")
        self.assertEqual(event, {"category": "it", "status": "held", "reason": "원문 없음"})
        self.assertEqual(finalize({}, "failure", "skipped", "")["status"], "failed")

    def test_legacy_run_without_an_artifact_does_not_invent_a_publication(self):
        with patch("publishing_metrics.pages", return_value=[]):
            event = run_event("repos/example/blog", {"id": 1, "conclusion": "success"})
        self.assertEqual(event["status"], "unknown")

    def test_kst_month_end_handles_leap_days_and_year_boundary(self):
        for month, days in [("2024-02", 29), ("2026-12", 31)]:
            start, end = month_range(month)
            self.assertEqual((end - start).days, days)
            self.assertEqual(start.strftime("%z %H:%M"), "+0900 00:00")
