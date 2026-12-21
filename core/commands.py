"""블룸버그형 명령줄 파싱. Streamlit에 의존하지 않는 순수 함수만 둠(단위 테스트 가능).

명령 문법:
  [종목] [기능]   예) NVDA EEO, 삼성전자 GP, 005930 DES
  [종목]          예) NVDA  → 종목 상세(8번)로
  [기능]          예) WEI, ECO, WATC, HELP, HOME

반환값(dict):
  action   : "navigate" | "help" | "error"
  target   : 이동할 페이지 키 ("home", "c1".."c10", "connections") 또는 None
  function : 기능 코드 (대문자) 또는 None
  security : {"symbol", "yahoo", "name"} 또는 None
             symbol은 화면 표시용 코드(005930), yahoo는 자료 조회용 코드(005930.KS)
  message  : 오류·안내 문구 또는 None
"""
import re

# 표시 코드 → (한글 이름, Yahoo 코드)
SECURITIES = {
    "NVDA": ("엔비디아", "NVDA"),
    "AVGO": ("브로드컴", "AVGO"),
    "GOOGL": ("알파벳", "GOOGL"),
    "WMT": ("월마트", "WMT"),
    "AAPL": ("애플", "AAPL"),
    "MSFT": ("마이크로소프트", "MSFT"),
    "AMZN": ("아마존", "AMZN"),
    "META": ("메타", "META"),
    "TSLA": ("테슬라", "TSLA"),
    "005930": ("삼성전자", "005930.KS"),
    "000660": ("SK하이닉스", "000660.KS"),
    "005380": ("현대차", "005380.KS"),
}

ALIASES = {
    "엔비디아": "NVDA",
    "브로드컴": "AVGO",
    "구글": "GOOGL",
    "알파벳": "GOOGL",
    "월마트": "WMT",
    "애플": "AAPL",
    "마이크로소프트": "MSFT",
    "아마존": "AMZN",
    "메타": "META",
    "테슬라": "TSLA",
    "삼성전자": "005930",
    "SK하이닉스": "000660",
    "하이닉스": "000660",
    "현대차": "005380",
}

# 기능 코드 → 페이지 키 (기존 카테고리 번호 기준)
FUNCTION_PAGES = {
    "DES": "c8",    # 종목 상세 → 8. 관심종목(종목 하나 자세히)
    "GP": "c8",     # 가격 차트 → 8. 관심종목
    "EEO": "c4",    # 실적·컨센서스
    "ERN": "c4",
    "ANR": "c4",
    "RV": "c5",     # 밸류에이션
    "HDS": "c6",    # 기관 보유
    "CN": "c7",     # 종목 뉴스 → 뉴스·브리핑
    "TOP": "c7",
    "W": "c8",      # 관심종목
    "WATC": "c8",
    "WEI": "c9",    # 세계 지수 → 미국 시장 지도
    "MAP": "c9",    # 시장 지도 (MAP KR이면 한국)
    "ECO": "c3",    # 경제 캘린더
    "MACRO": "c1",  # 거시지표
    "WB": "c2",     # 금리·채권
    "GC": "c2",
    "FX": "c2",
}

FUNCTION_NAMES = {
    "DES": "종목 개요·상세 (8. 관심종목)",
    "GP": "가격 차트 (8. 관심종목)",
    "EEO": "실적·컨센서스 (4번)",
    "ERN": "실적 이력 (4번)",
    "ANR": "애널리스트 의견 (4번)",
    "RV": "밸류에이션 비교 (5번)",
    "HDS": "기관 보유 (6번)",
    "CN": "종목 뉴스 (7번)",
    "TOP": "핵심 뉴스 (7번)",
    "W": "관심종목 (8번)",
    "WATC": "관심종목 비교 (8번)",
    "WEI": "세계 주요 지수 (9. 미국 시장 지도)",
    "MAP": "시장 지도 (9번, MAP KR은 10. 한국 시장 지도)",
    "ECO": "경제 캘린더 (3번)",
    "MACRO": "거시지표 (1번)",
    "WB": "금리·채권 (2번)",
    "GC": "수익률 곡선 (2번)",
    "FX": "환율 (2번)",
    "HELP": "기능 코드 도움말",
    "HOME": "Launchpad 홈",
}

_TICKER_RE = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")
_KR_RE = re.compile(r"^\d{6}$")


def _security(symbol):
    name, yahoo = SECURITIES.get(symbol, (symbol, symbol if not _KR_RE.match(symbol) else symbol + ".KS"))
    return {"symbol": symbol, "yahoo": yahoo, "name": name}


def _match_security(token):
    """토큰 하나가 종목이면 표시 코드를, 아니면 None."""
    if token in ALIASES:
        return ALIASES[token]
    up = token.upper()
    base = up.split(".")[0]
    if base in SECURITIES:
        return base
    if _KR_RE.match(up):
        return up
    if _TICKER_RE.match(up) and up not in FUNCTION_PAGES and up not in ("HELP", "HOME", "LAUNCH"):
        return up
    return None


def parse_command(raw):
    """명령 문자열을 해석해 dict로 반환. 빈 입력은 action='error', message=None."""
    text = (raw or "").strip()
    if not text:
        return {"action": "error", "target": None, "function": None,
                "security": None, "message": None}
    tokens = text.split()

    # "SK 하이닉스"처럼 공백이 든 한글 이름 먼저 처리
    if len(tokens) >= 2 and "".join(tokens[:2]).upper() in ALIASES:
        tokens = ["".join(tokens[:2])] + tokens[2:]

    first = tokens[0].upper()
    if first in ("HELP", "도움말"):
        return {"action": "help", "target": None, "function": "HELP",
                "security": None, "message": None}
    if first in ("HOME", "LAUNCH", "홈"):
        return {"action": "navigate", "target": "home", "function": "HOME",
                "security": None, "message": None}

    symbol = _match_security(tokens[0])
    if symbol:
        security = _security(symbol)
        if len(tokens) == 1:
            return {"action": "navigate", "target": "c8", "function": "DES",
                    "security": security, "message": None}
        fn = tokens[1].upper()
        if fn in FUNCTION_PAGES:
            return {"action": "navigate", "target": FUNCTION_PAGES[fn], "function": fn,
                    "security": security, "message": None}
        return {"action": "error", "target": None, "function": fn, "security": security,
                "message": f"알 수 없는 기능 코드입니다: {tokens[1]} (HELP 입력 시 목록 표시)"}

    fn = first
    if fn in FUNCTION_PAGES:
        target = FUNCTION_PAGES[fn]
        if fn == "MAP" and len(tokens) >= 2 and tokens[1].upper() in ("KR", "한국"):
            target = "c10"
        return {"action": "navigate", "target": target, "function": fn,
                "security": None, "message": None}

    return {"action": "error", "target": None, "function": None, "security": None,
            "message": f"알 수 없는 명령입니다: {text} (예: NVDA EEO, 삼성전자 GP, WEI, HELP)"}
