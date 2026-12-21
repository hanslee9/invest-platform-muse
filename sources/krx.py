"""한국거래소 KRX Open API (openapi.krx.co.kr에서 신청한 키). Secrets: KRX_API_KEY"""
import requests

from core.secrets import secret

BASE = "https://data-dbg.krx.co.kr/svc/apis"


def available():
    return bool(secret("KRX_API_KEY"))


def daily_kospi(bas_dd):
    """유가증권시장 종목별 일별 시세 (bas_dd: YYYYMMDD)."""
    r = requests.get(f"{BASE}/sto/stk_bydd_trd", params={"basDd": bas_dd},
                     headers={"AUTH_KEY": secret("KRX_API_KEY")}, timeout=15)
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:120]}")
    return r.json().get("OutBlock_1", [])
