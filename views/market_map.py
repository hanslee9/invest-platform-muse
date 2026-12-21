"""9·10번 시장 지도: Finviz Map처럼 섹터 → 업종 → 종목을 상자로 나눠 그림.
상자 크기 = 시가총액, 색 = 등락률(내리면 붉은색, 오르면 초록색). 종목에 마우스를 올리면 현재가·등락·시가총액·PER·52주 위치 등이 뜸.
미국: Yahoo 종목 검색(시세) + 위키백과 S&P 500 구성(GICS 섹터·세부업종). 한국: Yahoo 종목 검색(시세) + Yahoo 검색(한글 이름·업종)."""
import html
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from config.market_map import (COLOR_RANGE, GICS_SECTOR_KO, KR_MAX, KR_MIN_CAP, US_MIN_CAP,
                               YAHOO_SECTOR_KO, YAHOO_SECTORS)
from config.watchlist import DEFAULT, NAMES
from core.secrets import scrub
from core.ui import NEG, memo_box, show_table
from sources.yahoo import _num, screen_quotes

_CACHE = {}
UP = "#2e9e4f"
MID = "#5f6470"


def _cached(key, fn, ttl, ok=lambda v: True):
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < hit[2]:
        return hit[1]
    v = fn()
    _CACHE[key] = (time.time(), v, ttl if ok(v) else 300)
    return v


# ─────────────────────────────────────────────
# 불러오기
# ─────────────────────────────────────────────
def _screen_all(region=None, exchange=None, min_cap=0, max_rows=500, lang="en-US"):
    """섹터마다 따로 검색해 섹터를 붙임. (섹터별 결과, 오류 목록)"""
    def one(sec):
        key = ("scr", region, exchange, sec, min_cap, max_rows, lang)
        try:
            return sec, _cached(key, lambda: screen_quotes(region=region, exchange=exchange, sector=sec, min_cap=min_cap,
                                                           max_rows=max_rows, lang=lang), 600, ok=bool), None
        except Exception as e:
            return sec, [], f"{sec}: {type(e).__name__}: {scrub(e)[:120]}"
    rows, errs, counts = [], [], {}
    with ThreadPoolExecutor(4) as ex:
        for sec, q, err in ex.map(one, YAHOO_SECTORS):
            rows += q
            counts[sec] = len(q)
            if err:
                errs.append(err)
    df = pd.DataFrame(rows)
    if not df.empty:
        for c in ["regularMarketPrice", "regularMarketChangePercent", "marketCap", "trailingPE", "forwardPE",
                  "priceToBook", "fiftyTwoWeekLow", "fiftyTwoWeekHigh", "fiftyTwoWeekChangePercent", "dividendYield"]:
            df[c] = pd.to_numeric(df[c], errors="coerce")
        df = df.drop_duplicates("symbol").dropna(subset=["marketCap", "regularMarketPrice"])
        df = df[df["marketCap"] > 0]
    return df, errs, counts


def load_us(universe):
    from sources.sp500 import sp500_list
    q, errs, counts = _screen_all(region="us", min_cap=US_MIN_CAP, max_rows=500)
    diag = [{"자료": f"Yahoo 종목 검색 · {YAHOO_SECTOR_KO[s]}", "받은 수": n, "오류": ""} for s, n in counts.items()]
    note = None
    if q.empty:
        return q, errs, diag, "Yahoo 종목 검색에서 시세를 받지 못했습니다."
    q["sector_ko"] = q["sector"].map(YAHOO_SECTOR_KO)
    q["industry"] = ""
    q["name"] = q["shortName"].fillna(q["longName"]).fillna(q["symbol"])
    if universe == "S&P 500":
        try:
            sp = _cached(("sp500",), sp500_list, 60 * 60 * 24, ok=lambda d: len(d) > 400)
            diag.append({"자료": "위키백과 S&P 500 구성", "받은 수": len(sp), "오류": ""})
            m = sp.merge(q.drop(columns=["name", "industry"]), on="symbol", how="left", suffixes=("", "_y"))
            miss = m[m["regularMarketPrice"].isna()]["symbol"].tolist()
            m = m.dropna(subset=["regularMarketPrice"])
            base = m["name"].str.replace(r"\s*\(Class [A-Z]\)", "", regex=True)
            dup = base.duplicated(keep="first")          # GOOGL·GOOG처럼 한 회사 두 주식: 시가총액이 회사 전체라 겹침 → 하나만
            if dup.any():
                diag.append({"자료": "같은 회사 다른 주식 종류 제외", "받은 수": int(dup.sum()), "오류": ", ".join(m[dup]["symbol"])})
            m = m[~dup]
            m["sector_ko"] = m["sector"].map(GICS_SECTOR_KO).fillna(m["sector"])
            if miss:
                diag.append({"자료": "S&P 500 가운데 시세 없음", "받은 수": len(miss), "오류": ", ".join(miss[:15])})
            return m, errs, diag, None
        except Exception as e:
            errs.append(f"S&P 500 구성: {type(e).__name__}: {scrub(e)[:120]}")
            note = "S&P 500 구성 목록을 받지 못해 미국 시가총액 상위 500개(Yahoo 섹터)로 대신 보여 줍니다."
    q = q.sort_values("marketCap", ascending=False)
    q = q[~q["longName"].fillna(q["symbol"]).duplicated(keep="first")].head(500)
    return q, errs, diag, note


