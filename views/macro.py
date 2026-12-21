"""1번 거시지표: 성장·물가·고용·소비·교역 (미국·한국)."""
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from config.macro_indicators import INDICATORS, KPI_KR, KPI_US, SOURCE_LINKS
from core.secrets import scrub
from core.ui import bar_chart, fmt_value, kpi_card, line_chart, memo_box, style_neg, show_table
from sources.fred import fred_series
from sources.oecd import oecd_series

PERIODS = {"3년": 3, "5년": 5, "10년": 10, "20년": 20}
FREQ_WORD = {"M": "전월", "Q": "전분기", "W": "전주", "D": "전일"}
BY_ID = {i["id"]: i for i in INDICATORS}


# ─────────────────────────────────────────────
# 자료 불러오기 + 가공
# ─────────────────────────────────────────────
_CACHE = {}          # (source, code, start) -> (저장 시각, Series). 성공한 것만 저장
_TTL = 60 * 60 * 6


def _raw(ind, start):
    key = (ind["source"], str(ind["code"]), start)
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < _TTL:
        return hit[1]
    s = _fetch(ind, start)
    _CACHE[key] = (time.time(), s)
    return s


def _fetch(ind, start):
    if ind["source"] == "fred":
        return fred_series(ind["code"], start)
    if ind["source"] == "oecd":
        flow, key = ind["code"]
        return oecd_series(flow, key, start)
    raise ValueError(ind["source"])


def transform(ind, s: pd.Series) -> pd.Series:
    s = s.sort_index() * ind.get("scale", 1)
    t = ind["transform"]
    if t == "yoy":
        lag = {"M": 12, "Q": 4}[ind["freq"]]
        s = (s / s.shift(lag) - 1) * 100
    elif t == "diff":
        s = s.diff()
    elif t == "ma4":
        s = s.rolling(4).mean()
    return s.dropna().rename(ind["name"])


