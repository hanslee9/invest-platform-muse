"""
개인용 투자 정보 플랫폼 (Streamlit)
- 8개 카테고리를 하나씩 붙여 가는 구조. 새 카테고리는 views/ 에 파일을 만들고 아래 CATEGORIES에 한 줄 추가.
"""
import streamlit as st

APP_VERSION = "2026-12-21.chat2"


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
from core import context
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


def home():
    st.title("📊 투자 정보 플랫폼")
    st.caption("무료 공개 자료로 만드는 개인용 대시보드 · 카테고리를 하나씩 완성해 갑니다")
    cols = st.columns(4)
    for i, (num, name, icon, body) in enumerate(CATEGORIES):
        done = callable(body)
        with cols[i % 4]:
            st.markdown(f"#### {icon} {num}. {name}")
            st.caption("✅ 사용 가능" if done else "⏳ 준비 중")


pages = {"": [st.Page(home, title="홈", icon="🏠", url_path="home", default=True)]}
cat_pages = []
for num, name, icon, body in CATEGORIES:
    fn = body if callable(body) else make(name, body)

    def _wrap(fn=fn, num=num, name=name, icon=icon):
        context.reset(f"{num}. {name}")
        st.markdown(f"## {icon} {num}. {name}")
        fn()

    cat_pages.append(st.Page(_wrap, title=f"{num}. {name}", icon=icon, url_path=f"c{num}"))
pages["카테고리"] = cat_pages
pages["설정"] = [st.Page(connections.render, title="자료 연결 점검", icon="⚙️", url_path="connections")]

pg = st.navigation(pages)
context.reset(pg.title)
show_chat = st.sidebar.toggle("AI 대화창 보이기", value=True, key="show_chat")
if show_chat:
    width = st.sidebar.select_slider("AI 대화창 폭", options=[20, 25, 30, 35, 40], value=25, key="chat_pct")
    main, side = st.columns([100 - width, width], gap="medium")
    with main:
        pg.run()
    with side:
        chat.panel()
else:
    pg.run()
