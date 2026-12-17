# 설문·이벤트 허브 — 테스트 사이트

공공기관·지자체의 **설문·퀴즈·투표 이벤트**를 사람과 AI 에이전트 모두가 읽기 좋게 정리한 정적 사이트입니다.
`events.json` 하나를 원본으로 `index.html`을 만들고, 같은 내용을 JSON-LD와 표로도 함께 내보냅니다.

> 테스트 배포본입니다. 정보만 정리하며 응모를 대신하지 않습니다. 최종 조건은 항상 원문 공지가 우선입니다.

## 파일 구성

| 파일 | 역할 |
|---|---|
| `index.html` | 화면 (카드 목록 + 검색·필터 + 전체 표 + JSON-LD). **build.py가 생성** |
| `events/<id>.html` | 이벤트별 상세 페이지 (clue 슬롯 + Event JSON-LD). **build.py가 생성**, 삭제된 이벤트 파일은 자동 정리 |
| `events.json` | **원본 데이터**. 이벤트를 고치려면 이 파일만 수정 |
| `build.py` | `events.json` → `index.html`, `events/*.html`, `robots.txt`, `sitemap.xml` 생성 |
| `llms.txt` | AI 에이전트용 안내(구조·필드·인용 규칙) |
| `robots.txt` | `Allow: /` + 주요 AI 크롤러 명시 허용. **build.py가 생성** |
| `sitemap.xml` | 도메인을 줬을 때만 생성 |
| `grants.html` | 지원사업 목록 (마감 임박순 카드 + 표 + JSON-LD). **build.py가 생성** |
| `grants/<id>.html` | 지원사업별 상세 페이지 (clue 슬롯 + JSON-LD). **build.py가 생성**, 삭제된 공고 파일은 자동 정리 |
| `grants.json` | 지원사업 원본 데이터. **collect_grants.py가 생성** |
| `collect_grants.py` | 공공데이터포털 API(기업마당·K-Startup)에서 지원사업 공고 수집 → `grants.json` |

## 1. 서버에 올리기 (Nginx / 정적 호스팅)

폴더째 업로드하면 끝입니다. 빌드 도구나 DB가 필요 없습니다.

```bash
# 빌드 (도메인을 넣으면 canonical·sitemap·robots의 Sitemap 줄이 채워집니다)
python3 build.py --base-url https://survey.example.kr

# 업로드
rsync -avz --delete ./ user@server:/var/www/survey-hub/
```

Nginx 예시:

```nginx
server {
    listen 80;
    server_name survey.example.kr;
    root /var/www/survey-hub;
    index index.html;

    location / {
        try_files $uri $uri/ =404;
    }

    # AI·검색 크롤러가 JSON을 바로 받아가도록
    location = /events.json {
        default_type application/json;
        add_header Cache-Control "public, max-age=3600";
    }
    location = /llms.txt {
        default_type text/plain; charset utf-8;
    }
}
```

HTTPS는 `certbot --nginx -d survey.example.kr` 한 줄이면 됩니다.

**확인할 주소**: `/` · `/events.json` · `/llms.txt` · `/robots.txt`

> 서브도메인 예: `event.kchips.kr`, `survey.limitup.co.kr` 처럼 기존 도메인 아래에 붙이면 DNS A 레코드 하나만 추가하면 됩니다.
> 오라클 클라우드 같은 VM을 쓴다면 보안 목록(인바운드 80·443)도 함께 열어야 합니다.

### AI 크롤러가 실제로 받아가는지 확인

```bash
curl -s -o /dev/null -w "%{http_code} %{content_type}\n" -A "GPTBot" https://survey.example.kr/events.json
curl -s -o /dev/null -w "%{http_code} %{content_type}\n" -A "ClaudeBot" https://survey.example.kr/
```

`events.json`이 `application/json`, `llms.txt`가 `text/plain`으로 떨어지며 200이 나오면 준비 완료입니다.

## 2. 로컬에서 먼저 보기

```bash
python3 build.py --base-url http://localhost:8000
python3 -m http.server 8000
# 브라우저에서 http://localhost:8000
```

## 3. 이벤트 갱신

```bash
vim events.json          # 항목 추가·수정
python3 build.py --base-url https://survey.example.kr
```

- `status`는 저장값을 그대로 쓰지 않고 빌드 시각에 `deadline`에서 다시 계산합니다(마감이 지나면 `closed`).
- 화면에서도 열 때마다 D-day와 마감 여부를 다시 계산하므로, 빌드를 미뤄도 배지는 정확합니다.
- 목록을 늘 최신으로 두려면 하루 한 번 자동 빌드를 걸어 두세요.

```cron
# 매일 07:10 서버에서 다시 빌드 (현복 님 아침 7시 이전 알림 금지 기준과 무관한 서버 작업)
10 7 * * * cd /var/www/survey-hub && /usr/bin/python3 build.py --base-url https://survey.example.kr >/dev/null 2>&1
```

