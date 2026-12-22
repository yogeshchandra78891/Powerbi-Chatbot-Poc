"""Check backend dependencies and Power BI sign-in, then start FastAPI."""

from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import subprocess
import sys


def requirements_installed(requirements: Path) -> bool:
    for line in requirements.read_text(encoding="utf-8").splitlines():
        requirement = line.strip()
        if not requirement or requirement.startswith("#"):
            continue
        package, exact, required_version = requirement.partition("==")
        if not exact:
            return False
        try:
            if version(package.strip()) != required_version.strip():
                return False
        except PackageNotFoundError:
            return False
    return True


def main() -> int:
    backend_dir = Path(__file__).resolve().parents[1]
    requirements = backend_dir / "requirements.txt"
    print("Checking backend dependencies...", flush=True)
    if not requirements_installed(requirements):
        print("Installing missing or updated backend dependencies...", flush=True)
        install = subprocess.run(
            [
                sys.executable, "-m", "pip", "--disable-pip-version-check", "--no-input",
                "install", "--timeout", "15", "--retries", "1", "-r", str(requirements),
            ],
            check=False,
        )
        if install.returncode:
            return install.returncode

    env_path = backend_dir / ".env"
    if not env_path.exists():
        template = (backend_dir / ".env.example").read_bytes()
        try:
            with env_path.open("xb") as env_file:
                env_file.write(template)
            print("Created backend/.env from the settings template.", flush=True)
        except FileExistsError:
            pass

    # The configuration module reads .env when it is imported.
    from requests import RequestException
    import uvicorn
    from app.config import get_settings
    from app.services.auth_service import AuthService

    try:
        settings = get_settings()
        settings.validate_live_configuration()
        print("Checking Power BI sign-in...", flush=True)
        auth = AuthService(
            settings.powerbi_tenant_id or "",
            settings.powerbi_client_id or "",
            settings.powerbi_scope,
            settings.metadata_path.parent / ".msal_token_cache.bin",
            timeout_seconds=settings.request_timeout_seconds,
        )
        auth.ensure_signed_in()
    except RequestException:
        print("Could not reach Microsoft to check Power BI sign-in. Try again when the connection is available.", file=sys.stderr)
        return 1
    except (RuntimeError, ValueError, PermissionError) as error:
        print(error, file=sys.stderr)
        return 1

    print("Starting the live backend. Health check at http://localhost:8000/health.", flush=True)
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
