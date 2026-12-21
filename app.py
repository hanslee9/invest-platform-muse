"""
개인용 투자 정보 플랫폼 (Streamlit)
- 8개 카테고리를 하나씩 붙여 가는 구조. 새 카테고리는 views/ 에 파일을 만들고 아래 CATEGORIES에 한 줄 추가.
"""
import streamlit as st

APP_VERSION = "2026-12-21.bloomberg-p0"


def _reload_changed_modules():
    """클라우드는 GitHub에서 새 코드를 받아도 이미 읽어 둔 화면 코드(views/core/config/sources)를
    다시 읽지 않음. 파일이 바뀐 모듈만 골라 다시 읽음."""
    import importlib
    import os
    import sys
    seen = sys.__dict__.setdefault("_ip_mtimes", {})
    for prefix in ("config", "sources", "core", "views"):
        for name in sorted(n for n in list(sys.modules) if n == prefix or n.startswith(prefix + ".")):
            mod = sys.modules.get(name)
            path = getattr(mod, "__file__", None)
            if not path or not os.path.exists(path):
                continue
            mt = os.path.getmtime(path)
            if seen.get(name) != mt:          # 처음 보거나 파일이 바뀌었으면 다시 읽음
                importlib.reload(mod)
            seen[name] = mt


_reload_changed_modules()

from views import briefing, calendar, chat, connections, earnings, holdings, macro, market_map, news, rates, valuation, watch
from views import launchpad as launchpad_view
from core import commands, context
from views.placeholder import make

st.set_page_config(page_title="투자 정보 플랫폼", page_icon="📊", layout="wide")

st.markdown("""
<style>
h1, h2, h3, h4, h5 { color:#0d7680; }
div[data-testid="stMetricValue"] { font-size:1.5rem; }
div[data-testid="stMetricLabel"] p { font-size:0.85rem; }
.kpi { padding:2px 0 10px 0; }
.kpi-l { font-size:0.85rem; color:#31333f; margin-bottom:2px; }
.kpi-v { font-size:1.5rem; font-weight:600; line-height:1.3; }
.kpi-d { font-size:0.85rem; margin-top:2px; }
.kpi-c { font-size:0.78rem; color:#808495; margin-top:4px; }
</style>
""", unsafe_allow_html=True)


def check_password():
    """Secrets에 APP_PASSWORD가 있으면 비밀번호를 물음. 없으면 그대로 통과."""
    try:
        pw = st.secrets.get("APP_PASSWORD", None)
    except Exception:
        pw = None
    if not pw or st.session_state.get("ok"):
        return
    st.markdown("### 🔒 비밀번호")
    if st.text_input("비밀번호", type="password") == pw:
        st.session_state.ok = True
        st.rerun()
    st.stop()


check_password()

# (번호, 이름, 아이콘, 화면 함수 또는 준비 중 계획)
CATEGORIES = [
    ("1", "거시지표", "🌐", macro.render),
    ("2", "금리·채권", "📈", rates.render),
    ("3", "경제 캘린더", "🗓️", calendar.render),
    ("4", "실적·컨센서스", "🧾", earnings.render),
    ("5", "밸류에이션", "⚖️", valuation.render),
    ("6", "기관 보유(13F·DART)", "🏦", holdings.render),
    ("7", "뉴스·브리핑", "📰", briefing.render),
    ("8", "관심종목", "⭐", watch.render),
    ("9", "미국 시장 지도", "🗺️", market_map.render_us),
    ("10", "한국 시장 지도", "🧭", market_map.render_kr),
]


# 작업공간 → 기존 카테고리 번호 (번호·이름·url_path는 기존 그대로 유지)
WORKSPACES = [
    ("Markets", "시장 전체", ["1", "2", "3", "9", "10"]),
    ("Security", "종목 작업대", ["4", "5", "6", "7"]),
    ("Watchlist", "관심종목", ["8"]),
]


def _loaded():
    return st.session_state.get("loaded_security")


def _note_loaded():
    sec = _loaded()
    if sec:
        context.add("로딩된 종목", f"{sec['name']} ({sec['symbol']}, Yahoo 코드 {sec['yahoo']})")


