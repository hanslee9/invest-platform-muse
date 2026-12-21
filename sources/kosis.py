"""통계청(국가데이터처) KOSIS Open API. Secrets: KOSIS_API_KEY"""
import requests

from core.secrets import secret

BASE = "https://kosis.kr/openapi"


def available():
    return bool(secret("KOSIS_API_KEY"))


def stat_list():
    """연결 점검용: 주제별 통계 목록 맨 위 단계."""
    r = requests.get(f"{BASE}/statisticsList.do",
                     params={"method": "getList", "apiKey": secret("KOSIS_API_KEY"), "vwCd": "MT_ZTITLE",
                             "parentListId": "", "format": "json", "jsonVD": "Y"}, timeout=15)
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}")
    try:
        body = r.json()
    except ValueError:
        raise RuntimeError(f"응답을 읽지 못함: {r.text[:80]}")
    if isinstance(body, dict) and body.get("err"):
        raise RuntimeError(f"{body.get('err')} {body.get('errMsg', '')}")
    return body
