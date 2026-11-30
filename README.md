# fivejh

일과 생활에서 생긴 질문에 공식 자료로 답하는 한국어 매거진입니다. IT에서는 제품 변경과 적용 방법을, 일상에서는 방문 전에 필요한 정보를, 트렌드에서는 통계의 비교 기준과 한계를 다룹니다. AI 브리핑룸은 IT 연재로 이어갑니다. [fivejh](https://fivejh.com/)

## 자동 발행

- GitHub Actions가 한국 시간 07:17, 19:17에 한 편씩 생성을 시도합니다. 원문과 글이 검사를 통과하면 PR을 즉시 자동 병합합니다. 대기열에 따라 실제 시각은 달라질 수 있습니다.
- 한국 날짜 기준 하루 최대 두 편입니다. 당일 발행한 분야는 제외하고 최근 약 2주간 발행이 적었던 분야부터 살핍니다. 기존 원문과 비슷한 질문을 다시 쓰지 않도록 발행 이력을 읽습니다.
- IT 후보는 GitHub Changelog와 Python Insider에서, 일상 후보는 서울시 축제 안내에서, 트렌드 후보는 국가데이터처 보도자료에서 수집합니다. 수집기는 피드에서 찾은 항목의 상세 원문을 읽고 날짜, 장소 또는 통계 비교 근거를 확인합니다.
- 초안은 제목과 도입부에서 독자 질문에 답하고 분야에 적합한 순서로 설명합니다. 글 생성기는 핵심 주장마다 원문 URL과 인용 대목을 저장하고, 본문의 링크와 원문을 대조합니다. 별도 모델 호출로 번역·수치·조건과 질문에 대한 답을 검토합니다. 참고자료에는 본문에서 사용한 출처만 싣습니다.
- 적격 후보가 없으면 보류합니다. 생성 서비스 오류나 병합 실패는 실패로 기록합니다. 자동 발행 결과는 각 Actions 실행 요약에 남고, 매월 1일 한국 시간 09:37에 전월 결과를 분야별로 집계합니다. 월간 요약의 Search Console 링크에서 같은 기간의 검색어와 페이지 실적을 확인할 수 있습니다. [자동 발행 기록](https://github.com/jighog1/my-auto-blog/actions/workflows/auto-poster.yml) · [월간 보고서](https://github.com/jighog1/my-auto-blog/actions/workflows/monthly-editorial.yml)

## 설정

GitHub Actions의 저장소 Secret `OPENAI_API_KEY`에 생성·근거 검토용 API 키를 설정합니다. 모델은 `bot/main.py`에서 지정합니다. Cloudflare 웹 분석을 사용하면 저장소 Variable `CLOUDFLARE_WEB_ANALYTICS_TOKEN`을 설정합니다. 로컬 빌드에서는 `PUBLIC_CLOUDFLARE_WEB_ANALYTICS_TOKEN`을 사용합니다.

운영자가 직접 관찰한 내용은 선택 사항입니다. 공개해도 되는 기록만 JSON 배열로 준비하고, 로컬에서는 `BOT_OPERATOR_NOTES_FILE`에 파일 경로를 지정합니다. Actions에서는 같은 배열을 저장소 Secret `FIVEJH_OPERATOR_NOTES_JSON`으로 제공할 수 있습니다. 항목에는 `category`(it, life, trends), 공식 원문 `url`, `author`, 관찰일 `observed_at`(YYYY-MM-DD), `text`가 필요합니다. 해당 원문이 후보로 뽑힌 경우에만 기록을 사용합니다. 메모가 없는 생활 글은 주최 측 자료로 작성한 방문 전 안내입니다.

## 로컬 검증

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r bot/requirements.txt
python -m compileall -q bot
python -m unittest discover -s bot -p 'test_*.py'
cd web
npm ci
npm run test:work
npm run build
```

실제 기사 한 편을 생성하려면 저장소 루트에서 API 키를 설정하고 `python bot/main.py`를 실행합니다. 검증에 통과하면 `web/src/data/blog/`에 Markdown 파일이 생깁니다. 로그인된 GitHub CLI로 특정 월의 운영 보고서를 다시 보려면 `GITHUB_REPOSITORY=jighog1/my-auto-blog python bot/publishing_metrics.py month --month YYYY-MM`을 실행합니다.

사이트의 시각 규칙은 [DESIGN.md](DESIGN.md), 편집 순서와 평가 기준은 [편집 로드맵](docs/plans/2026-11-30-editorial-roadmap.md)에 있습니다. 광고 게시자 정보는 `web/src/pages/ads.txt.ts`에서 관리합니다.