데이터를 채우는 방법: 주최 기관 공지(누리집·공식 블로그)에서 기간·경품·발표일을 확인하고, 실제 응모 폼(구글폼·네이버폼·기관 폼) 주소를 넣습니다.
**확인하지 못한 폼 주소는 비워 두세요**(`apply_url: null`). 없는 주소를 지어내면 사이트 신뢰도가 바로 떨어집니다.

## 4. clue.ad 매체 등록·코드 삽입

1. clue.ad에서 이 도메인을 매체로 등록합니다.
2. 등록 화면에서 받은 **소유권 확인용 메타태그**와 **스크립트**를 `index.html`의 `<head>` 안 주석 자리에 붙여넣습니다.

```html
<!-- index.html <head> 안, 이미 만들어 둔 자리 -->
<!-- clue.ad verification meta / script here -->
<meta name="clue-...-verification" content="발급받은 코드">
<script async src="발급받은 스크립트 주소"></script>
```

> meta 이름과 스크립트 주소는 **clue.ad가 발급한 값을 그대로** 쓰세요. 위 이름은 예시입니다.
> `index.html`은 생성 파일이므로, 계속 유지하려면 `build.py`의 `PAGE` 템플릿 같은 위치에도 넣어 두세요.

## 5. Google AdSense 삽입

1. `index.html`의 `<head>`에서 `<!-- Google AdSense here -->` 자리 주석을 풀고 `ca-pub-...` 값을 채웁니다.
2. 본문의 광고 슬롯 2곳(`<aside class="ad-slot">`)에 광고 단위 코드를 넣습니다.

```html
<!-- 광고 슬롯 안 -->
<ins class="adsbygoogle" style="display:block"
     data-ad-client="ca-pub-0000000000000000"
     data-ad-slot="0000000000"
     data-ad-format="auto" data-full-width-responsive="true"></ins>
<script>(adsbygoogle = window.adsbygoogle || []).push({});</script>
```

`build.py`로 다시 빌드하면 `index.html`이 새로 만들어지므로, 광고 코드는 `build.py`의 `PAGE` 템플릿에 넣어 두는 편이 안전합니다.

## 6. AI 접근 점검

```bash
curl -s https://survey.example.kr/events.json | head -40
curl -s https://survey.example.kr/robots.txt
curl -s https://survey.example.kr/llms.txt | head -20

# AI 크롤러(user-agent)로도 막히지 않는지
curl -s -o /dev/null -w "%{http_code}\n" -A "GPTBot" https://survey.example.kr/
```

## 7. 지원사업 카테고리

IT·소프트웨어·스마트공장 기업 대상 정부 지원사업 공고를 같은 디자인·내비게이션으로 제공합니다.
상단 내비에서 "설문·이벤트"와 "지원사업"을 오갈 수 있습니다.

```bash
python3 collect_grants.py     # 기업마당 전체 + K-Startup 최근 공고 수집 → grants.json (최대 60건)
python3 build.py --base-url https://poppppp888-pixel.github.io
```

- 수집원: 공공데이터포털 OpenAPI — 중소벤처기업부 기업마당 지원사업 공고 조회(15157820),
  창업진흥원 K-Startup 조회(15125364). API 키는 Muse 보안 저장소에만 두고,
  `collect_grants.py`는 커스텀 커넥터 헬퍼를 호출합니다. 키를 파일에 넣지 마세요.
- 필터: IT·소프트웨어·스마트공장·인공지능·디지털·ICT·정보시스템·데이터·클라우드·자동화
  니치 키워드(영문 약어는 단어 단위 매칭), 마감 45일 이내 또는 예산 소진시까지,
  전시회·박람회·포상·표창·상담회 등 제외, 마감 임박순 최대 60건.
- 라이선스: 기업마당 데이터는 공공누리 제3유형(출처표시·변경금지)입니다.
  개요 원문 문구는 수정하지 않고 HTML 태그만 제거하며, 출처와 원문 공지 링크를 표시합니다.
- `grants.json`이 없으면 build.py는 지원사업 카테고리를 건너뜁니다.

## 8. 운영 주의

- **저작권**: 기관 공지의 본문을 그대로 복사하지 말고 요약 + 원문 링크로 제공합니다. 표·이미지도 직접 옮기지 마세요.
- **정확성**: 기간·경품·발표일은 바뀔 수 있습니다. 각 항목에 `source`(확인 경로)와 `verified_at`(확인 시각)을 남겨 두면 신뢰도가 올라갑니다.
- **개인정보**: 사이트 자체에서는 방문자 개인정보를 받지 않습니다. 응모는 각 기관 폼에서 이뤄집니다.
- **제외 기준**: 개인 연락처로 통화·마케팅이 갈 수 있는 보험·카드 이벤트, SNS 팔로우·인증샷 필수, 별도 회원가입 필수, AI 대리 작성·제출 금지 이벤트는 싣지 않습니다(현복 님 기준).