_HANGUL = __import__("re").compile("[가-힣]")


def _clean_ko(n):
    return (n or "").replace("(주)", "").replace("㈜", "").replace("주식회사", "").strip()


def kr_names(df, budget=20.0):
    """한글 이름과 업종: 종목 검색 결과에 한글 이름이 있으면 그대로, 없으면 Yahoo 검색(한국어)으로 받음.
    시간 한도(초)를 넘거나 연속 3번 실패하면 멈추고, 받은 것은 일주일 저장. 돌려줌: (코드→정보, 실패 목록, 못 받은 수)"""
    from sources.yahoo import search_info
    infos, todo = {}, []
    for sym, ln in zip(df["symbol"], df["longName"]):
        hit = _CACHE.get(("ysearch", sym))
        if hit and time.time() - hit[0] < hit[2]:
            infos[sym] = hit[1]
        elif isinstance(ln, str) and _HANGUL.search(ln):
            infos[sym] = {"longname": ln}
        else:
            todo.append(sym)
    t0, fails, left = time.time(), [], 0

    def one(sym):
        if time.time() - t0 > budget or len(fails) >= 3:
            return sym, None, "skip"
        try:
            return sym, search_info(sym), None
        except Exception as e:
            return sym, None, f"{sym}: {type(e).__name__}: {scrub(e)[:60]}"
    with ThreadPoolExecutor(6) as ex:
        for sym, v, err in ex.map(one, todo):
            if err == "skip":
                left += 1
            elif err:
                fails.append(err)
                _CACHE[("ysearch", sym)] = (time.time(), {}, 1800)
            else:
                _CACHE[("ysearch", sym)] = (time.time(), v or {}, 60 * 60 * 24 * 7)
                infos[sym] = v or {}
    return infos, fails, left


def kr_enrich(df, watch, budget=15.0, top=40):
    """한투 현재가 조회로 PER(직전 결산)·PBR·52주 최고/최저를 채움. 관심 종목 먼저, 그다음 시가총액 큰 순.
    6시간 저장, 시간 한도를 넘으면 다음에 이어서. 돌려줌: (채운 수, 남은 수, 실패 목록)"""
    from sources import kis
    if not kis.available():
        return 0, 0, ["한투 키 없음"]
    wcodes = [w.split(".")[0] for w in watch if w.endswith((".KS", ".KQ"))]
    order = [c for c in wcodes if c in set(df["code"])] + [c for c in df["code"].head(top) if c not in wcodes]
    t0, done, left, fails, streak = time.time(), 0, 0, [], 0
    for c in order:
        hit = _CACHE.get(("kisprice", c))
        if not (hit and time.time() - hit[0] < hit[2]):
            if time.time() - t0 > budget or streak >= 3:
                left += 1
                continue
            try:
                v = kis.price(c)
                _CACHE[("kisprice", c)] = (time.time(), v, 6 * 3600)
                streak = 0
            except Exception as e:
                _CACHE[("kisprice", c)] = (time.time(), {}, 1800)
                fails.append(f"{c}: {scrub(e)[:60]}")
                streak += 1
                continue
            hit = _CACHE[("kisprice", c)]
        p = hit[1] or {}
        m = df["code"] == c
        vals = {"kis_per": _num(p.get("per")), "kis_pbr": _num(p.get("pbr")),
                "fiftyTwoWeekLow": _num(p.get("w52_lwpr")), "fiftyTwoWeekHigh": _num(p.get("w52_hgpr"))}
        for k, v in vals.items():
            if v:
                df.loc[m, k] = v
        done += 1
    return done, left, fails


