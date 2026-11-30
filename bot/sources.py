"""Small, first-party editorial desks. A feed item is a lead, never evidence."""

from datetime import date, timedelta
from html.parser import HTMLParser
import json
import logging
import os
import re
from urllib.parse import urljoin, urlsplit

import feedparser
import requests


IT_FEED = "https://github.blog/changelog/feed/"
LIFE_LIST = "https://festival.seoul.go.kr/festival/seasonal/list.do"
TRENDS_LIST = (
    "https://mods.go.kr/board.es?bid=a103010601&mid=a10301060100&"
    "ref_bid=218%2C219%2C220%2C10820%2C11815%2C11895%2C11816%2C208%2C0067"
)
HEADERS = {"User-Agent": "my-auto-blog/1.0 (+https://fivejh.com)"}
TIMEOUT = (4, 8)
MAX_BYTES = 500_000
MAX_LEADS = 12
MAX_FETCHES = 6
LIFE_WINDOW = timedelta(days=45)
TREND_WINDOW = timedelta(days=75)


class PageText(HTMLParser):
    """Take visible text from a specified content container, excluding chrome."""

    def __init__(self, container=None):
        super().__init__(convert_charrefs=True)
        self.container = container
        self.depth = 0
        self.skip = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if tag in {"br", "hr", "img", "input", "meta", "link", "source", "wbr"}:
            return
        if self.skip:
            self.skip += 1
        elif tag in {"script", "style", "svg", "noscript", "nav", "footer"}:
            self.skip = 1
        elif self.depth:
            self.depth += 1
        elif self.container is None or self.container in classes:
            self.depth = 1

    def handle_endtag(self, tag):
        if self.skip:
            self.skip -= 1
        elif self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if self.depth and not self.skip:
            self.parts.append(data)

    @property
    def text(self):
        return re.sub(r"\s+", " ", " ".join(self.parts)).strip()


class Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.href = None
        self.parts = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href = dict(attrs).get("href")
            self.parts = []

    def handle_data(self, data):
        if self.href is not None:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.href is not None:
            self.links.append((re.sub(r"\s+", " ", " ".join(self.parts)).strip(), self.href))
            self.href = None


def _get(url):
    response = requests.get(url, headers=HEADERS, timeout=TIMEOUT, stream=True)
    response.raise_for_status()
    if urlsplit(response.url).hostname != urlsplit(url).hostname:
        return None
    kind = response.headers.get("Content-Type", "").lower()
    if kind and not ("html" in kind or "xml" in kind or "rss" in kind):
        return None
    chunks, size = [], 0
    for chunk in response.iter_content(chunk_size=16384):
        if not chunk:
            continue
        size += len(chunk)
        if size > MAX_BYTES:
            return None
        chunks.append(chunk)
    return b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")


def _text(raw, container=None):
    parser = PageText(container)
    parser.feed(raw)
    return parser.text


def _links(raw):
    parser = Links()
    parser.feed(raw)
    return parser.links


def _relevant(title, text, minimum=2):
    """Require named topic terms in the fetched page, not a generic site shell."""
    words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9.-]{3,}|[가-힣]{3,}", title)]
    excluded = {"github", "changelog", "release", "update", "2026", "2027", "서울", "서울시", "보도자료", "통계"}
    words = [w[:4] if re.fullmatch(r"[가-힣]{5,}", w) else w for w in words if w not in excluded]
    article = text.lower().replace(title.lower(), "", 1)
    return bool(words) and sum(w in article for w in set(words)) >= min(minimum, len(set(words)))


def _candidate(title, url, body):
    return {"title": title, "sources": [{"url": url, "title": title, "excerpt": body[:1800]}]}


def _operator_notes(category):
    """Optional local notes: author/date are required and notes never become sources."""
    path = os.environ.get("BOT_OPERATOR_NOTES_FILE")
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8") as stream:
            records = json.load(stream)
    except (OSError, ValueError, TypeError) as error:
        logging.warning("Operator notes unavailable: %s", error)
        return {}
    from collector import normalize_source_url

    notes = {}
    for record in records if isinstance(records, list) else []:
        if not isinstance(record, dict) or record.get("category") != category:
            continue
        url = normalize_source_url(record.get("url"))
        author, observed, text = (record.get(key) for key in ("author", "observed_at", "text"))
        if not url or not all(isinstance(x, str) and x.strip() for x in (author, observed, text)):
            continue
        try:
            date.fromisoformat(observed)
        except ValueError:
            continue
        notes[url] = f"운영자 메모 ({author.strip()}, {observed.strip()}; 관찰 기록, 출처 아님): {text.strip()[:900]}"
    return notes


