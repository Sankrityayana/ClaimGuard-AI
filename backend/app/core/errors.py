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


class CatchUnexpected:
    # Starlette handles the generic Exception outside the user middleware stack, so a 500
    # would reach a browser without CORS headers. Catching it here, inside that stack, keeps
    # the documented body and the headers.
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        # Lifespan and websocket scopes have no HTTP response to send; let them through.
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def tracking_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception as exc:
            if started:
                raise
            # No traceback and no row values leave the process; the type is enough to triage.
            response = JSONResponse(
                status_code=500,
                content=error_body("internal_error", f"{type(exc).__name__}: request failed"),
            )
            await response(scope, receive, send)
