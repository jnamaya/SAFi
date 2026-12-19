import json
import logging
import asyncio
import os
import urllib.request
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

logger = logging.getLogger("web_search_mcp")


def _google_cse_text(query: str, max_results: int) -> list:
    api_key = (os.environ.get("GOOGLE_CSE_API_KEY") or "").strip()
    cx = (os.environ.get("GOOGLE_CSE_CX") or "").strip()
    if not api_key or not cx:
        return []
    num = max(1, min(int(max_results or 10), 10))
    url = "https://www.googleapis.com/customsearch/v1?" + urlencode({
        "key": api_key,
        "cx": cx,
        "q": query,
        "num": num,
    })
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    items = data.get("items") or []
    return [
        {
            "title": it.get("title", ""),
            "body": it.get("snippet", ""),
            "href": it.get("link", ""),
            "source": it.get("displayLink", ""),
        }
        for it in items
    ]


def _serper_text(query: str, max_results: int) -> list:
    api_key = (os.environ.get("SERPER_API_KEY") or "").strip()
    if not api_key:
        return []
    num = max(1, min(int(max_results or 10), 20))
    req = urllib.request.Request(
        "https://google.serper.dev/search",
        data=json.dumps({"q": query, "num": num}).encode("utf-8"),
        headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    items = data.get("organic") or []
    return [
        {
            "title": it.get("title", ""),
            "body": it.get("snippet", ""),
            "href": it.get("link", ""),
            "source": urlsplit(it.get("link", "")).hostname or "",
        }
        for it in items
    ]


def _search_text_sync(query: str, max_results: int) -> list:
    if os.environ.get("GOOGLE_CSE_API_KEY") and os.environ.get("GOOGLE_CSE_CX"):
        try:
            res = _google_cse_text(query, max_results)
            if res:
                return res
        except Exception as exc:
            logger.warning("web_search Google CSE failed, falling back: %s", exc)
    if os.environ.get("SERPER_API_KEY"):
        try:
            res = _serper_text(query, max_results)
            if res:
                return res
        except Exception as exc:
            logger.warning("web_search Serper failed, falling back: %s", exc)
    return _ddg_text(query, max_results)


def _ddg_text(query: str, max_results: int) -> list:
    from ddgs import DDGS
    with DDGS() as ddgs:
        return list(ddgs.text(query, max_results=max_results))

def _ddg_news(query: str, max_results: int) -> list:
    from ddgs import DDGS
    with DDGS() as ddgs:
        return list(ddgs.news(query, max_results=max_results))

_MAX_RESULT_SNIPPET_CHARS = 160
_MAX_RESULTS_PER_CALL = 60


def _bounded_snippet(text: str, limit: int = _MAX_RESULT_SNIPPET_CHARS) -> str:
    if not isinstance(text, str) or len(text) <= limit:
        return text or ""
    cut = text[:limit]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut + "…"

def _format_text_results(raw: list) -> list:
    formatted = [
        {
            "title": r.get("title", ""),
            "snippet": _bounded_snippet(r.get("body", "")),
            "url": r.get("href", ""),
            "source": r.get("source", "")
        }
        for r in raw
    ]
    return _deduplicate_results(formatted)


_TRACKING_PARAMETERS = {"fbclid", "gclid", "msclkid", "ref", "ref_", "source"}


def _canonical_result_url(url: str) -> str:
    if not isinstance(url, str) or not url.strip():
        return ""

    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return ""
    if not parts.hostname:
        return ""

    host = parts.hostname.lower().removeprefix("www.")
    path = parts.path.rstrip("/") or "/"

    if host == "linkedin.com" and path.lower().startswith("/in/"):
        query = ""
    else:
        query = urlencode([
            (key, value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if key.lower() not in _TRACKING_PARAMETERS and not key.lower().startswith("utm_")
        ])

    return urlunsplit(("https", host, path.lower(), query, ""))


def _deduplicate_results(results: list) -> list:
    seen = set()
    unique = []
    for result in results:
        key = _canonical_result_url(result.get("url", ""))
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(result)
    return unique

def _format_news_results(raw: list) -> list:
    return [
        {
            "title": r.get("title", ""),
            "snippet": _bounded_snippet(r.get("body", "")),
            "url": r.get("url", ""),
            "date": r.get("date", ""),
            "source": r.get("source", "")
        }
        for r in raw
    ]

async def search_web(query: str | list[str], max_results: int = 15) -> str:
    queries = query if isinstance(query, list) else [query]
    queries = [item.strip() for item in queries if isinstance(item, str) and item.strip()]
    logger.info("web_search: %d quer%s", len(queries), "y" if len(queries) == 1 else "ies")
    try:
        raw_results = []
        for item in queries:
            try:
                raw_results.extend(await asyncio.to_thread(_search_text_sync, item, max_results))
            except Exception as exc:
                logger.warning("web_search query failed: %s: %s", item, exc)
        results = _deduplicate_results(_format_text_results(raw_results))
        if len(results) > _MAX_RESULTS_PER_CALL:
            results = results[:_MAX_RESULTS_PER_CALL]
        if not results:
            return json.dumps({"message": "No results found"})
        return json.dumps(results, ensure_ascii=False)
    except Exception as e:
        logger.error(f"web_search failed: {e}")
        return json.dumps({"error": str(e)})

async def get_news(query: str, max_results: int = 8) -> str:
    logger.info(f"web_news: '{query}'")
    try:
        raw = await asyncio.to_thread(_ddg_news, query, max_results)
        results = _format_news_results(raw)
        if not results:
            return json.dumps({"message": f"No news found for: {query}"})
        return json.dumps(results, ensure_ascii=False)
    except Exception as e:
        logger.error(f"web_news failed: {e}")
        return json.dumps({"error": str(e)})
