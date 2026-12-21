"""모든 카테고리가 같이 쓰는 화면 조각: 수치 카드, 선·막대 차트, 표, 자동 메모.
마이너스 숫자는 앱 전체에서 붉은 글씨(NEG)로 표시."""
import html
import re

import altair as alt
import pandas as pd
import streamlit as st

ACCENT = "#0d7680"
NEG = "#d32f2f"          # 마이너스 숫자 색
PALETTE = ["#0d7680", "#c05a00", "#7b4fa0", "#5b6abf", "#7a7a7a", "#2e8b57",
           "#b8860b", "#e377c2", "#17becf", "#8c564b", "#1f3a93", "#9acd32", "#ff7f50", "#4b0082"]

# 문장 속 마이너스 숫자: 앞이 글자·숫자가 아닐 때만 (10년-2년, 2026-12-17 같은 건 제외)
_NEG_RE = re.compile(r"(?<![\w.)])([-−]\d[\d,]*(?:\.\d+)?\s?(?:%p|%|bp|천 명|만 명|만 건|천건|천명|억 원|조 원|억 달러|조 달러|원|배)?)")


def red_neg(text: str) -> str:
    """마크다운 문장 안의 마이너스 숫자를 붉은 글씨로."""
    return _NEG_RE.sub(lambda m: f":red[{m.group(1)}]", text)


def is_neg(v) -> bool:
    if v is None:
        return False
    if isinstance(v, (int, float)):
        return not pd.isna(v) and v < 0
    m = re.match(r"^\s*[-−](\d[\d,]*(?:\.\d+)?)", str(v))
    return bool(m) and float(m.group(1).replace(",", "")) != 0     # '-0.0'처럼 반올림해 0이면 빨강 아님


def style_neg(df: pd.DataFrame):
    """표에서 마이너스 값(숫자 또는 '-'로 시작하는 숫자 글자)을 붉은 글씨로."""
    return df.style.map(lambda v: f"color:{NEG}; font-weight:600" if is_neg(v) else "").format(precision=1, na_rep="")


def show_table(df: pd.DataFrame, **kw):
    st.dataframe(style_neg(df), hide_index=True, width="stretch", **kw)
    _ctx("표", df.head(20).to_csv(index=False, float_format="%.2f")[:2500])


def _ctx(kind, text):
    try:
        from core import context
        context.add(kind, text)
    except Exception:
        pass


def card(col, label, value, delta=None, caption=None, value_num=None, delta_num=None):
    """수치 카드. 값·변화가 마이너스면 붉은 글씨."""
    vneg = is_neg(value_num if value_num is not None else value)
    dneg = is_neg(delta) and (delta_num is None or is_neg(delta_num))
    parts = [f'<div class="kpi-l">{html.escape(label)}</div>',
             f'<div class="kpi-v" style="color:{NEG if vneg else "inherit"}">{html.escape(str(value))}</div>']
    if delta:
        parts.append(f'<div class="kpi-d" style="color:{NEG if dneg else "#5f6b6b"}">{html.escape(delta)}</div>')
    parts.append(f'<div class="kpi-c">{html.escape(caption or "자료 없음")}</div>')
    with col:
        st.markdown(f'<div class="kpi">{"".join(parts)}</div>', unsafe_allow_html=True)
    _ctx("수치", f"{label}: {value}" + (f" ({delta})" if delta else "") + (f" · {caption}" if caption else ""))


def fmt_value(v, unit):
    if v is None or pd.isna(v):
        return "-"
    if unit in ("천명", "천건"):
        return f"{v / 10:,.1f}만 {unit[1:]}"
    if unit == "pt":
        return f"{v:.1f}"
    return f"{v:.2f}{unit}" if abs(v) < 10 else f"{v:.1f}{unit}"


