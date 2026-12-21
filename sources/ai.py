"""Claude(Anthropic API) 호출. Secrets의 ANTHROPIC_API_KEY가 있을 때만 씀. 키 값은 화면·기록에 내보내지 않음.
모델은 대화창에서 고름(기본 Sonnet 5.5). 사고(thinking)는 자동(adaptive), Opus·Sonnet은 거절(refusal) 시 서버가 다른 모델로 이어 받음."""
from core.secrets import scrub, secret

# (모델 ID, 화면 이름, 입력 $/100만 토큰, 출력 $/100만 토큰) - 단가 출처: platform.claude.com/docs/en/about-claude/pricing
MODELS = {
    "claude-haiku-5-5": ("Haiku 5.5", 0.10, 0.50),
    "claude-sonnet-5-5": ("Sonnet 5.5", 2.00, 10.00),
    "claude-opus-5-5": ("Opus 5.5", 4.00, 20.00),
}
DEFAULT = "claude-sonnet-5-5"
MODEL = DEFAULT                      # 예전 코드와의 호환용 이름
NO_CREDIT = "충전된 금액이 소진되어 답변드릴 수 없습니다"
WEB_SEARCH = {"type": "web_search_20260318", "name": "web_search", "max_uses": 3}
WEB_SEARCH_PRICE = 0.01              # 검색 1회 $10/1000회
# 질문 한 번 예상 토큰(화면 자료 포함 입력 약 8천, 답·사고 출력 약 1천5백)
EST_IN, EST_OUT = 8000, 1500


def available():
    return bool(secret("ANTHROPIC_API_KEY"))


def est_cost(model):
    _, pin, pout = MODELS[model]
    return (EST_IN * pin + EST_OUT * pout) / 1e6


def cost_of(model, usage):
    _, pin, pout = MODELS.get(model, MODELS[DEFAULT])
    inp = (usage.get("input_tokens") or 0) + (usage.get("cache_read_input_tokens") or 0) * 0.1 \
        + (usage.get("cache_creation_input_tokens") or 0) * 1.25
    return (inp * pin + (usage.get("output_tokens") or 0) * pout) / 1e6 + (usage.get("web_searches") or 0) * WEB_SEARCH_PRICE


def _client():
    import anthropic
    return anthropic.Anthropic(api_key=secret("ANTHROPIC_API_KEY"))


def _is_credit_error(e):
    msg = str(getattr(e, "message", "") or e).lower()
    return "credit balance" in msg or "billing" in msg or "insufficient" in msg


def ask(messages, system, effort="medium", web=False, max_tokens=16000, model=None, usage=None):
    """(답 글, 오류 글) 돌려줌. 둘 중 하나는 None. 키가 없거나 잔액이 없으면 오류 글이 NO_CREDIT.
    usage에 dict를 넘기면 토큰 수·검색 횟수를 채워 줌. 웹 검색이 길어지면(pause_turn) 두 번까지 이어 받음."""
    import anthropic
    model = model if model in MODELS else DEFAULT
    if not available():
        return None, NO_CREDIT
    client = _client()
    msgs = list(messages)
    kw = dict(model=model, max_tokens=max_tokens, system=system, thinking={"type": "adaptive"},
              output_config={"effort": effort})
    if model != "claude-haiku-5-5":                 # Haiku는 서버 쪽 대체 모델이 없음
        kw.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    if web:
        kw["tools"] = [WEB_SEARCH]
    tot = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "web_searches": 0}
    try:
        for _ in range(3):
            resp = client.beta.messages.create(messages=msgs, **kw)
            u = resp.usage
            for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
                tot[k] += getattr(u, k, 0) or 0
            stu = getattr(u, "server_tool_use", None)
            tot["web_searches"] += (getattr(stu, "web_search_requests", 0) or 0) if stu else 0
            if resp.stop_reason == "pause_turn":
                msgs = msgs + [{"role": "assistant", "content": resp.content}]
                continue
            break
    except anthropic.AuthenticationError:
        return None, "API 키가 맞지 않습니다. Secrets의 ANTHROPIC_API_KEY를 확인해 주세요."
    except anthropic.PermissionDeniedError as e:
        return (None, NO_CREDIT) if _is_credit_error(e) else (None, "이 API 키로는 이 모델을 쓸 수 없습니다.")
    except anthropic.RateLimitError:
        return None, "잠시 요청이 많습니다. 조금 뒤 다시 해 주세요."
    except anthropic.BadRequestError as e:
        if _is_credit_error(e):
            return None, NO_CREDIT
        return None, f"요청 오류: {scrub(getattr(e, 'message', e))[:150]}"
    except anthropic.APIStatusError as e:
        if _is_credit_error(e):
            return None, NO_CREDIT
        return None, f"API 오류 (HTTP {e.status_code}): {scrub(getattr(e, 'message', e))[:150]}"
    except anthropic.APIConnectionError:
        return None, "Anthropic API에 연결하지 못했습니다."
    finally:
        if usage is not None:
            usage.update(tot)
    if resp.stop_reason == "refusal":
        return None, "이 질문에는 답할 수 없다는 응답이 왔습니다. 다르게 물어봐 주세요."
    text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
    if resp.stop_reason == "max_tokens":
        text += "\n\n(답이 길어 중간에서 끊겼습니다.)"
    return (text or None), (None if text else "빈 답이 왔습니다.")