def load(years: int):
    """모든 지표를 동시에 불러와 ({id: Series}, {지표명: 오류}) 반환. 변환용으로 2년 더 받음."""
    start = (date.today() - timedelta(days=365 * (years + 2))).isoformat()

    def one(ind):
        t0 = time.time()
        try:
            return ind, transform(ind, _raw(ind, start)), None, time.time() - t0
        except Exception as e:
            return ind, pd.Series(dtype=float, name=ind["name"], index=pd.DatetimeIndex([])), \
                f"{type(e).__name__}: {scrub(e)[:120]}", time.time() - t0

    data, errors, timing = {}, {}, {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for ind, s, err, sec in ex.map(one, INDICATORS):
            data[ind["id"]] = s
            timing[ind["id"]] = round(sec, 1)
            if err:
                errors[f'{ind["country"]} {ind["name"]}'] = err
    return data, errors, timing


def last_two(s):
    s = s.dropna()
    if s.empty:
        return None, None, None
    prev = float(s.iloc[-2]) if len(s) > 1 else None
    return float(s.iloc[-1]), prev, s.index[-1]


def when_label(ts, freq):
    if ts is None:
        return None
    if freq == "Q":
        return f"{ts.year}년 {ts.quarter}분기"
    if freq == "M":
        return f"{ts.year}년 {ts.month}월"
    return ts.strftime("%Y-%m-%d")


# ─────────────────────────────────────────────
# 규칙 기반 메모
# ─────────────────────────────────────────────
RULES = """
- **물가**: 미국 CPI 상승률이 3개월 전보다 0.3%p 이상 오르거나 내림 · 근원 PCE와 목표(2%)의 차이 · 한국 CPI가 목표(2%)에서 0.5%p 넘게 벗어남
- **고용**: 미국 실업률 3개월 평균이 지난 12개월 최저보다 0.5%p 이상 높음(삼의 법칙, 0.3%p부터 주의) · 비농업 고용 3개월 평균이 5만 명 미만 · 신규 실업수당 청구가 3개월 사이 15% 이상 증가
- **성장**: 미국·한국 GDP가 마이너스 성장
- **심리**: 미시간대 소비자심리가 지난 10년 중 하위 10%
- **교역**: 한국 수출 증가율의 부호가 최근 3개월 안에 바뀜
- **한국 고용**: 실업률이 3개월 사이 0.3%p 이상 상승
"""


def _ago(s, months):
    s = s.dropna()
    if s.empty:
        return None
    cut = s.index[-1] - pd.DateOffset(months=months)
    s2 = s[s.index <= cut]
    return None if s2.empty else float(s2.iloc[-1])


def build_memo(d):
    notes = []
    cpi = d["us_cpi"]
    if not cpi.empty:
        now, before = float(cpi.iloc[-1]), _ago(cpi, 3)
        if before is not None and abs(now - before) >= 0.3:
            word = "오르는" if now > before else "내려오는"
            notes.append(("watch", f"미국 CPI 상승률이 {now:.1f}%로 3개월 전({before:.1f}%)보다 **{word} 흐름**입니다."))
    pce = d["us_core_pce"]
    if not pce.empty:
        v = float(pce.iloc[-1])
        lvl = "warn" if v >= 3 else "watch" if v >= 2.5 else "info"
        notes.append((lvl, f"근원 PCE 상승률 {v:.2f}%로 연준 목표(2%)보다 {v - 2:+.2f}%p입니다."))
    un = d["us_unrate"]
    if len(un) >= 15:
        avg3 = un.rolling(3).mean()
        gap = float(avg3.iloc[-1] - avg3.iloc[-13:-1].min())
        if gap >= 0.5:
            notes.append(("warn", f"**삼의 법칙 발동**: 실업률 3개월 평균이 지난 12개월 최저보다 {gap:.2f}%p 높습니다(경기침체 신호로 쓰임)."))
        elif gap >= 0.3:
            notes.append(("watch", f"삼의 법칙 지표가 {gap:.2f}%p로 기준(0.5%p)에 가까워지고 있습니다."))
    pay = d["us_payrolls"]
    if len(pay) >= 3:
        avg = float(pay.iloc[-3:].mean())
        if float(pay.iloc[-1]) < 0:
            notes.append(("warn", f"비농업 고용이 최근 달에 **{pay.iloc[-1]:,.0f}천 명 감소**했습니다."))
        elif avg < 50:
            notes.append(("watch", f"비농업 고용 증가가 3개월 평균 {avg:,.0f}천 명으로 둔화했습니다."))
    cl = d["us_claims"]
    if not cl.empty:
        before = _ago(cl, 3)
        if before and (cl.iloc[-1] / before - 1) >= 0.15:
            notes.append(("watch", f"신규 실업수당 청구(4주 평균)가 3개월 사이 {(cl.iloc[-1] / before - 1) * 100:.0f}% 늘었습니다."))
    for key, label in [("us_gdp", "미국"), ("kr_gdp", "한국")]:
        v, _, ts = last_two(d[key])
        if v is not None and v < 0:
            notes.append(("warn", f"{label} GDP가 {when_label(ts, 'Q')} **마이너스 성장**({v:.2f}%)했습니다."))
    se = d["us_sentiment"]
    if len(se) > 24:
        ten = se[se.index >= se.index[-1] - pd.DateOffset(years=10)]
        if float(se.iloc[-1]) <= ten.quantile(0.1):
            notes.append(("watch", f"미시간대 소비자심리({se.iloc[-1]:.1f})가 지난 10년 중 하위 10% 수준입니다."))
    kc = d["kr_cpi"]
    if not kc.empty:
        v = float(kc.iloc[-1])
        if abs(v - 2) > 0.5:
            notes.append(("watch", f"한국 CPI 상승률 {v:.2f}%로 한국은행 목표(2%)에서 {v - 2:+.2f}%p 벗어나 있습니다."))
    ex = d["kr_exports"]
    if len(ex) >= 4:
        rec = ex.iloc[-4:]
        if (rec > 0).any() and (rec < 0).any():
            word = "플러스로 돌아섰습니다" if rec.iloc[-1] > 0 else "마이너스로 돌아섰습니다"
            notes.append(("info", f"한국 수출 증가율이 최근 3개월 안에 {word} (최근 {rec.iloc[-1]:+.1f}%)."))
    ku = d["kr_unrate"]
    if not ku.empty:
        before = _ago(ku, 3)
        if before is not None and ku.iloc[-1] - before >= 0.3:
            notes.append(("watch", f"한국 실업률이 3개월 사이 {ku.iloc[-1] - before:+.1f}%p 올랐습니다."))
    order = {"warn": 0, "watch": 1, "info": 2}
    return sorted(notes, key=lambda n: order[n[0]])


# ─────────────────────────────────────────────
# 화면
# ─────────────────────────────────────────────
def _cards(d, ids):
    cols = st.columns(len(ids))
    for col, i in zip(cols, ids):
        ind = BY_ID[i]
        v, prev, ts = last_two(d[i])
        kpi_card(col, ind["name"], v, ind["unit"], prev, when_label(ts, ind["freq"]), FREQ_WORD[ind["freq"]])


def _cut(s, start):
    return s[s.index >= start]


def render():
    top = st.columns([4, 1])
    with top[1]:
        period = st.selectbox("차트 기간", list(PERIODS), index=1, key="macro_period")
    years = PERIODS[period]
    with st.spinner("거시지표를 불러오는 중..."):
        d, failed, timing = load(years)
    start = pd.Timestamp(date.today() - timedelta(days=365 * years))

    st.markdown("##### 미국")
    _cards(d, KPI_US)
    st.markdown("##### 한국")
    _cards(d, KPI_KR)

    st.markdown("---")
    st.markdown("**① 물가** · 점선은 물가 목표 2%")
    infl = pd.concat([_cut(d[k], start) for k in ["us_cpi", "us_core_cpi", "us_core_pce", "kr_cpi"]], axis=1)
    infl.columns = ["미국 CPI", "미국 근원 CPI", "미국 근원 PCE", "한국 CPI"]
    line_chart(infl, "전년비(%)", rule=2)

    st.markdown("---")
    st.markdown("**② 고용**")
    c1, c2 = st.columns(2)
    with c1:
        un = pd.concat([_cut(d["us_unrate"], start).rename("미국"), _cut(d["kr_unrate"], start).rename("한국")], axis=1)
        st.caption("실업률(%)")
        line_chart(un, "%", height=230)
    with c2:
        st.caption("미국 비농업 고용 증감(천 명)")
        bar_chart(_cut(d["us_payrolls"], start), "천 명", height=230)

    st.markdown("---")
    st.markdown("**③ 성장**")
    c1, c2 = st.columns(2)
    with c1:
        st.caption("미국 실질 GDP(전기비 연율, %)")
        bar_chart(_cut(d["us_gdp"], start), "%", height=220)
    with c2:
        st.caption("한국 실질 GDP(전기비, %)")
        bar_chart(_cut(d["kr_gdp"], start), "%", height=220)

    st.markdown("---")
    st.markdown("**④ 소비·생산·교역**")
    c1, c2 = st.columns(2)
    with c1:
        act = pd.concat([_cut(d[k], start) for k in ["us_retail", "us_ip", "kr_exports"]], axis=1)
        act.columns = ["미국 소매판매", "미국 산업생산", "한국 수출"]
        st.caption("전년비(%)")
        line_chart(act, "%", rule=0, height=230)
    with c2:
        st.caption("미시간대 소비자심리")
        line_chart(_cut(d["us_sentiment"], start).to_frame("소비자심리"), "pt", height=230)

    st.markdown("---")
    st.markdown("**⑤ 자동 메모** · 정해 둔 기준에 걸린 것만")
    memo_box(build_memo(d), RULES)

    with st.expander("전체 지표 표"):
        rows = []
        for ind in INDICATORS:
            v, prev, ts = last_two(d[ind["id"]])
            code = ind["code"] if isinstance(ind["code"], str) else ind["code"][1]
            rows.append({
                "국가": ind["country"], "분류": ind["group"], "지표": ind["name"],
                "최근": fmt_value(v, ind["unit"]), "이전": fmt_value(prev, ind["unit"]),
                "기준": when_label(ts, ind["freq"]) or "-",
                "출처": SOURCE_LINKS[ind["source"]].format(code=code),
            })
        st.dataframe(style_neg(pd.DataFrame(rows)), hide_index=True, width="stretch",
                     column_config={"출처": st.column_config.LinkColumn("출처", display_text="열기")})

    if failed:
        st.warning("불러오지 못한 지표: " + ", ".join(failed))
    with st.expander("진단 (자료별 소요 시간·오류)"):
        show_table(pd.DataFrame([
            {"지표": f'{i["country"]} {i["name"]}',
             "코드": i["code"] if isinstance(i["code"], str) else "OECD " + i["code"][1],
             "받는 데 걸린 시간(초)": timing.get(i["id"]),
             "받은 건수": len(d[i["id"]]), "오류": failed.get(f'{i["country"]} {i["name"]}', "")}
            for i in INDICATORS]))
    st.caption("출처: FRED(미국 지표, 한국 GDP·실업률·수출) · OECD(한국 CPI) · 자료는 6시간 동안 저장해 두고 씁니다")
