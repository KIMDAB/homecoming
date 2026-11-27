"""API 연결 확인 스크립트"""
import json
import os
import ssl
import urllib.parse
import urllib.request
import urllib.error
from dotenv import load_dotenv

load_dotenv()

KSPO_CONCERT_KEY = os.environ["KSPO_CONCERT_KEY"]
KSPO_LINKED_KEY  = os.environ["KSPO_LINKED_KEY"]
TAGO_KEY         = os.environ["TAGO_API_KEY"]

def call(url, params):
    query = urllib.parse.urlencode(params)
    full = url + ("&" if "?" in url else "?") + query
    req = urllib.request.Request(full, headers={
        "Accept": "application/json, */*",
        "User-Agent": "olpark-clock/1.0",
    })
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=10, context=ctx) as r:
            return r.status, r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        return e.code, body

def test(name, url, params):
    print(f"\n{'='*55}")
    print(f"[{name}]")
    # 키 값은 마스킹해서 출력
    safe = {k: ("***" if k.lower() in ("servicekey","apikey","key") else v)
            for k, v in params.items()}
    print(f"URL: {url}")
    print(f"파라미터: {safe}")
    status, body = call(url, params)
    icon = "✅" if status == 200 else "❌"
    print(f"{icon} HTTP {status}")
    print(body[:400])

# ── 1. TAGO 열차정보 ──────────────────────────────────────────────
# 사용자 엔드포인트: https://apis.data.go.kr/1613000/TrainInfo
# 오퍼레이션 추가해서 도시코드 목록 조회
test(
    "TAGO 열차 - 도시코드 목록",
    "https://apis.data.go.kr/1613000/TrainInfo/getCtyCodeList",
    {"serviceKey": TAGO_KEY, "_type": "json", "numOfRows": "5"},
)

# ── 2. KCISA 올림픽공원 공연정보 ──────────────────────────────────
# api.kcisa.kr 는 apiKey 파라미터 사용
test(
    "KSPO 공연정보",
    "https://api.kcisa.kr/openapi/service/rest/meta/KSCperf",
    {"apiKey": KSPO_CONCERT_KEY, "numOfRows": "5", "pageNo": "1"},
)

# ── 3. KCISA 연계 데이터 (입출차·날씨) ───────────────────────────
test(
    "KSPO 연계 데이터 (입출차·날씨)",
    "https://api.kcisa.kr/openapi/API_CPM_009/request",
    {"apiKey": KSPO_LINKED_KEY, "numOfRows": "5", "pageNo": "1"},
)
