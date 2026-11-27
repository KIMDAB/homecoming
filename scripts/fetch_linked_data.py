"""
KSPO 연계 데이터 (입출차·공연·날씨) 전체 수집
출력: data/processed/linked_data.json
     data/processed/concert_days.json  (공연 있는 날짜 목록)
"""
import json, os, ssl, time, urllib.parse, urllib.request, urllib.error
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

KEY = os.environ["KSPO_LINKED_KEY"]
URL = "https://api.kcisa.kr/openapi/API_CPM_009/request"
OUT_DIR = Path("data/processed")
OUT_DIR.mkdir(exist_ok=True)

ROWS_PER_PAGE = 100
SLEEP_SEC = 3.0   # 429 방지용 호출 간격

def fetch_page(page):
    params = urllib.parse.urlencode({
        "serviceKey": KEY,
        "numOfRows": str(ROWS_PER_PAGE),
        "pageNo": str(page),
    })
    req = urllib.request.Request(
        f"{URL}?{params}",
        headers={"Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15, context=ssl.create_default_context()) as r:
        return json.loads(r.read().decode())

# ── 1. 총 건수 확인 ──────────────────────────────────────────────
print("▶ 총 건수 확인 중...")
first = fetch_page(1)
total = int(first["response"]["body"]["totalCount"])
pages = (total + ROWS_PER_PAGE - 1) // ROWS_PER_PAGE
print(f"  총 {total}건 / {pages}페이지")

# ── 2. 전체 데이터 수집 ──────────────────────────────────────────
all_items = first["response"]["body"]["items"]["item"]
print(f"  페이지 1/{pages} 완료")

for page in range(2, pages + 1):
    time.sleep(SLEEP_SEC)
    try:
        d = fetch_page(page)
        items = d["response"]["body"]["items"]["item"]
        all_items.extend(items)
        if page % 10 == 0:
            print(f"  페이지 {page}/{pages} 완료 ({len(all_items)}건)")
    except urllib.error.HTTPError as e:
        print(f"  ❌ 페이지 {page} 오류: HTTP {e.code}, 2초 대기 후 재시도")
        time.sleep(2)
        try:
            d = fetch_page(page)
            all_items.extend(d["response"]["body"]["items"]["item"])
        except Exception as e2:
            print(f"  재시도 실패: {e2}, 건너뜀")

print(f"\n  수집 완료: {len(all_items)}건")

# ── 3. 공연 있는 행 추출 ─────────────────────────────────────────
concert_items = [
    x for x in all_items
    if "관람객수:0" not in x.get("TITLE", "")
    and x.get("TITLE", "").strip() not in ("", "공연명:,공연관람객수:0")
]

# 날짜별로 묶기
from collections import defaultdict
by_date = defaultdict(list)
for item in concert_items:
    date = item["ISSUED_DATE"][:10]
    # TITLE 파싱: "공연명:XXX\n,공연관람객수:NNN"
    title_raw = item["TITLE"].replace("\n", "").strip()
    name = ""
    audience = 0
    for part in title_raw.split(","):
        part = part.strip()
        if part.startswith("공연명:"):
            name = part[4:].strip()
        elif part.startswith("공연관람객수:"):
            try:
                audience = int(part[7:].strip())
            except ValueError:
                pass
    by_date[date].append({
        "hour": item["ISSUED_DATE"][11:16],
        "concert_name": name,
        "audience": audience,
    })

# 날짜별 대표 행 (첫 번째 공연 시작 시간)
concert_days = []
for date in sorted(by_date.keys()):
    rows = sorted(by_date[date], key=lambda x: x["hour"])
    start_hour = rows[0]["hour"]
    name = rows[0]["concert_name"]
    audience = rows[0]["audience"]
    concert_days.append({
        "date": date,
        "concert_name": name,
        "start_hour": start_hour,
        "audience": audience,
        "hours_active": [r["hour"] for r in rows],
    })

# ── 4. 저장 ──────────────────────────────────────────────────────
raw_path = OUT_DIR / "linked_data_raw.json"
with open(raw_path, "w", encoding="utf-8") as f:
    json.dump(all_items, f, ensure_ascii=False, indent=2)

concert_path = OUT_DIR / "concert_days.json"
with open(concert_path, "w", encoding="utf-8") as f:
    json.dump(concert_days, f, ensure_ascii=False, indent=2)

print(f"\n✅ 저장 완료")
print(f"   전체 데이터: {raw_path} ({len(all_items)}건)")
print(f"   공연일 목록: {concert_path} ({len(concert_days)}일)")
print()
print("공연일 목록:")
for c in concert_days:
    print(f"  {c['date']}  {c['start_hour']}  {c['concert_name'][:30]:<30}  관람객 {c['audience']:,}명")
