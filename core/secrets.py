"""Streamlit Secrets 읽기. 값은 화면·기록에 절대 내보내지 않음."""


def secret(name):
    try:
        import streamlit as st
        v = st.secrets.get(name, None)
        return str(v).strip() if v else None
    except Exception:
        return None


def has(*names):
    return all(secret(n) for n in names)


NAMES = ["FRED_API_KEY", "ECOS_API_KEY", "KIS_APP_KEY", "KIS_APP_SECRET", "DART_API_KEY",
         "KOSIS_API_KEY", "KRX_API_KEY", "APP_PASSWORD", "SEC_USER_AGENT", "ANTHROPIC_API_KEY"]


def scrub(text):
    """오류 문장 등에 키 값이 섞여 있으면 ***로 가림 (주소에 키가 들어가는 API가 있어서)."""
    text = str(text)
    for n in NAMES:
        v = secret(n)
        if v and len(v) >= 4:
            text = text.replace(v, "***")
    return text
