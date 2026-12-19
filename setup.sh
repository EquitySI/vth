#!/usr/bin/env bash
# ==============================================================================
# Vector Trading Harness: Setup Script (Spec 18 §2)
# ==============================================================================
# Usage:
#   bash setup.sh                       # core + dev tools
#   bash setup.sh --no-dev              # core only
#   bash setup.sh --with reference      # extra dependency groups (dev, reference)
#   bash setup.sh --link-cli            # link vth into ~/.local/bin
#   bash setup.sh --link-skill DIR      # link skill into DIR/vector-trading
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

DEV=true
EXTRAS=""
LINK_CLI=false
LINK_SKILL_DIR=""
CLEAN=false
NO_DATA=false

while [[ $# -gt 0 ]]; do
    case "$1" in
        --no-dev)
            DEV=false
            shift
            ;;
        --dev)
            DEV=true
            shift
            ;;
        --clean)
            CLEAN=true
            shift
            ;;
        --no-data)
            NO_DATA=true
            shift
            ;;
        --with=*)
            EXTRAS_ARG="${1#*=}"
            if [[ -z "$EXTRAS_ARG" ]]; then
                echo "Error: --with requires an argument (e.g. --with reference)" >&2
                exit 1
            fi
            if [[ -z "$EXTRAS" ]]; then
                EXTRAS="$EXTRAS_ARG"
            else
                EXTRAS="${EXTRAS},$EXTRAS_ARG"
            fi
            shift
            ;;
        --with)
            if [[ $# -lt 2 || "$2" == --* ]]; then
                echo "Error: --with requires an argument (e.g. --with reference)" >&2
                exit 1
            fi
            if [[ -z "$EXTRAS" ]]; then
                EXTRAS="$2"
            else
                EXTRAS="${EXTRAS},$2"
            fi
            shift 2
            ;;
        --link-cli)
            LINK_CLI=true
            shift
            ;;
        --link-skill=*)
            LINK_SKILL_DIR="${1#*=}"
            if [[ -z "$LINK_SKILL_DIR" ]]; then
                echo "Error: --link-skill requires a directory argument (e.g. --link-skill DIR)" >&2
                exit 1
            fi
            shift
            ;;
        --link-skill)
            if [[ $# -lt 2 || "$2" == --* ]]; then
                echo "Error: --link-skill requires a directory argument (e.g. --link-skill DIR)" >&2
                exit 1
            fi
            LINK_SKILL_DIR="$2"
            shift 2
            ;;
        -h|--help)
            echo "Usage: bash setup.sh [OPTIONS]"
            echo ""
            echo "Options:"
            echo "  --no-dev              Install core package only (skip dev tools)"
            echo "  --with GROUPS         Extra dependency groups (comma-separated: dev, reference)"
            echo "  --link-cli            Link vth into ~/.local/bin"
            echo "  --link-skill DIR      Link agent skill into DIR/vector-trading"
            echo "  --clean               Remove and recreate virtual environment"
            echo "  --no-data             Skip sample panel check/generation"
            echo "  -h, --help            Show this help message"
            exit 0
            ;;
        *)
            echo "Error: Unknown option: $1" >&2
            echo "Usage: bash setup.sh [--no-dev] [--with GROUPS] [--link-cli] [--link-skill DIR]" >&2
            exit 1
            ;;
    esac
done

run_cmd() {
    local cmd="$1"
    local output
    if ! output=$(eval "$cmd" 2>&1); then
        echo "Command failed: $cmd" >&2
        if [ -n "$output" ]; then
            echo "$output" >&2
        fi
        exit 1
    fi
}

# ------------------------------------------------------------------------------
# Step 1: Check Python >= 3.11
# ------------------------------------------------------------------------------
if command -v python3 &>/dev/null; then
    PYTHON_CMD="python3"
elif command -v python &>/dev/null; then
    PYTHON_CMD="python"
else
    echo "Error: python3 is not installed or not in PATH." >&2
    exit 1
fi

