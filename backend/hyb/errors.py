"""Errors that are safe to show to the user."""


class AppError(Exception):
    status = 400
    code = "bad_request"

    def __init__(self, message: str, *, code: str | None = None, status: int | None = None):
        super().__init__(message)
        self.message = message
        self.code = code or self.code
        self.status = status or self.status


class NotFound(AppError):
    status, code = 404, "not_found"


class Forbidden(AppError):
    status, code = 403, "forbidden"


class Unauthorized(AppError):
    status, code = 401, "unauthorized"


class Conflict(AppError):
    status, code = 409, "conflict"


class TooMany(AppError):
    status, code = 429, "rate_limited"


class ProviderError(AppError):
    status, code = 502, "provider_error"

    def __init__(self, message: str, *, retryable: bool = False, code: str | None = None):
        super().__init__(message, code=code)
        self.retryable = retryable


class NoModel(AppError):
    status, code = 409, "no_model"


class LimitReached(AppError):
    status, code = 409, "limit_reached"


class ToolError(AppError):
    code = "tool_error"
