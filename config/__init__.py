"""설정 패키지.

Streamlit Cloud에서 Main file이 이 파일(config/__init__.py)로 지정되어 있어도
앱이 뜨도록, 직접 실행될 때만 루트의 app.py를 실행합니다.
(Main file을 app.py로 다시 배포하면 이 부분은 쓰이지 않습니다.)
"""
if __name__ == "__main__":
    import runpy
    import sys
    from pathlib import Path

    _root = Path(__file__).resolve().parent.parent
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))
    runpy.run_path(str(_root / "app.py"), run_name="__main__")
