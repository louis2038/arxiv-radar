# Shared runtime selection. Source from a launcher after changing to PROJECT_DIR.
if [[ -n "${VEILLE_PYTHON:-}" ]]; then
  PYTHON_COMMAND="$VEILLE_PYTHON"
elif [[ -x "$PROJECT_DIR/.venv-seleniumbase/bin/python" ]]; then
  PYTHON_COMMAND="$PROJECT_DIR/.venv-seleniumbase/bin/python"
elif [[ -x "$PROJECT_DIR/.venv/bin/python" ]]; then
  PYTHON_COMMAND="$PROJECT_DIR/.venv/bin/python"
else
  PYTHON_COMMAND="python3"
fi
if ! command -v "$PYTHON_COMMAND" >/dev/null 2>&1; then
  printf 'Python not found: %s\nSet VEILLE_PYTHON to a Python executable.\n' "$PYTHON_COMMAND" >&2
  exit 1
fi
