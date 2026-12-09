"""Run explicitly to complete the approved Power BI device-code login."""
from app.config import get_settings
from app.services.auth_service import AuthService

settings = get_settings()
settings.validate_live_configuration()
AuthService(settings.powerbi_tenant_id or "", settings.powerbi_client_id or "", settings.powerbi_scope, settings.metadata_path.parent / ".msal_token_cache.bin").start_device_flow()
