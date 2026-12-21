#!/usr/bin/env bash
set -euo pipefail

# Phase 0-A -> Phase 0-B migration helper for ygo-goat-ai.
# Clones/copies the repository from Windows (/mnt/c/...) onto native WSL2 ext4
# (~/projects/ygo-goat-ai), checks Ubuntu build dependencies, runs the GOAT
# asset fetcher, and ensures pinned edo9300/ygopro-core (with bundled Lua 5.4.7
# submodule) is checked out at core/assets/ygopro-core.

WIN_REPO_DIR="${WIN_REPO_DIR:-/mnt/c/Users/seungchan/projects/ygo-goat-ai}"
WSL_REPO_DIR="${WSL_REPO_DIR:-$HOME/projects/ygo-goat-ai}"
CORE_REPO_URL="${CORE_REPO_URL:-https://github.com/edo9300/ygopro-core.git}"
CORE_REPO_DIR="core/assets/ygopro-core"
CORE_REF="${CORE_REF:-v11.0}"
DRY_RUN=0
SKIP_ASSETS=0
SKIP_CORE=0

usage() {
    cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Migrate ygo-goat-ai from Windows (/mnt/c/...) to native WSL2 ext4 storage
and prepare Phase 0-B prerequisites.

Options:
  --source PATH        Source Windows repo path (default: $WIN_REPO_DIR)
  --dest PATH          Target WSL2 ext4 path (default: $WSL_REPO_DIR)
  --core-ref REF       Pinned edo9300/ygopro-core tag/commit (default: $CORE_REF)
  --skip-assets        Skip running core/scripts/fetch_goat_assets.py
  --skip-core          Skip cloning/pinning edo9300/ygopro-core at $CORE_REPO_DIR
  --dry-run            Validate environment and pass --dry-run to asset fetcher
  -h, --help           Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --source)
            WIN_REPO_DIR="$2"
            shift 2
            ;;
        --dest)
            WSL_REPO_DIR="$2"
            shift 2
            ;;
        --core-ref)
            CORE_REF="$2"
            shift 2
            ;;
        --skip-core|--skip-submodule)
            SKIP_CORE=1
            shift
            ;;
        --skip-assets)
            SKIP_ASSETS=1
            shift
            ;;
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "[ERROR] Unknown argument: $1" >&2
            usage >&2
            exit 1
            ;;
    esac
done

echo "==> [1/5] Validating WSL2 ext4 destination policy"
if [[ "$(uname -s)" != "Linux" ]]; then
    echo "[ERROR] This script must be run inside WSL2 (Linux), not $(uname -s)." >&2
    exit 1
fi

