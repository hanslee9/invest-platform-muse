"""헤드라인 뉴스: RSS(해외·국내 언론), Yahoo 종목 뉴스(yfinance), 한국투자증권 종목 뉴스 제목.
제목·출처·시각·링크만 다룸. 기사 본문은 가져오지 않음."""
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import requests

from core.http import UA

KST = timezone(timedelta(hours=9))
HDR = {"User-Agent": UA, "Accept": "application/rss+xml,application/xml,text/xml;q=0.9,*/*;q=0.8",
       "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8"}


class NewsError(Exception):
    pass


def _clean(s):
    s = re.sub(r"<[^>]+>", "", s or "")
    s = (s.replace("&amp;", "&").replace("&quot;", '"').replace("&#39;", "'").replace("&apos;", "'")
         .replace("&lt;", "<").replace("&gt;", ">").replace("&nbsp;", " "))
    return re.sub(r"\s+", " ", s).strip()


def _when(s):
    if not s:
        return None
    s = s.strip()
    if "," in s[:5]:                       # RFC 822 형식에서 '+09:00'처럼 콜론 있는 시간대는 UTC로 잘못 읽힘 → '+0900'
        s = re.sub(r"([+-]\d\d):(\d\d)$", r"\1\2", s)
    try:
        d = parsedate_to_datetime(s)
    except Exception:
        d = None
    if d is None:
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(KST)


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def parse_feed(raw: bytes):
    """RSS 2.0, RDF, Atom 모두 읽음. [{title, link, when, src}]"""
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        # 일부 언론은 선언된 인코딩과 실제가 다름 → 글자로 바꿔 다시 시도
        txt = raw.decode("utf-8", errors="replace")
        txt = re.sub(r"^<\?xml[^>]*\?>", "", txt.strip())
        try:
            root = ET.fromstring(txt)
        except ET.ParseError as e:
            raise NewsError(f"RSS 형식이 아님 ({str(e)[:60]})")
    items = []
    for el in root.iter():
        if _local(el.tag) not in ("item", "entry"):
            continue
        d = {}
        for ch in el:
            n = _local(ch.tag)
            if n == "title":
                d["title"] = _clean(ch.text)
            elif n == "link":
                d.setdefault("link", (ch.text or "").strip() or ch.attrib.get("href", ""))
            elif n in ("pubDate", "published", "updated", "date") and "when" not in d:
                d["when"] = _when(ch.text)
            elif n == "source":
                d["src"] = _clean(ch.text)
        if d.get("title"):
            items.append(d)
    return items


def fetch_feed(url, timeout=12):
    try:
        r = requests.get(url, headers=HDR, timeout=timeout)
    except requests.RequestException as e:
        raise NewsError(f"연결 실패 ({type(e).__name__})")
    if r.status_code != 200:
        raise NewsError(f"HTTP {r.status_code}")
    items = parse_feed(r.content)
    if not items:
        raise NewsError("기사가 0건")
    return items


def _google_title(t, src):
    """Google 뉴스 제목 끝의 ' - 언론사'를 떼어 냄."""
    if src and t.endswith(" - " + src):
        return t[: -len(src) - 3]
    return t


def yahoo_news(symbol, n=20):
    """yfinance 종목 뉴스. 버전마다 모양이 달라 둘 다 처리."""
    import yfinance as yf
    out = []
    for it in (yf.Ticker(symbol).news or [])[:n]:
        c = it.get("content") if isinstance(it.get("content"), dict) else None
        if c:
            link = ((c.get("canonicalUrl") or {}).get("url") or (c.get("clickThroughUrl") or {}).get("url") or "")
            out.append({"title": _clean(c.get("title")), "link": link, "when": _when(c.get("pubDate") or c.get("displayTime")),
                        "src": (c.get("provider") or {}).get("displayName") or "Yahoo"})
        else:
            ts = it.get("providerPublishTime")
            out.append({"title": _clean(it.get("title")), "link": it.get("link", ""),
                        "when": datetime.fromtimestamp(ts, KST) if ts else None, "src": it.get("publisher") or "Yahoo"})
    return [x for x in out if x["title"]]


def kis_news(code="", n=40):
    """한국투자증권 종목 뉴스 제목(조회용). 링크는 없음. code가 비면 전체."""
    from sources import kis
    b = kis.get(kis._ALLOWED + "news-title", "FHKST01011800",
                {"FID_NEWS_OFER_ENTP_CODE": "", "FID_COND_MRKT_CLS_CODE": "", "FID_INPUT_ISCD": code,
                 "FID_TITL_CNTT": "", "FID_INPUT_DATE_1": "", "FID_INPUT_HOUR_1": "",
                 "FID_RANK_SORT_CLS_CODE": "", "FID_INPUT_SRNO": ""})
    out = []
    rows = b.get("output") or []
    for r in (rows if isinstance(rows, list) else [rows])[:n]:
        dt, tm = r.get("data_dt", ""), (r.get("data_tm", "") or "000000").ljust(6, "0")
        try:
            when = datetime.strptime(dt + tm, "%Y%m%d%H%M%S").replace(tzinfo=KST)
        except ValueError:
            when = None
        title = _clean(r.get("hts_pbnt_titl_cntt"))
        if title:
            out.append({"title": title, "link": "", "when": when, "src": (r.get("dorg") or "").strip() or "한투 뉴스"})
    return out
