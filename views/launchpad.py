"""Launchpad 실데이터 패널: 지수·금리/환율/원자재·관심종목·일정·핵심 뉴스.

기존 수집·캐시를 재사용한다. 가격 이력은 최근 10일치를 묶음 요청 1회로 받아
15분 캐시하고(실패분은 캐시하지 않음), 일정은 3번 경제 캘린더의 build_events,
뉴스는 7번의 load_feeds(15분 캐시),
미국 2년 금리는 2번 금리·채권의 FRED 캐시를 쓴다. 패널마다 실패를 격리한다.
"""
import html
import time
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from config.watchlist import DEFAULT
from core.secrets import scrub
from core.ui import show_table

INDICES = [("^GSPC", "S&P 500"), ("^IXIC", "NASDAQ"), ("^DJI", "DOW"),
           ("^KS11", "KOSPI"), ("^KQ11", "KOSDAQ"), ("^VIX", "VIX")]
# (Yahoo 코드, 이름, 단위) — 미국 2년 금리는 FRED(DGS2)로 따로 붙임
RATES_FX = [("^TNX", "미국 10년 금리", "%"), ("KRW=X", "원/달러", "원"),
            ("DX-Y.NYB", "달러인덱스", ""), ("CL=F", "WTI 유가", "$"), ("GC=F", "금", "$")]
WATCH_MAX = 8


def _watch_symbols():
    raw = st.session_state.get("earn_tickers")
    if raw:
        syms = [x.strip().upper() for x in str(raw).split(",") if x.strip()]
        if syms:
            return syms[:WATCH_MAX]
    return [s for s, _ in DEFAULT][:WATCH_MAX]


_HIST_CACHE = {}          # sym -> (조회 시각, 종가 표). 성공한 것만 넣는다.
_HIST_TTL = 15 * 60


def _batch_histories(symbols):
    """여러 종목을 Yahoo에 한 번의 묶음 요청으로 조회한다(최근 10일치면 충분).

    종목마다 따로, 그것도 2년치를 8개씩 병렬로 부르면 첫 화면을 열 때
    요청이 몰려 Yahoo가 일부를 막고, 그 빈 결과가 캐시에 남아 새로고침해도
    한동안 비어 보인다. 묶음 요청 1회로 줄이는 것이 핵심이다.
    """
    import yfinance as yf
    df = yf.download(list(symbols), period="10d", interval="1d",
                     group_by="ticker", auto_adjust=True,
                     progress=False, threads=False)
    out = {}
    if df is None or df.empty:
        return out
    for sym in symbols:
        try:
            sub = df[sym] if isinstance(df.columns, pd.MultiIndex) else df
        except KeyError:
            continue
        if "Close" not in sub:
            continue
        sub = sub[["Close"]].dropna(subset=["Close"]).copy()
        sub.index = pd.to_datetime(sub.index).tz_localize(None).normalize()
        if len(sub) >= 2:
            out[sym] = sub
    return out


def _histories(symbols):
    """종목별 최근 종가 이력. 실패한 종목은 빈 표로 두고 캐시하지 않는다.

    실패를 캐시하면 일시적인 제한이 풀린 뒤에도 새로고침할 때마다 빈칸이
    남으므로, 성공한 종목만 15분 캐시하고 실패분은 다음 조회에서 다시 시도한다.
    묶음 요청에서 빠진 종목은 한 번씩 순서대로 재시도한다.
    """
    now = time.time()
    out, need = {}, []
    for sym in symbols:
        hit = _HIST_CACHE.get(sym)
        if hit and now - hit[0] < _HIST_TTL:
            out[sym] = hit[1]
        else:
            need.append(sym)
    if need:
        try:
            got = _batch_histories(need)
        except Exception:
            got = {}
        missing = [s for s in need if s not in got]
        if missing:
            from sources.yahoo import price_history
            for sym in missing:
                try:
                    h = price_history(sym, "10d")
                except Exception:
                    continue
                if h is not None and len(h) >= 2:
                    got[sym] = h
        for sym, h in got.items():
            _HIST_CACHE[sym] = (now, h)
            out[sym] = h
        for sym in need:
            out.setdefault(sym, pd.DataFrame())
    return out


def _last_two(h):
    """(최근 종가, 전일 종가, 기준일 글자) 또는 None."""
    if h is None or len(h) < 2:
        return None
    return float(h["Close"].iloc[-1]), float(h["Close"].iloc[-2]), h.index[-1].strftime("%Y-%m-%d")


def _pct(cur, prev):
    return f"{(cur / prev - 1) * 100:+.2f}%" if prev else "-"


def _panel(title, body):
    st.markdown(f"#### {title}")
    try:
        body()
    except Exception as e:
        st.caption(f"자료를 받지 못했습니다: {scrub(f'{type(e).__name__}: {e}')[:120]}")


def _indices(hist):
    rows, asof = [], ""
    for sym, name in INDICES:
        got = _last_two(hist.get(sym))
        if got:
            cur, prev, day = got
            asof = max(asof, day)
            rows.append({"지수": name, "값": f"{cur:,.2f}", "전일 대비": _pct(cur, prev)})
        else:
            rows.append({"지수": name, "값": "-", "전일 대비": "-"})
    show_table(pd.DataFrame(rows))
    st.caption(f"기준 {asof or '-'} 종가 · Yahoo (장중에는 지연 시세일 수 있음)")


