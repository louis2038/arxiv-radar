#!/usr/bin/env bash
set -euo pipefail
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_VERSION=3.12
SYSTEM_DEPS=false
PLAYWRIGHT=false
for argument in "$@"; do
  case "$argument" in
    -h|--help)
      cat <<'HELP'
Install arXiv Watch with uv. Run from any directory.

Usage: ./install.sh [--system-deps] [--playwright]

Creates .venv with Python 3.12 (downloaded by uv if needed), or reuses an
existing .venv. Installs both requirements files and checks their dependencies.
Installs uv with Astral's official installer if it is missing.
Uses existing Brave/Chrome/Chromium, or downloads Chrome for Testing.
Creates .env from .env.example only if .env does not exist.

  --system-deps   Install Chromium and Xvfb on Linux with apt-get, dnf or pacman.
                  Uses sudo when not root. Recommended on a fresh Linux system.
  --playwright    Also install the optional Playwright engine and its Chromium.
                  With --system-deps, install its OS dependencies too (apt Linux).
  -h, --help      Display this help without installing anything.

The app's default SciRate engine is SeleniumBase. On Linux it requires Xvfb.
On macOS, install Chrome or let this script download Chrome for Testing.
Optional VEILLE_PYTHON remains an explicit override for collect.sh and ui.sh.
After installation: set TYPESAFE_API_KEY in .env, then run ./ui.sh or ./collect.sh.
HELP
      exit 0 ;;
    --system-deps) SYSTEM_DEPS=true ;;
    --playwright) PLAYWRIGHT=true ;;
    *) printf 'Unknown option: %s\nSee ./install.sh --help\n' "$argument" >&2; exit 2 ;;
  esac
done
cd -- "$PROJECT_DIR"
if command -v uv >/dev/null 2>&1; then
  UV_COMMAND="$(command -v uv)"
elif [[ -x "${HOME}/.local/bin/uv" ]]; then
  UV_COMMAND="${HOME}/.local/bin/uv"
else
  command -v curl >/dev/null 2>&1 || { echo 'Install curl or uv first: https://docs.astral.sh/uv/getting-started/installation/' >&2; exit 1; }
  installer="$(mktemp)"
  trap 'rm -f -- "$installer"' EXIT
  curl --fail --location --silent --show-error https://astral.sh/uv/install.sh --output "$installer"
  sh "$installer"
  UV_COMMAND="${HOME}/.local/bin/uv"
  if command -v uv >/dev/null 2>&1; then UV_COMMAND="$(command -v uv)"; fi
  [[ -x "$UV_COMMAND" ]] || { echo 'uv installation finished but uv was not found. Add it to PATH and rerun.' >&2; exit 1; }
fi
if $SYSTEM_DEPS; then
  [[ "$(uname -s)" == Linux ]] || { echo '--system-deps supports Linux only.' >&2; exit 2; }
  privilege=()
  if [[ "$EUID" -ne 0 ]]; then privilege=(sudo); fi
  if command -v apt-get >/dev/null 2>&1; then
    "${privilege[@]}" apt-get update
    "${privilege[@]}" apt-get install -y chromium xvfb
  elif command -v dnf >/dev/null 2>&1; then
    "${privilege[@]}" dnf install -y chromium xorg-x11-server-Xvfb
  elif command -v pacman >/dev/null 2>&1; then
    "${privilege[@]}" pacman -S --needed --noconfirm chromium xorg-server-xvfb
  else
    echo 'Unsupported package manager. Install Chromium and Xvfb, then rerun without --system-deps.' >&2
    exit 1
  fi
fi
if [[ ! -e .venv ]]; then
  "$UV_COMMAND" python install "$PYTHON_VERSION"
  "$UV_COMMAND" venv --python "$PYTHON_VERSION" .venv
elif [[ ! -x .venv/bin/python ]]; then
  echo '.venv exists but has no working Python. Move it aside before rerunning.' >&2
  exit 1
fi
PYTHON_COMMAND="$PROJECT_DIR/.venv/bin/python"
"$UV_COMMAND" pip install --python "$PYTHON_COMMAND" -r requirements.txt -r requirements-model.txt
if $PLAYWRIGHT; then
  "$UV_COMMAND" pip install --python "$PYTHON_COMMAND" 'playwright>=1.50,<2'
  if $SYSTEM_DEPS && command -v apt-get >/dev/null 2>&1; then
    "$PYTHON_COMMAND" -m playwright install --with-deps chromium
  else
    "$PYTHON_COMMAND" -m playwright install chromium
  fi
fi
browser_found=false
for browser in brave-browser google-chrome chromium chromium-browser; do
  if command -v "$browser" >/dev/null 2>&1; then browser_found=true; break; fi
done
if ! $browser_found; then
  "$PROJECT_DIR/.venv/bin/sbase" get cft
fi
"$UV_COMMAND" pip check --python "$PYTHON_COMMAND"
"$PYTHON_COMMAND" - <<'PY'
import sqlite3, ssl, requests, bs4
from seleniumbase import sb_cdp
from typesafe_sdk import TypeSafeClient, Score, Noul
print('Python imports, SQLite, SeleniumBase and TypeSafe SDK: OK')
PY
if [[ ! -e .env ]]; then
  (umask 077; cp -- .env.example .env)
fi
if [[ "$(uname -s)" == Linux ]] && ! command -v Xvfb >/dev/null 2>&1; then
  echo 'Python dependencies installed. SciRate browser setup needs Xvfb. Rerun ./install.sh --system-deps.' >&2
  exit 1
fi
printf '\nInstallation complete. Configure TYPESAFE_API_KEY in .env.\nLaunch interface: ./ui.sh\nCollect papers: ./collect.sh\n'
