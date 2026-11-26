from http import HTTPStatus

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import campaigns, contacts, messages, replies
from app.auth import require_api_key
from app.errors import ApiError

app = FastAPI(title="defib")


def error(status: int, message: str) -> JSONResponse:
    code = HTTPStatus(status).phrase.lower().replace(" ", "_").replace("-", "_")
    return JSONResponse(status_code=status, content={"code": code, "message": message})


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    return error(exc.status_code, str(exc.detail))


@app.exception_handler(ApiError)
async def api_error(request: Request, exc: ApiError) -> JSONResponse:
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
    return JSONResponse(status_code=exc.status, content={"code": exc.code, "message": exc.message}, headers=headers)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    return error(422, "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()))


@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception) -> JSONResponse:
    return error(500, "Internal server error")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


# Every route except /health goes on this router.
api = APIRouter(dependencies=[Depends(require_api_key)])


# Lets you confirm the key works before any real routes exist (task 04).
@api.get("/auth/check")
def auth_check() -> dict:
    return {"status": "ok"}


api.include_router(campaigns.router)
api.include_router(contacts.router)
api.include_router(messages.router)
api.include_router(replies.router)
app.include_router(api)
