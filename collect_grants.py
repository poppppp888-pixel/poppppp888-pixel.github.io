#!/usr/bin/env python3
"""기업마당·K-Startup 지원사업 공고를 수집해 grants.json을 만듭니다.

공공데이터포털 API 키는 Muse 보안 저장소에만 있으며, 이 스크립트는
커스텀 커넥터 헬퍼(fetch_grants.py)를 호출해 데이터를 받습니다.
키를 파일·인자·환경변수에 넣지 마세요.

사용법:
    python3 collect_grants.py            # grants.json 생성
    python3 collect_grants.py --dry-run  # 통계만 출력

필터: IT·소프트웨어·스마트공장·인공지능·디지털·ICT·정보시스템·데이터·
클라우드·자동화 니치, 마감 45일 이내(예산 소진시까지 포함, 뒤로 정렬),
최대 60건. 기업마당 데이터는 공공누리 제3유형(출처표시·변경금지)이라
개요 원문 문구는 HTML 태그만 제거하고 그대로 보존합니다.
"""

import argparse
import datetime as dt
import html
import json
import pathlib
import re
import subprocess
import sys

BASE_DIR = pathlib.Path(__file__).resolve().parent
KST = dt.timezone(dt.timedelta(hours=9))
HELPER = (
    pathlib.Path.home()
    / "workspace/custom-connectors/custom.data-go-kr/bin/fetch_grants.py"
)

MAX_GRANTS = 60
WINDOW_DAYS = 45

KEYWORDS_KO = [
    "소프트웨어", "스마트공장", "인공지능", "디지털", "정보시스템",
    "정보통신", "데이터", "클라우드", "자동화", "시스템구축", "시스템 구축",
    "플랫폼", "사물인터넷", "블록체인", "메타버스", "로봇", "반도체",
    "기술개발", "연구개발", "스마트시티", "스마트팜", "디지털전환",
]
# 영문 약어는 단어 경계로만 매칭해 부분문자열 오탐(예: China 안의 AI)을 막는다
KEYWORDS_EN = ["AI", "ICT", "SW", "IT", "IoT", "R&D", "DX", "AX"]
_EN_RE = {
    kw: re.compile(r"(?<![A-Za-z])" + re.escape(kw) + r"(?![A-Za-z])")
    for kw in KEYWORDS_EN
}

EXCLUDE_WORDS = [
    "전시회", "박람회", "포상", "표창", "유공", "상담회", "컨퍼런스",
    "포럼", "축제", "설명회", "세미나", "워크숍", "간담회", "홍보마케팅",
    "수출상담", "전시", "참관", "데모데이",
]

REGIONS = [
    "서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기",
    "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주", "전국",
]


def fetch(source, page, per_page):
    cmd = [sys.executable, str(HELPER), source,
           "--page", str(page), "--per-page", str(per_page)]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise SystemExit(f"{source} 수집 실패: {out.stderr.strip()[:500]}")
    return json.loads(out.stdout)


