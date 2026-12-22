from fastapi import APIRouter

from app.config import get_settings

router = APIRouter()


@router.get("/health")
def health() -> dict:
    settings = get_settings()
    # Older visual packages use this flag to hide the slicer context UI.
    result = {"status": "ok", "mode": "live", "report_context_enabled": False}
    if settings.local_visual_token is not None:
        result["local_visual_auth_required"] = True
    return result
