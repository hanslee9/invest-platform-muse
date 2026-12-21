"""7번 헤드라인 뉴스: 해외·국내 경제 헤드라인을 출처별로 모아 보고, 주제별 흐름과 관심 종목 뉴스를 한 화면에.
제목·출처·시각·링크만 보여 줌(기사 본문은 가져오지 않음). 15분마다 새로 받음."""
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import altair as alt
import pandas as pd
import streamlit as st

from config.news_feeds import ALERT_WORDS, FEEDS, TOPICS, gnews
from config.watchlist import DEFAULT
from core import context
from core.secrets import scrub
from core.ui import ACCENT, NEG, card, memo_box, red_neg, show_table
from sources import news as N
from views import earnings as E

_CACHE = {}
_TTL = 15 * 60
SIDE_COLOR = {"해외": ACCENT, "국내": "#c05a00"}
YAHOO_MARKET = ("해외", "Yahoo 시장 뉴스(S&P 500)", "yahoo:^GSPC")
KIS_MARKET = ("국내", "한국투자증권 뉴스(전체)", "kis:")


def _cached(key, fn, ttl=_TTL):
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < hit[2]:
        return hit[1]
    try:
        v = (fn(), None)
    except Exception as e:
        v = ([], scrub(f"{type(e).__name__}: {e}")[:160])
    _CACHE[key] = (time.time(), v, ttl if v[1] is None else 300)
    return v


def _fetch(url):
    if url.startswith("yahoo:"):
        return N.yahoo_news(url[6:], 30)
    if url.startswith("kis:"):
        from sources import kis
        if not kis.available():
            raise N.NewsError("한투 키 없음")
        return N.kis_news(url[4:], 40)
    return N.fetch_feed(url)


# ─────────────────────────────────────────────
# 불러오기
# ─────────────────────────────────────────────
def load_feeds():
    feeds = FEEDS + [YAHOO_MARKET, KIS_MARKET]
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(lambda f: _cached(("feed", f[2]), lambda: _fetch(f[2])), feeds))
    rows, diag = [], []
    for (side, name, url), (items, err) in zip(feeds, res):
        for it in items:
            src = it.get("src") or ""
            title = N._google_title(it["title"], src) if "news.google.com" in url else it["title"]
            press = src if src and ("Google" in name or "한국투자" in name or "Yahoo 시장" in name) else name
            rows.append({"구분": side, "출처": name, "언론사": press, "제목": title,
                         "링크": it.get("link", ""), "시각": it.get("when")})
        times = [it["when"] for it in items if it.get("when")]
        diag.append({"출처": name, "구분": side, "받은 수": len(items),
                     "가장 최근": max(times).strftime("%m-%d %H:%M") if times else "-",
                     "상태": "정상" if not err else "받지 못함", "오류": err or ""})
    df = pd.DataFrame(rows, columns=["구분", "출처", "언론사", "제목", "링크", "시각"])
    if not df.empty:
        df["키"] = df["제목"].str.lower().str.replace(r"\W", "", regex=True).str[:60]
        df = df.sort_values("시각", ascending=False, na_position="last").drop_duplicates("키").drop(columns="키")
    return df, pd.DataFrame(diag)


def stock_news(sym):
    """관심 종목 뉴스: 미국은 Yahoo + Google 뉴스(영문), 국내는 한투 + Google 뉴스(국문)."""
    name = E.name_of(sym)
    parts = []
    if E.is_krw(sym):
        parts.append(("한국투자증권", _cached(("kis", sym), lambda: _fetch("kis:" + E.kr_code(sym)))))
        parts.append(("Google 뉴스", _cached(("g", sym), lambda: N.fetch_feed(gnews(f'"{name}"')))))
    else:
        parts.append(("Yahoo", _cached(("y", sym), lambda: N.yahoo_news(sym, 30))))
        parts.append(("Google 뉴스", _cached(("g", sym), lambda: N.fetch_feed(gnews(f"{sym} stock", "en")))))
    rows, errs = [], []
    junk = re.compile(r"[A-Z]{1,6}\d{6}[CP]\d{8}|\b(call|put) \(|interactive stock chart", re.I)   # 옵션 시세 페이지
    for via, (items, err) in parts:
        if err:
            errs.append(f"{via}: {err}")
        for it in items:
            src = it.get("src") or via
            title = N._google_title(it["title"], src) if via == "Google 뉴스" else it["title"]
            if junk.search(title):
                continue
            rows.append({"종목": sym, "이름": name, "받은 곳": via, "언론사": src, "제목": title,
                         "링크": it.get("link", ""), "시각": it.get("when")})
    df = pd.DataFrame(rows, columns=["종목", "이름", "받은 곳", "언론사", "제목", "링크", "시각"])
    if not df.empty:
        df["키"] = df["제목"].str.lower().str.replace(r"\W", "", regex=True).str[:60]
        df = df.sort_values("시각", ascending=False, na_position="last").drop_duplicates("키").drop(columns="키")
    return df, errs


