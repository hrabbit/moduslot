@echo off
setlocal enabledelayedexpansion

set "SCRIPT_DIR=%~dp0"
pushd "%SCRIPT_DIR%\.."

where python >nul 2>nul
if errorlevel 1 (
    echo Error: python not found on PATH. Install Python 3.11 or newer.
    popd
    exit /b 1
)

python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"
if errorlevel 1 (
    echo Error: Python 3.11 or newer is required.
    popd
    exit /b 1
)

echo Creating virtual environment at %CD%\.venv ...
python -m venv .venv
if errorlevel 1 (
    popd
    exit /b 1
)

echo Upgrading pip and installing SlotForge in editable mode with dev dependencies...
.venv\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 (
    popd
    exit /b 1
)

.venv\Scripts\pip.exe install -e ".[dev]"
if errorlevel 1 (
    popd
    exit /b 1
)

echo Running pre-flight quality verification (ruff and pytest)...
.venv\Scripts\ruff.exe check .
if errorlevel 1 (
    popd
    exit /b 1
)

.venv\Scripts\pytest.exe --cov=src --cov=modules --cov-report=term-missing --cov-report=html:htmlcov --cov-fail-under=90
if errorlevel 1 (
    popd
    exit /b 1
)

echo SlotForge environment setup complete. Activate with: .venv\Scripts\activate.bat
popd
endlocal
