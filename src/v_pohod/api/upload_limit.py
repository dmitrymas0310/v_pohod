from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from v_pohod.processing.config import processing_settings


class UploadTooLarge(HTTPException):
    def __init__(self):
        super().__init__(413, {"code": "FILE_TOO_LARGE", "message": "Превышен размер загрузки."})


class UploadLimitMiddleware:
    """Bound the complete multipart body before it can fill the temporary spool."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] != "/api/v1/routes/import":
            return await self.app(scope, receive, send)
        limit = processing_settings.max_file_bytes + 64 * 1024
        headers = dict(scope["headers"])
        try:
            length = int(headers.get(b"content-length", b"0"))
        except ValueError:
            length = limit + 1
        response = JSONResponse(
            {"detail": {"code": "FILE_TOO_LARGE", "message": "Превышен размер загрузки."}},
            status_code=413,
        )
        if length > limit:
            return await response(scope, receive, send)
        received = 0

        async def bounded_receive():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise UploadTooLarge
            return message

        try:
            await self.app(scope, bounded_receive, send)
        except UploadTooLarge:
            await response(scope, receive, send)
