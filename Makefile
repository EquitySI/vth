.PHONY: install format lint types test check verify logic logic-full logic-save check-stubs coverage-rust check-rust check-web check-apps check-all mobile-e2e web-e2e docker-up docker-down perf clean lock

VENV_DIR ?= .venv
VENV_BIN := $(if $(wildcard $(VENV_DIR)/bin),$(VENV_DIR)/bin/,)

PYTHON := $(VENV_BIN)python3
PIP := $(VENV_BIN)pip
RUFF := $(VENV_BIN)ruff
MYPY := $(VENV_BIN)mypy
PYTEST := $(VENV_BIN)pytest

# rustup installs cargo to $(HOME)/.cargo/bin, which is on no shell's PATH on this host, so resolve it once here.
CARGO ?= $(shell command -v cargo 2>/dev/null || echo $(HOME)/.cargo/bin/cargo)
RUSTUP ?= $(shell command -v rustup 2>/dev/null || echo $(HOME)/.cargo/bin/rustup)

# The heavy Rust steps of `make check` (clippy, cargo test) run through the shared build slot when
# swe-build-slot is installed (AGENTS.md, Build speed); without it (CI) they run directly. A caller
# that already holds a slot keeps it: the nested call reuses that slot and does not queue again.
# `make check BUILD_SLOT=` runs them without the slot.
BUILD_SLOT ?= $(shell command -v swe-build-slot 2>/dev/null)

# Python test workers (pytest-xdist). The tests run outside the build slot.
# `make check PYTEST_WORKERS=6` sets the count; 1, 0 or serial runs every test in one process.
# With workers, the tests marked serial (they time threads against the whole machine, so sibling
# workers skew them) run in one process after the parallel pass. `-m` replaces the "not slow" of
# the pytest addopts, so both passes repeat it.
PYTEST_WORKERS ?= 4
ifeq ($(filter 0 1 serial,$(PYTEST_WORKERS)),)
PYTEST_MAIN := -n $(PYTEST_WORKERS) -m "not slow and not serial"
PYTEST_SERIAL := -p no:xdist -m "serial and not slow"
else
PYTEST_MAIN := -p no:xdist
PYTEST_SERIAL :=
endif

# The logic gate (Spec 43): each of its two manifests, logic.json and crates/vt-core/logic.json, runs
# only when the branch changed a proved file of it, and then LOGIC_GATE names the gate's script.
# `make check` runs the quick set, `make check-all` the full set.
LOGIC ?= $(PYTHON) scripts/logic_changed.py
LOGIC_SET := --quick

# The tool versions CI installs (`cargo install --locked --version <version> <tool>`).
CARGO_DENY_VERSION := 0.20.2
CARGO_LLVM_COV_VERSION := 0.9.1
# Minimum line coverage per crate by its own tests (Spec 20 section 8, Spec 25 section 13).
COVERAGE_FLOORS := vt-core:90 vt-frame:90 vt-io:85

install:
	@echo "Running: $(PIP) install -e '.[dev]'"
	@$(PIP) install -e '.[dev]'

format:
	@echo "Running: $(RUFF) format ."
	@$(RUFF) format .

lint:
	@echo "Running: $(RUFF) check ."
	@$(RUFF) check .

types:
	@echo "Running: $(MYPY) vector_trading"
	@$(MYPY) vector_trading

test:
	@status=0; \
	echo 'Running: $(PYTEST) $(PYTEST_MAIN)'; \
	$(PYTEST) $(PYTEST_MAIN) || status=1; \
	$(if $(PYTEST_SERIAL),echo 'Running: $(PYTEST) $(PYTEST_SERIAL)'; $(PYTEST) $(PYTEST_SERIAL) || status=1;) \
	exit $$status

# The lock of the runtime dependencies that a release ships (docs/releasing.md). Needs uv.
# `make lock UPGRADE=1` takes the newest versions; without it the existing pins are kept.
lock:
	@echo "Running: $(PYTHON) scripts/release_lock.py $(if $(UPGRADE),--upgrade,)"
	@$(PYTHON) scripts/release_lock.py $(if $(UPGRADE),--upgrade,)