def kr_industry(info):
    """한투 종목 정보에서 거래소 업종 이름 고르기 (중분류 → 소분류 → 표준산업분류)."""
    for k in ("idx_bztp_mcls_cd_name", "idx_bztp_scls_cd_name", "std_idst_clsf_cd_name"):
        v = (info.get(k) or "").strip()
        if v and "규모" not in v and v not in ("-", "기타"):
            return v
    return ""


def load_kr(markets):
    parts, errs, diag = [], [], []
    for ex, label in markets:
        q, e, counts = _screen_all(exchange=ex, min_cap=KR_MIN_CAP, max_rows=KR_MAX[ex], lang="ko-KR")
        errs += e
        diag += [{"자료": f"Yahoo 종목 검색 · {label} · {YAHOO_SECTOR_KO[s]}", "받은 수": n, "오류": ""} for s, n in counts.items()]
        if not q.empty:
            q = q.sort_values("marketCap", ascending=False).head(KR_MAX[ex])
            q["market"] = label
            parts.append(q)
    if not parts:
        return pd.DataFrame(), errs, diag, "Yahoo 종목 검색에서 시세를 받지 못했습니다."
    q = pd.concat(parts, ignore_index=True).sort_values("marketCap", ascending=False)
    q["code"] = q["symbol"].str.split(".").str[0]
    pref = ~q["code"].str.endswith("0")           # 우선주(코드 끝 5·7·9·K 등): Yahoo가 회사 전체 시가총액을 붙여 겹쳐 셈 → 뺌
    if pref.any():
        diag.append({"자료": "우선주 제외", "받은 수": int(pref.sum()), "오류": ", ".join(q[pref]["code"].head(10))})
    q = q[~pref]
    q["sector_ko"] = q["sector"].map(YAHOO_SECTOR_KO)
    infos, fails, left = kr_names(q)
    names = []
    for sym, code in zip(q["symbol"], q["code"]):
        mine = NAMES.get(sym)
        ko = _clean_ko((infos.get(sym) or {}).get("longname"))
        names.append(mine or (ko if _HANGUL.search(ko) else None))
    q["name"] = names
    q["industry"] = ""
    q["industry_en"] = [(infos.get(s) or {}).get("industry") or "" for s in q["symbol"]]
    n_ko = sum(1 for n in names if n)
    diag.append({"자료": "Yahoo 검색(한글 이름·업종)", "받은 수": n_ko,
                 "오류": "; ".join(fails[:3]) + (f" · 남은 {left}개는 다음에 열 때 받음" if left else "")})
    note = None
    if left:
        note = f"한글 이름을 {n_ko}개 종목까지 받았습니다. 나머지는 영문 이름으로 보이고, 다시 열면 이어서 받습니다."
    q["name"] = q["name"].fillna(q["shortName"]).fillna(q["code"])
    q["dividendYield"] = None              # Yahoo 국내 배당수익률은 특별배당을 연간으로 늘려 잡는 일이 있어 쓰지 않음
    q["kis_per"], q["kis_pbr"] = None, None
    return q, errs, diag, note


def _safe(fn):
    try:
        return fn()
    except Exception as e:
        return e


# ─────────────────────────────────────────────
# 숫자 모양
# ─────────────────────────────────────────────
def _span(txt, v):
    return f"<span style='color:{NEG}'>{txt}</span>" if v is not None and not pd.isna(v) and v < 0 else txt


def fmt_cap(v, kr):
    if v is None or pd.isna(v):
        return "-"
    if kr:
        return f"{v / 1e12:,.1f}조 원" if v >= 1e12 else f"{v / 1e8:,.0f}억 원"
    return f"{v / 1e12:,.2f}조 달러" if v >= 1e12 else f"{v / 1e8:,.0f}억 달러"


