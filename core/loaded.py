"""로딩된 종목(loaded_security)을 하위 화면 종목 선택에 반영하는 공통 헬퍼.

정책:
- 명령으로 종목을 명시했으므로, 관심종목 목록에 없으면 맨 앞에 추가한다.
- 반영은 로딩 종목이 바뀐 경우에만 화면별로 한 번 한다. 사용자가 화면에서
  다른 종목을 직접 고른 뒤에는 명령을 다시 치기 전까지 그 선택을 존중한다.
- 로딩 종목 해제 시 하위 화면 선택은 그대로 둔다.

반드시 각 뷰 render() 시작 시점, 종목 선택 위젯이 인스턴스화되기 전에 호출할 것.
위젯 key가 이미 생성된 뒤 세션 값을 바꾸면 Streamlit이 예외를 낸다.
"""
from config.watchlist import DEFAULT, NAMES

_MARKER = "_loaded_applied"  # {tickers_key: 마지막으로 반영한 Yahoo 코드}


def _parse(raw):
    return list(dict.fromkeys(x.strip().upper() for x in (raw or "").split(",") if x.strip()))


def _base_list(state, tickers_key):
    """해당 화면이 지금 쓰는 관심종목 목록. 화면 기본값 규칙과 동일하게 맞춘다."""
    if state.get(tickers_key):
        return _parse(state[tickers_key])
    if state.get("earn_tickers"):
        return _parse(state["earn_tickers"])
    return [s for s, _ in DEFAULT]


def _ensure(state, tickers_key, yahoo):
    symbols = _base_list(state, tickers_key)
    if yahoo not in symbols:
        symbols = [yahoo] + symbols
    state[tickers_key] = ", ".join(symbols)
    return symbols


def apply_loaded(state, tickers_key, pick_key=None, pick_as_name=False, pick_filter=None):
    """로딩 종목을 이 화면의 관심종목 목록과 종목 선택에 한 번 반영한다.

    pick_as_name: 선택 위젯 값이 코드가 아니라 이름인 화면(8번 watch_pick,
    7번 news_pick)용. 이름 표기는 views.earnings.name_of와 동일하게
    NAMES에 없으면 코드 자체를 쓴다.
    pick_filter: 선택 위젯에 넣을 수 있는 종목인지 판정(예: 6번은 미국 종목만).
    반환값: 이번 호출에서 반영했으면 True.
    """
    sec = state.get("loaded_security")
    if not sec:
        state.pop(_MARKER, None)  # 해제 후 같은 종목을 다시 로딩하면 다시 반영
        return False
    yahoo = (sec.get("yahoo") or "").strip().upper()
    if not yahoo:
        return False

    applied = state.get(_MARKER)
    if not isinstance(applied, dict):
        applied = {}
    if applied.get(tickers_key) == yahoo:
        return False  # 이미 반영함 — 사용자의 이후 선택을 존중

    _ensure(state, tickers_key, yahoo)
    if tickers_key != "earn_tickers":
        _ensure(state, "earn_tickers", yahoo)  # 기준 목록(4번·7번 요약)도 함께 맞춤

    if pick_key and (pick_filter is None or pick_filter(yahoo)):
        state[pick_key] = NAMES.get(yahoo, yahoo) if pick_as_name else yahoo

    applied[tickers_key] = yahoo
    state[_MARKER] = applied
    return True
