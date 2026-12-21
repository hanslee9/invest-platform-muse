"""5번 밸류에이션: 시장 전체가 장기 평균 대비 어디쯤인지, 주식 기대수익률(이익수익률)과 금리 비교,
관심 종목 PER·PBR 등 비교."""
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import altair as alt
import pandas as pd
import streamlit as st

from config.watchlist import DEFAULT
from core.loaded import apply_loaded
from core.secrets import scrub
from core.ui import ACCENT, NEG, card, line_chart, memo_box, red_neg, show_table
from sources.fred import fred_series
from sources.yahoo import _num, quote_info
from views import earnings as E

_CACHE = {}
_TTL = 60 * 60 * 6

# 시장 전체 장기 지표 (FRED, 분기)
MARKET_SERIES = {
    "equity": ("NCBEILQ027S", "미국 비금융기업 주식 시가총액(백만 달러)"),
    "gdp": ("GDP", "미국 명목 GDP(10억 달러, 연율)"),
    "networth": ("TNWMVBSNNCB", "미국 비금융기업 순자산(백만 달러)"),
}
RATE_SERIES = {
    "us10": ("DGS10", "미국 국채 10년"),
    "us10real": ("DFII10", "미국 10년 실질금리(물가연동국채)"),
    "kr10": ("IRLTLT01KRM156N", "한국 국채 10년(월평균, OECD)"),
}
# 시장 대표 ETF (Yahoo가 ETF 보유 종목 기준 PER을 줌)
MARKET_ETF = [("SPY", "미국 S&P 500", "us10"), ("EWY", "한국 MSCI Korea", "kr10")]


# ─────────────────────────────────────────────
# 자료 불러오기
# ─────────────────────────────────────────────
def _cached(key, fn, ttl=_TTL):
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < hit[2]:
        return hit[1]
    v = fn()
    _CACHE[key] = (time.time(), v, ttl)
    return v


def _info(sym):
    hit = _CACHE.get(("info", sym))
    if hit and time.time() - hit[0] < hit[2]:
        return hit[1]
    v = quote_info(sym)
    thin = v.get("trailingPE") is None and v.get("priceToBook") is None and v.get("marketCap") is None
    _CACHE[("info", sym)] = (time.time(), v, 600 if thin else _TTL)
    return v


