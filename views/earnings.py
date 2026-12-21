"""4번 실적·컨센서스: 관심 종목의 실적 발표일, 예상치, 최근 실적과 예상 비교, 예상치 변화."""
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import altair as alt
import pandas as pd
import streamlit as st

from config.guidance import GUIDANCE
from config.watchlist import DEFAULT, NAMES
from core.loaded import apply_loaded
from core.secrets import scrub
from core.ui import NEG, bar_chart, card, line_chart, memo_box, show_table
from sources.yahoo import PARTS, _num, earnings_bundle, empty_bundle

WEEK = "월화수목금토일"
PERIOD_NAMES = {"0q": "이번 분기", "+1q": "다음 분기", "0y": "올해", "+1y": "내년"}
_CACHE = {}
_TTL = 60 * 60 * 6


# ─────────────────────────────────────────────
# 자료 불러오기 (종목별 동시에, 성공한 것만 6시간 저장)
# ─────────────────────────────────────────────
def _get(sym):
    hit = _CACHE.get(sym)
    if hit and time.time() - hit[0] < hit[2]:
        return hit[1]
    b = earnings_bundle(sym)
    if not failed(b):                 # 받은 것이 있을 때만 저장
        # Yahoo가 잠시 막으면 예상치·과거 실적이 오류 없이 비어서 옴 → 10분만 저장하고 다시 시도
        thin = all(_empty(b.get(k)) for k in ("history", "estimate", "calendar"))
        _CACHE[sym] = (time.time(), b, 600 if thin else _TTL)
    return b


def _empty(v):
    return v is None or (hasattr(v, "empty") and v.empty) or (isinstance(v, dict) and not v)


def failed(b):
    return len(b["errors"]) >= len(PARTS) - 1


def load(symbols):
    def one(sym):
        t0 = time.time()
        try:
            b = _get(sym)
        except Exception as e:
            b = empty_bundle(sym, [f"{type(e).__name__}: {scrub(e)[:100]}"] * len(PARTS))
        return sym, b, round(time.time() - t0, 1)

    data, timing = {}, {}
    with ThreadPoolExecutor(max_workers=3) as ex:
        for sym, b, sec in ex.map(one, symbols):
            data[sym], timing[sym] = b, sec
    return data, timing


# ─────────────────────────────────────────────
# 계산 도우미
# ─────────────────────────────────────────────
def name_of(sym):
    return NAMES.get(sym, sym)


def is_krw(sym):
    return sym.endswith((".KS", ".KQ"))


def fmt_eps(v, sym):
    if v is None:
        return "-"
    return f"{v:,.0f}원" if is_krw(sym) else f"${v:,.2f}"


def fmt_rev(v, sym):
    if v is None:
        return "-"
    return f"{v / 1e12:,.1f}조 원" if is_krw(sym) else f"{v / 1e8:,.0f}억 달러"


def _cell(df, row, col):
    try:
        return _num(df.loc[row, col])
    except Exception:
        return None


def next_date(b, today):
    cal = b.get("calendar") or {}
    days = [d for d in cal.get("Earnings Date", []) or [] if isinstance(d, date)]
    if not days:
        return None, None
    future = [d for d in days if d >= today]
    d = min(future) if future else max(days)
    return d, bool(cal.get("Is Earnings Date Estimate"))


def history(b):
    """최근 분기 실적: DataFrame(분기말, 실제, 예상, 서프라이즈%)."""
    h = b.get("history")
    if h is None or h.empty or "epsActual" not in h.columns:
        return pd.DataFrame(columns=["실제", "예상", "서프라이즈"])
    h = h.sort_index()
    out = pd.DataFrame({"실제": pd.to_numeric(h["epsActual"], errors="coerce"),
                        "예상": pd.to_numeric(h.get("epsEstimate"), errors="coerce")})
    out["서프라이즈"] = (out["실제"] - out["예상"]) / out["예상"].abs() * 100
    out.loc[out["예상"].abs() < 1e-9, "서프라이즈"] = None
    return out.dropna(subset=["실제"])


def income(b):
    """분기 손익: DataFrame(index=분기말, 매출, 매출총이익, 매출총이익률, GAAP EPS), 오래된 것부터."""
    inc = b.get("income")
    if inc is None or not isinstance(inc, pd.DataFrame) or inc.empty:
        return pd.DataFrame(columns=["매출", "매출총이익", "매출총이익률", "GAAP EPS"])
    def row(*names):
        for n in names:
            if n in inc.index:
                return pd.to_numeric(inc.loc[n], errors="coerce")
        return pd.Series(index=inc.columns, dtype=float)
    df = pd.DataFrame({"매출": row("Total Revenue", "Operating Revenue"),
                       "매출총이익": row("Gross Profit"), "GAAP EPS": row("Diluted EPS")})
    cost = row("Cost Of Revenue", "Reconciled Cost Of Revenue")
    cost.index = df.index
    df["매출총이익"] = df["매출총이익"].fillna(df["매출"] - cost)   # 매출총이익이 비어 있으면 매출 − 매출원가
    df.index = pd.to_datetime(df.index)
    df["매출총이익률"] = df["매출총이익"] / df["매출"] * 100
    return df.dropna(subset=["매출"]).sort_index()


def near(df, when, days=25):
    """df에서 when과 가장 가까운 분기(±days일) 행."""
    if df.empty:
        return None
    gaps = abs((df.index - pd.Timestamp(when)).days)
    i = gaps.argmin()
    return df.iloc[i] if gaps[i] <= days else None


def guidance_for(sym, when, days=25):
    for g in GUIDANCE.get(sym, []):
        if abs((pd.Timestamp(g["quarter_end"]) - pd.Timestamp(when)).days) <= days:
            return g
    return None


def next_guidance(sym, after):
    later = [g for g in GUIDANCE.get(sym, []) if pd.Timestamp(g["quarter_end"]) > pd.Timestamp(after) + pd.Timedelta(days=25)]
    return min(later, key=lambda g: g["quarter_end"]) if later else None


def guide_revenue(g, inc, b=None):
    """가이던스 매출 범위(금액). 증가율로 낸 경우 전년 같은 분기 실적으로 계산."""
    if not g:
        return None
    if g.get("revenue"):
        return g["revenue"]
    if g.get("revenue_yoy"):
        base = near(inc, pd.Timestamp(g["quarter_end"]) - pd.DateOffset(years=1))
        base = None if base is None else _num(base["매출"])
        if base is None and b is not None:
            base = _cell(b["revenue"], "0q", "yearAgoRevenue")
        if base:
            lo, hi = g["revenue_yoy"]
            return base * (1 + lo / 100), base * (1 + hi / 100)
    return None


def vs_range(v, rng):
    """실적이 범위의 위/안/아래 어디인지와 중간값 대비 %."""
    if v is None or not rng:
        return "-"
    lo, hi = rng
    mid = (lo + hi) / 2
    where = "상단 초과" if v > hi else "하단 미달" if v < lo else "범위 안"
    return f"{where} ({(v / mid - 1) * 100:+.1f}%)" if mid else where


def trend_change(b, period, days):
    cur = _cell(b["trend"], period, "current")
    old = _cell(b["trend"], period, f"{days}daysAgo")
    if cur is None or old is None or abs(old) < 1e-9:
        return None
    return (cur / old - 1) * 100


