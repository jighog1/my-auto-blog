"""Regression fixtures for first-party editorial desks."""

from datetime import date, timedelta
import json
import os
import tempfile
import unittest
from unittest import mock

import collector
import sources


def page(content, metadata=""):
    return f'<html><div class="bv_t">{metadata}</div><div class="board_content">{content}</div></html>'


class SourceDeskTests(unittest.TestCase):
    def test_authority_is_positive_and_desk_specific(self):
        self.assertTrue(collector.is_approved_source("it", "https://docs.github.com/en/copilot/how-tos/example"))
        self.assertTrue(collector.is_approved_source("it", "https://docs.python.org/3/library/typing.html"))
        self.assertTrue(collector.is_approved_source("it", "https://blog.python.org/2026/11/python-3160-alpha-2-is-now-available/"))
        self.assertFalse(collector.is_approved_source("it", "https://github.blog/changelog/"))
        self.assertFalse(collector.is_approved_source("trends", "https://docs.github.com/en/copilot/how-tos/example"))
        for url in ("https://example.com/nov-24-travel-diary", "https://example.com/nov-26-pressure-sensor", "https://example.com/nov-28-clothing-removal"):
            self.assertFalse(collector.is_approved_source("it", url))

    def test_outage_differs_from_no_current_event(self):
        with mock.patch.object(sources, "_get", return_value=None):
            with self.assertRaises(collector.SourceUnavailable):
                collector.collect_candidates("life")
            with self.assertRaises(collector.SourceUnavailable):
                collector.collect_candidates("trends")
            with self.assertRaises(collector.SourceUnavailable):
                collector.collect_candidates("it")
        old = (date.today() - timedelta(days=8)).isoformat()
        listing = f'<h1>서울축제</h1><a href="/festival/main/festivalView.do?festacode=991">지난 행사 기간 {old} ~ {old}</a>'
        with mock.patch.object(sources, "_get", return_value=listing):
            self.assertEqual(collector.collect_candidates("life"), [])

    def test_same_statistics_release_across_list_pages(self):
        base = "https://mods.go.kr/board.es?act=view&list_no=447696"
        self.assertEqual(collector.normalize_source_url(base + "&tag=&nPage=2"), base)
        self.assertFalse(collector.is_approved_source("trends", base.replace("act=", "unused_act=")))

    def test_article_transport_outage_is_not_a_healthy_empty_day(self):
        url = "https://github.blog/changelog/2026-11-25-example"
        with mock.patch.object(sources, "_it_leads", return_value=[("Example", url)]), \
                mock.patch.object(sources, "_get", side_effect=sources.requests.Timeout):
            with self.assertRaises(collector.SourceUnavailable):
                collector.collect_candidates("it")

    def test_approved_document_body_is_preserved_and_excerpt_is_bounded(self):
        url = "https://docs.github.com/en/copilot/how-tos/example"
        raw = '<html><nav>Unrelated navigation</nav><div class="markdown-body">GitHub Copilot repository instructions tell Copilot how to work in this repository. ' + ('Repository owners can configure custom instructions for code review. ' * 30) + '</div></html>'
        with mock.patch.object(sources, "_get", return_value=raw):
            excerpt = collector.fetch_source_excerpt(url, max_chars=180)
        self.assertEqual(len(excerpt), 180)
        self.assertTrue(excerpt.startswith("GitHub Copilot repository instructions"))
        self.assertNotIn("Unrelated navigation", excerpt)

    def test_redirect_and_malformed_content_are_not_evidence(self):
        class Response:
            url = "https://unrelated.example/article"
            headers = {"Content-Type": "text/html"}
            encoding = "utf-8"

            def raise_for_status(self):
                pass

            def iter_content(self, chunk_size):
                yield b"<article>unrelated</article>"

        with mock.patch.object(sources.requests, "get", return_value=Response()):
            self.assertIsNone(sources._get("https://github.blog/changelog/2026-11-25-example"))
        url = "https://github.blog/changelog/2026-11-25-example"
        with mock.patch.object(sources, "_it_leads", return_value=[("Example article", url)]), mock.patch.object(sources, "_get", return_value="<html><nav>Example article only</nav></html>"):
            self.assertEqual(collector.collect_candidates("it"), [])

    def test_november_pollution_is_rejected_and_official_source_survives(self):
        official = "https://github.blog/changelog/2026-11-25-copilot-code-review-billing-will-default-to-the-organization"
        travel = "https://example.com/november-travel-diary"
        pressure = "https://example.com/pressure-sensor"
        clothing = "https://example.com/clothing-removal-service"
        title = "Copilot code review billing will default to the organization"
        article = (
            '<article class="editorial-typography"><h1>' + title + '</h1><p>'
            'Copilot code review billing for organization members changes on December 30, 2026. '
            'Organizations can select Member billing to retain their current arrangement. '
            'GitHub documents the billing scope and configuration for enterprise owners.</p></article>'
        )
        polluted = {
            travel: '<article class="editorial-typography">November hiking diary with hotels and bus rides.</article>',
            pressure: '<article class="editorial-typography">Pressure sensor specifications for factory machinery.</article>',
            clothing: '<article class="editorial-typography">Clothing removal service product strategy.</article>',
            official: article,
        }
        leads = [(title, url) for url in (travel, pressure, clothing, official)]
        # The desk only accepts its official publisher URL even when polluted leads arrive.
        with mock.patch.object(sources, "_it_leads", return_value=leads), mock.patch.object(
            sources, "_get", side_effect=lambda url: polluted[url]
        ):
            result = collector.collect_candidates("it")
        self.assertEqual([item["sources"][0]["url"] for item in result], [official])
        self.assertIn("organization members changes", result[0]["sources"][0]["excerpt"])

    def test_life_festival_requires_current_dates_and_venue(self):
        future = (date.today() + timedelta(days=5)).isoformat()
        url = "https://festival.seoul.go.kr/festival/main/festivalView.do?festacode=991"
        title = "2026 서울 한국춤 페스티벌"
        body = (
            f'<div class="sub-detail"><h2>{title}</h2><p>기간 {future} ~ {future}</p>'
            '<p>시간 11:00~20:30 장소 서울남산국악당. 한국춤 공연과 시민 참여 행사에 '
            '대한 안내입니다. 이 페스티벌은 가족 방문객에게도 열려 있습니다. '
            '방문 전에 홈페이지에서 공연 시간과 장소를 확인하세요. 현장 사정에 따라 '
            '프로그램과 입장 동선이 바뀔 수 있으므로 주최 측 최신 안내를 확인하세요.</p></div>'
        )
        with mock.patch.object(sources, "_life_leads", return_value=[(title, url)]), mock.patch.object(
            sources, "_get", return_value=body
        ):
            result = collector.collect_candidates("life")
        self.assertEqual(result[0]["sources"][0]["url"], url)

    def test_trends_need_dated_comparison_from_actual_release(self):
        url = "https://mods.go.kr/board.es?mid=a10301060100&bid=219&act=view&list_no=447970"
        title = "2026년 사회조사 결과"
        metadata = f"게시일 {(date.today() - timedelta(days=5)).isoformat()}"
        relevant = page(
            "2026년 사회조사 결과: 가족 관계 만족도는 66.3%로 2년 전보다 2.8%p 증가함. "
            "조사는 전국 가구를 대상으로 진행했으며 가사 공평 분담에 대한 인식과 실제 "
            "생활시간을 비교했다. 사회조사 결과는 집단의 변화를 보여주지만 이 수치는 "
            "모든 개인의 경험을 설명하지는 않는다. 조사 범위와 문항을 확인해야 한다.", metadata
        )
        with mock.patch.object(sources, "_trend_leads", return_value=[(title, url)]), mock.patch.object(
            sources, "_get", return_value=relevant
        ):
            result = collector.collect_candidates("trends")
            self.assertEqual(len(result), 1)
            self.assertEqual(result[0]["sources"][0]["published_on"], metadata.split()[1])
        with mock.patch.object(sources, "_trend_leads", return_value=[(title, url)]), mock.patch.object(
            sources, "_get", return_value=page("2026년 사회조사 결과가 발표되었다. " * 10, metadata)
        ):
            self.assertEqual(collector.collect_candidates("trends"), [])
        hidden_comparison = page("2026년 사회조사 결과의 조사 범위와 방법을 설명한다. " * 60 + relevant, metadata)
        with mock.patch.object(sources, "_trend_leads", return_value=[(title, url)]), mock.patch.object(
            sources, "_get", return_value=hidden_comparison
        ):
            self.assertEqual(collector.collect_candidates("trends"), [])

    def test_unknown_desk_and_excluded_url_fail_closed(self):
        self.assertEqual(collector.collect_candidates("other"), [])
        url = "https://github.blog/changelog/2026-11-25-example"
        with mock.patch.object(sources, "_it_leads", return_value=[("Example", url)]), mock.patch.object(
            sources, "_get", side_effect=AssertionError("excluded URL must not be fetched")
        ):
            self.assertEqual(collector.collect_candidates("it", [url]), [])

    def test_operator_note_has_provenance_and_is_not_a_source(self):
        url = "https://github.blog/changelog/2026-11-25-example"
        record = [
            {"category": "it", "url": url, "author": "editor", "observed_at": "2026-11-25", "text": "Checked the configuration screen."},
            {"category": "it", "url": "https://github.blog/changelog/2026-11-25-future", "author": "editor", "observed_at": "2099-01-01", "text": "Future observation."},
        ]
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".json") as stream:
            json.dump(record, stream)
            stream.flush()
            with mock.patch.dict(os.environ, {"BOT_OPERATOR_NOTES_FILE": stream.name}):
                notes = sources._operator_notes("it")
        self.assertIn("editor, 2026-11-25", notes[url])
        self.assertIn("출처 아님", notes[url])
        self.assertEqual(len(notes), 1)


if __name__ == "__main__":
    unittest.main()