def kpi_card(col, label, value, unit, prev=None, when=None, freq_word="전기"):
    delta, d = None, None
    if prev is not None and value is not None and not pd.isna(prev):
        d = value - prev
        if unit in ("천명", "천건"):
            delta = f"{d / 10:+,.1f}만 {unit[1:]} ({freq_word} 대비)"
        elif unit == "pt":
            delta = f"{d:+.1f} ({freq_word} 대비)"
        else:
            delta = f"{d:+.2f}%p ({freq_word} 대비)"
    card(col, label, fmt_value(value, unit), delta, when, value_num=value, delta_num=d)


def line_chart(df: pd.DataFrame, y_title: str, rule=None, height=260):
    """선 차트. 마우스를 올리면 가장 가까운 날짜에 세로선이 생기고, 그 날짜의 모든 지표 값이 팝업으로 뜸."""
    if df.dropna(how="all").empty:
        st.caption("자료를 불러오지 못했습니다.")
        return
    df = df.copy()
    df.columns = [str(c) for c in df.columns]
    names = list(df.columns)
    long = df.rename_axis("날짜").reset_index().melt("날짜", var_name="지표", value_name="값").dropna()
    color = alt.Color("지표:N", scale=alt.Scale(domain=names, range=PALETTE),
                      legend=alt.Legend(orient="bottom", title=None))
    hover = alt.selection_point(nearest=True, on="pointerover", fields=["날짜"], empty=False, clear="pointerout")

    base = alt.Chart(long).encode(x=alt.X("날짜:T", title=None))
    lines = base.mark_line().encode(
        y=alt.Y("값:Q", title=y_title, scale=alt.Scale(zero=False)), color=color)
    points = lines.mark_point(filled=True, size=45).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0)))
    tips = [alt.Tooltip("날짜:T", title="날짜", format="%Y-%m-%d")] + [
        alt.Tooltip(f"{n}:Q", title=n, format=",.2f") for n in names]
    vline = base.transform_pivot("지표", value="값", groupby=["날짜"]).mark_rule(color="#7a7a7a").encode(
        opacity=alt.condition(hover, alt.value(0.6), alt.value(0)), tooltip=tips,
    ).add_params(hover)
    ch = alt.layer(lines, points, vline)
    if rule is not None:
        ch = alt.layer(ch, alt.Chart(pd.DataFrame({"y": [rule]})).mark_rule(
            color="#990f3d", strokeDash=[4, 3]).encode(y="y:Q"))
    st.altair_chart(ch.properties(height=height), width="stretch")


def bar_chart(s: pd.Series, y_title: str, height=240):
    """막대 차트. 마우스를 올린 막대가 진해지고 날짜와 값이 팝업으로 뜸."""
    s = s.dropna()
    if s.empty:
        st.caption("자료를 불러오지 못했습니다.")
        return
    df = s.rename("값").rename_axis("날짜").reset_index()
    hover = alt.selection_point(nearest=True, on="pointerover", fields=["날짜"], empty=False, clear="pointerout")
    ch = alt.Chart(df).mark_bar().encode(
        x=alt.X("날짜:T", title=None),
        y=alt.Y("값:Q", title=y_title),
        color=alt.condition("datum.값 < 0", alt.value(NEG), alt.value(ACCENT)),
        opacity=alt.condition(hover, alt.value(1), alt.value(0.75)),
        tooltip=[alt.Tooltip("날짜:T", title="날짜", format="%Y-%m"), alt.Tooltip("값:Q", title=y_title, format=",.2f")],
    ).add_params(hover)
    st.altair_chart(ch.properties(height=height), width="stretch")


def memo_box(notes, rules_text):
    if notes:
        _ctx("메모", " / ".join(t for _, t in notes)[:1500])
        for level, text in notes:
            icon = {"warn": "🔴", "watch": "🟠", "info": "🔵"}.get(level, "•")
            st.markdown(f"{icon} {red_neg(text)}")
    else:
        st.caption("기준에 걸린 변화가 없습니다.")
    with st.expander("메모 기준 보기"):
        st.markdown(rules_text)