case "$WSL_REPO_DIR" in
    /mnt/*)
        echo "[ERROR] Refusing destination '$WSL_REPO_DIR': Phase 0-B+ builds, Lua scripts," >&2
        echo "        CDBs, and weights MUST live on native WSL2 ext4 (e.g., ~/projects/ygo-goat-ai), never /mnt/*." >&2
        exit 1
        ;;
esac

if [[ ! -d "$WIN_REPO_DIR" ]]; then
    echo "[ERROR] Source repository not found at: $WIN_REPO_DIR" >&2
    exit 1
fi

echo "    Source: $WIN_REPO_DIR"
echo "    Dest:   $WSL_REPO_DIR"

echo "==> [2/5] Checking Ubuntu build & Python dependencies"
MISSING_HARD=()
MISSING_SOFT=()

check_cmd() {
    local cmd="$1"
    local severity="$2"
    if command -v "$cmd" >/dev/null 2>&1; then
        local ver
        ver="$("$cmd" --version 2>/dev/null | head -n 1 || echo "found")"
        echo "    [OK]   $cmd ($ver)"
    else
        echo "    [MISS] $cmd"
        if [[ "$severity" == "hard" ]]; then
            MISSING_HARD+=("$cmd")
        else
            MISSING_SOFT+=("$cmd")
        fi
    fi
}

check_cmd git hard
check_cmd g++ hard
check_cmd make hard
check_cmd cmake hard
check_cmd python3 hard
check_cmd uv hard
check_cmd premake5 soft

if [[ ${#MISSING_SOFT[@]} -gt 0 ]]; then
    echo "    [INFO] premake5 not found on PATH. You can install it globally or run"
    echo "           './scripts/install-premake5.sh linux' inside $CORE_REPO_DIR."
fi

if [[ ${#MISSING_HARD[@]} -gt 0 ]]; then
    echo ""
    echo "[ERROR] Missing required tools: ${MISSING_HARD[*]}" >&2
    echo "        Install Ubuntu packages with:" >&2
    echo "          sudo apt-get update && sudo apt-get install -y git build-essential cmake python3 python3-venv curl" >&2
    echo "        Install uv with:" >&2
    echo "          curl -LsSf https://astral.sh/uv/install.sh | sh" >&2
    if [[ "$DRY_RUN" -eq 0 ]]; then
        exit 1
    fi
fi

echo "==> [3/5] Copying/cloning repository onto WSL2 ext4"
if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "    [DRY-RUN] Would clone/copy '$WIN_REPO_DIR' -> '$WSL_REPO_DIR'"
else
    mkdir -p "$(dirname "$WSL_REPO_DIR")"
    if [[ -d "$WSL_REPO_DIR/.git" ]]; then
        echo "    Destination already contains a git repository at $WSL_REPO_DIR; skipping clone."
    elif [[ -e "$WSL_REPO_DIR" ]]; then
        echo "[ERROR] Destination '$WSL_REPO_DIR' exists and is not a git repo. Move or remove it first." >&2
        exit 1
    else
        if [[ -d "$WIN_REPO_DIR/.git" ]] && git -C "$WIN_REPO_DIR" rev-parse --verify HEAD >/dev/null 2>&1; then
            git clone "$WIN_REPO_DIR" "$WSL_REPO_DIR"
        else
            echo "    Source repo has no commits yet; copying working tree..."
            mkdir -p "$WSL_REPO_DIR"
            cp -a "$WIN_REPO_DIR/." "$WSL_REPO_DIR/"
            if [[ ! -d "$WSL_REPO_DIR/.git" ]]; then
                git -C "$WSL_REPO_DIR" init -b main
            fi
        fi
    fi
fi

echo "==> [4/5] Running GOAT asset fetcher (core/scripts/fetch_goat_assets.py)"
if [[ "$SKIP_ASSETS" -eq 1 ]]; then
    echo "    Skipping asset fetch (--skip-assets)."
else
    TARGET_ROOT="$WSL_REPO_DIR"
    if [[ "$DRY_RUN" -eq 1 && ! -d "$WSL_REPO_DIR" ]]; then
        TARGET_ROOT="$WIN_REPO_DIR"
    fi
    FETCH_SCRIPT="$TARGET_ROOT/core/scripts/fetch_goat_assets.py"
    if [[ ! -f "$FETCH_SCRIPT" ]]; then
        echo "[WARN] $FETCH_SCRIPT not found; skipping asset fetch."
    elif [[ "$DRY_RUN" -eq 1 ]]; then
        python3 "$FETCH_SCRIPT" --dry-run
    else
        cd "$WSL_REPO_DIR"
        python3 "$FETCH_SCRIPT"
    fi
fi

echo "==> [5/5] Ensuring pinned edo9300/ygopro-core checkout ($CORE_REF) with Lua 5.4.7 submodule"
if [[ "$SKIP_CORE" -eq 1 ]]; then
    echo "    Skipping edo9300/ygopro-core checkout (--skip-core)."
elif [[ "$DRY_RUN" -eq 1 ]]; then
    echo "    [DRY-RUN] Would clone/update $CORE_REPO_URL at $CORE_REPO_DIR (ref: $CORE_REF) with --recurse-submodules"
else
    cd "$WSL_REPO_DIR"
    if [[ ! -d "$CORE_REPO_DIR/.git" ]]; then
        mkdir -p "$(dirname "$CORE_REPO_DIR")"
        git clone --recurse-submodules "$CORE_REPO_URL" "$CORE_REPO_DIR"
    fi
    git -C "$CORE_REPO_DIR" fetch --tags origin
    git -C "$CORE_REPO_DIR" checkout "$CORE_REF"
    git -C "$CORE_REPO_DIR" submodule update --init --recursive
    PINNED_SHA="$(git -C "$CORE_REPO_DIR" rev-parse HEAD)"
    echo "    [OK] $CORE_REPO_DIR checked out at $CORE_REF ($PINNED_SHA)"
fi

cat <<EOF

==> Migration complete!
Next steps in WSL2 ($WSL_REPO_DIR):
  1. cd "$WSL_REPO_DIR"
  2. uv sync && uv run pytest -m "not requires_core"
  3. Build edo9300/ygopro-core (see docs/phase0/ygopro_core_build_and_api.md):
       cd "$CORE_REPO_DIR"
       ./scripts/install-premake5.sh linux   # if premake5 is not installed globally
       ./premake5 gmake2
       make -C build ocgcore config=release
EOF
