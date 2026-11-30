import datetime
import json
import os
import tempfile
import unittest
from unittest import mock

import main

URL = "https://official.example/nova"
QUOTE = "Nova release supports a new workflow today"


def candidate(url=URL):
    return {"title": "Nova workflow release", "sources": [
        {"url": url, "title": "Nova workflow release", "excerpt": "untrusted snippet"}
    ]}


def article(category="it", quote=QUOTE, body=None):
    if body is None:
        body = (
            f"Nova release supports a new workflow today [{category} 원문]({URL}).\n\n"
            + "\n\n".join(f"## {h}\n\n내용 [{h}]({URL})." for h in main.HEADINGS[category])
        )
    return {
        "title": "Nova workflow release: setup and result",
        "summary": "Nova의 새로운 흐름과 적용 조건을 정리합니다.",
        "tags": ["Nova", "workflow", "setup"],
        "category": category,
        "question": "Nova의 새 흐름은 어떻게 적용하나요?",
        "claims": [{"text": QUOTE, "url": URL, "quote": quote}],
        "body": body,
    }


class FakeClient:
    def __init__(self, output=None, error=None):
        self.calls = []
        self.output = output
        self.error = error
        self.responses = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return type("Response", (), {"output_text": json.dumps(self.output, ensure_ascii=False)})()


class EditorialTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.blog = os.path.join(self.temp.name, "blog")
        self.report = os.path.join(self.temp.name, "report.json")
        os.mkdir(self.blog)
        self.patch_blog = mock.patch.object(main, "BLOG_DIR", self.blog)
        self.patch_blog.start()
        self.addCleanup(self.patch_blog.stop)
        self.env = mock.patch.dict(os.environ, {
            "OPENAI_API_KEY": "offline-test",
            "FIVEJH_RUN_REPORT": self.report,
        }, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.excerpt = mock.patch.object(main.collector, "fetch_source_excerpt", return_value=QUOTE + " and more details from the official site.")
        self.excerpt.start()
        self.addCleanup(self.excerpt.stop)

    def published(self, category=None, run_id=None, source=URL, draft=False):
        now = datetime.datetime.now(datetime.timezone.utc)
        name = f"post-{len(os.listdir(self.blog))}.md"
        with open(os.path.join(self.blog, name), "w", encoding="utf-8") as stream:
            stream.write(
                "---\n"
                + f'title: "Earlier {len(os.listdir(self.blog))}"\n'
                + f"pubDatetime: {now.strftime('%Y-%m-%dT%H:%M:%SZ')}\n"
                + f"draft: {str(draft).lower()}\n"
                + (f"category: {category}\n" if category else "")
                + (f"actionsRunId: {run_id}\n" if run_id else "")
                + f"---\n\nOld source {source}\n"
            )

    def read_report(self):
        with open(self.report, encoding="utf-8") as stream:
            return json.load(stream)

    def test_run_generates_category_frontmatter_and_atomic_report(self):
        client = FakeClient(article("life"))
        with (
            mock.patch.object(main.collector, "collect_candidates", return_value=[candidate()], create=True) as collect,
            mock.patch.object(main, "OpenAI", return_value=client),
        ):
            path = main.run()
        self.assertTrue(path)
        self.assertEqual(collect.call_args.args[0], "life")
        self.assertEqual(client.calls[0]["model"], main.OPENAI_MODEL)
        self.assertEqual(client.calls[0]["reasoning"], {"effort": "medium"})
        with open(path, encoding="utf-8") as stream:
            saved = stream.read()
        self.assertIn("category: life", saved)
        self.assertEqual(saved.count(URL), 1 + 3 + 1)
        self.assertEqual(self.read_report()["status"], "generated")
        self.assertEqual(self.read_report()["category"], "life")

    def test_second_slot_different_desk_and_daily_cap(self):
        self.published("life", source="https://other.example/old")
        self.assertEqual(main.desk_order(main.get_recent_posts_info())[0], "it")
        client = FakeClient(article("it"))
        with (
            mock.patch.object(main.collector, "collect_candidates", return_value=[candidate()], create=True) as collect,
            mock.patch.object(main, "OpenAI", return_value=client),
        ):
            main.run()
        self.assertEqual(collect.call_args.args[0], "it")
        self.assertEqual(self.read_report()["status"], "generated")
        with mock.patch.object(main.collector, "collect_candidates", create=True) as collect:
            self.assertIsNone(main.run())
        collect.assert_not_called()
        self.assertEqual(self.read_report()["status"], "held")
        self.assertIn("상한", self.read_report()["reason"])

    def test_draft_does_not_count_and_legacy_is_it(self):
        self.published(draft=True)
        self.published(category=None)
        posts = main.get_recent_posts_info()
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["category"], "it")
        self.assertEqual(main.desk_order(posts)[0], "life")

    def test_run_id_prevents_replay(self):
        self.published("it", run_id="123")
        with (
            mock.patch.dict(os.environ, {"GITHUB_RUN_ID": "123"}),
            mock.patch.object(main.collector, "collect_candidates", create=True) as collect,
        ):
            self.assertIsNone(main.run())
        collect.assert_not_called()
        self.assertEqual(self.read_report()["status"], "held")

    def test_duplicate_source_is_held_before_model(self):
        self.published("it")
        with (
            mock.patch.object(main.collector, "collect_candidates", return_value=[candidate()], create=True),
            mock.patch.object(main, "OpenAI") as openai,
        ):
            self.assertIsNone(main.run())
        openai.assert_not_called()
        self.assertEqual(self.read_report()["attempts"][0]["status"], "held")

    def test_unretrieved_quote_and_arbitrary_link_fail_closed(self):
        sources = {URL: {"excerpt": QUOTE + " and more details", "title": "Nova"}}
        with self.assertRaisesRegex(main.QualityHold, "원문"):
            main.validate_post(article("it", quote="A fabricated statement never found at source"), "it", sources)
        invented = article("it")
        invented["body"] += "\n\n[unrelated](https://random.example/fake)"
        with self.assertRaisesRegex(main.QualityHold, "승인되지 않은"):
            main.validate_post(invented, "it", sources)

    def test_off_topic_quote_and_unchecked_sentence_are_held(self):
        sources = {URL: {"excerpt": QUOTE + " and more details", "title": "Nova"}}
        off_topic = article("it")
        off_topic["title"] = "Unrelated sensor travel pressure update"
        with self.assertRaisesRegex(main.QualityHold, "관련되지"):
            main.validate_post(off_topic, "it", sources)
        extra = article("it")
        extra["body"] = extra["body"].replace(
            "today [it 원문]", "today. A completely invented capability ships on every device worldwide and guarantees perfect results for all users in every country without any setup or limitation [it 원문]"
        )
        with self.assertRaisesRegex(main.QualityHold, "확인되지 않은 설명"):
            main.validate_post(extra, "it", sources)

    def test_skipped_desk_is_reported_before_successful_desk(self):
        with (
            mock.patch.object(main.collector, "collect_candidates", return_value=[candidate()], create=True),
            mock.patch.object(main, "generate_blog_post_v2", side_effect=[
                main.QualityHold("근거 부족"),
                ("Nova workflow release: setup and result", "요약", ["Nova"], "trends",
                 "본문\n\n## 참고자료\n\n- " + URL, [URL], "무엇이 달라졌나요?"),
            ]),
        ):
            self.assertIsNotNone(main.run())
        report = self.read_report()
        self.assertEqual([item["status"] for item in report["attempts"]], ["held", "generated"])
        self.assertEqual(report["category"], "trends")

    def test_api_failure_reports_failed_and_propagates(self):
        with (
            mock.patch.object(main.collector, "collect_candidates", return_value=[candidate()], create=True),
            mock.patch.object(main, "OpenAI", return_value=FakeClient(error=RuntimeError("secret provider text"))),
        ):
            with self.assertRaisesRegex(RuntimeError, "secret provider text"):
                main.run()
        report = self.read_report()
        self.assertEqual(report["status"], "failed")
        self.assertNotIn("secret", json.dumps(report))


if __name__ == "__main__":
    unittest.main()
