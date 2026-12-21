"""
3번 경제 캘린더: 일정표 (여기만 고치면 화면이 따라 바뀝니다)

미국 발표 시각은 미국 동부시간(ET)으로 적고, 화면에서 한국시간으로 바꿉니다.
일정은 매년 새로 확인해 넣어야 합니다. 확인한 곳과 날짜는 각 묶음 위에 적어 둡니다.
가까운 2~3주 미국 일정은 FRED 발표 일정(API 키가 있을 때)으로도 자동 보충합니다.
"""

# 지표 종류: key → 화면 이름, 국가, 분류, 중요도(3 높음~1 낮음), 미국 발표 시각(ET), 최근 값에 쓸 자료
KINDS = {
    "fomc":     dict(name="FOMC 금리 결정", country="미국", group="중앙은행", imp=3, et="14:00", value="fed_upper"),
    "bok":      dict(name="한국은행 금통위 금리 결정", country="한국", group="중앙은행", imp=3, kst="오전", value="kr_call"),
    "us_cpi":   dict(name="소비자물가(CPI)", country="미국", group="물가", imp=3, et="08:30", value="us_cpi"),
    "us_ppi":   dict(name="생산자물가(PPI)", country="미국", group="물가", imp=2, et="08:30", value=None),
    "us_pce":   dict(name="개인소득·지출(PCE 물가)", country="미국", group="물가", imp=3, et="08:30", value="us_core_pce"),
    "us_jobs":  dict(name="고용보고서(비농업 고용·실업률)", country="미국", group="고용", imp=3, et="08:30", value="us_payrolls"),
    "us_jolts": dict(name="구인·이직(JOLTS)", country="미국", group="고용", imp=2, et="10:00", value=None),
    "us_claims": dict(name="신규 실업수당 청구", country="미국", group="고용", imp=1, et="08:30", value="us_claims"),
    "us_gdp":   dict(name="GDP", country="미국", group="성장·소비", imp=3, et="08:30", value="us_gdp"),
    "us_retail": dict(name="소매판매", country="미국", group="성장·소비", imp=2, et="08:30", value="us_retail"),
    "us_ip":    dict(name="산업생산", country="미국", group="성장·소비", imp=2, et="09:15", value="us_ip"),
    "us_trade": dict(name="무역수지", country="미국", group="성장·소비", imp=1, et="08:30", value=None),
    "kr_gdp":   dict(name="실질 GDP 속보", country="한국", group="성장·소비", imp=3, kst="08:00", value="kr_gdp"),
    "kr_csi":   dict(name="소비자심리지수", country="한국", group="성장·소비", imp=1, kst="-", value=None),
    "kr_trade": dict(name="수출입 동향(통상 매월 1일)", country="한국", group="성장·소비", imp=2, kst="09:00(통상)", value="kr_exports"),
}

# ── 중앙은행 ──────────────────────────────────
# FOMC: 연준 누리집 "Meeting calendars, statements, and minutes" (2026-12-20 확인). 날짜는 결정 발표일(이틀 회의의 둘째 날).
#        * 표시는 경제전망(SEP) 발표 회의. 2027년 10월은 '통화정책 전략 회의'로 적혀 있음.
FOMC = [
    ("2026-12-09", "경제전망 발표"),
    ("2027-01-27", ""), ("2027-03-17", "경제전망 발표"), ("2027-04-28", ""),
    ("2027-06-09", "경제전망 발표"), ("2027-07-28", ""), ("2027-09-15", "경제전망 발표"),
    ("2027-10-27", "통화정책 전략 회의"), ("2027-11-17", "경제전망 발표"),
]
# 금통위: 한국은행 2027년 통화정책방향 결정회의 일정 발표(2026-10-29) 보도 2건으로 확인 (2026-12-20)
BOK = ["2027-01-14", "2027-02-25", "2027-04-09", "2027-05-27",
       "2027-07-15", "2027-08-26", "2027-10-15", "2027-11-25"]