def _pct(v, digits=1):
    return "-" if v is None else f"{v:+.{digits}f}%"


def quarter_label(ts):
    return f"{ts.year}년 {ts.quarter}분기" if ts is not None else "-"


def month_range(ts):
    """회계 분기말 날짜 → '2026년 7~9월'처럼 실제 달로 표시."""
    if ts is None:
        return "-"
    start = (pd.Timestamp(ts) - pd.DateOffset(months=2))
    return f"{start.year}년 {start.month}~{pd.Timestamp(ts).month}월" if start.year == ts.year else \
        f"{start.year}년 {start.month}월~{ts.year}년 {ts.month}월"



# ─────────────────────────────────────────────
# 화면 조각
# ─────────────────────────────────────────────
def kpis(data, today):
    cols = st.columns(4)
    upcoming = sorted((d, s) for s, b in data.items() for d, _ in [next_date(b, today)]
                      if d is not None and today <= d <= today + timedelta(days=30))
    if upcoming:
        d, s = upcoming[0]
        card(cols[0], "30일 안 실적 발표", f"{len(upcoming)}개 종목",
             f"가장 가까운 것: {name_of(s)} {d.month}/{d.day}", "Yahoo Finance 일정 기준")
    else:
        card(cols[0], "30일 안 실적 발표", "0개 종목", None, "Yahoo Finance 일정 기준")

    sur = [float(h["서프라이즈"].iloc[-1]) for h in (history(b) for b in data.values())
           if not h.empty and pd.notna(h["서프라이즈"].iloc[-1])]
    beat = sum(1 for x in sur if x > 0)
    card(cols[1], "직전 분기 EPS 예상 상회", f"{beat} / {len(sur)}개 종목" if sur else "-", None, "실제 EPS가 컨센서스보다 높은 종목")
    med = float(pd.Series(sur).median()) if sur else None
    card(cols[2], "EPS 서프라이즈 중앙값", _pct(med), None, "종목들의 가운데 값 (큰 값 하나에 덜 흔들림)", value_num=med)

    buys = []
    for b in data.values():
        r = rec_counts(b)
        if r and r["합계"]:
            buys.append((r["강력매수"] + r["매수"]) / r["합계"] * 100)
    card(cols[3], "애널리스트 매수 의견 비율", f"{sum(buys) / len(buys):.0f}%" if buys else "-", None,
         "종목별 매수 비율의 평균 (이번 달)")


def schedule(data, today):
    rows = []
    for s, b in data.items():
        d, est = next_date(b, today)
        eps, lo, hi = (_cell(b["estimate"], "0q", c) for c in ("avg", "low", "high"))
        n = _cell(b["estimate"], "0q", "numberOfAnalysts")
        rev, g = _cell(b["revenue"], "0q", "avg"), _cell(b["revenue"], "0q", "growth")
        rows.append({"_d": d or date(2100, 1, 1), "종목": name_of(s), "코드": s,
                     "다음 실적 발표": f"{d.year}-{d.month:02d}-{d.day:02d}({WEEK[d.weekday()]})" if d else "-",
                     "남은 날": (f"D-{(d - today).days}" if d >= today else "지남") if d else "-",
                     "날짜": ("예상일" if est else "확정") if d else "-",
                     "이번 분기 EPS 예상": fmt_eps(eps, s),
                     "예상 범위": f"{fmt_eps(lo, s)} ~ {fmt_eps(hi, s)}" if lo is not None and hi is not None else "-",
                     "애널리스트 수": "-" if n is None else f"{n:.0f}명",
                     "매출 예상": fmt_rev(rev, s),
                     "매출 전년 대비": _pct(None if g is None else g * 100)})
    df = pd.DataFrame(rows).sort_values("_d").drop(columns="_d")
    show_table(df)