def _rates_fx(hist):
    rows, asof = [], ""
    for sym, name, unit in RATES_FX:
        got = _last_two(hist.get(sym))
        if not got:
            rows.append({"항목": name, "값": "-", "전일 대비": "-"})
            continue
        cur, prev, day = got
        asof = max(asof, day)
        if unit == "%":
            rows.append({"항목": name, "값": f"{cur:.2f}%", "전일 대비": f"{(cur - prev) * 100:+.0f}bp"})
        elif unit == "원":
            rows.append({"항목": name, "값": f"{cur:,.1f}원", "전일 대비": _pct(cur, prev)})
        elif unit == "$":
            rows.append({"항목": name, "값": f"${cur:,.2f}", "전일 대비": _pct(cur, prev)})
        else:
            rows.append({"항목": name, "값": f"{cur:,.2f}", "전일 대비": _pct(cur, prev)})
    # 미국 2년 금리: Yahoo에 직접 코드가 없어 2번 탭과 같은 FRED(DGS2) 사용
    try:
        from views import rates as R
        start = (date.today() - timedelta(days=90)).isoformat()
        s = R._get("fred", "DGS2", start).dropna()
        if len(s) >= 2:
            cur, prev = float(s.iloc[-1]), float(s.iloc[-2])
            rows.insert(1, {"항목": "미국 2년 금리", "값": f"{cur:.2f}%",
                            "전일 대비": f"{(cur - prev) * 100:+.0f}bp"})
            asof = max(asof, s.index[-1].strftime("%Y-%m-%d"))
    except Exception:
        pass
    show_table(pd.DataFrame(rows))
    st.caption(f"기준 {asof or '-'} · Yahoo, 미국 2년 금리는 FRED(DGS2)")


def _watch(hist, symbols):
    from views import earnings as E
    rows, asof = [], ""
    for sym in symbols:
        got = _last_two(hist.get(sym))
        name = E.name_of(sym)
        if not got:
            rows.append({"종목": sym, "이름": name, "가격": "-", "전일 대비": "-"})
            continue
        cur, prev, day = got
        asof = max(asof, day)
        price = f"{cur:,.0f}원" if E.is_krw(sym) else f"${cur:,.2f}"
        rows.append({"종목": sym, "이름": name, "가격": price, "전일 대비": _pct(cur, prev)})
    show_table(pd.DataFrame(rows))
    st.caption(f"기준 {asof or '-'} 종가 · Yahoo · 상위 {len(symbols)}종목 · "
               "종목 상세는 명령줄에 `NVDA DES`처럼 입력")


def _calendar():
    from views import calendar as CAL
    today = CAL.today_kst()
    df, err = CAL.build_events(today, today + timedelta(days=1))
    if df is None or df.empty:
        st.caption("오늘·내일 예정된 주요 일정이 없습니다.")
    else:
        for _, r in df.head(6).iterrows():
            when = "오늘" if r["날짜"] == today else "내일"
            st.markdown(f"- **{when} {r['시각']}** [{r['국가']}] {r['일정']} "
                        f"{'★' * int(r['중요도'])}")
    st.caption("한국시간 · 3번 경제 캘린더와 같은 일정" + (f" · FRED 보충 실패: {err}" if err else ""))


def _news():
    from views import news as NV
    df, _diag = NV.load_feeds()
    if df is None or df.empty:
        st.caption("헤드라인을 받지 못했습니다.")
        return
    for _, r in df.head(5).iterrows():
        title = html.escape(str(r["제목"]))
        link = str(r.get("링크") or "")
        when = r["시각"].strftime("%m-%d %H:%M") if pd.notna(r.get("시각")) else "-"
        head = f"[{title}]({link})" if link.startswith("http") else title
        st.markdown(f"- {head}  \n  <span style='color:#808495;font-size:0.82rem'>"
                    f"{html.escape(str(r['언론사']))} · {when}</span>", unsafe_allow_html=True)
    st.caption("7번 뉴스·브리핑과 같은 헤드라인 · 15분 캐시")


def panels():
    """Launchpad 상단 실데이터 패널 묶음. 패널 단위로 실패를 격리한다."""
    symbols = _watch_symbols()
    need = [s for s, _ in INDICES] + [s for s, _, _ in RATES_FX] + symbols
    try:
        hist = _histories(sorted(set(need)))
    except Exception:
        hist = {}
    c1, c2, c3 = st.columns(3)
    with c1:
        _panel("주요 지수 · WEI", lambda: _indices(hist))
    with c2:
        _panel("금리 · 환율 · 원자재", lambda: _rates_fx(hist))
    with c3:
        _panel("오늘의 일정 · ECO", _calendar)
    c4, c5 = st.columns([3, 2])
    with c4:
        _panel("관심종목 모니터 · W", lambda: _watch(hist, symbols))
    with c5:
        _panel("핵심 뉴스 · TOP", _news)
