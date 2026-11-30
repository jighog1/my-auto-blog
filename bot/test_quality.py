import datetime
import json
import os
import tempfile
import unittest
from unittest import mock
import yaml

import main

URL = "https://official.example/nova"
QUOTE = "Nova release supports a new workflow today"
SAMPLE_HEADINGS = ("누가 새 기능을 쓸 수 있나?", "처음 시작할 때 할 일", "변경 결과는 어디에 보이나?")


def candidate(url=URL):
    return {"title": "Nova workflow release", "sources": [
        {"url": url, "title": "Nova workflow release", "excerpt": QUOTE + " and more details from the official site."}
    ]}


def article(category="it", quote=QUOTE, body=None):
    if body is None:
        body = (
            f"Nova release supports a new workflow today [{category} 원문]({URL}).\n\n"
            + "\n\n".join(f"## {h}\n\n내용 [{h}]({URL})." for h in SAMPLE_HEADINGS)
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


def draft(category):
    post = article(category)
    post["claims"] = [{"text": QUOTE, "passage": "S1.1"}]
    post["body"] = "[[C1]]" + "".join(f"\n\n## {h}\n\n다음으로 확인할 점입니다." for h in SAMPLE_HEADINGS)
    return post


class FakeClient:
    def __init__(self, output=None, error=None, verdict=None):
        self.calls = []
        self.output = output
        self.error = error
        self.verdict = verdict or {"supported": True, "relevant": True,
                                   "complete": True, "safe": True, "reason": "verified"}
        self.responses = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        result = (self.output if kwargs["text"]["format"]["name"] == "blog_post"
                  and self.output is not None else self.verdict)
        return type("Response", (), {"output_text": json.dumps(result, ensure_ascii=False)})()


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
        self.excerpt_mock = self.excerpt.start()
        self.addCleanup(self.excerpt.stop)
        self.approved = mock.patch.object(main.collector, "is_approved_source", return_value=True, create=True)
        self.approved.start()
        self.addCleanup(self.approved.stop)

    def published(self, category=None, run_id=None, source=URL, draft=False, days_ago=0):
        now = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days_ago)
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
        client = FakeClient(draft("life"))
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
        self.assertIn("evidence:", saved)
        self.assertIn(QUOTE, saved)
        self.assertEqual(saved.count(URL), 3)
        self.excerpt_mock.assert_not_called()
        frontmatter = yaml.safe_load(saved.split("---", 2)[1])
        self.assertEqual(frontmatter["evidence"], [{"text": QUOTE, "quote": candidate()["sources"][0]["excerpt"], "url": URL}])
        self.assertEqual(self.read_report()["status"], "generated")
        self.assertEqual(self.read_report()["category"], "life")

    def test_draft_cannot_substitute_an_unknown_passage_or_unused_claim(self):
        passages = main.source_passages({URL: {"excerpt": (QUOTE + ". ") * 30}})
        self.assertGreater(len(passages), 1)
        self.assertTrue(all(p["quote"] in (QUOTE + ". ") * 30 for p in passages.values()))
        post = draft("it")
        post["claims"][0]["passage"] = "S9.9"
        with self.assertRaisesRegex(main.QualityHold, "원문 대목"):
            main.assemble_draft(post, passages)
        post["claims"][0]["passage"] = "S1.1"
        post["body"] = "사실 문장의 위치가 없습니다."
        with self.assertRaisesRegex(main.QualityHold, "본문에 연결되지"):
            main.assemble_draft(post, passages)
        post["body"] = "[[C2]]"
        with self.assertRaisesRegex(main.QualityHold, "존재하지 않는"):
            main.assemble_draft(post, passages)

    def test_repeated_comparison_in_fact_and_prose_is_held(self):
        post = draft("trends")
        post["claims"][0]["text"] = "상향은 16.9%, 하향은 16.1%였습니다."
        post["body"] = "상향 16.9%, 하향 16.1%로 차이가 납니다. [[C1]]"
        passages = {"S1.1": {"url": URL, "quote": QUOTE}}
        with self.assertRaisesRegex(main.QualityHold, "비교 수치가 중복"):
            main.assemble_draft(post, passages)
        post["body"] = "[[C1]] 변화 폭과 현재 비중을 구분해 보세요."
        self.assertIn("[원문]", main.assemble_draft(post, passages)["body"])

    def test_trend_opening_and_official_release_date_are_separate(self):
        old_stats = candidate()
        old_stats["title"] = "2024년 소득이동통계 결과"
        post = draft("trends")
        post["title"] = "2024년 소득분위 이동은 무슨 뜻일까?"
        with self.assertRaises(main.QualityHold):
            main._candidate_sources(old_stats, "trends")
        old_stats["sources"][0]["published_on"] = "2026-10-29"
        client = FakeClient(post)
        with mock.patch.object(main, "OpenAI", return_value=client):
            result = main.generate_blog_post_v2("trends", old_stats)
        self.assertIn("2024년", result[0])
        self.assertIn(f"[국가데이터처 발표 자료]({URL}) · 2026년 10월 29일 공개", result[4])
        for call in client.calls:
            self.assertIn("2026-10-29", call["input"])

    def test_statistical_article_rejects_editorial_directions_and_outline(self):
        sources = {URL: {"excerpt": QUOTE, "title": "공식 자료"}}
        post = article("trends")
        with self.assertRaisesRegex(main.QualityHold, "기준 시점"):
            main.validate_post(post, "trends", sources)
        post["title"] = "2024년 소득분위가 올랐다는 것은 무슨 뜻일까?"
        base = post["body"]
        post["body"] = base + "\n\n수치를 인용할 때는 **관찰 기간, 대상 집단, 이동 방향**을 함께 적으세요."
        with self.assertRaisesRegex(main.QualityHold, "편집 지침"):
            main.validate_post(post, "trends", sources)
        post["body"] = base.replace("## 누가 새 기능을 쓸 수 있나?", "## 영향과 한계 · 소득 순위와 금액 구분하기")
        with self.assertRaisesRegex(main.QualityHold, "소제목"):
            main.validate_post(post, "trends", sources)

    def test_second_slot_different_desk_and_daily_cap(self):
        self.published("life", source="https://other.example/old")
        self.assertEqual(main.desk_order(main.get_recent_posts_info())[0], "it")
        client = FakeClient(draft("it"))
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

    def test_recent_source_excluded_and_authority_checked(self):
        self.published("it", source="https://other.example/old")
        with mock.patch.object(main.collector, "collect_candidates", return_value=[], create=True) as collect:
            main.run()
        excluded = collect.call_args.kwargs["excluded_urls"]
        self.assertIn("https://other.example/old", excluded)
        self.approved.stop()
        with mock.patch.object(main.collector, "is_approved_source", return_value=False, create=True):
            with self.assertRaisesRegex(main.QualityHold, "원문"):
                main._candidate_sources(candidate(), "it")

    def test_old_history_does_not_control_recent_desk_or_source_window(self):
        for _ in range(3):
            self.published("life", source="https://old.example/page", days_ago=30)
        self.assertEqual(main.desk_order(main.get_recent_posts_info())[0], "it")
        with mock.patch.object(main.collector, "collect_candidates", return_value=[], create=True) as collect:
            main.run()
        self.assertNotIn("https://old.example/page", collect.call_args.kwargs["excluded_urls"])

    def test_model_budget_holds_after_six_calls(self):
        client = FakeClient({"category": "wrong"})
        with (
            mock.patch.object(main.collector, "collect_candidates", return_value=[candidate()] * 5, create=True),
            mock.patch.object(main, "OpenAI", return_value=client),
        ):
            self.assertIsNone(main.run())
        self.assertEqual(len(client.calls), main.MAX_MODEL_CALLS_PER_RUN)
        self.assertIn("예산", self.read_report()["reason"])

    def test_unavailable_desks_report_failure_without_provider_text(self):
        class SourceUnavailable(Exception):
            pass

        with (
            mock.patch.object(main.collector, "SourceUnavailable", SourceUnavailable, create=True),
            mock.patch.object(main.collector, "collect_candidates", side_effect=SourceUnavailable("secret endpoint"), create=True),
        ):
            with self.assertRaises(RuntimeError):
                main.run()
        payload = self.read_report()
        self.assertEqual(payload["status"], "failed")
        self.assertEqual(len(payload["attempts"]), 3)
        self.assertNotIn("secret", json.dumps(payload))

    def test_unretrieved_quote_and_arbitrary_link_fail_closed(self):
        sources = {URL: {"excerpt": QUOTE + " and more details", "title": "Nova"}}
        with self.assertRaisesRegex(main.QualityHold, "원문"):
            main.validate_post(article("it", quote="A fabricated statement never found at source"), "it", sources)
        invented = article("it")
        invented["body"] += "\n\n[unrelated](https://random.example/fake)"
        with self.assertRaisesRegex(main.QualityHold, "승인되지 않은"):
            main.validate_post(invented, "it", sources)

    def test_semantic_review_rejects_inverted_claims(self):
        sources = {URL: {"excerpt": QUOTE + " and more details", "title": "Nova"}}
        off_topic = article("it")
        off_topic["title"] = "Unrelated sensor travel pressure update"
        main.validate_post(off_topic, "it", sources)
        client = FakeClient(verdict={"supported": False, "relevant": False,
                                     "complete": False, "safe": True, "reason": "inverted"})
        with self.assertRaisesRegex(main.QualityHold, "독립 근거 검토"):
            main.review_evidence(client, main.ModelBudget(), off_topic, "it", sources)

    def test_cross_language_claim_passes_deterministic_checks(self):
        sources = {URL: {"excerpt": "The festival opens on Saturday at nine in the morning.",
                         "title": "Official festival hours"}}
        translated = article("life", quote="The festival opens on Saturday at nine in the morning.")
        translated["claims"][0]["text"] = "축제는 토요일 오전 9시에 문을 엽니다"
        translated["body"] = translated["body"].replace(QUOTE, translated["claims"][0]["text"])
        main.validate_post(translated, "life", sources)

    def test_operator_observation_requires_note(self):
        sources = {URL: {"excerpt": QUOTE + " and more details", "title": "Nova"}}
        observed = article("life")
        observed["body"] += "\n\n운영자가 직접 방문했습니다."
        with self.assertRaisesRegex(main.QualityHold, "방문 전"):
            main.validate_post(observed, "life", sources)
        main.validate_post(observed, "life", sources,
                           operator_note="운영자 메모 (홍길동, 2026-11-30): 직접 관찰")

    def test_unsafe_html_and_markdown_embeds_are_held(self):
        sources = {URL: {"excerpt": QUOTE + " and more details", "title": "Nova"}}
        for snippet in ("<iframe src='https://evil.example'></iframe>",
                        "![tracking pixel](https://evil.example/pixel)",
                        "[click](javascript:alert(1))",
                        "[click][target]\n\n[target]: javascript:alert(1)"):
            unsafe = article("it")
            unsafe["body"] += "\n\n" + snippet
            with self.subTest(snippet=snippet), self.assertRaises(main.QualityHold):
                main.validate_post(unsafe, "it", sources)

    def test_yaml_roundtrip_and_invalid_tags(self):
        evidence = [{"text": QUOTE, "quote": 'Nova says: "yes"', "url": URL}]
        path = main.save_post('Nova: "new" workflow', "Summary", ["Nova", "workflow", "setup"],
                              "it", "Body", [URL], "What changed?", evidence)
        with open(path, encoding="utf-8") as stream:
            metadata = yaml.safe_load(stream.read().split("---", 2)[1])
        self.assertEqual(metadata["title"], 'Nova: "new" workflow')
        self.assertEqual(metadata["evidence"], evidence)
        self.assertEqual(main.get_recent_posts_info()[0]["source_urls"], [URL])
        invalid = article("it")
        invalid["tags"] = ["Nova", "Nova", "<script>"]
        with self.assertRaisesRegex(main.QualityHold, "태그"):
            main.validate_post(invalid, "it", {URL: {"excerpt": QUOTE, "title": "Nova"}})

    def test_skipped_desk_is_reported_before_successful_desk(self):
        with (
            mock.patch.object(main.collector, "collect_candidates", return_value=[candidate()], create=True),
            mock.patch.object(main, "generate_blog_post_v2", side_effect=[
                main.QualityHold("근거 부족"),
                ("Nova workflow release: setup and result", "요약", ["Nova", "workflow", "change"], "trends",
                 "본문\n\n## 참고자료\n\n- " + URL, [URL], "무엇이 달라졌나요?",
                 [{"text": QUOTE, "quote": QUOTE, "url": URL}]),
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
