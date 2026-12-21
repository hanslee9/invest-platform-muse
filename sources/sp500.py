"""S&P 500 구성 종목과 GICS 섹터·세부업종 (위키백과 'List of S&P 500 companies' 표). 키 불필요."""
from io import StringIO

import pandas as pd
import requests

from core.http import UA

URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"


def sp500_list() -> pd.DataFrame:
    """columns: symbol(Yahoo 형식, BRK.B→BRK-B), name, sector, industry"""
    r = requests.get(URL, headers={"User-Agent": UA}, timeout=15)
    r.raise_for_status()
    tables = pd.read_html(StringIO(r.text), attrs={"id": "constituents"})
    t = tables[0]
    out = pd.DataFrame({
        "symbol": t["Symbol"].astype(str).str.replace(".", "-", regex=False).str.strip(),
        "name": t["Security"].astype(str),
        "sector": t["GICS Sector"].astype(str),
        "industry": t["GICS Sub-Industry"].astype(str),
    })
    if len(out) < 400:
        raise ValueError(f"구성 종목이 {len(out)}개뿐임 (표 모양이 바뀐 듯)")
    return out