def strip_html(text):
    if not text:
        return ""
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</p\s*>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    lines = [ln.strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def matched_keywords(text):
    hits = [kw for kw in KEYWORDS_KO if kw in text]
    hits += [kw for kw, rx in _EN_RE.items() if rx.search(text)]
    return hits


def is_excluded(title):
    return any(w in title for w in EXCLUDE_WORDS)


def parse_deadline(period_text):
    """신청기간 문자열에서 마지막 날짜를 마감일로. 없으면 None."""
    dates = re.findall(r"(20\d\d)[.\-/](\d{1,2})[.\-/](\d{1,2})", period_text or "")
    if not dates:
        return None
    y, m, d = dates[-1]
    try:
        return dt.date(int(y), int(m), int(d))
    except ValueError:
        return None


def region_of(title, hashtags):
    # 해시태그의 지역명은 기관 소재지인 경우가 많아 제목의 [지역] 표기만 신뢰한다
    m = re.match(r"\[([^\]]+)\]", title or "")
    return m.group(1) if m else "전국"


def collect_bizinfo(today, verified_at):
    items, page, per_page, total = [], 1, 200, None
    while total is None or len(items) < total:
        data = fetch("bizinfo", page, per_page)
        body = data["response"]["body"]
        total = body.get("totalCount") or 0
        batch = (body.get("items") or {}).get("item") or []
        if isinstance(batch, dict):
            batch = [batch]
        if not batch:
            break
        items.extend(batch)
        page += 1
        if page > 20:
            break

    grants, filtered = [], 0
    for it in items:
        title = (it.get("pblancNm") or "").strip()
        hashtags = it.get("hashtags") or ""
        if is_excluded(title):
            continue
        hits = matched_keywords(title + " " + hashtags)
        # 플랫폼 단독 매칭은 니치와 무관한 공고가 많아 제외한다
        if not hits or set(hits) <= {"플랫폼"}:
            continue
        period = (it.get("reqstBeginEndDe") or "").strip()
        deadline = parse_deadline(period)
        if deadline and not (today <= deadline <= today + dt.timedelta(days=WINDOW_DAYS)):
            continue
        filtered += 1
        num = re.sub(r"\D", "", it.get("pblancId") or "").lstrip("0")
        grants.append({
            "id": f"bizinfo-{num}",
            "title": title,
            "organizer": it.get("jrsdInsttNm"),
            "agency": it.get("excInsttNm"),
            "category": it.get("pldirSportRealmLclasCodeNm"),
            "region": region_of(title, hashtags),
            "target": it.get("trgetNm"),
            "period_text": period,
            "deadline": deadline.isoformat() if deadline else None,
            "summary": strip_html(it.get("bsnsSumryCn")),
            "apply_method": strip_html(it.get("reqstMthPapersCn")),
            "apply_url": it.get("rceptEngnHmpgUrl"),
            "notice_url": it.get("pblancUrl"),
            "hashtags": [h for h in hashtags.split(",") if h],
            "keywords": hits,
            "source_name": "기업마당(중소벤처기업부) 지원사업 공고",
            "verified_at": verified_at,
        })
    return total, filtered, grants


def collect_kstartup(today, verified_at):
    items, page, per_page = [], 1, 200
    # 전체 이력이 수만 건이라 최근 1,000건만 보고 모집중·마감 임박으로 거른다
    while page <= 5:
        data = fetch("kstartup", page, per_page)
        batch = data.get("data") or []
        if not batch:
            break
        items.extend(batch)
        page += 1

    grants, filtered = [], 0
    for it in items:
        if it.get("rcrt_prgs_yn") != "Y":
            continue
        title = (it.get("biz_pbanc_nm") or "").strip()
        if is_excluded(title):
            continue
        hits = matched_keywords(title + " " + (it.get("supt_biz_clsfc") or ""))
        if not hits:
            continue
        end = it.get("pbanc_rcpt_end_dt") or ""
        deadline = None
        if len(end) == 8 and end.isdigit():
            deadline = dt.date(int(end[:4]), int(end[4:6]), int(end[6:]))
        if deadline and not (today <= deadline <= today + dt.timedelta(days=WINDOW_DAYS)):
            continue
        filtered += 1
        begin = it.get("pbanc_rcpt_bgng_dt") or ""
        period = ""
        if len(begin) == 8 and len(end) == 8:
            period = (f"{begin[:4]}-{begin[4:6]}-{begin[6:]} ~ "
                      f"{end[:4]}-{end[4:6]}-{end[6:]}")
        summary = strip_html(it.get("pbanc_ctnt"))
        support = strip_html(it.get("support_ctnt"))
        if support:
            summary = (summary + "\n" + support).strip()
        grants.append({
            "id": f"kstartup-{it.get('pbanc_sn')}",
            "title": title,
            "organizer": it.get("pbanc_ntrp_nm"),
            "agency": it.get("sprv_inst"),
            "category": it.get("supt_biz_clsfc"),
            "region": it.get("supt_regin") or "전국",
            "target": it.get("aply_trgt"),
            "period_text": period,
            "deadline": deadline.isoformat() if deadline else None,
            "summary": summary,
            "apply_method": None,
            "apply_url": it.get("aply_mthd_onli_rcpt_istc") or it.get("biz_aply_url"),
            "notice_url": it.get("detl_pg_url"),
            "hashtags": [],
            "keywords": hits,
            "source_name": "K-Startup(창업진흥원) 사업공고",
            "verified_at": verified_at,
        })
    return len(items), filtered, grants


def main():
    ap = argparse.ArgumentParser(description="지원사업 공고 수집 → grants.json")
    ap.add_argument("--dry-run", action="store_true", help="파일을 쓰지 않고 통계만 출력")
    args = ap.parse_args()

    now = dt.datetime.now(KST)
    today = now.date()
    verified_at = now.isoformat(timespec="seconds")

    biz_total, biz_filtered, biz = collect_bizinfo(today, verified_at)
    ks_total, ks_filtered, ks = collect_kstartup(today, verified_at)

    # 제목 기준 중복 제거 후 마감 임박순(마감일 없는 건은 뒤로)
    seen, merged = set(), []
    for g in biz + ks:
        key = re.sub(r"\s+", "", g["title"])
        if key in seen:
            continue
        seen.add(key)
        merged.append(g)
    merged.sort(key=lambda g: (g["deadline"] is None, g["deadline"] or "9999-12-31"))
    published = merged[:MAX_GRANTS]

    print(f"기업마당 전체 {biz_total}건 → 니치·기간 필터 {biz_filtered}건")
    print(f"K-Startup 최근 {ks_total}건 → 모집중·니치·기간 필터 {ks_filtered}건")
    print(f"중복 제거 후 {len(merged)}건 → 게시 {len(published)}건 (상한 {MAX_GRANTS})")
    for g in published[:5]:
        print(f"  {g['deadline'] or '예산 소진시까지'} | {g['title'][:70]}")

    if args.dry_run:
        return

    payload = {
        "site": {
            "name": "지원사업 허브 (IT·소프트웨어 니치)",
            "generated_at": verified_at,
            "data_verified_at": verified_at,
            "grant_count": len(published),
            "source": "공공데이터포털 OpenAPI — 중소벤처기업부 기업마당 지원사업 공고 조회(15157820), 창업진흥원 K-Startup 조회(15125364)",
            "license": "기업마당 데이터: 공공누리 제3유형(출처표시·변경금지). 개요 원문 문구는 수정하지 않고 HTML 태그만 제거했으며, 출처와 원문 공지 링크를 함께 표시합니다.",
            "filter": f"IT·소프트웨어·스마트공장·인공지능·디지털·ICT 등 니치 키워드, 마감 {WINDOW_DAYS}일 이내 또는 예산 소진시까지, 전시회·박람회·포상 등 제외, 최대 {MAX_GRANTS}건",
        },
        "grants": published,
    }
    out = BASE_DIR / "grants.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    print(f"grants.json 생성: {out} ({out.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
