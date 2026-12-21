"""금융감독원 OpenDART — 회사 고유번호, 분기 재무제표(매출·매출총이익·영업이익·순이익), 최근 공시. Secrets: DART_API_KEY"""
import io
import time
import zipfile
import xml.etree.ElementTree as ET

import requests

from core.secrets import secret

BASE = "https://opendart.fss.or.kr/api"
_CORP = {"map": None, "t": 0.0}
_BLOCK = {"until": 0.0}        # 접속이 막히면 6시간 동안 다시 시도하지 않음 (해외 서버에서 막힘)
REPORTS = [("11013", 3), ("11012", 6), ("11014", 9), ("11011", 12)]   # 1분기, 반기, 3분기, 사업보고서 (끝나는 달)


class DartError(RuntimeError):
    pass


def available():
    return bool(secret("DART_API_KEY"))


def _get(path, params, raw=False):
    if time.time() < _BLOCK["until"]:
        raise DartError("이 서버에서 OpenDART 접속이 막혀 있음(최근 확인)")
    p = dict(params, crtfc_key=secret("DART_API_KEY"))
    try:
        r = requests.get(f"{BASE}/{path}", params=p, timeout=(5, 20))
    except (requests.ConnectionError, requests.Timeout):
        _BLOCK["until"] = time.time() + 6 * 3600
        raise DartError("OpenDART 접속 시간 초과(해외 서버 차단으로 보임)")
    if raw:
        return r.content
    try:
        body = r.json()
    except ValueError:
        raise DartError(f"응답을 읽지 못함 (HTTP {r.status_code})")
    if body.get("status") not in ("000", "013"):          # 013 = 조회된 자료 없음
        raise DartError(f"{body.get('status')} {body.get('message', '')}")
    return body


def corp_code(stock_code):
    if _CORP["map"] is None or time.time() - _CORP["t"] > 86400 * 7:
        data = _get("corpCode.xml", {}, raw=True)
        try:
            zf = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            raise DartError("회사 고유번호 파일을 받지 못함(키 확인 필요)")
        root = ET.fromstring(zf.read(zf.namelist()[0]))
        _CORP["map"] = {e.findtext("stock_code").strip(): e.findtext("corp_code")
                        for e in root.iter("list") if (e.findtext("stock_code") or "").strip()}
        _CORP["t"] = time.time()
    return _CORP["map"].get(stock_code)


ACCOUNTS = {
    "매출": ["매출액", "수익(매출액)", "영업수익", "매출"],
    "매출총이익": ["매출총이익", "매출총이익(손실)"],
    "영업이익": ["영업이익", "영업이익(손실)"],
    "순이익": ["당기순이익", "당기순이익(손실)", "분기순이익", "반기순이익"],
}


def _num(s):
    try:
        return float(str(s).replace(",", ""))
    except (TypeError, ValueError):
        return None


def quarter(corp, year, reprt_code):
    """한 보고서의 손익(연결 기준). 분기 보고서는 3개월 값(thstrm_amount)을 씀."""
    body = _get("fnlttSinglAcntAll.json", {"corp_code": corp, "bsns_year": str(year),
                                            "reprt_code": reprt_code, "fs_div": "CFS"})
    rows = [x for x in body.get("list", []) or [] if x.get("sj_div") in ("IS", "CIS")]
    out = {}
    for key, names in ACCOUNTS.items():
        for x in rows:
            if x.get("account_nm", "").replace(" ", "") in names and key not in out:
                out[key] = _num(x.get("thstrm_amount"))
    return out


def recent_quarters(stock_code, today, n=4):
    """최근 n개 분기 손익: [(분기말 'YYYY-MM', {매출, 매출총이익, 영업이익, 순이익})], 최근 것부터.
    사업보고서(4분기)는 연간 값이라 4분기 = 연간 − 1~3분기 합으로 계산."""
    corp = corp_code(stock_code)
    if not corp:
        raise DartError("DART에서 회사를 찾지 못함")
    found = []
    for year in (today.year, today.year - 1, today.year - 2):
        yr = {}
        for code, month in REPORTS:
            try:
                q = quarter(corp, year, code)
            except DartError:
                q = {}
            if q:
                yr[month] = q
        if 12 in yr and all(m in yr for m in (3, 6, 9)):
            yr[12] = {k: (yr[12].get(k) - sum(yr[m].get(k) or 0 for m in (3, 6, 9))) if yr[12].get(k) is not None else None
                      for k in ACCOUNTS}
        elif 12 in yr:
            del yr[12]
        for month in sorted(yr, reverse=True):
            found.append((f"{year}-{month:02d}", yr[month]))
        if len(found) >= n:
            break
    found.sort(key=lambda x: x[0], reverse=True)
    return found[:n]


def disclosures(stock_code, start, end, n=10):
    corp = corp_code(stock_code)
    body = _get("list.json", {"corp_code": corp, "bgn_de": start, "end_de": end, "page_count": n})
    return body.get("list", []) or []
