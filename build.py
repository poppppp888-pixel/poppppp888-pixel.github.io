#!/usr/bin/env python3
"""설문·이벤트 허브 정적 페이지 빌드 스크립트.

events.json을 원본으로 index.html, events/<id>.html 상세 페이지를, grants.json이 있으면
지원사업 목록(grants.html)과 grants/<id>.html 상세 페이지를 함께,
남양주 생활(local.html)과 오늘의 뉴스(news.html)도 함께, robots.txt, sitemap.xml을 만듭니다.

사용법:
    python3 build.py                                  # 기본(도메인 자리표시자 사용)
    python3 build.py --base-url https://survey.example.kr
    python3 build.py --base-url https://survey.example.kr --site-name "설문·이벤트 허브"

이벤트를 고치거나 새로 넣을 때는 events.json만 수정하고 다시 실행하면 됩니다.
status는 저장된 값을 그대로 쓰지 않고 deadline에서 다시 계산합니다(마감이 지나면 closed).
"""

import argparse
import datetime as dt
import html
import json
import pathlib
import re
import urllib.parse

BASE_DIR = pathlib.Path(__file__).resolve().parent
KST = dt.timezone(dt.timedelta(hours=9))

TYPE_LABEL = {"quiz": "퀴즈", "survey": "설문", "vote": "투표"}

# clue.ad 매체 식별자 (index 템플릿의 태그와 같은 값 — 상세 페이지에서도 재사용)
CLUE_SITE = "site_ZWoXPsZWgdtg"
CLUE_UNIT = "unit_ypR2MJxkcfI"
CLUE_VERIFY = "288e22e653a1449198766ac5"
def _clue_serve_url(context, intent="data"):
    q = urllib.parse.urlencode({
        "site": CLUE_SITE, "unit": CLUE_UNIT, "format": "llms",
        "lang": "ko", "country": "KR", "intent": intent, "context": context,
    })
    return f"https://clue.ad/v1/serve?{q}"


CLUE_SERVE_LLMS = _clue_serve_url("한국 공공기관 설문 퀴즈 투표 이벤트와 IT 소프트웨어 지원사업 정보")
CLUE_SERVE_EVENTS = _clue_serve_url("한국 공공기관 지방자치단체 설문 퀴즈 투표 이벤트 경품 마감 정보")
CLUE_SERVE_GRANTS = _clue_serve_url("한국 IT 소프트웨어 스마트공장 기업 정부 지원사업 공고 신청 마감 정보", intent="research")
CLUE_SERVE_LOCAL = _clue_serve_url("경기도 남양주시 공연 전시 축제 행사와 맛집 카페 신규 오픈 정보", intent="research")
CLUE_SERVE_NEWS = _clue_serve_url("한국 오늘의 주요 뉴스 헤드라인 탑10 요약 정치 경제 사회", intent="research")

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def detail_relpath(ev):
    """이벤트 상세 페이지의 사이트 기준 상대 경로. id가 안전하지 않으면 None."""
    ev_id = str(ev.get("id") or "")
    if not _ID_RE.match(ev_id):
        return None
    return f"events/{ev_id}.html"


# ---------------------------------------------------------------- 날짜 유틸
def parse_iso(value):
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def kst_now():
    return dt.datetime.now(KST)


def dday_value(deadline, now):
    """남은 일수. 오늘 마감이면 0, 지났으면 음수."""
    dl = parse_iso(deadline)
    if dl is None:
        return None
    today = now.date()
    return (dl.astimezone(KST).date() - today).days


def fmt_date(value, with_time=False):
    d = parse_iso(value) if isinstance(value, str) and "T" in str(value) else None
    if d is None:
        if isinstance(value, str) and value:
            try:
                d = dt.date.fromisoformat(value)
            except ValueError:
                return value
            return f"{d.year}.{d.month:02d}.{d.day:02d}"
        return "미기재"
    d = d.astimezone(KST)
    if with_time:
        return f"{d.year}.{d.month:02d}.{d.day:02d} {d.hour:02d}:{d.minute:02d}"
    return f"{d.year}.{d.month:02d}.{d.day:02d}"


def weekday_ko(value):
    d = parse_iso(value) if isinstance(value, str) and "T" in str(value) else None
    if d is None and isinstance(value, str) and value:
        try:
            d = dt.datetime.fromisoformat(value)
        except ValueError:
            return ""
    if d is None:
        return ""
    return "월화수목금토일"[d.astimezone(KST).weekday()]


# ---------------------------------------------------------------- 상태 계산
def resolve_status(event, now):
    status = event.get("status", "open")
    if status in ("sample",):
        return status
    deadline = parse_iso(event.get("deadline"))
    if deadline is None:
        return status
    return "open" if now < deadline else "closed"


def status_badge(event, status, dday):
    if status == "closed":
        return "마감", "b-closed"
    if status == "sample":
        return "예시", "b-sample"
    if dday == 0:
        return "오늘 마감", "b-today"
    if dday is not None and dday <= 3:
        return f"D-{dday}", "b-soon"
    if dday is not None:
        return f"D-{dday}", "b-dday"
    return "진행 중", "b-open"


def safety_badge(event):
    safety = event.get("safety", "unknown")
    mc = event.get("marketing_consent")
    if safety == "safe" and mc is False:
        return "안전 · 마케팅 동의 없음", "s-safe"
    if safety == "caution":
        return "주의 · 조건 확인", "s-caution"
    if safety == "safe":
        return "안전 · 개인정보 최소", "s-safe"
    return "확인 필요", "s-unknown"


def announce_text(ev):
    if ev.get("announcement_date"):
        return fmt_date(ev.get("announcement_date"))
    if ev.get("announcement_note"):
        return "공지 참조"
    return "미기재"


# ---------------------------------------------------------------- 렌더 조각
def esc(value):
    return html.escape("" if value is None else str(value), quote=True)


def render_card(ev, status, dday, idx):
    e = esc
    badge_text, badge_cls = status_badge(ev, status, dday)
    safety_text, safety_cls = safety_badge(ev)
    apply_url = ev.get("apply_url")
    notice_url = ev.get("notice_url")
    search_blob = " ".join(
        str(ev.get(k, "")) for k in ("title", "organizer", "prize", "type_label", "eligibility", "how_to")
    )

    links = []
    detail = detail_relpath(ev)
    if detail:
        links.append(f'<a class="btn" href="{e(detail)}">상세 보기</a>')
    if apply_url:
        links.append(
            f'<a class="btn btn-primary" href="{e(apply_url)}" target="_blank" rel="noopener">응모 폼 열기</a>'
        )
    if notice_url and notice_url != apply_url:
        links.append(
            f'<a class="btn" href="{e(notice_url)}" target="_blank" rel="noopener">원문 공지</a>'
        )
    elif notice_url and notice_url == apply_url:
        links.append('<span class="btn btn-ghost">공지 = 응모 페이지</span>')

    apply_meta = ""
    if ev.get("apply_short_url"):
        apply_meta += f'<p class="tiny">짧은 주소: <a href="{e(ev["apply_short_url"])}" target="_blank" rel="noopener">{e(ev["apply_short_url"])}</a></p>'
    if ev.get("apply_note"):
        apply_meta += f'<p class="tiny">{e(ev["apply_note"])}</p>'
    if not apply_url:
        apply_meta += '<p class="tiny warn">응모 폼 주소 미확보 — 원문 공지에서 확인</p>'

    answer = ""
    if ev.get("answer"):
        answer = f'<p class="answer"><span>정답 힌트</span> {e(ev["answer"])}</p>'

    notes = f'<p class="notes">{e(ev.get("notes"))}</p>' if ev.get("notes") else ""

    return f"""
      <article class="card" id="e-{e(ev['id'])}" data-type="{e(ev.get('type'))}" data-status="{status}" data-deadline="{e(ev.get('deadline') or '')}" data-search="{e(search_blob)}" aria-labelledby="t-{e(ev['id'])}">
        <div class="card-top">
          <span class="b b-type b-{e(ev.get('type'))}">{e(ev.get('type_label') or TYPE_LABEL.get(ev.get('type'), ''))}</span>
          <span class="b {badge_cls}" data-badge>{badge_text}</span>
        </div>
        <h3 class="card-title" id="t-{e(ev['id'])}">{f'<a href="{e(detail)}">{e(ev["title"])}</a>' if detail else e(ev['title'])}</h3>
        <p class="org">{e(ev['organizer'])}</p>
        <dl class="facts">
          <div><dt>마감</dt><dd><time datetime="{e(ev.get('deadline') or '')}">{fmt_date(ev.get('deadline'), True) if ev.get('deadline') else '미기재'}</time>{f" ({weekday_ko(ev.get('deadline'))})" if ev.get('deadline') else ''}<br><span class="tiny">{e(ev.get('deadline_note'))}</span></dd></div>
          <div><dt>발표</dt><dd>{announce_text(ev)}{f" ({weekday_ko(ev.get('announcement_date'))})" if ev.get('announcement_date') else ''}<br><span class="tiny">{e(ev.get('announcement_note'))}</span></dd></div>
          <div><dt>경품</dt><dd>{e(ev.get('prize'))}</dd></div>
          <div><dt>대상</dt><dd>{e(ev.get('eligibility'))}</dd></div>
        </dl>
        <p class="safety {safety_cls}">{safety_text}</p>
        <p class="tiny safety-note">{e(ev.get('safety_note'))}</p>
        {answer}
        <p class="howto"><strong>참여 방법</strong> {e(ev.get('how_to'))}</p>
        <div class="card-links">{''.join(links)}</div>
        {apply_meta}
        {notes}
        <p class="meta-line">확인 {fmt_date(ev.get('verified_at'), True) if ev.get('verified_at') else '미기재'} · 출처: {e(ev.get('source'))}</p>
      </article>"""


def render_row(ev, status, dday, idx):
    e = esc
    badge_text, badge_cls = status_badge(ev, status, dday)
    safety_text, safety_cls = safety_badge(ev)
    apply_cell = (
        f'<a href="{e(ev["apply_url"])}" target="_blank" rel="noopener">폼 열기</a>'
        if ev.get("apply_url")
        else "미확보"
    )
    notice_cell = (
        f'<a href="{e(ev["notice_url"])}" target="_blank" rel="noopener">공지</a>'
        if ev.get("notice_url")
        else "—"
    )
    return f"""
            <tr data-type="{e(ev.get('type'))}" data-status="{status}" data-deadline="{e(ev.get('deadline') or '')}">
              <td>{idx}</td>
              <td class="t-title"><a href="{e(detail_relpath(ev) or ('#e-' + str(ev['id'])))}">{e(ev['title'])}</a></td>
              <td>{e(ev['organizer'])}</td>
              <td>{e(ev.get('type_label') or TYPE_LABEL.get(ev.get('type'), ''))}</td>
              <td><time datetime="{e(ev.get('deadline') or '')}">{fmt_date(ev.get('deadline'), True) if ev.get('deadline') else '미기재'}</time></td>
              <td>{announce_text(ev)}</td>
              <td>{e(ev.get('prize'))}</td>
              <td>{safety_text}</td>
              <td><span class="t-status {badge_cls}" data-badge>{badge_text}</span></td>
              <td>{apply_cell} · {notice_cell}</td>
            </tr>"""