# The full gate (AGENTS.md): the Rust core first, then the Python gate. Every step runs and any failure fails the target.
# Only clippy and cargo test take the build slot; the Python steps run outside it.
check:
	@status=0; \
	echo "Running: $(CARGO) fmt --all --check"; \
	$(CARGO) fmt --all --check || status=1; \
	echo "Running: $(CARGO) clippy --workspace --all-targets -- -D warnings"; \
	$(BUILD_SLOT) $(CARGO) clippy --workspace --all-targets -- -D warnings || status=1; \
	echo "Running: $(CARGO) test --workspace"; \
	$(BUILD_SLOT) $(CARGO) test --workspace || status=1; \
	echo "Running: $(CARGO) deny check bans licenses sources"; \
	if $(CARGO) deny --version >/dev/null 2>&1; then \
		$(CARGO) deny check bans licenses sources || status=1; \
	else \
		echo "error: cargo-deny is not installed; run: $(CARGO) install --locked --version $(CARGO_DENY_VERSION) cargo-deny" >&2; \
		status=1; \
	fi; \
	echo "Running: $(RUFF) format --check ."; \
	$(RUFF) format --check . || status=1; \
	echo "Running: $(RUFF) check ."; \
	$(RUFF) check . || status=1; \
	echo "Running: $(MYPY) vector_trading"; \
	$(MYPY) vector_trading || status=1; \
	echo 'Running: $(PYTEST) $(PYTEST_MAIN)'; \
	$(PYTEST) $(PYTEST_MAIN) || status=1; \
	$(if $(PYTEST_SERIAL),echo 'Running: $(PYTEST) $(PYTEST_SERIAL)'; $(PYTEST) $(PYTEST_SERIAL) || status=1;) \
	echo "Running: $(PYTHON) scripts/check_names.py"; \
	$(PYTHON) scripts/check_names.py || status=1; \
	echo "Running: $(LOGIC) $(LOGIC_SET)"; \
	$(LOGIC) $(LOGIC_SET) || status=1; \
	exit $$status

# The quick Rust gate: format, type check and clippy of the workspace, without tests or Python.
# The cargo steps take the build slot like `make check`. Every step runs and any failure fails the target.
verify:
	@status=0; \
	echo "Running: $(CARGO) fmt --all --check"; \
	$(CARGO) fmt --all --check || status=1; \
	echo "Running: $(CARGO) check --workspace --all-targets"; \
	$(BUILD_SLOT) $(CARGO) check --workspace --all-targets || status=1; \
	echo "Running: $(CARGO) clippy --workspace --all-targets -- -D warnings"; \
	$(BUILD_SLOT) $(CARGO) clippy --workspace --all-targets -- -D warnings || status=1; \
	exit $$status

# The logic gate alone: the quick set, the full set (every planted fault too), and the saved answers of
# the proved model, written again after a change on purpose (the Rust manifest saves none).
logic:
	@echo "Running: $(LOGIC) $(LOGIC_SET)"
	@$(LOGIC) $(LOGIC_SET)

logic-full: LOGIC_SET := --full
logic-full: logic

logic-save:
	@echo "Running: $(PYTHON) \$$LOGIC_GATE save"
	@PATH="$(abspath $(VENV_BIN)):$$PATH" $(PYTHON) "$${LOGIC_GATE:?names logic_gate.py (Spec 43 section 4)}" save

# The stubs (vector_trading/_core.pyi) against the built extension (Spec 25 section 6): build it
# first (`maturin develop` or `make install`). Unused allowlist entries are errors.
check-stubs:
	@echo "Running: $(PYTHON) -m mypy.stubtest vector_trading._core --allowlist tests/stubtest_allowlist.txt"
	@$(PYTHON) -m mypy.stubtest vector_trading._core --allowlist tests/stubtest_allowlist.txt

