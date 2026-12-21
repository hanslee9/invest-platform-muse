"""6번 기관 보유: 대표 기관의 미국 주식 보유(13F, 분기)와 지난 분기 대비 변화, 관심 종목을 어느 기관이 늘리고 줄였는지,
관심 종목별 기관 보유 비율(Yahoo), 국내 종목 외국인·기관 수급(한국투자증권)."""
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import altair as alt
import pandas as pd
import streamlit as st

from config.institutions import CUSIP, INSTITUTIONS
from config.watchlist import DEFAULT
from core.loaded import apply_loaded
from core.secrets import scrub
from core.ui import ACCENT, NEG, card, memo_box, red_neg, show_table
from sources import sec
from sources.yahoo import _num, holders
from views import earnings as E

_CACHE = {}
_TTL = 60 * 60 * 12          # 13F는 분기에 한 번 나와서 길게 저장


def _cached(key, fn, ok=lambda v: True, ttl=_TTL):
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < hit[2]:
        return hit[1]
    v = fn()
    _CACHE[key] = (time.time(), v, ttl if ok(v) else 600)
    return v


# ─────────────────────────────────────────────
# 13F 불러오기와 비교
# ─────────────────────────────────────────────
DATA_DIR = __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))), "data", "13f")


def _from_file(cik):
    """GitHub Actions가 저장한 13F 파일 (data/13f/<CIK>.json). 없으면 None."""
    import json
    import os
    path = os.path.join(DATA_DIR, f"{cik}.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    d["source"] = f"저장된 13F 파일({d.get('fetched', '')[:10]} 받음)"
    return d


def load_inst(cik):
    saved = _from_file(cik)
    if saved and saved.get("cur"):
        return saved
    name, fl = _cached(("filings", cik), lambda: sec.filings_13f(cik, 2), ok=lambda v: bool(v[1]))
    if not fl:
        raise sec.SecError("13F 공시가 없음")
    cur = _cached(("hold", cik, fl[0]["acc"]), lambda: sec.holdings(cik, fl[0]["acc"]), ok=bool)
    prev = _cached(("hold", cik, fl[1]["acc"]), lambda: sec.holdings(cik, fl[1]["acc"]), ok=bool) if len(fl) > 1 else {}
    return {"sec_name": name, "filings": fl, "cur": cur, "prev": prev, "source": "SEC 직접"}


def load_all():
    def one(item):
        cik, ko, who = item
        t0 = time.time()
        try:
            return cik, load_inst(cik), None, time.time() - t0
        except Exception as e:
            return cik, None, f"{type(e).__name__}: {scrub(e)[:120]}", time.time() - t0

    data, errs, timing = {}, {}, {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        for cik, v, err, sec_t in ex.map(one, INSTITUTIONS):
            timing[cik] = round(sec_t, 1)
            if v:
                data[cik] = v
            if err:
                errs[cik] = err
    return data, errs, timing


def compare(d):
    """종목별 이번 분기·지난 분기 비교 표."""
    cur, prev = d["cur"], d["prev"]
    total = sum(x["value"] for x in cur.values()) or 1
    rows = []
    for c in set(cur) | set(prev):
        a, b = cur.get(c), prev.get(c)
        sh, psh = (a or {}).get("shares", 0), (b or {}).get("shares", 0)
        if a and not b:
            kind = "신규"
        elif b and not a:
            kind = "전량 매도"
        elif sh > psh * 1.005:
            kind = "늘림"
        elif sh < psh * 0.995:
            kind = "줄임"
        else:
            kind = "유지"
        rows.append({"cusip": c, "종목": (a or b)["name"], "주식 종류": (a or b).get("cls", ""),
                     "평가액": (a or {}).get("value", 0.0), "지난 분기 평가액": (b or {}).get("value", 0.0),
                     "비중": (a or {}).get("value", 0.0) / total * 100, "주식 수": sh, "지난 분기 주식 수": psh,
                     "주식 수 변화(%)": (sh / psh - 1) * 100 if psh and sh else None, "구분": kind})
    return pd.DataFrame(rows).sort_values("평가액", ascending=False)


def qlabel(period):
    try:
        ts = pd.Timestamp(period)
        return f"{ts.year}년 {ts.quarter}분기"
    except Exception:
        return period or "-"


def usd(v):
    if v is None or pd.isna(v) or v == 0:
        return "-"
    if abs(v) >= 1e12:
        return f"{v / 1e12:,.2f}조 달러"
    if abs(v) >= 1e8:
        return f"{v / 1e8:,.0f}억 달러"
    return f"{v / 1e4:,.0f}만 달러"


def shares_txt(v):
    if v is None or pd.isna(v) or v == 0:
        return "-"
    return f"{v / 1e4:,.0f}만 주" if v >= 1e4 else f"{v:,.0f}주"


INST = {cik: (ko, who) for cik, ko, who in INSTITUTIONS}


# ─────────────────────────────────────────────
# 화면 조각
# ─────────────────────────────────────────────
def watch_matrix(data, symbols):
    """관심 종목(미국) × 대표 기관: 지난 분기 대비 주식 수 변화."""
    rows = []
    for sym in symbols:
        cus = CUSIP.get(sym.upper())
        if not cus:
            continue
        for cik, d in data.items():
            cur = sum(d["cur"].get(c, {}).get("shares", 0) for c in cus)
            prev = sum(d["prev"].get(c, {}).get("shares", 0) for c in cus)
            val = sum(d["cur"].get(c, {}).get("value", 0) for c in cus)
            total = sum(x["value"] for x in d["cur"].values()) or 1
            if not cur and not prev:
                continue
            if cur and not prev:
                txt, chg, kind = "신규", 100.0, "신규"
            elif prev and not cur:
                txt, chg, kind = "전량 매도", -100.0, "전량 매도"
            else:
                chg = (cur / prev - 1) * 100
                kind = "늘림" if chg > 0.5 else "줄임" if chg < -0.5 else "유지"
                txt = f"{chg:+.0f}%" if abs(chg) >= 0.5 else "유지"
            rows.append({"종목": E.name_of(sym), "기관": INST[cik][0], "글자": txt, "변화": max(min(chg, 100), -100),
                         "구분": kind, "주식 수": shares_txt(cur), "지난 분기 주식 수": shares_txt(prev),
                         "평가액": usd(val), "포트폴리오 비중": f"{val / total * 100:.2f}%"})
    return pd.DataFrame(rows)


def yahoo_matrix(yh, symbols):
    """13F를 못 받을 때: Yahoo 상위 보유 기관(종목별 10곳)의 직전 보고 대비 주식 수 변화."""
    rows = []
    for s in symbols:
        top = (yh.get(s) or {}).get("top")
        if not isinstance(top, pd.DataFrame) or top.empty or "Holder" not in top.columns:
            continue
        for _, r in top.iterrows():
            chg = _num(r.get("pctChange"))
            if chg is None:
                continue
            chg = round(chg * 100, 1) + 0.0          # -0.0 방지
            rows.append({"종목": E.name_of(s), "기관": str(r["Holder"]).replace(", Inc", "").replace(" Inc.", "")[:28],
                         "글자": f"{chg:+.1f}%" if chg else "0.0%", "변화": max(min(chg, 20), -20),
                         "구분": "늘림" if chg > 0.5 else "줄임" if chg < -0.5 else "유지",
                         "주식 수": shares_txt(_num(r.get("Shares"))), "지난 분기 주식 수": "-",
                         "평가액": usd(_num(r.get("Value"))),
                         "포트폴리오 비중": "-" if _num(r.get("pctHeld")) is None else f"지분 {_num(r.get('pctHeld')) * 100:.2f}%"})
    return pd.DataFrame(rows)


def matrix_chart(df, symbols, insts=None, scale=100, note=None):
    if df.empty:
        st.caption("대표 기관 중 관심 종목(미국)을 보유한 곳이 없습니다.")
        return
    names = [E.name_of(s) for s in symbols if E.name_of(s) in set(df["종목"])]
    if insts is None:
        insts = [INST[c][0] for c, _, _ in INSTITUTIONS if INST[c][0] in set(df["기관"])]
    hover = alt.selection_point(on="pointerover", fields=["종목", "기관"], empty=False, clear="pointerout")
    tips = ["종목", "기관", "구분", alt.Tooltip("글자:N", title="주식 수 변화"), "주식 수", "지난 분기 주식 수", "평가액", "포트폴리오 비중"]
    base = alt.Chart(df).encode(x=alt.X("기관:N", sort=insts, title=None, axis=alt.Axis(orient="top", labelAngle=0, labelLimit=120)),
                                y=alt.Y("종목:N", sort=names, title=None))
    rect = base.mark_rect(stroke="white", strokeWidth=2).encode(
        color=alt.Color("변화:Q", scale=alt.Scale(domain=[-scale, 0, scale], range=[NEG, "#f3f3f3", "#2e8b57"]),
                        legend=alt.Legend(title="주식 수 변화(%)", orient="bottom")),
        opacity=alt.condition(hover, alt.value(1), alt.value(0.9)), tooltip=tips).add_params(hover)
    text = base.mark_text(fontSize=12).encode(
        text="글자:N", color=alt.condition(f"abs(datum['변화']) > {scale * 0.6}", alt.value("white"), alt.value("#222")), tooltip=tips)
    st.caption(note or "관심 종목(미국)을 대표 기관이 지난 분기보다 늘렸는지 줄였는지 · 빈칸은 보유하지 않음 · 칸에 마우스를 올리면 주식 수와 평가액이 나옵니다")
    st.altair_chart((rect + text).properties(height=36 * len(names) + 50), width="stretch")


def inst_detail(data, errs):
    opts = [cik for cik, _, _ in INSTITUTIONS if cik in data]
    if not opts:
        if any("403" in e for e in errs.values()) and "설정돼 있음" not in " ".join(errs.values()):
            st.warning("SEC가 이 서버의 13F 요청을 거절했습니다(403). SEC는 자동 조회에 이름과 연락처를 요구합니다. "
                       "Streamlit Cloud → Manage app → Settings → Secrets에 `SEC_USER_AGENT = \"이름 이메일주소\"` 한 줄을 넣으면 "
                       "그 값으로 요청합니다(값은 SEC에만 전달되고 화면에는 나오지 않습니다).")
        elif errs:
            st.warning("SEC가 클라우드 서버(이 앱과 GitHub)의 13F 요청을 막고 있습니다. 내 PC에서 "
                       "`python scripts/fetch_13f.py --push`를 분기에 한 번 실행해 저장소에 올리면 여기에 나옵니다.")
        else:
            st.caption("13F 자료를 불러오지 못했습니다.")
        return
    cik = st.selectbox("기관", opts, format_func=lambda c: f"{INST[c][0]} ({INST[c][1]})", key="hold_inst")
    d = data[cik]
    df = compare(d)
    cur_df = df[df["구분"] != "전량 매도"]
    total = cur_df["평가액"].sum()
    ptotal = df["지난 분기 평가액"].sum()
    fl = d["filings"]
    top10 = cur_df.head(10)["비중"].sum()
    counts = df["구분"].value_counts()
    txt = (f"**{INST[cik][0]}** {qlabel(fl[0]['period'])} 13F(제출 {fl[0]['filed']}): 미국 주식 {len(cur_df)}종목, "
           f"신고 규모 {usd(total)}(지난 분기 {usd(ptotal)}, {(total / ptotal - 1) * 100 if ptotal else 0:+.1f}%), "
           f"상위 10종목 비중 {top10:.0f}%. 새로 산 종목 {counts.get('신규', 0)}개, 다 판 종목 {counts.get('전량 매도', 0)}개, "
           f"늘린 종목 {counts.get('늘림', 0)}개, 줄인 종목 {counts.get('줄임', 0)}개입니다.")
    st.markdown(red_neg(txt))

    top = cur_df.head(15).copy()
    top["주식 수 변화"] = [("신규" if k == "신규" else "-" if v is None or pd.isna(v) else f"{v:+.1f}%")
                       for k, v in zip(top["구분"], top["주식 수 변화(%)"])]
    top["평가액 표시"] = top["평가액"].map(usd)
    hover = alt.selection_point(on="pointerover", fields=["종목"], empty=False, clear="pointerout")
    ch = alt.Chart(top).mark_bar().encode(
        y=alt.Y("종목:N", sort=list(top["종목"]), title=None, axis=alt.Axis(labelLimit=220)),
        x=alt.X("비중:Q", title="포트폴리오 비중(%)"),
        color=alt.Color("구분:N", scale=alt.Scale(domain=["신규", "늘림", "유지", "줄임"],
                                                range=["#0b6e4f", "#2e8b57", "#9e9e9e", NEG]),
                        legend=alt.Legend(orient="bottom", title=None)),
        opacity=alt.condition(hover, alt.value(1), alt.value(0.8)),
        tooltip=["종목", alt.Tooltip("비중:Q", format=".2f", title="비중(%)"), alt.Tooltip("평가액 표시:N", title="평가액"),
                 "주식 수 변화", "구분"]).add_params(hover)
    st.caption(f"{INST[cik][0]} 상위 15종목 · 색은 지난 분기 대비 주식 수 변화 · 막대에 마우스를 올리면 평가액이 나옵니다")
    st.altair_chart(ch.properties(height=alt.Step(24)), width="stretch")

    def lst(kind, by, n=8):
        x = df[df["구분"] == kind].sort_values(by, ascending=False).head(n)
        return ", ".join(f"{r['종목']}({usd(r[by])})" for _, r in x.iterrows()) or "없음"
    st.markdown(f"- **새로 산 종목:** {lst('신규', '평가액')}\n"
                f"- **다 판 종목:** {lst('전량 매도', '지난 분기 평가액')}")
    big = df[df["구분"].isin(["늘림", "줄임"])].copy()
    big["변화액"] = (big["주식 수"] - big["지난 분기 주식 수"]) * (big["평가액"] / big["주식 수"].where(big["주식 수"] > 0))
    up = big.sort_values("변화액", ascending=False).head(5)
    dn = big.sort_values("변화액").head(5)
    st.markdown(red_neg(
        "- **가장 많이 늘린 종목(금액 기준):** " + (", ".join(f"{r['종목']} {r['주식 수 변화(%)']:+.0f}%" for _, r in up.iterrows() if r["변화액"] > 0) or "없음") + "\n"
        "- **가장 많이 줄인 종목(금액 기준):** " + (", ".join(f"{r['종목']} {r['주식 수 변화(%)']:+.0f}%" for _, r in dn.iterrows() if r["변화액"] < 0) or "없음")))
    with st.expander(f"{INST[cik][0]} 전체 보유 목록 ({len(df)}종목, 다 판 종목 포함)"):
        show_table(pd.DataFrame({
            "종목": df["종목"], "주식 종류": df["주식 종류"], "비중": df["비중"].map(lambda v: f"{v:.2f}%"),
            "평가액": df["평가액"].map(usd), "주식 수": df["주식 수"].map(shares_txt),
            "지난 분기 주식 수": df["지난 분기 주식 수"].map(shares_txt),
            "주식 수 변화": [("-" if v is None or pd.isna(v) else f"{v:+.1f}%") for v in df["주식 수 변화(%)"]],
            "구분": df["구분"], "CUSIP": df["cusip"]}))
    st.caption(f"출처: SEC EDGAR 13F-HR (CIK {cik}, 접수번호 {fl[0]['acc']}"
               + (f", 지난 분기 {fl[1]['acc']}" if len(fl) > 1 else "") + ") · 주식만(풋·콜 옵션 제외), 같은 종목은 합산 · "
               "13F는 분기말 기준으로 45일 안에 내므로 최대 4개월 반 늦은 자료입니다")


def yahoo_holders(symbols):
    us = [s for s in symbols if not E.is_krw(s)]
    if not us:
        return {}
    def one(s):
        try:
            return s, _cached(("yh", s), lambda: holders(s), ok=lambda v: v.get("inst_pct") is not None, ttl=_TTL)
        except Exception as e:
            return s, {"error": f"{type(e).__name__}: {scrub(e)[:80]}"}
    with ThreadPoolExecutor(max_workers=3) as ex:
        return dict(ex.map(one, us))


def holders_section(yh, symbols):
    rows = []
    for s in symbols:
        h = yh.get(s) or {}
        rows.append({"종목": E.name_of(s), "기관 보유 비율": "-" if h.get("inst_pct") is None else f"{h['inst_pct'] * 100:.1f}%",
                     "보유 기관 수": "-" if h.get("inst_count") is None else f"{h['inst_count']:,.0f}곳",
                     "내부자 보유 비율": "-" if h.get("insider_pct") is None else f"{h['insider_pct'] * 100:.2f}%"})
    show_table(pd.DataFrame(rows))
    pick = st.segmented_control("상위 보유 기관을 볼 종목", symbols, format_func=E.name_of, default=symbols[0], key="hold_pick") or symbols[0]
    top = (yh.get(pick) or {}).get("top")
    if isinstance(top, pd.DataFrame) and not top.empty:
        g = lambda c: top[c] if c in top.columns else [None] * len(top)
        show_table(pd.DataFrame({
            "기관": g("Holder"),
            "지분율": [("-" if _num(v) is None else f"{_num(v) * 100:.2f}%") for v in g("pctHeld")],
            "주식 수": [shares_txt(_num(v)) for v in g("Shares")],
            "평가액": [usd(_num(v)) for v in g("Value")],
            "직전 보고 대비 주식 수": [("-" if _num(v) is None else f"{_num(v) * 100:+.1f}%") for v in g("pctChange")],
            "보고일": [(pd.Timestamp(v).strftime("%Y-%m-%d") if v is not None and not pd.isna(v) else "-") for v in g("Date Reported")]}))
        st.caption(f"{E.name_of(pick)} 상위 보유 기관 10곳 · 출처: Yahoo Finance(13F 등 기관 보고 집계) · "
                   f"[{E.name_of(pick)} 보유자 페이지](https://finance.yahoo.com/quote/{pick}/holders/)")
    else:
        st.caption(f"{E.name_of(pick)}의 상위 보유 기관 자료가 없습니다(국내 종목은 Yahoo 자료가 거의 없음).")


def kr_section(symbols):
    krs = [s for s in symbols if E.is_krw(s)]
    if not krs:
        return []
    rows, lines = [], []
    for s in krs:
        k = E.kr_data(s)
        p, inv = k.get("price") or {}, k.get("investor") or []
        held, listed = _num(p.get("frgn_hldn_qty")), _num(p.get("lstn_stcn"))
        df = pd.DataFrame(inv)
        sums = {}
        if not df.empty and "stck_bsop_date" in df.columns:
            df["날짜"] = pd.to_datetime(df["stck_bsop_date"], format="%Y%m%d", errors="coerce")
            df = df.dropna(subset=["날짜"]).sort_values("날짜")
            for c, lab in (("frgn_ntby_tr_pbmn", "외국인"), ("orgn_ntby_tr_pbmn", "기관")):
                df[lab] = pd.to_numeric(df.get(c), errors="coerce") / 100        # 백만 원 → 억 원
            for n in (5, 20):
                sums[n] = df.tail(n)[["외국인", "기관"]].sum()
            cum = df.set_index("날짜")[["외국인", "기관"]].cumsum()
            for lab in ("외국인", "기관"):
                for d, v in cum[lab].items():
                    lines.append({"종목": E.name_of(s), "주체": lab, "날짜": d, "누적 순매수(억 원)": v})
        f = lambda n, lab: "-" if n not in sums else f"{sums[n][lab]:+,.0f}억 원"
        rows.append({"종목": E.name_of(s),
                     "외국인 보유 비율": "-" if not held or not listed else f"{held / listed * 100:.2f}%",
                     "외국인 한도 소진율": "-" if _num(p.get("hts_frgn_ehrt")) is None else f"{_num(p.get('hts_frgn_ehrt')):.2f}%",
                     "외국인 5일 순매수": f(5, "외국인"), "기관 5일 순매수": f(5, "기관"),
                     "외국인 20일 순매수": f(20, "외국인"), "기관 20일 순매수": f(20, "기관")})
    show_table(pd.DataFrame(rows))
    if lines:
        ld = pd.DataFrame(lines)
        st.caption("최근 한 달 외국인·기관 누적 순매수 (억 원) · 선에 마우스를 올리면 그날까지 누적 값이 나옵니다")
        names = list(dict.fromkeys(ld["종목"]))
        for col, n in zip(st.columns(len(names)), names):
            sub = ld[ld["종목"] == n]
            hover = alt.selection_point(nearest=True, on="pointerover", fields=["날짜"], empty=False, clear="pointerout")
            base = alt.Chart(sub).encode(
                x=alt.X("날짜:T", title=None), y=alt.Y("누적 순매수(억 원):Q"),
                color=alt.Color("주체:N", scale=alt.Scale(domain=["외국인", "기관"], range=[ACCENT, "#c05a00"]),
                                legend=alt.Legend(orient="bottom", title=None)))
            pt = base.mark_point(filled=True, size=40).encode(
                opacity=alt.condition(hover, alt.value(1), alt.value(0)),
                tooltip=["종목", "주체", alt.Tooltip("날짜:T", format="%Y-%m-%d"),
                         alt.Tooltip("누적 순매수(억 원):Q", format="+,.0f")]).add_params(hover)
            zero = alt.Chart(pd.DataFrame({"누적 순매수(억 원)": [0]})).mark_rule(color="#7a7a7a", strokeDash=[3, 3]).encode(
                y="누적 순매수(억 원):Q")
            with col:
                st.markdown(f"**{n}**")
                st.altair_chart(alt.layer(zero, base.mark_line(), pt).properties(height=240), width="stretch")
    st.caption("출처: 한국투자증권 Open API(주식 현재가: 외국인 보유 수량·상장 주식 수·한도 소진율, 투자자별 매매동향, 조회 전용) · "
               "국내 5% 대량보유 공시(DART)는 이 서버(해외)에서 접속이 막혀 아직 넣지 못했습니다")
    return rows


RULES = """- 🟠 대표 기관 두 곳 이상이 같은 관심 종목을 함께 늘리거나 함께 줄임(주식 수 기준)
- 🟠 대표 기관이 관심 종목을 새로 사거나 다 팖
- 🔵 국내 관심 종목에서 외국인 20일 순매수가 1,000억 원을 넘거나, -1,000억 원보다 작음"""


def memo(mx, kr_rows):
    notes = []
    if not mx.empty:
        for sym, g in mx.groupby("종목", sort=False):
            up = g[g["구분"].isin(["늘림", "신규"])]
            dn = g[g["구분"].isin(["줄임", "전량 매도"])]
            if len(up) >= 2:
                notes.append(("watch", f"**{sym}** 대표 기관 {len(up)}곳이 지난 분기에 함께 늘렸습니다: "
                                       + ", ".join(f"{r['기관']}({r['글자']})" for _, r in up.iterrows()) + "."))
            if len(dn) >= 2:
                notes.append(("watch", f"**{sym}** 대표 기관 {len(dn)}곳이 지난 분기에 함께 줄였습니다: "
                                       + ", ".join(f"{r['기관']}({r['글자']})" for _, r in dn.iterrows()) + "."))
            for _, r in g[g["구분"].isin(["신규", "전량 매도"])].iterrows():
                if (r["구분"] == "신규" and len(up) >= 2) or (r["구분"] == "전량 매도" and len(dn) >= 2):
                    continue                                   # 위 묶음 메모에 이미 들어감
                notes.append(("watch", f"**{sym}** {r['기관']} " + (f"새로 매수({r['주식 수']})" if r["구분"] == "신규"
                                                                   else f"전량 매도(지난 분기 {r['지난 분기 주식 수']})") + "."))
    for r in kr_rows:
        v = r.get("외국인 20일 순매수", "-")
        try:
            n = float(v.replace("억 원", "").replace(",", ""))
        except (AttributeError, ValueError):
            continue
        if abs(n) >= 1000:
            notes.append(("info", f"**{r['종목']}** 최근 20거래일 외국인 순매수 {v}."))
    return notes


# ─────────────────────────────────────────────
def render():
    # 상위 보유 기관 선택은 미국 종목만 받으므로 국내 종목은 목록에만 넣음
    apply_loaded(st.session_state, "hold_tickers", "hold_pick",
                 pick_filter=lambda y: not y.endswith((".KS", ".KQ")))
    default = st.session_state.get("earn_tickers") or ", ".join(s for s, _ in DEFAULT)
    raw = st.text_input("관심 종목 (4번과 같은 형식, 쉼표로 구분)", value=default, key="hold_tickers")
    symbols = list(dict.fromkeys(x.strip().upper() for x in raw.split(",") if x.strip()))[:20]

    with st.spinner("SEC 13F 공시를 불러오는 중... (처음에는 30초 정도 걸릴 수 있습니다)"):
        data, errs, timing = load_all()
        yh = yahoo_holders(symbols)
    mx = watch_matrix(data, symbols)

    cols = st.columns(4)
    periods = [d["filings"][0]["period"] for d in data.values()]
    latest = max(periods) if periods else None
    card(cols[0], "13F 기준 분기", qlabel(latest) if latest else "-", None,
         f"{len(data)}/{len(INSTITUTIONS)}개 기관 불러옴 · 분기말 45일 안에 공시")
    nps = data.get(1608046)
    if nps:
        df = compare(nps)
        tot, ptot = df["평가액"].sum(), df["지난 분기 평가액"].sum()
        card(cols[1], "국민연금 미국 주식(13F)", usd(tot), f"지난 분기 대비 {(tot / ptot - 1) * 100:+.1f}%" if ptot else None,
             f"{qlabel(nps['filings'][0]['period'])} · {int((df['구분'] != '전량 매도').sum())}종목",
             delta_num=(tot / ptot - 1) if ptot else None)
    else:
        card(cols[1], "국민연금 미국 주식(13F)", "-")
    if not mx.empty:
        up = int(mx["구분"].isin(["늘림", "신규"]).sum())
        dn = int(mx["구분"].isin(["줄임", "전량 매도"]).sum())
        card(cols[2], "관심 종목을 늘린 곳 / 줄인 곳", f"{up} / {dn}", None, "대표 기관 × 관심 종목(미국) 짝 기준, 지난 분기 대비")
    else:
        card(cols[2], "관심 종목을 늘린 곳 / 줄인 곳", "-")
    pcts = [h.get("inst_pct") for h in yh.values() if h.get("inst_pct") is not None]
    card(cols[3], "관심 종목 기관 보유 비율", f"{pd.Series(pcts).median() * 100:.0f}%" if pcts else "-", None,
         f"미국 종목 가운데 값 · {len(pcts)}개 종목 · Yahoo")

    st.markdown("---")
    st.markdown("**① 관심 종목을 대표 기관이 늘렸나 줄였나** · 최근 13F와 그 전 분기 비교")
    us_syms = [s for s in symbols if not E.is_krw(s)]
    if data:
        matrix_chart(mx, symbols)
    else:
        ym = yahoo_matrix(yh, us_syms)
        st.info("SEC 13F를 아직 받지 못해, 대신 Yahoo가 집계한 종목별 상위 보유 기관 10곳의 직전 보고 대비 변화를 보여 드립니다.")
        if not ym.empty:
            cnt = ym["기관"].value_counts()
            insts = list(cnt[cnt >= 2].index)[:8]
            ym = ym[ym["기관"].isin(insts)]
            matrix_chart(ym, us_syms, insts=insts, scale=10,
                         note="관심 종목(미국) 상위 보유 기관 중 두 종목 이상에 이름이 오른 곳 · 직전 보고 대비 주식 수 변화(%) · "
                              "칸에 마우스를 올리면 지분율과 평가액이 나옵니다 · 출처: Yahoo Finance")

    st.markdown("---")
    st.markdown("**② 대표 기관 포트폴리오** · 상위 종목, 새로 산·다 판 종목")
    inst_detail(data, errs)

    us = [s for s in symbols if not E.is_krw(s)]
    if us:
        st.markdown("---")
        st.markdown("**③ 관심 종목별 기관 보유** · 기관 보유 비율과 상위 보유 기관")
        holders_section(yh, us)

    st.markdown("---")
    st.markdown("**④ 국내 관심 종목 외국인·기관** · 외국인 보유 비율과 최근 순매수")
    kr_rows = kr_section(symbols)
    if not kr_rows:
        st.caption("국내 관심 종목이 없습니다.")

    st.markdown("---")
    st.markdown("**⑤ 자동 메모** · 정해 둔 기준에 걸린 것만")
    memo_box(memo(mx, kr_rows), RULES)

    with st.expander("진단 (기관별 소요 시간·오류)"):
        show_table(pd.DataFrame([{
            "기관": INST[cik][0], "SEC 등록 이름": (data.get(cik) or {}).get("sec_name", "-"), "CIK": cik,
            "최근 13F 분기": qlabel(data[cik]["filings"][0]["period"]) if cik in data else "-",
            "제출일": data[cik]["filings"][0]["filed"] if cik in data else "-",
            "종목 수": len(data[cik]["cur"]) if cik in data else 0,
            "받은 곳": (data.get(cik) or {}).get("source", "-"),
            "받는 데 걸린 시간(초)": timing.get(cik, 0), "오류": errs.get(cik, "")} for cik, _, _ in INSTITUTIONS]))
        st.caption("대표 기관 목록은 config/institutions.py에서 바꿀 수 있습니다.")
    st.caption(f"출처: SEC EDGAR 13F-HR(미국 기관 분기 보유 공시) · Yahoo Finance(기관 보유 비율·상위 보유 기관) · "
               f"한국투자증권 Open API(국내 외국인·기관, 조회 전용) · 13F는 12시간 저장해 두고 씁니다 · {date.today():%Y-%m-%d} 기준")
