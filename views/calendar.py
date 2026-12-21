"""3번 경제 캘린더: FOMC·금통위, 미국·한국 주요 지표 발표 일정 (모두 한국시간)."""
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import altair as alt
import pandas as pd
import streamlit as st

from config.calendar_events import (BOK, FOMC, FRED_RELEASE_MAP, KINDS, KR_MONTHLY_FIRST, KR_SCHEDULE,
                                    SCHEDULE_END, SOURCES, US_SCHEDULE)
from core.secrets import scrub
from core.ui import PALETTE, card, fmt_value, memo_box, show_table
from sources.fred import _key as fred_key, fred_release_dates
from views import macro, rates

KST = ZoneInfo("Asia/Seoul")
ET = ZoneInfo("America/New_York")
WEEK = "월화수목금토일"
RANGES = {"앞으로 2주": 14, "앞으로 1개월": 31, "앞으로 3개월": 92}
STARS = {3: "★★★", 2: "★★", 1: "★"}
_CACHE = {}
_TTL = 60 * 60 * 6


def today_kst() -> date:
    return datetime.now(KST).date()


# ─────────────────────────────────────────────
# 일정 만들기
# ─────────────────────────────────────────────
def _when(kind, day: str):
    """(한국시간 날짜, 한국시간 시각 글자)."""
    k = KINDS[kind]
    d = date.fromisoformat(day)
    if "et" in k:
        hh, mm = map(int, k["et"].split(":"))
        t = datetime(d.year, d.month, d.day, hh, mm, tzinfo=ET).astimezone(KST)
        return t.date(), t.strftime("%H:%M")
    return d, k.get("kst", "-")


def _fred_supplement(start: date, end: date):
    """FRED 발표 일정에서 가까운 미국 지표 날짜를 보충 (6시간 저장)."""
    key = ("fred_dates", start.isoformat())
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < _TTL:
        return hit[1], None
    try:
        rows = fred_release_dates(start.isoformat(), end.isoformat())
    except Exception as e:
        return [], f"{type(e).__name__}: {scrub(e)[:100]}"
    out = [(FRED_RELEASE_MAP[r["name"]], r["date"]) for r in rows if r["name"] in FRED_RELEASE_MAP and r["date"]]
    _CACHE[key] = (time.time(), out)
    return out, None


def build_events(start: date, end: date):
    """start~end(한국시간) 사이 일정 목록과 FRED 보충 오류."""
    raw = [("fomc", d, note) for d, note in FOMC] + [("bok", d, "") for d in BOK]
    for sched in (US_SCHEDULE, KR_SCHEDULE):
        for kind, days in sched.items():
            raw += [(kind, d, "") for d in days]
    m = date(start.year, start.month, 1)
    while m <= end:
        raw += [(kind, m.isoformat(), "통상 일정") for kind in KR_MONTHLY_FIRST]
        m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
    extra, err = _fred_supplement(start - timedelta(days=1), min(end, start + timedelta(days=45)))
    seen = {(k, d) for k, d, _ in raw}
    raw += [(k, d, "FRED 일정") for k, d in extra if (k, d) not in seen]

    rows = []
    for kind, day, note in raw:
        d_kst, t_kst = _when(kind, day)
        if not (start <= d_kst <= end):
            continue
        k = KINDS[kind]
        rows.append(dict(kind=kind, 날짜=d_kst, 시각=t_kst, 국가=k["country"], 분류=k["group"],
                         일정=k["name"], 중요도=k["imp"], 비고=note))
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values(["날짜", "시각", "중요도"], ascending=[True, True, False]).reset_index(drop=True)
    return df, err


def _next_event(kind, after):
    """다음 일정 (한국시간 날짜, 시각)."""
    src = {"fomc": [d for d, _ in FOMC], "bok": BOK}.get(kind) or US_SCHEDULE.get(kind, []) + KR_SCHEDULE.get(kind, [])
    cands = sorted(_when(kind, d) for d in src)
    return next(((d, t) for d, t in cands if d >= after), (None, None))


# ─────────────────────────────────────────────
# 최근 값 (1·2번 탭과 같은 자료, 같은 저장소)
# ─────────────────────────────────────────────
def load_values():
    data, _, _ = macro.load(3)
    start = (date.today() - timedelta(days=800)).isoformat()
    out = dict(data)
    for key, code in [("fed_upper", "DFEDTARU"), ("kr_call", "IRSTCI01KRM156N")]:
        try:
            out[key] = rates._get("fred", code, start)
        except Exception:
            out[key] = pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    return out


def _unit(vkey):
    if vkey in macro.BY_ID:
        ind = macro.BY_ID[vkey]
        return ind["unit"], ind["freq"]
    return "%", "D" if vkey == "fed_upper" else "M"


