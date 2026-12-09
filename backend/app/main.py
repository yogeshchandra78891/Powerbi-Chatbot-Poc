import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError

from app.config import get_settings
from app.routes import chat, health

settings = get_settings()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
app = FastAPI(title="Power BI Chatbot API", version="0.1.0")
origins = [origin for origin in settings.cors_origins if origin != "null"]
local_visual_enabled = settings.local_visual_token is not None
app.add_middleware(
    CORSMiddleware,
    allow_origins=[*origins, "null"] if local_visual_enabled else origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Local-Visual-Token"] if local_visual_enabled else ["Content-Type"],
    allow_private_network=local_visual_enabled,
)
if local_visual_enabled:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]"])
app.include_router(health.router)
app.include_router(chat.router)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"success": False, "error": {"code": "VALIDATION_ERROR", "message": "Invalid chat request."}, "details": exc.errors()})