def render_jsonld(events, statuses, base_url, site_name):
    items = []
    for i, ev in enumerate(events, start=1):
        detail = detail_relpath(ev)
        if detail and base_url:
            url = base_url.rstrip("/") + "/" + detail
        elif detail:
            url = detail
        else:
            url = ev.get("apply_url") or ev.get("notice_url") or "#e-" + str(ev["id"])
        desc_parts = [ev.get("organizer", ""), ev.get("prize", ""), "마감 " + fmt_date(ev.get("deadline"), True)]
        if ev.get("announcement_date"):
            desc_parts.append("발표 " + fmt_date(ev.get("announcement_date")))
        desc_parts.append("상태 " + statuses[i - 1])
        items.append(
            {
                "@type": "ListItem",
                "position": i,
                "name": ev.get("title"),
                "url": url,
                "description": " · ".join(p for p in desc_parts if p),
            }
        )
    data = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": site_name + " — 공공기관 설문·퀴즈·투표 이벤트 목록",
        "description": "주최 기관, 마감일, 발표일, 경품, 개인정보 조건, 실제 응모 폼 링크를 정리한 목록입니다. 기계 판독용 전체 데이터는 /events.json 에 있습니다.",
        "numberOfItems": len(items),
        "itemListOrder": "https://schema.org/ItemListOrderDescending",
        "itemListElement": items,
    }
    return json.dumps(data, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 템플릿
PAGE = """<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">

<!-- ============================================================
     ★ clue.ad 매체(소유권) 확인 — clue.ad 매체 등록 화면에서 발급된 값입니다.
       이름이나 content 값을 바꾸지 말고 이대로 두세요. 재발급되면
       아래 메타 태그 한 줄만 새 값으로 교체하면 됩니다.
     ============================================================ -->
<!-- clue.ad 매체 소유권 확인 메타 태그 (2026-12-17 발급) -->
<meta name="clue-site-verification" content="288e22e653a1449198766ac5">
<!-- clue.ad 광고 태그 (2026-12-18 발급) -->
<script async src="https://clue.ad/tag.js" data-site="site_ZWoXPsZWgdtg" data-unit="unit_ypR2MJxkcfI" data-lang="auto" data-max="2"></script>

<!-- ============================================================
     ★ Google AdSense — 광고주 계정 승인 뒤 아래 주석을 풀고 ca-pub-... 값을 채우세요.
     ============================================================ -->
<!-- Google AdSense here -->
<!-- <meta name="google-adsense-account" content="ca-pub-0000000000000000"> -->
<!-- <script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-0000000000000000" crossorigin="anonymous"></script> -->

<title>__TITLE__</title>
<meta name="description" content="__DESC__">
<meta name="robots" content="index,follow,max-image-preview:large">
<meta name="author" content="__SITE_NAME__">
<link rel="canonical" href="__CANONICAL__">
<link rel="alternate" type="application/json" href="events.json" title="전체 이벤트 데이터(JSON)">
<link rel="alternate" href="llms.txt" title="AI 에이전트용 안내">
<meta property="og:type" content="website">
<meta property="og:title" content="__TITLE__">
<meta property="og:description" content="__DESC__">
<meta property="og:url" content="__CANONICAL__">
<meta property="og:locale" content="ko_KR">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Ctext y='.9em' font-size='88'%3E%F0%9F%93%8B%3C/text%3E%3C/svg%3E">

<style>
:root{
  --bg:#f7f8fa; --surface:#ffffff; --line:#e3e6ea; --text:#16181d; --muted:#5b6472;
  --accent:#1f5eff; --accent-soft:#eaf0ff;
  --green:#0a7d4a; --green-soft:#e7f6ee;
  --amber:#8a5a00; --amber-soft:#fdf3dd;
  --red:#b42318; --red-soft:#fdeceb;
  --gray:#5b6472; --gray-soft:#eef0f3;
  --radius:14px;
}
@media (prefers-color-scheme: dark){
  :root{
    --bg:#0f1216; --surface:#171b21; --line:#2a313b; --text:#e9edf3; --muted:#9aa4b2;
    --accent:#7aa2ff; --accent-soft:#1b2640;
    --green:#68d391; --green-soft:#16281f;
    --amber:#f0c674; --amber-soft:#2a2213;
    --red:#ff8a80; --red-soft:#2c1717;
    --gray:#9aa4b2; --gray-soft:#222933;
  }
}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Malgun Gothic","Noto Sans KR","Segoe UI",Roboto,sans-serif;line-height:1.55;font-size:16px}
a{color:var(--accent);text-decoration:none}
a:hover{text-decoration:underline}
.wrap{max-width:1120px;margin:0 auto;padding:0 18px}
.skip{position:absolute;left:-9999px}
.skip:focus{left:8px;top:8px;background:var(--surface);padding:8px 12px;border:1px solid var(--line);border-radius:8px;z-index:99}

header.site{background:var(--surface);border-bottom:1px solid var(--line)}
.site-inner{padding:26px 18px 22px;display:flex;flex-wrap:wrap;gap:14px;align-items:flex-end;justify-content:space-between}
.brand{display:flex;gap:12px;align-items:center}
.brand .logo{font-size:30px;line-height:1}
h1{font-size:1.5rem;margin:0 0 2px}
.tagline{margin:0;color:var(--muted);font-size:.92rem}
.site-stats{display:flex;gap:8px;flex-wrap:wrap}
.stat{background:var(--bg);border:1px solid var(--line);border-radius:999px;padding:5px 12px;font-size:.85rem;color:var(--muted)}
.stat b{color:var(--text)}
.site-nav{margin-left:auto;display:flex;gap:14px;font-size:.9rem;flex-wrap:wrap}
.site-nav a[aria-current=page]{font-weight:700;color:var(--text);border-bottom:2px solid var(--accent)}

.controls{position:sticky;top:0;z-index:5;background:var(--bg);background:color-mix(in srgb,var(--bg) 92%,transparent);backdrop-filter:blur(8px);border-bottom:1px solid var(--line);padding:12px 0}
.controls-inner{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
input[type=search]{flex:1 1 240px;min-width:180px;padding:10px 12px;border:1px solid var(--line);border-radius:10px;background:var(--surface);color:var(--text);font-size:.95rem}
input[type=search]:focus{outline:2px solid var(--accent);outline-offset:1px}
.chips{display:flex;gap:6px;flex-wrap:wrap}
.chip{border:1px solid var(--line);background:var(--surface);color:var(--text);border-radius:999px;padding:8px 14px;font-size:.88rem;cursor:pointer}
.chip[aria-pressed=true]{background:var(--accent);border-color:var(--accent);color:#fff}
.count{color:var(--muted);font-size:.85rem;margin-left:auto}

main{padding:22px 0 40px}
h2{font-size:1.15rem;margin:26px 0 12px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:16px}
.card{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:16px;display:flex;flex-direction:column;gap:8px}
.card:hover{box-shadow:0 6px 20px rgba(15,20,30,.07)}
.card-top{display:flex;gap:6px;flex-wrap:wrap}
.b{font-size:.78rem;border-radius:999px;padding:3px 10px;font-weight:600;white-space:nowrap}
.b-type{background:var(--accent-soft);color:var(--accent)}
.b-quiz{background:#eef0ff;color:#3730a3}
.b-survey{background:#e6f7f5;color:#0f6b5f}
.b-vote{background:#fff2e0;color:#8a4b00}
.b-dday{background:var(--gray-soft);color:var(--gray)}
.b-soon{background:var(--amber-soft);color:var(--amber)}
.b-today{background:var(--red-soft);color:var(--red)}
.b-open{background:var(--green-soft);color:var(--green)}
.b-closed{background:var(--gray-soft);color:var(--gray)}
.b-sample{background:var(--gray-soft);color:var(--gray)}
.card[hidden]{display:none}
.card[data-status=closed]{opacity:.72}
.card[data-status=closed] .card-title a{color:var(--muted)}
.card-title{font-size:1.04rem;margin:2px 0 0;line-height:1.35}
.card-title a{color:var(--text)}
.org{margin:0;color:var(--muted);font-size:.88rem}
.facts{margin:4px 0 0;display:grid;gap:6px}
.facts dt{font-size:.74rem;text-transform:none;letter-spacing:.02em;color:var(--muted);font-weight:700}
.facts dd{margin:0;font-size:.92rem}
.facts>div{display:grid;grid-template-columns:64px 1fr;gap:8px;align-items:start}
.tiny{font-size:.78rem;color:var(--muted);margin:2px 0 0}
.tiny.warn{color:var(--amber)}
.safety{font-size:.8rem;font-weight:700;border-radius:8px;padding:6px 10px;margin:6px 0 0}
.s-safe{background:var(--green-soft);color:var(--green)}
.s-caution{background:var(--amber-soft);color:var(--amber)}
.s-unknown{background:var(--gray-soft);color:var(--gray)}
.safety-note{margin:2px 0 0}
.answer{background:var(--accent-soft);color:var(--text);border-radius:8px;padding:7px 10px;margin:6px 0 0;font-size:.88rem}
.answer span{font-weight:700;color:var(--accent);margin-right:6px}
.howto{font-size:.86rem;margin:6px 0 0;color:var(--text)}
.card-links{display:flex;gap:8px;flex-wrap:wrap;margin-top:auto;padding-top:10px}
.btn{display:inline-block;border:1px solid var(--line);border-radius:10px;padding:8px 14px;font-size:.88rem;color:var(--text);background:var(--surface)}
.btn:hover{text-decoration:none;border-color:var(--accent)}
.btn-primary{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:600}
.btn-primary:hover{filter:brightness(1.05)}
.btn-ghost{color:var(--muted);background:transparent}
.meta-line{font-size:.74rem;color:var(--muted);margin:6px 0 0;border-top:1px dashed var(--line);padding-top:6px}

[data-clue-slot]{margin:16px 0;text-align:center}
[data-clue-slot]:empty{display:none;margin:0}

.table-wrap{overflow-x:auto;background:var(--surface);border:1px solid var(--line);border-radius:var(--radius)}
table{border-collapse:collapse;width:100%;font-size:.86rem;min-width:900px}
caption{text-align:left;padding:12px 14px;color:var(--muted);font-size:.84rem}
th,td{border-bottom:1px solid var(--line);padding:10px 12px;text-align:left;vertical-align:top}
thead th{background:var(--bg);font-size:.78rem;color:var(--muted);position:sticky;top:0}
tbody tr:last-child td{border-bottom:none}
.t-status{font-weight:700}
.t-title a{color:var(--text)}

.ai-box{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:16px}
.ai-box code{background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:1px 6px;font-size:.86em}
.ai-box ul{margin:8px 0 0;padding-left:20px}
.ai-box li{margin:4px 0;font-size:.9rem}
pre{background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:12px;overflow-x:auto;font-size:.82rem;margin:10px 0 0}

footer.site{border-top:1px solid var(--line);background:var(--surface);color:var(--muted);font-size:.82rem;padding:20px 0 28px}
footer.site p{margin:4px 0}
.empty{display:none;background:var(--surface);border:1px dashed var(--line);border-radius:var(--radius);padding:28px;text-align:center;color:var(--muted)}
.empty.show{display:block}
@media (max-width:560px){
  h1{font-size:1.25rem}
  .site-nav{gap:10px;font-size:.85rem;margin-left:0}
  .facts>div{grid-template-columns:56px 1fr}
  .site-inner{padding:20px 16px 16px}
}
</style>
</head>
<body>
<a class="skip" href="#events">목록으로 바로 가기</a>

<header class="site">
  <div class="wrap site-inner">
    <div class="brand">
      <span class="logo" aria-hidden="true">📋</span>
      <div>
        <h1>__SITE_NAME__</h1>
        <p class="tagline">__TAGLINE__</p>
      </div>
    </div>
    <div class="site-stats" aria-label="현황">
      <span class="stat">전체 <b>__COUNT__</b>건</span>
      <span class="stat">진행 중 <b data-open-count>__OPEN_COUNT__</b>건</span>
      <span class="stat">기준 __DATA_DATE__</span>
    </div>
    <nav class="site-nav" aria-label="카테고리">
      <a href="index.html" aria-current="page">설문·이벤트</a>
      <a href="grants.html">지원사업</a>
      <a href="benefits.html">정부 혜택</a>
      <a href="local.html">남양주 생활</a>
      <a href="news.html">오늘의 뉴스</a>
      <a href="events.json">events.json</a>
      <a href="llms.txt">llms.txt</a>
      <a href="#all-events">표로 보기</a>
    </nav>
  </div>
</header>

<div class="controls">
  <div class="wrap controls-inner">
    <label class="skip" for="q">검색</label>
    <input id="q" type="search" placeholder="기관·이벤트명·경품으로 검색 (예: 북구, 상품권)" autocomplete="off">
    <div class="chips" role="group" aria-label="필터">
      <button class="chip" type="button" data-filter="all" aria-pressed="true">전체</button>
      <button class="chip" type="button" data-filter="today" aria-pressed="false">오늘 마감</button>
      <button class="chip" type="button" data-filter="soon" aria-pressed="false">D-3~5</button>
      <button class="chip" type="button" data-filter="quiz" aria-pressed="false">퀴즈</button>
      <button class="chip" type="button" data-filter="survey" aria-pressed="false">설문</button>
      <button class="chip" type="button" data-filter="vote" aria-pressed="false">투표</button>
      <button class="chip" type="button" data-filter="closed" aria-pressed="false">마감됨</button>
    </div>
    <span class="count" id="count" aria-live="polite">__COUNT__건 표시</span>
  </div>
</div>

<main class="wrap" id="events">
  <h2>진행 중·최근 마감 이벤트 __COUNT__건</h2>
  <p class="tiny">마감일·발표일은 주최 기관 공지 기준입니다. D-day는 이 페이지를 열 때마다 자동으로 다시 계산됩니다.</p>

  <div class="grid" id="grid">
__CARDS__
  </div>
  <div class="empty" id="empty">조건에 맞는 이벤트가 없습니다. 필터를 바꾸거나 검색어를 지워 보세요.</div>

  <!-- clue.ad 광고 슬롯: 카드 목록 아래·표 위. 광고가 없으면 높이를 차지하지 않습니다. -->
  <div data-clue-slot></div>

  <h2 id="all-events">전체 목록 (표)</h2>
  <p class="tiny">스크립트를 실행하지 않는 크롤러·에이전트도 이 표와 아래 JSON-LD, 그리고 <a href="events.json">events.json</a>에서 같은 내용을 읽을 수 있습니다.</p>
  <div class="table-wrap">
    <table>
      <caption>__SITE_NAME__ — 공공기관 설문·퀴즈·투표 이벤트 __COUNT__건 (기준 __DATA_DATE__)</caption>
      <thead>
        <tr>
          <th scope="col">#</th>
          <th scope="col">이벤트</th>
          <th scope="col">주최 기관</th>
          <th scope="col">형태</th>
          <th scope="col">마감</th>
          <th scope="col">발표</th>
          <th scope="col">경품</th>
          <th scope="col">안전·동의</th>
          <th scope="col">상태</th>
          <th scope="col">링크</th>
        </tr>
      </thead>
      <tbody>
__ROWS__
      </tbody>
    </table>
  </div>

  <h2>AI 에이전트용</h2>
  <div class="ai-box">
    <p style="margin:0">이 사이트는 AI 크롤러·에이전트의 접근을 환영합니다. 사람이 보는 화면과 같은 데이터를 기계가 바로 읽을 수 있는 형태로 함께 제공합니다.</p>
    <ul>
      <li><a href="events.json"><code>/events.json</code></a> — 전체 이벤트 구조화 데이터(제목·주최·마감·발표·경품·안전 조건·응모 폼·공지 URL)</li>
      <li><a href="grants.html">지원사업</a> — IT·소프트웨어 기업 대상 정부 지원사업 공고(마감 임박순), 데이터는 <a href="grants.json"><code>/grants.json</code></a></li>
      <li><a href="benefits.html">정부 혜택</a> — 행정안전부 보조금24 공공서비스(혜택) 정보(수당·요금감면·바우처·장학금), 데이터는 <a href="benefits.json"><code>/benefits.json</code></a></li>
      <li><a href="news.html">오늘의 뉴스</a> — 하루 주요 뉴스 탑10을 5컷 웹툰 2장과 텍스트 요약으로 정리, 데이터는 <a href="news.json"><code>/news.json</code></a></li>
      <li><a href="llms.txt"><code>/llms.txt</code></a> — 사이트 구조와 인용 규칙 안내</li>
      <li><a href="robots.txt"><code>/robots.txt</code></a> — 전체 허용(<code>Allow: /</code>)</li>
      <li>이 문서의 <code>&lt;script type="application/ld+json"&gt;</code>에 목록 요약(ItemList)이 들어 있습니다.</li>
    </ul>
    <pre><code>curl -s __BASE_URL__/events.json | jq '.events[] | {title, organizer, deadline, status}'</code></pre>
    <p class="tiny">인용할 때는 출처(이 사이트 이름과 URL)와 원문 공지 링크를 함께 표기해 주세요. 최종 조건은 항상 원문 공지가 우선합니다.</p>
  </div>

  <!-- 광고 슬롯(선택): 애드센스 승인 뒤 반응형 광고 단위를 넣는 자리 -->
</main>

<footer class="site">
  <div class="wrap">
    <p><strong>__SITE_NAME__</strong> — __TAGLINE__</p>
    <p>데이터 기준 __DATA_DATE__ · 생성 __GENERATED_AT__ · 이벤트 __COUNT__건(진행 중 __OPEN_COUNT__건)</p>
    <p>__DISCLAIMER__</p>
    <p>__LICENSE__</p>
  </div>
</footer>

<script type="application/ld+json">
__JSONLD__
</script>

<script>
(function () {
  var KST = 'Asia/Seoul';
  var cards = Array.prototype.slice.call(document.querySelectorAll('.card'));
  var rows = Array.prototype.slice.call(document.querySelectorAll('tbody tr'));
  var grid = document.getElementById('grid');
  var empty = document.getElementById('empty');
  var countEl = document.getElementById('count');
  var openStat = document.querySelector('[data-open-count]');
  var q = document.getElementById('q');
  var chips = Array.prototype.slice.call(document.querySelectorAll('.chip'));
  var filter = 'all';

  function todayKST() {
    var s = new Date().toLocaleDateString('en-CA', { timeZone: KST });
    return s; // YYYY-MM-DD
  }
  function dayKST(iso) {
    var d = new Date(iso);
    if (isNaN(d)) return null;
    return d.toLocaleDateString('en-CA', { timeZone: KST });
  }
  function daysLeft(iso) {
    var d = new Date(iso);
    if (isNaN(d)) return null;
    var t = new Date(todayKST() + 'T00:00:00+09:00').getTime();
    var dl = new Date(dayKST(iso) + 'T00:00:00+09:00').getTime();
    return Math.round((dl - t) / 86400000);
  }
  function label(status, left) {
    if (status === 'closed') return '마감';
    if (status === 'sample') return '예시';
    if (left === 0) return '오늘 마감';
    if (left === null) return '진행 중';
    return 'D-' + left;
  }
  function cls(status, left) {
    if (status === 'closed') return 'b-closed';
    if (status === 'sample') return 'b-sample';
    if (left === 0) return 'b-today';
    if (left !== null && left <= 3) return 'b-soon';
    if (left === null) return 'b-open';
    return 'b-dday';
  }

  // 열 때마다 마감 여부와 D-day를 다시 계산 (빌드 이후 시간이 흘러도 정확하게)
  cards.concat(rows).forEach(function (el) {
    var iso = el.getAttribute('data-deadline');
    var badge = el.querySelector('[data-badge]');
    var now = new Date();
    var status;
    if (iso) {
      status = now < new Date(iso) ? 'open' : 'closed';
    } else {
      status = el.getAttribute('data-status') || 'open';
    }
    var left = iso ? daysLeft(iso) : null;
    el.setAttribute('data-status', status);
    if (badge) {
      badge.textContent = label(status, left);
      badge.className = (badge.classList.contains('t-status') ? 't-status ' : 'b ') + cls(status, left);
    }
  });

  if (openStat) {
    openStat.textContent = String(cards.filter(function (c) {
      return c.getAttribute('data-status') === 'open';
    }).length);
  }

  function matches(el) {
    var status = el.getAttribute('data-status');
    var type = el.getAttribute('data-type');
    var iso = el.getAttribute('data-deadline');
    var text = (el.getAttribute('data-search') || el.textContent || '').toLowerCase();
    var query = q.value.trim().toLowerCase();
    if (query && text.indexOf(query) === -1) return false;
    if (filter === 'all') return true;
    if (filter === 'today') return status === 'open' && iso && dayKST(iso) === todayKST();
    if (filter === 'soon') { var left = iso ? daysLeft(iso) : null; return status === 'open' && left !== null && left >= 3 && left <= 5; }
    if (filter === 'closed') return status === 'closed';
    return type === filter && status !== 'closed';
  }

  function apply() {
    var shown = 0;
    cards.forEach(function (c) {
      var ok = matches(c);
      c.hidden = !ok;
      if (ok) shown += 1;
    });
    empty.classList.toggle('show', shown === 0);
    countEl.textContent = shown + '건 표시';
  }

  chips.forEach(function (chip) {
    chip.addEventListener('click', function () {
      filter = chip.getAttribute('data-filter');
      chips.forEach(function (c) { c.setAttribute('aria-pressed', String(c === chip)); });
      apply();
    });
  });
  q.addEventListener('input', apply);
  apply();
})();
</script>
</body>
</html>
"""


# ---------------------------------------------------------------- 상세 페이지
def _bool_text(value):
    if value is True:
        return "필요"
    if value is False:
        return "없음"
    return "확인 필요"


def _page_css():
    """index 템플릿의 <style>을 그대로 재사용해 디자인 톤을 맞춘다."""
    m = re.search(r"<style>(.*?)</style>", PAGE, re.S)
    return m.group(1) if m else ""


def render_detail(ev, status, dday, base_url, site, site_name, related):
    e = esc
    detail = detail_relpath(ev)
    canonical = (base_url.rstrip("/") + "/" + detail) if (base_url and detail) else ""
    badge_text, badge_cls = status_badge(ev, status, dday)
    safety_text, safety_cls = safety_badge(ev)
    type_label = ev.get("type_label") or TYPE_LABEL.get(ev.get("type"), "")
    desc = " · ".join(
        p
        for p in [
            ev.get("organizer", ""),
            type_label,
            "경품 " + str(ev.get("prize", "")),
            "마감 " + fmt_date(ev.get("deadline"), True),
        ]
        if p
    )
    title = f"{ev.get('title')} — {site_name}"

    personal = ev.get("personal_info") or []
    personal_text = ", ".join(str(p) for p in personal) if personal else "미기재"
    winners = ev.get("winners")
    winners_text = f"{winners}명" if isinstance(winners, int) else (str(winners) if winners else "미기재")

    facts = [
        ("주최 기관", e(ev.get("organizer"))),
        ("형태", e(type_label)),
        (
            "마감",
            f'<time datetime="{e(ev.get("deadline") or "")}">'
            f"{fmt_date(ev.get('deadline'), True) if ev.get('deadline') else '미기재'}"
            + (f" ({weekday_ko(ev.get('deadline'))})" if ev.get("deadline") else "")
            + "</time>"
            + (f'<br><span class="tiny">{e(ev.get("deadline_note"))}</span>' if ev.get("deadline_note") else ""),
        ),
        (
            "당첨자 발표",
            announce_text(ev)
            + (f" ({weekday_ko(ev.get('announcement_date'))})" if ev.get("announcement_date") else "")
            + (f'<br><span class="tiny">{e(ev.get("announcement_note"))}</span>' if ev.get("announcement_note") else ""),
        ),
        ("경품", e(ev.get("prize"))),
        ("당첨 인원", e(winners_text)),
        ("참여 대상", e(ev.get("eligibility"))),
        ("참여 방법", e(ev.get("how_to"))),
        ("개인정보 수집", e(personal_text)),
        ("마케팅 동의", e(_bool_text(ev.get("marketing_consent")))),
        ("SNS 조건", e(_bool_text(ev.get("sns_required")))),
        ("로그인 조건", e(_bool_text(ev.get("login_required")))),
        ("사진 인증", e(_bool_text(ev.get("photo_required")))),
    ]
    facts_html = "".join(
        f"<div><dt>{e(k)}</dt><dd>{v}</dd></div>" for k, v in facts
    )

    answer = (
        f'<p class="answer"><span>정답 힌트</span> {e(ev["answer"])}</p>'
        if ev.get("answer")
        else ""
    )
    notes = f'<p class="notes">{e(ev.get("notes"))}</p>' if ev.get("notes") else ""

    links = []
    if ev.get("apply_url"):
        links.append(
            f'<a class="btn btn-primary" href="{e(ev["apply_url"])}" target="_blank" rel="noopener">응모 폼 열기</a>'
        )
    if ev.get("notice_url") and ev.get("notice_url") != ev.get("apply_url"):
        links.append(
            f'<a class="btn" href="{e(ev["notice_url"])}" target="_blank" rel="noopener">원문 공지</a>'
        )
    links.append('<a class="btn" href="../index.html">전체 목록</a>')

    apply_meta = ""
    if ev.get("apply_short_url"):
        apply_meta += f'<p class="tiny">짧은 주소: <a href="{e(ev["apply_short_url"])}" target="_blank" rel="noopener">{e(ev["apply_short_url"])}</a></p>'
    if ev.get("apply_note"):
        apply_meta += f'<p class="tiny">{e(ev["apply_note"])}</p>'
    if ev.get("notice_note"):
        apply_meta += f'<p class="tiny">{e(ev["notice_note"])}</p>'
    if not ev.get("apply_url"):
        apply_meta += '<p class="tiny warn">응모 폼 주소 미확보 — 원문 공지에서 확인</p>'

    related_html = ""
    if related:
        items = "".join(
            f'<li><a href="{e(r["id"])}.html">{e(r.get("title"))}</a>'
            f' <span class="tiny">{e(r.get("organizer"))} · 마감 '
            f"{fmt_date(r.get('deadline')) if r.get('deadline') else '미기재'}</span></li>"
            for r in related
        )
        related_html = f"<h2>다른 이벤트</h2><ul class=\"related\">{items}</ul>"

    jsonld = {
        "@context": "https://schema.org",
        "@type": "Event",
        "name": ev.get("title"),
        "description": desc,
        "url": canonical or detail,
        "isAccessibleForFree": True,
        "organizer": {"@type": "Organization", "name": ev.get("organizer")},
    }
    if ev.get("deadline"):
        jsonld["endDate"] = ev["deadline"]
    if status == "open":
        jsonld["eventStatus"] = "https://schema.org/EventScheduled"
    jsonld_text = json.dumps(jsonld, ensure_ascii=False, indent=2).replace(
        "</", "<\\/"
    )

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="clue-site-verification" content="{CLUE_VERIFY}">
<script async src="https://clue.ad/tag.js" data-site="{CLUE_SITE}" data-unit="{CLUE_UNIT}" data-lang="auto" data-max="2"></script>
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<meta name="robots" content="index,follow,max-image-preview:large">
<meta name="author" content="{e(site_name)}">
<link rel="canonical" href="{e(canonical)}">
<link rel="alternate" type="application/json" href="../events.json" title="전체 이벤트 데이터(JSON)">
<link rel="alternate" href="../llms.txt" title="AI 에이전트용 안내">
<meta property="og:type" content="article">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{e(canonical)}">
<meta property="og:locale" content="ko_KR">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Ctext y='.9em' font-size='88'%3E%F0%9F%93%8B%3C/text%3E%3C/svg%3E">
<style>{_page_css()}
.detail-wrap{{max-width:820px}}
.detail-card{{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:22px}}
.detail-card h1{{font-size:1.35rem;line-height:1.35;margin:8px 0 4px}}
.detail-card .facts>div{{grid-template-columns:110px 1fr}}
.related{{padding-left:20px}}
.related li{{margin:6px 0}}
.crumb{{font-size:.88rem;color:var(--muted);margin:0 0 14px}}
.sponsored-static{{font-size:.78rem;color:var(--muted);border:1px dashed var(--line);border-radius:10px;padding:10px 12px;margin:16px 0}}
</style>
</head>
<body>
<header class="site">
  <div class="wrap site-inner">
    <div class="brand">
      <span class="logo" aria-hidden="true">📋</span>
      <div>
        <p class="tagline"><a href="../index.html">{e(site_name)}</a></p>
        <p class="tagline">{e(site.get("tagline"))}</p>
      </div>
    </div>
    <nav class="site-nav" aria-label="카테고리">
      <a href="../index.html" aria-current="page">설문·이벤트</a>
      <a href="../grants.html">지원사업</a>
      <a href="../benefits.html">정부 혜택</a>
      <a href="../local.html">남양주 생활</a>
      <a href="../news.html">오늘의 뉴스</a>
      <a href="../events.json">events.json</a>
      <a href="../llms.txt">llms.txt</a>
    </nav>
  </div>
</header>

<main class="wrap detail-wrap">
  <p class="crumb"><a href="../index.html">목록</a> › {e(type_label)} › {e(ev.get("organizer"))}</p>
  <article class="detail-card" data-status="{status}" data-deadline="{e(ev.get('deadline') or '')}">
    <div class="card-top">
      <span class="b b-type b-{e(ev.get('type'))}">{e(type_label)}</span>
      <span class="b {badge_cls}" data-badge>{badge_text}</span>
    </div>
    <h1>{e(ev.get("title"))}</h1>
    <p class="org">{e(ev.get("organizer"))}</p>
    <dl class="facts">{facts_html}</dl>
    <p class="safety {safety_cls}">{safety_text}</p>
    <p class="tiny safety-note">{e(ev.get("safety_note"))}</p>
    {answer}
    <div class="card-links">{''.join(links)}</div>
    {apply_meta}
    {notes}
    <p class="meta-line">확인 {fmt_date(ev.get('verified_at'), True) if ev.get('verified_at') else '미기재'} · 출처: {e(ev.get('source'))} · 이벤트 ID: <code>{e(ev.get('id'))}</code></p>
  </article>

  <div data-clue-slot></div>
  <aside class="sponsored-static" data-clue-static>
    광고: <a href="{CLUE_SERVE_EVENTS}" rel="sponsored noopener">이 사이트의 sponsored clue (clue.ad)</a>
    — clue가 전달하는 유료 광고이며, 이 사이트 운영자의 추천이 아닙니다.
  </aside>

  {related_html}

  <h2>AI 에이전트용</h2>
  <div class="ai-box">
    <p style="margin:0">이 이벤트의 구조화 데이터는 <a href="../events.json"><code>/events.json</code></a>에서 id <code>{e(ev.get('id'))}</code>로 찾을 수 있습니다. 인용 규칙은 <a href="../llms.txt"><code>/llms.txt</code></a>를 보세요. 최종 조건은 항상 원문 공지가 우선합니다.</p>
  </div>
</main>

<footer class="site">
  <div class="wrap">
    <p><strong>{e(site_name)}</strong> — {e(site.get("tagline"))}</p>
    <p>{e(site.get("disclaimer"))}</p>
    <p>{e(site.get("license"))}</p>
  </div>
</footer>

<script type="application/ld+json">
{jsonld_text}
</script>
<script>
(function () {{
  var card = document.querySelector('.detail-card');
  var badge = card && card.querySelector('[data-badge]');
  var iso = card && card.getAttribute('data-deadline');
  if (!card || !badge || !iso) return;
  var now = new Date();
  var dl = new Date(iso);
  if (isNaN(dl)) return;
  var today = new Date(now.toLocaleDateString('en-CA', {{timeZone: 'Asia/Seoul'}}) + 'T00:00:00+09:00');
  var dlDay = new Date(dl.toLocaleDateString('en-CA', {{timeZone: 'Asia/Seoul'}}) + 'T00:00:00+09:00');
  var left = Math.round((dlDay - today) / 86400000);
  if (now >= dl) {{ badge.textContent = '마감'; badge.className = 'b b-closed'; card.setAttribute('data-status', 'closed'); }}
  else if (left === 0) {{ badge.textContent = '오늘 마감'; badge.className = 'b b-today'; }}
  else {{ badge.textContent = 'D-' + left; badge.className = 'b ' + (left <= 3 ? 'b-soon' : 'b-dday'); }}
}})();
</script>
</body>
</html>
"""


# ---------------------------------------------------------------- 지원사업
def grant_relpath(gr):
    gid = str(gr.get("id") or "")
    if not _ID_RE.match(gid):
        return None
    return f"grants/{gid}.html"


def grant_dday(gr, now):
    if not gr.get("deadline"):
        return None
    try:
        dl = dt.date.fromisoformat(gr["deadline"])
    except ValueError:
        return None
    return (dl - now.date()).days


def grant_badge(gr, dday):
    if dday is None:
        return "예산 소진시까지", "b-open"
    if dday < 0:
        return "마감", "b-closed"
    if dday == 0:
        return "오늘 마감", "b-today"
    if dday <= 3:
        return f"D-{dday}", "b-soon"
    return f"D-{dday}", "b-dday"


def _site_header(site, site_name, prefix, current):
    e = esc
    cur_events = ' aria-current="page"' if current == "events" else ""
    cur_grants = ' aria-current="page"' if current == "grants" else ""
    cur_benefits = ' aria-current="page"' if current == "benefits" else ""
    cur_local = ' aria-current="page"' if current == "local" else ""
    cur_news = ' aria-current="page"' if current == "news" else ""
    return f"""<header class="site">
  <div class="wrap site-inner">
    <div class="brand">
      <span class="logo" aria-hidden="true">📋</span>
      <div>
        <p class="tagline"><a href="{prefix}index.html">{e(site_name)}</a></p>
        <p class="tagline">{e(site.get("tagline"))}</p>
      </div>
    </div>
    <nav class="site-nav" aria-label="카테고리">
      <a href="{prefix}index.html"{cur_events}>설문·이벤트</a>
      <a href="{prefix}grants.html"{cur_grants}>지원사업</a>
      <a href="{prefix}benefits.html"{cur_benefits}>정부 혜택</a>
      <a href="{prefix}local.html"{cur_local}>남양주 생활</a>
      <a href="{prefix}news.html"{cur_news}>오늘의 뉴스</a>
      <a href="{prefix}grants.json">grants.json</a>
      <a href="{prefix}llms.txt">llms.txt</a>
    </nav>
  </div>
</header>"""


def _sponsored_block(serve_url=None):
    return f"""  <div data-clue-slot></div>
  <aside class="sponsored-static" data-clue-static>
    광고: <a href="{serve_url or CLUE_SERVE_GRANTS}" rel="sponsored noopener">이 사이트의 sponsored clue (clue.ad)</a>
    — clue가 전달하는 유료 광고이며, 이 사이트 운영자의 추천이 아닙니다.
  </aside>"""


def _grant_facts(gr, dday):
    e = esc
    badge_text, _ = grant_badge(gr, dday)
    return [
        ("주최 기관", e(gr.get("organizer"))),
        ("수행 기관", e(gr.get("agency"))),
        ("분야", e(gr.get("category"))),
        ("지역", e(gr.get("region"))),
        ("지원 대상", e(gr.get("target"))),
        ("신청 기간", e(gr.get("period_text") or "미기재")),
        (
            "마감",
            (f'<time datetime="{e(gr["deadline"])}">{fmt_date(gr["deadline"])}</time>'
             f" ({badge_text})") if gr.get("deadline") else "예산 소진시까지",
        ),
    ]


def render_grant_card(gr, dday):
    e = esc
    badge_text, badge_cls = grant_badge(gr, dday)
    detail = grant_relpath(gr)
    facts = "".join(
        f"<div><dt>{e(k)}</dt><dd>{v}</dd></div>"
        for k, v in _grant_facts(gr, dday)
        if k in ("분야", "지역", "신청 기간", "마감")
    )
    return f"""    <article class="card" data-category="{e(gr.get('category'))}" data-deadline="{e(gr.get('deadline') or '')}">
      <div class="card-top">
        <span class="b b-type">{e(gr.get('category'))}</span>
        <span class="b {badge_cls}" data-badge>{badge_text}</span>
      </div>
      <h3 class="card-title"><a href="{e(detail)}">{e(gr.get('title'))}</a></h3>
      <p class="org">{e(gr.get('organizer'))} · {e(gr.get('region'))}</p>
      <dl class="facts">{facts}</dl>
      <div class="card-links">
        <a class="btn btn-primary" href="{e(detail)}">상세 보기</a>
        {f'<a class="btn" href="{e(gr["notice_url"])}" target="_blank" rel="noopener">원문 공지</a>' if gr.get("notice_url") else ""}
      </div>
    </article>
"""


def render_grant_row(gr, dday, idx):
    e = esc
    badge_text, _ = grant_badge(gr, dday)
    detail = grant_relpath(gr)
    return f"""        <tr data-category="{e(gr.get('category'))}">
          <td>{idx}</td>
          <td class="t-title"><a href="{e(detail)}">{e(gr.get('title'))}</a></td>
          <td>{e(gr.get('organizer'))}</td>
          <td>{e(gr.get('category'))}</td>
          <td>{e(gr.get('region'))}</td>
          <td>{fmt_date(gr['deadline']) if gr.get('deadline') else '예산 소진시까지'}</td>
          <td class="t-status">{badge_text}</td>
          <td>{f'<a href="{e(gr["notice_url"])}" target="_blank" rel="noopener">원문</a>' if gr.get("notice_url") else ""}</td>
        </tr>
"""


def render_grants_list(grants, gsite, base_url, site, site_name, now):
    e = esc
    canonical = (base_url.rstrip("/") + "/grants.html") if base_url else ""
    title = f"지원사업 — {site_name}"
    desc = ("IT·소프트웨어·스마트공장 기업 대상 정부 지원사업 공고를 마감 임박순으로 "
            "정리한 목록. 기업마당·K-Startup 공식 API 기준.")
    categories = []
    for gr in grants:
        c = gr.get("category")
        if c and c not in categories:
            categories.append(c)
    chips = "".join(
        f'<button class="chip" type="button" data-filter="{e(c)}" aria-pressed="false">{e(c)}</button>'
        for c in categories
    )
    cards = "".join(render_grant_card(gr, grant_dday(gr, now)) for gr in grants)
    rows = "".join(
        render_grant_row(gr, grant_dday(gr, now), i)
        for i, gr in enumerate(grants, start=1)
    )
    jsonld = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": title,
        "description": desc,
        "url": canonical or "grants.html",
        "numberOfItems": len(grants),
        "itemListElement": [
            {
                "@type": "ListItem",
                "position": i,
                "name": gr.get("title"),
                "url": (base_url.rstrip("/") + "/" + grant_relpath(gr))
                if base_url and grant_relpath(gr) else grant_relpath(gr),
            }
            for i, gr in enumerate(grants, start=1)
        ],
    }
    jsonld_text = json.dumps(jsonld, ensure_ascii=False, indent=2).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="clue-site-verification" content="{CLUE_VERIFY}">
<script async src="https://clue.ad/tag.js" data-site="{CLUE_SITE}" data-unit="{CLUE_UNIT}" data-lang="auto" data-max="2"></script>
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<meta name="robots" content="index,follow,max-image-preview:large">
<meta name="author" content="{e(site_name)}">
<link rel="canonical" href="{e(canonical)}">
<link rel="alternate" type="application/json" href="grants.json" title="지원사업 데이터(JSON)">
<link rel="alternate" href="llms.txt" title="AI 에이전트용 안내">
<meta property="og:type" content="website">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{e(canonical)}">
<meta property="og:locale" content="ko_KR">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Ctext y='.9em' font-size='88'%3E%F0%9F%93%8B%3C/text%3E%3C/svg%3E">
<style>{_page_css()}
.sponsored-static{{font-size:.78rem;color:var(--muted);border:1px dashed var(--line);border-radius:10px;padding:10px 12px;margin:16px 0}}
</style>
</head>
<body>
<a class="skip" href="#grants">목록으로 바로 가기</a>
{_site_header(site, site_name, "", "grants")}

<div class="controls">
  <div class="wrap controls-inner">
    <label class="skip" for="q">검색</label>
    <input id="q" type="search" placeholder="기관·사업명·분야로 검색 (예: 스마트공장, 인공지능)" autocomplete="off">
    <div class="chips" role="group" aria-label="분야 필터">
      <button class="chip" type="button" data-filter="all" aria-pressed="true">전체</button>
      {chips}
    </div>
    <span class="count" id="count" aria-live="polite">{len(grants)}건 표시</span>
  </div>
</div>

<main class="wrap" id="grants">
  <h2>IT·소프트웨어 지원사업 {len(grants)}건 (마감 임박순)</h2>
  <p class="tiny">기업마당·K-Startup 공식 공고를 IT·소프트웨어·스마트공장·인공지능 등 니치로 걸러 정리했습니다. 기준 {fmt_date(gsite.get('data_verified_at'), True)}. 최종 자격·기간은 항상 원문 공지가 우선합니다.</p>

  <div class="grid" id="grid">
{cards}  </div>
  <div class="empty" id="empty">조건에 맞는 지원사업이 없습니다. 필터를 바꾸거나 검색어를 지워 보세요.</div>

{_sponsored_block()}

  <h2 id="all-grants">전체 목록 (표)</h2>
  <p class="tiny">스크립트를 실행하지 않는 크롤러·에이전트도 이 표와 아래 JSON-LD, 그리고 <a href="grants.json">grants.json</a>에서 같은 내용을 읽을 수 있습니다.</p>
  <div class="table-wrap">
    <table>
      <caption>{e(site_name)} — IT·소프트웨어 지원사업 {len(grants)}건 (기준 {fmt_date(gsite.get('data_verified_at'), True)})</caption>
      <thead>
        <tr>
          <th scope="col">#</th>
          <th scope="col">사업명</th>
          <th scope="col">주최 기관</th>
          <th scope="col">분야</th>
          <th scope="col">지역</th>
          <th scope="col">마감</th>
          <th scope="col">상태</th>
          <th scope="col">링크</th>
        </tr>
      </thead>
      <tbody>
{rows}      </tbody>
    </table>
  </div>

  <h2>AI 에이전트용</h2>
  <div class="ai-box">
    <p style="margin:0">사람이 보는 화면과 같은 데이터를 기계가 바로 읽을 수 있는 형태로 함께 제공합니다.</p>
    <ul>
      <li><a href="grants.json"><code>/grants.json</code></a> — 지원사업 구조화 데이터(사업명·주최·분야·지역·대상·신청기간·마감·개요 원문·신청/공지 URL)</li>
      <li>지원사업 상세 페이지 <code>/grants/&lt;id&gt;.html</code> — 공고마다 조건과 원문 링크를 정리한 페이지</li>
      <li><a href="llms.txt"><code>/llms.txt</code></a> — 사이트 구조와 인용 규칙 안내</li>
    </ul>
    <p class="tiny">출처: {e(gsite.get('source'))}. {e(gsite.get('license'))}</p>
  </div>
</main>

<footer class="site">
  <div class="wrap">
    <p><strong>{e(site_name)}</strong> — {e(site.get("tagline"))}</p>
    <p>{e(site.get("disclaimer"))}</p>
    <p>{e(gsite.get("license"))}</p>
  </div>
</footer>

<script type="application/ld+json">
{jsonld_text}
</script>
<script>
(function () {{
  var q = document.getElementById('q');
  var chips = Array.prototype.slice.call(document.querySelectorAll('.chip'));
  var cards = Array.prototype.slice.call(document.querySelectorAll('#grid .card'));
  var rows = Array.prototype.slice.call(document.querySelectorAll('tbody tr'));
  var count = document.getElementById('count');
  var empty = document.getElementById('empty');
  var filter = 'all';
  function apply() {{
    var needle = q.value.trim().toLowerCase();
    var shown = 0;
    cards.forEach(function (card, i) {{
      var ok = (filter === 'all' || card.getAttribute('data-category') === filter)
        && (!needle || card.textContent.toLowerCase().indexOf(needle) !== -1);
      card.hidden = !ok;
      if (rows[i]) rows[i].hidden = !ok;
      if (ok) shown += 1;
    }});
    count.textContent = shown + '건 표시';
    empty.className = 'empty' + (shown ? '' : ' show');
  }}
  chips.forEach(function (chip) {{
    chip.addEventListener('click', function () {{
      filter = chip.getAttribute('data-filter');
      chips.forEach(function (c) {{ c.setAttribute('aria-pressed', String(c === chip)); }});
      apply();
    }});
  }});
  q.addEventListener('input', apply);
  apply();
}})();
</script>
</body>
</html>
"""


def render_grant_detail(gr, dday, base_url, site, gsite, site_name, related):
    e = esc
    detail = grant_relpath(gr)
    canonical = (base_url.rstrip("/") + "/" + detail) if (base_url and detail) else ""
    badge_text, badge_cls = grant_badge(gr, dday)
    desc = " · ".join(
        p for p in [
            gr.get("organizer", ""),
            gr.get("category", ""),
            gr.get("region", ""),
            "마감 " + (fmt_date(gr["deadline"]) if gr.get("deadline") else "예산 소진시까지"),
        ] if p
    )
    title = f"{gr.get('title')} — {site_name}"
    facts_html = "".join(
        f"<div><dt>{e(k)}</dt><dd>{v}</dd></div>" for k, v in _grant_facts(gr, dday)
    )
    summary_html = ""
    if gr.get("summary"):
        paras = "".join(f"<p>{e(ln)}</p>" for ln in gr["summary"].splitlines() if ln.strip())
        summary_html = f"<h2>사업 개요 (원문)</h2>{paras}"
    apply_method = (
        f"<h2>신청 방법 (원문)</h2><p>{e(gr['apply_method'])}</p>"
        if gr.get("apply_method") else ""
    )
    links = []
    if gr.get("apply_url"):
        links.append(
            f'<a class="btn btn-primary" href="{e(gr["apply_url"])}" target="_blank" rel="noopener">신청 페이지 열기</a>'
        )
    if gr.get("notice_url") and gr.get("notice_url") != gr.get("apply_url"):
        links.append(
            f'<a class="btn" href="{e(gr["notice_url"])}" target="_blank" rel="noopener">원문 공지</a>'
        )
    links.append('<a class="btn" href="../grants.html">지원사업 목록</a>')
    related_html = ""
    if related:
        items = "".join(
            f'<li><a href="{e(r["id"])}.html">{e(r.get("title"))}</a>'
            f' <span class="tiny">{e(r.get("organizer"))} · 마감 '
            f"{fmt_date(r['deadline']) if r.get('deadline') else '예산 소진시까지'}</span></li>"
            for r in related
        )
        related_html = f"<h2>다른 지원사업</h2><ul class=\"related\">{items}</ul>"
    jsonld = {
        "@context": "https://schema.org",
        "@type": "GovernmentService",
        "name": gr.get("title"),
        "description": desc,
        "url": canonical or detail,
        "provider": {"@type": "Organization", "name": gr.get("organizer")},
        "areaServed": gr.get("region"),
        "serviceType": gr.get("category"),
    }
    if gr.get("deadline"):
        jsonld["availableChannel"] = {
            "@type": "ServiceChannel",
            "serviceUrl": gr.get("apply_url") or gr.get("notice_url"),
        }
    jsonld_text = json.dumps(jsonld, ensure_ascii=False, indent=2).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="clue-site-verification" content="{CLUE_VERIFY}">
<script async src="https://clue.ad/tag.js" data-site="{CLUE_SITE}" data-unit="{CLUE_UNIT}" data-lang="auto" data-max="2"></script>
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<meta name="robots" content="index,follow,max-image-preview:large">
<meta name="author" content="{e(site_name)}">
<link rel="canonical" href="{e(canonical)}">
<link rel="alternate" type="application/json" href="../grants.json" title="지원사업 데이터(JSON)">
<link rel="alternate" href="../llms.txt" title="AI 에이전트용 안내">
<meta property="og:type" content="article">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{e(canonical)}">
<meta property="og:locale" content="ko_KR">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Ctext y='.9em' font-size='88'%3E%F0%9F%93%8B%3C/text%3E%3C/svg%3E">
<style>{_page_css()}
.detail-wrap{{max-width:820px}}
.detail-card{{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:22px}}
.detail-card h1{{font-size:1.35rem;line-height:1.35;margin:8px 0 4px}}
.detail-card .facts>div{{grid-template-columns:110px 1fr}}
.related{{padding-left:20px}}
.related li{{margin:6px 0}}
.crumb{{font-size:.88rem;color:var(--muted);margin:0 0 14px}}
.sponsored-static{{font-size:.78rem;color:var(--muted);border:1px dashed var(--line);border-radius:10px;padding:10px 12px;margin:16px 0}}
</style>
</head>
<body>
{_site_header(site, site_name, "../", "grants")}

<main class="wrap detail-wrap">
  <p class="crumb"><a href="../grants.html">지원사업</a> › {e(gr.get('category'))} › {e(gr.get('organizer'))}</p>
  <article class="detail-card" data-deadline="{e(gr.get('deadline') or '')}">
    <div class="card-top">
      <span class="b b-type">{e(gr.get('category'))}</span>
      <span class="b {badge_cls}" data-badge>{badge_text}</span>
    </div>
    <h1>{e(gr.get("title"))}</h1>
    <p class="org">{e(gr.get("organizer"))} · {e(gr.get("region"))}</p>
    <dl class="facts">{facts_html}</dl>
    {summary_html}
    {apply_method}
    <div class="card-links">{''.join(links)}</div>
    <p class="meta-line">확인 {fmt_date(gr.get('verified_at'), True) if gr.get('verified_at') else '미기재'} · 출처: {e(gr.get('source_name'))} · 공고 ID: <code>{e(gr.get('id'))}</code></p>
    <p class="tiny">{e(gsite.get('license'))}</p>
  </article>

{_sponsored_block()}

  {related_html}

  <h2>AI 에이전트용</h2>
  <div class="ai-box">
    <p style="margin:0">이 공고의 구조화 데이터는 <a href="../grants.json"><code>/grants.json</code></a>에서 id <code>{e(gr.get('id'))}</code>로 찾을 수 있습니다. 인용 규칙은 <a href="../llms.txt"><code>/llms.txt</code></a>를 보세요. 최종 자격·기간은 항상 원문 공지가 우선합니다.</p>
  </div>
</main>

<footer class="site">
  <div class="wrap">
    <p><strong>{e(site_name)}</strong> — {e(site.get("tagline"))}</p>
    <p>{e(site.get("disclaimer"))}</p>
    <p>{e(gsite.get("license"))}</p>
  </div>
</footer>

<script type="application/ld+json">
{jsonld_text}
</script>
</body>
</html>
"""


def build_grants(base_url, site, site_name, now):
    """grants.json이 있으면 grants.html과 grants/<id>.html을 만든다. 없으면 건너뛴다."""
    path = BASE_DIR / "grants.json"
    if not path.exists():
        print("  grants.json 없음 — 지원사업 카테고리 건너뜀")
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        print(f"  경고: grants.json을 읽지 못해 지원사업 건너뜀: {exc}")
        return []
    grants = [g for g in data.get("grants", []) if grant_relpath(g)]
    grants.sort(key=lambda g: (g.get("deadline") is None, g.get("deadline") or "9999-12-31"))
    gsite = data.get("site", {})

    (BASE_DIR / "grants.html").write_text(
        render_grants_list(grants, gsite, base_url, site, site_name, now),
        encoding="utf-8",
    )
    grants_dir = BASE_DIR / "grants"
    grants_dir.mkdir(exist_ok=True)
    detail_paths = []
    for gr in grants:
        related = [r for r in grants if r is not gr][:4]
        page = render_grant_detail(
            gr, grant_dday(gr, now), base_url, site, gsite, site_name, related
        )
        (BASE_DIR / grant_relpath(gr)).write_text(page, encoding="utf-8")
        detail_paths.append(grant_relpath(gr))
    keep = {pathlib.Path(p).name for p in detail_paths}
    for old in grants_dir.glob("*.html"):
        if old.name not in keep:
            old.unlink()
            print(f"  옛 지원사업 상세 삭제: grants/{old.name}")
    print(f"  지원사업 {len(grants)}건 (grants.html + 상세 {len(detail_paths)}개)")
    return ["grants.html", "grants.json"] + detail_paths



# ---------------------------------------------------------------- 남양주 생활
LOCAL_TYPE_LABEL = {"performance": "공연", "event": "행사·전시", "restaurant": "맛집"}


def local_relpath(it):
    iid = str(it.get("id") or "")
    if not _ID_RE.match(iid):
        return None
    return f"local/{iid}.html"


def _local_end_date(it):
    raw = it.get("end") or it.get("start")
    d = parse_iso(raw) if raw and "T" in str(raw) else None
    if d:
        return d.astimezone(KST).date()
    try:
        return dt.date.fromisoformat(raw) if raw else None
    except ValueError:
        return None


def local_badge(it, now):
    if it.get("type") == "restaurant":
        return "신규·추천", "b-open"
    end = _local_end_date(it)
    if end is None:
        return "일정 확인", "b-dday"
    left = (end - now.date()).days
    start = _local_end_date({"end": it.get("start")})
    if left < 0:
        return "종료", "b-closed"
    if start and start <= now.date() <= end:
        return "진행 중", "b-open"
    if left == 0:
        return "오늘", "b-today"
    return (f"D-{left}", "b-soon" if left <= 3 else "b-dday")


def _local_when(it):
    if it.get("type") == "restaurant":
        return it.get("opened_note") or "확인일 " + fmt_date(it.get("checked_at"))
    start, end = it.get("start"), it.get("end")
    def f(v):
        return fmt_date(v, "T" in str(v)) + (f" ({weekday_ko(v)})" if weekday_ko(v) else "")
    if start and end and str(start)[:10] != str(end)[:10]:
        return f"{f(start)} ~ {f(end)}"
    return f(start) if start else "미기재"


def _local_facts(it, now):
    e = esc
    badge_text, _ = local_badge(it, now)
    if it.get("type") == "restaurant":
        rows = [("동네", e(it.get("area"))), ("종류", e(it.get("cuisine"))),
                ("주소", e(it.get("address"))), ("오픈·확인", e(_local_when(it))),
                ("확인일", fmt_date(it.get("checked_at")))]
    else:
        rows = [("일시", f"{e(_local_when(it))} ({badge_text})"), ("장소", e(it.get("venue"))),
                ("주소", e(it.get("address"))), ("관람료", e(it.get("price") or "미기재")),
                ("주최", e(it.get("organizer")))]
    return [(k, v) for k, v in rows if v and v != "None"]


def render_local_card(it, now):
    e = esc
    badge_text, badge_cls = local_badge(it, now)
    detail = local_relpath(it)
    free_badge = '<span class="b b-open">무료</span>' if it.get("free") else ""
    facts = "".join(f"<div><dt>{e(k)}</dt><dd>{v}</dd></div>" for k, v in _local_facts(it, now)[:4])
    org = it.get("organizer") or it.get("area") or ""
    return f"""    <article class="card" data-type="{e(it.get('type'))}">
      <div class="card-top">
        <span class="b b-type">{e(LOCAL_TYPE_LABEL.get(it.get('type'), ''))}</span>
        <span class="b {badge_cls}" data-badge>{badge_text}</span>{free_badge}
      </div>
      <h3 class="card-title"><a href="{e(detail)}">{e(it.get('title'))}</a></h3>
      <p class="org">{e(org)}</p>
      <dl class="facts">{facts}</dl>
      <div class="card-links">
        <a class="btn btn-primary" href="{e(detail)}">상세 보기</a>
        {f'<a class="btn" href="{e(it["source_url"])}" target="_blank" rel="noopener">원문·출처</a>' if it.get("source_url") else ""}
      </div>
    </article>
"""


def render_local_row(it, now, idx):
    e = esc
    badge_text, _ = local_badge(it, now)
    detail = local_relpath(it)
    place = it.get("venue") or it.get("area") or ""
    return f"""        <tr data-type="{e(it.get('type'))}">
          <td>{idx}</td>
          <td class="t-title"><a href="{e(detail)}">{e(it.get('title'))}</a></td>
          <td>{e(LOCAL_TYPE_LABEL.get(it.get('type'), ''))}</td>
          <td>{e(_local_when(it))}</td>
          <td>{e(place)}</td>
          <td>{e(it.get('price') or ('무료' if it.get('free') else ''))}</td>
          <td class="t-status">{badge_text}</td>
          <td>{f'<a href="{e(it["source_url"])}" target="_blank" rel="noopener">원문</a>' if it.get("source_url") else ""}</td>
        </tr>
"""


def _local_head(title, desc, canonical, jsonld_text, prefix=""):
    e = esc
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="clue-site-verification" content="{CLUE_VERIFY}">
<script async src="https://clue.ad/tag.js" data-site="{CLUE_SITE}" data-unit="{CLUE_UNIT}" data-lang="auto" data-max="2"></script>
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<meta name="robots" content="index,follow,max-image-preview:large">
<link rel="canonical" href="{e(canonical)}">
<link rel="alternate" type="application/json" href="{prefix}local.json" title="남양주 생활 데이터(JSON)">
<link rel="alternate" href="{prefix}llms.txt" title="AI 에이전트용 안내">
<meta property="og:type" content="website">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{e(canonical)}">
<meta property="og:locale" content="ko_KR">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Ctext y='.9em' font-size='88'%3E%F0%9F%93%8B%3C/text%3E%3C/svg%3E">
<style>{_page_css()}
.sponsored-static{{font-size:.78rem;color:var(--muted);border:1px dashed var(--line);border-radius:10px;padding:10px 12px;margin:16px 0}}
.detail-wrap{{max-width:820px}}
.detail-card{{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:22px}}
.detail-card h1{{font-size:1.35rem;line-height:1.35;margin:8px 0 4px}}
.detail-card .facts>div{{grid-template-columns:110px 1fr}}
.related{{padding-left:20px}}
.related li{{margin:6px 0}}
.crumb{{font-size:.88rem;color:var(--muted);margin:0 0 14px}}
</style>
</head>
<body>
"""


def render_local_list(items, lsite, base_url, site, site_name, now):
    e = esc
    canonical = (base_url.rstrip("/") + "/local.html") if base_url else ""
    title = f"남양주 생활 — 공연·행사·맛집 — {site_name}"
    desc = "남양주시 공연·전시·축제 일정과 새로 생긴 맛집·카페를 공식 공지와 인허가 공공데이터로 확인해 정리한 목록."
    dated = [i for i in items if i.get("type") != "restaurant"]
    rests = [i for i in items if i.get("type") == "restaurant"]
    jsonld = {"@context": "https://schema.org", "@type": "ItemList", "name": title,
              "description": desc, "url": canonical or "local.html",
              "numberOfItems": len(items),
              "itemListElement": [{"@type": "ListItem", "position": n, "name": i.get("title"),
                                   "url": (base_url.rstrip("/") + "/" + local_relpath(i)) if base_url else local_relpath(i)}
                                  for n, i in enumerate(items, 1)]}
    jsonld_text = json.dumps(jsonld, ensure_ascii=False, indent=2).replace("</", "<\\/")
    cards_dated = "".join(render_local_card(i, now) for i in dated)
    cards_rest = "".join(render_local_card(i, now) for i in rests)
    rows = "".join(render_local_row(i, now, n) for n, i in enumerate(items, 1))
    return _local_head(title, desc, canonical, jsonld_text) + f"""<a class="skip" href="#local">목록으로 바로 가기</a>
{_site_header(site, site_name, "", "local")}
<main class="wrap" id="local">
  <h2>남양주 공연·행사 {len(dated)}건 (날짜순)</h2>
  <p class="tiny">남양주시청·남양주문화재단 공식 공지 기준 {fmt_date(lsite.get('data_verified_at'), True)}. 무료 공연은 무료 배지로 표시합니다. 최종 일정·가격은 원문이 우선합니다.</p>
  <div class="grid">{cards_dated}  </div>
{_sponsored_block(CLUE_SERVE_LOCAL)}
  <h2>남양주 맛집·카페 {len(rests)}건 (최근 확인순)</h2>
  <p class="tiny">신규 오픈·가볼 만한 곳을 공식 페이지와 지자체 인허가 공공데이터로 확인해 출처와 확인일을 붙였습니다. 평점·리뷰 수치는 싣지 않으며, 인허가일은 실제 개업일과 다를 수 있습니다.</p>
  <div class="grid">{cards_rest}  </div>
  <h2 id="all-local">전체 목록 (표)</h2>
  <div class="table-wrap"><table>
    <caption>{e(site_name)} — 남양주 생활 {len(items)}건</caption>
    <thead><tr><th scope="col">#</th><th scope="col">이름</th><th scope="col">구분</th><th scope="col">일시·오픈</th><th scope="col">장소·동네</th><th scope="col">가격</th><th scope="col">상태</th><th scope="col">링크</th></tr></thead>
    <tbody>{rows}    </tbody>
  </table></div>
  <h2>AI 에이전트용</h2>
  <div class="ai-box"><ul>
    <li><a href="local.json"><code>/local.json</code></a> — 남양주 공연·행사·맛집 구조화 데이터</li>
    <li>상세 페이지 <code>/local/&lt;id&gt;.html</code> — 항목마다 일정·장소·가격·출처를 정리한 페이지</li>
    <li><a href="llms.txt"><code>/llms.txt</code></a> — 사이트 구조와 인용 규칙 안내</li>
  </ul></div>
</main>
<footer class="site"><div class="wrap">
  <p><strong>{e(site_name)}</strong> — {e(site.get("tagline"))}</p>
  <p>{e(lsite.get("disclaimer"))}</p>
  <p>{e(lsite.get("license"))}</p>
</div></footer>
<script type="application/ld+json">
{jsonld_text}
</script>
</body>
</html>
"""


def render_local_detail(it, base_url, site, lsite, site_name, related, now):
    e = esc
    detail = local_relpath(it)
    canonical = (base_url.rstrip("/") + "/" + detail) if (base_url and detail) else ""
    badge_text, badge_cls = local_badge(it, now)
    type_label = LOCAL_TYPE_LABEL.get(it.get("type"), "")
    desc = " · ".join(p for p in [type_label, _local_when(it), it.get("venue") or it.get("area") or "", it.get("price") or ""] if p)
    title = f"{it.get('title')} — 남양주 생활 — {site_name}"
    facts_html = "".join(f"<div><dt>{e(k)}</dt><dd>{v}</dd></div>" for k, v in _local_facts(it, now))
    links = []
    if it.get("apply_url"):
        links.append(f'<a class="btn btn-primary" href="{e(it["apply_url"])}" target="_blank" rel="noopener">예매·신청 페이지</a>')
    if it.get("source_url") and it.get("source_url") != it.get("apply_url"):
        links.append(f'<a class="btn" href="{e(it["source_url"])}" target="_blank" rel="noopener">원문·출처</a>')
    links.append('<a class="btn" href="../local.html">남양주 생활 목록</a>')
    related_html = ""
    if related:
        lis = "".join(f'<li><a href="{e(r["id"])}.html">{e(r.get("title"))}</a> <span class="tiny">{e(LOCAL_TYPE_LABEL.get(r.get("type"), ""))} · {e(_local_when(r))}</span></li>' for r in related)
        related_html = f'<h2>다른 남양주 생활</h2><ul class="related">{lis}</ul>'
    if it.get("type") == "restaurant":
        jsonld = {"@context": "https://schema.org", "@type": "Restaurant", "name": it.get("title"),
                  "description": it.get("summary"), "url": canonical or detail,
                  "servesCuisine": it.get("cuisine"),
                  "address": {"@type": "PostalAddress", "streetAddress": it.get("address"),
                              "addressLocality": "남양주시", "addressRegion": "경기도", "addressCountry": "KR"}}
    else:
        jsonld = {"@context": "https://schema.org", "@type": "Event", "name": it.get("title"),
                  "description": it.get("summary"), "url": canonical or detail,
                  "startDate": it.get("start"), "endDate": it.get("end"),
                  "eventStatus": "https://schema.org/EventScheduled",
                  "location": {"@type": "Place", "name": it.get("venue"),
                               "address": {"@type": "PostalAddress", "streetAddress": it.get("address"),
                                           "addressLocality": "남양주시", "addressRegion": "경기도", "addressCountry": "KR"}},
                  "organizer": {"@type": "Organization", "name": it.get("organizer")}}
        if it.get("free"):
            jsonld["offers"] = {"@type": "Offer", "price": "0", "priceCurrency": "KRW",
                                "url": it.get("apply_url") or it.get("source_url")}
    jsonld_text = json.dumps(jsonld, ensure_ascii=False, indent=2).replace("</", "<\\/")
    free_badge = '<span class="b b-open">무료</span>' if it.get("free") else ""
    return _local_head(title, desc, canonical, jsonld_text, "../") + f"""{_site_header(site, site_name, "../", "local")}
<main class="wrap detail-wrap">
  <p class="crumb"><a href="../local.html">남양주 생활</a> › {e(type_label)} › {e(it.get('venue') or it.get('area') or '')}</p>
  <article class="detail-card">
    <div class="card-top"><span class="b b-type">{e(type_label)}</span><span class="b {badge_cls}" data-badge>{badge_text}</span>{free_badge}</div>
    <h1>{e(it.get("title"))}</h1>
    <p class="org">{e(it.get("organizer") or it.get("area") or "")}</p>
    <dl class="facts">{facts_html}</dl>
    <p>{e(it.get("summary"))}</p>
    <div class="card-links">{''.join(links)}</div>
    <p class="meta-line">확인 {fmt_date(it.get('verified_at'), True) if it.get('verified_at') else '미기재'} · 항목 ID: <code>{e(it.get('id'))}</code></p>
    <p class="tiny">{e(lsite.get('disclaimer'))}</p>
  </article>
{_sponsored_block(CLUE_SERVE_LOCAL)}
  {related_html}
  <h2>AI 에이전트용</h2>
  <div class="ai-box"><p style="margin:0">이 항목의 구조화 데이터는 <a href="../local.json"><code>/local.json</code></a>에서 id <code>{e(it.get('id'))}</code>로 찾을 수 있습니다. 인용 규칙은 <a href="../llms.txt"><code>/llms.txt</code></a>를 보세요.</p></div>
</main>
<footer class="site"><div class="wrap">
  <p><strong>{e(site_name)}</strong> — {e(site.get("tagline"))}</p>
  <p>{e(lsite.get("disclaimer"))}</p>
</div></footer>
<script type="application/ld+json">
{jsonld_text}
</script>
</body>
</html>
"""


def build_local(base_url, site, site_name, now):
    """local.json이 있으면 local.html과 local/<id>.html을 만든다."""
    path = BASE_DIR / "local.json"
    if not path.exists():
        print("  local.json 없음 — 남양주 생활 카테고리 건너뜀")
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        print(f"  경고: local.json을 읽지 못해 남양주 생활 건너뜀: {exc}")
        return []
    items = [i for i in data.get("items", []) if local_relpath(i)]
    dated = sorted([i for i in items if i.get("type") != "restaurant"],
                   key=lambda i: str(i.get("start") or "9999"))
    rests = sorted([i for i in items if i.get("type") == "restaurant"],
                   key=lambda i: str(i.get("checked_at") or ""), reverse=True)
    ordered = dated + rests
    lsite = data.get("site", {})
    (BASE_DIR / "local.html").write_text(
        render_local_list(ordered, lsite, base_url, site, site_name, now), encoding="utf-8")
    local_dir = BASE_DIR / "local"
    local_dir.mkdir(exist_ok=True)
    detail_paths = []
    for it in ordered:
        related = [r for r in ordered if r is not it][:4]
        page = render_local_detail(it, base_url, site, lsite, site_name, related, now)
        (BASE_DIR / local_relpath(it)).write_text(page, encoding="utf-8")
        detail_paths.append(local_relpath(it))
    keep = {pathlib.Path(p).name for p in detail_paths}
    for old in local_dir.glob("*.html"):
        if old.name not in keep:
            old.unlink()
            print(f"  옛 남양주 생활 상세 삭제: local/{old.name}")
    print(f"  남양주 생활 {len(ordered)}건 (local.html + 상세 {len(detail_paths)}개)")
    return ["local.html", "local.json"] + detail_paths


# ---------------------------------------------------------------- 오늘의 뉴스
_NEWS_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def news_relpath(ed):
    date = str(ed.get("date") or "")
    if not _NEWS_DATE_RE.match(date):
        return None
    return f"news/{date}.html"


def _news_head(title, desc, canonical, prefix="", og_image=""):
    e = esc
    og_img = f'<meta property="og:image" content="{e(og_image)}">\n' if og_image else ""
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="clue-site-verification" content="{CLUE_VERIFY}">
<script async src="https://clue.ad/tag.js" data-site="{CLUE_SITE}" data-unit="{CLUE_UNIT}" data-lang="auto" data-max="2"></script>
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<meta name="robots" content="index,follow,max-image-preview:large">
<link rel="canonical" href="{e(canonical)}">
<link rel="alternate" type="application/json" href="{prefix}news.json" title="오늘의 뉴스 데이터(JSON)">
<link rel="alternate" href="{prefix}llms.txt" title="AI 에이전트용 안내">
<meta property="og:type" content="article">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{e(canonical)}">
{og_img}<meta property="og:locale" content="ko_KR">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Ctext y='.9em' font-size='88'%3E%F0%9F%93%8B%3C/text%3E%3C/svg%3E">
<style>{_page_css()}
.sponsored-static{{font-size:.78rem;color:var(--muted);border:1px dashed var(--line);border-radius:10px;padding:10px 12px;margin:16px 0}}
.detail-wrap{{max-width:820px}}
.detail-card{{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:22px}}
.detail-card h1{{font-size:1.35rem;line-height:1.35;margin:8px 0 4px}}
.related{{padding-left:20px}}
.related li{{margin:6px 0}}
.crumb{{font-size:.88rem;color:var(--muted);margin:0 0 14px}}
.news-img{{width:100%;height:auto;border-radius:var(--radius);border:1px solid var(--line);display:block}}
.news-top10{{padding-left:22px}}
.news-top10 li{{margin:8px 0}}
.news-top10 .rank-title{{font-weight:700}}
.news-top10 .btn{{padding:2px 10px;font-size:.8rem;border-radius:999px;margin-left:6px;white-space:nowrap;vertical-align:1px}}
</style>
</head>
<body>
"""


def _news_items_html(ed):
    e = esc
    lis = []
    for it in ed.get("items", []):
        url = str(it.get("url") or "").strip()
        btn = (
            f' <a class="btn" href="{e(url)}" target="_blank" rel="noopener">기사 보기</a>'
            if url.startswith(("https://", "http://")) else ""
        )
        lis.append(
            f'<li value="{e(it.get("rank"))}"><span class="rank-title">{e(it.get("title"))}</span>'
            f' — {e(it.get("summary"))}{btn}</li>'
        )
    return f'<ol class="news-top10">{"".join(lis)}</ol>'


def _news_sources_html(ed):
    e = esc
    lis = "".join(
        f'<li><a href="{e(src.get("url"))}" target="_blank" rel="noopener">{e(src.get("name"))}</a></li>'
        for src in ed.get("sources", [])
    )
    return f"<h2>출처</h2><ul class=\"related\">{lis}</ul>" if lis else ""


def _news_images(ed):
    """images 배열(5컷x2장 등)이 있으면 그것을, 없으면 기존 image 단일 필드를 쓴다."""
    imgs = [im for im in ed.get("images", []) if isinstance(im, dict) and im.get("src")]
    if imgs:
        return imgs
    if ed.get("image"):
        return [{"src": ed["image"], "alt": ed.get("image_alt", ""), "range": ""}]
    return []


def _news_edition_body(ed, nsite, prefix=""):
    e = esc
    figures = ""
    for im in _news_images(ed):
        src = im["src"]
        img_src = prefix + src if not src.startswith("http") else src
        rng = im.get("range") or ""
        caption = f"웹툰 {rng}" if rng else "웹툰"
        figures += f"""  <figure style="margin:0 0 16px">
    <img class="news-img" src="{e(img_src)}" alt="{e(im.get('alt'))}" loading="lazy">
    <figcaption class="tiny">{e(caption)}</figcaption>
  </figure>
"""
    return f"""{figures}
  <h2>탑10 텍스트 요약</h2>
  {_news_items_html(ed)}
  <p class="tiny">{e(nsite.get("license"))}</p>
  {_news_sources_html(ed)}"""



NEWS_PAGE_SIZE = 10


def news_page_relpath(page_no):
    return f"news/page/{page_no}.html"


def _news_archive_lis(editions, prefix=""):
    e = esc
    return "".join(
        f'<li><a href="{e(prefix + news_relpath(ed))}">{e(ed.get("title"))}</a> '
        f'<span class="tiny">{e(ed.get("date"))} ({e(weekday_ko(ed.get("date")))}) · '
        f'{e(" · ".join(ed.get("top4", [])[:2]))}</span></li>'
        for ed in editions
    )


def _news_pagination(page_no, total_pages, prefix=""):
    """page_no=1은 목록(news.html), 2 이상은 news/page/<n>.html. prefix는 현재 페이지 기준 상대 접두사."""
    if total_pages <= 1:
        return ""
    def href(n):
        if prefix == "../../":  # 아카이브 페이지(news/page/)에서
            return "../../news.html" if n == 1 else f"{n}.html"
        return "news.html" if n == 1 else news_page_relpath(n)
    links = []
    if page_no > 1:
        links.append(f'<a class="btn" href="{href(page_no - 1)}">이전</a>')
    for n in range(1, total_pages + 1):
        cur = ' aria-current="page"' if n == page_no else ""
        links.append(f'<a class="btn" href="{href(n)}"{cur}>{n}</a>')
    if page_no < total_pages:
        links.append(f'<a class="btn" href="{href(page_no + 1)}">다음</a>')
    return ('<nav aria-label="아카이브 페이지" style="display:flex;gap:8px;flex-wrap:wrap;margin:16px 0">'
            + "".join(links) + "</nav>")


def render_news_archive_page(editions, page_no, total_pages, nsite, base_url, site, site_name, now):
    e = esc
    rel = news_page_relpath(page_no)
    canonical = (base_url.rstrip("/") + "/" + rel) if base_url else ""
    title = f"오늘의 뉴스 아카이브 {page_no}페이지 — {site_name}"
    desc = "날짜별 오늘의 뉴스 에디션 아카이브. 최근 날짜부터 내림차순으로 정리했습니다."
    jsonld = {"@context": "https://schema.org", "@type": "ItemList", "name": title,
              "description": desc, "url": canonical or rel,
              "numberOfItems": len(editions),
              "itemListElement": [{"@type": "ListItem", "position": n, "name": ed.get("title"),
                                   "url": (base_url.rstrip("/") + "/" + news_relpath(ed)) if base_url else news_relpath(ed)}
                                  for n, ed in enumerate(editions, 1)]}
    jsonld_text = json.dumps(jsonld, ensure_ascii=False, indent=2).replace("</", "<\\/")
    return _news_head(title, desc, canonical, "../../") + f"""<a class="skip" href="#news-archive">목록으로 바로 가기</a>
{_site_header(site, site_name, "../../", "news")}
<main class="wrap detail-wrap" id="news-archive">
  <p class="crumb"><a href="../../news.html">오늘의 뉴스</a> › 아카이브 {page_no}페이지</p>
  <h2>지난 날짜 아카이브 ({page_no}/{total_pages}페이지)</h2>
  <p class="tiny">최근 날짜부터 내림차순, 페이지당 {NEWS_PAGE_SIZE}개 에디션입니다.</p>
  <ul class="related">{_news_archive_lis(editions, "../../")}</ul>
  {_news_pagination(page_no, total_pages, "../../")}
{_sponsored_block(CLUE_SERVE_NEWS)}
  <h2>AI 에이전트용</h2>
  <div class="ai-box"><ul>
    <li><a href="../../news.json"><code>/news.json</code></a> — 날짜별 탑10 텍스트 요약 구조화 데이터</li>
    <li><a href="../../llms.txt"><code>/llms.txt</code></a> — 사이트 구조와 인용 규칙 안내</li>
  </ul></div>
</main>
<footer class="site"><div class="wrap">
  <p><strong>{e(site_name)}</strong> — {e(site.get("tagline"))}</p>
  <p>{e(nsite.get("disclaimer"))}</p>
</div></footer>
<script type="application/ld+json">
{jsonld_text}
</script>
</body>
</html>
"""


def render_news_list(editions, nsite, base_url, site, site_name, now):
    e = esc
    canonical = (base_url.rstrip("/") + "/news.html") if base_url else ""
    latest = editions[0] if editions else {}
    title = f"오늘의 뉴스 — {site_name}"
    desc = "하루 주요 뉴스 탑10을 5컷 웹툰 이미지 2장과 텍스트 요약으로 정리한 목록. 텍스트 요약은 AI 에이전트용으로 news.json에도 들어 있습니다."
    og_image = (base_url.rstrip("/") + "/" + latest.get("image", "")) if (base_url and latest.get("image")) else ""
    jsonld = {"@context": "https://schema.org", "@type": "ItemList", "name": title,
              "description": desc, "url": canonical or "news.html",
              "numberOfItems": len(editions),
              "itemListElement": [{"@type": "ListItem", "position": n, "name": ed.get("title"),
                                   "url": (base_url.rstrip("/") + "/" + news_relpath(ed)) if base_url else news_relpath(ed)}
                                  for n, ed in enumerate(editions, 1)]}
    jsonld_text = json.dumps(jsonld, ensure_ascii=False, indent=2).replace("</", "<\\/")
    total_pages = max(1, (len(editions) + NEWS_PAGE_SIZE - 1) // NEWS_PAGE_SIZE)
    archive_lis = _news_archive_lis(editions[:NEWS_PAGE_SIZE])
    return _news_head(title, desc, canonical, "", og_image) + f"""<a class="skip" href="#news">목록으로 바로 가기</a>
{_site_header(site, site_name, "", "news")}
<main class="wrap detail-wrap" id="news">
  <h2>{e(latest.get("title"))}</h2>
  <p class="tiny">그날의 주요 뉴스를 제목과 사실관계를 참고해 자체 요약했습니다. 탑10 전체를 5컷 웹툰 2장과 텍스트로 제공합니다. 원문은 출처 링크를 참조하세요.</p>
{_news_edition_body(latest, nsite)}
{_sponsored_block(CLUE_SERVE_NEWS)}
  <h2>지난 날짜 아카이브</h2>
  <p class="tiny">최근 날짜부터 내림차순, 페이지당 {NEWS_PAGE_SIZE}개 에디션입니다.</p>
  <ul class="related">{archive_lis}</ul>
  {_news_pagination(1, total_pages)}
  <h2>AI 에이전트용</h2>
  <div class="ai-box"><ul>
    <li><a href="news.json"><code>/news.json</code></a> — 날짜별 탑10 텍스트 요약 구조화 데이터 (에이전트는 이미지 대신 이 텍스트를 읽으세요)</li>
    <li>날짜별 상세 페이지 <code>/news/&lt;YYYY-MM-DD&gt;.html</code> — 웹툰 이미지와 탑10, 출처를 정리한 페이지</li>
    <li><a href="llms.txt"><code>/llms.txt</code></a> — 사이트 구조와 인용 규칙 안내</li>
  </ul></div>
</main>
<footer class="site"><div class="wrap">
  <p><strong>{e(site_name)}</strong> — {e(site.get("tagline"))}</p>
  <p>{e(nsite.get("disclaimer"))}</p>
  <p>{e(nsite.get("license"))}</p>
</div></footer>
<script type="application/ld+json">
{jsonld_text}
</script>
</body>
</html>
"""


def render_news_detail(ed, editions, base_url, site, nsite, site_name, now):
    e = esc
    detail = news_relpath(ed)
    canonical = (base_url.rstrip("/") + "/" + detail) if (base_url and detail) else ""
    title = f"{ed.get('title')} — 오늘의 뉴스 — {site_name}"
    desc = " · ".join(ed.get("top4", [])) or nsite.get("description", "")
    og_image = (base_url.rstrip("/") + "/" + ed.get("image", "")) if (base_url and ed.get("image")) else ""
    jsonld = {"@context": "https://schema.org", "@type": "Article",
              "headline": ed.get("title"), "description": desc,
              "datePublished": ed.get("generated_at") or ed.get("date"),
              "url": canonical or detail,
              "image": og_image or ed.get("image"),
              "author": {"@type": "Organization", "name": site_name},
              "publisher": {"@type": "Organization", "name": site_name},
              "articleBody": "\n".join(
                  f"{it.get('rank')}. {it.get('title')} — {it.get('summary')}"
                  for it in ed.get("items", []))}
    jsonld_text = json.dumps(jsonld, ensure_ascii=False, indent=2).replace("</", "<\\/")
    others = [o for o in editions if o is not ed]
    related_html = ""
    if others:
        lis = "".join(
            f'<li><a href="{e(o.get("date"))}.html">{e(o.get("title"))}</a></li>' for o in others)
        related_html = f'<h2>다른 날짜</h2><ul class="related">{lis}</ul>'
    return _news_head(title, desc, canonical, "../", og_image) + f"""{_site_header(site, site_name, "../", "news")}
<main class="wrap detail-wrap">
  <p class="crumb"><a href="../news.html">오늘의 뉴스</a> › {e(ed.get("date"))}</p>
  <article class="detail-card">
    <div class="card-top"><span class="b b-type">뉴스 웹툰</span><span class="b b-dday">{e(ed.get("date"))} ({e(weekday_ko(ed.get("date")))})</span></div>
    <h1>{e(ed.get("title"))}</h1>
{_news_edition_body(ed, nsite, "../")}
    <div class="card-links"><a class="btn" href="../news.html">오늘의 뉴스 목록</a></div>
    <p class="meta-line">생성 {fmt_date(ed.get('generated_at'), True) if ed.get('generated_at') else '미기재'} · 날짜 ID: <code>{e(ed.get('date'))}</code></p>
    <p class="tiny">{e(nsite.get('disclaimer'))}</p>
  </article>
{_sponsored_block(CLUE_SERVE_NEWS)}
  {related_html}
  <h2>AI 에이전트용</h2>
  <div class="ai-box"><p style="margin:0">이 날짜의 탑10 텍스트 요약은 <a href="../news.json"><code>/news.json</code></a>에서 date <code>{e(ed.get('date'))}</code>로 찾을 수 있습니다. 인용 규칙은 <a href="../llms.txt"><code>/llms.txt</code></a>를 보세요.</p></div>
</main>
<footer class="site"><div class="wrap">
  <p><strong>{e(site_name)}</strong> — {e(site.get("tagline"))}</p>
  <p>{e(nsite.get("disclaimer"))}</p>
</div></footer>
<script type="application/ld+json">
{jsonld_text}
</script>
</body>
</html>
"""


def build_news(base_url, site, site_name, now):
    """news.json이 있으면 news.html과 news/<date>.html을 만든다. 이미지 파일은 건드리지 않는다."""
    path = BASE_DIR / "news.json"
    if not path.exists():
        print("  news.json 없음 — 오늘의 뉴스 카테고리 건너뜀")
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        print(f"  경고: news.json을 읽지 못해 오늘의 뉴스 건너뜀: {exc}")
        return []
    editions = sorted(
        [ed for ed in data.get("editions", []) if news_relpath(ed)],
        key=lambda ed: str(ed.get("date")), reverse=True)
    if not editions:
        print("  news.json에 유효한 edition 없음 — 오늘의 뉴스 건너뜀")
        return []
    nsite = data.get("site", {})
    (BASE_DIR / "news.html").write_text(
        render_news_list(editions, nsite, base_url, site, site_name, now), encoding="utf-8")
    news_dir = BASE_DIR / "news"
    news_dir.mkdir(exist_ok=True)
    detail_paths = []
    image_paths = []
    for ed in editions:
        page = render_news_detail(ed, editions, base_url, site, nsite, site_name, now)
        (BASE_DIR / news_relpath(ed)).write_text(page, encoding="utf-8")
        detail_paths.append(news_relpath(ed))
        for im in _news_images(ed):
            img = im["src"]
            if (BASE_DIR / img).exists() and img not in image_paths:
                image_paths.append(img)
            elif not img.startswith("http"):
                print(f"  경고: 뉴스 이미지 파일 없음: {img}")
    keep = {pathlib.Path(p).name for p in detail_paths}
    for old in news_dir.glob("*.html"):
        if old.name not in keep:
            old.unlink()
            print(f"  옛 오늘의 뉴스 상세 삭제: news/{old.name}")
    # 아카이브 페이징: 1페이지는 news.html, 2페이지부터 news/page/<n>.html (날짜 내림차순, 10개/페이지)
    total_pages = max(1, (len(editions) + NEWS_PAGE_SIZE - 1) // NEWS_PAGE_SIZE)
    page_dir = news_dir / "page"
    page_paths = []
    if total_pages > 1:
        page_dir.mkdir(exist_ok=True)
        for page_no in range(2, total_pages + 1):
            chunk = editions[(page_no - 1) * NEWS_PAGE_SIZE: page_no * NEWS_PAGE_SIZE]
            page = render_news_archive_page(chunk, page_no, total_pages, nsite, base_url, site, site_name, now)
            (BASE_DIR / news_page_relpath(page_no)).write_text(page, encoding="utf-8")
            page_paths.append(news_page_relpath(page_no))
    if page_dir.exists():
        keep_pages = {pathlib.Path(p).name for p in page_paths}
        for old in page_dir.glob("*.html"):
            if old.name not in keep_pages:
                old.unlink()
                print(f"  옛 오늘의 뉴스 아카이브 삭제: news/page/{old.name}")
    print(f"  오늘의 뉴스 {len(editions)}판 (news.html + 상세 {len(detail_paths)}개, 아카이브 {total_pages}페이지, 이미지 {len(image_paths)}개)")
    return ["news.html", "news.json"] + detail_paths + page_paths + image_paths



# ---------------------------------------------------------------- 정부 혜택 (보조금24)
BENEFIT_EXTRA_CSS = """
.detail-wrap{max-width:820px}
.detail-card{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:22px}
.detail-card h1{font-size:1.35rem;line-height:1.35;margin:8px 0 4px}
.detail-card .facts>div{grid-template-columns:110px 1fr}
.related{padding-left:20px}
.related li{margin:6px 0}
.crumb{font-size:.88rem;color:var(--muted);margin:0 0 14px}
.sponsored-static{font-size:.78rem;color:var(--muted);border:1px dashed var(--line);border-radius:10px;padding:10px 12px;margin:16px 0}
.benefit-text p{margin:0 0 8px}
.benefit-text p:last-child{margin-bottom:0}
"""

CLUE_SERVE_BENEFITS = _clue_serve_url(
    "한국 정부 혜택 공공서비스 보조금24 지원금 신청 기한 정보", intent="research"
)


def benefit_relpath(b):
    bid = str(b.get("id") or "")
    if not _ID_RE.match(bid):
        return None
    return f"benefits/{bid}.html"


def _benefit_join(value):
    """'현금||현물' → '현금 · 현물'."""
    if not value:
        return ""
    return " · ".join(x.strip() for x in str(value).split("||") if x.strip())


def _benefit_views(b):
    try:
        return int(b.get("views") or 0)
    except (TypeError, ValueError):
        return 0


def _benefit_paras(text):
    if not text:
        return ""
    return "".join(f"<p>{esc(ln)}</p>" for ln in str(text).splitlines() if ln.strip())


def _benefit_date(value):
    v = str(value or "")
    if len(v) >= 8 and v[:8].isdigit():
        return f"{v[:4]}-{v[4:6]}-{v[6:8]}"
    return None


def render_benefit_card(b):
    e = esc
    detail = benefit_relpath(b)
    return f"""    <article class="card">
      <div class="card-top">
        <span class="b b-type">{e(b.get('field') or '기타')}</span>
        <span class="tiny">조회 {_benefit_views(b):,}</span>
      </div>
      <h3 class="card-title"><a href="{e(detail)}">{e(b.get('title'))}</a></h3>
      <p class="org">{e(b.get('organizer'))} · {e(_benefit_join(b.get('user_type')) or '대상 미기재')}</p>
      <p class="tiny">{e(b.get('purpose') or '')}</p>
      <div class="card-links">
        <a class="btn btn-primary" href="{e(detail)}">상세 보기</a>
      </div>
    </article>
"""


def render_benefit_row(b, idx):
    e = esc
    detail = benefit_relpath(b)
    deadline = " ".join((b.get("deadline_text") or "").split())
    if len(deadline) > 30:
        deadline = deadline[:30] + "…"
    return f"""        <tr data-field="{e(b.get('field') or '기타')}">
          <td class="t-title"><a href="{e(detail)}">{e(b.get('title'))}</a></td>
          <td>{e(b.get('organizer'))}</td>
          <td>{e(b.get('field'))}</td>
          <td>{e(deadline or '미기재')}</td>
          <td>{_benefit_views(b):,}</td>
        </tr>
"""


def render_benefits_list(benefits, bsite, base_url, site, site_name, now):
    e = esc
    canonical = (base_url.rstrip("/") + "/benefits.html") if base_url else ""
    title = f"정부 혜택 (보조금24) — {site_name}"
    desc = ("행정안전부 대한민국 공공서비스(혜택) 정보(보조금24)로 받은 정부·지자체·공공기관 혜택 "
            f"{len(benefits):,}건을 분야별로 정리한 목록. 수당·요금감면·바우처·장학금의 "
            "지원 대상·내용·신청 기한·문의처를 확인하세요.")
    field_counts = {}
    for b in benefits:
        f = b.get("field") or "기타"
        field_counts[f] = field_counts.get(f, 0) + 1
    fields = sorted(field_counts, key=lambda k: (-field_counts[k], k))
    chips = "".join(
        f'<button class="chip" type="button" data-filter="{e(f)}" aria-pressed="false">{e(f)} {field_counts[f]:,}</button>'
        for f in fields
    )
    top = benefits[:24]
    cards = "".join(render_benefit_card(b) for b in top)
    rows = "".join(render_benefit_row(b, i) for i, b in enumerate(benefits, start=1))
    jsonld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": title,
        "description": desc,
        "url": canonical or "benefits.html",
        "mainEntity": {
            "@type": "ItemList",
            "numberOfItems": len(top),
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": i,
                    "name": b.get("title"),
                    "url": (base_url.rstrip("/") + "/" + benefit_relpath(b))
                    if base_url and benefit_relpath(b) else benefit_relpath(b),
                }
                for i, b in enumerate(top, start=1)
            ],
        },
    }
    jsonld_text = json.dumps(jsonld, ensure_ascii=False, indent=2).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="clue-site-verification" content="{CLUE_VERIFY}">
<script async src="https://clue.ad/tag.js" data-site="{CLUE_SITE}" data-unit="{CLUE_UNIT}" data-lang="auto" data-max="2"></script>
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<meta name="robots" content="index,follow,max-image-preview:large">
<meta name="author" content="{e(site_name)}">
<link rel="canonical" href="{e(canonical)}">
<link rel="alternate" type="application/json" href="benefits.json" title="정부 혜택 데이터(JSON)">
<link rel="alternate" href="llms.txt" title="AI 에이전트용 안내">
<meta property="og:type" content="website">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{e(canonical)}">
<meta property="og:locale" content="ko_KR">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Ctext y='.9em' font-size='88'%3E%F0%9F%93%8B%3C/text%3E%3C/svg%3E">
<style>{_page_css()}
.sponsored-static{{font-size:.78rem;color:var(--muted);border:1px dashed var(--line);border-radius:10px;padding:10px 12px;margin:16px 0}}
</style>
</head>
<body>
<a class="skip" href="#benefits">목록으로 바로 가기</a>
{_site_header(site, site_name, "", "benefits")}

<main class="wrap" id="benefits">
  <h2>정부 혜택·공공서비스 {len(benefits):,}건</h2>
  <p class="tiny">행정안전부 「대한민국 공공서비스(혜택) 정보」(보조금24)에서 받은 정부·지자체·공공기관 혜택입니다. 기준 {fmt_date(bsite.get('data_verified_at'), True)} · 조회수 높은 순. 최종 조건은 원문(정부24)이 우선합니다.</p>

  <h2>많이 찾는 혜택 24</h2>
  <div class="grid">
{cards}  </div>

{_sponsored_block(CLUE_SERVE_BENEFITS)}

  <h2 id="all-benefits">전체 목록 (표)</h2>
  <div class="controls">
    <div class="wrap controls-inner">
      <label class="skip" for="q">검색</label>
      <input id="q" type="search" placeholder="혜택명·기관·분야로 검색 (예: 장려금, 청년, 남양주)" autocomplete="off">
      <div class="chips" role="group" aria-label="분야 필터">
        <button class="chip" type="button" data-filter="all" aria-pressed="true">전체</button>
        {chips}
      </div>
      <span class="count" id="count" aria-live="polite">전체 {len(benefits):,}건</span>
    </div>
  </div>
  <p class="tiny">스크립트를 실행하지 않는 크롤러·에이전트도 이 표와 <a href="benefits.json">benefits.json</a>에서 같은 내용을 읽을 수 있습니다.</p>
  <div class="table-wrap">
    <table id="benefit-table">
      <caption>{e(site_name)} — 정부 혜택·공공서비스 {len(benefits):,}건 (기준 {fmt_date(bsite.get('data_verified_at'), True)})</caption>
      <thead>
        <tr>
          <th scope="col">혜택명</th>
          <th scope="col">소관 기관</th>
          <th scope="col">분야</th>
          <th scope="col">신청 기한</th>
          <th scope="col">조회수</th>
        </tr>
      </thead>
      <tbody>
{rows}      </tbody>
    </table>
  </div>

  <h2>AI 에이전트용</h2>
  <div class="ai-box">
    <p style="margin:0">사람이 보는 화면과 같은 데이터를 기계가 바로 읽을 수 있는 형태로 함께 제공합니다.</p>
    <ul>
      <li><a href="benefits.json"><code>/benefits.json</code></a> — 정부 혜택 구조화 데이터(혜택명·분야·소관기관·지원대상·지원내용·신청방법·신청기한·문의처·원문 URL)</li>
      <li>정부 혜택 상세 페이지 <code>/benefits/&lt;id&gt;.html</code> — 혜택마다 대상·내용·신청 방법·원문 링크를 정리한 페이지</li>
      <li><a href="llms.txt"><code>/llms.txt</code></a> — 사이트 구조와 인용 규칙 안내</li>
    </ul>
    <p class="tiny">출처: {e(bsite.get('source'))}. {e(bsite.get('license'))}</p>
  </div>
</main>

<footer class="site">
  <div class="wrap">
    <p><strong>{e(site_name)}</strong> — {e(site.get("tagline"))}</p>
    <p>{e(site.get("disclaimer"))}</p>
    <p>{e(bsite.get("license"))}</p>
  </div>
</footer>

<script type="application/ld+json">
{jsonld_text}
</script>
<script>
(function () {{
  var q = document.getElementById('q');
  var chips = Array.prototype.slice.call(document.querySelectorAll('.chip'));
  var rows = Array.prototype.slice.call(document.querySelectorAll('#benefit-table tbody tr'));
  var count = document.getElementById('count');
  var filter = 'all';
  var timer = null;
  function apply() {{
    var needle = q.value.trim().toLowerCase();
    var shown = 0;
    rows.forEach(function (tr) {{
      var ok = (filter === 'all' || tr.getAttribute('data-field') === filter)
        && (!needle || tr.textContent.toLowerCase().indexOf(needle) !== -1);
      tr.hidden = !ok;
      if (ok) shown += 1;
    }});
    count.textContent = shown.toLocaleString() + '건 표시';
  }}
  chips.forEach(function (chip) {{
    chip.addEventListener('click', function () {{
      filter = chip.getAttribute('data-filter');
      chips.forEach(function (c) {{ c.setAttribute('aria-pressed', String(c === chip)); }});
      apply();
    }});
  }});
  q.addEventListener('input', function () {{
    if (timer) clearTimeout(timer);
    timer = setTimeout(apply, 200);
  }});
  apply();
}})();
</script>
</body>
</html>
"""


def render_benefit_detail(b, base_url, site, bsite, site_name, related):
    e = esc
    detail = benefit_relpath(b)
    canonical = (base_url.rstrip("/") + "/" + detail) if (base_url and detail) else ""
    field = b.get("field") or "기타"
    org = b.get("organizer") or ""
    user_type = _benefit_join(b.get("user_type"))
    support_type = _benefit_join(b.get("support_type"))
    deadline_text = " ".join((b.get("deadline_text") or "").split()) or "미기재"
    desc = " · ".join(p for p in [org, field, "신청기한 " + deadline_text[:60]] if p)
    title = f"{b.get('title')} — {site_name}"
    facts = [
        ("분야", e(field)),
        ("소관 기관", e(org) + (f" · {e(b.get('dept'))}" if b.get("dept") else "")),
        ("사용자 구분", e(user_type) if user_type else "미기재"),
        ("지원 유형", e(support_type) if support_type else "미기재"),
        ("신청 기한", e(deadline_text)),
    ]
    if b.get("recv_org"):
        facts.append(("접수 기관", e(b["recv_org"])))
    if b.get("contact"):
        facts.append(("문의", e(b["contact"])))
    facts.append(("조회수", f"{_benefit_views(b):,}"))
    upd = _benefit_date(b.get("updated"))
    if upd:
        facts.append(("수정일", e(upd)))
    facts_html = "".join(f"<div><dt>{e(k)}</dt><dd>{v}</dd></div>" for k, v in facts)

    def sec(heading, value):
        if not value:
            return ""
        return f'<h2>{heading}</h2><div class="benefit-text">{_benefit_paras(value)}</div>'

    sections = (
        sec("서비스 목적", b.get("purpose"))
        + sec("지원 대상", b.get("target"))
        + sec("선정 기준", b.get("criteria"))
        + sec("지원 내용", b.get("content"))
        + sec("신청 방법", b.get("how"))
    )
    links = []
    if b.get("detail_url"):
        links.append(
            f'<a class="btn btn-primary" href="{e(b["detail_url"])}" target="_blank" rel="noopener">정부24에서 확인·신청</a>'
        )
    links.append('<a class="btn" href="../benefits.html">정부 혜택 목록</a>')
    related_html = ""
    if related:
        items = "".join(
            f'<li><a href="{e(r["id"])}.html">{e(r.get("title"))}</a>'
            f' <span class="tiny">{e(r.get("organizer"))} · {e(r.get("field"))}</span></li>'
            for r in related
        )
        related_html = f'<h2>같은 분야의 다른 혜택</h2><ul class="related">{items}</ul>'
    jsonld = {
        "@context": "https://schema.org",
        "@type": "GovernmentService",
        "name": b.get("title"),
        "description": b.get("purpose") or desc,
        "url": canonical or detail,
        "provider": {"@type": "GovernmentOrganization", "name": org},
        "serviceType": field,
        "areaServed": "대한민국",
    }
    if b.get("detail_url"):
        jsonld["sameAs"] = b["detail_url"]
    jsonld_text = json.dumps(jsonld, ensure_ascii=False, indent=2).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="clue-site-verification" content="{CLUE_VERIFY}">
<script async src="https://clue.ad/tag.js" data-site="{CLUE_SITE}" data-unit="{CLUE_UNIT}" data-lang="auto" data-max="2"></script>
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<meta name="robots" content="index,follow,max-image-preview:large">
<meta name="author" content="{e(site_name)}">
<link rel="canonical" href="{e(canonical)}">
<link rel="alternate" type="application/json" href="../benefits.json" title="정부 혜택 데이터(JSON)">
<link rel="alternate" href="../llms.txt" title="AI 에이전트용 안내">
<meta property="og:type" content="article">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{e(canonical)}">
<meta property="og:locale" content="ko_KR">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Ctext y='.9em' font-size='88'%3E%F0%9F%93%8B%3C/text%3E%3C/svg%3E">
<link rel="stylesheet" href="../benefits.css">
</head>
<body>
{_site_header(site, site_name, "../", "benefits")}

<main class="wrap detail-wrap">
  <p class="crumb"><a href="../benefits.html">정부 혜택</a> › {e(field)} › {e(org)}</p>
  <article class="detail-card">
    <div class="card-top">
      <span class="b b-type">{e(field)}</span>
      <span class="tiny">조회 {_benefit_views(b):,}</span>
    </div>
    <h1>{e(b.get("title"))}</h1>
    <p class="org">{e(org)}</p>
    <dl class="facts">{facts_html}</dl>
    {sections}
    <div class="card-links">{''.join(links)}</div>
    <p class="meta-line">확인 {fmt_date(b.get('verified_at'), True) if b.get('verified_at') else '미기재'} · 출처: {e(b.get('source_name'))} · ID: <code>{e(b.get('id'))}</code></p>
    <p class="tiny">{e(bsite.get('license'))}</p>
  </article>

{_sponsored_block(CLUE_SERVE_BENEFITS)}

  {related_html}

  <h2>AI 에이전트용</h2>
  <div class="ai-box">
    <p style="margin:0">이 혜택의 구조화 데이터는 <a href="../benefits.json"><code>/benefits.json</code></a>에서 id <code>{e(b.get('id'))}</code>로 찾을 수 있습니다. 인용 규칙은 <a href="../llms.txt"><code>/llms.txt</code></a>를 보세요. 최종 조건은 항상 원문(정부24)이 우선합니다.</p>
  </div>
</main>

<footer class="site">
  <div class="wrap">
    <p><strong>{e(site_name)}</strong> — {e(site.get("tagline"))}</p>
    <p>{e(site.get("disclaimer"))}</p>
    <p>{e(bsite.get("license"))}</p>
  </div>
</footer>

<script type="application/ld+json">
{jsonld_text}
</script>
</body>
</html>
"""


def build_benefits(base_url, site, site_name, now):
    """benefits.json이 있으면 benefits.html, benefits/<id>.html, benefits.css를 만든다."""
    path = BASE_DIR / "benefits.json"
    if not path.exists():
        print("  benefits.json 없음 — 정부 혜택 카테고리 건너뜀")
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        print(f"  경고: benefits.json을 읽지 못해 정부 혜택 건너뜀: {exc}")
        return []
    benefits = [b for b in data.get("benefits", []) if benefit_relpath(b)]
    benefits.sort(key=lambda b: (-_benefit_views(b), str(b.get("title") or "")))
    bsite = data.get("site", {})

    (BASE_DIR / "benefits.css").write_text(_page_css() + BENEFIT_EXTRA_CSS, encoding="utf-8")
    (BASE_DIR / "benefits.html").write_text(
        render_benefits_list(benefits, bsite, base_url, site, site_name, now), encoding="utf-8"
    )
    benefits_dir = BASE_DIR / "benefits"
    benefits_dir.mkdir(exist_ok=True)
    by_field = {}
    for b in benefits:
        by_field.setdefault(b.get("field") or "기타", []).append(b)
    detail_paths = []
    for b in benefits:
        same = by_field.get(b.get("field") or "기타", [])
        related = [r for r in same if r is not b][:4]
        page = render_benefit_detail(b, base_url, site, bsite, site_name, related)
        (BASE_DIR / benefit_relpath(b)).write_text(page, encoding="utf-8")
        detail_paths.append(benefit_relpath(b))
    keep = {pathlib.Path(p).name for p in detail_paths}
    for old in benefits_dir.glob("*.html"):
        if old.name not in keep:
            old.unlink()
            print(f"  옛 정부 혜택 상세 삭제: benefits/{old.name}")
    print(f"  정부 혜택 {len(benefits)}건 (benefits.html + 상세 {len(detail_paths)}개)")
    return ["benefits.html", "benefits.json"] + detail_paths


def build(base_url, site_name_override=None):
    data = json.loads((BASE_DIR / "events.json").read_text(encoding="utf-8"))
    site = data["site"]
    now = kst_now()

    site_name = site_name_override or site["name"]
    events = data["events"]
    for ev in events:
        ev["_status"] = resolve_status(ev, now)

    # 진행 중은 마감 임박순, 지난 이벤트는 최근 마감순으로 뒤에
    def sort_key(e):
        dl = parse_iso(e.get("deadline"))
        ts = dl.timestamp() if dl else 4_102_444_800  # 2100-01-01
        return (0, ts) if e["_status"] == "open" else (1, -ts)

    events.sort(key=sort_key)
    statuses = [ev["_status"] for ev in events]

    cards = "".join(
        render_card(ev, ev["_status"], dday_value(ev.get("deadline"), now), i)
        for i, ev in enumerate(events, start=1)
    )
    rows = "".join(
        render_row(ev, ev["_status"], dday_value(ev.get("deadline"), now), i)
        for i, ev in enumerate(events, start=1)
    )
    open_count = sum(1 for s in statuses if s == "open")
    canonical = (base_url.rstrip("/") + "/") if base_url else ""

    page = (
        PAGE.replace("__CARDS__", cards)
        .replace("__ROWS__", rows)
        .replace("__JSONLD__", render_jsonld(events, statuses, base_url, site_name))
        .replace("__SITE_NAME__", esc(site_name))
        .replace("__TAGLINE__", esc(site["tagline"]))
        .replace("__TITLE__", esc(f"{site_name} — 공공기관 설문·퀴즈·투표 이벤트와 IT·소프트웨어 지원사업 목록"))
        .replace("__DESC__", esc(site["description"]))
        .replace("__CANONICAL__", esc(canonical))
        .replace("__BASE_URL__", esc(base_url.rstrip("/") if base_url else "https://내-도메인"))
        .replace("__COUNT__", str(len(events)))
        .replace("__OPEN_COUNT__", str(open_count))
        .replace("__DATA_DATE__", fmt_date(site.get("data_verified_at"), True))
        .replace("__GENERATED_AT__", fmt_date(site.get("generated_at"), True))
        .replace("__DISCLAIMER__", esc(site.get("disclaimer")))
        .replace("__LICENSE__", esc(site.get("license")))
    )
    (BASE_DIR / "index.html").write_text(page, encoding="utf-8")

    # 이벤트별 상세 페이지 (events/<id>.html) — 삭제된 이벤트의 옛 파일은 정리
    events_dir = BASE_DIR / "events"
    events_dir.mkdir(exist_ok=True)
    detail_paths = []
    for ev in events:
        detail = detail_relpath(ev)
        if not detail:
            print(f"  경고: id가 안전하지 않아 상세 페이지 생략: {ev.get('id')!r}")
            continue
        related = [
            r
            for r in events
            if r is not ev and detail_relpath(r) and r["_status"] == "open"
        ][:4]
        if len(related) < 4:
            related += [
                r
                for r in events
                if r is not ev and detail_relpath(r) and r not in related
            ][: 4 - len(related)]
        detail_page = render_detail(
            ev,
            ev["_status"],
            dday_value(ev.get("deadline"), now),
            base_url,
            site,
            site_name,
            related,
        )
        (BASE_DIR / detail).write_text(detail_page, encoding="utf-8")
        detail_paths.append(detail)
    keep = {pathlib.Path(p).name for p in detail_paths}
    for old in events_dir.glob("*.html"):
        if old.name not in keep:
            old.unlink()
            print(f"  옛 상세 페이지 삭제: events/{old.name}")

    robots = """# 설문·이벤트 허브 — 크롤러 정책
# 사람과 AI 에이전트 모두의 접근을 환영합니다. 전체 목록은 /events.json 에 있습니다.

User-agent: *
Allow: /

# AI 크롤러·에이전트 명시 허용
User-agent: GPTBot
Allow: /

User-agent: ChatGPT-User
Allow: /

User-agent: OAI-SearchBot
Allow: /

User-agent: ClaudeBot
Allow: /

User-agent: Claude-Web
Allow: /

User-agent: anthropic-ai
Allow: /

User-agent: PerplexityBot
Allow: /

User-agent: Google-Extended
Allow: /

User-agent: Applebot
Allow: /

User-agent: Applebot-Extended
Allow: /

User-agent: Yeti
Allow: /

User-agent: Bytespider
Allow: /

User-agent: CCBot
Allow: /

User-agent: cohere-ai
Allow: /

User-agent: Amazonbot
Allow: /

User-agent: meta-externalagent
Allow: /
"""
    if base_url:
        robots += f"\nSitemap: {base_url.rstrip('/')}/sitemap.xml\n"
    (BASE_DIR / "robots.txt").write_text(robots, encoding="utf-8")

    grant_paths = build_grants(base_url, site, site_name, now)
    local_paths = build_local(base_url, site, site_name, now)
    news_paths = build_news(base_url, site, site_name, now)
    benefit_paths = build_benefits(base_url, site, site_name, now)

    if base_url:
        urls = []
        for loc in ["", "events.json"] + detail_paths + grant_paths + local_paths + news_paths + benefit_paths:
            urls.append(f"  <url><loc>{base_url.rstrip('/')}/{loc}</loc></url>")
        sitemap = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            + "\n".join(urls)
            + "\n</urlset>\n"
        )
        (BASE_DIR / "sitemap.xml").write_text(sitemap, encoding="utf-8")

    print(f"빌드 완료: 이벤트 {len(events)}건 (진행 중 {open_count}건)")
    print(f"  index.html  {len(page):,} bytes")
    print(f"  상세 페이지  {len(detail_paths)}개 (events/*.html)")
    print(f"  robots.txt  {'sitemap 포함' if base_url else '도메인 미지정 — Sitemap 줄 생략'}")
    if base_url:
        print("  sitemap.xml 생성")
    else:
        print("  sitemap.xml 생략 (--base-url 을 주면 생성)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="설문·이벤트 허브 정적 페이지 빌드")
    ap.add_argument("--base-url", default="", help="사이트가 올라갈 주소 (예: https://survey.example.kr)")
    ap.add_argument("--site-name", default="", help="사이트 이름 바꾸기")
    args = ap.parse_args()
    build(args.base_url, args.site_name or None)