def compare_table(sym, b):
    """한 종목의 매출·매출총이익·EPS를 가이던스·컨센서스·실적으로 비교."""
    inc_kr = income_kr(sym)
    inc, h = (inc_kr if inc_kr is not None and not inc_kr.empty else income(b)), history(b)
    last_q = inc.index[-1] if not inc.empty else (h.index[-1] if not h.empty else None)
    if last_q is None:
        st.caption("이 종목의 분기 실적을 받지 못했습니다.")
        return
    act = near(inc, last_q)
    hq = near(h, last_q, days=45)
    g_last, g_next = guidance_for(sym, last_q), next_guidance(sym, last_q)
    rng_last, rng_next = guide_revenue(g_last, inc, b), guide_revenue(g_next, inc, b)

    def rev_rng(r):
        return f"{fmt_rev(r[0], sym)} ~ {fmt_rev(r[1], sym)}" if r else None

    def gm_rng(g):
        return f"{g['gross_margin'][0]:.1f}% ~ {g['gross_margin'][1]:.1f}%" if g and g.get("gross_margin") else None

    def gp_rng(g, r):
        if not (g and g.get("gross_margin") and r):
            return None
        return f"{fmt_rev(r[0] * g['gross_margin'][0] / 100, sym)} ~ {fmt_rev(r[1] * g['gross_margin'][1] / 100, sym)}"

    no_g = "아직 등록 안 됨" if GUIDANCE.get(sym) else "회사 미제시"
    rev_a = None if act is None else _num(act["매출"])
    gp_a = None if act is None else _num(act["매출총이익"])
    gm_a = None if act is None else _num(act["매출총이익률"])
    eps_a = None if hq is None else _num(hq["실제"])
    eps_c = None if hq is None else _num(hq["예상"])
    rev_c_next = _cell(b["revenue"], "0q", "avg")
    eps_c_next = _cell(b["estimate"], "0q", "avg")

    def gap_mid(c, r):
        if c is None or not r:
            return "-"
        mid = (r[0] + r[1]) / 2
        return f"{(c / mid - 1) * 100:+.1f}% (중간값 대비)"

    rows = [
        {"지표": "매출",
         "직전 분기 가이던스": rev_rng(rng_last) or no_g, "직전 분기 컨센서스": "무료 자료 없음",
         "직전 분기 실적": fmt_rev(rev_a, sym), "실적 vs 컨센서스": "-",
         "실적 vs 가이던스": vs_range(rev_a, rng_last),
         "이번 분기 가이던스": rev_rng(rng_next) or no_g, "이번 분기 컨센서스": fmt_rev(rev_c_next, sym),
         "컨센서스 vs 가이던스": gap_mid(rev_c_next, rng_next)},
        {"지표": "매출총이익",
         "직전 분기 가이던스": gp_rng(g_last, rng_last) or no_g, "직전 분기 컨센서스": "무료 자료 없음",
         "직전 분기 실적": fmt_rev(gp_a, sym), "실적 vs 컨센서스": "-",
         "실적 vs 가이던스": vs_range(gp_a, (rng_last[0] * g_last["gross_margin"][0] / 100,
                                          rng_last[1] * g_last["gross_margin"][1] / 100))
         if rng_last and g_last and g_last.get("gross_margin") else "-",
         "이번 분기 가이던스": gp_rng(g_next, rng_next) or no_g, "이번 분기 컨센서스": "무료 자료 없음",
         "컨센서스 vs 가이던스": "-"},
        {"지표": "매출총이익률",
         "직전 분기 가이던스": gm_rng(g_last) or no_g, "직전 분기 컨센서스": "무료 자료 없음",
         "직전 분기 실적": "-" if gm_a is None else f"{gm_a:.1f}%", "실적 vs 컨센서스": "-",
         "실적 vs 가이던스": "-" if gm_a is None or not gm_rng(g_last) else
         (f"{gm_a - g_last['gross_margin'][1]:+.1f}%p (상단 대비)" if gm_a > g_last["gross_margin"][1] else
          f"{gm_a - g_last['gross_margin'][0]:+.1f}%p (하단 대비)" if gm_a < g_last["gross_margin"][0] else "범위 안"),
         "이번 분기 가이던스": gm_rng(g_next) or no_g, "이번 분기 컨센서스": "무료 자료 없음",
         "컨센서스 vs 가이던스": "-"},
        {"지표": "EPS(조정)",
         "직전 분기 가이던스": "회사 미제시" if not (g_last and g_last.get("eps")) else f"{fmt_eps(g_last['eps'][0], sym)} ~ {fmt_eps(g_last['eps'][1], sym)}", "직전 분기 컨센서스": fmt_eps(eps_c, sym),
         "직전 분기 실적": fmt_eps(eps_a, sym),
         "실적 vs 컨센서스": _pct(None if eps_a is None or not eps_c else (eps_a - eps_c) / abs(eps_c) * 100),
         "실적 vs 가이던스": "-",
         "이번 분기 가이던스": "회사 미제시" if not (g_next and g_next.get("eps")) else f"{fmt_eps(g_next['eps'][0], sym)} ~ {fmt_eps(g_next['eps'][1], sym)}",
         "이번 분기 컨센서스": fmt_eps(eps_c_next, sym),
         "컨센서스 vs 가이던스": "-"},
    ]
    st.caption((f"직전 분기: {month_range(last_q)} (분기말 {last_q:%Y-%m-%d})"
                + (f" · 이번 분기 가이던스: {g_next['label']}" if g_next else "")).replace("~", "\\~"))
    show_table(pd.DataFrame(rows))
    notes = []
    for g in (g_last, g_next):
        if g:
            notes.append(f"[{g['source'][0]}]({g['source'][1]})")
    st.caption(("가이던스 출처: " + " · ".join(notes) + " · ") if notes else
               "이 종목은 등록된 회사 가이던스가 없습니다(config/guidance.py에 추가 가능) · ")
    st.caption(("매출·매출총이익 실적은 한국투자증권 재무 조회(분기, 연초 누적에서 3개월 값 계산) · "
                if inc_kr is not None and not inc_kr.empty and kr_data(sym).get("fin") else
                "매출·매출총이익 실적은 OpenDART 분기보고서(연결) · " if inc_kr is not None and not inc_kr.empty else
                "매출·매출총이익 실적은 회사 손익계산서(GAAP, Yahoo Finance) · ")
               + "EPS는 컨센서스와 같은 기준(대개 조정 EPS)으로 Yahoo Finance 자료 · "
               "지난 분기 매출·매출총이익 컨센서스는 무료로 받을 수 있는 곳이 없어 비워 둠")
    if kr_code(sym):
        est = kis_estimate_table(sym)
        if est is not None:
            with st.expander(f"{name_of(sym)} 한국투자증권 추정실적(컨센서스) 원자료"):
                show_table(est)
                st.caption("출처: 한국투자증권 Open API 종목추정실적(조회 전용) · 항목·단위는 한투 원자료 그대로")


def overview(data):
    rows = []
    for s, b in data.items():
        ik = income_kr(s)
        inc, h = (ik if ik is not None and not ik.empty else income(b)), history(b)
        last = inc.iloc[-1] if not inc.empty else None
        yoy = None
        if last is not None:
            ago = near(inc, inc.index[-1] - pd.DateOffset(years=1))
            if ago is not None and _num(ago["매출"]):
                yoy = (last["매출"] / ago["매출"] - 1) * 100
        hs = h.iloc[-1] if not h.empty else None
        rows.append({"종목": name_of(s),
                     "직전 분기": month_range(inc.index[-1]) if last is not None else "-",
                     "매출": fmt_rev(None if last is None else _num(last["매출"]), s),
                     "매출 전년 대비": _pct(yoy),
                     "매출총이익률": "-" if last is None or pd.isna(last["매출총이익률"]) else f"{last['매출총이익률']:.1f}%",
                     "EPS 실적": fmt_eps(None if hs is None else _num(hs["실제"]), s),
                     "EPS 컨센서스": fmt_eps(None if hs is None else _num(hs["예상"]), s),
                     "EPS 서프라이즈": _pct(None if hs is None else _num(hs["서프라이즈"])),
                     "가이던스 등록": "있음" if GUIDANCE.get(s) else "-"})
    show_table(pd.DataFrame(rows))


def results(data, pick):
    rows = []
    for s, b in data.items():
        h = history(b)
        row = {"종목": name_of(s)}
        for i, (ts, r) in enumerate(h.tail(4).iloc[::-1].iterrows()):
            row[["직전 분기", "2분기 전", "3분기 전", "4분기 전"][i]] = _pct(r["서프라이즈"])
        rows.append(row)
    cols = ["종목", "직전 분기", "2분기 전", "3분기 전", "4분기 전"]
    show_table(pd.DataFrame(rows).reindex(columns=cols).fillna("-"))
    h = history(data[pick])
    st.caption(f"{name_of(pick)} 분기별 EPS 서프라이즈(%) · 막대에 마우스를 올리면 값이 나옵니다")
    bar_chart(h["서프라이즈"].rename("서프라이즈(%)"), "서프라이즈(%)", height=200)


def revisions(data, pick):
    rows = []
    for s, b in data.items():
        up, dn = _cell(b["revisions"], "0y", "upLast30days"), _cell(b["revisions"], "0y", "downLast30days")
        rows.append({"종목": name_of(s),
                     "올해 EPS 예상": fmt_eps(_cell(b["trend"], "0y", "current"), s),
                     "30일 전 대비": _pct(trend_change(b, "0y", 30)),
                     "90일 전 대비": _pct(trend_change(b, "0y", 90)),
                     "내년 EPS 예상": fmt_eps(_cell(b["trend"], "+1y", "current"), s),
                     "내년 30일 전 대비": _pct(trend_change(b, "+1y", 30)),
                     "최근 30일 상향 수정": "-" if up is None else f"{up:.0f}명",
                     "최근 30일 하향 수정": "-" if dn is None else f"{dn:.0f}명"})
    show_table(pd.DataFrame(rows))

    tr = data[pick]["trend"]
    if tr is None or tr.empty:
        st.caption(f"{name_of(pick)}의 예상치 변화 자료가 없습니다.")
        return
    # Yahoo는 90·60·30·7일 전과 현재, 다섯 시점만 줌 → 90일 전 값을 0으로 놓고 몇 % 바뀌었는지로 그림
    today = pd.Timestamp(date.today())
    pts, raw = {}, []
    for p, label in PERIOD_NAMES.items():
        base = _cell(tr, p, "90daysAgo")
        vals = {}
        for n, c in [(90, "90daysAgo"), (60, "60daysAgo"), (30, "30daysAgo"), (7, "7daysAgo"), (0, "current")]:
            v = _cell(tr, p, c)
            vals[today - pd.Timedelta(days=n)] = None if v is None or not base else (v / base - 1) * 100
            raw.append({"기간": label, "시점": "현재" if n == 0 else f"{n}일 전", "EPS 예상": fmt_eps(v, pick)})
        pts[label] = pd.Series(vals, dtype=float)
    st.caption(f"{name_of(pick)} EPS 예상치가 90일 전보다 몇 % 바뀌었나 · Yahoo는 90·60·30·7일 전과 현재의 다섯 시점만 줘서 점을 이은 선입니다")
    line_chart(pd.DataFrame(pts).sort_index(), "90일 전 대비(%)", rule=0, height=240)
    with st.expander(f"{name_of(pick)} 시점별 EPS 예상 값"):
        show_table(pd.DataFrame(raw).pivot(index="기간", columns="시점", values="EPS 예상")
                   .reindex(index=list(PERIOD_NAMES.values()), columns=["90일 전", "60일 전", "30일 전", "7일 전", "현재"])
                   .reset_index())


