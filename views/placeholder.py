"""아직 만들지 않은 카테고리 자리."""
import streamlit as st


def make(title, plan):
    def _page():
        st.info(f"**{title}** 화면은 다음 단계에서 만듭니다.")
        st.markdown("**들어갈 내용**")
        for line in plan:
            st.markdown(f"- {line}")
    return _page