PY_VER_INFO=$("$PYTHON_CMD" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro} {sys.version_info.major} {sys.version_info.minor}")' 2>/dev/null || true)
if [ -z "$PY_VER_INFO" ]; then
    echo "Error: Failed to determine Python version using $PYTHON_CMD." >&2
    exit 1
fi
read -r PY_FULL PY_MAJOR PY_MINOR <<< "$PY_VER_INFO"

if [ "$PY_MAJOR" -lt 3 ] || { [ "$PY_MAJOR" -eq 3 ] && [ "$PY_MINOR" -lt 11 ]; }; then
    echo "Error: Python >= 3.11 is required. Found Python $PY_FULL." >&2
    exit 1
fi
echo "[1/8] Verified Python $PY_FULL (>= 3.11)"

# ------------------------------------------------------------------------------
# Step 2: Create .venv if no virtual environment is active
# ------------------------------------------------------------------------------
if [ "$CLEAN" = true ] && [ -d ".venv" ]; then
    rm -rf .venv
fi

VENV_CREATED=false
if [ -n "${VIRTUAL_ENV:-}" ]; then
    VENV_STATUS="already active ($VIRTUAL_ENV)"
elif [ -d ".venv" ]; then
    # shellcheck disable=SC1091
    source .venv/bin/activate
    VENV_STATUS="already exists (.venv)"
    # vth plugins install runs this environment's pip; a uv venv made without --seed has none
    if command -v uv &>/dev/null && ! python -m pip --version &>/dev/null; then
        run_cmd "uv pip install pip"
        VENV_STATUS="already exists (.venv), pip added"
    fi
else
    if command -v uv &>/dev/null; then
        # --seed puts pip in the venv: vth plugins install runs python -m pip
        run_cmd "uv venv --seed .venv"
    else
        run_cmd "$PYTHON_CMD -m venv .venv"
    fi
    # shellcheck disable=SC1091
    source .venv/bin/activate
    VENV_STATUS="created (.venv)"
    VENV_CREATED=true
fi
if [ "$VENV_CREATED" = true ]; then
    echo "[2/8] Created virtual environment (.venv)"
else
    echo "[2/8] Virtual environment $VENV_STATUS"
fi

# ------------------------------------------------------------------------------
# Step 3: Install the package in editable mode
# ------------------------------------------------------------------------------
if [ "$DEV" = true ]; then
    if [ -n "$EXTRAS" ]; then
        INSTALL_EXTRAS="dev,$EXTRAS"
    else
        INSTALL_EXTRAS="dev"
    fi
else
    INSTALL_EXTRAS="$EXTRAS"
fi

if [ -n "$INSTALL_EXTRAS" ]; then
    INSTALL_TARGET=".[$INSTALL_EXTRAS]"
else
    INSTALL_TARGET="."
fi

VENV_DIR="${VIRTUAL_ENV:-$PWD/.venv}"
MARKER_FILE="$VENV_DIR/.setup_installed_target"

ALREADY_INSTALLED=false
if [ -f "$MARKER_FILE" ] && [ "$(cat "$MARKER_FILE" 2>/dev/null)" = "$INSTALL_TARGET" ]; then
    if python -c "import vector_trading" &>/dev/null; then
        ALREADY_INSTALLED=true
    fi
fi

if [ "$ALREADY_INSTALLED" = true ]; then
    echo "[3/8] Package already installed in editable mode ($INSTALL_TARGET)"
else
    if command -v uv &>/dev/null; then
        INSTALL_CMD="uv pip install -e \"$INSTALL_TARGET\""
    else
        INSTALL_CMD="pip install -e \"$INSTALL_TARGET\""
    fi
    run_cmd "$INSTALL_CMD"
    echo "$INSTALL_TARGET" > "$MARKER_FILE" 2>/dev/null || true
    echo "[3/8] Installed package in editable mode ($INSTALL_TARGET)"
fi

# ------------------------------------------------------------------------------
# Step 4: Create working directories
# ------------------------------------------------------------------------------
if [ -d "data" ] && [ -d "alphas" ] && [ -d "profiles" ] && [ -d "experiments" ]; then
    echo "[4/8] Working directories already exist (data/, alphas/, profiles/, experiments/)"