def fmt_px(v, kr):
    if v is None or pd.isna(v):
        return "-"
    return f"{v:,.0f}원" if kr else f"${v:,.2f}"


def _x(v, d=1, suf=""):
    return "-" if v is None or pd.isna(v) or v <= 0 else f"{v:,.{d}f}{suf}"


def leaf_hover(r, kr):
    chg, c52 = r["regularMarketChangePercent"], r.get("fiftyTwoWeekChangePercent")
    lo, hi, px = r.get("fiftyTwoWeekLow"), r.get("fiftyTwoWeekHigh"), r["regularMarketPrice"]
    pos = (px - lo) / (hi - lo) * 100 if lo and hi and hi > lo and not pd.isna(lo) and not pd.isna(hi) else None
    code = r["code"] if kr else r["symbol"]
    path = r["sector_ko"] + (f" › {r['industry']}" if r.get("industry") else "")
    if r.get("industry_en"):
        path += f" · {r['industry_en']}"
    lines = [f"<b>{html.escape(str(r['name']))}</b> ({code})", html.escape(path),
             f"현재가 {fmt_px(px, kr)}  " + _span(f"{chg:+.2f}%" if not pd.isna(chg) else "-", chg),
             f"시가총액 {fmt_cap(r['marketCap'], kr)}" + (" (우선주 포함 회사 전체)" if kr else "")]
    if kr and (_num(r.get("kis_per")) or _num(r.get("kis_pbr"))):
        lines.append(f"PER {_x(r.get('kis_per'))} (직전 결산 연도) · PBR {_x(r.get('kis_pbr'), 2)} · 한투")
    elif any(_num(r.get(k)) for k in ("trailingPE", "forwardPE", "priceToBook")):
        lines.append(f"PER {_x(r.get('trailingPE'))} · 예상 PER {_x(r.get('forwardPE'))} · PBR {_x(r.get('priceToBook'), 2)}")
    if pos is not None:
        lines.append(f"52주 범위 {fmt_px(lo, kr)} ~ {fmt_px(hi, kr)} (위치 {pos:.0f}%)")
    if c52 is not None and not pd.isna(c52):
        lines.append("52주 등락 " + _span(f"{c52:+.1f}%", c52))
    if isinstance(r.get("averageAnalystRating"), str) and r["averageAnalystRating"]:
        lines.append(f"애널리스트 평균 의견 {html.escape(str(r['averageAnalystRating']))} (1 강력매수 ~ 5 매도)")
    dy = r.get("dividendYield")
    if dy is not None and not pd.isna(dy) and dy > 0:
        lines.append(f"배당수익률 {dy:.2f}%")
    if kr and r.get("market"):
        lines.append(f"시장 {r['market']}")
    return "<br>".join(lines)


def _wavg(d, col):
    w = d["marketCap"]
    v = d[col]
    m = v.notna() & w.notna()
    return float((v[m] * w[m]).sum() / w[m].sum()) if m.any() and w[m].sum() > 0 else None


def group_hover(name, d, col, kr):
    up, dn = int((d["regularMarketChangePercent"] > 0).sum()), int((d["regularMarketChangePercent"] < 0).sum())
    avg = _wavg(d, col)
    top = d.sort_values("marketCap", ascending=False).head(3)
    best = d.sort_values(col, ascending=False).head(1)
    worst = d.sort_values(col).head(1)
    lines = [f"<b>{html.escape(name)}</b>", f"종목 {len(d)}개 · 시가총액 {fmt_cap(d['marketCap'].sum(), kr)}",
             f"시가총액 가중 {col} " + (_span(f"{avg:+.2f}%", avg) if avg is not None else "-"),
             f"오른 종목 {up} · 내린 종목 {dn}",
             "큰 종목: " + ", ".join(html.escape(str(n)) for n in top["name"])]
    if len(d) > 1:
        lines.append(f"가장 많이 오름: {html.escape(str(best['name'].iloc[0]))} " + _span(f"{best[col].iloc[0]:+.1f}%", best[col].iloc[0]))
        lines.append(f"가장 많이 내림: {html.escape(str(worst['name'].iloc[0]))} " + _span(f"{worst[col].iloc[0]:+.1f}%", worst[col].iloc[0]))
    return "<br>".join(lines)