def _it_leads():
    raw = _get(IT_FEED)
    if not raw:
        return []
    feed = feedparser.parse(raw)
    if feed.bozo:
        return []
    leads = []
    for entry in feed.entries[:MAX_LEADS]:
        title, url = entry.get("title", ""), entry.get("link", "")
        if url.startswith("https://github.blog/changelog/") and title:
            leads.append((title, url))
    return leads


def _life_leads():
    raw = _get(LIFE_LIST)
    if not raw:
        return []
    leads, seen = [], set()
    for text, href in _links(raw):
        if not re.fullmatch(r"/festival/main/festivalView.do\?festacode=\d+", href):
            continue
        url = urljoin(LIFE_LIST, href)
        if url in seen:
            continue
        seen.add(url)
        match = re.search(r"(20\d\d-\d\d-\d\d)\s*~\s*(20\d\d-\d\d-\d\d)", text)
        if not match:
            continue
        try:
            end = date.fromisoformat(match[2])
        except ValueError:
            continue
        if date.today() <= end <= date.today() + LIFE_WINDOW:
            title = text.split(" 기간", 1)[0]
            leads.append((title, url))
        if len(leads) >= MAX_LEADS:
            break
    return leads


def _trend_leads():
    raw = _get(TRENDS_LIST)
    if not raw:
        return []
    leads = []
    for title, href in _links(raw):
        match = re.search(r"/board\.es\?[^'\"]*act=view[^'\"]*list_no=\d+[^'\"]*", href)
        if not match or not title or any(
            word in title for word in ("사망", "질병", "범죄", "의료", "자살", "금융", "주식")
        ):
            continue
        url = urljoin(TRENDS_LIST, match.group().split("&ref_bid=", 1)[0])
        leads.append((title, url))
        if len(leads) >= MAX_LEADS:
            break
    return leads


def collect_candidates(category, excluded_urls=(), limit=5):
    """Return only fetched, topic-relevant primary sources; fail closed."""
    from collector import normalize_source_url

    desks = {"it": _it_leads, "life": _life_leads, "trends": _trend_leads}
    if category not in desks or limit <= 0:
        return []
    excluded = {normalize_source_url(url) for url in excluded_urls}
    notes = _operator_notes(category)
    seen, results = set(), []
    try:
        leads = desks[category]()
    except (requests.RequestException, ValueError) as error:
        logging.warning("Desk %s unavailable: %s", category, error)
        return []
    for title, url in leads[:MAX_LEADS]:
        url = normalize_source_url(url)
        if not url or url in excluded or url in seen:
            continue
        if not {
            "it": url.startswith("https://github.blog/changelog/"),
            "life": url.startswith("https://festival.seoul.go.kr/festival/main/festivalView.do?festacode="),
            "trends": url.startswith("https://mods.go.kr/board.es?") and "act=view" in url,
        }[category]:
            continue
        seen.add(url)
        if len(seen) > MAX_FETCHES:
            break
        try:
            raw = _get(url)
        except (requests.RequestException, ValueError) as error:
            logging.warning("Source unavailable %s: %s", url, error)
            continue
        if not raw:
            continue
        container = {"it": "editorial-typography", "life": "sub-detail", "trends": "board_content"}[category]
        body = _text(raw, container)
        if category == "it":
            body = body.split(" Related Posts ", 1)[0]
        if len(body) < 160 or not _relevant(title, body, minimum=1 if category == "trends" else 2):
            continue
        if category == "life":
            dates = re.findall(r"20\d\d-\d\d-\d\d", body)
            try:
                current_event = any(date.today() <= date.fromisoformat(d) <= date.today() + LIFE_WINDOW for d in dates)
            except ValueError:
                current_event = False
            if not current_event:
                continue
            if "장소" not in body and "위치" not in body:
                continue
        elif category == "trends":
            metadata = _text(raw, "bv_t")
            posted = re.search(r"게시일\s*(20\d\d-\d\d-\d\d)", metadata)
            try:
                current_release = bool(posted) and date.today() - TREND_WINDOW <= date.fromisoformat(posted[1]) <= date.today()
            except ValueError:
                current_release = False
            if not current_release:
                continue
            # A trend needs a dated comparison with numbers in the actual release.
            if not re.search(r"\d+(?:\.\d+)?\s*(?:%|명|가구|시간|건|원)", body):
                continue
            if not re.search(r"전년|전월|전분기|작년|지난해|2년 전|증가|감소|비교", body):
                continue
            if not re.search(r"20\d\d년|20\d\d\.\s*\d+", body):
                continue
        candidate = _candidate(title, url, body)
        if url in notes:
            candidate["note"] = notes[url]
        results.append(candidate)
        if len(results) >= limit:
            break
    return results
