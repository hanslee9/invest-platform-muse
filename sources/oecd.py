"""OECD Data Explorer (SDMX). 해외 서버(Streamlit Cloud)에서도 접속 가능, 키 불필요."""
import io
import pandas as pd
from core.http import http_get

BASE = "https://sdmx.oecd.org/public/rest/data"


def oecd_series(flow: str, key: str, start: str) -> pd.Series:
    """flow 예: 'OECD.SDD.TPS,DSD_PRICES@DF_PRICES_ALL,1.0', key 예: 'KOR.M.N.CPI.PA._T.N.GY'"""
    txt = http_get(f"{BASE}/{flow}/{key}",
                   {"startPeriod": pd.Timestamp(start).strftime("%Y-%m"),
                    "dimensionAtObservation": "AllDimensions", "format": "csvfile"}, timeout=15)
    df = pd.read_csv(io.StringIO(txt))
    s = pd.Series(pd.to_numeric(df["OBS_VALUE"], errors="coerce").values,
                  index=pd.PeriodIndex(df["TIME_PERIOD"].astype(str), freq="M").to_timestamp())
    return s.dropna().sort_index().groupby(level=0).last().rename(key)