# ─────────────────────────────────────────────
# 애널리스트 의견
# ─────────────────────────────────────────────
REC_COLS = [("strongBuy", "강력매수"), ("buy", "매수"), ("hold", "보유"), ("sell", "매도"), ("strongSell", "강력매도")]


def rec_counts(b, period="0m"):
    r = b.get("recs")
    if r is None or not isinstance(r, pd.DataFrame) or r.empty or "period" not in r.columns:
        return None
    row = r[r["period"] == period]
    if row.empty:
        return None
    out = {ko: int(_num(row.iloc[0].get(en)) or 0) for en, ko in REC_COLS}
    out["합계"] = sum(out.values())
    return out


def grade_moves(b, days=90):
    g = b.get("grades")
    if g is None or not isinstance(g, pd.DataFrame) or g.empty or "Action" not in g.columns:
        return None, None
    recent = g[g.index >= pd.Timestamp(date.today() - timedelta(days=days))]
    return int((recent["Action"] == "up").sum()), int((recent["Action"] == "down").sum())


def fmt_price(v, sym):
    if v is None:
        return "-"
    return f"{v:,.0f}원" if is_krw(sym) else f"${v:,.2f}"


def analysts(data, pick):
    rows = []
    for s, b in data.items():
        r = rec_counts(b)
        t = b.get("targets") or {}
        cur, mean = _num(t.get("current")), _num(t.get("mean"))
        lo, hi = _num(t.get("low")), _num(t.get("high"))
        up, dn = grade_moves(b)
        ks, _ = kis_opinion_summary(s) if kr_code(s) else (None, None)
        if ks:
            tot = ks["건수"] or 1
            rows.append({"종목": name_of(s), "출처": "한투(90일)", "의견 수": f"{ks['건수']}건",
                         "매수(강력매수 포함)": f"{ks['매수'] / tot * 100:.0f}%", "보유": f"{ks['보유'] / tot * 100:.0f}%",
                         "매도(강력매도 포함)": f"{ks['매도'] / tot * 100:.0f}%",
                         "현재가": fmt_price(ks["현재가"], s), "평균 목표주가": fmt_price(ks["평균 목표가"], s),
                         "목표가 대비 여력": _pct(None if not ks["현재가"] or not ks["평균 목표가"] else (ks["평균 목표가"] / ks["현재가"] - 1) * 100),
                         "목표가 범위": f"{fmt_price(ks['최저'], s)} ~ {fmt_price(ks['최고'], s)}" if ks["최저"] else "-",
                         "90일 상향/하향": "-"})
            continue
        kerr = [e for e in kr_data(s).get("errors", []) if e.startswith("한투 opinions")] if kr_code(s) else []
        rows.append({"종목": name_of(s), "출처": "Yahoo (한투 받지 못함, 5분 뒤 다시 시도)" if kerr else "Yahoo",
                     "의견 수": "-" if not r else f"{r['합계']}명",
                     "매수(강력매수 포함)": "-" if not r or not r["합계"] else f"{(r['강력매수'] + r['매수']) / r['합계'] * 100:.0f}%",
                     "보유": "-" if not r or not r["합계"] else f"{r['보유'] / r['합계'] * 100:.0f}%",
                     "매도(강력매도 포함)": "-" if not r or not r["합계"] else f"{(r['매도'] + r['강력매도']) / r['합계'] * 100:.0f}%",
                     "현재가": fmt_price(cur, s), "평균 목표주가": fmt_price(mean, s),
                     "목표가 대비 여력": _pct(None if not cur or mean is None else (mean / cur - 1) * 100),
                     "목표가 범위": f"{fmt_price(lo, s)} ~ {fmt_price(hi, s)}" if lo and hi else "-",
                     "90일 상향/하향": "-" if up is None else f"{up} / {dn}"})
    show_table(pd.DataFrame(rows))
    odd = [name_of(s) for s, b in data.items()
           if not (kr_code(s) and kis_opinion_summary(s)[0]) and _num((b.get("targets") or {}).get("low")) and _num((b.get("targets") or {}).get("current"))
           and _num(b["targets"]["low"]) > _num(b["targets"]["current"]) * 1.1]
    if odd:
        st.caption("⚠️ " + ", ".join(odd) + ": 목표가 최저치도 현재가보다 10% 넘게 높습니다. "
                   "Yahoo의 목표주가가 오래됐거나 기준이 다를 수 있어 참고만 하세요(한국 종목에서 자주 보임).")

    st.markdown("**한눈에 보기: 관심 종목 매수 의견 비율 변화**")
    opinion_heatmap(data)

    syms = list(data)
    if st.session_state.get("op_pick") not in syms or st.session_state.get("_op_src") != pick:
        st.session_state["op_pick"] = pick          # 위에서 고른 종목이 바뀌면 따라감
    st.session_state["_op_src"] = pick
    pick = st.segmented_control("의견을 자세히 볼 종목", syms, format_func=name_of, key="op_pick") or pick
    b = data[pick]
    ks, kt = kis_opinion_summary(pick) if kr_code(pick) else (None, None)
    from core.ui import red_neg
    if ks:
        txt = (f"**{name_of(pick)}** 최근 90일 한국투자증권에 모인 투자의견 {ks['건수']}건 중 매수 {ks['매수']}건, "
               f"보유·중립 {ks['보유']}건, 매도 {ks['매도']}건입니다.")
        if ks["평균 목표가"] and ks["현재가"]:
            txt += (f" 목표가 평균({fmt_price(ks['평균 목표가'], pick)})은 현재가 {fmt_price(ks['현재가'], pick)}보다 "
                    f"{(ks['평균 목표가'] / ks['현재가'] - 1) * 100:+.1f}%이고, 범위는 {fmt_price(ks['최저'], pick)}~{fmt_price(ks['최고'], pick)}입니다.")
        st.markdown(red_neg(txt).replace("~", "\\~"))
        opinion_trend_chart(pick, b)
        st.caption(f"{name_of(pick)} 최근 90일 투자의견 (한국투자증권 Open API 종목투자의견, 조회 전용)")
        show_table(kt.head(15))
        st.caption("같은 증권사가 여러 번 낸 의견도 각각 한 건으로 셉니다(원자료에 증권사 이름이 없음). "
                   "'당시 전일 종가'는 의견이 나온 날 직전 종가로, 목표가를 그때 주가와 비교해 볼 수 있습니다.")
        return
    r, t = rec_counts(b), b.get("targets") or {}
    if r and r["합계"]:
        cur, mean, lo, hi = (_num(t.get(k)) for k in ("current", "mean", "low", "high"))
        buy = (r["강력매수"] + r["매수"]) / r["합계"] * 100
        sell = (r["매도"] + r["강력매도"]) / r["합계"] * 100
        text = (f"**{name_of(pick)}** 이번 달 애널리스트 {r['합계']}명 중 매수 {buy:.0f}%"
                f"(강력매수 {r['강력매수']}, 매수 {r['매수']}), 보유 {r['보유']}명, 매도 {sell:.0f}%입니다.")
        if cur and mean:
            text += f" 평균 목표주가 {fmt_price(mean, pick)}는 현재가 {fmt_price(cur, pick)}보다 {(mean / cur - 1) * 100:+.1f}%"
            if lo and hi:
                text += f"이고, 목표가는 최저 {fmt_price(lo, pick)}에서 최고 {fmt_price(hi, pick)}까지 {(hi / lo - 1) * 100:.0f}% 벌어져 있습니다."
            else:
                text += "입니다."
        up, dn = grade_moves(b)
        if up is not None:
            text += f" 최근 90일 등급 상향 {up}건, 하향 {dn}건입니다."
        st.markdown(red_neg(text))
    opinion_trend_chart(pick, b)
    firm_latest(pick, b)

    recs = b.get("recs")
    if isinstance(recs, pd.DataFrame) and not recs.empty and "period" in recs.columns:
        with st.expander(f"{name_of(pick)} Yahoo 월별 의견 집계 (참고)"):
            long = []
            for _, row in recs.iterrows():
                per = {"0m": "이번 달", "-1m": "1개월 전", "-2m": "2개월 전", "-3m": "3개월 전"}.get(row["period"], row["period"])
                long.append({"시점": per, **{ko: int(_num(row.get(en)) or 0) for en, ko in REC_COLS}})
            show_table(pd.DataFrame(long))
            st.caption("Yahoo가 달마다 모은 집계입니다. 위 그래프는 증권사별 의견 변경 이력으로 날짜를 맞춰 다시 센 것이라 숫자가 다를 수 있습니다.")

    g = b.get("grades")
    if isinstance(g, pd.DataFrame) and not g.empty:
        act = {"up": "상향", "down": "하향", "main": "유지", "init": "신규", "reit": "재확인"}
        rec = g.sort_index(ascending=False).head(8)
        st.caption(f"{name_of(pick)} 최근 증권사 의견 변경 8건")
        show_table(pd.DataFrame({
            "날짜": [d.strftime("%Y-%m-%d") for d in rec.index],
            "증권사": rec.get("Firm", ""), "변경": [act.get(a, a) for a in rec.get("Action", [""] * len(rec))],
            "이전 의견": rec.get("FromGrade", ""), "새 의견": rec.get("ToGrade", ""),
            "목표주가": [fmt_price(_num(v), pick) for v in rec.get("currentPriceTarget", [None] * len(rec))]}))
    if not (r and r["합계"]) and _grade_frame(b) is None:
        st.caption(f"{name_of(pick)}의 애널리스트 의견 자료가 없습니다.")
    st.caption(f"출처: Yahoo Finance 애널리스트 집계(투자의견 분포, 목표주가, 증권사 의견 변경 이력) · "
               f"[{name_of(pick)} 분석 페이지](https://finance.yahoo.com/quote/{pick}/analysis/) · "
               "증권사마다 의견 기준과 갱신 시점이 다릅니다")


