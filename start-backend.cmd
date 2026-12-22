@echo off
setlocal
pushd "%~dp0backend" || exit /b 1

if not exist ".venv\Scripts\python.exe" (
    echo Creating the Python environment...
    py -3.12 -m venv .venv
    if errorlevel 1 goto :failed
)

".venv\Scripts\python.exe" -u -m scripts.start_backend
set "backend_exit_code=%errorlevel%"
popd
exit /b %backend_exit_code%

:failed
popd
exit /b 1