def value_info(vals, vkey):
    """(최근 값 글자, 변화 글자, 변화 숫자, 기준 시점)"""
    if not vkey or vkey not in vals:
        return "-", "", None, ""
    s = vals[vkey].dropna()
    if vkey == "fed_upper":
        s = s[s.diff().fillna(1) != 0]        # 바뀐 날만 남겨 '직전 결정 대비'로
    if s.empty:
        return "-", "", None, ""
    unit, freq = _unit(vkey)
    v = float(s.iloc[-1])
    prev = float(s.iloc[-2]) if len(s) > 1 else None
    if prev is None:
        chg_txt, chg = "", None
    else:
        chg = v - prev
        chg_txt = (f"{chg / 10:+,.1f}만" if unit in ("천명", "천건") else
                   f"{chg * 100:+.0f}bp" if vkey in ("fed_upper", "kr_call") else f"{chg:+.2f}%p")
    return fmt_value(v, unit), chg_txt, chg, macro.when_label(s.index[-1], freq)


# ─────────────────────────────────────────────
# 화면 조각
# ─────────────────────────────────────────────
def _fmt_day(d: date, year=False):
    return (f"{d.year}년 " if year else "") + f"{d.month}월 {d.day}일({WEEK[d.weekday()]})"


def kpis(today):
    cols = st.columns(4)
    for col, kind, label in [(cols[0], "fomc", "다음 FOMC 결정"), (cols[1], "bok", "다음 금통위"),
                             (cols[2], "us_cpi", "다음 미국 CPI"), (cols[3], "us_jobs", "다음 미국 고용보고서")]:
        d, t = _next_event(kind, today)
        if d is None:
            card(col, label, "-", caption="일정표에 없음")
        else:
            n = (d - today).days
            card(col, label, _fmt_day(d), f"D-{n}" if n else "오늘", f"한국시간 {t}")


def schedule_table(df, vals):
    if df.empty:
        st.caption("이 기간에 등록된 일정이 없습니다.")
        return
    rows = []
    for _, r in df.iterrows():
        v, chg, _, when = value_info(vals, KINDS[r["kind"]]["value"])
        rows.append({"날짜": _fmt_day(r["날짜"]), "한국시간": r["시각"], "국가": r["국가"], "일정": r["일정"],
                     "중요도": STARS[r["중요도"]], "최근 값": v, "직전 대비": chg,
                     "최근 값 기준": when, "비고": r["비고"]})
    show_table(pd.DataFrame(rows), height=min(38 * len(rows) + 40, 560))


def timeline(df):
    sub = df[df["kind"] != "us_claims"].copy()
    if sub.empty:
        st.caption("표시할 일정이 없습니다.")
        return
    sub["날짜"] = pd.to_datetime(sub["날짜"])
    sub["중요도표시"] = sub["중요도"].map(STARS)
    hover = alt.selection_point(nearest=True, on="pointerover", empty=False, clear="pointerout")
    ch = alt.Chart(sub).mark_circle().encode(
        x=alt.X("날짜:T", title=None, axis=alt.Axis(format="%m/%d")),
        y=alt.Y("분류:N", title=None, sort=["중앙은행", "물가", "고용", "성장·소비"]),
        color=alt.Color("국가:N", scale=alt.Scale(domain=["미국", "한국"], range=[PALETTE[0], PALETTE[1]]),
                        legend=alt.Legend(orient="bottom", title=None)),
        size=alt.Size("중요도:Q", scale=alt.Scale(domain=[1, 3], range=[60, 320]), legend=None),
        opacity=alt.condition(hover, alt.value(1), alt.value(0.75)),
        tooltip=[alt.Tooltip("날짜:T", title="날짜(한국)", format="%Y-%m-%d"), alt.Tooltip("시각:N", title="한국시간"),
                 "국가:N", "일정:N", alt.Tooltip("중요도표시:N", title="중요도")],
    ).add_params(hover).properties(height=230)
    st.altair_chart(ch, width="stretch")


def central_banks(today, vals):
    c1, c2 = st.columns(2)
    for col, title, items in [(c1, "FOMC (미국 연준)", [(d, n) for d, n in FOMC]),
                              (c2, "금통위 (한국은행)", [(d, "") for d in BOK])]:
        kind = "fomc" if col is c1 else "bok"
        rows, nxt = [], None
        for d, note in items:
            dk, t = _when(kind, d)
            if dk < today:
                state = "지남"
            elif nxt is None:
                nxt, state = dk, f"다음 (D-{(dk - today).days})"
            else:
                state = "예정"
            rows.append({"결정일(한국)": _fmt_day(dk, year=True), "시각": t, "상태": state, "비고": note})
        with col:
            st.markdown(f"**{title}**")
            show_table(pd.DataFrame(rows))
    v, chg, _, when = value_info(vals, "fed_upper")
    if v != "-":
        st.caption(f"미국 기준금리 상단 {v} · 직전 결정 대비 {chg} ({when} 적용) · "
                   "FOMC 날짜는 직전 회의에서 확정됩니다. 금통위 결정은 통상 오전에 발표됩니다.")


