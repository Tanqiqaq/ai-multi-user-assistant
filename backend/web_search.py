"""Web Search Module - Baidu intelligent search with multi-key rotation

Uses two Baidu search tools:
  Tool 1: POST /v2/ai_search/web_search  (pure search results, free ~50/day)
  Tool 2: POST /v2/ai_search/chat/completions  (AI answer + references, free ~100/day)

Strategy: For each key, try tool 1 first, then tool 2 if tool 1 is rate-limited.
"""
import sys
import os
import httpx

WEB_SEARCH_URL = "https://qianfan.baidubce.com/v2/ai_search/web_search"
CHAT_SEARCH_URL = "https://qianfan.baidubce.com/v2/ai_search/chat/completions"
MAX_CONTENT_CHARS = 72


def _log(msg):
    print(f"[Search] {msg}", file=sys.stderr, flush=True)


def _get_keys() -> list[str]:
    raw = os.environ.get("BAIDU_SEARCH_API_KEYS", "")
    return [k.strip() for k in raw.split(",") if k.strip()]


def _mask_key(key: str) -> str:
    if len(key) > 12:
        return key[:8] + "****" + key[-4:]
    return "****"


def _truncate_content(text: str, max_chars: int = MAX_CONTENT_CHARS) -> str:
    char_count = 0
    result = []
    for ch in text:
        inc = 2 if ord(ch) > 127 else 1
        if char_count + inc > max_chars:
            break
        char_count += inc
        result.append(ch)
    return "".join(result)


def _build_auth_headers(key: str) -> dict:
    return {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {key}",
        "X-Appbuilder-Authorization": f"Bearer {key}",
    }


def _try_web_search(query: str, key: str, top_k: int, recency: str, edition: str) -> str | None:
    content = _truncate_content(query, 72)
    payload = {
        "messages": [{"role": "user", "content": content}],
        "search_source": "baidu_search_v2",
        "resource_type_filter": [{"type": "web", "top_k": min(top_k, 50)}],
        "edition": edition,
    }
    if recency:
        payload["search_recency_filter"] = recency

    try:
        with httpx.Client(timeout=15) as client:
            resp = client.post(WEB_SEARCH_URL, json=payload, headers=_build_auth_headers(key))

        if resp.status_code == 200:
            data = resp.json()
            refs = data.get("references", [])
            if refs:
                return _format_references(refs)
        elif resp.status_code in (403, 429):
            return None
    except Exception:
        pass
    return None


def _try_chat_search(query: str, key: str, top_k: int, recency: str, edition: str) -> str | None:
    payload = {
        "messages": [{"role": "user", "content": query}],
        "stream": False,
        "search_source": "baidu_search_v2",
        "resource_type_filter": [{"type": "web", "top_k": min(top_k, 50)}],
        "edition": edition,
    }
    if recency:
        payload["search_recency_filter"] = recency

    try:
        with httpx.Client(timeout=30) as client:
            resp = client.post(CHAT_SEARCH_URL, json=payload, headers=_build_auth_headers(key))

        if resp.status_code == 200:
            data = resp.json()
            refs = data.get("references", [])
            if refs:
                return _format_references(refs)
            choices = data.get("choices", [])
            if choices:
                ai_answer = choices[0].get("message", {}).get("content", "")
                if ai_answer and len(ai_answer) > 50:
                    return ai_answer
    except Exception:
        pass
    return None


def _format_references(refs: list) -> str:
    lines = []
    for r in refs[:10]:
        idx = r.get("id", "")
        title = r.get("title", "")
        url = r.get("url", "")
        content = r.get("content", "") or r.get("snippet", "")
        lines.append(f"{idx}. {title}\n   URL: {url}\n   Summary: {content}")
    return "\n\n".join(lines)


def search_web(query: str, max_results: int = 5) -> str:
    """Search the web using Baidu intelligent search API with key rotation"""
    keys = _get_keys()
    if not keys:
        return ""

    top_k = int(os.environ.get("BAIDU_SEARCH_TOP_K", "20"))
    recency = os.environ.get("BAIDU_SEARCH_RECENCY_FILTER", "").strip()
    edition = os.environ.get("BAIDU_SEARCH_EDITION", "lite").strip()

    for key in keys:
        result = _try_web_search(query, key, top_k, recency, edition)
        if result:
            return result

        result = _try_chat_search(query, key, top_k, recency, edition)
        if result:
            return result

    return ""
