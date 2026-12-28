"""Bound private JSON requests and keep validation inputs out of error responses."""

from collections.abc import Callable

from fastapi import HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as StarletteHTTPException

PRIVATE = {"Cache-Control": "private, no-store"}
MAX_REQUEST_BYTES = 512 * 1024


class PrivateRequestRoute(APIRoute):
    resource: str

    def get_route_handler(self) -> Callable:
        handler = super().get_route_handler()

        async def route(request: Request) -> Response:
            size = 0

            async def receive():
                nonlocal size
                message = await request.receive()
                size += len(message.get("body", b""))
                if size > MAX_REQUEST_BYTES:
                    raise HTTPException(413, f"{self.resource.capitalize()} request is too large")
                return message

            try:
                response = await handler(Request(request.scope, receive))
            except RequestValidationError:
                return JSONResponse(
                    {"detail": f"Invalid {self.resource} request"}, 422, headers=PRIVATE
                )
            except StarletteHTTPException as error:
                return JSONResponse(
                    {"detail": error.detail},
                    error.status_code,
                    headers={**(error.headers or {}), **PRIVATE},
                )
            response.headers.update(PRIVATE)
            return response

        return route