# ─────────────────────────────────────────────
# 국내 종목 보완 (한국투자증권 조회 API, OpenDART) — 키가 있을 때만
# ─────────────────────────────────────────────
_KR = {}


def kr_code(sym):
    return sym.split(".")[0] if is_krw(sym) else None


def kr_data(sym):
    """국내 종목의 한투·DART 자료 (6시간 저장). 키가 없으면 빈 dict."""
    from sources import dart, kis
    code = kr_code(sym)
    if not code or not (kis.available() or dart.available()):
        return {}
    hit = _KR.get(sym)
    if hit and time.time() - hit[0] < hit[2]:
        return hit[1]
    out, errs = {}, []
    today = date.today()
    if kis.available():
        for key, fn in [("price", lambda: kis.price(code)),
                        ("opinions", lambda: kis.invest_opinion(code, (today - timedelta(days=180)).strftime("%Y%m%d"),
                                                                today.strftime("%Y%m%d"))),
                        ("estimate", lambda: kis.estimate_perform(code)),
                        ("investor", lambda: kis.investor(code))]:
                        # 재무(손익) 조회는 현재 한투가 '호출 전처리 오류'로 거절해 부르지 않음(연결 점검 화면에서만 확인)
            try:
                out[key] = fn()
            except Exception as e:
                errs.append(f"한투 {key}: {scrub(e)[:100]}")
    if dart.available() and not out.get("fin"):
        try:
            out["dart"] = dart.recent_quarters(code, today)
        except Exception as e:
            errs.append(f"DART: {scrub(e)[:100]}")
    out["errors"] = errs
    # 한투 항목이 하나라도 실패했으면 5분만 저장하고 다시 받음 (일부만 받은 채 6시간 굳는 것 방지)
    kis_failed = any(e.startswith("한투") for e in errs)
    _KR[sym] = (time.time(), out, 300 if kis_failed or len(out) <= 1 else _TTL)
    return out


def _kis_quarters(fin):
    """한투 분기 손익(연초부터 누적)을 3개월 값으로 바꿈. 단위: 억 원 → 원."""
    cum = {}
    for r in fin:
        ym = str(r.get("stac_yymm", ""))
        if len(ym) == 6:
            cum[ym] = {"매출": _f(r.get("sale_account")), "매출총이익": _f(r.get("sale_totl_prfi")),
                       "영업이익": _f(r.get("bsop_prti")), "순이익": _f(r.get("thtr_ntin"))}
    out = []
    for ym in sorted(cum, reverse=True):
        y, m = int(ym[:4]), int(ym[4:])
        prev = f"{y}{m - 3:02d}" if m > 3 else None
        if prev and prev not in cum:
            continue
        q = {}
        for k, v in cum[ym].items():
            base = cum[prev][k] if prev else 0
            q[k] = None if v is None or base is None else (v - base) * 1e8
        out.append((f"{y}-{m:02d}", q))
    return out[:8]


def income_kr(sym):
    """국내 종목 분기 손익(한투 재무 → 없으면 DART)을 income()과 같은 모양으로."""
    k = kr_data(sym)
    rows = _kis_quarters(k.get("fin") or []) or k.get("dart") or []
    if not rows:
        return None
    idx, data = [], []
    for ym, q in rows:
        y, m = map(int, ym.split("-"))
        idx.append(pd.Timestamp(y, m, 1) + pd.offsets.MonthEnd(0))
        data.append({"매출": q.get("매출"), "매출총이익": q.get("매출총이익"), "GAAP EPS": None})
    df = pd.DataFrame(data, index=idx).sort_index()
    df["매출총이익률"] = df["매출총이익"] / df["매출"] * 100
    return df