# ─────────────────────────────────────────────
# 지도
# ─────────────────────────────────────────────
def treemap(df, col, kr, watch, title_root):
    rng = COLOR_RANGE[col]
    df = df.copy()
    df["chg_col"] = df["regularMarketChangePercent"] if col == "1일 등락" else df["fiftyTwoWeekChangePercent"]
    df = df.dropna(subset=["chg_col"])
    tmp = df.rename(columns={"chg_col": col})
    ids, labels, parents, values, colors, hovers, texts = [], [], [], [], [], [], []

    def add(i, lab, par, val, colr, hov, txt):
        leaf = i.startswith("t:")                      # 상위 상자는 0 → 종목 합으로 크기가 정해짐(반올림 오차로 안 그려지는 일 방지)
        ids.append(i); labels.append(lab); parents.append(par); values.append(val if leaf else 0)
        colors.append(colr); hovers.append(hov); texts.append(txt)

    root = "root"
    add(root, title_root, "", float(tmp["marketCap"].sum()), _wavg(tmp, col) or 0.0,
        group_hover(title_root, tmp, col, kr), "")
    for sec, ds in tmp.groupby("sector_ko"):
        sid = f"s:{sec}"
        add(sid, sec, root, float(ds["marketCap"].sum()), _wavg(ds, col) or 0.0, group_hover(sec, ds, col, kr), "")
        use_ind = ds["industry"].fillna("").str.len().gt(0).any()
        for ind, di in (ds.groupby(ds["industry"].replace("", "기타").fillna("기타")) if use_ind else [(None, ds)]):
            pid = sid
            if ind is not None:
                pid = f"i:{sec}:{ind}"
                add(pid, ind, sid, float(di["marketCap"].sum()), _wavg(di, col) or 0.0,
                    group_hover(f"{sec} › {ind}", di, col, kr), "")
            for _, r in di.iterrows():
                code = r["code"] if kr else r["symbol"]
                lab = (str(r["name"]) if kr else code)
                star = "⭐" if (f"{code}.KS" in watch or f"{code}.KQ" in watch or code in watch) else ""
                add(f"t:{r['symbol']}", star + lab, pid, float(r["marketCap"]), float(r[col]),
                    leaf_hover(r, kr), f"{r[col]:+.2f}%" if col == "1일 등락" else f"{r[col]:+.1f}%")
    fig = go.Figure(go.Treemap(
        ids=ids, labels=labels, parents=parents, values=values, branchvalues="remainder",
        text=texts, texttemplate="<b>%{label}</b><br>%{text}", textposition="middle center",
        hovertext=hovers, hovertemplate="%{hovertext}<extra></extra>",
        marker=dict(colors=colors, colorscale=[[0, NEG], [0.5, MID], [1, UP]], cmin=-rng, cmax=rng, cmid=0,
                    line=dict(width=1, color="#2b2e35"),
                    colorbar=dict(title=dict(text=col + "(%)"), ticksuffix="%", thickness=12)),
        insidetextfont=dict(color="white"), pathbar=dict(visible=True), tiling=dict(pad=1),
        maxdepth=4 if df["industry"].fillna("").str.len().gt(0).any() else 3,
    ))
    fig.update_layout(margin=dict(l=0, r=0, t=28, b=0), height=720,
                      hoverlabel=dict(bgcolor="white", font_size=13, align="left"))
    st.plotly_chart(fig, width="stretch", config={"displaylogo": False})
    st.caption(f"상자 크기 = 시가총액, 색 = {col}(±{rng:g}% 넘으면 가장 진한 색). 섹터·업종 상자를 누르면 그 안을 크게 보고, "
               "위쪽 경로를 누르면 돌아갑니다. ⭐ = 관심 종목.")


