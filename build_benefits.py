#!/usr/bin/env python3
"""benefits.json으로 정부 혜택 목록·상세 페이지를 재생성합니다.

`build.py`는 혜택 파일(benefits.html·benefits/<id>.html·benefits.css)을
다른 에이전트 소유로 보고 읽기만 하므로, 주간 갱신 때 이 스크립트를
`build.py` 뒤에 실행해 목록·상세·benefits.css를 데이터와 맞춥니다.
(2026-12-20 커밋 646974f의 build_benefits를 떼어 낸 것)

사용법:
    python3 build_benefits.py --base-url https://hub.limitup.co.kr
"""

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build as hubbuild  # noqa: E402

globals().update({k: v for k, v in vars(hubbuild).items() if not k.startswith("__")})

_orig_site_header = hubbuild._site_header


def _site_header(site, site_name, prefix, current):
    html = _orig_site_header(site, site_name, prefix, current)
    if current == "benefits":
        html = html.replace(
            f'<a href="{prefix}benefits.html">정부 혜택</a>',
            f'<a href="{prefix}benefits.html" aria-current="page">정부 혜택</a>',
        )
    return html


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


def main():
    ap = argparse.ArgumentParser(description="정부 혜택(보조금24) 목록·상세 페이지 재생성")
    ap.add_argument("--base-url", default="", help="사이트 주소 (예: https://hub.limitup.co.kr)")
    args = ap.parse_args()
    data = json.loads((BASE_DIR / "events.json").read_text(encoding="utf-8"))
    site = data["site"]
    site_name = site["name"]
    now = kst_now()
    paths = build_benefits(args.base_url, site, site_name, now)
    return 0 if paths else 1


if __name__ == "__main__":
    raise SystemExit(main())
