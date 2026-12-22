#!/usr/bin/env bash
# ScriptDownloader installer: virtualenv + package + `sdv` command + tab completion.
#
#   ./install.sh                 install (safe to re-run)
#   ./install.sh --uninstall     remove the command, completion and virtualenv
#
# Your history and downloads are never touched.

set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="${SDV_VENV_DIR:-$PROJECT_DIR/.venv}"
MIN_PY_MAJOR=3
MIN_PY_MINOR=9

SETUP_ARGS=()
USE_VENV=1
UNINSTALL=0

usage() {
    cat <<'EOF'
Usage: ./install.sh [options]

  --bin-dir DIR        where to link the `sdv` command (default: ~/.local/bin, or $PREFIX/bin on Termux)
  --shell SHELL        bash | zsh | fish | all   (default: detected from $SHELL)
  --no-completion      do not install tab completion
  --no-modify-rc       do not edit ~/.bashrc / ~/.zshrc (print what to add instead)
  --no-venv            install into the current Python instead of ./.venv
  --uninstall          undo the installation
  -h, --help           show this help
EOF
}

say()  { printf '\033[1m==>\033[0m %s\n' "$*"; }
fail() { printf '\033[31mError:\033[0m %s\n' "$*" >&2; exit 1; }

while [[ $# -gt 0 ]]; do
    case "$1" in
        --bin-dir|--shell) [[ $# -ge 2 ]] || fail "$1 needs a value"; SETUP_ARGS+=("$1" "$2"); shift 2 ;;
        --no-completion|--no-modify-rc) SETUP_ARGS+=("$1"); shift ;;
        --no-venv) USE_VENV=0; shift ;;
        --uninstall) UNINSTALL=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) usage; fail "unknown option: $1" ;;
    esac
done

command -v python3 >/dev/null 2>&1 || fail "python3 not found. Termux: pkg install python · Debian: apt install python3 python3-venv"

if (( UNINSTALL )); then
    say "Removing the sdv command and shell completion"
    if [[ -x "$VENV_DIR/bin/sdv" ]]; then
        "$VENV_DIR/bin/sdv" setup --uninstall ${SETUP_ARGS[@]+"${SETUP_ARGS[@]}"} || true
    elif command -v sdv >/dev/null 2>&1; then
        sdv setup --uninstall ${SETUP_ARGS[@]+"${SETUP_ARGS[@]}"} || true
    fi
    if [[ -d "$VENV_DIR" ]]; then
        say "Removing $VENV_DIR"
        rm -rf "$VENV_DIR"
    fi
    say "Done. Your history (data/) and downloads were left untouched."
    exit 0
fi

python3 - <<EOF || fail "Python ${MIN_PY_MAJOR}.${MIN_PY_MINOR}+ is required."
import sys
sys.exit(0 if sys.version_info >= (${MIN_PY_MAJOR}, ${MIN_PY_MINOR}) else 1)
EOF

if (( USE_VENV )); then
    if [[ ! -x "$VENV_DIR/bin/python" ]]; then
        say "Creating virtualenv in $VENV_DIR"
        python3 -m venv "$VENV_DIR" \
            || fail "could not create a virtualenv. Debian/Ubuntu: apt install python3-venv"
    fi
    PYTHON="$VENV_DIR/bin/python"
else
    PYTHON="$(command -v python3)"
fi

say "Installing ScriptDownloader and its dependencies"
"$PYTHON" -m pip install --quiet --upgrade pip || true
# Editable on purpose: edits to the source take effect immediately.
"$PYTHON" -m pip install --quiet -e "$PROJECT_DIR" \
    || fail "pip install failed (check your network connection)."

SDV_BIN="$(dirname "$PYTHON")/sdv"
[[ -x "$SDV_BIN" ]] || fail "the sdv executable was not created at $SDV_BIN"

say "Linking the sdv command and installing tab completion"
"$SDV_BIN" setup ${SETUP_ARGS[@]+"${SETUP_ARGS[@]}"}

say "Running the health check"
"$SDV_BIN" doctor --offline || true

cat <<'EOF'

Installed. Open a new terminal (or run: exec $SHELL), then try:

    sdv <Tab>                 list the commands
    sdv get -q <Tab>          pick a quality, then paste the URL when asked
    sdv doctor                check everything again at any time
EOF
