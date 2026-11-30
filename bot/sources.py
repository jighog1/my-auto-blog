"""Small, first-party editorial desks. A feed item is a lead, never evidence."""

from datetime import date, datetime, timedelta
from html.parser import HTMLParser
import json
import logging
import os
import re
from zoneinfo import ZoneInfo
from urllib.parse import parse_qs, urljoin, urlsplit

import feedparser
import requests


IT_FEED = "https://github.blog/changelog/feed/"
PYTHON_FEED = "https://blog.python.org/feeds/posts/default"
LIFE_LIST = "https://festival.seoul.go.kr/festival/seasonal/list.do"
TRENDS_LIST = (
    "https://mods.go.kr/board.es?bid=a103010601&mid=a10301060100&"
    "ref_bid=218%2C219%2C220%2C10820%2C11815%2C11895%2C11816%2C208%2C0067"
)
HEADERS = {"User-Agent": "my-auto-blog/1.0 (+https://fivejh.com)"}
TIMEOUT = (4, 8)
MAX_BYTES = 850_000
MAX_LEADS = 12
MAX_FETCHES = 6
LIFE_WINDOW = timedelta(days=45)
TREND_WINDOW = timedelta(days=75)
IT_WINDOW = timedelta(days=30)


class SourceUnavailable(RuntimeError):
    """The desk's upstream could not be read; it was not an empty editorial day."""


def _today():
    return datetime.now(ZoneInfo("Asia/Seoul")).date()


def is_approved_source(category, url):
    """Positive publisher and page paths for direct, category-specific evidence."""
    from collector import normalize_source_url

    url = normalize_source_url(url)
    if not url:
        return False
    parts = urlsplit(url)
    host, path = parts.hostname, parts.path
    if category == "it":
        return (
            host == "github.blog" and bool(re.fullmatch(r"/changelog/20\d\d-[^/]+", path))
            or host == "blog.python.org" and bool(re.fullmatch(r"/20\d\d/\d\d/[^/]+/?", path))
            or host == "docs.github.com" and path.startswith("/en/")
            or host == "docs.python.org" and path.startswith("/3/")
        )
    if category == "life":
        return host == "festival.seoul.go.kr" and path == "/festival/main/festivalView.do" and bool(re.fullmatch(r"festacode=\d+", parts.query))
    if category == "trends":
        params = parse_qs(parts.query)
        numbers = params.get("list_no", [])
        return (host in {"mods.go.kr", "www.mods.go.kr"} and path == "/board.es"
                and params.get("act") == ["view"] and len(numbers) == 1 and numbers[0].isdigit())
    return False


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
        elif self.container is None or self.container in classes or self.container == attrs.get("id") or self.container == tag:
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
    if kind and not ("html" in kind or "xml" in kind or "rss" in kind or (url == PYTHON_FEED and "octet-stream" in kind)):
        return None
    chunks, size = [], 0
    for chunk in response.iter_content(chunk_size=16384):
        if not chunk:
            continue
        size += len(chunk)
        if size > MAX_BYTES:
            return None
        chunks.append(chunk)
    encoding = response.encoding if "charset=" in kind else "utf-8"
    return b"".join(chunks).decode(encoding or "utf-8", errors="replace")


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
            observed_date = date.fromisoformat(observed)
        except ValueError:
            continue
        if observed_date > _today():
            continue
        notes[url] = f"운영자 메모 ({author.strip()}, {observed.strip()}; 관찰 기록, 출처 아님): {text.strip()[:900]}"
    return notes


