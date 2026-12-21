"""AI 대화창에 넘길 '지금 화면의 자료'를 모음. 카드·표·메모가 그려질 때 core/ui.py가 여기에 한 줄씩 남김.
매 화면 시작 때 비우고(reset), 대화창이 질문할 때 읽음(text)."""
import streamlit as st

_KEY = "_ai_ctx"
LIMIT = 14000          # 글자 수 한도 (너무 길면 앞부분만)


def reset(tab):
    st.session_state[_KEY] = {"tab": tab, "parts": []}


def add(kind, text):
    try:
        d = st.session_state.setdefault(_KEY, {"tab": "", "parts": []})
    except Exception:
        return
    if sum(len(p) for p in d["parts"]) < LIMIT:
        d["parts"].append(f"[{kind}] {text}")


def tab():
    return st.session_state.get(_KEY, {}).get("tab", "")


def text():
    d = st.session_state.get(_KEY) or {}
    return "\n".join(d.get("parts", []))[:LIMIT]
