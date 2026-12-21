"""한국투자증권 Open API — 조회(시세·투자의견·추정실적·투자자별 매매동향)만 씀. 주문·계좌 API는 쓰지 않음.
Secrets: KIS_APP_KEY, KIS_APP_SECRET"""
import json
import threading
import time

import requests

from core.secrets import secret

BASE = "https://openapi.koreainvestment.com:9443"
_ALLOWED = "/uapi/domestic-stock/v1/quotations/"      # 조회용 주소만 허용 (시세·투자의견 등)
_ALLOWED_FIN = "/uapi/domestic-stock/v1/finance/"      # 조회용 재무 자료
_TOKEN = {"value": None, "exp": 0.0}
_LOCK = threading.Lock()
_RATE = threading.Lock()
_LAST = {"t": 0.0}
_GAP = 0.3          # 호출 사이 최소 간격(초). 신규 계정은 초당 호출 수가 적게 제한됨


class KisError(RuntimeError):
    pass


def available():
    return bool(secret("KIS_APP_KEY") and secret("KIS_APP_SECRET"))


def _token():
    with _LOCK:
        if _TOKEN["value"] and time.time() < _TOKEN["exp"] - 600:
            return _TOKEN["value"]
        r = requests.post(f"{BASE}/oauth2/tokenP", timeout=10,
                          headers={"content-type": "application/json"},
                          data=json.dumps({"grant_type": "client_credentials",
                                           "appkey": secret("KIS_APP_KEY"), "appsecret": secret("KIS_APP_SECRET")}))
        try:
            body = r.json()
        except ValueError:
            raise KisError(f"토큰 발급 실패 (HTTP {r.status_code})")
        if "access_token" not in body:
            raise KisError(f"토큰 발급 실패: {body.get('error_description') or body.get('msg1') or r.status_code}")
        _TOKEN["value"] = body["access_token"]
        _TOKEN["exp"] = time.time() + float(body.get("expires_in", 86400))
        return _TOKEN["value"]


def get(path, tr_id, params):
    if not path.startswith((_ALLOWED, _ALLOWED_FIN)):
        raise KisError("조회용이 아닌 주소는 쓰지 않습니다")
    headers = {"content-type": "application/json; charset=utf-8", "authorization": f"Bearer {_token()}",
               "appkey": secret("KIS_APP_KEY"), "appsecret": secret("KIS_APP_SECRET"),
               "tr_id": tr_id, "custtype": "P", "tr_cont": ""}
    for attempt in range(3):
        with _RATE:                                   # 동시에 여러 요청이 몰리지 않게 한 줄로 세움
            wait = _LAST["t"] + _GAP - time.time()
            if wait > 0:
                time.sleep(wait)
            r = requests.get(BASE + path, headers=headers, params=params, timeout=10)
            _LAST["t"] = time.time()
        try:
            body = r.json()
        except ValueError:
            raise KisError(f"응답을 읽지 못함 (HTTP {r.status_code})")
        if str(body.get("rt_cd")) == "0":
            return body
        msg = f"{body.get('msg_cd', '')} {body.get('msg1', '')}".strip() or f"HTTP {r.status_code}"
        if "EGW00201" in msg or "초당" in msg:        # 초당 호출 한도 초과 → 잠시 쉬고 다시
            time.sleep(1.0 + attempt)
            continue
        raise KisError(msg)
    raise KisError(msg)


def price(code):
    b = get(_ALLOWED + "inquire-price", "FHKST01010100", {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code})
    return b.get("output", {})


def invest_opinion(code, start, end):
    """종목 투자의견 (start, end: YYYYMMDD)."""
    b = get(_ALLOWED + "invest-opinion", "FHKST663300C0",
            {"FID_COND_MRKT_DIV_CODE": "J", "FID_COND_SCR_DIV_CODE": "16633", "FID_INPUT_ISCD": code,
             "FID_INPUT_DATE_1": start, "FID_INPUT_DATE_2": end})
    out = b.get("output", [])
    return out if isinstance(out, list) else [out]


def estimate_perform(code):
    """종목 추정실적. output1~4를 그대로 돌려줌."""
    b = get(_ALLOWED + "estimate-perform", "HHKST668300C0", {"SHT_CD": code})
    return {k: b.get(k) for k in ("output1", "output2", "output3", "output4")}


def investor(code):
    """투자자별 매매동향(최근 30영업일 안팎)."""
    b = get(_ALLOWED + "inquire-investor", "FHKST01010900", {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code})
    out = b.get("output", [])
    return out if isinstance(out, list) else [out]


def stock_info(code):
    """종목 기본 정보(한글 이름, 거래소 업종 분류). 자주 바뀌지 않음."""
    b = get(_ALLOWED + "search-stock-info", "CTPF1002R", {"PRDT_TYPE_CD": "300", "PDNO": code})
    out = b.get("output") or {}
    return out if isinstance(out, dict) else (out[0] if out else {})


def income_statement(code):
    """분기 손익계산서. 원자료는 해마다 1월부터의 누적 합계(결산년월 stac_yymm)."""
    tries = [{"FID_DIV_CLS_CODE": "1", "fid_cond_mrkt_div_code": "J", "fid_input_iscd": code},
             {"FID_DIV_CLS_CODE": "1", "FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code}]
    err = None
    for params in tries:
        try:
            b = get(_ALLOWED_FIN + "income-statement", "FHKST66430200", params)
            break
        except KisError as e:
            err = e
            time.sleep(0.3)
    else:
        raise err
    out = b.get("output", [])
    return out if isinstance(out, list) else [out]
