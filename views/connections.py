"""⚙️ 자료 연결 점검: Secrets에 넣은 키가 있는지, 각 API가 이 서버(Streamlit Cloud)에서 실제로 응답하는지 확인.
키 값은 화면에 나오지 않음."""
import time
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from core.secrets import scrub, secret
from core.ui import show_table

CHECKS = [
    ("FRED", ["FRED_API_KEY"], "미국 지표·금리 (1~3번)"),
    ("한국은행 ECOS", ["ECOS_API_KEY"], "한국 기준금리·국고채 일별 (2번)"),
    ("한국투자증권", ["KIS_APP_KEY", "KIS_APP_SECRET"], "국내 종목 시세·투자의견·추정실적·수급 (4번) — 조회만 사용"),
    ("OpenDART", ["DART_API_KEY"], "국내 종목 분기 실적·공시 (4번)"),
    ("KOSIS", ["KOSIS_API_KEY"], "국내 통계 (1·3번 보완 예정)"),
    ("KRX", ["KRX_API_KEY"], "국내 종목 일별 시세·시가총액 (5·8번 예정)"),
    ("SEC EDGAR(13F)", [], "미국 기관 보유 13F (6번) — 키 불필요, SEC_USER_AGENT는 선택"),
]


def _run(name):
    if name == "SEC EDGAR(13F)":
        from sources import sec
        from core.secrets import secret as _s
        nm, fl = sec.filings_13f(1067983, 1)
        return ("(SEC_USER_AGENT 설정됨) " if _s("SEC_USER_AGENT") else "(SEC_USER_AGENT 없음) ") + f"{nm} 최신 13F: {fl[0]['period']} 분기, {fl[0]['filed']} 제출" if fl else f"{nm}: 13F 없음"
    """(결과, 확인한 내용)"""
    if name == "FRED":
        from sources.fred import fred_series
        s = fred_series("DGS10", (date.today() - timedelta(days=20)).isoformat())
        return f"미국 10년 국채 {s.iloc[-1]:.2f}% ({s.index[-1]:%Y-%m-%d})"
    if name == "한국은행 ECOS":
        from sources.ecos import ecos_series
        s = ecos_series("722Y001", "0101000", (date.today() - timedelta(days=60)).isoformat())
        return f"한국 기준금리 {s.iloc[-1]:.2f}% ({s.index[-1]:%Y-%m-%d})"
    if name == "한국투자증권":
        from sources import kis
        p = kis.price("005930")
        op = kis.invest_opinion("005930", (date.today() - timedelta(days=90)).strftime("%Y%m%d"),
                                date.today().strftime("%Y%m%d"))
        try:
            fin = kis.income_statement("005930")
            last = fin[0] if fin else {}
            f_txt = f"손익 {len(fin)}개 시점(최근 {last.get('stac_yymm', '-')}, 누적 매출 {last.get('sale_account', '-')})"
        except Exception as e:
            f_txt = f"손익 조회 실패: {scrub(e)[:60]}"
        return f"삼성전자 현재가 {int(float(p.get('stck_prpr', 0))):,}원 · 최근 90일 투자의견 {len(op)}건 · {f_txt}"
    if name == "OpenDART":
        from sources import dart
        corp = dart.corp_code("005930")
        q = dart.quarter(corp, date.today().year, "11014")
        rev = q.get("매출")
        return f"삼성전자 고유번호 확인 · {date.today().year}년 3분기 매출 " + \
            (f"{rev / 1e12:,.1f}조 원" if rev else "(아직 없음)")
    if name == "KOSIS":
        from sources import kosis
        body = kosis.stat_list()
        return f"통계 목록 {len(body) if isinstance(body, list) else 1}건 받음"
    if name == "KRX":
        from sources import krx
        for back in range(1, 8):
            d = date.today() - timedelta(days=back)
            rows = krx.daily_kospi(d.strftime("%Y%m%d"))
            if rows:
                sam = next((r for r in rows if r.get("ISU_CD") == "005930" or "삼성전자" == r.get("ISU_NM")), None)
                return f"{d:%Y-%m-%d} 유가증권 {len(rows)}종목" + \
                    (f" · 삼성전자 종가 {sam.get('TDD_CLSPRC')}원" if sam else "")
        return "최근 7일 자료 없음"
    return "-"


def render():
    st.markdown("## ⚙️ 자료 연결 점검")
    st.caption("Streamlit Cloud → Manage app → Settings → Secrets에 넣은 키가 있는지, 각 API가 이 서버(해외)에서 "
               "실제로 응답하는지 확인합니다. 키 값은 화면에 나오지 않습니다.")
    rows = []
    for name, keys, use in CHECKS:
        have = [k for k in keys if secret(k)]
        rows.append({"자료원": name, "Secrets 이름": ", ".join(keys),
                     "키": "필요 없음" if not keys else "있음" if len(have) == len(keys) else ("일부만 있음" if have else "없음"), "쓰는 곳": use})
    show_table(pd.DataFrame(rows))

    if st.button("지금 연결 확인하기", type="primary"):
        out = []
        for name, keys, _ in CHECKS:
            if not all(secret(k) for k in keys):
                out.append({"자료원": name, "결과": "건너뜀(키 없음)", "걸린 시간(초)": "", "확인한 내용": ""})
                continue
            t0 = time.time()
            try:
                msg = _run(name)
                res = "성공"
            except Exception as e:
                msg, res = f"{type(e).__name__}: {scrub(e)[:160]}", "실패"
            out.append({"자료원": name, "결과": res, "걸린 시간(초)": f"{time.time() - t0:.1f}", "확인한 내용": msg})
        show_table(pd.DataFrame(out))
        st.caption("실패한 곳은 키 이름·값 또는 해외 서버 차단이 원인일 수 있습니다. 한국투자증권은 토큰 발급이 1분에 한 번으로 제한됩니다.")
