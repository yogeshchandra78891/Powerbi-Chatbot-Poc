from __future__ import annotations

import logging
from hashlib import sha256
from secrets import compare_digest
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException, Request, Response
from google.genai.errors import APIError as GeminiAPIError, ServerError as GeminiServerError

from app.config import Settings, get_settings
from app.schemas import ChatRequest, ChatResponse, ErrorDetail
from app.services.chat_history import append_exchange, begin_exchange, clear_history, is_visual_session, read_history
from app.services.chatbot_service import ChatbotService
from app.services.gemini_service import GeminiResponseError, GeminiTimeoutError

logger = logging.getLogger(__name__)
router = APIRouter()


def authorize_local_visual(settings: Settings, request: Request, supplied_token: str | None, request_id: str) -> bytes | None:
    if settings.local_visual_token is None:
        return
    token = settings.local_visual_token.get_secret_value()
    local_client = request.client and request.client.host in {"127.0.0.1", "::1"}
    if not local_client or not compare_digest((supplied_token or "").encode(), token.encode()):
        error = ChatResponse(
            success=False,
            error=ErrorDetail(code="LOCAL_VISUAL_AUTH_REQUIRED", message="Reimport the visual packaged for this local backend."),
            request_id=request_id,
        )
        raise HTTPException(status_code=401, detail=error.model_dump())
    return sha256(token.encode()).digest()


@router.get("/chat/history/{session_id}")
def visual_history(
    session_id: str, request: Request, response: Response, x_local_visual_token: str | None = Header(default=None),
) -> dict:
    settings = get_settings()
    if not is_visual_session(session_id):
        raise HTTPException(status_code=404, detail="Local chat history is unavailable.")
    pairing_id = authorize_local_visual(settings, request, x_local_visual_token, str(uuid4()))
    if pairing_id is None:
        raise HTTPException(status_code=404, detail="Local chat history is unavailable.")
    response.headers["Cache-Control"] = "no-store"
    return {"messages": read_history(settings.model_alias, pairing_id)}


@router.post("/chat/history/{session_id}/clear", status_code=204)
def clear_visual_history(
    session_id: str, request: Request, x_local_visual_token: str | None = Header(default=None),
) -> Response:
    settings = get_settings()
    if not is_visual_session(session_id):
        raise HTTPException(status_code=404, detail="Local chat history is unavailable.")
    pairing_id = authorize_local_visual(settings, request, x_local_visual_token, str(uuid4()))
    if pairing_id is None:
        raise HTTPException(status_code=404, detail="Local chat history is unavailable.")
    clear_history(settings.model_alias, pairing_id)
    return Response(status_code=204)


@router.post("/chat", response_model=ChatResponse)
def chat(
    request: ChatRequest,
    http_request: Request,
    x_local_visual_token: str | None = Header(default=None),
) -> ChatResponse:
    settings = get_settings()
    request_id = str(uuid4())
    pairing_id = authorize_local_visual(settings, http_request, x_local_visual_token, request_id)
    try:
        service = ChatbotService(settings)
        entry = None
        if pairing_id is not None and is_visual_session(request.session_id) and request.model_id == settings.model_alias:
            entry, service.context = begin_exchange(request.model_id, pairing_id, settings.powerbi_dataset_id)
        answer, data, dax = service.respond(request)
        if entry is not None:
            append_exchange(
                request.model_id, pairing_id, entry, request.question, answer,
                conversation_result=service.conversation_result,
                dax=dax,
            )
        logger.info("chat completed request_id=%s model=%s", request_id, request.model_id)
        return ChatResponse(success=True, answer=answer, data=data, request_id=request_id, dax=dax if settings.enable_debug_dax else None)
    except PermissionError as error:
        code, status, message = "POWERBI_AUTH_ERROR", 401, str(error)
    except (ValueError, ConnectionError) as error:
        code, status, message = "CHAT_REQUEST_ERROR", 400, str(error)
    except GeminiTimeoutError:
        logger.warning("Gemini timed out request_id=%s", request_id)
        code, status, message = "GEMINI_TIMEOUT", 504, "Gemini is not working. The request timed out."
    except GeminiServerError as error:
        logger.warning("Gemini unavailable request_id=%s upstream_status=%s", request_id, error.code)
        code, status, message = "GEMINI_UNAVAILABLE", 503, "Gemini is not working"
    except GeminiAPIError as error:
        logger.warning("Gemini rejected request_id=%s upstream_status=%s", request_id, error.code)
        code, status, message = "GEMINI_ERROR", 502, "Gemini is not working"
    except GeminiResponseError as error:
        logger.warning("Gemini response error request_id=%s message=%s", request_id, error)
        code, status, message = "GEMINI_RESPONSE_ERROR", 502, "Gemini is not working"
    except Exception:
        logger.exception("chat failed request_id=%s", request_id)
        code, status, message = "CHAT_SERVICE_ERROR", 502, "The analysis request could not be completed."
    raise HTTPException(status_code=status, detail=ChatResponse(success=False, error=ErrorDetail(code=code, message=message), request_id=request_id).model_dump())