def sector_table(df, kr):
    rows = []
    for sec, d in df.groupby("sector_ko"):
        rows.append({"섹터": sec, "종목 수": len(d), "시가총액": fmt_cap(d["marketCap"].sum(), kr),
                     "비중(%)": d["marketCap"].sum() / df["marketCap"].sum() * 100,
                     "1일 등락(%, 가중)": _wavg(d, "regularMarketChangePercent"),
                     "52주 등락(%, 가중)": _wavg(d, "fiftyTwoWeekChangePercent"),
                     "오른 종목": int((d["regularMarketChangePercent"] > 0).sum()),
                     "내린 종목": int((d["regularMarketChangePercent"] < 0).sum())})
    t = pd.DataFrame(rows).sort_values("비중(%)", ascending=False)
    show_table(t)


def movers(df, kr):
    big = df.sort_values("marketCap", ascending=False).head(100)
    def tbl(d):
        return pd.DataFrame({"종목": d["name"], "코드": d["code"] if kr else d["symbol"], "섹터": d["sector_ko"],
                             "현재가": [fmt_px(v, kr) for v in d["regularMarketPrice"]],
                             "1일 등락(%)": d["regularMarketChangePercent"],
                             "시가총액": [fmt_cap(v, kr) for v in d["marketCap"]]})
    a, b = st.columns(2)
    with a:
        st.markdown("###### 많이 오른 종목 (시가총액 상위 100개 중)")
        show_table(tbl(big.sort_values("regularMarketChangePercent", ascending=False).head(8)))
    with b:
        st.markdown("###### 많이 내린 종목 (시가총액 상위 100개 중)")
        show_table(tbl(big.sort_values("regularMarketChangePercent").head(8)))


RULES = """- 🔴 시가총액 가중 1일 등락이 −2% 이하인 섹터를 적습니다.
- 🟠 시가총액 상위 50개 종목 가운데 하루 5% 넘게 내린 종목을 적습니다.
- 🔵 오른 종목이 80% 이상이거나 20% 이하이면(쏠림) 적습니다.
- 🔵 지도에 있는 관심 종목의 1일 등락을 적습니다."""


def memos(df, kr, watch):
    notes = []
    for sec, d in df.groupby("sector_ko"):
        a = _wavg(d, "regularMarketChangePercent")
        if a is not None and a <= -2:
            notes.append(("warn", f"**{sec}** 섹터 시가총액 가중 {a:+.2f}%"))
    big = df.sort_values("marketCap", ascending=False).head(50)
    for _, r in big[big["regularMarketChangePercent"] <= -5].iterrows():
        notes.append(("watch", f"**{r['name']}** {r['regularMarketChangePercent']:+.2f}% (시가총액 {fmt_cap(r['marketCap'], kr)})"))
    n = df["regularMarketChangePercent"].notna().sum()
    up = (df["regularMarketChangePercent"] > 0).sum()
    if n and (up / n >= 0.8 or up / n <= 0.2):
        notes.append(("info", f"{n}개 종목 가운데 {up}개({up / n * 100:.0f}%)가 올랐습니다."))
    codes = df["code"] if kr else df["symbol"]
    for s in watch:
        base = s.split(".")[0] if kr else s
        hit = df[codes == base]
        if len(hit):
            r = hit.iloc[0]
            notes.append(("info", f"관심 종목 **{r['name']}** {r['regularMarketChangePercent']:+.2f}%"))
    order = {"warn": 0, "watch": 1, "info": 2}
    return sorted(notes, key=lambda x: order[x[0]])


def _asof(df):
    t = pd.to_numeric(df.get("regularMarketTime"), errors="coerce").dropna()
    if t.empty:
        return "-"
    return pd.to_datetime(t.max(), unit="s", utc=True).tz_convert("Asia/Seoul").strftime("%m-%d %H:%M")


def _header(df, kr):
    from core.ui import card
    c = st.columns(4)
    n = df["regularMarketChangePercent"].notna().sum()
    up = int((df["regularMarketChangePercent"] > 0).sum())
    avg = _wavg(df, "regularMarketChangePercent")
    avg = round(avg, 2) + 0.0 if avg is not None else None          # -0.00% 방지
    card(c[0], "시가총액 가중 1일 등락", f"{avg:+.2f}%" if avg is not None else "-", None, f"{n}개 종목", value_num=avg)
    card(c[1], "오른 종목 / 내린 종목", f"{up} / {int((df['regularMarketChangePercent'] < 0).sum())}", None,
         f"오른 비율 {up / n * 100:.0f}%" if n else None)
    sec = df.groupby("sector_ko").apply(lambda d: _wavg(d, "regularMarketChangePercent"), include_groups=False).dropna()
    if len(sec):
        card(c[2], "가장 강한 섹터", sec.idxmax(), f"{sec.max():+.2f}%", "시가총액 가중", delta_num=sec.max())
        card(c[3], "가장 약한 섹터", sec.idxmin(), f"{sec.min():+.2f}%", f"시세 시각 {_asof(df)} (한국시간)", delta_num=sec.min())


