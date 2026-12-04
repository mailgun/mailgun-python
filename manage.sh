#!/usr/bin/env bash

# Exit immediately if a command exits with a non-zero status
set -e

# ==============================================================================
# GLOBAL VARIABLES & SETUP
# ==============================================================================
SRC_DIR="mailgun"
TEST_DIR="tests"
CONDA_ENV_NAME="mailgun-dev"

# Color formatting for terminal output
CYAN='\033[1;36m'
GREEN='\033[1;32m'
YELLOW='\033[1;33m'
RED='\033[1;31m'
NC='\033[0m' # No Color

info() { echo -e "${CYAN}=> $1${NC}"; }
success() { echo -e "${GREEN}=> $1${NC}"; }
warn() { echo -e "${YELLOW}=> WARNING: $1${NC}"; }
error() { echo -e "${RED}=> ERROR: $1${NC}"; }

# ==============================================================================
# ENVIRONMENT & SETUP
# ==============================================================================
env_setup() {
    # Example: ./manage.sh env_setup
    info "Creating and updating conda environment '${CONDA_ENV_NAME}'..."
    conda env create -n "${CONDA_ENV_NAME}" -y --file environment-dev.yaml || conda env update -n "${CONDA_ENV_NAME}" --file environment-dev.yaml
    info "Installing package in editable mode..."
    conda run --name "${CONDA_ENV_NAME}" pip install -e .
    info "Installing pre-commit hooks..."
    conda run --name "${CONDA_ENV_NAME}" pre-commit install
    success "Environment ready! Don't forget to run: conda activate ${CONDA_ENV_NAME}"
}

# ==============================================================================
# FORMATTING & LINTING (Modernized 2026 Stack)
# ==============================================================================
format() {
    # Example: ./manage.sh format
    info "Formatting code with Ruff (replaces Black/Isort)..."
    ruff format "${SRC_DIR}" "${TEST_DIR}"
    info "Applying safe auto-fixes..."
    ruff check --fix "${SRC_DIR}" "${TEST_DIR}"
    success "Code formatted successfully."
}

lint() {
    # Example: ./manage.sh lint
    info "Running Ruff lint & format checks..."
    ruff check "${SRC_DIR}" "${TEST_DIR}" scripts
    ruff format --check "${SRC_DIR}" "${TEST_DIR}" scripts
    info "Running MyPy strict type checking..."
    mypy --strict "${SRC_DIR}"
    info "Running Pyright type checking..."
    pyright "${SRC_DIR}"
    info "Running slotscheck verification..."
    slotscheck -m "${SRC_DIR}"
    info "Checking tracked .pyi stubs..."
    python scripts/check_stubs.py --check
    info "Running CodeQL AST hygiene check..."
    python scripts/check_codeql_hygiene.py
    info "Running Bandit security scan..."
    bandit -c pyproject.toml -r "${SRC_DIR}"
    if command -v typos >/dev/null 2>&1; then
        info "Running Typos spell check..."
        typos "${SRC_DIR}" "${TEST_DIR}" scripts README.md CHANGELOG.md MIGRATION.md SECURITY.md
    fi
    success "Linting passed!"
}

# ==============================================================================
# TESTING SCENARIOS
# ==============================================================================
# Note: "$@" allows you to pass ANY extra pytest flags (like -s, -vvv, or -k "test_name")

test_all() {
    # Example: ./manage.sh test_all
    # Example with flags: ./manage.sh test_all -vvv -s
    info "Running ALL tests (Unit + Integration)..."
    pytest -n auto "${TEST_DIR}" "$@"
}

test_unit() {
    # Example: ./manage.sh test_unit
    # Example specific test: ./manage.sh test_unit tests/unit/test_client.py::test_get_version
    # Example specific class: ./manage.sh test_unit -k "TestClientAuth"
    info "Running UNIT tests..."
    pytest "${TEST_DIR}/unit" "$@"
}

test_integration() {
    # Example: ./manage.sh test_integration
    info "Running INTEGRATION tests..."
    pytest "${TEST_DIR}/integration" "$@"
}

test_cov() {
    # Example: ./manage.sh test_cov
    info "Running offline tests with >=98% global & per-file branch coverage gates..."
    pytest -m "not network" --cov="${SRC_DIR}" --cov-branch "${TEST_DIR}" --cov-fail-under=98 --cov-report=term-missing --cov-report=json --cov-report=html
    python scripts/check_per_file_coverage.py --min-coverage 98.0
    success "Coverage report generated in htmlcov/index.html"
}

