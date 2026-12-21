"""한국은행 ECOS. Secrets에 ECOS_API_KEY가 있을 때만 시도.
Streamlit Cloud(해외 서버)에서는 막히는 경우가 많아, 실패하면 빈 Series를 돌려주고 화면은 FRED 월간 자료로 대체."""
import json
from datetime import date

import pandas as pd
import streamlit as st

from core.http import http_get


def ecos_key():
    try:
        return st.secrets.get("ECOS_API_KEY", None)
    except Exception:
        return None


def ecos_series(stat: str, item: str, start: str) -> pd.Series:
    key = ecos_key()
    if not key:
        raise RuntimeError("ECOS_API_KEY 없음")
    s_ = pd.Timestamp(start).strftime("%Y%m%d")
    e_ = date.today().strftime("%Y%m%d")
    url = f"https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/100000/{stat}/D/{s_}/{e_}/{item}"
    rows = json.loads(http_get(url, timeout=6))["StatisticSearch"]["row"]
    s = pd.Series({r["TIME"]: r["DATA_VALUE"] for r in rows})
    s.index = pd.to_datetime(s.index, format="%Y%m%d")
    return pd.to_numeric(s, errors="coerce").dropna().rename(item)
