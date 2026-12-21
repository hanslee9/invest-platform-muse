"""8번 관심종목: 내 종목의 가격·기간별 등락을 한 표에, 지수와 수익률 비교, 종목 하나를 고르면
실적 일정·밸류에이션·애널리스트·기관(외국인) 보유·최근 뉴스를 한 화면에 모아 봄.
가격은 Yahoo(일별 종가), 국내 종목 현재가·전일 대비는 한국투자증권."""
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import altair as alt
import pandas as pd
import streamlit as st

from config.benchmarks import BENCHMARKS
from config.watchlist import DEFAULT
from core.loaded import apply_loaded
from core.secrets import scrub
from core.ui import ACCENT, NEG, card, line_chart, memo_box, show_table
from sources.yahoo import _num, holders, price_history
from views import earnings as E
from views import news as NV
from views import valuation as V

_CACHE = {}
_TTL = 15 * 60
PERIODS = [("1주", {"days": 7}), ("1개월", {"months": 1}), ("3개월", {"months": 3}),
           ("6개월", {"months": 6}), ("연초 이후", {"ytd": True}), ("1년", {"years": 1})]
BENCH_NAME = dict(BENCHMARKS)


def _cached(key, fn, ttl=_TTL, ok=lambda v: True):
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < hit[2]:
        return hit[1]
    v = fn()
    _CACHE[key] = (time.time(), v, ttl if ok(v) else 300)
    return v


def _hist(sym):
    return _cached(("hist", sym), lambda: price_history(sym, "2y"), ok=lambda h: not h.empty)


# ─────────────────────────────────────────────
# 계산
# ─────────────────────────────────────────────
def ref_close(h, last, days=None, months=None, years=None, ytd=False):
    """기준일(오늘 기준 n일·n개월 전, 또는 지난해 마지막 거래일) 이전의 마지막 종가."""
    if ytd:
        before = h[h.index < pd.Timestamp(last.year, 1, 1)]
    else:
        ref = last - pd.DateOffset(days=days or 0, months=months or 0, years=years or 0)
        before = h[h.index <= ref]
    return float(before["Close"].iloc[-1]) if len(before) else None


def stock_row(sym, h, kp):
    """한 종목의 가격·등락. kp는 한투 현재가 자료(국내 종목만)."""
    row = {"sym": sym, "src": "Yahoo", "price": None, "d1": None, "asof": None, "vol_x": None, "err": None}
    if h is None or h.empty:
        row["err"] = "가격을 받지 못함"
        return row
    last = h.index[-1]
    cur = float(h["Close"].iloc[-1])
    prev = float(h["Close"].iloc[-2]) if len(h) > 1 else None
    row.update(price=cur, asof=last.strftime("%Y-%m-%d"), d1=(cur / prev - 1) * 100 if prev else None)
    kis_px = _num(kp.get("stck_prpr")) if kp else None
    if kis_px and abs(kis_px / cur - 1) > 0.3:        # 한투 현재가와 Yahoo 종가가 너무 다르면(분할 등) Yahoo만 씀
        row["err"] = f"한투 현재가 {kis_px:,.0f}와 Yahoo 종가 {cur:,.0f}가 크게 달라 Yahoo만 씀"
        kis_px = None
    if kis_px:
        row.update(price=_num(kp["stck_prpr"]), d1=_num(kp.get("prdy_ctrt")), src="한투(현재가)·Yahoo(기간)",
                   asof=date.today().strftime("%Y-%m-%d") + " 조회")
        cur = row["price"]
    for name, kw in PERIODS:
        r = ref_close(h, last, **kw)
        row[name] = (cur / r - 1) * 100 if r else None
    vol = h["Volume"]
    if len(vol) > 21 and vol.iloc[-21:-1].mean() > 0:
        row["vol_x"] = float(vol.iloc[-1] / vol.iloc[-21:-1].mean())
    return row


