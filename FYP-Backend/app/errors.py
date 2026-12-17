"""Every error the API returns has the same shape (api.md):  {"error": {"code": "NOT_FOUND", "message": "plain sentence"}}

In a route, stop with an error like this:
    raise ApiError(404, "NOT_FOUND", "No patient with that id.")
"""
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("pa")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _body(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


_STATUS_CODES = {400: "BAD_REQUEST", 401: "NOT_LOGGED_IN", 403: "FORBIDDEN", 404: "NOT_FOUND",
                 405: "METHOD_NOT_ALLOWED", 409: "CONFLICT"}


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, e: ApiError):
        return _body(e.status, e.code, e.message)

    @app.exception_handler(StarletteHTTPException)       # e.g. an address that does not exist
    async def _http_error(_: Request, e: StarletteHTTPException):
        msg = e.detail if isinstance(e.detail, str) else "Request failed."
        return _body(e.status_code, _STATUS_CODES.get(e.status_code, "ERROR"), msg)

    @app.exception_handler(RequestValidationError)       # a body or parameter of the wrong shape
    async def _validation_error(_: Request, e: RequestValidationError):
        first = e.errors()[0] if e.errors() else {}
        where = ".".join(str(x) for x in first.get("loc", []) if x != "body")
        return _body(400, "VALIDATION_ERROR", f"{where}: {first.get('msg', 'invalid value')}" if where else "Invalid request.")

    @app.exception_handler(Exception)                    # a bug: log it, never show a stack trace to the user
    async def _unexpected(_: Request, e: Exception):
        log.exception("unexpected error")
        return _body(500, "SERVER_ERROR", f"Something went wrong on the server ({type(e).__name__}). Check the backend terminal.")