def load_stocks(symbols):
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(stock_news, symbols))
    dfs = [d for d, _ in res if not d.empty]
    errs = {s: e for s, (_, e) in zip(symbols, res) if e}
    return (pd.concat(dfs, ignore_index=True) if dfs else pd.DataFrame(
        columns=["종목", "이름", "받은 곳", "언론사", "제목", "링크", "시각"])), errs


# ─────────────────────────────────────────────
# 주제 찾기
# ─────────────────────────────────────────────
def _term_re(t):
    if re.fullmatch(r"[A-Za-z &]+", t):
        flags = 0 if (t[:1].isupper() and len(t) <= 5) else re.I    # AI·Fed·CPI처럼 짧은 대문자 낱말은 대소문자 구분
        return re.compile(rf"(?<![A-Za-z]){re.escape(t)}(?![A-Za-z])", flags)
    return re.compile(re.escape(t))


_TOPIC_RE = {k: [_term_re(t) for t in v] for k, v in TOPICS.items()}
_ALERT_RE = [_term_re(t) for t in ALERT_WORDS]


def topics_of(title):
    return [k for k, rs in _TOPIC_RE.items() if any(r.search(title) for r in rs)]


def alert_words(title):
    return [ALERT_WORDS[i] for i, r in enumerate(_ALERT_RE) if r.search(title)]


def now_kst():
    return datetime.now(N.KST)


def within(df, hours, col="시각"):
    if df.empty:
        return df
    cut = now_kst() - timedelta(hours=hours)
    return df[df[col].notna() & (df[col] >= cut)]


def topic_table(df):
    """주제별 건수: 해외/국내, 최근 12시간과 그 전 12시간."""
    now = now_kst()
    rows = []
    for _, r in df.iterrows():
        for t in topics_of(r["제목"]):
            rows.append({"주제": t, "구분": r["구분"], "제목": r["제목"], "시각": r["시각"]})
    t = pd.DataFrame(rows, columns=["주제", "구분", "제목", "시각"])
    if t.empty:
        return t, pd.DataFrame()
    recent = t[t["시각"].notna() & (t["시각"] >= now - timedelta(hours=12))]
    before = t[t["시각"].notna() & (t["시각"] < now - timedelta(hours=12)) & (t["시각"] >= now - timedelta(hours=24))]
    summ = pd.DataFrame({"주제": list(TOPICS)})
    summ["해외"] = summ["주제"].map(t[t["구분"] == "해외"]["주제"].value_counts()).fillna(0).astype(int)
    summ["국내"] = summ["주제"].map(t[t["구분"] == "국내"]["주제"].value_counts()).fillna(0).astype(int)
    summ["합계"] = summ["해외"] + summ["국내"]
    summ["최근 12시간"] = summ["주제"].map(recent["주제"].value_counts()).fillna(0).astype(int)
    summ["그 전 12시간"] = summ["주제"].map(before["주제"].value_counts()).fillna(0).astype(int)
    summ["변화"] = summ["최근 12시간"] - summ["그 전 12시간"]
    return t, summ.sort_values("합계", ascending=False)