test_no_warnings() {
    # Example: ./manage.sh test_no_warnings
    # Example for specific group: ./manage.sh test_no_warnings tests/unit/
    info "Running tests and SUPPRESSING all DeprecationWarnings..."
    pytest -W "ignore::DeprecationWarning" "$@"
}

test_strict_warnings() {
    # Example: ./manage.sh test_strict_warnings
    info "Running tests and treating DeprecationWarnings as ERRORS..."
    pytest -W "error::DeprecationWarning" "$@"
}

test_examples() {
    GREEN='\033[0;32m'
    BLUE='\033[0;34m'
    NC='\033[0m'

    if [[ -z "$APIKEY" || -z "$DOMAIN" ]]; then
        echo "Warning: APIKEY or DOMAIN environment variables are not set."
        echo "Many examples may fail without them."
        echo ""
    fi

    # Ensure python finds the local mailgun module
    export PYTHONPATH="$(pwd):$PYTHONPATH"

    echo -e "${BLUE}Starting Mailgun Examples Test Suite...${NC}\n"

    for script in mailgun/examples/*.py; do
        if [[ "$(basename "$script")" == "__init__.py" ]]; then
            continue
        fi

        echo -e "${GREEN}Running: ${script}...${NC}"

        python "$script"

        echo "---------------------------------------------------"
    done

    echo -e "${BLUE}✅ All examples executed successfully!${NC}"
}

# ==============================================================================
# SECURITY & FUZZING
# ==============================================================================
fuzz_all() {
    local duration=${1:-30}
    if [ $# -gt 0 ]; then shift; fi

    local fuzzer_dir="tests/fuzz"
    local corpus_dir="tests/fuzz/corpus"
    local log_dir="logs"
    local python_bin="$(which python)"
    export MAILGUN_DISABLE_BROWSER=1

    mkdir -p "$log_dir"

    # Find all fuzzers
    shopt -s nullglob
    local fuzzers=("$fuzzer_dir"/fuzz_*.py)
    shopt -u nullglob

    info "🚀 Starting security fuzzing suite..."

    for fuzzer in "${fuzzers[@]}"; do
        local fuzzer_name=$(basename "$fuzzer" .py)
        # Create a dedicated directory for THIS specific fuzzer
        local fuzzer_work_dir="$log_dir/$fuzzer_name"
        local fuzzer_corpus="$(pwd)/$corpus_dir/$fuzzer_name"

        mkdir -p "$fuzzer_work_dir"
        mkdir -p "$fuzzer_corpus"

        echo "🔍 Running fuzzer: $fuzzer_name (Dir: $fuzzer_work_dir)"

        # Isolate execution:
        # 1. Change directory into the specific log folder for this fuzzer
        # 2. Run the python script from there
        # 3. Use absolute paths for the script, dictionary, and corpus
        (
            cd "$fuzzer_work_dir"
            "$python_bin" "$(pwd)/../../$fuzzer" \
                -dict="$(pwd)/../../tests/fuzz/fuzz.dict" \
                -max_total_time="$duration" \
                -artifact_prefix="./" \
                "$fuzzer_corpus" \
                -timeout=5 \
                "$@" > "fuzz_output.log" 2>&1
        ) &
    done

    echo "⏳ All fuzzers launched in isolation. Waiting for completion..."
    wait
    success "✅ All fuzz tests finished."
}

mutation() {
    # Example: ./manage.sh mutation
    info "Running mutmut mutation testing suite..."
    python scripts/run_mutmut_gate.py --clean "$@"
}

# ==============================================================================
# PERFORMANCE & BENCHMARKING
# ==============================================================================
perf_bench() {
    # Example: ./manage.sh perf_bench
    # Example compare: ./manage.sh perf_bench --benchmark-compare
    info "Running pytest-benchmark performance tests..."
    pytest "${TEST_DIR}/unit/test_perf.py" "$@"
}

perf_profile() {
    # Example: ./manage.sh perf_profile
    info "Running cold-boot profiler (cProfile)..."
    python "${TEST_DIR}/unit/test_boot.py"
}

# ==============================================================================
# SECURITY AUDITS & PRE-COMMIT
# ==============================================================================
audit_deps() {
    # Example: ./manage.sh audit_deps
    info "Running pip-audit for known vulnerabilities..."
    pip-audit || warn "pip-audit found issues."

    if command -v osv-scanner &> /dev/null; then
        info "Running Google OSV-Scanner..."
        osv-scanner -r .
    else
        warn "osv-scanner not found. Skipping."
    fi
}

run_hooks() {
    # Example: ./manage.sh run_hooks
    info "Running all pre-commit hooks (including slotscheck, gitleaks, etc.)..."
    pre-commit run --all-files
}

# ==============================================================================
# BUILD & RELEASE
# ==============================================================================
build_pkg() {
    # Example: ./manage.sh build_pkg
    clean
    info "Building source and wheel distribution..."
    python -m build
    ls -l dist
    success "Build complete."
}

release() {
    # Example: ./manage.sh release
    build_pkg
    info "Uploading to PyPI via Twine..."
    twine upload dist/*
}

# ==============================================================================
# CLEANUP
# ==============================================================================
clean() {
    # Example: ./manage.sh clean
    info "Cleaning up workspace (caches, builds, coverage)..."

    # Python caches
    find . -type d -name '__pycache__' -exec rm -rf {} +
    find . -type f -name '*.py[co]' -exec rm -f {} +
    find . -type f -name '*~' -exec rm -f {} +

    # Test & Coverage artifacts
    rm -rf .pytest_cache/ .mypy_cache/ .ruff_cache/ .tox/
    rm -rf .coverage htmlcov/ coverage.xml reports/

    # Build artifacts
    rm -rf build/ dist/ .eggs/
    find . -type d -name '*.egg-info' -exec rm -rf {} +
    find . -type f -name '*.egg' -exec rm -f {} +

    # Temp logs and profilers
    rm -f *.prof profile.html profile.json tmp.txt wget-log

    success "Workspace cleaned!"
}

# ==============================================================================
# MAIN ROUTER & HELP
# ==============================================================================
help() {
    echo -e "${CYAN}Mailgun SDK Management Script${NC}"
    echo "Usage: ./manage.sh <command> [extra_arguments...]"
    echo ""
    echo -e "${YELLOW}Development & Code Quality:${NC}"
    echo "  env_setup         - Create/update conda dev env and install pre-commit"
    echo "  format            - Format code (Ruff)"
    echo "  lint              - Run linters and type checkers (Ruff, MyPy)"
    echo "  run_hooks         - Run all pre-commit hooks manually (slotscheck, etc.)"
    echo ""
    echo -e "${YELLOW}Testing (Any pytest flags like '-s', '-vvv', '-k' can be added at the end):${NC}"
    echo "  test_all          - Run all tests"
    echo "  test_unit         - Run only unit tests"
    echo "  test_integration  - Run only integration tests"
    echo "  test_cov          - Run tests with HTML coverage report"
    echo "  test_no_warnings  - Run tests and hide all DeprecationWarnings"
    echo "  test_strict_warnings - Run tests and fail on any DeprecationWarning"
    echo "  test_examples     - Run all enable mailgun examples in the mailgun/examples folder"
    echo ""
    echo -e "${YELLOW}Security & Fuzzing:${NC}"
    echo "  fuzz_all          - Run all fuzz tests (pass duration in seconds as first arg)"
    echo "  mutation          - Run mutmut mutation testing gate"
    echo ""
    echo -e "${YELLOW}Performance & Security:${NC}"
    echo "  perf_bench        - Run pytest-benchmark suite"
    echo "  perf_profile      - Run cProfile on cold boot"
    echo "  audit_deps        - Run pip-audit and osv-scanner"
    echo ""
    echo -e "${YELLOW}Build & Maintenance:${NC}"
    echo "  clean             - Remove all build, test, and cache artifacts"
    echo "  build_pkg         - Build source and wheel package"
    echo "  release           - Build and upload release to PyPI"
    echo "  help              - Show this menu"
    echo ""
    echo -e "${GREEN}Examples:${NC}"
    echo "  ./manage.sh test_unit -vvv -s"
    echo "  ./manage.sh test_unit -k \"test_api_call_exception_chaining\""
    echo "  ./manage.sh fuzz_all 15"
}

# Check if at least one argument is provided
if [ $# -eq 0 ]; then
    help
    exit 1
fi

COMMAND=$1
shift # Remove the command from the arguments list, leaving only extra flags

case "$COMMAND" in
    env_setup|format|lint|test_all|test_unit|test_integration|test_cov|test_no_warnings|test_strict_warnings|test_examples|perf_bench|perf_profile|audit_deps|run_hooks|build_pkg|release|clean|fuzz_all|help)
        "$COMMAND" "$@" # Execute the function with any remaining arguments
        ;;
    *)
        error "Unknown command: $COMMAND"
        help
        exit 1
        ;;
esac
