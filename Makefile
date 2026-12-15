SKILLS_HOME ?= $(if $(CODEX_HOME),$(CODEX_HOME),$(HOME)/.codex)/skills
.PHONY: install clean test verify
install:
	@mkdir -p "$(SKILLS_HOME)"
	@set -e; for d in ee-*; do \
		dst="$(SKILLS_HOME)/$$d"; \
		if test -L "$$dst"; then ln -sfn "$(CURDIR)/$$d" "$$dst"; \
		elif test -e "$$dst"; then echo "Existing directory retained: $$dst"; \
		else ln -s "$(CURDIR)/$$d" "$$dst"; fi; done
test:
	@python3 -B tools/regression.py
verify:
	@python3 -B tools/local_check.py
clean:
	rm -rf tools/__pycache__ __pycache__ ee-*/__pycache__ ee-*/scripts/__pycache__ .pytest_cache
