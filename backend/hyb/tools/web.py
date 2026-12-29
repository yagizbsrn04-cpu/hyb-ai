"""Web search and page retrieval with protection against requests to internal services."""
import re
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx
from sqlalchemy import select

from .. import isolate
from ..db import session
from ..errors import ToolError
from ..models import Provider
from ..security import check_url, decrypt

MAX_PAGE = 3_000_000
SEARCH_KINDS: dict[str, dict[str, Any]] = {
    "brave": {"base_url": "https://api.search.brave.com", "needs_key": True},
    "tavily": {"base_url": "https://api.tavily.com", "needs_key": True},
    "searxng": {"base_url": "", "needs_key": False},
}
_URL = re.compile(r"https?://[^\s<>\"')\]]+")


def urls_in(text: str) -> set[str]:
    return {normalize(u.rstrip(".,;:!?")) for u in _URL.findall(text)}


def normalize(url: str) -> str:
    p = urlsplit(url.strip())
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path or "/", p.query, ""))


async def search_with(p: Provider, query: str, count: int) -> list[dict[str, str]]:
    base = (p.base_url or SEARCH_KINDS[p.kind]["base_url"]).rstrip("/")
    key = decrypt(p.credential_enc) if p.credential_enc else ""
    async with httpx.AsyncClient(timeout=20) as c:
        try:
            if p.kind == "brave":
                r = await c.get(f"{base}/res/v1/web/search", params={"q": query, "count": count},
                                headers={"X-Subscription-Token": key, "Accept": "application/json"})
            elif p.kind == "tavily":
                r = await c.post(f"{base}/search", json={"query": query, "max_results": count}, headers={"Authorization": f"Bearer {key}"})
            else:
                r = await c.get(f"{base}/search", params={"q": query, "format": "json"})
            r.raise_for_status()
            data = r.json()
        except httpx.HTTPStatusError as e:
            raise ToolError(f"The search service answered with error {e.response.status_code}.", code="search_failed") from None
        except (httpx.HTTPError, ValueError):
            raise ToolError("The search service could not be reached.", code="search_failed") from None
    rows = (data.get("web") or {}).get("results", []) if p.kind == "brave" else data.get("results", [])
    return [{"title": re.sub("<[^>]+>", "", x.get("title") or "")[:300], "url": x["url"],
             "snippet": re.sub("<[^>]+>", "", x.get("description") or x.get("content") or "")[:600]} for x in rows[:count] if x.get("url")]


async def search(owner_id: Any, query: str, count: int) -> list[dict[str, str]]:
    async with session() as db:
        p = await db.scalar(select(Provider).where(Provider.owner_id == owner_id, Provider.enabled, Provider.kind.in_(SEARCH_KINDS)).order_by(Provider.created_at).limit(1))
    if p is None:
        raise ToolError("No web search service is configured. Add one in the Model Hub.", code="no_search")
    return await search_with(p, query, count)


class _Pinned(httpx.AsyncHTTPTransport):
    """Connects to the address that was checked, so a second DNS answer cannot redirect the request inside."""

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        ips = await check_url(str(request.url), allow_private=False)
        host = request.url.host
        request.extensions = {**request.extensions, "sni_hostname": host}
        request.url = request.url.copy_with(host=ips[0])
        return await super().handle_async_request(request)


async def fetch(url: str) -> dict[str, str]:
    # Proxy variables are ignored on purpose: a proxy would resolve the name again, outside our check.
    async with httpx.AsyncClient(transport=_Pinned(), timeout=20, follow_redirects=False, trust_env=False,
                                 headers={"User-Agent": "HYB-AI/0.1 (+research agent)"}) as c:
        for _ in range(5):
            try:
                async with c.stream("GET", url) as r:
                    if r.is_redirect:
                        url = urljoin(url, r.headers.get("location", ""))
                        continue
                    if r.status_code >= 400:
                        raise ToolError(f"The page answered with error {r.status_code}.", code="fetch_failed")
                    kind = r.headers.get("content-type", "").split(";")[0].strip().lower()
                    if kind not in ("text/html", "application/xhtml+xml", "text/plain", "text/markdown", "application/json", ""):
                        raise ToolError(f"The page is {kind}, which this tool cannot read.", code="unsupported_content")
                    body = b""
                    async for part in r.aiter_bytes():
                        body += part
                        if len(body) > MAX_PAGE:
                            raise ToolError("The page is too large.", code="too_large")
                    enc = r.charset_encoding or "utf-8"
            except httpx.HTTPError as e:
                raise ToolError(f"The page could not be loaded ({type(e).__name__}).", code="fetch_failed") from None
            if kind in ("text/plain", "text/markdown", "application/json"):
                return {"url": url, "title": urlsplit(url).path.rsplit("/", 1)[-1], "date": "", "text": body.decode(enc, errors="replace")}
            with tempfile.NamedTemporaryFile(suffix=".html") as f:
                try:
                    f.write(body.decode(enc, errors="replace").encode())
                except LookupError:
                    f.write(body)
                f.flush()
                doc = await isolate.run_worker("html_text", {"path": f.name, "url": url}, files=[Path(f.name)], seconds=40)
            return {"url": url, **doc}
    raise ToolError("The page redirects too many times.", code="fetch_failed")