# Line coverage of each crate by its own tests, failing below its floor. Needs cargo-llvm-cov and
# the rustup component llvm-tools-preview, neither of which `make install` installs; the target
# fails with the install command when one is missing.
coverage-rust:
	@if ! $(CARGO) llvm-cov --version >/dev/null 2>&1; then \
		echo "error: cargo-llvm-cov is not installed; run: $(CARGO) install --locked --version $(CARGO_LLVM_COV_VERSION) cargo-llvm-cov" >&2; \
		exit 1; \
	fi; \
	if ! $(RUSTUP) component list --installed | grep -q '^llvm-tools'; then \
		echo "error: llvm-tools-preview is not installed; run: $(RUSTUP) component add llvm-tools-preview --toolchain $$($(RUSTUP) show active-toolchain | cut -d' ' -f1)" >&2; \
		exit 1; \
	fi; \
	status=0; \
	for floor in $(COVERAGE_FLOORS); do \
		crate=$${floor%%:*}; \
		min=$${floor##*:}; \
		echo "Running: $(CARGO) llvm-cov --package $$crate --summary-only --fail-under-lines $$min"; \
		$(CARGO) llvm-cov --package $$crate --summary-only --fail-under-lines $$min || status=1; \
	done; \
	exit $$status

# The performance budgets (Spec 20 section 10): the ledger benchmarks, then the Python timings,
# each the best of three against its budget times VT_PERF_FACTOR (default 1.0). Not part of
# `check`: the timings need a quiet machine and the release build of the extension.
perf:
	@status=0; \
	echo "Running: $(CARGO) bench -p vt-core --bench ledger"; \
	$(CARGO) bench -p vt-core --bench ledger || status=1; \
	echo "Running: $(PYTEST) -m perf -s tests/python/test_perf.py"; \
	$(PYTEST) -m perf -s tests/python/test_perf.py || status=1; \
	exit $$status

clean:
	@echo "Running: cleaning build, cache, and test artifacts"
	@rm -rf .mypy_cache .ruff_cache .pytest_cache .coverage htmlcov dist build *.egg-info
	@find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	@find . -type f -name "*.py[cod]" -delete 2>/dev/null || true

# The Rust core (Spec 25): format, lint, test.
check-rust:
	$(CARGO) fmt --all --check
	$(CARGO) clippy --workspace --all-targets -- -D warnings
	$(CARGO) test --workspace

# The web UI (Spec 28 WEB-*): types, unit tests, build.
check-web:
	cd web && npm run check

# The clients of the CLI: the terminal UI, and the desktop app (needs the Tauri system libraries).
# The desktop app needs the folder web/dist, which `check-web` builds. The cargo builds take the
# build slot like `make check`.
check-apps:
	cd apps/tui && $(CARGO) fmt --check && $(BUILD_SLOT) $(CARGO) clippy --all-targets -- -D warnings && $(BUILD_SLOT) $(CARGO) test
	cd apps/desktop/src-tauri && $(BUILD_SLOT) $(CARGO) test --lib

# The gate before any push (AGENTS.md): each step once. `check` holds the steps of `check-rust`.
# The order matters: `check-web` runs before `check-apps`. Every browser test and the mobile
# end-to-end test come last; the gate always runs all of them, so a `SPECS` set outside is dropped.
check-all: override SPECS :=
check-all: LOGIC_SET := --full
check-all: check check-web check-apps web-e2e mobile-e2e

# The mobile remote end-to-end scenario (Spec 30 section 8.3). Needs Node.js 22+; no phone,
# Android SDK or Xcode. It starts and stops its own server on loopback with a temporary home.
mobile-e2e:
	@echo "Running: $(PYTHON) scripts/mobile_e2e.py"
	@PYTHONPATH=$(CURDIR) $(PYTHON) scripts/mobile_e2e.py

# The web UI in a real browser (Spec 26 section 9.4). It makes a temporary home with a fake chat harness,
# builds the UI, starts `vth serve` on a free loopback port and runs the Playwright specs of web/e2e
# (default: every one; `make web-e2e SPECS="e2e/dock.spec.ts e2e/alphas.spec.ts"` picks some).
# Needs Node.js 22+ and the Playwright browser (`cd web && npx playwright install chromium`).
web-e2e:
	@echo "Running: $(PYTHON) scripts/web_e2e.py $(SPECS)"
	@PYTHONPATH=$(CURDIR) $(PYTHON) scripts/web_e2e.py $(SPECS)

# The site in Docker (docs/docker.md): the home folder (VT_HOME_DIR, default ~/.vth) is created on the host
# and mounted into the container; VT_HOST and VT_PORT choose the address (default 0.0.0.0:8976). Behind Traefik
# (the network traefik-network exists) the route file is used too, then compose.override.yaml when it exists;
# VT_COMPOSE_FILES replaces that list (scripts/docker_files.sh). The target prints how to open the site.
docker-up:
	@mkdir -p "$${VT_HOME_DIR:-$$HOME/.vth}"
	@files="$$(sh scripts/docker_files.sh files)"; \
	echo "Running: docker compose $$files up -d --build"; \
	VT_UID="$${VT_UID:-$$(id -u)}" VT_GID="$${VT_GID:-$$(id -g)}" docker compose $$files up -d --build \
	&& sh scripts/docker_files.sh access

docker-down:
	@files="$$(sh scripts/docker_files.sh files)"; \
	echo "Running: docker compose $$files down"; \
	docker compose $$files down