"""미국 SEC EDGAR: 기관 투자자 13F 보유 내역(분기). 키 불필요.
SEC는 자동 조회에 이름(연락처)을 담은 User-Agent를 요구합니다. Secrets에 SEC_USER_AGENT를 넣으면 그 값을 쓰고,
없으면 일반 이름을 씁니다. 너무 자주 부르지 않도록 호출 사이 간격을 둡니다(초당 10회 제한)."""
import json
import os
import re
import threading
import time
import xml.etree.ElementTree as ET

import requests

from core.secrets import secret

_LOCK = threading.Lock()
_LAST = {"t": 0.0}
_GAP = 0.15


class SecError(RuntimeError):
    pass


def _ua():
    v = os.environ.get("SEC_USER_AGENT") or secret("SEC_USER_AGENT") or "invest-platform personal-dashboard research"
    return v.strip().strip('"').strip("'").strip()          # 값에 따옴표가 같이 들어간 경우 제거


def ua_shape():
    """연락처 값은 내보내지 않고 모양만: 길이, @ 포함 여부, 따옴표 여부."""
    raw = os.environ.get("SEC_USER_AGENT") or secret("SEC_USER_AGENT") or ""
    return {"length": len(raw), "has_at": "@" in raw, "quoted": raw.strip()[:1] in "\"'" and bool(raw.strip()),
            "words": len(_ua().split())}


def _get(url, timeout=20):
    with _LOCK:
        wait = _LAST["t"] + _GAP - time.time()
        if wait > 0:
            time.sleep(wait)
        r = requests.get(url, headers={"User-Agent": _ua(), "Accept-Encoding": "gzip, deflate"}, timeout=timeout)
        _LAST["t"] = time.time()
    if r.status_code == 403:
        txt = re.sub(r"<[^>]+>", " ", r.text)
        txt = re.sub(r"\s+", " ", txt).strip()
        hint = ("Secrets에 SEC_USER_AGENT(이름과 연락처)를 넣으면 풀릴 수 있음" if not (os.environ.get("SEC_USER_AGENT") or secret("SEC_USER_AGENT"))
                else "SEC_USER_AGENT는 설정돼 있음")
        raise SecError(f"SEC가 요청을 거절함(403). {hint} · SEC 안내: {txt[:160]}")
    r.raise_for_status()
    return r.text


def filings_13f(cik, n=2):
    """최근 13F-HR 공시 n건: [{"acc", "filed", "period"}], 최신 먼저. 수정 공시(13F-HR/A)는 제외."""
    data = json.loads(_get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json"))
    rec = data.get("filings", {}).get("recent", {})
    out = []
    for form, acc, filed, period in zip(rec.get("form", []), rec.get("accessionNumber", []),
                                        rec.get("filingDate", []), rec.get("reportDate", [])):
        if form == "13F-HR":
            out.append({"acc": acc, "filed": filed, "period": period})
        if len(out) >= n:
            break
    return data.get("name", ""), out


def _info_table_url(cik, acc):
    base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}"
    idx = json.loads(_get(base + "/index.json"))
    xmls = [it["name"] for it in idx.get("directory", {}).get("item", [])
            if it.get("name", "").lower().endswith(".xml") and it.get("name") != "primary_doc.xml"]
    if not xmls:
        raise SecError("보유 내역 파일을 찾지 못함")
    return base + "/" + xmls[0]


def holdings(cik, acc):
    """13F 보유 내역: {cusip: {"name", "shares", "value"}} (주식만, 풋·콜 옵션 제외, 같은 종목은 합산). value는 달러."""
    root = ET.fromstring(_get(_info_table_url(cik, acc)))
    ns = ""
    if root.tag.startswith("{"):
        ns = root.tag.split("}")[0] + "}"
    out = {}
    for it in root.iter(f"{ns}infoTable"):
        if (it.findtext(f"{ns}putCall") or "").strip():
            continue
        amt = it.find(f"{ns}shrsOrPrnAmt")
        if amt is None or (amt.findtext(f"{ns}sshPrnamtType") or "SH").strip() != "SH":
            continue
        cusip = (it.findtext(f"{ns}cusip") or "").strip().upper()
        try:
            shares = float(amt.findtext(f"{ns}sshPrnamt") or 0)
            value = float(it.findtext(f"{ns}value") or 0)
        except ValueError:
            continue
        d = out.setdefault(cusip, {"name": (it.findtext(f"{ns}nameOfIssuer") or "").strip(),
                                   "cls": (it.findtext(f"{ns}titleOfClass") or "").strip(), "shares": 0.0, "value": 0.0})
        d["shares"] += shares
        d["value"] += value
    return out