def _watch():
    raw = st.session_state.get("earn_tickers")
    if raw:
        return [x.strip().upper() for x in raw.split(",") if x.strip()]
    return [s for s, _ in DEFAULT]


def _render(df, errs, diag, note, kr, title_root, sources):
    watch = _watch()
    if note:
        st.info(note)
    if df.empty:
        st.error("시세를 받지 못했습니다. 아래 진단을 보세요.")
    else:
        _header(df, kr)
        col = st.segmented_control("색 기준", list(COLOR_RANGE), default="1일 등락", key=f"map_col_{kr}") or "1일 등락"
        treemap(df, col, kr, watch, title_root)
        st.markdown("---")
        st.markdown("**섹터별 요약** · 마이너스는 붉은 글씨")
        sector_table(df, kr)
        movers(df, kr)
        st.markdown("---")
        st.markdown("**메모 (자동)**")
        memo_box(memos(df, kr, watch), RULES)
    with st.expander("진단: 받은 결과"):
        show_table(pd.DataFrame(diag))
        if errs:
            st.caption("오류: " + " / ".join(errs[:8]))
    st.caption(sources)


def render_us():
    universe = st.segmented_control("범위", ["S&P 500", "미국 시가총액 상위 500"], default="S&P 500", key="map_us_uni") or "S&P 500"
    with st.spinner("미국 종목 시세를 모으는 중... (처음에는 20초 정도)"):
        df, errs, diag, note = load_us(universe)
    _render(df, errs, diag, note, False, universe,
            "출처: Yahoo Finance 종목 검색(현재가·등락·시가총액·PER·52주·애널리스트 평균 의견, yfinance), "
            "위키백과 S&P 500 구성 목록(GICS 섹터·세부업종). 한 회사에 주식 종류가 둘이면(GOOGL·GOOG 등) 하나만 표시. 미국 시세는 15분가량 늦을 수 있고, 장이 닫히면 마지막 종가입니다. 10분마다 새로 받음.")


def render_kr():
    pick = st.segmented_control("시장", ["코스피", "코스닥", "코스피+코스닥"], default="코스피", key="map_kr_mkt") or "코스피"
    markets = {"코스피": [("KSC", "코스피")], "코스닥": [("KOE", "코스닥")],
               "코스피+코스닥": [("KSC", "코스피"), ("KOE", "코스닥")]}[pick]
    with st.spinner("국내 종목 시세와 업종을 모으는 중... (처음에는 30초 정도, 한글 이름은 일주일 동안 저장)"):
        df, errs, diag, note = load_kr(markets)
        if not df.empty:
            df = df.copy()
            done, left, fails = kr_enrich(df, _watch())
            diag.append({"자료": "한투 현재가 조회(PER·PBR·52주)", "받은 수": done,
                         "오류": "; ".join(fails[:3]) + (f" · 남은 {left}개는 다음에 열 때 받음" if left else "")})
    _render(df, errs, diag, note, True, pick,
            f"출처: Yahoo Finance 종목 검색(현재가·등락·시가총액·PER·52주·한글 이름·업종, yfinance). "
            f"시가총액 {KR_MIN_CAP / 1e8:,.0f}억 원 이상, 코스피 상위 {KR_MAX['KSC']}개·코스닥 상위 {KR_MAX['KOE']}개, 우선주 제외. "
            "Yahoo 국내 시세는 20분가량 늦을 수 있습니다. 섹터·업종은 Yahoo(모닝스타) 분류입니다. "
            "PER·PBR·52주 범위는 Yahoo가 국내 종목에 주지 않아 관심 종목과 시가총액 상위 40개만 한국투자증권에서 받아 팝업에 보여 줍니다(6시간 저장).")
