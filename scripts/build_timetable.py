"""
올림픽공원 입출차 CSV → 공연 종료·퇴장 시간표 생성
출력: data/processed/exit_timetable.json
"""
import json
import os
import pandas as pd
from pathlib import Path

RAW_CSV = Path("data/raw/한국체육산업개발주식회사_올림픽공원 입출차 정보_20240731.csv")
OUT_DIR = Path("data/processed")
OUT_DIR.mkdir(exist_ok=True)

SURGE_THRESHOLD = 2.5   # 기준선 대비 이 배수 초과 시 급증으로 판정
SETTLE_THRESHOLD = 1.4  # 기준선 대비 이 배수 이하로 연속 20분 → 퇴장 완료
WINDOW = "10min"        # 집계 단위
CONCERT_HOUR_MIN = 11   # 공연 종료 탐색 시작 시간 (오전 11시 이후)
CONCERT_HOUR_MAX = 24   # 공연 종료 탐색 종료 시간 (자정까지만)

# ---------------------------------------------------------------------------
# 1. 데이터 로드
# ---------------------------------------------------------------------------
print("▶ CSV 로드 중...")
df = pd.read_csv(RAW_CSV, encoding="cp949")
df["출차일시"] = pd.to_datetime(df["출차일시"])
df["입차일"]   = pd.to_datetime(df["입차일"])
df["요일"]     = df["입차일"].dt.day_of_week
print(f"  총 {len(df):,}건, {df['입차일'].min().date()} ~ {df['입차일'].max().date()}")

# ---------------------------------------------------------------------------
# 2. 10분 단위 출차 대수 집계
# ---------------------------------------------------------------------------
df["출차_10분"] = df["출차일시"].dt.floor(WINDOW)
exits_10 = (
    df.groupby(["입차일", "출차_10분"])
    .size()
    .reset_index(name="대수")
)

# ---------------------------------------------------------------------------
# 3. 요일별 기준선 계산 (전체 날짜를 일단 비공연일로 가정 → 이후 공연일 제거)
# ---------------------------------------------------------------------------
print("▶ 요일별 기준선 계산 중...")

def make_baseline(df_exits, exclude_dates=None):
    """exclude_dates(공연일 목록)를 뺀 나머지로 요일×시간대 평균 출차 계산"""
    base = df_exits.copy()
    if exclude_dates:
        base = base[~base["입차일"].isin(exclude_dates)]
    base["요일"] = base["입차일"].dt.day_of_week
    base["시각"] = base["출차_10분"].dt.time
    return (
        base.groupby(["요일", "시각"])["대수"]
        .mean()
        .rename("기준선")
        .reset_index()
    )

baseline = make_baseline(exits_10)

# ---------------------------------------------------------------------------
# 4. 날짜별 급증 감지 → 공연일 추정
# ---------------------------------------------------------------------------
print("▶ 공연일 감지 중...")

def detect_surge(date, df_exits, baseline):
    """
    주어진 날짜의 출차 패턴에서 급증 시작·종료 시각을 반환.
    급증이 없으면 None 반환.
    """
    day_data = df_exits[df_exits["입차일"] == date].copy()
    if day_data.empty:
        return None

    # 같은 날 출차만 사용 (자정 이후 출차는 다음 날 차량으로 제외)
    day_data = day_data[day_data["출차_10분"].dt.date == pd.Timestamp(date).date()]
    if day_data.empty:
        return None

    dow = pd.Timestamp(date).day_of_week
    # 시각(time)을 문자열로 변환해 merge key로 사용
    day_data = day_data.copy()
    day_data["시각_str"] = day_data["출차_10분"].dt.strftime("%H:%M")
    bl = baseline[baseline["요일"] == dow].copy()
    bl["시각_str"] = bl["시각"].astype(str).str[:5]
    day_data = day_data.merge(bl[["시각_str", "기준선"]], on="시각_str", how="left")
    day_data["기준선"] = day_data["기준선"].fillna(day_data["대수"].mean())
    day_data["비율"] = day_data["대수"] / day_data["기준선"].clip(lower=1)
    day_data = day_data.sort_values("출차_10분")

    # CONCERT_HOUR_MIN ~ CONCERT_HOUR_MAX 시간대만 탐색
    evening = day_data[
        (day_data["출차_10분"].dt.hour >= CONCERT_HOUR_MIN) &
        (day_data["출차_10분"].dt.hour < CONCERT_HOUR_MAX)
    ]
    surge_rows = evening[evening["비율"] >= SURGE_THRESHOLD]

    if surge_rows.empty:
        return None

    surge_start = surge_rows["출차_10분"].iloc[0]
    peak_row    = evening.loc[evening["비율"].idxmax()]
    peak_time   = peak_row["출차_10분"]
    peak_ratio  = peak_row["비율"]

    # 퇴장 완료: 피크 이후 비율이 SETTLE_THRESHOLD 이하로 연속 2구간
    after_peak = evening[evening["출차_10분"] > peak_time]
    settle_time = None
    consecutive = 0
    for _, row in after_peak.iterrows():
        if row["비율"] <= SETTLE_THRESHOLD:
            consecutive += 1
            if consecutive >= 2:
                settle_time = row["출차_10분"]
                break
        else:
            consecutive = 0

    return {
        "date": str(date.date()),
        "surge_start": surge_start.strftime("%H:%M"),
        "peak_time":   peak_time.strftime("%H:%M"),
        "peak_ratio":  round(float(peak_ratio), 1),
        "settle_time": settle_time.strftime("%H:%M") if settle_time is not None else None,
    }