def load_market():
    jobs = [(k, "fred", code, "1945-01-01") for k, (code, _) in MARKET_SERIES.items()]
    jobs += [(k, "fred", code, "2015-01-01") for k, (code, _) in RATE_SERIES.items()]
    jobs += [(sym, "info", sym, None) for sym, _, _ in MARKET_ETF]

    def one(job):
        name, kind, code, start = job
        t0 = time.time()
        try:
            if kind == "fred":
                v = _cached(("fred", code, start), lambda: fred_series(code, start))
            else:
                v = _info(code)
            return name, v, None, time.time() - t0
        except Exception as e:
            return name, None, f"{type(e).__name__}: {scrub(e)[:100]}", time.time() - t0

    out, errs, timing = {}, {}, {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        for name, v, err, sec in ex.map(one, jobs):
            out[name], timing[name] = v, round(sec, 1)
            if err:
                errs[name] = err
    return out, errs, timing


def load_stocks(symbols):
    def one(sym):
        t0 = time.time()
        try:
            return sym, _info(sym), None, time.time() - t0
        except Exception as e:
            return sym, {}, f"{type(e).__name__}: {scrub(e)[:100]}", time.time() - t0

    infos, errs, timing = {}, {}, {}
    with ThreadPoolExecutor(max_workers=3) as ex:
        for sym, v, err, sec in ex.map(one, symbols):
            infos[sym], timing[sym] = v, round(sec, 1)
            if err:
                errs[sym] = err
    bundles, _ = E.load(symbols)          # 4번과 같은 저장소를 씀 (애널리스트 EPS 예상)
    return infos, bundles, errs, timing


# ─────────────────────────────────────────────
# 계산
# ─────────────────────────────────────────────
def ratio_series(m):
    """시가총액/GDP(%)와 토빈 Q. 분기 날짜로 맞춤."""
    eq, gdp, nw = (m.get(k) for k in ("equity", "gdp", "networth"))
    out = {}
    if isinstance(eq, pd.Series) and isinstance(gdp, pd.Series) and not eq.empty and not gdp.empty:
        j = pd.concat([eq, gdp], axis=1, join="inner").dropna()
        out["buffett"] = (j.iloc[:, 0] / 1000 / j.iloc[:, 1] * 100).rename("시가총액/GDP")
    if isinstance(eq, pd.Series) and isinstance(nw, pd.Series) and not eq.empty and not nw.empty:
        j = pd.concat([eq, nw], axis=1, join="inner").dropna()
        j = j[j.iloc[:, 1] > 0]
        out["q"] = (j.iloc[:, 0] / j.iloc[:, 1]).rename("토빈 Q")
    return out


def position(s):
    """최근 값이 전체 기간에서 몇 % 위치인지, 평균·표준편차."""
    s = s.dropna()
    if s.empty:
        return None
    last = s.iloc[-1]
    return {"last": last, "date": s.index[-1], "mean": s.mean(), "std": s.std(),
            "pct": (s <= last).mean() * 100, "mean90": s[s.index >= "1990-01-01"].mean(),
            "start": s.index[0]}


def top_txt(p, s, start_year):
    if p["last"] >= s.max():
        return f"{start_year}년 이후 가장 높음"
    return f"{start_year}년 이후 상위 {max(100 - p['pct'], 1):.0f}%"


def latest(s):
    if not isinstance(s, pd.Series) or s.dropna().empty:
        return None, None
    s = s.dropna()
    return s.iloc[-1], s.index[-1]


def est_eps(b, period):
    est = b.get("estimate") if b else None
    if not isinstance(est, pd.DataFrame) or est.empty or period not in est.index:
        return None
    return _num(est.loc[period].get("avg"))


def ttm_eps(info, b):
    """최근 4개 분기 EPS 합 (Yahoo 분기 손익계산서). 없으면 순이익 합 ÷ 발행주식수."""
    inc = (b or {}).get("income")
    if not isinstance(inc, pd.DataFrame) or inc.empty:
        return None
    cols = sorted(inc.columns, reverse=True)[:4]
    if len(cols) < 4:
        return None
    for row in ("Diluted EPS", "Basic EPS"):
        if row in inc.index and inc.loc[row, cols].notna().all():
            return float(inc.loc[row, cols].sum())
    sh = info.get("sharesOutstanding")
    for row in ("Net Income Common Stockholders", "Net Income"):
        if sh and row in inc.index and inc.loc[row, cols].notna().all():
            return float(inc.loc[row, cols].sum()) / sh
    return None


def stock_row(sym, info, b):
    """종목 하나의 밸류에이션 수치."""
    kr = E.is_krw(sym)
    kp = (E.kr_data(sym).get("price") or {}) if kr else {}
    price = _num(kp.get("stck_prpr")) if kp.get("stck_prpr") else info.get("currentPrice")
    per_t = info.get("trailingPE")
    pbr = info.get("priceToBook")
    per_fy, src = None, "Yahoo"
    if kr:
        eps4 = ttm_eps(info, b)
        per_t = price / eps4 if price and eps4 and eps4 > 0 else None      # 최근 4개 분기 이익 기준
        if kp and _num(kp.get("per")):
            per_fy, src = _num(kp.get("per")), "한투(PBR·직전 결산 PER)·Yahoo"
            pbr = _num(kp.get("pbr")) or pbr
    e0, e1 = est_eps(b, "0y"), est_eps(b, "+1y")
    per0 = price / e0 if price and e0 and e0 > 0 else None
    per1 = price / e1 if price and e1 and e1 > 0 else None
    growth = (e1 / e0 - 1) * 100 if e0 and e1 and e0 > 0 else None
    peg = per1 / growth if per1 and growth and growth > 0 else None
    t = (b or {}).get("targets") or {}
    tgt = _num(t.get("mean"))
    if kr:
        ks, _ = E.kis_opinion_summary(sym)
        if ks and ks.get("평균 목표가"):
            tgt = ks["평균 목표가"]
    per_tgt = tgt / e1 if tgt and e1 and e1 > 0 else None
    mcap = info.get("marketCap")
    if kr and _num(kp.get("hts_avls")):
        mcap = _num(kp.get("hts_avls")) * 1e8                          # 억 원 → 원
    lo, hi = info.get("fiftyTwoWeekLow"), info.get("fiftyTwoWeekHigh")
    if kr and _num(kp.get("w52_lwpr")) and _num(kp.get("w52_hgpr")):
        lo, hi = _num(kp.get("w52_lwpr")), _num(kp.get("w52_hgpr"))
    pos52 = (price - lo) / (hi - lo) * 100 if price and lo and hi and hi > lo else None
    div = info.get("trailingAnnualDividendRate")      # 최근 12개월 실제 지급액 (예정 배당보다 덜 흔들림)
    dy = div / price * 100 if div and price else None
    roe = info.get("returnOnEquity")
    return {"sym": sym, "price": price, "mcap": mcap, "per_t": per_t, "per_fy": per_fy, "per0": per0, "per1": per1,
            "growth": growth, "peg": peg, "pbr": pbr, "psr": info.get("priceToSalesTrailing12Months"),
            "ev_ebitda": info.get("enterpriseToEbitda"), "roe": roe * 100 if roe is not None else None,
            "dy": dy, "tgt": tgt, "per_tgt": per_tgt, "lo": lo, "hi": hi, "pos52": pos52, "src": src,
            "e0": e0, "e1": e1}


def fmt_mcap(v, sym):
    if v is None:
        return "-"
    if E.is_krw(sym):
        return f"{v / 1e12:,.1f}조 원"
    return f"{v / 1e12:,.2f}조 달러" if v >= 1e12 else f"{v / 1e8:,.0f}억 달러"


def fx(v, digits=1, suffix=""):
    return "-" if v is None or pd.isna(v) else f"{v:,.{digits}f}{suffix}"


def fsign(v, digits=1, suffix=""):
    return "-" if v is None or pd.isna(v) else f"{v:+,.{digits}f}{suffix}"


# ─────────────────────────────────────────────
# 화면 조각
# ─────────────────────────────────────────────
def kpis(ratios, m, rows):
    cols = st.columns(4)
    b = position(ratios["buffett"]) if "buffett" in ratios else None
    if b:
        card(cols[0], "미국 시가총액/GDP", f"{b['last']:.0f}%",
             f"장기 평균 {b['mean']:.0f}%보다 {b['last'] - b['mean']:+.0f}%p",
             f"{b['date'].year}년 {b['date'].quarter}분기 · {top_txt(b, ratios['buffett'], b['start'].year)}",
             delta_num=b['last'] - b['mean'])
    else:
        card(cols[0], "미국 시가총액/GDP", "-")
    q = position(ratios["q"]) if "q" in ratios else None
    if q:
        card(cols[1], "미국 토빈 Q", f"{q['last']:.2f}", f"장기 평균 {q['mean']:.2f}",
             f"1보다 크면 자산 대비 비싸게 거래 · {top_txt(q, ratios['q'], q['start'].year)}")
    else:
        card(cols[1], "미국 토빈 Q", "-")
    spy = m.get("SPY") or {}
    us10, _ = latest(m.get("us10"))
    if spy.get("trailingPE") and us10 is not None:
        ey = 100 / spy["trailingPE"]
        card(cols[2], "S&P 500 이익수익률 − 미국 10년 금리", f"{ey - us10:+.2f}%p",
             f"이익수익률 {ey:.2f}% · 10년 국채 {us10:.2f}%", "마이너스면 국채 금리가 주식 이익수익률보다 높음",
             value_num=ey - us10)
    else:
        card(cols[2], "S&P 500 이익수익률 − 미국 10년 금리", "-")
    per1 = [r["per1"] for r in rows if r["per1"]]
    if per1:
        card(cols[3], "관심 종목 내년 예상 PER", f"{pd.Series(per1).median():.1f}배", None,
             f"종목들의 가운데 값 · {len(per1)}개 종목 · 애널리스트 내년 EPS 평균 기준")
    else:
        card(cols[3], "관심 종목 내년 예상 PER", "-")


def long_term(ratios):
    pick = st.segmented_control("지표", ["시가총액/GDP", "토빈 Q"], default="시가총액/GDP", key="val_long")
    key = "q" if pick == "토빈 Q" else "buffett"
    s = ratios.get(key)
    if s is None or s.empty:
        st.caption("자료를 불러오지 못했습니다.")
        return
    p = position(s)
    unit = "%" if key == "buffett" else ""
    df = pd.DataFrame({s.name: s, f"장기 평균({p['start'].year}~)": p["mean"],
                       "평균 + 1 표준편차": p["mean"] + p["std"], "평균 − 1 표준편차": p["mean"] - p["std"]})
    st.caption(f"{s.name} 분기별 추이 · 선에 마우스를 올리면 그 분기 값이 나옵니다")
    line_chart(df, s.name + (" (%)" if unit else ""), height=300)
    fmt = (lambda v: f"{v:.0f}%") if key == "buffett" else (lambda v: f"{v:.2f}")
    d = (p["last"] - p["mean"]) / p["std"] if p["std"] else 0
    n = len(s.dropna())
    rank = ("기록 전체에서 가장 높은 수준" if p["last"] >= s.max() else
            f"전체 {n}개 분기 중 상위 {max(100 - p['pct'], 1):.0f}%")
    vs90 = (p["last"] / p["mean90"] - 1) * 100
    txt = (f"**{p['date'].year}년 {p['date'].quarter}분기 {s.name}** 값은 {fmt(p['last'])}로, {p['start'].year}년 이후 평균 "
           f"{fmt(p['mean'])}보다 표준편차 {d:+.1f}배 위치이고, {rank}입니다. "
           f"1990년 이후 평균({fmt(p['mean90'])})과 비교하면 {abs(vs90):.0f}% {'높습니다' if vs90 >= 0 else '낮습니다'}.")
    st.markdown(red_neg(txt))
    if key == "buffett":
        st.caption("시가총액/GDP: 미국 비금융기업 주식 시가총액(연준 자금순환표 Z.1) ÷ 명목 GDP(BEA). "
                   "흔히 '버핏 지표'로 부르며, 수출·해외 매출 비중이 커지면서 장기적으로 오르는 경향이 있어 절대 기준보다 추세와 위치를 봅니다. "
                   "출처: FRED NCBEILQ027S, GDP")
    else:
        st.caption("토빈 Q: 미국 비금융기업 주식 시가총액 ÷ 순자산(시가 평가). 1보다 크면 자산을 새로 사는 값보다 주식이 비싸게 거래된다는 뜻. "
                   "출처: FRED NCBEILQ027S, TNWMVBSNNCB (연준 자금순환표 Z.1)")


def yield_vs_rates(m):
    rows = []
    for sym, label, rkey in MARKET_ETF:
        info = m.get(sym) or {}
        pe = info.get("trailingPE")
        r, rd = latest(m.get(rkey))
        ey = 100 / pe if pe else None
        rows.append({"시장": label, "기준 자료": f"{sym} ETF 보유 종목(Yahoo)", "PER(최근 12개월)": fx(pe, 1, "배"),
                     "이익수익률": fx(ey, 2, "%"), "비교 금리": RATE_SERIES[rkey][1] + (f" ({rd:%Y-%m})" if rd is not None and rkey == "kr10" else f" ({rd:%Y-%m-%d})" if rd is not None else ""),
                     "금리": fx(r, 2, "%"), "차이(이익수익률 − 금리)": fsign(None if ey is None or r is None else ey - r, 2, "%p")})
    pe = (m.get("SPY") or {}).get("trailingPE")
    rr, rd = latest(m.get("us10real"))
    if pe and rr is not None:
        rows.append({"시장": "미국 S&P 500 (실질 기준)", "기준 자료": "SPY ETF 보유 종목(Yahoo)", "PER(최근 12개월)": fx(pe, 1, "배"),
                     "이익수익률": fx(100 / pe, 2, "%"), "비교 금리": RATE_SERIES["us10real"][1] + f" ({rd:%Y-%m-%d})",
                     "금리": fx(rr, 2, "%"), "차이(이익수익률 − 금리)": fsign(100 / pe - rr, 2, "%p")})
    show_table(pd.DataFrame(rows))
    st.caption("이익수익률 = 1 ÷ PER. 주식을 지금 값에 사서 이익을 그대로 받는다고 볼 때의 수익률이고, 차이가 클수록 주식이 채권보다 "
               "상대적으로 싸다고 봅니다. 이익은 그대로 두지 않고 자라므로 대략적인 비교로만 쓰세요. "
               "출처: Yahoo Finance(SPY·EWY PER), FRED(DGS10, DFII10, IRLTLT01KRM156N)")


def stock_table(rows):
    tbl = pd.DataFrame([{
        "종목": E.name_of(r["sym"]), "현재가": E.fmt_price(r["price"], r["sym"]), "시가총액": fmt_mcap(r["mcap"], r["sym"]),
        "PER(최근 12개월)": fx(r["per_t"], 1, "배"), "올해 예상 PER": fx(r["per0"], 1, "배"),
        "내년 예상 PER": fx(r["per1"], 1, "배"), "내년 EPS 증가율": fsign(r["growth"], 1, "%"),
        "PEG": fx(r["peg"], 2), "PBR": fx(r["pbr"], 2, "배"), "PSR": fx(r["psr"], 1, "배"),
        "EV/EBITDA": fx(r["ev_ebitda"], 1, "배"), "ROE": fx(r["roe"], 1, "%"), "배당수익률": fx(r["dy"], 2, "%"),
        "출처": r["src"]} for r in rows])
    show_table(tbl)
    st.caption("올해·내년 예상 PER = 현재가 ÷ 애널리스트 EPS 예상 평균(Yahoo). PEG = 내년 예상 PER ÷ 내년 EPS 증가율(%) · "
               "1보다 낮으면 성장 대비 싸다고 봅니다. 국내 종목의 PER·PBR·시가총액은 한국투자증권 시세 조회 값. "
               "국내 종목의 PER(최근 12개월)은 Yahoo 분기 손익계산서의 최근 4개 분기 이익으로 계산했고, 한투가 주는 직전 결산 연도 기준 PER은 아래 ⑤에 따로 보여 줍니다. "
               "배당수익률은 최근 12개월 실제 배당 ÷ 현재가(Yahoo). EPS가 마이너스면 PER은 비워 둡니다.")


def value_map(rows):
    df = pd.DataFrame([{"종목": E.name_of(r["sym"]), "내년 예상 PER": r["per1"], "내년 EPS 증가율": r["growth"],
                        "PEG": r["peg"], "시가총액(조 원·달러)": (r["mcap"] or 0) / 1e12}
                       for r in rows if r["per1"] and r["growth"] is not None])
    if df.empty:
        st.caption("내년 EPS 예상이 있는 종목이 없습니다.")
        return
    med = df["내년 예상 PER"].median()
    hover = alt.selection_point(on="pointerover", fields=["종목"], empty=False, clear="pointerout")
    tips = ["종목", alt.Tooltip("내년 예상 PER:Q", format=".1f"), alt.Tooltip("내년 EPS 증가율:Q", format="+.1f", title="내년 EPS 증가율(%)"),
            alt.Tooltip("PEG:Q", format=".2f")]
    pts = alt.Chart(df).mark_circle(color=ACCENT, opacity=0.75, stroke="white").encode(
        x=alt.X("내년 EPS 증가율:Q", title="내년 EPS 증가율(%) → 빠르게 성장"),
        y=alt.Y("내년 예상 PER:Q", title="내년 예상 PER(배) → 비쌈", scale=alt.Scale(zero=False)),
        size=alt.Size("시가총액(조 원·달러):Q", legend=None, scale=alt.Scale(range=[120, 1400])),
        opacity=alt.condition(hover, alt.value(1), alt.value(0.7)), tooltip=tips).add_params(hover)
    text = alt.Chart(df).mark_text(dy=-14, fontSize=12).encode(x="내년 EPS 증가율:Q", y="내년 예상 PER:Q", text="종목:N")
    rule = alt.Chart(pd.DataFrame({"y": [med]})).mark_rule(strokeDash=[4, 3], color="#7a7a7a").encode(y="y:Q")
    zero = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(color=NEG, opacity=0.4).encode(x="x:Q")
    st.caption(f"오른쪽 아래일수록 성장에 비해 싸고, 왼쪽 위일수록 성장에 비해 비쌉니다 · 점선은 관심 종목 PER 가운데 값({med:.1f}배) · "
               "점 크기는 시가총액 · 점에 마우스를 올리면 값이 나옵니다")
    st.altair_chart((zero + rule + pts + text).properties(height=380), width="stretch")


def per_ladder(r):
    sym = r["sym"]
    items = [("직전 결산 연도 기준(한투)", r.get("per_fy")), ("최근 12개월 실적 기준", r["per_t"]), ("올해 예상 EPS 기준", r["per0"]), ("내년 예상 EPS 기준", r["per1"]),
             ("목표가 ÷ 내년 예상 EPS", r["per_tgt"])]
    df = pd.DataFrame([{"기준": k, "PER": v} for k, v in items if v])
    if df.empty:
        st.caption(f"{E.name_of(sym)}의 PER 자료가 없습니다.")
    else:
        hover = alt.selection_point(on="pointerover", fields=["기준"], empty=False, clear="pointerout")
        ch = alt.Chart(df).mark_bar(color=ACCENT).encode(
            y=alt.Y("기준:N", sort=[k for k, _ in items], title=None, axis=alt.Axis(labelLimit=200)),
            x=alt.X("PER:Q", title="PER(배)"),
            opacity=alt.condition(hover, alt.value(1), alt.value(0.75)),
            tooltip=["기준", alt.Tooltip("PER:Q", format=".1f", title="PER(배)")]).add_params(hover)
        lab = alt.Chart(df).mark_text(align="left", dx=4).encode(
            y=alt.Y("기준:N", sort=[k for k, _ in items]), x="PER:Q", text=alt.Text("PER:Q", format=".1f"))
        st.caption(f"{E.name_of(sym)} PER 사다리 · 아래로 갈수록 미래 이익 기준 · 막대에 마우스를 올리면 값이 나옵니다")
        st.altair_chart((ch + lab).properties(height=alt.Step(36)), width="stretch")
    parts = []
    if r["per_t"] and r["per1"]:
        parts.append(f"내년 예상 이익이 맞으면 PER이 {r['per_t']:.1f}배에서 {r['per1']:.1f}배로 내려갑니다"
                     if r["per1"] < r["per_t"] else
                     f"내년 예상 이익 기준 PER({r['per1']:.1f}배)이 최근 12개월({r['per_t']:.1f}배)보다 높습니다")
    if r["per_tgt"] and r["per1"]:
        parts.append(f"애널리스트 평균 목표가({E.fmt_price(r['tgt'], sym)})는 내년 예상 EPS의 {r['per_tgt']:.1f}배를 가정합니다")
    if r["pos52"] is not None:
        parts.append(f"현재가는 52주 최저 {E.fmt_price(r['lo'], sym)} ~ 최고 {E.fmt_price(r['hi'], sym)} 사이에서 "
                     f"아래로부터 {r['pos52']:.0f}% 위치입니다")
    if parts:
        st.markdown(red_neg(f"**{E.name_of(sym)}** " + ". ".join(parts) + "."))


RULES = """- 🔴 미국 시가총액/GDP가 기록 전체에서 상위 10% 안
- 🟠 주식 이익수익률이 같은 나라 10년 국채 금리보다 낮음
- 🟠 내년 예상 PER이 관심 종목 가운데 값의 1.5배를 넘음
- 🟠 현재가가 52주 최고가에서 5% 안, 또는 최저가에서 5% 안
- 🔵 PEG가 1보다 낮음(성장 대비 싼 편)"""


def memo(ratios, m, rows):
    notes = []
    b = position(ratios["buffett"]) if "buffett" in ratios else None
    if b and b["pct"] >= 90:
        notes.append(("warn", f"미국 시가총액/GDP {b['last']:.0f}%는 {top_txt(b, ratios['buffett'], b['start'].year)}입니다."))
    for sym, label, rkey in MARKET_ETF:
        pe = (m.get(sym) or {}).get("trailingPE")
        r, _ = latest(m.get(rkey))
        if pe and r is not None and 100 / pe < r:
            notes.append(("watch", f"{label} 이익수익률 {100 / pe:.2f}%가 {RATE_SERIES[rkey][1]} {r:.2f}%보다 낮습니다 "
                                   f"(차이 {100 / pe - r:+.2f}%p)."))
    per1 = [x["per1"] for x in rows if x["per1"]]
    med = pd.Series(per1).median() if per1 else None
    for x in rows:
        n = E.name_of(x["sym"])
        if med and x["per1"] and x["per1"] > med * 1.5:
            notes.append(("watch", f"**{n}** 내년 예상 PER {x['per1']:.1f}배가 관심 종목 가운데 값({med:.1f}배)의 1.5배를 넘습니다."))
        if x["price"] and x["hi"] and x["price"] >= x["hi"] * 0.95:
            notes.append(("watch", f"**{n}** 현재가가 52주 최고가({E.fmt_price(x['hi'], x['sym'])})에서 5% 안입니다."))
        elif x["price"] and x["lo"] and x["price"] <= x["lo"] * 1.05:
            notes.append(("watch", f"**{n}** 현재가가 52주 최저가({E.fmt_price(x['lo'], x['sym'])})에서 5% 안입니다."))
        if x["peg"] and x["peg"] < 1:
            notes.append(("info", f"**{n}** PEG {x['peg']:.2f}(내년 PER {x['per1']:.1f}배, EPS 증가율 {x['growth']:+.1f}%)로 성장 대비 싼 편입니다."))
    order = {"warn": 0, "watch": 1, "info": 2}
    return sorted(notes, key=lambda n: order[n[0]])


# ─────────────────────────────────────────────
def render():
    apply_loaded(st.session_state, "val_tickers", "val_pick")
    default = st.session_state.get("earn_tickers") or ", ".join(s for s, _ in DEFAULT)
    raw = st.text_input("관심 종목 (4번과 같은 형식, 쉼표로 구분)", value=default, key="val_tickers")
    symbols = list(dict.fromkeys(x.strip().upper() for x in raw.split(",") if x.strip()))[:20]

    with st.spinner("시장·종목 자료를 불러오는 중..."):
        m, merr, mtime = load_market()
        infos, bundles, serr, stime = load_stocks(symbols) if symbols else ({}, {}, {}, {})
    ratios = ratio_series(m)
    rows = [stock_row(s, infos.get(s) or {}, bundles.get(s)) for s in symbols]

    kpis(ratios, m, rows)
    st.markdown("---")
    st.markdown("**① 시장 전체는 장기 평균 대비 어디쯤인가** · 미국 시가총액/GDP, 토빈 Q (1940년대부터 분기별)")
    long_term(ratios)

    st.markdown("---")
    st.markdown("**② 주식 기대수익률과 금리 비교** · 이익수익률(1÷PER) − 10년 국채 금리")
    yield_vs_rates(m)

    if rows:
        st.markdown("---")
        st.markdown("**③ 관심 종목 밸류에이션** · PER·PBR·PSR·EV/EBITDA·ROE·배당")
        stock_table(rows)

        st.markdown("---")
        st.markdown("**④ 성장 대비 가격 지도** · 내년 EPS 증가율과 내년 예상 PER")
        value_map(rows)

        st.markdown("---")
        st.markdown("**⑤ 종목별 PER 사다리와 52주 위치**")
        pick = st.segmented_control("종목", symbols, format_func=E.name_of, default=symbols[0], key="val_pick") or symbols[0]
        per_ladder(next(r for r in rows if r["sym"] == pick))

    st.markdown("---")
    st.markdown("**⑥ 자동 메모** · 정해 둔 기준에 걸린 것만")
    memo_box(memo(ratios, m, rows), RULES)

    with st.expander("진단 (자료별 소요 시간·오류)"):
        names = {k: v[1] for k, v in MARKET_SERIES.items()} | {k: v[1] for k, v in RATE_SERIES.items()} | \
                {s: f"{lab} ETF 요약 정보" for s, lab, _ in MARKET_ETF}
        codes = {k: v[0] for k, v in MARKET_SERIES.items()} | {k: v[0] for k, v in RATE_SERIES.items()} | \
                {s: s for s, _, _ in MARKET_ETF}
        diag = [{"자료": names.get(k, k), "코드": codes.get(k, k), "받는 데 걸린 시간(초)": t,
                 "최근 값 날짜": (f"{latest(m.get(k))[1]:%Y-%m-%d}" if isinstance(m.get(k), pd.Series) and latest(m.get(k))[1] is not None else "-"),
                 "오류": merr.get(k, "")} for k, t in mtime.items()]
        diag += [{"자료": E.name_of(s), "코드": s, "받는 데 걸린 시간(초)": t, "최근 값 날짜": "-", "오류": serr.get(s, "")}
                 for s, t in stime.items()]
        show_table(pd.DataFrame(diag))
    st.caption(f"출처: FRED(연준 자금순환표 Z.1, BEA GDP, 미국 재무부 국채 금리, OECD 한국 국채 금리) · Yahoo Finance(ETF·종목 PER·PBR 등, "
               f"애널리스트 EPS 예상) · 한국투자증권 Open API(국내 종목 PER·PBR·시가총액·52주 가격, 조회 전용) · "
               f"자료는 6시간 저장해 두고 씁니다 · {date.today():%Y-%m-%d} 기준")
