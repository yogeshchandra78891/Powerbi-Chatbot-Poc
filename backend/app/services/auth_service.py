from __future__ import annotations

import msal
from pathlib import Path


class AuthService:
    def __init__(
        self, tenant_id: str, client_id: str, scope: str, cache_path: Path | None = None, *, timeout_seconds: int = 30,
    ):
        self.cache_path = cache_path
        self.cache = msal.SerializableTokenCache()
        if cache_path and cache_path.is_file():
            self.cache.deserialize(cache_path.read_text(encoding="utf-8"))
        # The connection timeout applies to each address. Move past unreachable IPv6
        # addresses quickly while keeping the configured time for Microsoft's reply.
        connect_timeout = min(2, timeout_seconds)
        self.app = msal.PublicClientApplication(
            client_id, authority=f"https://login.microsoftonline.com/{tenant_id}", token_cache=self.cache,
            timeout=(connect_timeout, timeout_seconds),
        )
        self.scope = [scope]

    def get_access_token(self) -> str:
        accounts = self.app.get_accounts()
        result = self.app.acquire_token_silent(self.scope, account=accounts[0]) if accounts else None
        if not result or "access_token" not in result:
            raise PermissionError("Power BI authentication is required. Run the approved device-code bootstrap script locally.")
        return result["access_token"]

    def start_device_flow(self) -> str:
        flow = self.app.initiate_device_flow(scopes=self.scope)
        if "user_code" not in flow:
            raise RuntimeError("Could not start Microsoft Entra device-code flow.")
        print(flow["message"], flush=True)
        result = self.app.acquire_token_by_device_flow(flow)
        if "access_token" not in result:
            raise PermissionError(result.get("error_description", "Device-code authentication failed."))
        self._save_cache()
        return result["access_token"]

    def ensure_signed_in(self) -> None:
        """Reuse the cached sign-in and prompt only when Power BI needs a new login."""
        try:
            self.get_access_token()
        except PermissionError:
            self.start_device_flow()
        else:
            # Silent token acquisition can refresh the cache before the server starts.
            self._save_cache()

    def _save_cache(self) -> None:
        if self.cache_path and self.cache.has_state_changed:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(self.cache.serialize(), encoding="utf-8")
