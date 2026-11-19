"""Logging for the backend: setup, request entry/exit logging, and failure logging.

Log lines use ``event key=value ...`` so they are easy to filter in CloudWatch
and Dynatrace. Request bodies, tokens and emails are never logged.
"""

from __future__ import annotations

import logging
import os
import time

from fastapi import FastAPI, Request
from fastapi.exception_handlers import (
    http_exception_handler,
    request_validation_exception_handler,
)
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("kindred.backend")


def configure_logging() -> None:
    """Set the log level; add a handler only when not running in Lambda.

    The Lambda Python runtime already attaches a handler to the root logger
    (which adds the timestamp and request id), so adding another one would
    print every line twice.
    """
    level = os.getenv("LOG_LEVEL", "INFO").upper()
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s %(message)s")
    root.setLevel(level)
    # Mangum's per-invocation lifespan/request lines repeat what we log ourselves.
    logging.getLogger("mangum").setLevel(logging.WARNING)


def _level_for(status: int) -> int:
    if status >= 500:
        return logging.ERROR
    if status >= 400:
        return logging.WARNING
    return logging.INFO


def _route(request: Request) -> str:
    route = request.scope.get("route")
    return getattr(route, "path", "-")


def install_request_logging(app: FastAPI) -> None:
    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        method, path = request.method, request.url.path
        start = time.perf_counter()
        log.info("request.start method=%s path=%s", method, path)
        try:
            response = await call_next(request)
        except Exception:
            log.exception(
                "request.failed method=%s path=%s route=%s duration_ms=%.1f",
                method, path, _route(request), (time.perf_counter() - start) * 1000,
            )
            raise
        log.log(
            _level_for(response.status_code),
            "request.end method=%s path=%s route=%s status=%d duration_ms=%.1f",
            method, path, _route(request), response.status_code,
            (time.perf_counter() - start) * 1000,
        )
        return response

    @app.exception_handler(StarletteHTTPException)
    async def log_http_exception(request: Request, exc: StarletteHTTPException):
        log.log(
            _level_for(exc.status_code),
            "request.rejected method=%s path=%s status=%d detail=%r",
            request.method, request.url.path, exc.status_code, exc.detail,
        )
        return await http_exception_handler(request, exc)

    @app.exception_handler(RequestValidationError)
    async def log_validation_error(request: Request, exc: RequestValidationError):
        # Log only where and why validation failed, never the submitted values.
        problems = [
            f"{'.'.join(str(p) for p in e.get('loc', ()))}:{e.get('type')}" for e in exc.errors()
        ]
        log.warning(
            "request.invalid method=%s path=%s errors=%s",
            request.method, request.url.path, problems,
        )
        return await request_validation_exception_handler(request, exc)