def recent_results(vals, today):
    rows = []
    for kind, k in KINDS.items():
        if not k["value"] or kind in ("fomc", "bok"):
            continue
        v, chg, _, when = value_info(vals, k["value"])
        d, _ = _next_event(kind, today)
        rows.append({"국가": k["country"], "지표": macro.BY_ID[k["value"]]["name"] if k["value"] in macro.BY_ID else k["name"],
                     "최근 값": v, "직전 대비": chg, "기준": when, "다음 발표": _fmt_day(d) if d else "-"})
    show_table(pd.DataFrame(rows))


# ─────────────────────────────────────────────
# 규칙 기반 메모
# ─────────────────────────────────────────────
RULES = """
- **중앙은행**: FOMC·금통위 결정이 7일 안 (3일 안이면 빨강)
- **핵심 지표**: 중요도 ★★★ 미국·한국 지표가 3일 안
- **이번 주**: 7일 안 ★★★ 일정 개수
- **지난 결정**: 최근 FOMC에서 기준금리가 바뀌었으면 알림
- **일정표 관리**: 등록된 일정이 60일 안에 끝나면 갱신 필요 알림
"""


def memo(today, vals):
    notes = []
    for kind, name in [("fomc", "FOMC"), ("bok", "금통위")]:
        d, t = _next_event(kind, today)
        if d is not None and (d - today).days <= 7:
            n = (d - today).days
            notes.append(("warn" if n <= 3 else "watch",
                          f"**{name} 금리 결정**이 {_fmt_day(d)} {t}(한국시간)에 있습니다 (D-{n})."))
    week, _ = build_events(today, today + timedelta(days=7))
    if not week.empty:
        hi = week[(week["중요도"] == 3) & (week["kind"].isin(["fomc", "bok"]) == False)]  # noqa: E712
        for _, r in hi[hi["날짜"] <= today + timedelta(days=3)].iterrows():
            notes.append(("watch", f"{r['국가']} **{r['일정']}** 발표가 {_fmt_day(r['날짜'])} {r['시각']}(한국시간)입니다."))
        n3 = int((week["중요도"] == 3).sum())
        notes.append(("info", f"앞으로 7일 동안 중요도 ★★★ 일정이 {n3}건 있습니다."))
    v, chg, num, when = value_info(vals, "fed_upper")
    if num:
        last_fomc = max((date.fromisoformat(d) for d, _ in FOMC if date.fromisoformat(d) < today), default=None)
        notes.append(("info", f"미국 기준금리 상단이 직전 결정 대비 {chg} 바뀌어 {v}입니다 ({when}부터 적용"
                               + (f", 최근 FOMC {_fmt_day(last_fomc)})." if last_fomc else ").")))
    end = date.fromisoformat(SCHEDULE_END)
    if (end - today).days <= 60:
        notes.append(("watch", f"등록된 일정표가 {end}에 끝납니다. 새 일정을 config/calendar_events.py에 넣어 주세요."))
    order = {"warn": 0, "watch": 1, "info": 2}
    return sorted(notes, key=lambda n: order[n[0]])


# ─────────────────────────────────────────────
# 페이지
# ─────────────────────────────────────────────
def render():
    top = st.columns([4, 1])
    with top[1]:
        rng = st.selectbox("일정 범위", list(RANGES), index=0, key="cal_range")
    today = today_kst()
    end = today + timedelta(days=RANGES[rng])
    with st.spinner("일정과 최근 값을 불러오는 중..."):
        df, fred_err = build_events(today, end)
        vals = load_values()

    kpis(today)
    st.markdown("---")
    st.markdown(f"**① 발표 일정** · {rng}, 모두 한국시간 · 최근 값은 직전 발표 결과")
    schedule_table(df, vals)

    st.markdown("---")
    st.markdown("**② 한눈에 보기** · 앞으로 3개월, 점이 클수록 중요 (주간 실업수당 청구는 제외)")
    df90, _ = build_events(today, today + timedelta(days=92))
    timeline(df90)

    st.markdown("---")
    st.markdown("**③ 중앙은행 회의 일정**")
    central_banks(today, vals)

    st.markdown("---")
    st.markdown("**④ 최근 발표 결과와 다음 발표일**")
    recent_results(vals, today)

    st.markdown("---")
    st.markdown("**⑤ 자동 메모** · 정해 둔 기준에 걸린 것만")
    memo_box(memo(today, vals), RULES)

    with st.expander("진단 (일정 자료)"):
        show_table(pd.DataFrame([
            {"자료": "직접 넣은 일정표(연준·BLS·백악관·한국은행 발표)", "상태": f"{SCHEDULE_END}까지 등록", "오류": ""},
            {"자료": "FRED 발표 일정(가까운 미국 일정 보충)",
             "상태": "사용 안 함(FRED 키 없음)" if not fred_key() else "실패" if fred_err else "사용",
             "오류": fred_err or ""},
        ]))
    st.caption("출처: " + " · ".join(f"[{n}]({u})" for n, u in SOURCES)
               + " · 한국은행 일정 발표 · 시장 예상치는 무료 공개 자료가 없어 넣지 않았습니다")