# ─────────────────────────────────────────────
# 차트
# ─────────────────────────────────────────────
def topic_chart(t, summ):
    if summ.empty or summ["합계"].sum() == 0:
        st.caption("주제에 걸린 헤드라인이 없습니다.")
        return
    ex = t.drop_duplicates(["주제", "구분"]).set_index(["주제", "구분"])["제목"]
    long = summ.melt(id_vars="주제", value_vars=["해외", "국내"], var_name="구분", value_name="건수")
    long = long[long["건수"] > 0]
    long["예시 제목"] = [ex.get((a, b), "")[:70] for a, b in zip(long["주제"], long["구분"])]
    order = summ[summ["합계"] > 0]["주제"].tolist()
    hover = alt.selection_point(on="pointerover", fields=["주제"], empty=False, clear="pointerout")
    ch = alt.Chart(long).mark_bar().encode(
        y=alt.Y("주제:N", sort=order, title=None),
        x=alt.X("건수:Q", title="헤드라인 수", stack="zero"),
        color=alt.Color("구분:N", scale=alt.Scale(domain=list(SIDE_COLOR), range=list(SIDE_COLOR.values())),
                        legend=alt.Legend(orient="bottom", title=None)),
        opacity=alt.condition(hover, alt.value(1), alt.value(0.75)),
        tooltip=[alt.Tooltip("주제:N"), alt.Tooltip("구분:N"), alt.Tooltip("건수:Q"), alt.Tooltip("예시 제목:N")],
    ).add_params(hover)
    st.altair_chart(ch.properties(height=max(180, 26 * len(order))), width="stretch")


def hour_chart(df):
    d = within(df, 48)
    if d.empty:
        st.caption("시각이 있는 헤드라인이 없습니다.")
        return
    d = d.assign(시간=d["시각"].dt.floor("h").dt.tz_localize(None))
    g = d.groupby(["시간", "구분"]).size().rename("건수").reset_index()
    hover = alt.selection_point(nearest=True, on="pointerover", fields=["시간"], empty=False, clear="pointerout")
    ch = alt.Chart(g).mark_bar().encode(
        x=alt.X("시간:T", title=None, axis=alt.Axis(format="%m-%d %H시")),
        y=alt.Y("건수:Q", title="시간당 헤드라인 수", stack="zero"),
        color=alt.Color("구분:N", scale=alt.Scale(domain=list(SIDE_COLOR), range=list(SIDE_COLOR.values())),
                        legend=alt.Legend(orient="bottom", title=None)),
        opacity=alt.condition(hover, alt.value(1), alt.value(0.7)),
        tooltip=[alt.Tooltip("시간:T", title="시각(한국)", format="%m-%d %H시"), alt.Tooltip("구분:N"),
                 alt.Tooltip("건수:Q")],
    ).add_params(hover)
    st.altair_chart(ch.properties(height=200), width="stretch")


def stock_chart(sdf, symbols):
    d = within(sdf, 72)
    rows = []
    for s in symbols:
        x = d[d["종목"] == s]
        alerts = sum(bool(alert_words(t)) for t in x["제목"])
        rows.append({"종목": E.name_of(s), "건수": len(x), "주의 낱말": alerts,
                     "표시": "주의 낱말 있음" if alerts else "없음",
                     "가장 최근": x["시각"].max().strftime("%m-%d %H:%M") if len(x) else "-"})
    g = pd.DataFrame(rows)
    hover = alt.selection_point(on="pointerover", fields=["종목"], empty=False, clear="pointerout")
    ch = alt.Chart(g).mark_bar().encode(
        x=alt.X("종목:N", sort=None, title=None, axis=alt.Axis(labelAngle=0)),
        y=alt.Y("건수:Q", title="3일 동안 뉴스 수"),
        color=alt.Color("표시:N", scale=alt.Scale(domain=["없음", "주의 낱말 있음"], range=[ACCENT, NEG]),
                        legend=alt.Legend(orient="bottom", title=None)),
        opacity=alt.condition(hover, alt.value(1), alt.value(0.75)),
        tooltip=[alt.Tooltip("종목:N"), alt.Tooltip("건수:Q", title="뉴스 수(3일)"),
                 alt.Tooltip("주의 낱말:Q", title="주의 낱말 든 제목"), alt.Tooltip("가장 최근:N")],
    ).add_params(hover)
    st.altair_chart(ch.properties(height=230), width="stretch")


# ─────────────────────────────────────────────
# 목록
# ─────────────────────────────────────────────
_MD = re.compile(r"([\\`*_\[\]<>#$~|])")


def _esc(s):
    return _MD.sub(r"\\\1", s or "")


def lines(df, n=25, press_col="언론사", mark_alert=False):
    if df.empty:
        st.caption("해당하는 헤드라인이 없습니다.")
        return
    out = []
    for _, r in df.head(n).iterrows():
        when = r["시각"].strftime("%m-%d %H:%M") if pd.notna(r["시각"]) else "시각 없음"
        flag = "🔴 " if mark_alert and alert_words(r["제목"]) else ""
        link = f" [원문↗]({r['링크']})" if str(r["링크"]).startswith("http") else ""
        out.append(f"- `{when}` {flag}{red_neg(_esc(r['제목']))} · :gray[{_esc(r[press_col])}]{link}")
    st.markdown("\n".join(out))
    context.add("헤드라인", " / ".join(f"{r['시각']:%m-%d %H:%M} {r['제목']}" if pd.notna(r["시각"]) else r["제목"]
                                    for _, r in df.head(n).iterrows())[:3000])