# ── 미국 주요 지표 ────────────────────────────
# 미 백악관 OMB 'FY2027 주요 연방 경제지표(PFEI) 발표 일정' (2026-10), 1~2월은 BLS 일정표와 대조 (2026-12-20)
# 2026년 12월분은 FRED 발표 일정(2026-12-20 확인)
US_SCHEDULE = {
    "us_cpi": ["2027-01-13", "2027-02-11", "2027-03-10", "2027-04-13", "2027-05-12", "2027-06-10",
               "2027-07-14", "2027-08-11", "2027-09-14"],
    "us_jobs": ["2027-01-08", "2027-02-05", "2027-03-05", "2027-04-02", "2027-05-07", "2027-06-04",
                "2027-07-02", "2027-08-06", "2027-09-03"],
    "us_ppi": ["2027-01-14", "2027-02-12", "2027-03-12", "2027-04-14", "2027-05-13", "2027-06-11",
               "2027-07-15", "2027-08-10", "2027-09-10"],
    "us_gdp": ["2026-12-23", "2027-01-28", "2027-02-25", "2027-03-31", "2027-04-29", "2027-05-27",
               "2027-06-25", "2027-07-29", "2027-08-25", "2027-09-30"],
    "us_pce": ["2026-12-23", "2027-01-28", "2027-02-25", "2027-03-31", "2027-04-29", "2027-05-27",
               "2027-06-25", "2027-07-29", "2027-08-25", "2027-09-30"],
    "us_retail": ["2027-01-15", "2027-02-17", "2027-03-16", "2027-04-16", "2027-05-14", "2027-06-16",
                  "2027-07-16", "2027-08-16", "2027-09-16"],
    "us_ip": ["2027-01-15", "2027-02-17", "2027-03-15", "2027-04-15", "2027-05-17", "2027-06-16",
              "2027-07-16", "2027-08-17", "2027-09-16"],
    "us_trade": ["2027-01-07", "2027-02-04", "2027-03-09", "2027-04-06", "2027-05-05", "2027-06-09",
                 "2027-07-07", "2027-08-05", "2027-09-08"],
    "us_jolts": ["2027-01-05", "2027-02-02"],
}

# ── 한국 주요 지표 ────────────────────────────
# 한국은행 2027년 통계 공표 일정 보도(2026-12) — 나머지 달은 확인되는 대로 추가
KR_SCHEDULE = {
    "kr_gdp": ["2027-01-21"],
    "kr_csi": ["2027-01-26"],
}
# 산업통상부 수출입 동향: 통상 매월 1일 09:00 발표 (정확한 날짜 확인 전 '통상 일정'으로 표시)
KR_MONTHLY_FIRST = ["kr_trade"]

# 일정표가 끝나는 날 (이 날이 가까워지면 화면에 '일정 갱신 필요' 메모)
SCHEDULE_END = "2027-09-30"

# FRED 발표 일정 이름 → 지표 종류 (가까운 일정 자동 보충용)
FRED_RELEASE_MAP = {
    "Consumer Price Index": "us_cpi",
    "Employment Situation": "us_jobs",
    "Producer Price Index": "us_ppi",
    "Gross Domestic Product": "us_gdp",
    "Personal Income and Outlays": "us_pce",
    "Advance Monthly Sales for Retail and Food Services": "us_retail",
    "Industrial Production and Capacity Utilization": "us_ip",
    "G.17 Industrial Production and Capacity Utilization": "us_ip",
    "Unemployment Insurance Weekly Claims Report": "us_claims",
    "Job Openings and Labor Turnover Survey": "us_jolts",
}

SOURCES = [
    ("연준 FOMC 일정", "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"),
    ("BLS 발표 일정", "https://www.bls.gov/schedule/2027/home.htm"),
    ("FRED 발표 일정", "https://fred.stlouisfed.org/releases/calendar"),
]
