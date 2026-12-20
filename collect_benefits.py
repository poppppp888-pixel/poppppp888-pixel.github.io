#!/usr/bin/env python3
"""행정안전부 '대한민국 공공서비스(혜택) 정보'(보조금24) OpenAPI를 받아 benefits.json을 만듭니다.

data.go.kr 활용신청(15113968)으로 받은 인증키를 환경변수 DATA_GO_KR_KEY에서 읽습니다.
키를 파일·인자·로그에 남기지 마세요.

사용법:
    python3 collect_benefits.py            # benefits.json 생성
    python3 collect_benefits.py --dry-run  # 통계만 출력
"""

import argparse
import datetime as dt
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE_DIR = pathlib.Path(__file__).resolve().parent
KST = dt.timezone(dt.timedelta(hours=9))
API = "https://api.odcloud.kr/api/gov24/v3/serviceList"
PER_PAGE = 1000
SLEEP_BETWEEN = 0.3

# 응답 필드는 버전에 따라 조금씩 달라 앞에서부터 먼저 발견되는 키를 쓴다
ID_KEYS = ("서비스ID", "SVC_ID", "svcId", "serviceId")
FIELD_KEYS = {
    "title": ("서비스명",),
    "purpose": ("서비스목적요약", "서비스목적"),
    "field": ("서비스분야",),
    "user_type": ("사용자구분",),
    "organizer": ("소관기관명",),
    "org_type": ("소관기관유형",),
    "org_code": ("소관기관코드",),
    "dept": ("부서명",),
    "target": ("지원대상",),
    "criteria": ("선정기준",),
    "content": ("지원내용",),
    "support_type": ("지원유형",),
    "how": ("신청방법",),
    "deadline_text": ("신청기한",),
    "deadline_type": ("신청기한유형",),
    "recv_org": ("접수기관명", "접수기관"),
    "contact": ("문의처전화번호", "전화문의"),
    "apply_url": ("온라인신청사이트URL",),
    "detail_url": ("상세조회URL",),
    "docs": ("구비서류",),
    "registered": ("등록일시",),
    "updated": ("수정일시",),
    "views": ("조회수",),
}


def pick(rec, keys):
    for k in keys:
        v = rec.get(k)
        if v is not None and str(v).strip() != "":
            return v
    return None


