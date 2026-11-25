#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

PYTHON_BIN="${PYTHON_BIN:-python3}"

if ! command -v "${PYTHON_BIN}" >/dev/null 2>&1; then
    echo "Error: ${PYTHON_BIN} not found on PATH. Install Python 3.11 or newer." >&2
    exit 1
fi

"${PYTHON_BIN}" -c '
import sys
if sys.version_info < (3, 11):
    sys.stderr.write(
        f"Error: Python >= 3.11 is required, found {sys.version_info.major}.{sys.version_info.minor}\n"
    )
    sys.exit(1)
'

echo "Creating virtual environment at ${REPO_ROOT}/.venv ..."
"${PYTHON_BIN}" -m venv "${REPO_ROOT}/.venv"

VENV_PYTHON="${REPO_ROOT}/.venv/bin/python"
VENV_PIP="${REPO_ROOT}/.venv/bin/pip"

echo "Upgrading pip and installing SlotForge in editable mode with dev dependencies..."
"${VENV_PYTHON}" -m pip install --upgrade pip
"${VENV_PIP}" install -e ".[dev]"

echo "Running pre-flight quality verification (ruff & pytest)..."
"${REPO_ROOT}/.venv/bin/ruff" check .
"${REPO_ROOT}/.venv/bin/pytest" --cov=src --cov=modules --cov-report=term-missing --cov-report=html:htmlcov --cov-fail-under=90

echo "SlotForge environment setup complete. Activate with: source .venv/bin/activate"