def launchpad():
    context.reset("Launchpad")
    _note_loaded()
    st.title("🚀 Launchpad")
    st.caption("오늘의 관제 화면 · 위 명령줄에 `NVDA EEO`, `삼성전자 GP`, `WEI`, `WATC`처럼 입력하면 바로 이동합니다.")
    launchpad_view.panels()
    st.markdown("---")
    sec = _loaded()
    if sec:
        st.info(f"로딩된 종목: **{sec['symbol']} {sec['name']}** — 명령줄에 기능 코드만 입력해도 이 종목 기준으로 이동합니다.")
    cols = st.columns(3)
    for col, (ws, desc, nums) in zip(cols, WORKSPACES):
        with col:
            st.markdown(f"#### {ws}")
            st.caption(desc)
            for num in nums:
                st.page_link(PAGE[f"c{num}"], label=PAGE[f"c{num}"].title)
    st.markdown("---")
    st.markdown("**기능 코드**")
    rows = "\n".join(f"| `{code}` | {name} |" for code, name in commands.FUNCTION_NAMES.items())
    st.markdown("| 코드 | 기능 |\n|---|---|\n" + rows)


PAGE = {"home": st.Page(launchpad, title="Launchpad", icon="🚀", url_path="home", default=True)}
for num, name, icon, body in CATEGORIES:
    fn = body if callable(body) else make(name, body)

    def _wrap(fn=fn, num=num, name=name, icon=icon):
        context.reset(f"{num}. {name}")
        _note_loaded()
        st.markdown(f"## {icon} {num}. {name}")
        fn()

    PAGE[f"c{num}"] = st.Page(_wrap, title=f"{num}. {name}", icon=icon, url_path=f"c{num}")
PAGE["connections"] = st.Page(connections.render, title="자료 연결 점검", icon="⚙️", url_path="connections")

pages = {"Launchpad": [PAGE["home"]]}
for ws, _desc, nums in WORKSPACES:
    pages[ws] = [PAGE[f"c{num}"] for num in nums]
pages["System"] = [PAGE["connections"]]


def _on_command():
    """명령 입력 콜백: 파싱 결과를 보관하고 입력창을 비움(같은 명령 반복 실행 방지)."""
    raw = st.session_state.get("cmd_input", "")
    st.session_state["cmd_input"] = ""
    if raw.strip():
        st.session_state["_cmd_result"] = commands.parse_command(raw)


def _clear_loaded():
    st.session_state.pop("loaded_security", None)
    st.session_state.pop("_loaded_applied", None)  # 같은 종목 재로딩 시 다시 반영


def command_bar(current_path):
    """모든 페이지 상단: 명령줄 + 로딩된 종목 헤더. 이동이 필요하면 st.switch_page."""
    st.text_input(
        "명령줄",
        key="cmd_input",
        on_change=_on_command,
        placeholder="명령 입력 후 Enter — 예: NVDA EEO · 삼성전자 GP · WEI · ECO · WATC · HELP",
        label_visibility="collapsed",
    )
    result = st.session_state.pop("_cmd_result", None)
    if result:
        if result["action"] == "help":
            st.session_state["_show_help"] = True
        elif result["action"] == "error":
            if result["message"]:
                st.warning(result["message"])
        else:
            if result["security"]:
                st.session_state["loaded_security"] = result["security"]
            target = result["target"]
            if target and target != current_path:
                st.switch_page(PAGE[target])
    if st.session_state.get("_show_help"):
        with st.expander("기능 코드 도움말", expanded=True):
            rows = "\n".join(f"| `{c}` | {n} |" for c, n in commands.FUNCTION_NAMES.items())
            st.markdown("종목과 함께: `NVDA EEO`, `삼성전자 GP` · 기능만: `WEI`, `ECO`, `WATC`\n\n"
                        "| 코드 | 기능 |\n|---|---|\n" + rows)
            if st.button("도움말 닫기", key="cmd_help_close"):
                st.session_state["_show_help"] = False
                st.rerun()
    sec = _loaded()
    if sec:
        left, right = st.columns([6, 1])
        with left:
            st.markdown(
                f'<div style="border-left:4px solid #ff9e2c; padding:4px 10px; margin:2px 0 8px 0;">'
                f'<b style="font-size:1.05rem;">{sec["symbol"]}</b> {sec["name"]}'
                f'<span style="color:#808495;"> · 로딩된 종목 · Yahoo 코드 {sec["yahoo"]}</span></div>',
                unsafe_allow_html=True,
            )
        with right:
            st.button("해제", key="cmd_clear_loaded", on_click=_clear_loaded)


pg = st.navigation(pages)
context.reset(pg.title)
show_chat = st.sidebar.toggle("AI 대화창 보이기", value=True, key="show_chat")
if show_chat:
    width = st.sidebar.select_slider("AI 대화창 폭", options=[20, 25, 30, 35, 40], value=25, key="chat_pct")
    main, side = st.columns([100 - width, width], gap="medium")
    with main:
        command_bar(pg.url_path)
        pg.run()
    with side:
        chat.panel()
else:
    command_bar(pg.url_path)
    pg.run()
