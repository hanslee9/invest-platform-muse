"""
1번 거시지표: 지표 목록 (여기만 고치면 화면이 따라 바뀝니다)

source
  fred : FRED 시리즈 코드
  oecd : (OECD 데이터셋, 시리즈 키)
transform
  level : 받은 값 그대로
  yoy   : 전년 같은 달 대비 증가율(%)
  diff  : 전월 대비 증감
  ma4   : 최근 4개 평균 (주간 자료)
"""

OECD_PRICES = "OECD.SDD.TPS,DSD_PRICES@DF_PRICES_ALL,1.0"

INDICATORS = [
    # ── 미국 ──────────────────────────────
    dict(id="us_gdp", country="미국", group="성장", name="실질 GDP 성장률(전기비 연율)",
         source="fred", code="A191RL1Q225SBEA", transform="level", unit="%", freq="Q"),
    dict(id="us_cpi", country="미국", group="물가", name="CPI 상승률(전년비)",
         source="fred", code="CPIAUCSL", transform="yoy", unit="%", freq="M"),
    dict(id="us_core_cpi", country="미국", group="물가", name="근원 CPI 상승률(전년비)",
         source="fred", code="CPILFESL", transform="yoy", unit="%", freq="M"),
    dict(id="us_core_pce", country="미국", group="물가", name="근원 PCE 상승률(전년비)",
         source="fred", code="PCEPILFE", transform="yoy", unit="%", freq="M"),
    dict(id="us_bei10", country="미국", group="물가", name="10년 기대인플레이션",
         source="fred", code="T10YIE", transform="level", unit="%", freq="D"),
    dict(id="us_unrate", country="미국", group="고용", name="실업률",
         source="fred", code="UNRATE", transform="level", unit="%", freq="M"),
    dict(id="us_payrolls", country="미국", group="고용", name="비농업 고용 증감",
         source="fred", code="PAYEMS", transform="diff", unit="천명", freq="M"),
    dict(id="us_claims", country="미국", group="고용", name="신규 실업수당 청구(4주 평균)",
         source="fred", code="ICSA", transform="ma4", unit="천건", freq="W", scale=0.001),
    dict(id="us_ip", country="미국", group="소비·생산", name="산업생산(전년비)",
         source="fred", code="INDPRO", transform="yoy", unit="%", freq="M"),
    dict(id="us_retail", country="미국", group="소비·생산", name="소매판매(전년비)",
         source="fred", code="RSAFS", transform="yoy", unit="%", freq="M"),
    dict(id="us_sentiment", country="미국", group="소비·생산", name="미시간대 소비자심리",
         source="fred", code="UMCSENT", transform="level", unit="pt", freq="M"),
    # ── 한국 ──────────────────────────────
    dict(id="kr_gdp", country="한국", group="성장", name="실질 GDP 성장률(전기비)",
         source="fred", code="NAEXKP01KRQ657S", transform="level", unit="%", freq="Q"),
    dict(id="kr_cpi", country="한국", group="물가", name="CPI 상승률(전년비)",
         source="oecd", code=(OECD_PRICES, "KOR.M.N.CPI.PA._T.N.GY"), transform="level", unit="%", freq="M"),
    dict(id="kr_unrate", country="한국", group="고용", name="실업률",
         source="fred", code="LRHUTTTTKRM156S", transform="level", unit="%", freq="M"),
    dict(id="kr_exports", country="한국", group="교역", name="수출(달러 기준, 전년비)",
         source="fred", code="XTEXVA01KRM667S", transform="yoy", unit="%", freq="M"),
]

# 핵심 수치 카드에 올릴 지표 (순서대로)
KPI_US = ["us_gdp", "us_cpi", "us_core_pce", "us_unrate", "us_payrolls", "us_claims"]
KPI_KR = ["kr_gdp", "kr_cpi", "kr_unrate", "kr_exports"]

SOURCE_LINKS = {
    "fred": "https://fred.stlouisfed.org/series/{code}",
    "oecd": "https://data-explorer.oecd.org/",
}
