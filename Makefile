# make verify   everything CI runs: lint, then every test suite
# make test     the five test suites
# make lint     shell and Python syntax, ShellCheck, settings.json
# make shots    rebuild the README images from real runs (needs Chrome)
# make mutation mutation testing of the command guard (docs/mutation-testing.md)

SHELL_FILES  = bin/claude tests/test-guard.sh tests/test-launcher.sh \
               tests/test-sessions.sh tests/test-install.sh \
               scripts/mutation-sandbox.sh scripts/mutation-sandbox-test.sh
PYTHON_FILES = .claude/hooks/command-guard.py bin/claude-sessions install.py \
               tests/test-guard-properties.py tests/test-readme.py \
               tests/mutation.py docs/readme/src/shots.py

# Mutation testing: the release of Cosmic Ray it runs with, how many copies of
# the hook are tested at once, and the lowest score that passes, a little
# under the score in docs/mutation-testing.md.
COSMIC_RAY       = cosmic-ray==8.9.0
MUTATION_WORKERS ?= 4
MUTATION_MIN     ?= 90
MUTATION_FLAGS   ?=

.PHONY: verify lint test sandbox shots mutation

# The suites' output is kept so tests/test-readme.py can hold the README's
# numbers against it.
verify: lint sandbox
	@log=$$(mktemp) && trap 'rm -f "$$log"' EXIT && \
	  { $(MAKE) --no-print-directory test >"$$log" 2>&1; status=$$?; \
	    cat "$$log"; [ "$$status" -eq 0 ]; } && \
	  python3 tests/test-readme.py "$$log" && \
	  echo "verify: all checks passed"

lint:
	@sh -n bin/claude
	@bash -n tests/test-guard.sh tests/test-launcher.sh tests/test-sessions.sh tests/test-install.sh \
	  scripts/mutation-sandbox.sh scripts/mutation-sandbox-test.sh
	@shellcheck $(SHELL_FILES)
	@python3 -c 'import ast, sys; [ast.parse(open(f, encoding="utf-8").read(), f) for f in sys.argv[1:]]' $(PYTHON_FILES)
	@python3 -c 'import json, sys; json.load(open(sys.argv[1], encoding="utf-8"))' .claude/settings.json
	@echo "lint: shell and Python syntax, settings.json, ShellCheck on $(words $(SHELL_FILES)) files: clean"

test:
	@bash tests/test-guard.sh
	@python3 tests/test-guard-properties.py
	@bash tests/test-launcher.sh
	@bash tests/test-sessions.sh
	@bash tests/test-install.sh

# Shows that a changed step cannot get out of the sandbox `make mutation` runs in. Status 77: no sandbox can be made
# on this machine, so there is nothing to test, and `make mutation` refuses to start.
sandbox:
	@scripts/mutation-sandbox-test.sh || test $$? -eq 77

shots:
	python3 docs/readme/src/shots.py

# Not part of verify: it tests thousands of changed hooks and takes a while.
# The first run downloads Cosmic Ray into .mutation/venv; nothing else here
# needs a network or installs anything. A changed step can delete files, so
# Cosmic Ray only ever runs through scripts/mutation-sandbox.sh.
mutation:
	@scripts/mutation-sandbox.sh true  # refuses here, before anything is installed
	@test -x .mutation/venv/bin/cosmic-ray || { "$$(python3 -c 'import os, sys; print(os.path.realpath(sys.executable))')" -m venv .mutation/venv && \
	  .mutation/venv/bin/python -m pip install --quiet "$(COSMIC_RAY)"; }
	@scripts/mutation-sandbox.sh --read .mutation/venv \
	  --read "$$(.mutation/venv/bin/python -c 'import sys; print(sys.base_prefix)')" \
	  env PATH="$(CURDIR)/.mutation/venv/bin:$$PATH" .mutation/venv/bin/python tests/mutation.py --workers $(MUTATION_WORKERS) \
	  --min-score $(MUTATION_MIN) $(MUTATION_FLAGS)
