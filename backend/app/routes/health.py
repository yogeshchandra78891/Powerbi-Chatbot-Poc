from fastapi import APIRouter

from app.config import get_settings

router = APIRouter()


@router.get("/health")
def health() -> dict:
    settings = get_settings()
    result = {"status": "ok", "mode": settings.app_mode}
    if settings.local_visual_token is not None:
        result["local_visual_auth_required"] = True
    return result