def _it_leads():
    groups, healthy = [], 0
    for feed_url in (IT_FEED, PYTHON_FEED):
        try:
            raw = _get(feed_url)
            if not raw:
                continue
            feed = feedparser.parse(raw)
            if feed.bozo or not feed.entries:
                continue
            healthy += 1
            group = []
            for entry in feed.entries[:MAX_LEADS // 2]:
                title, url = entry.get("title", ""), entry.get("link", "")
                published = entry.get("published_parsed")
                if not published or not title or not is_approved_source("it", url):
                    continue
                if feed_url == PYTHON_FEED and not re.search(r"Python\s+\d+\.\d+", title, re.IGNORECASE):
                    continue
                posted = date(*published[:3])
                if _today() - IT_WINDOW <= posted <= _today():
                    group.append((title, url))
            groups.append(group)
        except (requests.RequestException, ValueError) as error:
            logging.warning("IT feed unavailable %s: %s", feed_url, error)
    if not healthy:
        raise SourceUnavailable("All IT publisher feeds unavailable")
    leads = []
    for index in range(max((len(group) for group in groups), default=0)):
        for group in groups:
            if index < len(group):
                leads.append(group[index])
    return leads[:MAX_LEADS]


def _life_leads():
    raw = _get(LIFE_LIST)
    if not raw or "서울축제" not in raw:
        raise SourceUnavailable("Seoul festival listing unavailable")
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
        if _today() <= end <= _today() + LIFE_WINDOW:
            title = text.split(" 기간", 1)[0]
            leads.append((title, url))
        if len(leads) >= MAX_LEADS:
            break
    return leads


def _trend_leads():
    raw = _get(TRENDS_LIST)
    if not raw or "국가데이터처" not in raw:
        raise SourceUnavailable("Statistics release listing unavailable")
    leads = []
    for title, href in _links(raw):
        match = re.search(r"/board\.es\?[^'\"]*act=view[^'\"]*list_no=\d+[^'\"]*", href)
        if not match or not title or any(word in title for word in ("사망원인", "자살")):
            continue
        url = urljoin(TRENDS_LIST, match.group().split("&ref_bid=", 1)[0])
        leads.append((title, url))
        if len(leads) >= MAX_LEADS:
            break
    return leads


def fetch_source_excerpt(category, url, max_chars=1800):
    """Return article text only for an approved direct page, never a feed snippet."""
    if not is_approved_source(category, url):
        return None
    try:
        raw = _get(url)
    except (requests.RequestException, ValueError):
        return None
    if not raw:
        return None
    parts = urlsplit(url)
    container = (
        "editorial-typography" if parts.hostname == "github.blog"
        else "prose" if parts.hostname == "blog.python.org"
        else "markdown-body" if parts.hostname == "docs.github.com"
        else "bodywrapper" if parts.hostname == "docs.python.org"
        else "sub-detail" if category == "life"
        else "board_content"
    )
    body = _text(raw, container)
    if parts.hostname == "github.blog":
        body = body.split(" Related Posts ", 1)[0]
    return body[:max_chars] if len(body) >= 120 else None


def collect_candidates(category, excluded_urls=(), limit=5):
    """Return only fetched, topic-relevant primary sources; fail closed."""
    from collector import normalize_source_url

    desks = {"it": _it_leads, "life": _life_leads, "trends": _trend_leads}
    if category not in desks or limit <= 0:
        return []
    excluded = {normalize_source_url(url) for url in excluded_urls}
    notes = _operator_notes(category)
    seen, results = set(), []
    fetched = unavailable = 0
    try:
        leads = desks[category]()
    except (requests.RequestException, ValueError) as error:
        raise SourceUnavailable(f"Desk {category} unavailable: {error}") from error
    for title, url in leads[:MAX_LEADS]:
        url = normalize_source_url(url)
        if not url or url in excluded or url in seen:
            continue
        if not is_approved_source(category, url) or (category == "it" and "docs." in url):
            continue
        seen.add(url)
        if len(seen) > MAX_FETCHES:
            break
        try:
            raw = _get(url)
        except (requests.RequestException, ValueError) as error:
            unavailable += 1
            logging.warning("Source unavailable %s: %s", url, error)
            continue
        fetched += 1
        if not raw:
            continue
        container = (
            "editorial-typography" if category == "it" and urlsplit(url).hostname == "github.blog"
            else "prose" if category == "it"
            else "sub-detail" if category == "life"
            else "board_content"
        )
        body = _text(raw, container)
        if category == "it":
            body = body.split(" Related Posts ", 1)[0]
        # Eligibility must be justified by exactly the excerpt passed to the writer.
        body = body[:1800]
        if len(body) < 160 or not _relevant(title, body, minimum=1 if category == "trends" else 2):
            continue
        if category == "life":
            dates = re.findall(r"20\d\d-\d\d-\d\d", body)
            try:
                current_event = any(_today() <= date.fromisoformat(d) <= _today() + LIFE_WINDOW for d in dates)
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
                current_release = bool(posted) and _today() - TREND_WINDOW <= date.fromisoformat(posted[1]) <= _today()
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
        if category == "trends":
            candidate["sources"][0]["published_on"] = posted[1]
        if url in notes:
            candidate["note"] = notes[url]
        results.append(candidate)
        if len(results) >= limit:
            break
    if unavailable and not fetched:
        raise SourceUnavailable(f"No reachable article pages for {category}")
    return results