def _f(v):
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


BUY_WORDS = ("매수", "BUY", "OUTPERFORM", "OVERWEIGHT", "STRONG", "ADD", "ACCUMULATE", "POSITIVE", "TOPPICK")
SELL_WORDS = ("매도", "SELL", "UNDERPERFORM", "UNDERWEIGHT", "REDUCE", "NEGATIVE")


def opinion_class(text):
    t = str(text).upper().replace(" ", "")
    if any(w in t for w in SELL_WORDS):
        return "매도"
    if any(w in t for w in BUY_WORDS):
        return "매수"
    return "보유·중립"


# ─────────────────────────────────────────────
# 투자의견 시점별 분포 (3개월 전 · 1개월 전 · 1주 전 · 하루 전)
# ─────────────────────────────────────────────
POINTS = [("3개월 전", 90), ("1개월 전", 30), ("1주 전", 7), ("하루 전", 1)]
OP_CLASSES = ["매수", "보유·중립", "매도"]
OP_COLORS = ["#2e8b57", "#9e9e9e", NEG]


def _grade_frame(b):
    g = b.get("grades")
    if g is None or not isinstance(g, pd.DataFrame) or g.empty or "ToGrade" not in g.columns:
        return None
    df = g.copy()
    idx = pd.to_datetime(df.index, errors="coerce")
    df["_d"] = idx.tz_localize(None) if getattr(idx, "tz", None) is not None else idx
    df = df[df["ToGrade"].astype(str).str.strip().ne("") & df["_d"].notna()]
    return df if not df.empty else None


def opinion_snapshots(sym, b):
    """시점별 [매수, 보유·중립, 매도] 수. (행 목록, 출처 설명) 또는 ([], None).
    해외: Yahoo 증권사 의견 변경 이력에서 그날까지 각 증권사의 마지막 의견(1년 이내).
    국내: 한투 종목투자의견 중 그날까지 90일 안에 나온 의견 수."""
    today = pd.Timestamp(date.today())
    rows = []
    ops = kr_data(sym).get("opinions") if kr_code(sym) else None
    if ops:
        df = pd.DataFrame(ops)
        if "invt_opnn" in df.columns:
            df["_d"] = pd.to_datetime(df.get("stck_bsop_date"), format="%Y%m%d", errors="coerce")
            df["분류"] = df["invt_opnn"].map(opinion_class)
            for label, days in POINTS:
                asof = today - pd.Timedelta(days=days)
                w = df[(df["_d"] <= asof) & (df["_d"] > asof - pd.Timedelta(days=90))]
                rows.append({"시점": label, "기준일": asof.strftime("%Y-%m-%d"),
                             **{c: int((w["분류"] == c).sum()) for c in OP_CLASSES}})
            return rows, "한국투자증권 종목투자의견(그날까지 90일 안에 나온 의견 수, 같은 증권사 중복 포함)"
    g = _grade_frame(b)
    if g is not None:
        for label, days in POINTS:
            asof = today - pd.Timedelta(days=days)
            w = g[(g["_d"] <= asof + pd.Timedelta(hours=23, minutes=59)) & (g["_d"] > asof - pd.Timedelta(days=365))]
            last = w.sort_values("_d").groupby("Firm").tail(1) if "Firm" in w.columns else w
            cls = last["ToGrade"].map(opinion_class)
            rows.append({"시점": label, "기준일": asof.strftime("%Y-%m-%d"),
                         **{c: int((cls == c).sum()) for c in OP_CLASSES}})
        return rows, "Yahoo Finance 증권사 의견 변경 이력(그날까지 각 증권사의 마지막 의견, 1년 이내)"
    return [], None


def _share(r):
    tot = sum(r[c] for c in OP_CLASSES)
    return None if not tot else r["매수"] / tot * 100


def opinion_heatmap(data):
    """관심 종목 전체를 한 그래프에: 칸 색 = 매수 비율, 칸 글자 = 매수 비율."""
    long = []
    for s, b in data.items():
        rows, _ = opinion_snapshots(s, b)
        for r in rows:
            tot = sum(r[c] for c in OP_CLASSES)
            sh = _share(r)
            long.append({"종목": name_of(s), "시점": r["시점"], "기준일": r["기준일"],
                         "매수 비율": sh, "글자": "-" if sh is None else f"{sh:.0f}%",
                         "매수": r["매수"], "보유·중립": r["보유·중립"], "매도": r["매도"], "의견 수": tot})
    if not long:
        st.caption("의견 이력 자료가 있는 종목이 없습니다.")
        return
    df = pd.DataFrame(long)
    order = [p for p, _ in POINTS]
    names = list(dict.fromkeys(df["종목"]))
    base = alt.Chart(df).encode(
        x=alt.X("시점:N", sort=order, title=None, axis=alt.Axis(orient="top", labelAngle=0)),
        y=alt.Y("종목:N", sort=names, title=None))
    hover = alt.selection_point(on="pointerover", fields=["종목", "시점"], empty=False, clear="pointerout")
    tips = ["종목", "시점", "기준일", alt.Tooltip("매수 비율:Q", format=".0f", title="매수 비율(%)"),
            "매수", "보유·중립", "매도", "의견 수"]
    rect = base.mark_rect(stroke="white", strokeWidth=2).encode(
        color=alt.Color("매수 비율:Q", scale=alt.Scale(domain=[0, 50, 100], range=[NEG, "#f3f3f3", "#2e8b57"]),
                        legend=alt.Legend(title="매수 비율(%)", orient="bottom")),
        opacity=alt.condition(hover, alt.value(1), alt.value(0.9)),
        tooltip=tips).add_params(hover)
    text = base.mark_text(fontSize=13).encode(
        text="글자:N",
        color=alt.condition("datum['매수 비율'] > 75 || datum['매수 비율'] < 20", alt.value("white"), alt.value("#222")),
        tooltip=tips)
    st.caption("관심 종목 전체 매수 의견 비율 · 왼쪽에서 오른쪽으로 갈수록 최근 · 칸에 마우스를 올리면 의견 수가 나옵니다")
    st.altair_chart((rect + text).properties(height=34 * len(names) + 40), width="stretch")
    chg = []
    for n in names:
        d = df[df["종목"] == n].set_index("시점")["매수 비율"]
        if pd.notna(d.get("3개월 전")) and pd.notna(d.get("하루 전")) and abs(d["하루 전"] - d["3개월 전"]) >= 5:
            chg.append(f"{n} {d['하루 전'] - d['3개월 전']:+.0f}%p")
    if chg:
        from core.ui import red_neg
        st.markdown(red_neg("3개월 사이 매수 비율이 5%p 넘게 바뀐 종목: " + ", ".join(chg)))