def load_prices(symbols):
    def one(sym):
        t0 = time.time()
        try:
            h = _hist(sym)
            err = None
        except Exception as e:
            h, err = pd.DataFrame(columns=["Close", "Volume"]), f"{type(e).__name__}: {scrub(e)[:100]}"
        kp = (E.kr_data(sym).get("price") or {}) if E.is_krw(sym) else {}
        r = stock_row(sym, h, kp)
        if err:
            r["err"] = err
        return sym, h, r, round(time.time() - t0, 1)

    hists, rows, timing = {}, {}, {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        for sym, h, r, sec in ex.map(one, symbols):
            hists[sym], rows[sym], timing[sym] = h, r, sec
    return hists, rows, timing


def load_bench():
    out = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        for code, h in zip([c for c, _ in BENCHMARKS], ex.map(lambda c: _safe_hist(c), [c for c, _ in BENCHMARKS])):
            out[code] = h
    return out


def _safe_hist(code):
    try:
        return _hist(code)
    except Exception:
        return pd.DataFrame(columns=["Close", "Volume"])


def bench_for(sym):
    return "^KS11" if E.is_krw(sym) else "^GSPC"


# ─────────────────────────────────────────────
# 화면 조각
# ─────────────────────────────────────────────
def kpis(rows, bench_rows, data, today):
    c = st.columns(4)
    ok = [r for r in rows.values() if r["d1"] is not None]
    up = sum(r["d1"] > 0 for r in ok)
    dn = sum(r["d1"] < 0 for r in ok)
    avg = sum(r["d1"] for r in ok) / len(ok) if ok else None
    sp, ks = bench_rows.get("^GSPC", {}).get("d1"), bench_rows.get("^KS11", {}).get("d1")
    card(c[0], "최근 거래일 등락", f"오름 {up} · 내림 {dn}", f"평균 {avg:+.2f}%" if avg is not None else None,
         f"S&P 500 {sp:+.2f}% · 코스피 {ks:+.2f}%" if sp is not None and ks is not None else "지수 자료 없음",
         delta_num=avg)
    m = [r for r in rows.values() if r.get("1개월") is not None]
    if m:
        best = max(m, key=lambda r: r["1개월"])
        worst = min(m, key=lambda r: r["1개월"])
        card(c[1], "1개월 가장 많이 오른 종목", E.name_of(best["sym"]), f"{best['1개월']:+.1f}%", "최근 거래일 종가 기준",
             delta_num=best["1개월"])
        card(c[2], "1개월 가장 많이 내린 종목", E.name_of(worst["sym"]), f"{worst['1개월']:+.1f}%", "최근 거래일 종가 기준",
             delta_num=worst["1개월"])
    else:
        card(c[1], "1개월 가장 많이 오른 종목", "-")
        card(c[2], "1개월 가장 많이 내린 종목", "-")
    nxt = sorted((d, s) for s, b in data.items() for d, _ in [E.next_date(b, today)] if d and d >= today)
    if nxt:
        d, s = nxt[0]
        card(c[3], "다음 실적 발표", f"{E.name_of(s)} {d.month}/{d.day}", f"{(d - today).days}일 뒤",
             "Yahoo Finance 일정 · 4번 탭과 같은 자료")
    else:
        card(c[3], "다음 실적 발표", "-", None, "Yahoo Finance 일정")


def price_table(rows, symbols):
    recs = []
    for s in symbols:
        r = rows[s]
        rec = {"종목": E.name_of(s), "현재가": E.fmt_price(r["price"], s), "1일(%)": r["d1"]}
        for name, _ in PERIODS:
            rec[f"{name}(%)"] = r.get(name)
        rec["거래량(20일 평균의 배)"] = r["vol_x"]
        rec["가격 기준"] = r["asof"] or "-"
        rec["받은 곳"] = r["src"]
        recs.append(rec)
    show_table(pd.DataFrame(recs))
    st.caption("기간 등락 = 현재가 ÷ 그 기간 전 마지막 거래일 종가 − 1. 배당·분할 반영 가격(Yahoo). "
               "국내 종목 현재가·1일 등락은 한국투자증권 값입니다. 장 마감 뒤에는 거래소 종가와 몇백 원 다를 수 있습니다"
               "(예: 12-18 삼성전자 한투 177,800원, 거래소 종가 178,100원).")


def heatmap(rows, symbols):
    cols = ["1일"] + [n for n, _ in PERIODS]
    long = []
    for s in symbols:
        r = rows[s]
        for cname in cols:
            v = r.get("d1") if cname == "1일" else r.get(cname)
            if v is not None:
                long.append({"종목": E.name_of(s), "기간": cname, "등락(%)": round(v, 1), "글": f"{v:+.1f}"})
    if not long:
        st.caption("가격을 받지 못했습니다.")
        return
    df = pd.DataFrame(long)
    m = max(5.0, float(df["등락(%)"].abs().quantile(0.9)))
    hover = alt.selection_point(on="pointerover", fields=["종목", "기간"], empty=False, clear="pointerout")
    base = alt.Chart(df).encode(x=alt.X("기간:N", sort=cols, title=None, axis=alt.Axis(labelAngle=0, orient="top")),
                                y=alt.Y("종목:N", sort=[E.name_of(s) for s in symbols], title=None))
    rect = base.mark_rect(stroke="white").encode(
        color=alt.Color("등락(%):Q", scale=alt.Scale(domain=[-m, 0, m], range=[NEG, "#f4f4f4", ACCENT], clamp=True),
                        legend=alt.Legend(title="등락(%)", orient="bottom")),
        opacity=alt.condition(hover, alt.value(1), alt.value(0.85)),
        tooltip=[alt.Tooltip("종목:N"), alt.Tooltip("기간:N"), alt.Tooltip("등락(%):Q", format="+.1f")],
    ).add_params(hover)
    text = base.mark_text(fontSize=12).encode(
        text="글:N",
        color=alt.condition(f"abs(datum['등락(%)']) > {m * 0.6}", alt.value("white"), alt.value("#31333f")))
    st.altair_chart((rect + text).properties(height=34 * len(symbols) + 40), width="stretch")


def compare_chart(hists, bench, symbols):
    labels = ["1개월", "3개월", "6개월", "연초 이후", "1년"]
    pick = st.segmented_control("기간", labels, default="3개월", key="watch_period") or "3개월"
    kw = dict(PERIODS)[pick]
    a, b = st.columns([3, 2])
    names = [E.name_of(s) for s in symbols]
    chosen = a.multiselect("종목", names, default=names, key="watch_lines")
    benches = b.multiselect("비교 지수", [n for _, n in BENCHMARKS], default=["S&P 500", "코스피"], key="watch_bench")
    series = {}
    items = [(s, E.name_of(s), hists.get(s)) for s in symbols if E.name_of(s) in chosen]
    items += [(c, n, bench.get(c)) for c, n in BENCHMARKS if n in benches]
    for code, name, h in items:
        if h is None or h.empty:
            continue
        last = h.index[-1]
        if kw.get("ytd"):
            start = h[h.index < pd.Timestamp(last.year, 1, 1)].index
            start = start[-1] if len(start) else h.index[0]
        else:
            ref = last - pd.DateOffset(days=kw.get("days", 0), months=kw.get("months", 0), years=kw.get("years", 0))
            prior = h[h.index <= ref].index
            start = prior[-1] if len(prior) else h.index[0]
        c = h.loc[h.index >= start, "Close"]
        if len(c) > 1:
            series[name] = c / c.iloc[0] * 100
    if not series:
        st.caption("가격을 받지 못했습니다.")
        return
    df = pd.DataFrame(series).sort_index()
    line_chart(df, f"{pick} 전 = 100", rule=100, height=340)
    st.caption("각 종목·지수의 시작일 종가를 100으로 맞춘 값. 미국과 한국은 쉬는 날이 달라 선이 끊겨 보일 수 있습니다. "
               "선이 많으면 위에서 종목·지수를 골라 줄이세요.")


# ─────────────────────────────────────────────
# 종목 한눈에 보기
# ─────────────────────────────────────────────
def kr_foreign(kp):
    held, listed = _num(kp.get("frgn_hldn_qty")), _num(kp.get("lstn_stcn"))
    return held / listed * 100 if held and listed else None


def one_view(sym, row, b, today):
    info = V._info(sym)
    v = V.stock_row(sym, info, b)
    kr = E.is_krw(sym)
    c = st.columns(3)
    card(c[0], "현재가", E.fmt_price(row["price"], sym),
         f"{row['d1']:+.2f}% (전 거래일 대비)" if row["d1"] is not None else None,
         f"{row['asof'] or '-'} · {row['src']}", delta_num=row["d1"])
    if v.get("pos52") is not None:
        card(c[1], "52주 범위에서 위치", f"{v['pos52']:.0f}%", f"최저 {E.fmt_price(v['lo'], sym)} ~ 최고 {E.fmt_price(v['hi'], sym)}",
             "0% = 52주 최저, 100% = 최고 · " + ("한투" if kr else "Yahoo"))
    else:
        card(c[1], "52주 범위에서 위치", "-")
    d, est = E.next_date(b, today)
    e0q = V.est_eps(b, "0q")
    eps_txt = f"이번 분기 EPS 예상 {E.fmt_eps(e0q, sym)}" if e0q is not None else None
    card(c[2], "다음 실적 발표", f"{d.year}-{d.month:02d}-{d.day:02d}" if d else "-",
         eps_txt, ("예상 날짜" if est else "회사 발표 날짜") + " · Yahoo" if d else "Yahoo 일정 없음")

    c = st.columns(3)
    card(c[0], "PER (최근 12개월 / 내년 예상)",
         f"{V.fx(v['per_t'])} / {V.fx(v['per1'])}", f"PBR {V.fx(v['pbr'], 2)}" if v.get("pbr") else None,
         ("최근 4개 분기 이익(Yahoo) 기준, 5번 탭과 같은 계산" if kr else "Yahoo 이익·예상치 기준, 5번 탭과 같은 계산"))
    if kr:
        ks, _ = E.kis_opinion_summary(sym)
        if ks:
            up = (ks["평균 목표가"] / row["price"] - 1) * 100 if ks.get("평균 목표가") and row["price"] else None
            card(c[1], "증권사 의견 (90일)", f"매수 {ks['매수']} / {ks['건수']}건",
                 f"평균 목표가 {E.fmt_price(ks['평균 목표가'], sym)} ({up:+.1f}% 여력)" if up is not None else None,
                 "한국투자증권 투자의견 자료", delta_num=up)
        else:
            card(c[1], "증권사 의견 (90일)", "-", None, "한투 의견을 받지 못함")
        kp = E.kr_data(sym).get("price") or {}
        fr = kr_foreign(kp)
        card(c[2], "외국인 보유 비율", f"{fr:.1f}%" if fr is not None else "-", None, "보유 주식 ÷ 상장 주식 · 한투, 6번 탭과 같은 계산")
    else:
        r = E.rec_counts(b)
        tgt = v.get("tgt")
        up = (tgt / row["price"] - 1) * 100 if tgt and row["price"] else None
        if r and r["합계"]:
            card(c[1], "애널리스트 의견 (이번 달)", f"매수 {r['강력매수'] + r['매수']} / {r['합계']}명",
                 f"평균 목표가 {E.fmt_price(tgt, sym)} ({up:+.1f}% 여력)" if up is not None else None,
                 "Yahoo Finance 집계", delta_num=up)
        else:
            card(c[1], "애널리스트 의견 (이번 달)", "-", None, "Yahoo 자료 없음")
        try:
            hd = _cached(("yh", sym), lambda: holders(sym), ttl=60 * 60 * 12, ok=lambda x: x.get("inst_pct") is not None)
        except Exception:
            hd = {}
        ip = hd.get("inst_pct")
        card(c[2], "기관 보유 비율", f"{ip * 100:.1f}%" if ip is not None else "-",
             f"기관 {hd['inst_count']:,.0f}곳" if hd.get("inst_count") else None, "Yahoo Finance · 6번 탭과 같은 자료")

    st.markdown("**최근 뉴스** · 7번 탭과 같은 자료")
    df, errs = NV.stock_news(sym)
    x = NV.within(df, 72)
    if not x.empty:
        x = x.assign(언론사=[a if a == bb else f"{a} · {bb}" for a, bb in zip(x["언론사"], x["받은 곳"])])
    NV.lines(x, n=6, mark_alert=True)
    if errs:
        st.caption("받지 못한 곳: " + " / ".join(errs))


# ─────────────────────────────────────────────
# 메모
# ─────────────────────────────────────────────
RULES = """- 🔴 최근 거래일에 5% 넘게 내렸거나, 52주 범위의 아래 5% 안(최저가 근처)에 있으면 적습니다.
- 🟠 1개월 동안 10% 넘게 내렸거나, 거래량이 20일 평균의 2배를 넘었거나, 실적 발표가 7일 안에 있으면 적습니다.
- 🔵 52주 범위의 위 5% 안(최고가 근처)에 있거나, 1개월 등락이 같은 시장 지수(미국 S&P 500, 국내 코스피)보다 10%p 넘게 차이 나면 적습니다."""


def memos(rows, bench_rows, data, symbols, today):
    notes = []
    for s in symbols:
        r, n = rows[s], E.name_of(s)
        v = V.stock_row(s, V._info(s), data.get(s))
        if r["d1"] is not None and r["d1"] <= -5:
            notes.append(("warn", f"**{n}** 최근 거래일 {r['d1']:+.1f}%"))
        if v.get("pos52") is not None and v["pos52"] <= 5:
            notes.append(("warn", f"**{n}** 52주 최저가 근처 (범위의 {v['pos52']:.0f}%)"))
        if r.get("1개월") is not None and r["1개월"] <= -10:
            notes.append(("watch", f"**{n}** 1개월 {r['1개월']:+.1f}%"))
        if r["vol_x"] is not None and r["vol_x"] >= 2:
            notes.append(("watch", f"**{n}** 거래량이 20일 평균의 {r['vol_x']:.1f}배"))
        d, _ = E.next_date(data.get(s) or {}, today)
        if d and 0 <= (d - today).days <= 7:
            notes.append(("watch", f"**{n}** 실적 발표 {d.month}/{d.day} ({(d - today).days}일 뒤)"))
        if v.get("pos52") is not None and v["pos52"] >= 95:
            notes.append(("info", f"**{n}** 52주 최고가 근처 (범위의 {v['pos52']:.0f}%)"))
        bm = bench_rows.get(bench_for(s), {}).get("1개월")
        if r.get("1개월") is not None and bm is not None and abs(r["1개월"] - bm) >= 10:
            notes.append(("info", f"**{n}** 1개월 {r['1개월']:+.1f}%로 {BENCH_NAME[bench_for(s)]}({bm:+.1f}%)와 "
                                  f"{r['1개월'] - bm:+.1f}%p 차이"))
    order = {"warn": 0, "watch": 1, "info": 2}
    return sorted(notes, key=lambda x: order[x[0]])


# ─────────────────────────────────────────────
# 화면
# ─────────────────────────────────────────────
def render():
    apply_loaded(st.session_state, "watch_tickers", "watch_pick", pick_as_name=True)
    default = st.session_state.get("earn_tickers") or ", ".join(s for s, _ in DEFAULT)
    raw = st.text_input("관심 종목 (4번과 같은 형식, 쉼표로 구분)", value=default, key="watch_tickers")
    symbols = list(dict.fromkeys(x.strip().upper() for x in raw.split(",") if x.strip()))[:20]
    if not symbols:
        st.info("관심 종목을 하나 이상 적어 주세요.")
        return
    today = date.today()

    with st.spinner("가격과 종목 자료를 불러오는 중... (처음에는 30초 정도 걸릴 수 있습니다)"):
        hists, rows, timing = load_prices(symbols)
        bench = load_bench()
        bench_rows = {c: stock_row(c, h, {}) for c, h in bench.items()}
        data, _ = E.load(symbols)

    kpis(rows, bench_rows, data, today)

    st.markdown("---")
    st.markdown("**① 가격과 기간별 등락** · 마이너스는 붉은 글씨")
    price_table(rows, symbols)
    with st.expander("비교용 지수 등락"):
        recs = [{"지수": BENCH_NAME[c], "현재": f"{r['price']:,.2f}" if r["price"] else "-", "1일(%)": r["d1"],
                 **{f"{n}(%)": r.get(n) for n, _ in PERIODS}, "기준일": r["asof"] or "-"} for c, r in bench_rows.items()]
        show_table(pd.DataFrame(recs))

    st.markdown("---")
    st.markdown("**② 한눈에 보는 등락 지도** · 칸에 마우스를 올리면 값이 뜸")
    heatmap(rows, symbols)

    st.markdown("---")
    st.markdown("**③ 수익률 비교** · 시작일을 100으로 맞춤")
    compare_chart(hists, bench, symbols)

    st.markdown("---")
    st.markdown("**④ 종목 하나 자세히** · 다른 탭의 핵심 수치를 한 화면에")
    names = {E.name_of(s): s for s in symbols}
    pick = st.segmented_control("종목", list(names), default=list(names)[0], key="watch_pick") or list(names)[0]
    one_view(names[pick], rows[names[pick]], data.get(names[pick]) or {}, today)

    st.markdown("---")
    st.markdown("**메모 (자동)**")
    memo_box(memos(rows, bench_rows, data, symbols, today), RULES)

    with st.expander("진단: 종목별로 받은 결과"):
        diag = pd.DataFrame([{"종목": E.name_of(s), "코드": s, "가격 받은 곳": rows[s]["src"], "가격 기준": rows[s]["asof"] or "-",
                              "일별 가격 수": len(hists.get(s, [])), "걸린 시간(초)": timing.get(s), "오류": rows[s]["err"] or ""}
                             for s in symbols])
        show_table(diag)
    st.caption("출처: Yahoo Finance(일별 종가·거래량·실적 일정·애널리스트·기관 보유, yfinance), 한국투자증권 Open API(국내 현재가·"
               "투자의견·외국인 보유), 뉴스는 7번 탭과 같은 출처. 미국 종목 가격은 실시간이 아닌 최근 거래일 종가입니다.")