def clean_text(value):
    if value is None:
        return None
    text = str(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    return text or None


def build_url(page, key):
    # data.go.kr 인증키는 보통 'Encoding' 키(이미 %로 인코딩됨) → 그대로 붙인다.
    # '%'가 없는 'Decoding' 키라면 한 번 인코딩한다.
    sk = key if "%" in key else urllib.parse.quote(key, safe="")
    return (
        f"{API}?page={page}&perPage={PER_PAGE}&returnType=JSON&serviceKey={sk}"
    )


def fetch_page(page, key):
    url = build_url(page, key)
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    last_exc = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            break
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            last_exc = exc
            time.sleep(1.5 * (attempt + 1))
    else:
        raise SystemExit(f"serviceList {page}쪽 요청 실패: {last_exc}")

    if "data" not in payload or payload.get("totalCount") is None:
        # 인증 오류 등은 {"code": ..., "msg": ...} 형태로 온다 — 메시지만 보여 준다
        msg = payload.get("msg") or payload.get("message") or str(payload)[:300]
        code = payload.get("code", "?")
        raise SystemExit(
            f"serviceList 응답에 data/totalCount 없음 (code={code}): {msg}\n"
            "  → data.go.kr에서 이 API(15113968) 활용신청이 됐는지, 인증키가 맞는지 확인"
        )
    return payload


def to_benefit(rec, verified_at):
    sid = pick(rec, ID_KEYS)
    title = pick(rec, FIELD_KEYS["title"])
    if not sid or not title:
        return None
    sid = str(sid).strip()
    safe = "".join(c for c in sid.lower() if c.isalnum() or c in "-_")
    if not safe:
        return None
    views = pick(rec, FIELD_KEYS["views"])
    try:
        views = int(views) if views is not None else None
    except (TypeError, ValueError):
        views = None
    item = {
        "id": f"gov24-{safe}",
        "service_id": sid,
        "title": clean_text(title),
        "purpose": clean_text(pick(rec, FIELD_KEYS["purpose"])),
        "field": clean_text(pick(rec, FIELD_KEYS["field"])),
        "user_type": clean_text(pick(rec, FIELD_KEYS["user_type"])),
        "organizer": clean_text(pick(rec, FIELD_KEYS["organizer"])),
        "org_type": clean_text(pick(rec, FIELD_KEYS["org_type"])),
        "org_code": clean_text(pick(rec, FIELD_KEYS["org_code"])),
        "dept": clean_text(pick(rec, FIELD_KEYS["dept"])),
        "target": clean_text(pick(rec, FIELD_KEYS["target"])),
        "criteria": clean_text(pick(rec, FIELD_KEYS["criteria"])),
        "content": clean_text(pick(rec, FIELD_KEYS["content"])),
        "support_type": clean_text(pick(rec, FIELD_KEYS["support_type"])),
        "how": clean_text(pick(rec, FIELD_KEYS["how"])),
        "deadline_text": clean_text(pick(rec, FIELD_KEYS["deadline_text"])),
        "deadline_type": clean_text(pick(rec, FIELD_KEYS["deadline_type"])),
        "recv_org": clean_text(pick(rec, FIELD_KEYS["recv_org"])),
        "contact": clean_text(pick(rec, FIELD_KEYS["contact"])),
        "docs": clean_text(pick(rec, FIELD_KEYS["docs"])),
        "apply_url": clean_text(pick(rec, FIELD_KEYS["apply_url"])),
        "detail_url": clean_text(pick(rec, FIELD_KEYS["detail_url"])),
        "views": views,
        "registered": clean_text(pick(rec, FIELD_KEYS["registered"])),
        "updated": clean_text(pick(rec, FIELD_KEYS["updated"])),
        "source_name": "행정안전부 대한민국 공공서비스(혜택) 정보(보조금24)",
        "verified_at": verified_at,
    }
    return item


def collect(key, verified_at):
    rows, page, total = [], 1, None
    while True:
        payload = fetch_page(page, key)
        batch = payload.get("data") or []
        if total is None:
            total = int(payload.get("totalCount") or 0)
        rows.extend(batch)
        print(f"  {page}쪽: {len(batch)}건 (누적 {len(rows)}/{total})", file=sys.stderr)
        if not batch or len(rows) >= total or page >= 50:
            break
        page += 1
        time.sleep(SLEEP_BETWEEN)

    benefits, seen, skipped = [], set(), 0
    for rec in rows:
        item = to_benefit(rec, verified_at)
        if not item or item["id"] in seen:
            skipped += 1
            continue
        seen.add(item["id"])
        benefits.append(item)
    return total, benefits, skipped


def main():
    ap = argparse.ArgumentParser(description="보조금24 공공서비스(혜택) 정보 수집")
    ap.add_argument("--dry-run", action="store_true", help="통계만 출력")
    ap.add_argument("--out", default=str(BASE_DIR / "benefits.json"))
    args = ap.parse_args()

    key = os.environ.get("DATA_GO_KR_KEY", "").strip()
    if not key:
        raise SystemExit(
            "환경변수 DATA_GO_KR_KEY가 비어 있습니다. "
            "data.go.kr 인증키를 볼트에 DATA_GO_KR_KEY로 저장한 뒤 실행하세요."
        )

    now = dt.datetime.now(KST)
    verified_at = now.isoformat(timespec="seconds")
    total, benefits, skipped = collect(key, verified_at)

    from collections import Counter

    fields = Counter(b.get("field") or "미분류" for b in benefits)
    users = Counter(b.get("user_type") or "미분류" for b in benefits)

    print(f"전체 {total}건 → 정리 {len(benefits)}건 (건너뜀 {skipped})")
    print("  서비스분야:", ", ".join(f"{k} {v}" for k, v in fields.most_common(12)))
    print("  사용자구분:", ", ".join(f"{k} {v}" for k, v in users.most_common(8)))

    if args.dry_run:
        return

    data = {
        "site": {
            "name": "정부 혜택 허브 (보조금24)",
            "generated_at": verified_at,
            "data_verified_at": verified_at,
            "benefit_count": len(benefits),
            "source": "공공데이터포털 OpenAPI — 행정안전부 대한민국 공공서비스(혜택) 정보(15113968)",
            "license": "이용허락범위 제한 없음. 원문은 정부24(보조금24)가 안내하는 내용 그대로이며, 최종 조건은 원문과 접수기관 안내가 우선합니다.",
            "disclaimer": "지원 대상·기간·금액은 기관 사정으로 바뀔 수 있습니다. 신청 전 원문(정부24·접수기관)에서 최종 조건을 확인하세요.",
        },
        "benefits": benefits,
    }
    pathlib.Path(args.out).write_text(
        json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(f"저장: {args.out} ({len(benefits)}건)")


if __name__ == "__main__":
    main()