def opinion_trend_chart(sym, b):
    rows, src = opinion_snapshots(sym, b)
    if not rows:
        st.caption(f"{name_of(sym)}의 시점별 의견 자료가 없습니다.")
        return
    long = [{"시점": r["시점"], "기준일": r["기준일"], "의견": c, "수": r[c]} for r in rows for c in OP_CLASSES]
    df = pd.DataFrame(long)
    hover = alt.selection_point(on="pointerover", fields=["의견"], empty=False, clear="pointerout")
    ch = alt.Chart(df).mark_bar().encode(
        y=alt.Y("시점:N", sort=[p for p, _ in POINTS], title=None, axis=alt.Axis(labelOverlap=False)),
        x=alt.X("수:Q", stack="normalize", title="비중", axis=alt.Axis(format="%")),
        color=alt.Color("의견:N", sort=OP_CLASSES, scale=alt.Scale(domain=OP_CLASSES, range=OP_COLORS),
                        legend=alt.Legend(orient="bottom", title=None)),
        order=alt.Order("의견순:Q"),
        opacity=alt.condition(hover, alt.value(1), alt.value(0.85)),
        tooltip=["시점", "기준일", "의견", alt.Tooltip("수:Q", title="의견 수")],
    ).transform_calculate(의견순=f"indexof({OP_CLASSES}, datum.의견)").add_params(hover)
    st.caption(f"{name_of(sym)} 투자의견 구성 변화 (3개월 전 → 하루 전) · 막대에 마우스를 올리면 의견 수가 나옵니다")
    st.altair_chart(ch.properties(height=alt.Step(34)), width="stretch")
    tbl = pd.DataFrame([{"시점": r["시점"], "기준일": r["기준일"], "매수": r["매수"], "보유·중립": r["보유·중립"],
                         "매도": r["매도"], "매수 비율": "-" if _share(r) is None else f"{_share(r):.0f}%"}
                        for r in rows])
    show_table(tbl)
    st.caption(f"출처: {src}")


def firm_latest(sym, b):
    g = _grade_frame(b)
    if g is None or "Firm" not in g.columns:
        return
    last = g.sort_values("_d").groupby("Firm").tail(1).sort_values("_d", ascending=False)
    last = last[last["_d"] > pd.Timestamp(date.today() - timedelta(days=365))]
    if last.empty:
        return
    with st.expander(f"{name_of(sym)} 증권사별 최신 의견 {len(last)}곳 (최근 1년)"):
        show_table(pd.DataFrame({
            "증권사": last["Firm"], "최신 의견": last["ToGrade"], "분류": last["ToGrade"].map(opinion_class),
            "날짜": last["_d"].dt.strftime("%Y-%m-%d"),
            "목표주가": [fmt_price(_num(v), sym) for v in last.get("currentPriceTarget", [None] * len(last))]}))


def kis_opinion_summary(sym):
    """한투 투자의견 90일: (요약 dict, 표 DataFrame) 또는 (None, None)."""
    k = kr_data(sym)
    ops = k.get("opinions")
    if not ops:
        return None, None
    df = pd.DataFrame(ops)
    if df.empty or "invt_opnn" not in df.columns:
        return None, None
    df["분류"] = df["invt_opnn"].map(opinion_class)
    df["_d"] = pd.to_datetime(df.get("stck_bsop_date"), format="%Y%m%d", errors="coerce")
    df = df[df["_d"] > pd.Timestamp(date.today() - timedelta(days=90))].sort_values("_d", ascending=False)
    if df.empty:
        return None, None
    tgt = pd.to_numeric(df.get("hts_goal_prc"), errors="coerce")
    tgt = tgt[tgt > 0]
    cur = _f((k.get("price") or {}).get("stck_prpr"))
    summ = {"건수": len(df), "매수": int((df["분류"] == "매수").sum()), "보유": int((df["분류"] == "보유·중립").sum()),
            "매도": int((df["분류"] == "매도").sum()), "평균 목표가": tgt.mean() if len(tgt) else None,
            "최저": tgt.min() if len(tgt) else None, "최고": tgt.max() if len(tgt) else None, "현재가": cur}
    table = pd.DataFrame({
        "날짜": pd.to_datetime(df.get("stck_bsop_date"), format="%Y%m%d", errors="coerce").dt.strftime("%Y-%m-%d"),
        "투자의견": df["invt_opnn"], "직전 의견": df.get("rgbf_invt_opnn", ""),
        "목표가": [fmt_price(_f(v), sym) if _f(v) else "-" for v in df.get("hts_goal_prc", [None] * len(df))],
        "당시 전일 종가": [fmt_price(_f(v), sym) if _f(v) else "-" for v in df.get("stck_prdy_clpr", [None] * len(df))],
        "괴리율": [_pct(_f(v)) for v in df.get("dprt", [None] * len(df))]})
    return summ, table


def kis_estimate_table(sym):
    """한투 추정실적 원자료를 표로 (항목 × 결산년월)."""
    est = kr_data(sym).get("estimate") or {}
    heads = [str(x.get("dt", "")) for x in (est.get("output4") or []) if isinstance(x, dict)]
    frames = []
    for part, label in (("output2", "손익"), ("output3", "투자지표")):
        rows = est.get(part) or []
        for i, r in enumerate(rows if isinstance(rows, list) else [rows]):
            vals = [r.get(f"data{j}") for j in range(1, 6)]
            frames.append([label, r.get("item_kor_nm") or r.get("dt") or f"{label} {i + 1}"] + vals)
    if not frames:
        return None
    cols = ["구분", "항목"] + (heads[:5] + [f"기간{j}" for j in range(len(heads) + 1, 6)] if heads else [f"기간{j}" for j in range(1, 6)])
    return pd.DataFrame(frames, columns=cols[:7])


def supply_demand(sym):
    rows = kr_data(sym).get("investor") or []
    if not rows:
        st.caption("한국투자증권 수급 자료가 없습니다(키가 없거나 응답 없음).")
        return
    df = pd.DataFrame(rows)
    df["날짜"] = pd.to_datetime(df["stck_bsop_date"], format="%Y%m%d", errors="coerce")
    df = df.dropna(subset=["날짜"]).sort_values("날짜")
    cols = {"frgn_ntby_tr_pbmn": "외국인", "orgn_ntby_tr_pbmn": "기관", "prsn_ntby_tr_pbmn": "개인"}
    for c in cols:
        df[c] = pd.to_numeric(df.get(c), errors="coerce") / 100      # 백만원 → 억원
    sums = []
    for n in (5, 20):
        last = df.tail(n)
        sums.append({"기간": f"최근 {n}거래일"} | {ko: f"{last[c].sum():+,.0f}억 원" for c, ko in cols.items()})
    show_table(pd.DataFrame(sums))
    long = df.melt(id_vars="날짜", value_vars=list(cols), var_name="주체", value_name="순매수(억원)")
    long["주체"] = long["주체"].map(cols)
    hover = alt.selection_point(on="pointerover", fields=["날짜"], nearest=True, empty=False, clear="pointerout")
    ch = alt.Chart(long).mark_bar().encode(
        x=alt.X("날짜:T", title=None), y=alt.Y("순매수(억원):Q", title="순매수(억 원)"),
        xOffset="주체:N",
        color=alt.Color("주체:N", scale=alt.Scale(domain=["외국인", "기관", "개인"], range=["#0d7680", "#c05a00", "#9e9e9e"]),
                        legend=alt.Legend(orient="bottom", title=None)),
        opacity=alt.condition(hover, alt.value(1), alt.value(0.75)),
        tooltip=[alt.Tooltip("날짜:T", format="%Y-%m-%d"), "주체:N", alt.Tooltip("순매수(억원):Q", format=",.0f")],
    ).add_params(hover).properties(height=230)
    st.altair_chart(ch, width="stretch")
    st.caption("출처: 한국투자증권 Open API(투자자별 매매동향, 조회 전용) · 순매수 거래대금, 마이너스는 순매도")


