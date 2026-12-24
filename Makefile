# make verify   everything CI runs: lint, then every test suite
# make test     the five test suites
# make lint     shell and Python syntax, ShellCheck, settings.json
# make shots    rebuild the README images from real runs (needs Chrome)
# make mutation mutation testing of the command guard (docs/mutation-testing.md)

SHELL_FILES  = bin/claude tests/test-guard.sh tests/test-launcher.sh \
               tests/test-sessions.sh tests/test-install.sh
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

.PHONY: verify lint test shots mutation

# The suites' output is kept so tests/test-readme.py can hold the README's
# numbers against it.
verify: lint
	@log=$$(mktemp) && trap 'rm -f "$$log"' EXIT && \
	  { $(MAKE) --no-print-directory test >"$$log" 2>&1; status=$$?; \
	    cat "$$log"; [ "$$status" -eq 0 ]; } && \
	  python3 tests/test-readme.py "$$log" && \
	  echo "verify: all checks passed"

lint:
	@sh -n bin/claude
	@bash -n tests/test-guard.sh tests/test-launcher.sh tests/test-sessions.sh tests/test-install.sh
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

shots:
	python3 docs/readme/src/shots.py

# Not part of verify: it tests thousands of changed hooks and takes a while.
# The first run downloads Cosmic Ray into .mutation/venv; nothing else here
# needs a network or installs anything.
mutation:
	@test -x .mutation/venv/bin/cosmic-ray || { python3 -m venv .mutation/venv && \
	  .mutation/venv/bin/python -m pip install --quiet "$(COSMIC_RAY)"; }
	@.mutation/venv/bin/python tests/mutation.py --workers $(MUTATION_WORKERS) \
	  --min-score $(MUTATION_MIN) $(MUTATION_FLAGS)
