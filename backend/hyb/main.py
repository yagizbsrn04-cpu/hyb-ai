"""Application factory: middleware, error format, routes and the static web interface."""
import asyncio
import base64
import hashlib
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import structlog
from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy import text, update

from . import __version__
from .api import auth, conversations, files, models_api, work
from .api.deps import COOKIE, CSRF_HEADER
from .config import get_settings
from .db import dispose, session
from .errors import AppError
from .models import Message
from .observability import configure
from .worker import Worker

log = structlog.get_logger()
CSP = ("default-src 'self'; script-src 'self'{hashes}; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; font-src 'self' data:; "
       "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    s.files_dir.mkdir(parents=True, exist_ok=True)
    async with session() as db:
        # Replies that were being written when the server stopped.
        await db.execute(update(Message).where(Message.status == "streaming", Message.created_at < text("now() - interval '30 minutes'")).values(status="stopped"))
        await db.commit()
    worker = Worker() if s.embedded_worker else None
    running = asyncio.create_task(worker.run()) if worker else None
    yield
    if worker and running:
        worker.stopping.set()
        await running
    await dispose()


def _error(status: int, code: str, message: str, request: Request, **extra: Any) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message, "request_id": getattr(request.state, "request_id", None), **extra}}, status)


class WebFiles:
    """Serves the exported interface. Inline scripts are allowed by hash, so script-src needs no 'unsafe-inline'."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.csp: dict[Path, str] = {}

    def respond(self, path: str) -> Response | None:
        rel = path.strip("/")
        for name in (rel, f"{rel}.html", f"{rel}/index.html") if rel else ("index.html",):
            p = (self.root / name).resolve()
            if p.is_relative_to(self.root) and p.is_file():
                break
        else:
            p = self.root / "404.html"
            if not p.is_file() or rel.startswith("_next/"):
                return None
            return FileResponse(p, 404, headers={"Content-Security-Policy": self.policy(p)})
        if p.suffix == ".html":
            return FileResponse(p, headers={"Content-Security-Policy": self.policy(p), "Cache-Control": "no-cache"})
        return FileResponse(p, headers={"Cache-Control": "public, max-age=31536000, immutable"} if rel.startswith("_next/static/") else {})

    def policy(self, p: Path) -> str:
        if p not in self.csp:
            scripts = re.findall(r"<script(?![^>]*\ssrc=)[^>]*>(.*?)</script>", p.read_text(encoding="utf-8"), re.S)
            hashes = "".join(f" 'sha256-{base64.b64encode(hashlib.sha256(s.encode()).digest()).decode()}'" for s in dict.fromkeys(scripts))
            self.csp[p] = CSP.format(hashes=hashes)
        return self.csp[p]


def create_app() -> FastAPI:
    configure()
    s = get_settings()
    app = FastAPI(title="HYB AI", version=__version__, lifespan=lifespan, docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")

    @app.middleware("http")
    async def guard(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        request.state.request_id = rid = uuid.uuid4().hex[:16]
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=rid)
        # Browsers cannot add a custom header to a cross-site request without our CORS permission, which makes
        # this header proof that a cookie-authenticated change came from our own interface.
        if (request.method not in ("GET", "HEAD", "OPTIONS") and request.url.path.startswith("/api/") and "authorization" not in request.headers
                and (request.cookies.get(COOKIE) or "/auth/" in request.url.path) and CSRF_HEADER not in request.headers):
            return _error(403, "csrf", f"The request is missing the {CSRF_HEADER} header.", request)
        started = asyncio.get_running_loop().time()
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        for k, v in (("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"), ("X-Frame-Options", "DENY"),
                     ("Permissions-Policy", "camera=(), microphone=(), geolocation=()")):
            response.headers.setdefault(k, v)
        if s.cookie_secure:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        if request.url.path.startswith("/api/"):
            log.info("request", method=request.method, path=request.url.path, status=response.status_code, ms=int((asyncio.get_running_loop().time() - started) * 1000))
        return response

    if s.allowed_origins:
        app.add_middleware(CORSMiddleware, allow_origins=s.allowed_origins, allow_credentials=True, allow_methods=["*"], allow_headers=["content-type", CSRF_HEADER, "idempotency-key"])

    @app.exception_handler(AppError)
    async def app_error(request: Request, e: AppError) -> JSONResponse:
        return _error(e.status, e.code, e.message, request)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, e: RequestValidationError) -> JSONResponse:
        # The rejected values are left out, because one of them can be a password.
        fields = [{"field": ".".join(str(x) for x in err["loc"][1:]), "message": err["msg"].removeprefix("Value error, ")} for err in e.errors()]
        return _error(422, "invalid_input", fields[0]["message"] if fields else "Invalid input.", request, fields=fields)

    @app.exception_handler(Exception)
    async def crash(request: Request, e: Exception) -> JSONResponse:
        log.exception("unhandled", kind=type(e).__name__)
        return _error(500, "internal", "Something went wrong on the server.", request)

    @app.get("/health/live", tags=["health"])
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", tags=["health"])
    async def ready() -> Response:
        try:
            async with session() as db:
                await db.execute(text("select 1 from users limit 1"))
            return JSONResponse({"status": "ok"})
        except Exception:
            return JSONResponse({"status": "unavailable", "reason": "database"}, 503)

    api = APIRouter(prefix="/api/v1")
    for r in (auth.router, models_api.router, files.router, conversations.router, work.router):
        api.include_router(r)
    app.include_router(api)

    if s.web_dir and s.web_dir.is_dir():
        web = WebFiles(s.web_dir)

        @app.get("/{path:path}", include_in_schema=False)
        async def pages(path: str, request: Request) -> Response:
            if path.startswith("api/"):
                return _error(404, "not_found", "This address does not exist.", request)
            return web.respond(path) or _error(404, "not_found", "This address does not exist.", request)
    return app


app = create_app()