concert_days = []
for date in sorted(df["입차일"].unique()):
    result = detect_surge(pd.Timestamp(date), exits_10, baseline)
    if result:
        concert_days.append(result)

print(f"\n  공연일 추정: {len(concert_days)}일")
print(f"  {'날짜':<12} {'급증시작':>8} {'피크':>6} {'배율':>6} {'퇴장완료':>8}")
print("  " + "-" * 46)
for d in concert_days:
    print(f"  {d['date']:<12} {d['surge_start']:>8} {d['peak_time']:>6}"
          f" {d['peak_ratio']:>5.1f}x {d['settle_time'] or '?':>8}")

# ---------------------------------------------------------------------------
# 5. 공연일 제거 후 기준선 재계산 → 더 정확한 분석
# ---------------------------------------------------------------------------
print("\n▶ 공연일 제거 후 기준선 재계산 중...")
concert_dates = {pd.Timestamp(d["date"]) for d in concert_days}
baseline = make_baseline(exits_10, exclude_dates=concert_dates)

# 재분석
concert_days_v2 = []
for date in sorted(df["입차일"].unique()):
    result = detect_surge(pd.Timestamp(date), exits_10, baseline)
    if result:
        concert_days_v2.append(result)

print(f"  재분석 후 공연일: {len(concert_days_v2)}일")

# ---------------------------------------------------------------------------
# 6. 급증 시작 시각 → 공연 종료 추정 / 퇴장 소요 시간 계산
# ---------------------------------------------------------------------------
print("\n▶ 종료·퇴장 시간표 생성 중...")

results = []
for d in concert_days_v2:
    surge_h, surge_m = map(int, d["surge_start"].split(":"))
    surge_min = surge_h * 60 + surge_m

    settle = d["settle_time"]
    if settle:
        settle_h, settle_m = map(int, settle.split(":"))
        settle_min = settle_h * 60 + settle_m
        exit_duration = settle_min - surge_min
    else:
        exit_duration = None

    results.append({
        "date":           d["date"],
        "end_time":       d["surge_start"],    # 급증 시작 = 공연 종료 추정
        "exit_complete":  d["settle_time"],
        "exit_duration_min": exit_duration,
        "peak_ratio":     d["peak_ratio"],
    })

# ---------------------------------------------------------------------------
# 7. JSON 저장
# ---------------------------------------------------------------------------
out = {
    "meta": {
        "source": "한국체육산업개발(주) 올림픽공원 입출차 정보 2024년 7월",
        "total_records": len(df),
        "surge_threshold": SURGE_THRESHOLD,
        "settle_threshold": SETTLE_THRESHOLD,
    },
    "concert_days": results,
}

out_path = OUT_DIR / "exit_timetable_raw.json"
with open(out_path, "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=2)

print(f"\n✅ 저장 완료: {out_path}")
print(f"   공연일 {len(results)}건")
for r in results:
    print(f"   {r['date']}  종료≈{r['end_time']}  퇴장완료≈{r['exit_complete'] or '?'}"
          f"  소요≈{r['exit_duration_min'] or '?'}분  (피크배율 {r['peak_ratio']}x)")