# ─────────────────────────────────────────────
# 규칙 기반 메모
# ─────────────────────────────────────────────
RULES = """
- **발표 임박**: 실적 발표가 7일 안 (3일 안이면 빨강)
- **직전 분기**: 실제 EPS가 컨센서스보다 낮았음 · 10% 넘게 높았음 · 매출이 가이던스 범위를 벗어남
- **가이던스 대비 컨센서스**: 이번 분기 매출 컨센서스가 가이던스 중간값보다 3% 넘게 높거나 낮음
- **예상치 변화**: 올해 EPS 예상이 30일 사이 ±3% 넘게 바뀜 · 최근 30일 하향 수정이 상향보다 많음
- **목표주가**: 평균 목표주가가 현재가보다 낮음
"""


def memo(data, today):
    notes = []
    for s, b in data.items():
        n = name_of(s)
        d, est = next_date(b, today)
        if d is not None and 0 <= (d - today).days <= 7:
            k = (d - today).days
            notes.append(("warn" if k <= 3 else "watch",
                          f"**{n}** 실적 발표가 {d.month}월 {d.day}일({WEEK[d.weekday()]})입니다 (D-{k}{', 예상일' if est else ''})."))
        h = history(b)
        if not h.empty and pd.notna(h["서프라이즈"].iloc[-1]):
            v = float(h["서프라이즈"].iloc[-1])
            if v < 0:
                notes.append(("watch", f"**{n}** 직전 분기 EPS가 컨센서스보다 {v:.1f}% 낮았습니다."))
            elif v > 10:
                notes.append(("info", f"**{n}** 직전 분기 EPS가 컨센서스보다 {v:+.1f}% 높았습니다."))
        inc = income(b)
        if not inc.empty:
            g = guidance_for(s, inc.index[-1])
            rng = guide_revenue(g, inc, b)
            res = vs_range(_num(inc["매출"].iloc[-1]), rng)
            if rng and not res.startswith("범위 안"):
                notes.append(("info", f"**{n}** 직전 분기 매출이 회사 가이던스 {res}였습니다."))
            gn = next_guidance(s, inc.index[-1])
            rn, cn = guide_revenue(gn, inc, b), _cell(b["revenue"], "0q", "avg")
            if rn and cn:
                gap = (cn / ((rn[0] + rn[1]) / 2) - 1) * 100
                if abs(gap) >= 3:
                    notes.append(("watch", f"**{n}** 이번 분기 매출 컨센서스가 회사 가이던스 중간값보다 {gap:+.1f}%입니다."))
        c = trend_change(b, "0y", 30)
        if c is not None and abs(c) >= 3:
            notes.append(("watch" if c < 0 else "info", f"**{n}** 올해 EPS 예상이 30일 사이 {c:+.1f}% 바뀌었습니다."))
        up, dn = _cell(b["revisions"], "0y", "upLast30days"), _cell(b["revisions"], "0y", "downLast30days")
        if up is not None and dn is not None and dn > up:
            notes.append(("watch", f"**{n}** 최근 30일 EPS 하향 수정({dn:.0f}명)이 상향({up:.0f}명)보다 많습니다."))
        t = b.get("targets") or {}
        cur, mean = _num(t.get("current")), _num(t.get("mean"))
        if cur and mean and mean < cur:
            notes.append(("info", f"**{n}** 평균 목표주가가 현재가보다 {(mean / cur - 1) * 100:.1f}% 낮습니다."))
    order = {"warn": 0, "watch": 1, "info": 2}
    return sorted(notes, key=lambda x: order[x[0]])


# ─────────────────────────────────────────────
# 페이지
# ─────────────────────────────────────────────
def render():
    apply_loaded(st.session_state, "earn_tickers", "earn_pick")
    default = ", ".join(s for s, _ in DEFAULT)
    raw = st.text_input("관심 종목 (Yahoo Finance 코드, 쉼표로 구분 · 한국 종목은 005930.KS처럼)",
                        value=default, key="earn_tickers")
    symbols = list(dict.fromkeys(x.strip().upper() for x in raw.split(",") if x.strip()))[:20]
    if not symbols:
        st.info("종목 코드를 한 개 이상 넣어 주세요.")
        return
    today = date.today()
    with st.spinner("실적 자료를 불러오는 중..."):
        data, timing = load(symbols)

    kpis(data, today)
    st.markdown("---")
    st.markdown("**① 다음 실적 발표와 이번 분기 예상치** · 날짜는 현지 기준, 가까운 순")
    schedule(data, today)

    st.markdown("---")
    pick = st.selectbox("자세히 볼 종목 (②~⑤의 종목별 표·그래프)", symbols,
                        format_func=lambda s: f"{name_of(s)} ({s})", key="earn_pick")
    st.markdown(f"**② {name_of(pick)}: 가이던스 · 컨센서스 · 실적 비교** · 매출, 매출총이익, EPS")
    compare_table(pick, data[pick])
    with st.expander("전체 종목 직전 분기 한눈에 보기"):
        overview(data)

    st.markdown("---")
    st.markdown("**③ 최근 4분기 EPS 서프라이즈** · 실제 EPS가 컨센서스보다 몇 % 높았나")
    results(data, pick)

    st.markdown("---")
    st.markdown("**④ 예상치 변화** · 애널리스트 EPS 예상이 올라가는지 내려가는지")
    revisions(data, pick)

    st.markdown("---")
    st.markdown("**⑤ 애널리스트 의견 종합** · 투자의견 분포와 시점별 변화(3개월·1개월·1주·하루 전), 목표주가, 최근 의견 변경")
    analysts(data, pick)

    if kr_code(pick):
        st.markdown("---")
        st.markdown(f"**⑥ {name_of(pick)} 수급** · 외국인·기관·개인 순매수 (국내 종목)")
        supply_demand(pick)

    st.markdown("---")
    st.markdown("**⑦ 자동 메모** · 정해 둔 기준에 걸린 것만")
    memo_box(memo(data, today), RULES)

    bad = [s for s, b in data.items() if failed(b)]
    if bad:
        st.warning("자료를 받지 못한 종목: " + ", ".join(f"{name_of(s)}({s})" for s in bad))
    with st.expander("진단 (종목별 소요 시간·오류)"):
        show_table(pd.DataFrame([{"종목": name_of(s), "코드": s, "받는 데 걸린 시간(초)": timing[s],
                                  "과거 실적 분기 수": len(history(b)), "손익계산서 분기 수": len(income(b)),
                                  "오류": " / ".join(b["errors"] + (kr_data(s).get("errors", []) if kr_code(s) else []))}
                                 for s, b in data.items()]))
    st.caption("출처: Yahoo Finance(컨센서스·실적·손익계산서·투자의견·목표주가, yfinance로 받음) · 회사 가이던스는 회사 발표문에서 직접 확인해 넣음 · "
               "자료는 6시간 동안 저장해 두고 씁니다 · 한국 종목은 예상치가 비어 있을 수 있습니다")
