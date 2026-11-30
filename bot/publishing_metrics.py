"""Record the result after merge, and summarize Actions runs for one KST month."""

import argparse
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
import io
import json
import os
from pathlib import Path
import subprocess
from urllib.parse import urlencode
import zipfile
from zoneinfo import ZoneInfo


KST = ZoneInfo("Asia/Seoul")
DESKS = {"it": "IT", "life": "일상", "trends": "트렌드", "unknown": "분야 미정"}
STATUSES = {"published": "발행", "held": "보류", "failed": "실패", "unknown": "기록 없음"}


def table_text(value):
    return " ".join(str(value).split()).replace("|", "·").replace("<", "‹")[:200]


def finalize(report, job_status, merge_status, pr):
    category = report.get("category")
    event = {"category": category if category in DESKS else "unknown"}
    if merge_status == "success" and pr.isdecimal():
        event.update(status="published", reason="자동 병합 완료", pr=int(pr))
    elif job_status == "success" and report.get("status") == "held":
        event.update(status="held", reason=table_text(report.get("reason") or "적격 후보 없음"))
    else:
        reason = report.get("reason") if report.get("status") == "failed" else None
        event.update(status="failed", reason=table_text(reason or "발행 작업 미완료"))
    return event


def record():
    source = Path(os.environ["FIVEJH_RUN_REPORT"])
    report = json.loads(source.read_text()) if source.exists() else {}
    event = finalize(report, os.environ["JOB_STATUS"], os.environ["MERGE_STATUS"], os.environ["PR_NUMBER"])
    event["attempts"] = [
        {"category": item["category"], "status": item["status"], "reason": table_text(item.get("reason", ""))}
        for item in report.get("attempts", []) if isinstance(item, dict)
        and item.get("category") in DESKS and item.get("status") in ("generated", "held", "failed")
    ]
    Path(os.environ["FIVEJH_EVENT"]).write_text(json.dumps(event, ensure_ascii=False))
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        print(f"## {STATUSES[event['status']]} · {DESKS[event['category']]}\n", file=summary)
        print(event["reason"], file=summary)
        for item in event["attempts"]:
            print(f"\n- {DESKS[item['category']]} · {table_text(item['reason'])}", file=summary)


def month_range(month=None):
    now = datetime.now(KST).date()
    first = date.fromisoformat(f"{month}-01") if month else (now.replace(day=1) - timedelta(days=1)).replace(day=1)
    next_month = (first + timedelta(days=32)).replace(day=1)
    return [datetime.combine(day, time.min, KST) for day in (first, next_month)]


def gh_api(path):
    return subprocess.check_output(["gh", "api", path])


def pages(path, key, filters=None):
    page = 1
    while True:
        query = urlencode({**(filters or {}), "page": page, "per_page": 100})
        rows = json.loads(gh_api(f"{path}?{query}"))[key]
        yield from rows
        if len(rows) < 100:
            break
        page += 1


def run_event(repo_api, run):
    artifacts = pages(f"{repo_api}/actions/runs/{run['id']}/artifacts", "artifacts")
    # Keep a real merge even when a later retry correctly held an already-published run.
    matches = sorted((a for a in artifacts if not a["expired"] and
                      a["name"].startswith(f"publishing-event-{run['id']}-")),
                     key=lambda a: a["id"], reverse=True)
    events = []
    for artifact in matches:
        data = gh_api(f"{repo_api}/actions/artifacts/{artifact['id']}/zip")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            events.append(json.loads(archive.read("publishing-event.json")))
    published = next((entry for entry in events if entry["status"] == "published"), None)
    if published or events:
        return published or events[0]
    failed = run["conclusion"] in ("failure", "cancelled", "timed_out")
    return {"category": "unknown", "status": "failed" if failed else "unknown",
            "reason": "실행 결과 파일 없음"}


def monthly(month):
    start, end = month_range(month)
    bounds = [d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") for d in (start, end - timedelta(seconds=1))]
    repo_api = f"repos/{os.environ['GITHUB_REPOSITORY']}"
    runs = pages(f"{repo_api}/actions/workflows/auto-poster.yml/runs", "workflow_runs",
                 {"created": "..".join(bounds), "branch": "main"})
    totals, reasons, candidate_issues = Counter(), Counter(), Counter()
    for run in runs:
        event = run_event(repo_api, run)
        desk, status = event["category"], event["status"]
        totals[desk, status] += 1
        if status != "published":
            reasons[desk, table_text(event["reason"])] += 1
        for attempt in event.get("attempts", []):
            if attempt["status"] in ("held", "failed"):
                candidate_issues[attempt["category"], attempt["status"], table_text(attempt["reason"])] += 1
    print(f"## {start:%Y년 %m월} 발행 실적\n")
    print("한국 시간으로 이 달에 시작된 실행을 한 번씩 집계합니다.\n")
    print("| 분야 | 발행 | 보류 | 실패 | 기록 없음 |\n|---|---:|---:|---:|---:|")
    for desk in DESKS:
        print("| " + " | ".join([DESKS[desk], *(str(totals[desk, status]) for status in STATUSES)]) + " |")
    if reasons:
        print("\n### 보류·실패 또는 기록 없는 실행\n")
        for (desk, reason), count in reasons.most_common():
            print(f"- {DESKS[desk]} · {reason} ({count}회)")
    if candidate_issues:
        print("\n### 분야별 후보 보류 및 수집 실패\n")
        for (desk, status, reason), count in candidate_issues.most_common():
            print(f"- {DESKS[desk]} · {STATUSES[status]} · {reason} ({count}건)")
    query = urlencode({"resource_id": "https://fivejh.com/", "start_date": start.strftime("%Y%m%d"),
                       "end_date": (end - timedelta(days=1)).strftime("%Y%m%d")})
    performance = f"https://search.google.com/search-console/performance/search-analytics?{query}"
    print(f"\n같은 기간의 검색 의도를 [검색어 실적]({performance})과 "
          f"[페이지 실적]({performance}&breakdown=page)에서 확인하세요.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["record", "month"])
    parser.add_argument("--month", help="한국 시간 기준 YYYY-MM, 기본값은 지난달")
    args = parser.parse_args()
    if args.command == "record":
        record()
    else:
        monthly(args.month)
