"""2번 금리·채권: 기준금리, 국채 금리, 수익률 곡선, 장단기 금리차, 한미 금리차, 신용 스프레드."""
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import altair as alt
import pandas as pd
import streamlit as st

from config.rates_series import ECOS, FRED, KR_CURVE, US_CURVE
from core.secrets import scrub
from core.ui import card, line_chart, memo_box, show_table
from sources.ecos import ecos_key, ecos_series
from sources.fred import fred_series

PERIODS = {"1년": 1, "3년": 3, "5년": 5, "10년": 10}
_CACHE = {}
_TTL = 60 * 60 * 3


# ─────────────────────────────────────────────
# 자료 불러오기 (동시에, 성공한 것만 3시간 저장)
# ─────────────────────────────────────────────
def _get(kind, code, start):
    key = (kind, str(code), start)
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < _TTL:
        return hit[1]
    s = fred_series(code, start) if kind == "fred" else ecos_series(*code, start)
    _CACHE[key] = (time.time(), s)
    return s


def load(years):
    start = (date.today() - timedelta(days=365 * max(years, 1) + 400)).isoformat()
    jobs = [("us_" + lab, "fred", code) for lab, _, code in US_CURVE]
    jobs += [(k, "fred", v) for k, v in FRED.items()]
    use_ecos = bool(ecos_key())
    if use_ecos:
        jobs += [("kr_" + lab, "ecos", ("817Y002", item)) for lab, _, item in KR_CURVE]
        jobs += [(k, "ecos", v) for k, v in ECOS.items()]

    def one(job):
        name, kind, code = job
        t0 = time.time()
        try:
            return name, _get(kind, code, start), None, time.time() - t0
        except Exception as e:
            return name, pd.Series(dtype=float, index=pd.DatetimeIndex([])), f"{type(e).__name__}: {scrub(e)[:100]}", time.time() - t0

    d, errors, timing = {}, {}, {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for name, s, err, sec in ex.map(one, jobs):
            d[name], timing[name] = s.sort_index(), round(sec, 1)
            if err:
                errors[name] = err
    d["kr_daily"] = use_ecos and not d.get("kr_10Y", pd.Series(dtype=float)).empty
    return d, errors, timing


# 진단표 등에 쓰는 이름 (코드 대신 알아보기 쉬운 이름)
LABELS = {
    "us_3M": "미국 국채 3개월", "us_2Y": "미국 국채 2년", "us_5Y": "미국 국채 5년",
    "us_10Y": "미국 국채 10년", "us_30Y": "미국 국채 30년",
    "fed_upper": "미국 기준금리(상단)", "t10y2y": "미국 10년-2년 금리차", "t10y3m": "미국 10년-3개월 금리차",
    "hy": "하이일드 회사채 스프레드", "ig": "투자등급 회사채 스프레드", "real10": "미국 10년 실질금리",
    "kr10_m": "한국 10년 국채(월평균)", "kr3m_m": "한국 3개월 금리(월평균)", "krcall_m": "한국 콜금리(월평균)",
    "kr_1Y": "한국 국고채 1년", "kr_3Y": "한국 국고채 3년", "kr_5Y": "한국 국고채 5년",
    "kr_10Y": "한국 국고채 10년", "kr_20Y": "한국 국고채 20년", "kr_30Y": "한국 국고채 30년",
    "kr_base": "한국 기준금리", "kr_aa": "한국 회사채 3년 AA-",
}
_CODES = {"us_" + lab: code for lab, _, code in US_CURVE} | dict(FRED) | \
    {"kr_" + lab: f"ECOS 817Y002/{item}" for lab, _, item in KR_CURVE} | \
    {k: f"ECOS {a}/{b}" for k, (a, b) in ECOS.items()}


def label_of(key):
    return LABELS.get(key, key)


def code_of(key):
    return _CODES.get(key, "")


# ─────────────────────────────────────────────
# 계산 도우미
# ─────────────────────────────────────────────
def last(s):
    s = s.dropna() if s is not None else s
    return (None, None) if s is None or s.empty else (float(s.iloc[-1]), s.index[-1])


def value_on(s, when):
    if s is None or s.empty:
        return None
    s2 = s[s.index <= when]
    return None if s2.empty else float(s2.iloc[-1])


def change_bp(s, days):
    v, d = last(s)
    if v is None:
        return None
    prev = value_on(s, d - timedelta(days=days))
    return None if prev is None else (v - prev) * 100


def cut(s, start):
    return s[s.index >= start]


def kr10(d):
    """한국 10년: ECOS 일별이 있으면 그것, 없으면 FRED 월평균."""
    return (d["kr_10Y"], "일별") if d["kr_daily"] else (d["kr10_m"], "월평균")


def kr_policy(d):
    if d["kr_daily"] and not d.get("kr_base", pd.Series(dtype=float)).empty:
        return d["kr_base"], "한국 기준금리"
    return d["krcall_m"], "한국 콜금리(월평균)"


# ─────────────────────────────────────────────
# 화면 조각
# ─────────────────────────────────────────────
def _kpi(col, label, s, unit="%", sign=False, monthly=False):
    v, dt = last(s)
    bp = change_bp(s, 30)
    if v is None:
        card(col, label, "-", caption="자료 없음")
        return
    val = f"{v:+.2f}{unit}" if sign else f"{v:.2f}{unit}"
    card(col, label, val, None if bp is None else f"{bp:+.0f}bp (1개월)",
         f"{dt.year}년 {dt.month}월" if monthly else dt.strftime("%Y-%m-%d"), value_num=v, delta_num=bp)


def kpis(d):
    st.markdown("##### 미국")
    c = st.columns(4)
    _kpi(c[0], "연준 기준금리(상단)", d["fed_upper"])
    _kpi(c[1], "국채 2년", d["us_2Y"])
    _kpi(c[2], "국채 10년", d["us_10Y"])
    _kpi(c[3], "10년-2년 금리차", d["t10y2y"], "%p", sign=True)

    st.markdown("##### 한국")
    c = st.columns(4)
    pol, pol_label = kr_policy(d)
    _kpi(c[0], pol_label, pol, monthly=not d["kr_daily"])
    if d["kr_daily"]:
        _kpi(c[1], "국고채 3년", d["kr_3Y"])
    else:
        _kpi(c[1], "3개월 금리(월평균)", d["kr3m_m"], monthly=True)
    k10, freq = kr10(d)
    _kpi(c[2], "국고채 10년" if freq == "일별" else "한국 10년 금리(월평균)", k10, monthly=freq == "월평균")
    us10 = d["us_10Y"].resample("MS").mean() if freq == "월평균" else d["us_10Y"]
    gap = (k10 - us10.reindex(k10.index, method="ffill" if freq == "일별" else None)).dropna()
    _kpi(c[3], "한미 10년 금리차", gap, "%p", sign=True, monthly=freq == "월평균")


def curve_chart(d):
    st.markdown("**① 수익률 곡선** · 최근, 1개월 전, 1년 전")
    v, today = last(d["us_10Y"])
    if v is None:
        st.caption("미국 국채 금리를 불러오지 못했습니다.")
        return
    rows = []
    for lab, when in [("최근", today), ("1개월 전", today - timedelta(days=30)), ("1년 전", today - timedelta(days=365))]:
        for country, spec in [("미국", US_CURVE)] + ([("한국", KR_CURVE)] if d["kr_daily"] else []):
            pre = "us_" if country == "미국" else "kr_"
            for m, yrs, _ in spec:
                val = value_on(d[pre + m], when)
                if val is not None:
                    rows.append({"국가": country, "시점": lab, "만기": m, "년": yrs, "금리": val,
                                 "기준일": value_date(d[pre + m], when)})
    df = pd.DataFrame(rows)
    order, colors = ["최근", "1개월 전", "1년 전"], ["#c05a00", "#7a7a7a", "#c8c8c8"]
    cols = st.columns(df["국가"].nunique())
    for col, ctry in zip(cols, df["국가"].unique()):
        sub = df[df["국가"] == ctry]
        ch = alt.Chart(sub).mark_line(point=alt.OverlayMarkDef(size=60, filled=True)).encode(
            x=alt.X("년:Q", scale=alt.Scale(type="log"), title="만기(년, 로그 눈금)",
                    axis=alt.Axis(values=sorted(sub["년"].unique()))),
            y=alt.Y("금리:Q", title="%", scale=alt.Scale(zero=False)),
            color=alt.Color("시점:N", sort=order, scale=alt.Scale(domain=order, range=colors),
                            legend=alt.Legend(orient="bottom", title=None)),
            tooltip=["시점", "만기", alt.Tooltip("금리:Q", format=".2f", title="금리(%)"), "기준일"],
        ).properties(height=260, title=f"{ctry} 국채")
        with col:
            st.altair_chart(ch, width="stretch")
    if not d["kr_daily"]:
        st.caption("한국 국고채 곡선은 한국은행 ECOS 자료가 연결될 때 표시됩니다(Streamlit Cloud에서는 대부분 막힘).")


def value_date(s, when):
    s2 = s[s.index <= when]
    return "" if s2.empty else s2.index[-1].strftime("%Y-%m-%d")


# ─────────────────────────────────────────────
# 규칙 기반 메모
# ─────────────────────────────────────────────
RULES = """
- **역전**: 미국 10년-2년 또는 10년-3개월 금리차가 0 아래 · 최근 3개월 안에 역전에서 벗어남
- **급변**: 미국 2년·10년, 한국 10년 금리가 1개월 사이 ±25bp 이상
- **정책금리**: 연준·한국 기준금리가 최근 3개월 사이 변경
- **신용**: 하이일드 스프레드가 최근 1년 중 상위·하위 10%
- **한미 금리차**: 3개월 사이 ±25bp 이상 변화
- **실질금리**: 미국 10년 실질금리가 2%를 넘음
"""


def memo(d):
    notes = []
    for key, name in [("t10y2y", "10년-2년"), ("t10y3m", "10년-3개월")]:
        v, dt = last(d[key])
        if v is None:
            continue
        rec = d[key][d[key].index >= dt - timedelta(days=90)]
        if v < 0:
            notes.append(("warn", f"미국 {name} 금리차가 {v:+.2f}%p로 **역전** 상태입니다."))
        elif (rec < 0).any():
            notes.append(("watch", f"미국 {name} 금리차가 최근 3개월 안에 **역전에서 벗어났습니다**(현재 {v:+.2f}%p)."))
    k10, freq = kr10(d)
    for s, name in [(d["us_2Y"], "미국 국채 2년"), (d["us_10Y"], "미국 국채 10년"), (k10, f"한국 10년({freq})")]:
        bp = change_bp(s, 30)
        if bp is not None and abs(bp) >= 25:
            notes.append(("watch", f"{name} 금리가 1개월 사이 **{bp:+.0f}bp** 움직였습니다."))
    pol, pol_label = kr_policy(d)
    for s, name in [(d["fed_upper"], "연준 기준금리"), (pol, pol_label)]:
        bp = change_bp(s, 90)
        if bp is not None and abs(bp) >= 10:
            notes.append(("info", f"{name}가 최근 3개월 사이 {bp:+.0f}bp 바뀌었습니다."))
    hv, hd = last(d["hy"])
    if hv is not None:
        yr = d["hy"][d["hy"].index >= hd - timedelta(days=365)]
        if len(yr) > 100:
            pct = (yr < hv).mean() * 100
            if pct >= 90:
                notes.append(("warn", f"하이일드 스프레드({hv:.2f}%p)가 최근 1년 중 상위 10%로, **위험 회피**가 커졌습니다."))
            elif pct <= 10:
                notes.append(("info", f"하이일드 스프레드({hv:.2f}%p)가 최근 1년 중 하위 10%로, 시장이 위험을 낮게 보고 있습니다."))
    kv, kd = last(k10)
    if kv is not None:
        us = d["us_10Y"]
        now_gap = kv - (value_on(us.resample("MS").mean(), kd) if freq == "월평균" else value_on(us, kd))
        k0, u0 = value_on(k10, kd - timedelta(days=90)), value_on(us, kd - timedelta(days=90))
        if k0 is not None and u0 is not None:
            chg = (now_gap - (k0 - u0)) * 100
            if abs(chg) >= 25:
                notes.append(("watch", f"한미 10년 금리차({now_gap:+.2f}%p)가 3개월 사이 {chg:+.0f}bp 바뀌었습니다."))
    rv, _ = last(d["real10"])
    if rv is not None and rv > 2:
        notes.append(("watch", f"미국 10년 실질금리가 {rv:.2f}%로 2%를 넘어, 주식 밸류에이션에 부담입니다."))
    order = {"warn": 0, "watch": 1, "info": 2}
    return sorted(notes, key=lambda n: order[n[0]])


# ─────────────────────────────────────────────
# 페이지
# ─────────────────────────────────────────────
def render():
    top = st.columns([4, 1])
    with top[1]:
        period = st.selectbox("차트 기간", list(PERIODS), index=1, key="rates_period")
    years = PERIODS[period]
    with st.spinner("금리 자료를 불러오는 중..."):
        d, errors, timing = load(years)
    start = pd.Timestamp(date.today() - timedelta(days=365 * years))

    kpis(d)
    st.markdown("---")
    curve_chart(d)

    st.markdown("---")
    st.markdown("**② 장단기 금리차** · 0 아래(점선)면 역전")
    sp = pd.concat([cut(d["t10y2y"], start).rename("10년-2년"), cut(d["t10y3m"], start).rename("10년-3개월")], axis=1)
    line_chart(sp, "%p", rule=0)

    st.markdown("---")
    st.markdown("**③ 한미 10년 금리** · 오른쪽은 한국 − 미국")
    k10, freq = kr10(d)
    us10 = d["us_10Y"].resample("MS").mean() if freq == "월평균" else d["us_10Y"]
    both = pd.concat([k10.rename(f"한국 10년({freq})"), us10.rename(f"미국 10년{'(월평균)' if freq == '월평균' else ''}")], axis=1)
    both = both.ffill() if freq == "일별" else both
    gap = (both.iloc[:, 0] - both.iloc[:, 1]).dropna().rename("한미 금리차")
    c1, c2 = st.columns(2)
    with c1:
        line_chart(cut(both, start).dropna(how="all"), "%", height=240)
    with c2:
        line_chart(cut(gap, start).to_frame(), "%p", rule=0, height=240)

    st.markdown("---")
    st.markdown("**④ 정책금리와 단기금리**")
    pol, pol_label = kr_policy(d)
    pr = pd.concat([cut(d["fed_upper"], start).rename("연준 기준금리(상단)"), cut(pol, start).rename(pol_label),
                    cut(d["us_3M"], start).rename("미국 3개월")], axis=1)
    line_chart(pr, "%", height=240)

    st.markdown("---")
    st.markdown("**⑤ 신용 스프레드·실질금리** · 스프레드가 오르면 위험 회피")
    cr = pd.concat([cut(d["hy"], start).rename("하이일드 스프레드"), cut(d["ig"], start).rename("투자등급 스프레드"),
                    cut(d["real10"], start).rename("미국 10년 실질금리")], axis=1)
    if d["kr_daily"] and not d.get("kr_aa", pd.Series(dtype=float)).empty:
        cr["한국 AA- − 국고 3년"] = cut(d["kr_aa"] - d["kr_3Y"].reindex(d["kr_aa"].index, method="ffill"), start)
    line_chart(cr, "%", height=240)
    if not d["hy"].empty and d["hy"].index[0] > start + timedelta(days=30):
        st.caption(f"하이일드·투자등급 스프레드는 FRED 공개 범위상 {d['hy'].index[0]:%Y년 %m월}부터 나옵니다.")

    st.markdown("---")
    st.markdown("**⑥ 자동 메모** · 정해 둔 기준에 걸린 것만")
    memo_box(memo(d), RULES)

    if errors:
        st.warning("불러오지 못한 자료: " + ", ".join(label_of(k) for k in errors))
    with st.expander("진단 (자료별 소요 시간·오류)"):
        show_table(pd.DataFrame([{"자료": label_of(k), "코드": code_of(k), "받는 데 걸린 시간(초)": timing[k],
                                  "받은 건수": len(d[k]), "오류": errors.get(k, "")} for k in timing]))
    src = "출처: FRED(미국 국채·기준금리·금리차·신용 스프레드·실질금리, 한국 금리 월평균은 OECD 자료)"
    if d["kr_daily"]:
        src += " · 한국은행 ECOS(국고채·기준금리·회사채)"
    st.caption(src + " · 자료는 3시간 동안 저장해 두고 씁니다")
