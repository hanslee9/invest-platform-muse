"""Yahoo Finance (yfinance): 실적 발표일, 실적 예상치(컨센서스), 과거 실적, 예상치 변화,
분기 손익계산서(매출·매출총이익), 애널리스트 투자의견·목표주가. 키 불필요."""
import pandas as pd

PARTS = ["calendar", "history", "estimate", "revenue", "trend", "revisions",
         "income", "recs", "targets", "grades"]


def _num(v):
    try:
        f = float(v)
        return None if pd.isna(f) else f
    except (TypeError, ValueError):
        return None


def empty_bundle(symbol, errors=None):
    b = {k: pd.DataFrame() for k in PARTS}
    b.update(symbol=symbol, calendar={}, targets={}, errors=errors or [])
    return b


def earnings_bundle(symbol: str) -> dict:
    """한 종목의 실적 관련 자료를 한 번에. 빠진 항목은 비어 있는 채로 돌려줌."""
    import yfinance as yf
    t = yf.Ticker(symbol)
    out = empty_bundle(symbol)
    getters = {"calendar": lambda: t.calendar, "history": lambda: t.earnings_history,
               "estimate": lambda: t.earnings_estimate, "revenue": lambda: t.revenue_estimate,
               "trend": lambda: t.eps_trend, "revisions": lambda: t.eps_revisions,
               "income": lambda: t.quarterly_income_stmt, "recs": lambda: t.recommendations,
               "targets": lambda: t.analyst_price_targets, "grades": lambda: t.upgrades_downgrades}
    for key, getter in getters.items():
        try:
            v = getter()
            if v is not None:
                out[key] = v
        except Exception as e:
            out["errors"].append(f"{key}: {type(e).__name__}: {str(e)[:80]}")
    return out


INFO_KEYS = ["currentPrice", "regularMarketPrice", "previousClose", "marketCap", "currency", "trailingPE", "forwardPE",
             "priceToBook", "priceToSalesTrailing12Months", "enterpriseToEbitda", "returnOnEquity", "dividendRate", "trailingAnnualDividendRate",
             "trailingEps", "forwardEps", "bookValue", "fiftyTwoWeekLow", "fiftyTwoWeekHigh", "sharesOutstanding", "longName", "shortName"]


def quote_info(symbol: str) -> dict:
    """밸류에이션에 쓰는 Yahoo 요약 정보(PER·PBR 등). 빠진 항목은 None."""
    import yfinance as yf
    info = yf.Ticker(symbol).info or {}
    out = {k: info.get(k) for k in INFO_KEYS}
    for k in INFO_KEYS:
        if k not in ("currency", "longName", "shortName"):
            out[k] = _num(out[k])
    if out["currentPrice"] is None:
        out["currentPrice"] = out["regularMarketPrice"] or out["previousClose"]
    return out


def holders(symbol: str) -> dict:
    """기관 보유 요약(Yahoo): {"inst_pct", "inst_count", "insider_pct", "top": DataFrame}."""
    import yfinance as yf
    t = yf.Ticker(symbol)
    out = {"inst_pct": None, "inst_count": None, "insider_pct": None, "top": pd.DataFrame()}
    mh = t.major_holders
    if isinstance(mh, pd.DataFrame) and not mh.empty:
        col = mh.columns[0]
        get = lambda k: _num(mh.loc[k, col]) if k in mh.index else None
        out["inst_pct"], out["inst_count"], out["insider_pct"] = (get("institutionsPercentHeld"),
                                                                  get("institutionsCount"), get("insidersPercentHeld"))
    ih = t.institutional_holders
    if isinstance(ih, pd.DataFrame):
        out["top"] = ih
    return out


def price_history(symbol: str, period: str = "2y") -> pd.DataFrame:
    """일별 종가·거래량(Yahoo). 배당·분할 반영 가격(auto_adjust). index는 날짜(시간대 없음)."""
    import yfinance as yf
    h = yf.Ticker(symbol).history(period=period, auto_adjust=True)
    if h is None or h.empty:
        return pd.DataFrame(columns=["Close", "Volume"])
    h = h[["Close", "Volume"]].dropna(subset=["Close"])
    h.index = pd.to_datetime(h.index).tz_localize(None).normalize()
    return h


QUOTE_KEYS = ["symbol", "shortName", "longName", "regularMarketPrice", "regularMarketChangePercent", "marketCap",
              "trailingPE", "forwardPE", "priceToBook", "fiftyTwoWeekLow", "fiftyTwoWeekHigh",
              "fiftyTwoWeekChangePercent", "averageAnalystRating", "dividendYield", "currency", "exchange",
              "regularMarketTime", "regularMarketVolume", "averageDailyVolume3Month"]


def _screen_raw(q, offset, size, lang, region_param):
    """yf.screen과 같은 요청이지만 언어를 고를 수 있음(한국어면 국내 종목 이름이 한글로 오기도 함)."""
    from json import dumps
    from yfinance.data import YfData
    from yfinance.screener.screener import _SCREENER_URL_
    body = {"offset": offset, "size": size, "sortField": "intradaymarketcap", "sortType": "DESC",
            "userId": "", "userIdType": "guid", "quoteType": "EQUITY", "query": q.to_dict()}
    params = {"corsDomain": "finance.yahoo.com", "formatted": "false", "lang": lang, "region": region_param}
    r = YfData().post(_SCREENER_URL_, data=dumps(body, separators=(",", ":"), ensure_ascii=False), params=params)
    r.raise_for_status()
    return r.json()["finance"]["result"][0]


def screen_quotes(region=None, sector=None, exchange=None, min_cap=0, max_rows=250, lang="en-US"):
    """Yahoo 종목 검색(screener)으로 시세 한꺼번에 받기. 시가총액 큰 순. 빠진 항목은 None."""
    import yfinance as yf
    from yfinance import EquityQuery as Q
    conds = [Q("gt", ["intradaymarketcap", min_cap])]
    if region:
        conds.append(Q("eq", ["region", region]))
    if exchange:
        conds.append(Q("eq", ["exchange", exchange]))
    if sector:
        conds.append(Q("eq", ["sector", sector]))
    q = Q("and", conds)
    out, offset = [], 0
    while offset < max_rows:
        size = min(250, max_rows - offset)
        res = None
        if lang != "en-US":
            try:
                res = _screen_raw(q, offset, size, lang, lang.split("-")[-1])
            except Exception:
                res = None                     # 내부 방식이 바뀌었으면 보통 방법으로
        if res is None:
            res = yf.screen(q, offset=offset, size=size, sortField="intradaymarketcap", sortAsc=False)
        quotes = res.get("quotes") or []
        for x in quotes:
            d = {k: x.get(k) for k in QUOTE_KEYS}
            d["sector"] = sector
            out.append(d)
        if len(quotes) < size:
            break
        offset += size
    return out


def search_info(symbol, lang="ko-KR", region="KR"):
    """Yahoo 검색으로 종목 이름(한국어 설정이면 한글)과 업종. {longname, shortname, sector, industry}"""
    from yfinance.data import YfData
    r = YfData().get("https://query2.finance.yahoo.com/v1/finance/search",
                     params={"q": symbol, "quotesCount": 1, "newsCount": 0, "lang": lang, "region": region})
    r.raise_for_status()
    for x in r.json().get("quotes") or []:
        if x.get("symbol") == symbol:
            return {k: x.get(k) for k in ("longname", "shortname", "sector", "industry")}
    return {}
