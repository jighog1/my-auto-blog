"""Source URL hygiene and the public editorial desk contract."""

import html
import ipaddress
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sources import SourceUnavailable, collect_candidates, is_approved_source
from sources import fetch_source_excerpt as _approved_excerpt


URL_PATTERN = re.compile(r"https?://[^\s<>\"'\]\)]+", re.IGNORECASE)


def clean_html(raw_html):
    return html.unescape(re.sub(r"<.*?>", "", raw_html or "")).strip()


def normalize_source_url(value):
    """Keep only public HTTP(S) links and remove fragments."""
    if not isinstance(value, str):
        return None
    candidate = html.unescape(value).strip().rstrip(".,;:!?")
    try:
        parsed = urlsplit(candidate)
        hostname = (parsed.hostname or "").lower().rstrip(".")
        if (parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc
                or not hostname or parsed.username or parsed.password):
            return None
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            if "." not in hostname:
                return None
        else:
            if not address.is_global:
                return None
    except ValueError:
        return None
    query = parsed.query
    if hostname in {"mods.go.kr", "www.mods.go.kr"} and parsed.path == "/board.es":
        # Pagination and list filters do not identify the release itself.
        query = urlencode([(k, v) for k, v in parse_qsl(query, keep_blank_values=True)
                           if k not in {"nPage", "tag", "ref_bid"}])
    return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path or "", query, ""))


def source_hostname(value):
    url = normalize_source_url(value)
    return urlsplit(url).hostname if url else None


def extract_source_urls(*values):
    urls, seen = [], set()
    for value in values:
        if value is None:
            continue
        for match in URL_PATTERN.findall(value if isinstance(value, str) else str(value)):
            url = normalize_source_url(match)
            if url and url not in seen:
                seen.add(url)
                urls.append(url)
    return urls


# Compatibility for the current writer. Its category-aware path should use
# is_approved_source(category, url) before fetching or accepting evidence.
def is_low_value_source(value):
    hostname = source_hostname(value)
    return bool(hostname and any(
        hostname == domain or hostname.endswith("." + domain)
        for domain in ("news.hada.io", "news.ycombinator.com", "tistory.com", "x.com")
    ))


def is_probably_primary_source(value):
    return bool(source_hostname(value)) and not is_low_value_source(value)


def filter_source_urls(*values):
    return [url for url in extract_source_urls(*values) if not is_low_value_source(url)]


def fetch_source_excerpt(value, max_chars=1800):
    """Read approved page body; category-aware callers should pass a desk."""
    for category in ("it", "life", "trends"):
        if is_approved_source(category, value):
            return _approved_excerpt(category, value, max_chars=max_chars)
    return None