def headline_block(df, side, topic, query):
    d = df[df["구분"] == side]
    names = ["전체"] + sorted(d["출처"].unique().tolist())
    pick = st.selectbox(f"{side} 출처", names, key=f"news_src_{side}")
    if pick != "전체":
        d = d[d["출처"] == pick]
    if topic != "전체":
        d = d[d["제목"].map(lambda t: topic in topics_of(t))]
    if query:
        d = d[d["제목"].str.contains(re.escape(query), case=False, na=False)]
    st.caption(f"받은 전체 {len(d)}건 (24시간 안 {len(within(d, 24))}건) · 최신순 25건")
    lines(d)


# ─────────────────────────────────────────────
# 메모
# ─────────────────────────────────────────────
RULES = """- 🔴 관심 종목의 최근 24시간 뉴스 제목에 하향·급락·소송·리콜·조사·downgrade·plunge 같은 낱말이 있으면 종목과 제목을 적습니다.
- 🟠 최근 12시간 헤드라인 가운데 한 주제가 25% 이상(5건 이상)이면 시장 관심이 쏠린 주제로 적습니다.
- 🟠 한 주제의 최근 12시간 건수가 그 전 12시간의 2배 이상(5건 이상)이면 빠르게 늘어난 주제로 적습니다.
- 🔵 미국 연준 보도자료가 24시간 안에 나왔으면 제목을 적습니다.
- 🔵 받지 못한 출처가 절반 이상이면 알려 드립니다.
- 주제는 제목에 든 낱말로만 나눕니다(기사 본문은 읽지 않음). 한 제목이 여러 주제에 들 수 있습니다."""


def memos(df, t, summ, sdf, diag):
    notes = []
    d24 = within(sdf, 24)
    for _, r in d24.iterrows():
        w = alert_words(r["제목"])
        if w:
            notes.append(("warn", f"**{r['이름']}**: {r['제목'][:80]} ({r['언론사']}, {r['시각']:%m-%d %H:%M})"))
    notes = notes[:6]
    if not summ.empty:
        n12 = len(within(df, 12))
        for _, r in summ.iterrows():
            if n12 and r["최근 12시간"] >= 5 and r["최근 12시간"] / n12 >= 0.25:
                notes.append(("watch", f"최근 12시간 헤드라인 {n12}건 가운데 **{r['주제']}**가 {r['최근 12시간']}건"
                                       f"({r['최근 12시간'] / n12 * 100:.0f}%)입니다."))
            if r["최근 12시간"] >= 5 and r["최근 12시간"] >= 2 * max(r["그 전 12시간"], 1):
                notes.append(("watch", f"**{r['주제']}** 헤드라인이 그 전 12시간 {r['그 전 12시간']}건에서 "
                                       f"최근 12시간 {r['최근 12시간']}건으로 늘었습니다."))
    fed = within(df[df["출처"] == "미국 연준 보도자료"], 24)
    for _, r in fed.head(3).iterrows():
        notes.append(("info", f"연준 보도자료: {r['제목'][:90]} ({r['시각']:%m-%d %H:%M})"))
    if not diag.empty and (diag["상태"] != "정상").sum() >= len(diag) / 2:
        notes.append(("info", f"출처 {len(diag)}곳 가운데 {(diag['상태'] != '정상').sum()}곳을 받지 못했습니다. 아래 진단을 보세요."))
    return notes


