"""9·10번 시장 지도 설정: 섹터 한글 이름, 색 범위, 종목 수."""

# Yahoo 섹터 → 한글
YAHOO_SECTOR_KO = {
    "Technology": "기술", "Communication Services": "커뮤니케이션", "Consumer Cyclical": "경기소비재",
    "Consumer Defensive": "필수소비재", "Healthcare": "헬스케어", "Financial Services": "금융",
    "Industrials": "산업재", "Energy": "에너지", "Utilities": "유틸리티", "Real Estate": "부동산",
    "Basic Materials": "소재",
}
YAHOO_SECTORS = list(YAHOO_SECTOR_KO)

# S&P 500 GICS 섹터 → 한글
GICS_SECTOR_KO = {
    "Information Technology": "정보기술", "Communication Services": "커뮤니케이션", "Consumer Discretionary": "경기소비재",
    "Consumer Staples": "필수소비재", "Health Care": "헬스케어", "Financials": "금융", "Industrials": "산업재",
    "Energy": "에너지", "Utilities": "유틸리티", "Real Estate": "부동산", "Materials": "소재",
}

# 색 범위 (이 값 이상은 가장 진한 색)
COLOR_RANGE = {"1일 등락": 3.0, "52주 등락": 50.0}

# 미국: Yahoo 검색 하한(달러), 한국: 하한(원)과 시장별 최대 종목 수
US_MIN_CAP = 2e9
KR_MIN_CAP = 3e11
KR_MAX = {"KSC": 200, "KOE": 100}          # 코스피, 코스닥

