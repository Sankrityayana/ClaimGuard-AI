from fastapi import Request
from fastapi.responses import JSONResponse


class ApiError(Exception):
    # Every failure the API raises deliberately carries a code and, where relevant, a field.
    def __init__(self, status, code, message, field=None):
        self.status = status
        self.code = code
        self.message = message
        self.field = field


def error_body(code, message, field=None):
    return {"error": {"code": code, "message": message, "field": field}}


def install_error_handlers(app):
    @app.exception_handler(ApiError)
    async def handle_api_error(_request: Request, exc: ApiError):
        return JSONResponse(
            status_code=exc.status, content=error_body(exc.code, exc.message, exc.field)
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(_request: Request, exc: Exception):
        # No traceback and no row values leave the process; the type is enough to triage.
        return JSONResponse(
            status_code=500,
            content=error_body("internal_error", f"{type(exc).__name__}: request failed"),
        )
