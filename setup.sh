#!/usr/bin/env bash
# ==============================================================================
# VectorTrading: Educational Environment Setup Script
# ==============================================================================
# Usage:
#   bash setup.sh
# ==============================================================================

set -euo pipefail

# Colors
GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
BOLD='\033[1m'
NC='\033[0m' # No Color

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo -e "${BOLD}${BLUE}"
cat << 'EOF'
 __      __        _              _______             _ _             
 \ \    / /       | |            |__   __|           | (_)            
  \ \  / /__  ___| |_ ___  _ __     | |_ __ __ _  __| |_ _ __   __ _ 
   \ \/ / _ \/ __| __/ _ \| '__|    | | '__/ _` |/ _` | | '_ \ / _` |
    \  /  __/ (__| || (_) | |       | | | | (_| | (_| | | | | | (_| |
     \/ \___|\___|\__\___/|_|       |_|_|  \__,_|\__,_|_|_| |_|\__, |
                                                                __/ |
     A Minimalist Vectorized Quantitative Trading Framework    |___/ 
EOF
echo -e "${NC}"

echo -e "${BLUE}[1/7] Checking Python runtime...${NC}"
if ! command -v python3 &>/dev/null; then
    echo -e "${RED}Error: python3 is not installed or not in PATH.${NC}" >&2
    exit 1
fi

PY_VERSION=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
PY_MAJOR=$(echo "$PY_VERSION" | cut -d. -f1)
PY_MINOR=$(echo "$PY_VERSION" | cut -d. -f2)

if [ "$PY_MAJOR" -lt 3 ] || [ "$PY_MINOR" -lt 10 ]; then
    echo -e "${RED}Error: Python 3.10+ is required. Found Python $PY_VERSION.${NC}" >&2
    exit 1
fi
echo -e "${GREEN}✓ Found Python $PY_VERSION${NC}"

# Check/Create virtualenv
echo -e "${BLUE}[2/7] Checking Python virtual environment...${NC}"
if [ -z "${VIRTUAL_ENV:-}" ]; then
    if [ ! -d ".venv" ]; then
        echo -e "${YELLOW}Creating virtualenv at .venv...${NC}"
        python3 -m venv .venv
    fi
    echo -e "${YELLOW}Activating .venv...${NC}"
    source .venv/bin/activate
fi
echo -e "${GREEN}✓ Virtualenv active: $(which python)${NC}"

# Ensure directories
echo -e "${BLUE}[3/7] Setting up project directory scaffolding...${NC}"
mkdir -p data alphas experiments skills/vector-trading web/dist ~/.local/bin ~/.vector-trading

# Check Pip installer
echo -e "${BLUE}[4/7] Installing VectorTrading package in editable mode...${NC}"
if command -v uv &>/dev/null; then
    echo -e "${GREEN}Using uv for fast package installation...${NC}"
    uv pip install -e .
else
    pip install -e .
fi
echo -e "${GREEN}✓ VectorTrading package installed${NC}"

# Generate Sample Panel if not exists
echo -e "${BLUE}[5/7] Checking market data panel...${NC}"
SAMPLE_DATA="data/sample_vn30_panel.parquet"
if [ ! -f "$SAMPLE_DATA" ]; then
    echo -e "${YELLOW}Generating 5-year multi-asset sample panel ($SAMPLE_DATA)...${NC}"
    python3 - << 'PYEOF'
import datetime
import math
import random
import polars as pl

symbols = [
    "ACB", "BCM", "BID", "BVH", "CTG", "FPT", "GAS", "GVR", "HDB", "HPG",
    "MBB", "MSN", "MWG", "PLX", "POW", "SAB", "SHB", "SSB", "SSI", "STB",
    "TCB", "TPB", "VCB", "VHM", "VIB", "VIC", "VJC", "VNM", "VPB", "VRE"
]

start_date = datetime.date(2021, 1, 1)
n_days = 1250 # ~5 trading years

dates = []
curr = start_date
while len(dates) < n_days:
    if curr.weekday() < 5: # Monday-Friday
        dates.append(curr)
    curr += datetime.timedelta(days=1)

random.seed(42)
rows = []

for sym in symbols:
    # Base price between 15.0 and 120.0 (thousand VND)
    base_px = random.uniform(20.0, 95.0)
    drift = random.uniform(0.0001, 0.0004)
    vol = random.uniform(0.015, 0.028)
    
    px = base_px
    for d in dates:
        ret = random.gauss(drift, vol)
        open_px = round(px * (1 + random.gauss(0, 0.005)), 2)
        close_px = round(open_px * (1 + ret), 2)
        high_px = round(max(open_px, close_px) * (1 + abs(random.gauss(0, 0.008))), 2)
        low_px = round(min(open_px, close_px) * (1 - abs(random.gauss(0, 0.008))), 2)
        volume = float(random.randint(500_000, 15_000_000))
        
        dt = datetime.datetime.combine(d, datetime.time(15, 0, 0))
        rows.append({
            "datetime": dt,
            "symbol": sym,
            "open": open_px,
            "high": high_px,
            "low": low_px,
            "close": close_px,
            "volume": volume,
        })
        px = max(1.0, close_px)

df = pl.DataFrame(rows).sort(["datetime", "symbol"])
df.write_parquet("data/sample_vn30_panel.parquet")
print(f"Generated {len(df)} rows across {len(symbols)} symbols.")
PYEOF
    echo -e "${GREEN}✓ Generated $SAMPLE_DATA${NC}"
else
    echo -e "${GREEN}✓ Existing data found at $SAMPLE_DATA${NC}"
fi

# Link Antigravity Skill
echo -e "${BLUE}[6/7] Linking Antigravity / Agent Skill...${NC}"
SKILL_SRC="$SCRIPT_DIR/skills/vector-trading/SKILL.md"
SKILL_DEST_DIR="$HOME/.gemini/antigravity-cli/skills/vector-trading"
if [ -d "$HOME/.gemini/antigravity-cli/skills" ]; then
    mkdir -p "$SKILL_DEST_DIR"
    ln -sfn "$SKILL_SRC" "$SKILL_DEST_DIR/SKILL.md"
    echo -e "${GREEN}✓ Linked skill to $SKILL_DEST_DIR/SKILL.md${NC}"
else
    echo -e "${YELLOW}Note: ~/.gemini/antigravity-cli/skills not found. Skill remains at skills/vector-trading/SKILL.md${NC}"
fi

# Symlink CLI
echo -e "${BLUE}[7/7] Setting up global CLI symlink ('pbt')...${NC}"
PBT_BIN="$(which pbt 2>/dev/null || true)"
if [ -n "$PBT_BIN" ]; then
    ln -sfn "$PBT_BIN" "$HOME/.local/bin/pbt"
    echo -e "${GREEN}✓ Linked $PBT_BIN to ~/.local/bin/pbt${NC}"
fi

# Verification Sanity Test
echo ""
echo -e "${BLUE}Running quick verification sanity check...${NC}"
python3 -c "
import polars as pl
from vector_trading import DataFrame, Series, ta, register_alpha
print('✓ vector_trading core imports successful.')
"

echo ""
echo -e "${BOLD}${GREEN}========================================================================${NC}"
echo -e "${BOLD}${GREEN}   VectorTrading Environment Setup Complete! 🚀                         ${NC}"
echo -e "${BOLD}${GREEN}========================================================================${NC}"
echo ""
echo -e "You can now run (100% standalone, zero server required):"
echo -e "  ${BOLD}pbt simulate --strategy alphas/sample_momentum.py${NC}      # Submit standalone simulation"
echo -e "  ${BOLD}pbt optimize --strategy alphas/vn30f_trend_atr.py${NC}      # Run grid optimization & snapshots"
echo -e "  ${BOLD}pbt runs list --page 1 --page-size 10${NC}                  # Query, filter & paginate runs"
echo -e "  ${BOLD}pbt alphas list --strategy alphas/sample_momentum.py${NC}   # Inspect registered alpha catalog"
echo -e "  ${BOLD}pbt data inspect data/sample_vn30_panel.parquet${NC}         # Inspect sample data"
echo -e "  ${BOLD}pbt serve --open${NC}                                        # (Optional) Start thin API & Web UI"
echo ""
