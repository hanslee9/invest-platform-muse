"""FRED: 키 없이 fredgraph CSV, Secrets에 FRED_API_KEY가 있으면 공식 API."""
import io
import json
import pandas as pd
import streamlit as st  # noqa: F401 (FRED 키 읽기용)
from core.http import http_get


def _key():
    try:
        return st.secrets.get("FRED_API_KEY", None)
    except Exception:
        return None


def fred_series(code: str, start: str) -> pd.Series:
    key = _key()
    if key:
        txt = http_get("https://api.stlouisfed.org/fred/series/observations",
                       {"series_id": code, "api_key": key, "file_type": "json", "observation_start": start})
        obs = json.loads(txt)["observations"]
        s = pd.Series({o["date"]: o["value"] for o in obs})
    else:
        txt = http_get("https://fred.stlouisfed.org/graph/fredgraph.csv", {"id": code, "cosd": start})
        df = pd.read_csv(io.StringIO(txt))
        s = pd.Series(df.iloc[:, 1].values, index=df.iloc[:, 0].values)
    s.index = pd.to_datetime(s.index)
    return pd.to_numeric(s, errors="coerce").dropna().rename(code)


def fred_release_dates(start: str, end: str) -> list:
    """FRED 발표 일정 (API 키가 있을 때만). [{"name": 발표 이름, "date": "YYYY-MM-DD"}, ...]"""
    key = _key()
    if not key:
        return []
    txt = http_get("https://api.stlouisfed.org/fred/releases/dates",
                   {"api_key": key, "file_type": "json", "realtime_start": start, "realtime_end": end,
                    "include_release_dates_with_no_data": "true", "limit": 1000, "sort_order": "asc"})
    return [{"name": r.get("release_name", ""), "date": r.get("date", "")}
            for r in json.loads(txt).get("release_dates", [])]