else
    mkdir -p data alphas profiles experiments
    echo "[4/8] Created working directories (data/, alphas/, profiles/, experiments/)"
fi

# vth keeps its files in the repository (Spec 18 §2.2), whatever VT_* the shell has.
export VT_HOME="$SCRIPT_DIR"
unset VT_DATA_DIR VT_ALPHAS_DIR VT_PROFILES_DIR VT_DB_PATH

# ------------------------------------------------------------------------------
# Step 5: Generate the sample panel if missing
# ------------------------------------------------------------------------------
SAMPLE_PANEL="data/sample_panel.parquet"
if [ "$NO_DATA" = true ]; then
    echo "[5/8] Sample panel skipped (--no-data)"
elif [ -f "$SAMPLE_PANEL" ]; then
    echo "[5/8] Sample panel already exists ($SAMPLE_PANEL)"
else
    run_cmd "vth data sample sample_panel --seed 7"
    echo "[5/8] Generated sample panel ($SAMPLE_PANEL)"
fi

# ------------------------------------------------------------------------------
# Step 6: Smoke test
# ------------------------------------------------------------------------------
run_cmd "vth version"
if [ "$NO_DATA" = true ] && [ ! -f "$SAMPLE_PANEL" ]; then
    echo "[6/8] Smoke test ran vth version only (no sample panel with --no-data)"
else
    run_cmd "vth data validate sample_panel"
    run_cmd "vth backtest -a sample_momentum -d sample_panel --no-save --json"
    echo "[6/8] Smoke test passed"
fi

# ------------------------------------------------------------------------------
# Step 7: Optional links
# ------------------------------------------------------------------------------
if [ "$LINK_CLI" = false ] && [ -z "$LINK_SKILL_DIR" ]; then
    echo "[7/8] Optional links skipped (no --link-* flags)"
else
    LINKS_ALREADY_CONFIGURED=true

    if [ "$LINK_CLI" = true ]; then
        CLI_BIN="$(command -v vth 2>/dev/null || true)"
        if [ -z "$CLI_BIN" ] && [ -f "$VENV_DIR/bin/vth" ]; then
            CLI_BIN="$VENV_DIR/bin/vth"
        fi
        if [ -z "$CLI_BIN" ]; then
            echo "Command failed: link vth (binary not found)" >&2
            exit 1
        fi
        CLI_TARGET_DIR="$HOME/.local/bin"
        CLI_LINK="$CLI_TARGET_DIR/vth"
        if [ -L "$CLI_LINK" ] && [ "$(readlink "$CLI_LINK")" = "$CLI_BIN" ]; then
            :
        else
            LINKS_ALREADY_CONFIGURED=false
            mkdir -p "$CLI_TARGET_DIR"
            ln -sfn "$CLI_BIN" "$CLI_LINK"
        fi
    fi

    if [ -n "$LINK_SKILL_DIR" ]; then
        SKILL_SRC="$SCRIPT_DIR/skills/vector-trading"
        SKILL_LINK="$LINK_SKILL_DIR/vector-trading"
        if [ -L "$SKILL_LINK" ] && [ "$(readlink "$SKILL_LINK")" = "$SKILL_SRC" ]; then
            :
        else
            LINKS_ALREADY_CONFIGURED=false
            mkdir -p "$LINK_SKILL_DIR"
            ln -sfn "$SKILL_SRC" "$SKILL_LINK"
        fi
    fi

    if [ "$LINKS_ALREADY_CONFIGURED" = true ]; then
        echo "[7/8] Optional links already configured"
    else
        echo "[7/8] Configured optional links"
    fi
fi

# ------------------------------------------------------------------------------
# Step 8: Print next steps
# ------------------------------------------------------------------------------
echo "[8/8] Next steps: vth check -a sample_momentum -d sample_panel | vth backtest -a sample_momentum -d sample_panel | vth optimize -a sample_momentum -d sample_panel -g 'lookback=[15,20,25]'"
