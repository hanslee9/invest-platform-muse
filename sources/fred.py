"""FRED: Secrets에 FRED_API_KEY가 있으면 공식 API 먼저, 실패하면 fredgraph CSV로 폴백.
키가 없으면 CSV만 쓴다. 일시 오류(429·5xx·연결·시간초과)는 경로마다 한 번 더 시도한다."""
import io
import json
import time

import pandas as pd

from core.http import http_get
from core.secrets import scrub, secret

_TIMEOUT = 8        # 경로당 요청 제한 시간(초)
_RETRY_WAIT = 0.6   # 일시 오류 재시도 전 대기(초)


def _key():
    return secret("FRED_API_KEY")


def _is_transient(e) -> bool:
    """재시도할 가치가 있는 일시 오류인지. 400(잘못된 키 등)은 재시도 없이 바로 폴백한다."""
    status = getattr(getattr(e, "response", None), "status_code", None)
    if status is not None:
        return status == 429 or status >= 500
    name = type(e).__name__
    return any(k in name for k in ("Timeout", "Connection", "ChunkedEncoding"))


def _attempt(fetch):
    """fetch를 최대 2회 시도. 일시 오류일 때만 짧게 쉬고 재시도한다."""
    try:
        return fetch()
    except Exception as e:
        if not _is_transient(e):
            raise
        time.sleep(_RETRY_WAIT)
        return fetch()


def _from_api(code: str, start: str, key: str) -> pd.Series:
    txt = http_get("https://api.stlouisfed.org/fred/series/observations",
                   {"series_id": code, "api_key": key, "file_type": "json",
                    "observation_start": start},
                   timeout=_TIMEOUT)
    obs = json.loads(txt)["observations"]
    return pd.Series({o["date"]: o["value"] for o in obs})


def _from_csv(code: str, start: str) -> pd.Series:
    txt = http_get("https://fred.stlouisfed.org/graph/fredgraph.csv",
                   {"id": code, "cosd": start}, timeout=_TIMEOUT)
    df = pd.read_csv(io.StringIO(txt))
    return pd.Series(df.iloc[:, 1].values, index=df.iloc[:, 0].values)


def _clean(s: pd.Series, code: str) -> pd.Series:
    s.index = pd.to_datetime(s.index)
    s = pd.to_numeric(s, errors="coerce").dropna().rename(code)
    if s.empty:
        raise ValueError("빈 시계열")
    return s


def _fail(code: str, parts: list, key) -> RuntimeError:
    """키 값이 절대 섞이지 않는 오류를 만든다. 원본 예외는 연결하지 않는다(from None으로 던질 것)."""
    msg = f"FRED {code} 조회 실패 (" + " / ".join(parts) + ")"
    if key:
        msg = msg.replace(str(key), "***")
    return RuntimeError(scrub(msg))


def _describe(label: str, e: Exception) -> str:
    return f"{label}: {type(e).__name__}: {scrub(e)[:120]}"


def fred_series(code: str, start: str) -> pd.Series:
    key = _key()
    errors = []
    if key:
        try:
            return _clean(_attempt(lambda: _from_api(code, start, key)), code)
        except Exception as e:
            errors.append(_describe("공식 API", e))
    try:
        return _clean(_attempt(lambda: _from_csv(code, start)), code)
    except Exception as e:
        errors.append(_describe("CSV", e))
        if not key:
            errors.append("FRED_API_KEY 없음")
        raise _fail(code, errors, key) from None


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