# ─────────────────────────────────────────────
# 화면
# ─────────────────────────────────────────────
def render():
    default = st.session_state.get("earn_tickers") or ", ".join(s for s, _ in DEFAULT)
    raw = st.text_input("관심 종목 (4번과 같은 형식, 쉼표로 구분)", value=default, key="news_tickers")
    symbols = list(dict.fromkeys(x.strip().upper() for x in raw.split(",") if x.strip()))[:20]

    with st.spinner("헤드라인을 모으는 중..."):
        df, diag = load_feeds()
        sdf, serrs = load_stocks(symbols)
    t, summ = topic_table(within(df, 24))

    c = st.columns(4)
    d24 = within(df, 24)
    ok = int((diag["상태"] == "정상").sum()) if not diag.empty else 0
    card(c[0], "24시간 헤드라인", f"{len(d24):,}건", f"해외 {int((d24['구분'] == '해외').sum())} · 국내 {int((d24['구분'] == '국내').sum())}",
         "같은 제목은 한 번만 셈 · 한국 시간 기준")
    card(c[1], "받은 출처", f"{ok} / {len(diag)}", None, "받지 못한 곳은 아래 진단에 이유")
    s24 = within(sdf, 24)
    al = sum(bool(alert_words(x)) for x in s24["제목"])
    card(c[2], "관심 종목 뉴스(24시간)", f"{len(s24)}건", f"주의 낱말 든 제목 {al}건" if al else "주의 낱말 든 제목 없음",
         f"{len(symbols)}개 종목 · Yahoo·한투·Google 뉴스")
    top = summ.iloc[0] if not summ.empty and summ.iloc[0]["합계"] > 0 else None
    card(c[3], "가장 많이 나온 주제", top["주제"] if top is not None else "-",
         f"{int(top['합계'])}건 (24시간)" if top is not None else None, f"{now_kst():%m-%d %H:%M} 기준 · 15분마다 새로 받음")

    st.markdown("---")
    st.markdown("**① 지난 24시간 무엇이 많이 나왔나** · 제목에 든 낱말로 주제를 나눔")
    a, b = st.columns([3, 2])
    with a:
        topic_chart(t, summ)
    with b:
        if not summ.empty:
            show_table(summ[summ["합계"] > 0][["주제", "해외", "국내", "최근 12시간", "그 전 12시간", "변화"]], height=320)
            st.caption("변화 = 최근 12시간 − 그 전 12시간 (줄면 붉은 글씨)")
    with st.expander("시간대별 헤드라인 수 (최근 48시간, 한국 시간)"):
        hour_chart(df)

    st.markdown("---")
    st.markdown("**② 최신 헤드라인** · 출처별로 골라 보기")
    f1, f2 = st.columns([1, 2])
    topic = f1.selectbox("주제", ["전체"] + list(TOPICS), key="news_topic")
    query = f2.text_input("제목 검색 (예: 엔비디아, Fed)", key="news_q").strip()
    l, r = st.columns(2)
    with l:
        st.markdown("##### 🌎 해외")
        headline_block(df, "해외", topic, query)
    with r:
        st.markdown("##### 🇰🇷 국내")
        headline_block(df, "국내", topic, query)

    st.markdown("---")
    st.markdown("**③ 관심 종목 뉴스** · 최근 3일, 미국 종목은 Yahoo와 Google 뉴스, 국내 종목은 한국투자증권과 Google 뉴스")
    if symbols:
        stock_chart(sdf, symbols)
        names = {E.name_of(s): s for s in symbols}
        pick = st.segmented_control("종목", list(names), default=list(names)[0], key="news_pick") or list(names)[0]
        sym = names[pick]
        x = within(sdf[sdf["종목"] == sym], 72)
        x = x.assign(언론사=[a if a == b else f"{a} · {b}" for a, b in zip(x["언론사"], x["받은 곳"])])
        st.caption(f"{pick}: {len(x)}건 · 🔴 = 주의 낱말이 든 제목")
        lines(x, n=30, mark_alert=True)
        if sym in serrs:
            st.caption("받지 못한 곳: " + " / ".join(serrs[sym]))

    st.markdown("---")
    st.markdown("**메모 (자동)**")
    memo_box(memos(df, t, summ, sdf, diag), RULES)

    with st.expander("진단: 출처별로 받은 결과"):
        show_table(diag)
        if serrs:
            st.caption("관심 종목: " + " · ".join(f"{E.name_of(s)}({'; '.join(e)})" for s, e in serrs.items()))
    st.caption("출처: CNBC, MarketWatch·WSJ(Dow Jones), Yahoo(yfinance), BBC, 미국 연준, 연합뉴스, 한국경제, 매일경제, "
               "Google 뉴스 RSS, 한국투자증권 Open API(뉴스 제목), yfinance. 제목·시각·링크만 보여 주며 기사 저작권은 각 언론사에 있습니다. "
               "RSS는 언론사가 올린 뒤 몇 분에서 수십 분 늦게 들어올 수 있습니다.")
